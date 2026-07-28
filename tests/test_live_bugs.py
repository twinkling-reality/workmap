#!/usr/bin/env python3
"""Regressions for bugs found by running the tool against a real process table.

Every command string and process shape below was taken verbatim from a machine
with ~1000 live processes. The previous suite passed while all of these were
broken, because it only ever asked the code about strings the author had
already thought of.
"""
from __future__ import annotations

import os
import unittest
from unittest import mock

from _helpers import index_for, ps_table

from pathlib import Path

from workmap import model, multiplexer, procs, scan
from workmap.drivers import apple_terminal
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


def scan_with(ps_output: str, *, terminal_ok: bool = True, tmux: str = "",
              sockets=None, held=None):
    """build_projects() over a fixed process table, with no desk and no OS.

    Nothing real is read: Terminal, lsof, top, ps and tmux are all stubbed,
    and the projects are handed over rather than listed off a disk.

    `tmux` is what a real `tmux list-panes -a` would print, and `sockets` what
    lsof would say each multiplexer is listening on. They are stubbed at the
    subprocess boundary rather than at panes.live_panes(), so a test that says
    "a pane holds this" exercises the parsing and the fallback rather than a
    mock that agrees with itself.
    """
    def fake_sockets(pids):
        if sockets is not None:
            return dict(sockets)
        return {pid: ["/tmp/wm-test-socket"] for pid in pids}

    with mock.patch.object(scan, "build_project_index",
                           return_value=index_for(FAKE_ROOT, "app")), \
         mock.patch.object(scan.terminal, "list_terminal_tabs",
                           return_value=[]), \
         mock.patch.object(scan.terminal, "terminal_status",
                           return_value={"ok": terminal_ok, "reason": ""}), \
         mock.patch.object(scan.procs, "run_safe", return_value=ps_output), \
         mock.patch.object(scan, "footprint_by_pid", return_value={}), \
         mock.patch.object(scan, "cwd_for_pids",
                           side_effect=lambda pids: {p: FAKE_CWD for p in pids}), \
         mock.patch.object(scan, "cwd_for_pid", return_value=FAKE_CWD), \
         mock.patch.object(multiplexer, "unix_socket_paths", side_effect=fake_sockets), \
         mock.patch.object(multiplexer, "run_partial", return_value=tmux), \
         mock.patch.object(scan, "profile_for", return_value="Basic"):
        return scan.build_projects(held=held)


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

    def test_a_script_with_a_subcommand_is_still_named(self):
        """`node .../.bin/astro dev` was read as a script called "astro dev".

        The span runs to the next flag because a path can contain spaces and
        ps does not quote, so the subcommand came along for the ride and the
        result matched nothing: a dev server started this way classified as
        None and was never swept.
        """
        for cmd, kind in (
                ("node /Users/x/dev/app/node_modules/.bin/astro dev", "astro"),
                ("node /Users/x/dev/app/node_modules/.bin/vite build", "vite"),
                ("node /Users/x/dev/app/node_modules/.bin/wrangler dev",
                 "node-dev"),
                ("node /Users/x/dev/app/node_modules/.bin/next start",
                 "node-dev")):
            with self.subTest(cmd=cmd):
                self.assertEqual(classify_cmd(cmd), kind)

    def test_a_path_with_a_space_in_it_is_still_one_path(self):
        """The reason the span is allowed to be long in the first place."""
        self.assertEqual(
            classify_cmd("node /Users/ada smith/dev/app/node_modules/.bin/vite"),
            "vite")

    def test_a_script_that_names_no_package_is_still_not_classified(self):
        self.assertIsNone(
            classify_cmd("node /Users/x/dev/app/packages/collector/bin/daemon.mjs"))
        self.assertIsNone(classify_cmd("node /Users/x/dev/app/server.js --port 3000"))

    def test_a_flag_value_is_not_the_thing_being_run(self):
        """Dropping the dashed tokens leaves the values of the ones that take
        one, and then reads the first of those as the program. `npm --prefix
        /opt/vite ci` was a running vite: a rule that decides "this IS a
        target", reading a flag value.
        """
        self.assertEqual(classify_cmd("npm --prefix /opt/vite ci"), "npm ci")
        self.assertEqual(classify_cmd("npm --silent run dev"), "npm dev")
        self.assertEqual(classify_cmd("npx --package=vite@5 astro dev"),
                         "astro", "a flag with an = carries its own value")
        self.assertEqual(classify_cmd("npm --prefix /opt/vite install"),
                         "npm install")

    def test_a_flag_that_names_another_module_is_not_the_script(self):
        """`--require`, `--import` and `--loader` name a module to load first,
        which is not the program. The one that was found live loaded a package
        this tool recognises, and the process was classified from it."""
        self.assertIsNone(classify_cmd(
            "node --require /x/node_modules/wrangler/init.js server.js"))
        self.assertEqual(classify_cmd(
            "node --experimental-vm-modules "
            "/x/node_modules/wrangler/wrangler-dist/cli.js dev"), "node-dev",
            "a boolean flag must not swallow the script after it")

    def test_npm_scripts_keep_their_name(self):
        self.assertEqual(classify_cmd("npm run dev:worker"), "npm dev:worker")
        self.assertEqual(classify_cmd("npm exec astro preview --port 4321"),
                         "astro")


