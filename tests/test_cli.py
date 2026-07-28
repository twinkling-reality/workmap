#!/usr/bin/env python3
"""Argument handling.

The CLI is the surface a shell function drives, so a traceback here is not a
cosmetic problem: `work` captures stdout and a Python stack trace on stderr is
what the user gets instead of a project. Nothing here touches Terminal or a
real process; anything that would scan the desk is patched out.
"""
from __future__ import annotations

import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import _helpers  # noqa: F401  (path setup, state redirect)

from workmap import cli, config


def run(*argv) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


class FlagsWithoutValues(unittest.TestCase):
    """A flag typed with nothing after it is how people find out what it wants.

    Every one of these used to read past the end of argv and print a traceback.
    """

    def test_flag_value_never_reads_past_the_end(self):
        self.assertEqual(cli.flag_value(["a", "--name"], "--name", "work"),
                         "work")
        self.assertEqual(cli.flag_value(["a", "--name", "x"], "--name"), "x")
        self.assertEqual(cli.flag_value(["a"], "--name", "work"), "work")

    def test_shell_init_with_a_bare_name_flag(self):
        code, out, err = run("shell-init", "zsh", "--name")
        self.assertEqual(code, 0)
        self.assertIn("work() {", out)
        self.assertNotIn("Traceback", err)

    def test_agent_with_a_bare_command_flag(self):
        for argv in (("agent", "--command"), ("agent", "x", "--command")):
            with self.subTest(argv=argv):
                code, out, err = run(*argv)
                self.assertEqual(code, 0)
                self.assertNotIn("Traceback", err)

    def test_shell_init_name_is_not_mistaken_for_the_shell(self):
        """`shell-init --name proj` must not read "proj" as the shell."""
        code, out, err = run("shell-init", "--name", "proj")
        self.assertEqual(code, 0, err)
        self.assertIn("proj() {", out)


class TheEntryPointReadsWhatTheBinaryIsGiven(unittest.TestCase):
    """`main(argv=None)` falls back to `sys.argv[1:]`, and every test in this
    file passes argv explicitly, so the line that decides what a subcommand
    even is was executed by nothing.

    The installed console script calls `main()` with no arguments. Reading
    `sys.argv` instead of `sys.argv[1:]` makes the program's own name the
    subcommand, which turns every real invocation into "no such project" and
    leaves the whole suite green.
    """

    def test_the_subcommand_comes_after_the_program_name(self):
        out = io.StringIO()
        with mock.patch.object(cli.sys, "argv", ["workmap", "projects"]), \
             mock.patch.object(cli.config, "project_dirs",
                               return_value=[("acme-api", Path("/x/acme-api"))]), \
             redirect_stdout(out), redirect_stderr(io.StringIO()):
            code = cli.main()
        self.assertEqual(code, 0)
        self.assertEqual(out.getvalue().split(), ["acme-api"])

    def test_the_program_name_is_never_taken_as_the_argument(self):
        """`workmap path acme-api` must print acme-api's directory, not go
        looking for a project called `workmap`."""
        out = io.StringIO()
        with mock.patch.object(cli.sys, "argv",
                               ["workmap", "path", "acme-api"]), \
             mock.patch.object(cli.config, "project_path",
                               side_effect=lambda n: Path("/x") / n), \
             redirect_stdout(out), redirect_stderr(io.StringIO()):
            code = cli.main()
        self.assertEqual(code, 0)
        self.assertEqual(out.getvalue().strip(), "/x/acme-api")

    def test_an_explicit_argv_still_wins_over_the_real_one(self):
        """Which is what keeps every other test in this file honest."""
        out = io.StringIO()
        with mock.patch.object(cli.sys, "argv", ["workmap", "projects"]), \
             mock.patch.object(cli.config, "project_path",
                               side_effect=lambda n: Path("/x") / n), \
             redirect_stdout(out), redirect_stderr(io.StringIO()):
            code = cli.main(["path", "beta"])
        self.assertEqual(code, 0)
        self.assertEqual(out.getvalue().strip(), "/x/beta")


