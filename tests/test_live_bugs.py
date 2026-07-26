#!/usr/bin/env python3
"""Regressions for bugs found by running the tool against a real process table.

Every command string and process shape below was taken verbatim from a machine
with ~1000 live processes. The previous suite passed while all of these were
broken, because it only ever asked the code about strings the author had
already thought of.
"""
from __future__ import annotations

import unittest
from unittest import mock

import _helpers  # noqa: F401  (path setup)

from pathlib import Path

from workmap import model, procs, scan
from workmap.model import Session, classify_cmd

# A Claude Code bash tool shell. It is /bin/zsh. The `.claude/` in the snapshot
# path is what made the old substring matcher call it a running claude session
# — and it is the parent of a live expo dev server, so "quitting the leftover
# claude" took the dev server with it.
CLAUDE_BASH_SHELL = (
    "/bin/zsh -c source /Users/x/.claude/shell-snapshots/snapshot-zsh-178.sh "
    "2>/dev/null || true && setopt NO_EXTENDED_GLOB 2>/dev/null || true && "
    "{ \\builtin unalias -- 'unsetenv'; } && npm exec expo start"
)
LOGIN_SHELL = "-zsh"
BASH_SCRIPT = "/bin/bash /Users/x/actions-runner/runsvc.sh"
# Lives under vite's node_modules, but it is esbuild. The old rule read "vite"
# out of the path and mislabelled it.
NESTED_ESBUILD = (
    "/Users/x/dev/app/node_modules/vite/node_modules/@esbuild/darwin-arm64/"
    "bin/esbuild --service=0.25.12 --ping"
)
WRANGLER_VIA_NODE = (
    "/opt/homebrew/Cellar/node@24/24.15.0/bin/node --no-warnings "
    "--experimental-vm-modules "
    "/Users/x/dev/app/node_modules/wrangler/wrangler-dist/cli.js dev"
)

FAKE_ROOT = Path("/Users/x/dev")
FAKE_CWD = FAKE_ROOT / "app"


def scan_with(ps_output: str, *, terminal_ok: bool = True):
    """build_projects() over a fixed process table, with no desk and no OS.

    Nothing real is read: Terminal, lsof, top and ps are all stubbed, and the
    project roots point at a directory that does not need to exist.
    """
    with mock.patch.object(model, "ROOTS", [FAKE_ROOT]), \
         mock.patch.object(scan, "ROOTS", [FAKE_ROOT]), \
         mock.patch.object(scan.terminal, "list_terminal_tabs",
                           return_value=[]), \
         mock.patch.object(scan.terminal, "terminal_status",
                           return_value={"ok": terminal_ok, "reason": ""}), \
         mock.patch.object(scan.procs, "run_safe", return_value=ps_output), \
         mock.patch.object(scan, "footprint_by_pid", return_value={}), \
         mock.patch.object(scan, "cwd_for_pids", return_value={}), \
         mock.patch.object(scan, "cwd_for_pid", return_value=FAKE_CWD), \
         mock.patch.object(scan, "ensure_project_profile", return_value="Basic"):
        return scan.build_projects()


class ShellsAreNotAgents(unittest.TestCase):
    def test_a_shell_running_a_claude_snapshot_is_not_claude(self):
        self.assertIn(".claude/", CLAUDE_BASH_SHELL)
        self.assertIsNone(classify_cmd(CLAUDE_BASH_SHELL))

    def test_plain_shells_are_never_classified(self):
        for cmd in (LOGIN_SHELL, BASH_SCRIPT, "/bin/zsh", "zsh -l"):
            self.assertIsNone(classify_cmd(cmd), cmd)

    def test_the_agent_itself_is_still_found(self):
        """Declining to read shell script text must not lose the real thing."""
        self.assertEqual(classify_cmd("claude --dangerously-skip-permissions"),
                         "claude")
        self.assertEqual(classify_cmd("/opt/homebrew/bin/node "
                                      "/Users/x/.nvm/versions/node/bin/claude"),
                         "claude")


class ClassifiesTheExecutableNotTheArguments(unittest.TestCase):
    def test_nested_tool_is_named_by_its_binary(self):
        self.assertEqual(classify_cmd(NESTED_ESBUILD), "esbuild")

    def test_a_package_name_beats_a_generic_script_name(self):
        """…/wrangler/wrangler-dist/cli.js is wrangler, not "cli"."""
        self.assertEqual(classify_cmd(WRANGLER_VIA_NODE), "node-dev")

    def test_a_project_path_in_an_argument_does_not_classify(self):
        cmd = "node /Users/x/dev/app/packages/collector/bin/daemon.mjs"
        self.assertIsNone(classify_cmd(cmd))

    def test_npm_scripts_keep_their_name(self):
        self.assertEqual(classify_cmd("npm run dev:worker"), "npm dev:worker")
        self.assertEqual(classify_cmd("npm exec astro preview --port 4321"),
                         "astro")