class WhichProcessSaysWhereATabIs(unittest.TestCase):
    """A tab is placed by its shell's working directory, and the shell has to
    be recognised as one.

    It was picked by looking for "zsh" anywhere in the command line, so
    anything with a zsh script in its arguments sorted first and answered for
    the tab instead. On the live table a tmux server started with
    `-c <a project path>` matched, and any command line mentioning a shell
    snapshot matches too, which is every Claude Code bash tool call.
    """

    def placed(self, rows, cwds, title=""):
        tabs = [{"window_id": 5, "title": title, "tty": "/dev/ttys001",
                 "busy": False, "procs": "", "profile": "Basic"}]
        with mock.patch.object(scan, "build_project_index",
                               return_value=index_for(FAKE_ROOT, "app", "other")), \
             mock.patch.object(scan.terminal, "list_terminal_tabs",
                               return_value=tabs), \
             mock.patch.object(scan.terminal, "terminal_status",
                               return_value={"ok": True, "reason": ""}), \
             mock.patch.object(scan.procs, "run_safe", return_value=ps_table(rows)), \
             mock.patch.object(scan, "footprint_by_pid", return_value={}), \
             mock.patch.object(scan, "cwd_for_pids", return_value=cwds), \
             mock.patch.object(multiplexer, "unix_socket_paths", return_value={}), \
             mock.patch.object(scan, "profile_for", return_value="Basic"):
            return [p.name for p in scan.build_projects()]

    def test_the_shell_answers_for_the_tab(self):
        # The impostor is listed first, because `ps` order is what decides
        # when the sort key cannot tell the two apart.
        rows = [
            dict(pid=901, ppid=1, tty="ttys001",
                 cmd="node /x/tool.js --shell /Users/x/.cache/zsh-snapshot.sh"),
            dict(pid=900, ppid=901, tty="ttys001", cmd="/bin/zsh -l"),
        ]
        cwds = {900: FAKE_ROOT / "app", 901: FAKE_ROOT / "other"}
        self.assertEqual(self.placed(rows, cwds), ["app"])

    def test_and_a_tab_with_no_shell_on_it_still_gets_placed(self):
        rows = [dict(pid=901, ppid=1, tty="ttys001", cmd="node /x/tool.js")]
        self.assertEqual(self.placed(rows, {901: FAKE_ROOT / "other"}), ["other"])

    def test_a_tab_nothing_will_say_where_it_is_falls_back_to_its_title(self):
        """Terminal puts the working directory in front of its own title, so a
        tab whose processes will not answer can still be placed by what it is
        called. Through the index like every other reading of a name: it used
        to take any directory at all under a root, so a title naming one that
        was not a project put the window under a project nobody has."""
        rows = [dict(pid=900, ppid=1, tty="ttys001", cmd="/bin/zsh -l")]
        for title, expect in (("app — zsh", "app"),
                              ("nosuchproject — zsh", "other"),
                              ("", "other")):
            with self.subTest(title=title):
                self.assertEqual(self.placed(rows, {}, title=title), [expect])


class LsofExitStatus(unittest.TestCase):
    """`login` sits on every macOS Terminal tab, is root-owned, and makes lsof
    exit 1 after printing everything else. Discarding that output put every
    project on the machine in the "other" bucket."""

    LSOF = (
        "p900\nfcwd\nn/Users/x/dev/app\n"
        "p901\nfcwd\nn/Users/x/dev/other\n"
    )

    def test_partial_output_survives_a_nonzero_exit(self):
        # What is under test is the exit status, so whether these invented
        # directories are on the disk is stubbed out rather than arranged.
        with mock.patch.object(procs, "run_partial", return_value=self.LSOF), \
             mock.patch.object(procs, "_still_there", return_value=True):
            out = procs.cwd_for_pids([900, 901, 902])
        self.assertEqual(sorted(out), [900, 901])

    def test_cwd_lookup_does_not_use_the_all_or_nothing_runner(self):
        """run_safe returns "" on a non-zero exit — wrong tool for lsof."""
        with mock.patch.object(procs, "run_safe", return_value="") as safe, \
             mock.patch.object(procs, "run_partial", return_value=self.LSOF):
            procs.cwd_for_pids([900])
        safe.assert_not_called()

    def test_an_unparseable_pid_line_does_not_keep_the_previous_pid(self):
        """A malformed `p` line must clear the current pid. Leaving it alone
        files the next `n` path under whatever came before.

        The pid must not already have a cwd in the result: `cur_pid not in
        out` would then hide the mis-attribution and the mutation that
        keeps the previous pid would still pass.
        """
        raw = (
            "p901\n"
            "pnot-a-pid\n"
            "n/Users/x/dev/stolen\n"
        )
        with mock.patch.object(procs, "run_partial", return_value=raw), \
             mock.patch.object(procs, "_still_there", return_value=True):
            out = procs.cwd_for_pids([901])
        self.assertEqual(out, {})
        self.assertNotIn(901, out)