class UnknownWords(unittest.TestCase):
    """A bare word means a project. A near-miss on a command means a typo.

    Telling them apart matters for more than politeness: the project reading
    costs a full desk scan, about a second of AppleScript, and it used to be
    paid on every mistyped command before reporting a message that never
    mentioned commands at all.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        (root / "acme-api").mkdir()
        patcher = mock.patch.object(config, "ROOTS", [root])
        patcher.start()
        self.addCleanup(patcher.stop)
        # Any scan reaching the OS is a failure of the routing being tested.
        scan = mock.patch.object(cli.scan, "build_projects",
                                 side_effect=AssertionError("scanned the desk"))
        scan.start()
        self.addCleanup(scan.stop)

    def test_a_mistyped_command_is_named_as_one(self):
        code, out, err = run("lst")
        self.assertEqual(code, 1)
        self.assertIn("list", err)

    def test_a_mistyped_command_does_not_scan_the_desk(self):
        run("kil")          # the patched scan raises if this is reached
        run("organise")
        run("projcts")

    def test_an_unknown_option_says_so(self):
        code, out, err = run("--nope")
        self.assertEqual(code, 1)
        self.assertIn("--help", err)

    def test_a_name_that_looks_like_a_project_is_still_worth_a_scan(self):
        """A word that is not near any command is a project name, and it can
        be a project with live windows that has no directory under a root (a
        session sitting somewhere else on disk). That is only knowable from a
        scan, so this one does pay for it."""
        with mock.patch.object(cli.scan, "build_projects", return_value=[]):
            code, out, err = run("acme-apy")
        self.assertEqual(code, 1)
        self.assertIn("acme-api", err, "should suggest the real project")


class ACommandWithItsArgumentLeftOff(unittest.TestCase):
    """`workmap paint` used to answer "Did you mean `workmap paint`?".

    Every command that needs an argument fell through to the branch that
    reads a bare word as a project name, where difflib matched the word
    against itself and suggested back the thing that had just been typed.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        (root / "acme-api").mkdir()
        patcher = mock.patch.object(config, "ROOTS", [root])
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_it_says_what_is_missing_and_shows_the_shape(self):
        for cmd in ("paint", "path", "organize", "title"):
            with self.subTest(cmd=cmd):
                code, out, err = run(cmd)
                self.assertEqual(code, 1)
                self.assertIn(f"workmap {cmd} acme-api", err)

    def test_it_never_suggests_the_word_just_typed(self):
        for cmd in ("paint", "path", "organize", "title", "version"):
            with self.subTest(cmd=cmd):
                _, out, err = run(cmd)
                self.assertNotIn(f"Did you mean `workmap {cmd}`", out + err)

    def test_version_is_a_word_as_well_as_a_flag(self):
        code, out, err = run("version")
        self.assertEqual(code, 0)
        self.assertIn("workmap ", out)