class LsofExitStatus(unittest.TestCase):
    """`login` sits on every macOS Terminal tab, is root-owned, and makes lsof
    exit 1 after printing everything else. Discarding that output put every
    project on the machine in the "other" bucket."""

    LSOF = (
        "p900\nfcwd\nn/Users/x/dev/app\n"
        "p901\nfcwd\nn/Users/x/dev/other\n"
    )

    def test_partial_output_survives_a_nonzero_exit(self):
        with mock.patch.object(procs, "run_partial", return_value=self.LSOF), \
             mock.patch.object(procs.Path, "exists", return_value=True):
            out = procs.cwd_for_pids([900, 901, 902])
        self.assertEqual(sorted(out), [900, 901])

    def test_cwd_lookup_does_not_use_the_all_or_nothing_runner(self):
        """run_safe returns "" on a non-zero exit — wrong tool for lsof."""
        with mock.patch.object(procs, "run_safe", return_value="") as safe, \
             mock.patch.object(procs, "run_partial", return_value=self.LSOF):
            procs.cwd_for_pids([900])
        safe.assert_not_called()


class MemoryIsFootprintNotRss(unittest.TestCase):
    """ps rss omits compressed pages. Eleven orphaned astro servers holding
    1.6 GB read as 1-2 MB each and fell under the 8 MB reporting floor, so the
    tool was blind to exactly the leak it exists to find."""

    ROWS = [{"pid": 1, "rss_kb": 448}, {"pid": 2, "rss_kb": 2928}]
    FOOTPRINT = {1: 37 * 1024, 2: 107 * 1024}

    def test_rss_alone_hides_the_leak(self):
        self.assertLess(procs.tree_mb({1, 2}, self.ROWS), 8)

    def test_footprint_shows_it(self):
        self.assertEqual(procs.tree_mb({1, 2}, self.ROWS, self.FOOTPRINT), 144)

    def test_top_output_is_parsed(self):
        top = (
            "Processes: 1044 total\n"
            "PhysMem: 17G used (4339M wired, 7843M compressor)\n"
            "\n"
            "PID    MEM   \n"
            "5944   6167M+\n"
            "42200  26M   \n"
            "999    512K  \n"
            "17     1.2G  \n"
        )
        with mock.patch.object(procs, "run_partial", return_value=top):
            got = procs.footprint_by_pid()
        self.assertEqual(got[42200], 26 * 1024)
        self.assertEqual(got[5944], 6167 * 1024)
        self.assertEqual(got[999], 512)
        self.assertEqual(got[17], int(1.2 * 1024 * 1024))

    def test_missing_top_falls_back_to_ps(self):
        with mock.patch.object(procs, "run_partial", return_value=""):
            self.assertEqual(procs.footprint_by_pid(), {})


class PidRecycling(unittest.TestCase):
    """A scan can sit on screen for hours before `k` is pressed."""

    def test_a_recycled_pid_is_not_signalled(self):
        expected = {500: "npm run dev", 501: "node vite"}
        now = "500 something-else-entirely\n501 node vite\n"
        with mock.patch.object(procs, "run_partial", return_value=now):
            self.assertEqual(procs.still_the_same([500, 501], expected), [501])

    def test_unreadable_pids_are_left_alone_for_os_kill_to_refuse(self):
        with mock.patch.object(procs, "run_partial", return_value=""):
            self.assertEqual(
                procs.still_the_same([500], {500: "npm run dev"}), [500])

    def test_no_recorded_commands_means_no_filtering(self):
        self.assertEqual(procs.still_the_same([1, 2], {}), [1, 2])

    def test_kill_sessions_passes_the_recorded_commands_through(self):
        from workmap import actions
        given = [Session(kind="bg", label="x", mb=1, pids=[9],
                         cmds={9: "npm run dev"})]
        with mock.patch.object(actions, "kill_pids", return_value=1) as kp:
            actions.kill_sessions(given)
        kp.assert_called_once()
        self.assertEqual(kp.call_args.args[0], [9])
        self.assertEqual(kp.call_args.args[1], {9: "npm run dev"})


class UnreadableTerminalBuildsNoKillList(unittest.TestCase):
    """If the AppleScript query fails, every process looks unowned — including
    the dev server of the tab the user is sitting in."""

    PS = (
        "  600     1   4096 ??        npm run dev\n"
        "  601   600   8192 ??        node /Users/x/dev/app/node_modules/.bin/vite\n"
    )

    def _scan(self, ok):
        return scan_with(self.PS, terminal_ok=ok)

    def test_a_wedged_terminal_yields_nothing_to_kill(self):
        self.assertEqual(self._scan(ok=False), [])

    def test_a_terminal_with_no_windows_still_finds_leftovers(self):
        """The empty desk is the case leftovers matter most — don't lose it."""
        found = self._scan(ok=True)
        self.assertTrue(any(s.kind == "bg" for p in found for s in p.sessions),
                        "an empty but healthy desk must still report leftovers")