class MemoryIsFootprintNotRss(unittest.TestCase):
    """ps rss omits compressed pages. Eleven orphaned astro servers holding
    1.6 GB read as 1-2 MB each and fell under the 8 MB reporting floor, so the
    tool was blind to exactly the leak it exists to find."""

    ROWS = [{"pid": 1, "rss_kb": 448}, {"pid": 2, "rss_kb": 2928}]
    FOOTPRINT = {1: 37 * 1024, 2: 107 * 1024}

    def test_rss_alone_hides_the_leak(self):
        self.assertLess(procs.tree_mb({1, 2}, self.ROWS), 8)

    def test_the_floor_is_not_applied_to_a_number_it_does_not_describe(self):
        """`top` is the longest thing in a scan and the likeliest to fail.

        When it does, sizes fall back to `ps` RSS, and the floor was measured
        against phys_footprint: against RSS it sits above most real dev
        servers, so applying it there filters out exactly what the tool exists
        to find, silently. Not filtering is the lesser wrong.
        """
        ps = ps_table([dict(pid=700, ppid=1, rss_kb=448,
                            cmd="node /Users/x/dev/app/node_modules/.bin/vite")])
        found = scan_with(ps)
        self.assertEqual([s.label for p in found for s in p.sessions
                          if s.kind == "bg"], ["vite"])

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
    """A scan can sit on screen for hours before `k` is pressed.

    Identity is the start time. It was the command line first, until an
    integration test showed that any process which rewrites its own argv then
    looks recycled and becomes silently un-killable.
    """

    OLD = "Sun Jul 26 09:00:00 2026"
    NEW = "Sun Jul 26 18:30:00 2026"

    def test_a_pid_that_started_later_is_not_signalled(self):
        expected = {500: self.OLD, 501: self.OLD}
        now = f"500 {self.NEW}\n501 {self.OLD}\n"
        with mock.patch.object(procs, "run_partial", return_value=now):
            self.assertEqual(procs.still_the_same([500, 501], expected), [501])

    def test_a_changed_command_line_is_not_treated_as_recycling(self):
        """Same pid, same start time: it is the same process, argv or not."""
        with mock.patch.object(procs, "run_partial",
                               return_value=f"500 {self.OLD}\n"):
            self.assertEqual(procs.still_the_same([500], {500: self.OLD}), [500])

    def test_a_single_digit_day_reads_the_same_at_scan_and_at_kill(self):
        """ps pads the day to two columns. The scan collapsed that and the
        kill-time recheck did not, so every process started on the first nine
        days of a month looked recycled and was silently spared. On this
        machine that was half the process table."""
        padded = "Wed Jul  8 07:14:41 2026"
        snapshot = "  7 1 900 ?? " + padded + " /usr/sbin/somed\n"
        with mock.patch.object(procs, "run_safe", return_value=snapshot):
            rows, _ = procs.process_snapshot()
        recorded = {rows[0]["pid"]: rows[0]["started"]}

        with mock.patch.object(procs, "run_partial", return_value=f"7 {padded}\n"):
            self.assertEqual(procs.still_the_same([7], recorded), [7])

    def test_a_pid_ps_answered_about_but_did_not_list_has_exited(self):
        """501 answered, 500 did not: 500 is gone, and os.kill says so."""
        with mock.patch.object(procs, "run_partial",
                               return_value=f"501 {self.OLD}\n"):
            self.assertEqual(
                procs.still_the_same([500, 501], {500: self.OLD, 501: self.OLD}),
                [500, 501])

    def test_a_ps_that_answers_about_nothing_signals_nothing(self):
        """The guard used to fail open here: no answer read as "all fine", and
        an hours-old scan signalled whatever now holds those numbers. No
        answer is not an answer."""
        with mock.patch.object(procs, "run_partial", return_value=""):
            self.assertEqual(procs.still_the_same([500], {500: self.OLD}), [])

    def test_and_the_log_says_which_of_the_two_it_was(self):
        outcomes = []
        with mock.patch.object(procs, "run_partial", return_value=""), \
             mock.patch.object(procs.os, "kill") as killed:
            procs.kill_pids([500], {500: self.OLD}, outcomes=outcomes)
        killed.assert_not_called()
        self.assertEqual([o["result"] for o in outcomes], ["skipped-unchecked"])

    def test_no_recorded_identity_means_no_filtering(self):
        self.assertEqual(procs.still_the_same([1, 2], {}), [1, 2])

    def test_kill_sessions_guards_on_start_time_not_the_command(self):
        from workmap import actions
        given = [Session(kind="bg", label="x", mb=1, pids=[9],
                         cmds={9: "npm run dev"}, starts={9: self.OLD})]
        with mock.patch.object(actions, "kill_pids", return_value=1) as kp:
            actions.kill_sessions(given)
        kp.assert_called_once()
        self.assertEqual(kp.call_args.args[0], [9])
        self.assertEqual(kp.call_args.args[1], {9: self.OLD})


class UnreadableTerminalBuildsNoKillList(unittest.TestCase):
    """If the AppleScript query fails, every process looks unowned — including
    the dev server of the tab the user is sitting in."""

    PS = ps_table([
        dict(pid=600, ppid=1, rss_kb=4096, cmd="npm run dev"),
        dict(pid=601, ppid=600, rss_kb=8192,
             cmd="node /Users/x/dev/app/node_modules/.bin/vite"),
    ])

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
            dict(pid=100, ppid=200,
                 cmd="node /Users/x/dev/app/node_modules/.bin/vite"),
            dict(pid=200, ppid=1, cmd="npm run dev"),
        ]
        ps = ps_table(rows)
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
        ps = ps_table([
            dict(pid=100, rss_kb=10240,
                 cmd="/Applications/X.app/Contents/MacOS/X"),
            dict(pid=200, ppid=100, cmd="npm run dev"),
        ])
        self.assertEqual(self._bg(ps), [])

    def test_a_grandchild_of_a_gui_app_is_never_a_leftover(self):
        ps = ps_table([
            dict(pid=100, rss_kb=10240,
                 cmd="/Applications/X.app/Contents/MacOS/X"),
            dict(pid=200, ppid=100, rss_kb=10240,
                 cmd="/opt/homebrew/bin/node helper.js"),
            dict(pid=300, ppid=200, cmd="npm run dev"),
        ])
        self.assertEqual(self._bg(ps), [])

    def test_anything_under_terminal_is_exempt(self):
        ps = ps_table([
            dict(pid=100, rss_kb=10240,
                 cmd="/System/Applications/Utilities/Terminal.app"
                     "/Contents/MacOS/Terminal"),
            dict(pid=200, ppid=100, cmd="npm run dev"),
        ])
        self.assertEqual(self._bg(ps), [],
                         "a process in a Terminal tab is owned, not orphaned")

    def test_a_genuine_orphan_is_still_reported(self):
        ps = ps_table([
            dict(pid=100, rss_kb=10240,
                 cmd="/Applications/X.app/Contents/MacOS/X"),
            dict(pid=400, cmd="npm run dev:web"),
        ])
        found = self._bg(ps)
        self.assertEqual([s.label for s in found], ["npm dev:web"])

    def test_a_process_whose_parent_is_missing_from_ps_is_left_alone(self):
        """`ps` is a snapshot of a moving target, so a parent that exits while
        the listing is being generated leaves its child pointing at a row that
        never gets emitted. The walk up then stops early and finds nothing,
        and "found nothing" used to be read as "nobody has this", which is the
        word for a target. It reads as "could not look" now."""
        ps = ps_table([
            dict(pid=100, rss_kb=10240,
                 cmd="/Applications/X.app/Contents/MacOS/X"),
            dict(pid=400, ppid=399, cmd="npm run dev:web"),
        ])
        self.assertEqual(
            self._bg(ps), [],
            "a process whose ancestry cannot be read is not known to be free")

    def test_a_parent_chain_that_turns_back_on_itself_is_left_alone(self):
        """Two rows each claiming the other as parent. The walk is bounded by
        a seen set so it terminates, and terminating that way is not the same
        as reaching the top."""
        ps = ps_table([
            dict(pid=500, ppid=501, cmd="npm run dev:web"),
            dict(pid=501, ppid=500, cmd="npm run dev:api"),
        ])
        self.assertEqual(self._bg(ps), [])

    def test_a_process_that_is_its_own_parent_is_left_alone(self):
        ps = ps_table([dict(pid=600, ppid=600, cmd="npm run dev:web")])
        self.assertEqual(self._bg(ps), [])

    def test_the_sparing_needs_a_broken_chain_and_not_just_a_deep_one(self):
        """The guard has to cost nothing on a machine whose table is whole,
        or it would quietly stop the tool finding anything at all."""
        ps = ps_table([
            dict(pid=700, ppid=1, cmd="/bin/sleep 1"),
            dict(pid=701, ppid=700, cmd="/bin/sleep 1"),
            dict(pid=702, ppid=701, cmd="npm run dev:web"),
        ])
        self.assertEqual([s.label for s in self._bg(ps)], ["npm dev:web"])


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