class ANameThatIsNotOne(unittest.TestCase):
    """`kill` was the one name-taking command that did not check.

    An unknown project read exactly like a project with nothing to quit: a
    calm success sentence and exit 0, which is a false all-clear and a lie to
    any script testing the status.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        (root / "acme-api").mkdir()
        patcher = mock.patch.object(config, "ROOTS", [root])
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_an_unknown_project_is_not_reported_as_clean(self):
        with mock.patch.object(cli.scan, "build_projects", return_value=[]):
            code, out, err = run("kill", "-n", "acme-apy")
        self.assertEqual(code, 1)
        self.assertIn("acme-api", err, "should suggest the real project")
        self.assertNotIn("nothing to quit", out.lower())

    def test_a_project_on_the_desk_with_no_directory_still_counts(self):
        """A session can be running somewhere that is not under a root."""
        from _helpers import proj
        with mock.patch.object(cli.scan, "build_projects",
                               return_value=[proj("elsewhere")]), \
             mock.patch.object(cli.scan, "background_sessions", return_value=[]):
            code, out, err = run("kill", "-n", "elsewhere")
        self.assertEqual(code, 0)
        self.assertIn("nothing to quit", out.lower())

    def test_an_unknown_agent_is_not_written_to_the_config(self):
        with mock.patch.object(cli.config, "set_default_agent") as wrote:
            code, out, err = run("agent", "clod")
        self.assertEqual(code, 1)
        wrote.assert_not_called()
        self.assertIn("clod", err)


class ScanOnce(unittest.TestCase):
    """Building the map costs about a second, so no command may pay twice.

    For `kill` it is not only about the second: describing what is about to be
    signalled from a different scan than the one being signalled means printing
    one set of processes and quitting another, which is exactly what
    kill_sessions() takes its sessions by argument to prevent.
    """

    def test_kill_scans_exactly_once(self):
        from workmap.model import Project, Session
        session = Session(kind="bg", label="vite", mb=90, pids=[4242],
                          cmds={4242: "node vite"}, starts={4242: "t"})
        desk = [Project(name="api", path=None, sessions=[session])]
        with mock.patch.object(cli.scan, "build_projects",
                               return_value=desk) as scan_, \
             mock.patch.object(cli.actions, "kill_pids", return_value=0):
            code, out, _ = run("kill", "-n")
        self.assertEqual(code, 0)
        self.assertEqual(scan_.call_count, 1)

    def test_kill_names_the_processes_from_that_same_scan(self):
        from workmap.model import Project, Session
        session = Session(kind="bg", label="vite", mb=90, pids=[4242],
                          cmds={4242: "node /p/node_modules/.bin/vite"},
                          starts={4242: "t"})
        desk = [Project(name="api", path=None, sessions=[session])]
        with mock.patch.object(cli.scan, "build_projects", return_value=desk):
            code, out, _ = run("kill", "-n")
        self.assertIn("4242", out)
        self.assertIn("node /p/node_modules/.bin/vite", out)
        self.assertIn("Nothing was signalled", out)

    def test_nothing_to_quit_says_so_without_a_kill(self):
        with mock.patch.object(cli.scan, "build_projects", return_value=[]), \
             mock.patch.object(cli.actions, "kill_background",
                               side_effect=AssertionError("killed nothing")):
            code, out, _ = run("kill")
        self.assertEqual(code, 0)
        self.assertIn("nothing to quit", out)


class PaintDoesNotInventProjects(unittest.TestCase):
    """`paint` remembers the colour, so it writes to the settings file.

    A name that is not a project was stored as though someone had chosen a
    colour for it, and the file collected every mistyped name. Found by
    reading a real settings file after an afternoon of testing and seeing
    thirteen entries that were not projects.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        (root / "acme-api").mkdir()
        patcher = mock.patch.object(config, "ROOTS", [root])
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_real_project_is_painted(self):
        with mock.patch.object(cli.actions, "paint_project",
                               return_value="Ocean") as paint:
            code, out, _ = run("paint", "acme-api")
        self.assertEqual(code, 0)
        paint.assert_called_once_with("acme-api")
        self.assertIn("Ocean", out)

    def test_a_name_that_is_not_a_project_writes_nothing(self):
        with mock.patch.object(cli.actions, "paint_project",
                               side_effect=AssertionError("wrote config")):
            code, out, err = run("paint", "acme-apy")
        self.assertEqual(code, 1)
        self.assertIn("acme-api", err, "should suggest the real one")


class ProjectHelp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for name in ("acme-api", "acme-web", "marketing-site"):
            (self.root / name).mkdir()

    def message(self, name: str) -> str:
        with mock.patch.object(config, "ROOTS", [self.root]):
            return cli.print_no_such_project(name)

    def test_a_typo_gets_a_suggestion(self):
        self.assertIn("acme-api", self.message("acme-apy"))

    def test_a_fragment_matches_by_substring(self):
        self.assertIn("acme-api", self.message("acme"))

    def test_an_unrecognisable_name_lists_what_there_is(self):
        text = self.message("zzzzz")
        self.assertIn("acme-api", text)
        self.assertIn("marketing-site", text)

    def test_it_always_says_what_to_type_next(self):
        for name in ("acme-apy", "acme", "zzzzz"):
            self.assertIn("work", self.message(name))