class LeftoverRootsNotSubtrees(unittest.TestCase):
    """Claiming in ps order made this depend on pid ordering; pids wrap, so a
    child can have a lower number than its parent."""

    def test_only_the_top_of_a_tree_is_reported(self):
        # 200 is the parent, 100 the child — child sorts first.
        rows = [
            {"pid": 100, "ppid": 200, "rss_kb": 40960, "tty": "",
             "cmd": "node /Users/x/dev/app/node_modules/.bin/vite"},
            {"pid": 200, "ppid": 1, "rss_kb": 40960, "tty": "",
             "cmd": "npm run dev"},
        ]
        ps = "".join(f"{r['pid']} {r['ppid']} {r['rss_kb']} ?? {r['cmd']}\n"
                     for r in rows)
        found = scan_with(ps)
        bg = [s for p in found for s in p.sessions if s.kind == "bg"]
        self.assertEqual(len(bg), 1, "one tree, one session")
        self.assertEqual(bg[0].pids, [100, 200], "the parent must be included")
        self.assertEqual(bg[0].label, "npm dev", "named for the root")


class GuiOwnershipThroughTheRealScan(unittest.TestCase):
    """test_gui_apps.Ancestry re-implements gui_owned() inside the test, so it
    passes whatever the shipped closure does. These go through build_projects.

    Note what this proves about Terminal.app: because it is a .app bundle,
    every process in every Terminal tab has a GUI ancestor and is therefore
    exempt from the leftover sweep. That is real protection, but it is a side
    effect of the bundle rule rather than something the code states.
    """

    def _bg(self, ps):
        return [s for p in scan_with(ps) for s in p.sessions if s.kind == "bg"]

    def test_a_child_of_a_gui_app_is_never_a_leftover(self):
        ps = (
            "  100     1  10240 ??        /Applications/X.app/Contents/MacOS/X\n"
            "  200   100  40960 ??        npm run dev\n"
        )
        self.assertEqual(self._bg(ps), [])

    def test_a_grandchild_of_a_gui_app_is_never_a_leftover(self):
        ps = (
            "  100     1  10240 ??        /Applications/X.app/Contents/MacOS/X\n"
            "  200   100  10240 ??        /opt/homebrew/bin/node helper.js\n"
            "  300   200  40960 ??        npm run dev\n"
        )
        self.assertEqual(self._bg(ps), [])

    def test_anything_under_terminal_is_exempt(self):
        ps = (
            "  100     1  10240 ??        /System/Applications/Utilities/"
            "Terminal.app/Contents/MacOS/Terminal\n"
            "  200   100  40960 ??        npm run dev\n"
        )
        self.assertEqual(self._bg(ps), [],
                         "a process in a Terminal tab is owned, not orphaned")

    def test_a_genuine_orphan_is_still_reported(self):
        ps = (
            "  100     1  10240 ??        /Applications/X.app/Contents/MacOS/X\n"
            "  400     1  40960 ??        npm run dev:web\n"
        )
        found = self._bg(ps)
        self.assertEqual([s.label for s in found], ["npm dev:web"])


class TitleLabel(unittest.TestCase):
    """The window-name heuristic. Terminal appends the running command list;
    a hard-coded blocklist of tool names missed anything else in the
    foreground, so a chess project read "sourcekit-lsp ◂ claude --dangerously…"
    """

    TTY = [
        {"cmd": "claude --dangerously-skip-permissions"},
        {"cmd": "/Applications/Xcode.app/Contents/Developer/Toolchains/"
                "XcodeDefault.xctoolchain/usr/bin/sourcekit-lsp"},
        {"cmd": "caffeinate -i -t 300"},
        {"cmd": "-zsh"},
    ]

    def test_drops_the_running_command_segment(self):
        title = ("chesstinker — Run and refine ChessTinker chess coach app "
                 "— sourcekit-lsp ◂ claude --dangerously-skip-permissions")
        self.assertEqual(scan.title_label(title, self.TTY),
                         "Run and refine ChessTinker chess coach app")

    def test_keeps_the_what_from_our_own_titles(self):
        self.assertEqual(
            scan.title_label("seorak · claude", self.TTY), "claude")

    def test_a_bare_shell_window_has_no_label(self):
        tty = [{"cmd": "-zsh"}, {"cmd": "login -pf someone"}]
        self.assertEqual(scan.title_label("someone — -zsh", tty), "")

    def test_strips_the_window_size_suffix(self):
        self.assertEqual(
            scan.title_label("app — Fix the thing — 80×24", self.TTY),
            "Fix the thing")

    def test_survives_an_empty_title(self):
        self.assertEqual(scan.title_label("", self.TTY), "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