class TerminalOwnershipIsDeclared(unittest.TestCase):
    """The emulator's own processes are what make a session somebody's.

    On the Terminal.app driver this worked for free, because Terminal.app is a
    .app bundle and the GUI rule already covered it. That made the protection
    an accident of one driver. terminal.owner_pids() states it, so a driver
    whose emulator is not an app bundle keeps it.
    """

    HOST = ("/System/Applications/Utilities/Terminal.app"
            "/Contents/MacOS/Terminal")

    def test_the_driver_recognises_its_own_processes(self):
        from workmap import terminal
        rows = [
            {"pid": 1, "cmd": self.HOST},
            {"pid": 2, "cmd": "npm run dev"},
        ]
        self.assertEqual(terminal.owner_pids(rows), {1})

    def test_it_reads_the_executable_and_not_the_whole_command_line(self):
        """The fourth outing of the bug this codebase keeps finding.

        `HOST_EXECUTABLE in r["cmd"]` matched any process that merely
        mentioned Terminal's path in an argument, and made that process
        protect its whole subtree. It errs toward protection, so nothing was
        ever killed by it and nothing on the live machine matches it today,
        which is exactly how it survived three rounds of the same fix
        elsewhere.
        """
        from workmap import terminal
        rows = [
            {"pid": 1, "cmd": self.HOST},
            {"pid": 2, "cmd": f"grep -r {self.HOST} /var/log"},
            {"pid": 3, "cmd": f"tail -f /tmp/log --path {self.HOST}"},
            {"pid": 4, "cmd": f"{self.HOST} -psn_0_1234"},
        ]
        self.assertEqual(terminal.owner_pids(rows), {1, 4})

    def test_ownership_holds_even_if_the_gui_rule_stops_covering_it(self):
        """Simulate an emulator that is not an app bundle."""
        from workmap import terminal
        ps = ps_table([
            dict(pid=100, cmd="/opt/homebrew/bin/some-terminal"),
            dict(pid=200, ppid=100, cmd="npm run dev"),
        ])
        with mock.patch.object(terminal, "owner_pids", return_value={100}):
            found = scan_with(ps)
        bg = [s for p in found for s in p.sessions if s.kind == "bg"]
        self.assertEqual(bg, [], "a session in a live terminal is not a leftover")

    def test_without_that_declaration_the_session_would_be_offered_for_killing(self):
        """The failure this prevents, made visible."""
        from workmap import terminal
        ps = ps_table([
            dict(pid=100, cmd="/opt/homebrew/bin/some-terminal"),
            dict(pid=200, ppid=100, cmd="npm run dev"),
        ])
        with mock.patch.object(terminal, "owner_pids", return_value=set()):
            found = scan_with(ps)
        bg = [s for p in found for s in p.sessions if s.kind == "bg"]
        self.assertEqual([s.label for s in bg], ["npm dev"])


class WhatEachClaimIsWorth(unittest.TestCase):
    """One pid can attract two claims, and which it keeps must not depend on
    the order three lines happen to be written in.

    Terminal.app's own process is both a running application and the
    emulator. A tmux server running inside another one's pane is both a
    multiplexer nobody could ask and a pane somebody can reach. Under the flat
    set of pids that preceded this the overlap was invisible and harmless;
    once each claim carries a sentence the desk shows, the wrong one is a
    wrong answer on screen.
    """

    def hold(self, kind):
        return model.Hold(pid=7, kind=kind, why=kind)

    def test_the_one_that_says_more_wins_whichever_arrives_first(self):
        for weaker, stronger in (("app", "window"), ("window", "pane"),
                                 ("multiplexer", "pane"), ("app", "pane")):
            with self.subTest(pair=(weaker, stronger)):
                a, b = self.hold(weaker), self.hold(stronger)
                self.assertEqual(model.strongest(a, b).kind, stronger)
                self.assertEqual(model.strongest(b, a).kind, stronger)

    def test_the_first_claim_on_a_pid_is_kept(self):
        self.assertEqual(model.strongest(None, self.hold("app")).kind, "app")

    def test_every_kind_the_desk_reports_has_a_place_in_that_order(self):
        """A kind nobody ranked would raise from inside a scan."""
        self.assertEqual(len(set(model.SPECIFIC)), len(model.SPECIFIC))
        for kind in model.REPORTABLE_HOLDS:
            self.assertIn(kind, model.SPECIFIC)