class HelpAndVersion(unittest.TestCase):
    def test_help_lists_every_command_it_answers_to(self):
        code, out, _ = run("--help")
        self.assertEqual(code, 0)
        for command in cli.COMMANDS:
            if command in ("help", "version"):
                continue
            self.assertIn(command, out, f"--help never mentions {command}")

    def test_version_prints_the_package_version(self):
        from workmap import __version__
        code, out, _ = run("--version")
        self.assertEqual(code, 0)
        self.assertIn(__version__, out)




class NotAMac(unittest.TestCase):
    """macOS is three dependencies, not a packaging label.

    The driver seam makes the terminal half pluggable, but procs.py measures
    memory with `top -l 1` for phys_footprint, `vm_stat` and
    `sysctl vm.swapusage`, and is_gui_app() is a statement about `.app`
    bundles. None of those mean anything elsewhere.

    Before this, every command degraded quietly to an empty desk and told the
    reader to open System Settings > Privacy & Security > Automation, which
    does not exist on their computer, and exited 0.
    """

    def elsewhere(self, argv):
        with mock.patch.object(cli.sys, "platform", "linux"):
            return run(*argv)

    def test_it_says_so_plainly(self):
        code, out, err = self.elsewhere(["list"])
        self.assertEqual(code, 1)
        self.assertIn("only runs on macOS", err)
        self.assertIn("linux", err, "name the platform they are actually on")

    def test_it_does_not_send_them_to_a_settings_pane_they_do_not_have(self):
        for argv in (["list"], ["kill"], ["kill", "-n"], ["titles"],
                     ["organize-all"], ["projects"], []):
            with self.subTest(argv=argv):
                _, out, err = self.elsewhere(argv)
                said = out + err
                self.assertNotIn("System Settings", said)
                self.assertNotIn("Automation", said)

    def test_nothing_is_read_and_nothing_is_signalled(self):
        with mock.patch.object(cli.sys, "platform", "linux"), \
             mock.patch.object(cli.scan, "build_projects",
                               side_effect=AssertionError("scanned")), \
             mock.patch.object(cli.actions, "kill_background",
                               side_effect=AssertionError("signalled")):
            for argv in (["list"], ["kill"], ["kill", "-n"], []):
                self.assertEqual(run(*argv)[0], 1, argv)

    def test_help_and_version_still_answer_anywhere(self):
        """Someone who has just installed the wrong thing should be able to
        find out what it was."""
        for argv in (["--help"], ["--version"]):
            with self.subTest(argv=argv):
                code, out, _ = self.elsewhere(argv)
                self.assertEqual(code, 0)
                self.assertTrue(out.strip())

    def test_on_a_mac_it_gets_out_of_the_way(self):
        with mock.patch.object(cli.sys, "platform", "darwin"):
            self.assertEqual(cli.unsupported_platform(), "")


class TheTextViewLinesUpItsColumns(unittest.TestCase):
    """`workmap list` put each session's RAM nine places right of its
    project's, and of the RAM heading above both, because the "orphaned" tag
    had a column of its own. The one column the eye follows down the page did
    not line up with itself."""

    SNAP = {
        "mem": {"free_mb": 100, "swap_mb": "1000"},
        "tracked_mb": 900, "profiles": [],
        "terminal": {"ok": True, "reason": "", "fix": ""},
        "projects": [{
            "name": "seorak", "mb": 900, "profile": "Homebrew",
            "hidden_count": 0, "hidden_sessions": [],
            "sessions": [
                {"kind": "window", "label": "Redesign the bottom bar", "mb": 700},
                {"kind": "bg", "label": "npm dev:worker", "mb": 200},
                {"kind": "bg", "label": "an orphan label long enough that it "
                                        "has to be cut short", "mb": 1},
            ]}]}

    def printed(self):
        out = io.StringIO()
        with mock.patch.object(cli.scan, "snapshot", return_value=self.SNAP), \
             mock.patch.object(cli.terminal, "unsupported_host", return_value=""), \
             mock.patch.object(cli, "roots_advice", return_value=""), \
             redirect_stdout(out):
            cli.print_list()
        return out.getvalue().splitlines()

    def test_every_size_ends_in_the_same_column(self):
        rows = [l for l in self.printed()
                if l.rstrip().endswith(("M", "G")) and "swap" not in l]
        ends = {len(l.rstrip()) for l in rows}
        self.assertEqual(len(ends), 1, f"the RAM column drifted: {sorted(ends)}")

    def test_the_heading_sits_over_it(self):
        lines = self.printed()
        head = next(l for l in lines if "RAM" in l and "PROJECT" in l)
        row = next(l for l in lines if l.strip().startswith("npm dev:worker"))
        self.assertEqual(head.index("RAM") + 3, len(row.rstrip()))

    def test_the_tag_is_never_the_part_that_gets_cut(self):
        long_row = next(l for l in self.printed() if "…" in l)
        self.assertIn("· orphaned", long_row)

    def test_a_window_row_carries_no_tag(self):
        row = next(l for l in self.printed() if "Redesign" in l)
        self.assertNotIn("orphaned", row)


