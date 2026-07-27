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


if __name__ == "__main__":
    unittest.main(verbosity=2)