class NothingIsOfferedTwice(unittest.TestCase):
    """A window's processes are on the desk, so they are never also an orphan.

    The overlap check in the sweep is what says so, and until this class it
    was covered by nothing: removing it left the suite green. It is the last
    thing standing between "this is a live window" and "this is something to
    quit", and the protection above it is not guaranteed, because whether a
    Terminal process is recognised is the driver's answer and a driver can
    fail. Both tests below stub `owner_pids` empty to make that the case.

    The `pid not in claimed_pids` line further up is an early out rather than
    a second guard, and this deliberately does not claim to cover it: removing
    it changes no answer, because this check refuses the same set again.
    """

    TABS = [{"window_id": 5, "title": "", "tty": "/dev/ttys001",
             "busy": False, "procs": "", "profile": "Basic"}]
    VITE = "node /Users/x/dev/app/node_modules/.bin/vite"

    def desk(self, rows):
        with mock.patch.object(scan, "build_project_index",
                               return_value=index_for(FAKE_ROOT, "app")), \
             mock.patch.object(scan.terminal, "list_terminal_tabs",
                               return_value=self.TABS), \
             mock.patch.object(scan.terminal, "terminal_status",
                               return_value={"ok": True, "reason": ""}), \
             mock.patch.object(scan.terminal, "owner_pids", return_value=set()), \
             mock.patch.object(scan.procs, "run_safe",
                               return_value=ps_table(rows)), \
             mock.patch.object(scan, "footprint_by_pid", return_value={}), \
             mock.patch.object(scan, "cwd_for_pids",
                               side_effect=lambda pids: {p: FAKE_CWD for p in pids}), \
             mock.patch.object(multiplexer, "unix_socket_paths", return_value={}), \
             mock.patch.object(scan, "profile_for", return_value="Basic"):
            return scan.build_projects()

    def kinds(self, rows):
        return sorted(s.kind for p in self.desk(rows) for s in p.sessions)

    def test_a_dev_server_running_in_a_window_is_that_window(self):
        """It is on the tab's tty, so the tab loop has already accounted for
        it. Offering it as well would put the same process on the desk twice,
        once as work you are doing and once as work to quit."""
        rows = [dict(pid=300, ppid=1, tty="ttys001", cmd=self.VITE)]
        self.assertEqual(self.kinds(rows), ["window"])

    def test_and_neither_is_the_tree_it_hangs_off(self):
        """The other guard. A candidate whose descendants include something a
        window already claimed is not a separate thing to quit."""
        rows = [
            dict(pid=100, ppid=1, tty="??", cmd=self.VITE),
            dict(pid=300, ppid=100, tty="ttys001", cmd="/bin/zsh -l"),
        ]
        self.assertEqual(self.kinds(rows), ["window"])


class APsThatSaidNothingIsNotAnIdleMachine(unittest.TestCase):
    """The same guard the Terminal query already has, for the other input.

    Every fact in a scan is derived from `ps`, and run_safe turns a timeout, a
    non-zero exit and an OSError alike into "". Terminal answers fine at the
    time, so the guard that exists does not fire: every tab comes back with no
    processes on it, which draws a desk of windows holding no memory and
    offers nothing to quit. A machine always has processes on it.
    """

    TABS = [{"window_id": 5, "title": "", "tty": "/dev/ttys001",
             "busy": False, "procs": "", "profile": "Basic"}]

    def desk(self, ps_output):
        with mock.patch.object(scan, "build_project_index",
                               return_value=index_for(FAKE_ROOT, "app")), \
             mock.patch.object(scan.terminal, "list_terminal_tabs",
                               return_value=self.TABS), \
             mock.patch.object(scan.terminal, "terminal_status",
                               return_value={"ok": True, "reason": ""}), \
             mock.patch.object(scan.procs, "run_safe", return_value=ps_output), \
             mock.patch.object(scan, "footprint_by_pid", return_value={}), \
             mock.patch.object(scan, "cwd_for_pids",
                               return_value={900: FAKE_CWD}), \
             mock.patch.object(multiplexer, "unix_socket_paths", return_value={}), \
             mock.patch.object(scan, "profile_for", return_value="Basic"):
            return scan.build_projects()

    def test_a_desk_is_not_drawn_from_a_process_table_nobody_could_read(self):
        self.assertEqual(self.desk(""), [],
                         "a window with no memory and no orphans is a lie")

    def test_and_a_readable_one_still_draws_the_desk(self):
        ps = ps_table([dict(pid=900, ppid=1, tty="ttys001", cmd="/bin/zsh -l")])
        self.assertEqual([p.name for p in self.desk(ps)], ["app"])