def two_project_desk(alpha_sessions=None, beta_sessions=None):
    """Two projects with orphans on each, which is the whole point.

    Every kill fixture in this suite put its orphans on one project, so
    `background_sessions("api")` and `background_sessions(None)` returned the
    same list and no test could tell a kill scoped to one project from a kill
    across the desk. `actions.kill_background` was pinned against that after
    it was found; the CLI layer that passes the name down to it was not, so
    dropping the name here still went unnoticed.
    """
    from workmap.model import Project, Session
    if alpha_sessions is None:
        alpha_sessions = [Session(kind="bg", label="vite", mb=90, pids=[111],
                                  cmds={111: "node vite alpha"},
                                  starts={111: "t"})]
    if beta_sessions is None:
        beta_sessions = [Session(kind="bg", label="next", mb=50, pids=[222],
                                 cmds={222: "node next beta"},
                                 starts={222: "t"})]
    return [Project(name="alpha", path=None, sessions=alpha_sessions),
            Project(name="beta", path=None, sessions=beta_sessions)]


def recording_kill(pids, expected, *, dry_run=False, outcomes=None):
    """Stand in for the one function that signals, and report what it was
    given so the caller's summary has something real to describe."""
    for pid in pids:
        outcomes.append({"pid": pid, "signal": "SIGTERM",
                         "result": "dry-run" if dry_run else "sent"})
    return 0 if dry_run else len(pids)