class APaneIsSomebodysToo(unittest.TestCase):
    """A tmux pane is a session somebody is sitting in that no driver can see.

    tmux and screen daemonise their server to pid 1 and give each pane a pty
    of their own, so a pane is neither on a tty the driver reports nor
    descended from the emulator. Both protections missed at once, and a live
    `vite` in an attached pane was offered for killing. Reproduced on the real
    machine before this existed.

    The claim used to sit on the *server*, which is far more than a pane: a
    server outlives its panes, so everything it had ever started stayed
    claimed for as long as it ran. Reproduced on a private socket: a
    `tmux run-shell -b` job hangs directly off the server, is in no pane, and
    was invisible to the sweep for good. Every case below was measured that
    way before it was written down; the topology is
    server(ppid 1, no tty) -> pane shell(tty) -> vite(tty), beside
    server -> sh -c(no tty) -> vite(no tty) for the run-shell job.
    """

    TMUX = "/opt/homebrew/bin/tmux -L work new-session -d"
    # `tmux list-panes -a` naming pid 200 and nothing else.
    ONE_PANE = "200 0 0 work:0.0\n"
    VITE = "node /Users/x/dev/app/node_modules/.bin/vite"

    def bg(self, ps, **kw):
        return [s for p in scan_with(ps, **kw) for s in p.sessions
                if s.kind == "bg"]

    def test_a_pane_is_not_offered_for_killing(self):
        ps = ps_table([
            dict(pid=100, ppid=1, tty="??", cmd=self.TMUX),
            dict(pid=200, ppid=100, tty="ttys008", cmd="npm run dev"),
        ])
        self.assertEqual(self.bg(ps, tmux=self.ONE_PANE), [],
                         "a process in a live pane is not an orphan")

    def test_and_its_children_are_not_either(self):
        ps = ps_table([
            dict(pid=100, ppid=1, tty="??", cmd=self.TMUX),
            dict(pid=200, ppid=100, tty="ttys008", cmd="/bin/zsh"),
            dict(pid=300, ppid=200, tty="ttys008", cmd=self.VITE),
        ])
        self.assertEqual(self.bg(ps, tmux=self.ONE_PANE), [])

    def test_a_detached_session_holds_exactly_as_an_attached_one_does(self):
        """Surviving the terminal is the whole point of a multiplexer, and
        `tmux attach` reaches a detached session, which is what an orphan
        cannot offer. So attached is read and decides nothing."""
        ps = ps_table([
            dict(pid=100, ppid=1, tty="??", cmd=self.TMUX),
            dict(pid=200, ppid=100, tty="ttys008", cmd="/bin/zsh"),
            dict(pid=300, ppid=200, tty="ttys008", cmd=self.VITE),
        ])
        for attached in ("0", "1"):
            with self.subTest(attached=attached):
                panes = f"200 0 {attached} work:0.0\n"
                self.assertEqual(self.bg(ps, tmux=panes), [])

    def test_a_job_the_server_runs_with_no_pane_is_an_orphan(self):
        """The case server-level ownership hid for as long as tmux ran.

        `tmux run-shell -b` is a direct child of the server with no pane and
        no controlling terminal. Measured on a private socket: pid 1479, ppid
        the server, tty `??`, absent from `list-panes -a`.
        """
        ps = ps_table([
            dict(pid=100, ppid=1, tty="??", cmd=self.TMUX),
            dict(pid=200, ppid=100, tty="ttys008", cmd="/bin/zsh"),
            dict(pid=400, ppid=100, tty="??", cmd=self.VITE),
        ])
        self.assertEqual([s.label for s in self.bg(ps, tmux=self.ONE_PANE)],
                         ["vite"])

    def test_but_what_the_server_is_showing_is_not(self):
        """`tmux display-popup -E <cmd>` is drawn on somebody's screen and is
        in no pane. tmux gives a terminal to what it displays and to nothing
        it merely runs, so the same shape with a tty is still held."""
        ps = ps_table([
            dict(pid=100, ppid=1, tty="??", cmd=self.TMUX),
            dict(pid=200, ppid=100, tty="ttys008", cmd="/bin/zsh"),
            dict(pid=400, ppid=100, tty="ttys009", cmd=self.VITE),
        ])
        self.assertEqual(self.bg(ps, tmux=self.ONE_PANE), [])

    def test_a_server_that_could_not_be_asked_still_holds_everything(self):
        """The fallback, and the reason removing the server claim is safe.

        With no answer from tmux the sweep must be exactly as blind as it was
        before, not less: an unanswered query is not an empty one.
        """
        ps = ps_table([
            dict(pid=100, ppid=1, tty="??", cmd=self.TMUX),
            dict(pid=400, ppid=100, tty="??", cmd=self.VITE),
        ])
        self.assertEqual(self.bg(ps, tmux=""), [])

    def test_the_desk_is_told_why_it_is_not_showing_them(self):
        """"Nothing here" and "something has it" used to read the same."""
        ps = ps_table([
            dict(pid=100, ppid=1, tty="??", cmd=self.TMUX),
            dict(pid=200, ppid=100, tty="ttys008", cmd="/bin/zsh"),
            dict(pid=300, ppid=200, tty="ttys008", cmd=self.VITE),
        ])
        held = []
        scan_with(ps, tmux=self.ONE_PANE, held=held)
        self.assertEqual([(h.kind, h.why) for h in held],
                         [("pane", "open in tmux work:0.0")])

        held = []
        scan_with(ps, tmux="", held=held)
        self.assertEqual([h.kind for h in held], ["multiplexer"])
        self.assertIn("could not say", held[0].why)

    def test_when_the_multiplexer_is_gone_they_are_orphans_again(self):
        """The rule protects a live server, not the word tmux."""
        ps = ps_table([
            dict(pid=300, ppid=1, tty="ttys008", cmd=self.VITE),
        ])
        self.assertEqual([s.label for s in self.bg(ps)], ["vite"])

    def test_it_reads_the_executable_not_a_substring(self):
        """`screencapture` is not `screen`."""
        from workmap.model import is_multiplexer
        self.assertTrue(is_multiplexer("/usr/bin/screen -S build"))
        self.assertFalse(is_multiplexer("/usr/sbin/screencapture -x out.png"))
        self.assertFalse(is_multiplexer("npm run dev --reporter=tmux"))

    def test_a_subcommand_does_not_hide_the_executable(self):
        """`tmux new-session -d` is how a server is usually started.

        The executable was read as everything before the first flag, and a
        subcommand carries no leading dash, so the name came out
        "new-session" and the whole server was not a multiplexer at all. Every
        pane under it was offered for killing.
        """
        from workmap.model import multiplexer_name
        for cmd in ("tmux new-session -d -s work",
                    "/opt/homebrew/bin/tmux new-session",
                    "screen -S build",
                    "/usr/bin/SCREEN -d -m -S build /bin/zsh",
                    "/Users/ada smith/bin/tmux -L work"):
            with self.subTest(cmd=cmd):
                self.assertIn(multiplexer_name(cmd), ("tmux", "screen"), cmd)
        for cmd in ("npm run dev --reporter=tmux", "/usr/sbin/screencapture -x",
                    "node /x/tmux/index.js"):
            with self.subTest(cmd=cmd):
                self.assertEqual(multiplexer_name(cmd), "", cmd)