class KillActsOnTheProjectYouNamed(unittest.TestCase):
    """`workmap kill <project>` at the CLI, not at the actions layer.

    The dangerous mutations here are the ones that widen the scope: the report
    is built from one scan and the signal sent from another, or the name is
    read and then not passed on. Both leave a command that prints a plausible
    summary while signalling another project's processes.
    """

    def test_the_name_you_typed_is_the_name_that_is_signalled(self):
        desk = two_project_desk()
        with mock.patch.object(cli.scan, "build_projects", return_value=desk), \
             mock.patch.object(cli.actions, "kill_background",
                               return_value={"sessions": 1, "pids": 1, "mb": 90,
                                             "outcomes": []}) as killed:
            code, out, _ = run("kill", "alpha")
        self.assertEqual(code, 0)
        killed.assert_called_once()
        self.assertEqual(killed.call_args.args[0], "alpha",
                         "the project named was not the project killed")

    def test_a_project_with_nothing_to_quit_is_not_told_about_another_one(self):
        """The report and the kill have to be the same question. Built from a
        scan of every project, `workmap kill alpha` finds beta's orphans,
        decides there is something to do, and reports on a kill of nothing."""
        desk = two_project_desk(alpha_sessions=[])
        with mock.patch.object(cli.scan, "build_projects", return_value=desk), \
             mock.patch.object(cli.actions, "kill_background",
                               side_effect=AssertionError("signalled anyway")):
            code, out, _ = run("kill", "alpha")
        self.assertEqual(code, 0)
        self.assertIn("nothing to quit", out)
        self.assertIn("on alpha", out)
        self.assertNotIn("222", out, "named another project's process")

    def test_only_the_named_project_is_named_and_signalled(self):
        desk = two_project_desk()
        with mock.patch.object(cli.scan, "build_projects", return_value=desk), \
             mock.patch.object(cli.actions, "kill_pids",
                               side_effect=recording_kill):
            code, out, _ = run("kill", "alpha")
        self.assertEqual(code, 0)
        self.assertIn("111", out)
        self.assertIn("node vite alpha", out)
        self.assertNotIn("222", out, "signalled beta's process too")
        self.assertNotIn("node next beta", out)

    def test_quitting_everything_still_reaches_every_project(self):
        """The other half of the same property: a scope that is too narrow is
        a command that silently does less than it says."""
        desk = two_project_desk()
        with mock.patch.object(cli.scan, "build_projects", return_value=desk), \
             mock.patch.object(cli.actions, "kill_pids",
                               side_effect=recording_kill):
            code, out, _ = run("kill")
        self.assertEqual(code, 0)
        self.assertIn("111", out)
        self.assertIn("222", out)
        self.assertIn("across every project", out)

    def test_a_real_kill_says_it_quit_them(self):
        desk = two_project_desk()
        with mock.patch.object(cli.scan, "build_projects", return_value=desk), \
             mock.patch.object(cli.actions, "kill_pids",
                               side_effect=recording_kill):
            code, out, _ = run("kill", "alpha")
        self.assertIn("Quit ", out)
        self.assertNotIn("Would quit", out, "a real kill reported as a dry run")
        self.assertNotIn("Nothing was signalled", out)
        self.assertIn("`workmap log` reads it back", out)

    def test_a_dry_run_says_it_would_and_signals_nothing(self):
        desk = two_project_desk()
        with mock.patch.object(cli.scan, "build_projects", return_value=desk), \
             mock.patch.object(cli.actions, "kill_pids",
                               side_effect=recording_kill) as killer:
            code, out, _ = run("kill", "-n", "alpha")
        self.assertIn("Would quit", out)
        self.assertIn("Nothing was signalled", out)
        self.assertNotIn("`workmap log` reads it back", out)
        self.assertTrue(killer.call_args.kwargs["dry_run"],
                        "-n reached the signal as a real kill")

    def test_a_pid_that_was_not_signalled_says_why(self):
        """The list is consent, so a line that quietly did nothing has to say
        so. Inverting this guard prints the explanation for the ones that
        worked and stays silent about the ones that did not."""
        def refuse(pids, expected, *, dry_run=False, outcomes=None):
            outcomes.append({"pid": 111, "signal": "", "result": "protected"})
            return 0
        desk = two_project_desk()
        with mock.patch.object(cli.scan, "build_projects", return_value=desk), \
             mock.patch.object(cli.actions, "kill_pids", side_effect=refuse):
            code, out, _ = run("kill", "alpha")
        self.assertIn("protected", out)


def fake_snapshot(ok=True, held="", projects=None):
    """A snapshot dict in the shape scan.snapshot() returns one."""
    if projects is None:
        projects = [{
            "name": "alpha", "mb": 200, "profile": "Ocean",
            "sessions": [{"kind": "bg", "label": "npm dev", "mb": 120},
                         {"kind": "window", "label": "editing", "mb": 80}],
            "hidden_sessions": [], "hidden_count": 0,
        }]
    return {
        "mem": {"free_mb": 1024, "swap_mb": "0.00"},
        "terminal": {"ok": ok,
                     "reason": "" if ok else "Terminal isn't running",
                     "fix": "" if ok else "Open Terminal."},
        "tracked_mb": 200,
        "profiles": [],
        "projects": projects,
        "held": held,
    }


class TheAgentList(unittest.TestCase):
    """`workmap agent` with no argument. The README tells you to switch one
    off by setting it to `""`, so the list has to say that is what happened."""

    def show(self, agents):
        with mock.patch.object(cli.config, "configured_agents",
                               return_value=agents), \
             mock.patch.object(cli.config, "available_agents",
                               return_value={k: v for k, v in agents.items()
                                             if v == "installed"}), \
             mock.patch.object(cli.config, "default_agent",
                               return_value="none"):
            out = io.StringIO()
            with redirect_stdout(out):
                cli.print_agents()
            return out.getvalue()

    def test_an_agent_you_turned_off_is_not_called_missing(self):
        """It is on the machine or it is not, and that is a different fact
        from whether you asked for it."""
        body = self.show({"claude": "", "codex": "installed"})
        line = next(l for l in body.splitlines() if "claude" in l)
        self.assertIn("turned off", line)
        self.assertNotIn("not installed", line)

    def test_an_agent_that_is_really_missing_still_says_so(self):
        body = self.show({"aider": "aider --x", "codex": "installed"})
        line = next(l for l in body.splitlines() if "aider" in l)
        self.assertIn("not installed", line)

    def test_an_agent_you_have_is_marked_neither_way(self):
        body = self.show({"codex": "installed"})
        line = next(l for l in body.splitlines() if "codex" in l)
        self.assertNotIn("not installed", line)
        self.assertNotIn("turned off", line)

    def test_whitespace_is_not_a_command_either(self):
        body = self.show({"claude": "   ", "codex": "installed"})
        self.assertIn("turned off",
                      next(l for l in body.splitlines() if "claude" in l))


class TheTextListSaysOnlyWhatItKnows(unittest.TestCase):
    """`workmap list` is the pipeable view, so a wrong number here is one a
    script acts on. Each of these was a mutation that left the layout intact
    and changed what the figures counted."""

    def headline(self, out):
        return next(l for l in out.splitlines()
                    if l.strip().startswith("workmap "))

    def show(self, snap):
        with mock.patch.object(cli.scan, "snapshot", return_value=snap), \
             mock.patch.object(cli.terminal, "unsupported_host",
                               return_value=""):
            return run("list")

    def test_an_orphan_total_is_claimed_when_terminal_could_be_read(self):
        code, out, _ = self.show(fake_snapshot(ok=True))
        self.assertIn("orphaned", self.headline(out))

    def test_and_is_not_claimed_when_it_could_not(self):
        """"0M orphaned" is a claim about a machine nobody managed to look
        at, and it printed directly above the line saying so."""
        code, out, _ = self.show(fake_snapshot(ok=False))
        self.assertNotIn("orphaned", self.headline(out))

    def test_what_a_multiplexer_is_holding_is_mentioned(self):
        """An empty orphan list on a machine with a tmux pane holding a dev
        server is not the same news as an empty list on a quiet one."""
        note = "1 process is open in a tmux pane, so it is not orphaned."
        code, out, _ = self.show(fake_snapshot(held=note))
        self.assertIn(note, out)

    def test_a_quiet_machine_is_not_given_a_note_it_does_not_need(self):
        code, out, _ = self.show(fake_snapshot(held=""))
        self.assertNotIn("tmux", out)

    def test_the_sessions_past_the_visible_ones_still_count(self):
        """A project with more sessions than fit shows the first few and
        summarises the rest. They are still running, so leaving them out of
        the totals reports less memory held than the machine is holding."""
        projects = [{
            "name": "alpha", "mb": 200, "profile": "Ocean",
            "sessions": [{"kind": "bg", "label": "npm dev", "mb": 120}],
            "hidden_sessions": [{"kind": "bg", "label": "vite", "mb": 50}],
            "hidden_count": 1,
        }]
        code, out, _ = self.show(fake_snapshot(projects=projects))
        self.assertIn(cli.fmt_mb(170), self.headline(out),
                      "the headline left out a session it is not showing")
        self.assertIn("2 orphans", out, "the footer counted only the visible")
        self.assertIn("+1 more", out, "never said there were more")