class UnsupportedHost(unittest.TestCase):
    def test_another_emulator_is_named_rather_than_shown_as_empty(self):
        from workmap import terminal
        with mock.patch.dict(os.environ, {"TERM_PROGRAM": "iTerm.app"}):
            self.assertIn("iTerm.app", terminal.unsupported_host())

    def test_the_supported_host_says_nothing(self):
        from workmap import terminal
        with mock.patch.dict(os.environ,
                             {"TERM_PROGRAM": apple_terminal.HOST_TERM_PROGRAM}):
            self.assertEqual(terminal.unsupported_host(), "")

    def test_an_unset_variable_is_not_treated_as_a_mismatch(self):
        from workmap import terminal
        env = {k: v for k, v in os.environ.items() if k != "TERM_PROGRAM"}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(terminal.unsupported_host(), "")


class WindowsAreNotSkippedForHavingOurNameInThem(unittest.TestCase):
    """A Terminal window vanished off the desk if "workmap" appeared anywhere
    in what was running on it.

    Found by building a staging script for the README screenshots: it puts its
    fake projects under a directory called `workmap-staged-desk`, so every dev
    server it launched carried that string in argv, and every one of their
    windows was silently dropped as though it were the workmap desk itself.

    It is the same substring-matching mistake that once had ChatGPT.app's
    renderer classified as codex and SIGKILLed on a loop, still living in the
    scanner after it had been fixed in the classifier. `_is_self` reads path
    segments, which is why it is the thing to ask.
    """

    def window(self, cmd: str):
        """One Terminal window with `cmd` running on its tty."""
        ps = ps_table([
            dict(pid=900, ppid=1, rss_kb=4096, tty="ttys001",
                 cmd="login -pf someone"),
            dict(pid=901, ppid=900, rss_kb=200000, tty="ttys001", cmd=cmd),
        ])
        tabs = [{"window_id": 5, "title": "proj", "tty": "/dev/ttys001",
                 "busy": False, "procs": "", "profile": "Basic"}]
        with mock.patch.object(scan, "build_project_index",
                               return_value=index_for(FAKE_ROOT, "app")), \
             mock.patch.object(scan.terminal, "list_terminal_tabs",
                               return_value=tabs), \
             mock.patch.object(scan.terminal, "terminal_status",
                               return_value={"ok": True, "reason": ""}), \
             mock.patch.object(scan.procs, "run_safe", return_value=ps), \
             mock.patch.object(scan, "footprint_by_pid", return_value={}), \
             mock.patch.object(scan, "cwd_for_pids",
                               return_value={901: FAKE_CWD}), \
             mock.patch.object(scan, "cwd_for_pid", return_value=FAKE_CWD), \
             mock.patch.object(scan, "profile_for", return_value="Basic"):
            projects = scan.build_projects()
        return [s for p in projects for s in p.sessions if s.kind == "window"]

    def test_a_dev_server_under_a_path_containing_workmap(self):
        windows = self.window(
            "/usr/bin/python3 /tmp/workmap-staged-desk/acme-web/"
            "node_modules/.bin/astro")
        self.assertEqual(len(windows), 1,
                         "the window was dropped for having our name in a path")

    def test_a_project_of_your_own_called_workmap_ui(self):
        windows = self.window(
            "node /Users/someone/dev/workmap-ui/node_modules/.bin/vite")
        self.assertEqual(len(windows), 1)

    def test_the_desk_window_itself_is_still_skipped(self):
        """The other half. This is what the check is for."""
        for cmd in ("/Users/someone/.local/bin/workmap",
                    "/opt/homebrew/bin/python3 -m workmap.cli",
                    "python3 share/workmap/tui.py"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.window(cmd), [],
                                 "workmap put its own desk on the desk")

    def test_a_project_of_your_own_called_exactly_workmap(self):
        """The third outing of the same mistake. `workmap` is a project
        directory on the machine this was written on, so its own dev servers
        carried our name in their path: the window went off the desk and the
        server could never be swept."""
        cmd = ("node /Users/someone/dev/workmap/node_modules/.bin/vite")
        self.assertEqual(len(self.window(cmd)), 1,
                         "dropped for working in a directory called workmap")

    def test_and_that_dev_server_can_be_swept_like_any_other(self):
        from workmap.model import classify_cmd
        self.assertEqual(
            classify_cmd("node /Users/someone/dev/workmap/node_modules/.bin/vite"),
            "vite")

    def test_naming_us_in_an_argument_is_not_being_us(self):
        from workmap.model import is_self_process
        self.assertFalse(is_self_process(
            "npm run dev --prefix /Users/someone/dev/workmap"))
        self.assertTrue(is_self_process("/Users/someone/.local/bin/workmap"))