class LayingOutAProjectByName(unittest.TestCase):
    """`workmap <project>` with no verb. It moves windows, so the only
    question that matters is whose."""

    @staticmethod
    def desk():
        from workmap.model import Project, Session
        return [
            Project(name="alpha", path=None,
                    sessions=[Session(kind="window", label="a", mb=10,
                                      window_id=11)]),
            Project(name="beta", path=None,
                    sessions=[Session(kind="window", label="b", mb=10,
                                      window_id=22)]),
        ]

    def test_it_lays_out_the_project_you_named(self):
        with mock.patch.object(cli.scan, "build_projects",
                               return_value=self.desk()), \
             mock.patch.object(cli.layout, "gather_windows") as laid:
            code, out, err = run("alpha")
        self.assertEqual(code, 0, err)
        laid.assert_called_once_with([11])
        self.assertIn("alpha", out)

    def test_a_project_with_no_windows_is_not_laid_out(self):
        """There is nothing to move, and calling the layout with an empty
        list still activates Terminal and pulls the screen around."""
        from workmap.model import Project
        desk = [Project(name="alpha", path=None, sessions=[])]
        with mock.patch.object(cli.scan, "build_projects", return_value=desk), \
             mock.patch.object(cli.config, "project_path",
                               return_value=Path("/tmp/alpha")), \
             mock.patch.object(cli.layout, "gather_windows",
                               side_effect=AssertionError("laid out nothing")):
            code, out, err = run("alpha")
        self.assertEqual(code, 1)
        self.assertIn("no Terminal windows open", err)


class TheLogSaysWhatHappened(unittest.TestCase):
    """The README sells this as the audit trail, so it is the one surface
    where a wrong word is worse than no word. Each of these was a mutation
    that inverted a meaning while leaving the shape of the output intact."""

    def test_a_dry_run_and_a_kill_do_not_read_the_same(self):
        self.assertEqual(cli.outcome_words({"result": "dry-run",
                                            "signal": "SIGTERM"}),
                         "would send SIGTERM")
        self.assertEqual(cli.outcome_words({"result": "sent",
                                            "signal": "SIGTERM"}),
                         "SIGTERM sent")

    def test_every_reason_a_pid_was_spared_has_words_of_its_own(self):
        """The stored tokens are a data format. This is the only place a
        person reads them, so a token with no entry prints itself, and
        "skipped-unrecorded" is not a sentence."""
        from workmap import procs
        for token in ("sent", "dry-run", "already-gone", "not-permitted",
                      "skipped-recycled", "skipped-unchecked",
                      "skipped-unrecorded", "skipped-protected"):
            with self.subTest(result=token):
                words = cli.outcome_words({"result": token, "signal": "SIGTERM"})
                self.assertNotEqual(words, token, "printed the raw token")
                self.assertNotIn("-", words.replace("SIGTERM", ""))

    def test_which_signal_was_sent_is_part_of_the_record(self):
        self.assertIn("SIGKILL", cli.outcome_words({"result": "sent",
                                                    "signal": "SIGKILL"}))

    def test_the_scope_of_a_kill_is_not_reversed(self):
        self.assertEqual(cli.reason_words("orphans:alpha"), "orphans on alpha")
        self.assertEqual(cli.reason_words("orphans:all"), "orphans everywhere")
        self.assertEqual(cli.reason_words("orphans:"), "orphans everywhere")

    def test_a_reason_that_is_not_about_orphans_is_left_alone(self):
        self.assertEqual(cli.reason_words("stack:alpha"), "stack:alpha")

    def test_a_dry_run_is_labelled_a_dry_run(self):
        from workmap import audit
        event = audit.record_intent("orphans:alpha",
                                    [{"pid": 111, "cmd": "node vite"}],
                                    dry_run=True)
        audit.record_outcome(event, [{"pid": 111, "result": "dry-run",
                                      "signal": "SIGTERM"}])
        out = io.StringIO()
        with redirect_stdout(out):
            cli.print_log(20)
        body = out.getvalue()
        self.assertIn("dry run", body)
        self.assertIn("orphans on alpha", body)
        self.assertIn("would send SIGTERM", body)

    def test_a_real_kill_is_not_labelled_a_dry_run(self):
        from workmap import audit
        event = audit.record_intent("orphans:all",
                                    [{"pid": 222, "cmd": "node next"}],
                                    dry_run=False)
        audit.record_outcome(event, [{"pid": 222, "result": "sent",
                                      "signal": "SIGTERM"}])
        out = io.StringIO()
        with redirect_stdout(out):
            cli.print_log(20)
        body = out.getvalue()
        line = next(l for l in body.splitlines() if "orphans everywhere" in l)
        self.assertIn("quit", line)
        self.assertNotIn("dry run", line)


if __name__ == "__main__":
    unittest.main(verbosity=2)