class ThePsColumnsAreReadInTheOrderTheyAreAsked(unittest.TestCase):
    """The format string and the parser are two halves of one agreement.

    A canned `ps` line cannot check that agreement: a test that hands the
    parser a string in the column order the parser expects passes whatever
    the format string has since been changed to ask for. Reordering
    `_PS_FORMAT` breaks every figure in the tool and no stubbed test notices.

    So this reads the real table, which it is allowed to do because reading
    it changes nothing, and checks the one row it can verify from the inside.
    """

    def test_our_own_row_is_the_row_we_know_we_are(self):
        rows, _ = procs.process_snapshot()
        self.assertTrue(rows, "ps answered nothing at all")
        mine = next((r for r in rows if r["pid"] == os.getpid()), None)
        self.assertIsNotNone(mine, "our own process is not in the table")
        self.assertEqual(mine["ppid"], os.getppid(),
                         "the parent column is not the parent")
        self.assertIn("python", mine["cmd"].lower())
        self.assertGreater(mine["rss_kb"], 0)
        self.assertRegex(mine["started"], r"^[A-Z][a-z]{2} [A-Z][a-z]{2} \d")

    def test_it_sees_processes_with_no_controlling_terminal(self):
        """Without `-x`, `ps` shows only what is attached to this terminal.
        Everything the tool exists to find outlived its tab and has none."""
        rows, _ = procs.process_snapshot()
        self.assertTrue([r for r in rows if not r["tty"]],
                        "nothing without a controlling terminal was seen")
        self.assertGreater(len(rows), 20, "the table is implausibly short")

    def test_the_parent_map_agrees_with_the_rows(self):
        rows, kids = procs.process_snapshot()
        mine = next(r for r in rows if r["pid"] == os.getpid())
        self.assertIn(os.getpid(), kids.get(mine["ppid"], []))


class ReadingTheNumbersOffTheMachine(unittest.TestCase):
    """`top`, `lsof` and the kill-time `ps`, on the shapes they really emit."""

    def test_a_falling_memory_figure_is_still_a_number(self):
        """top marks a process whose footprint is moving with a trailing + or
        -. Keeping the marker makes float() raise and the whole row is
        dropped, so a busy process reports no memory at all."""
        self.assertEqual(procs._parse_size_kb("26M"), 26 * 1024)
        self.assertEqual(procs._parse_size_kb("26M-"), 26 * 1024)
        self.assertEqual(procs._parse_size_kb("26M+"), 26 * 1024)

    def test_a_top_row_that_is_not_a_process_is_skipped(self):
        raw = ("Processes: 700 total, 3 running\n"
               "PID    MEM\n"
               "totals 999M\n"
               "4242   26M\n")
        with mock.patch.object(procs, "run_partial", return_value=raw):
            self.assertEqual(procs.footprint_by_pid(), {4242: 26 * 1024})

    def test_the_kill_time_ps_survives_a_line_that_is_not_a_row(self):
        raw = ("ps: some warning about a pid\n"
               " 4242 Sun Jul 26 09:00:00 2026\n")
        with mock.patch.object(procs, "run_partial", return_value=raw):
            self.assertEqual(procs.current_starts([4242]),
                             {4242: "Sun Jul 26 09:00:00 2026"})

    def sent_to_lsof(self, call, pids):
        seen = {}

        def fake(cmd, **kw):
            seen["cmd"] = cmd
            return ""

        with mock.patch.object(procs, "run_partial", side_effect=fake):
            call(pids)
        return seen.get("cmd", [])

    def test_the_working_directory_query_asks_for_both_conditions(self):
        """Without `-a`, lsof ORs its selections: every open file of those
        pids, plus every process holding a cwd. The first `n` line then
        answers for something that is not the working directory."""
        cmd = self.sent_to_lsof(procs.cwd_for_pids, [11, 22])
        self.assertIn("-a", cmd)
        self.assertIn("-d", cmd)
        self.assertIn("cwd", cmd)

    def test_neither_query_ever_asks_about_pid_zero(self):
        """`lsof -p 0` is not a question about a process."""
        for call in (procs.cwd_for_pids, procs.unix_socket_paths):
            with self.subTest(call=call.__name__):
                cmd = self.sent_to_lsof(call, [0, 22])
                self.assertIn("22", cmd)
                self.assertNotIn("0,22", cmd)
                self.assertNotIn("0", [c for c in cmd if c == "0"])

    def test_one_socket_on_several_descriptors_is_reported_once(self):
        """lsof prints a line per descriptor, so a server listening on one
        path comes back several times and would be asked several times."""
        raw = "p900\nn/tmp/tmux-501/default\nn/tmp/tmux-501/default\n"
        with mock.patch.object(procs, "run_partial", return_value=raw):
            self.assertEqual(procs.unix_socket_paths([900]),
                             {900: ["/tmp/tmux-501/default"]})

    def test_a_socket_that_is_not_a_path_is_not_offered_as_one(self):
        raw = "p900\nn->0xcfedb109393bb6a6\nn/tmp/tmux-501/default\n"
        with mock.patch.object(procs, "run_partial", return_value=raw):
            self.assertEqual(procs.unix_socket_paths([900]),
                             {900: ["/tmp/tmux-501/default"]})

    def test_run_safe_absorbs_a_command_that_failed(self):
        """It is what keeps a missing or unhappy tool from ending the scan
        with a traceback where the desk should be."""
        for boom in (procs.subprocess.CalledProcessError(1, "x"),
                     procs.subprocess.TimeoutExpired("x", 1),
                     OSError("no such tool")):
            with self.subTest(error=type(boom).__name__):
                with mock.patch.object(procs, "run", side_effect=boom):
                    self.assertEqual(procs.run_safe(["x"], default="fell back"),
                                     "fell back")


if __name__ == "__main__":
    unittest.main(verbosity=2)
