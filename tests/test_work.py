#!/usr/bin/env python3
"""`work`: the command that starts work on a project.

workmap can map the desk and colour it, but it cannot put you *in* a project —
only your own shell can change its own directory. So `work` is generated shell
source, and everything with logic in it lives on the Python side where it can
be tested. These cover that Python side, plus the shape of what is generated.

The generated function is also syntax-checked against real zsh and bash, since
a template that produces something neither shell will parse is the failure
worth catching.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _helpers  # noqa: F401  (path setup, state redirect)

from workmap import config, shell


class ProjectCatalog(unittest.TestCase):
    """`workmap projects` lists what exists on disk, not what is running.

    build_projects() only knows projects with live sessions, which is exactly
    the wrong list for starting work: the one you want next usually has
    nothing open.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for name in ("api", "web", ".hidden", "zebra"):
            (self.root / name).mkdir()
        (self.root / "loose-file.txt").write_text("not a project")

    def test_directories_under_a_root_are_projects(self):
        with mock.patch.object(config, "ROOTS", [self.root]):
            self.assertEqual([n for n, _ in config.project_dirs()],
                             ["api", "web", "zebra"])

    def test_dotfiles_and_loose_files_are_not(self):
        with mock.patch.object(config, "ROOTS", [self.root]):
            names = [n for n, _ in config.project_dirs()]
        self.assertNotIn(".hidden", names)
        self.assertNotIn("loose-file.txt", names)

    def test_an_unreadable_root_does_not_break_the_listing(self):
        missing = self.root / "does-not-exist"
        with mock.patch.object(config, "ROOTS", [missing, self.root]):
            self.assertEqual([n for n, _ in config.project_dirs()],
                             ["api", "web", "zebra"])

    def test_the_first_root_wins_a_name_collision(self):
        other = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, other, True)
        (other / "api").mkdir()
        with mock.patch.object(config, "ROOTS", [self.root, other]):
            found = dict(config.project_dirs())
        self.assertEqual(found["api"], self.root / "api")

    def test_path_resolves_a_name(self):
        with mock.patch.object(config, "ROOTS", [self.root]):
            self.assertEqual(config.project_path("web"), self.root / "web")
            self.assertIsNone(config.project_path("nope"))

    def test_no_roots_means_no_projects(self):
        with mock.patch.object(config, "ROOTS", []):
            self.assertEqual(config.project_dirs(), [])


class WorkFromAnywhere(unittest.TestCase):
    """`work cut0` failed for a project kept beside the root, even typed from
    inside it. What was typed is looked up, and nothing is searched for."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name).resolve()
        self.root = self.base / "projects"
        for made in ("projects/api/src", "elsewhere/film/cuts", "elsewhere/api",
                     "stored/site-v2"):
            (self.base / made).mkdir(parents=True)
        (self.root / "site").symlink_to(self.base / "stored" / "site-v2")
        patch = mock.patch.object(config, "ROOTS", [self.root])
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.base)

    def test_a_name_kept_elsewhere_is_not_guessed_at(self):
        self.assertIsNone(config.find_directory("film"))

    def test_a_typed_folder_is_that_folder(self):
        film = self.base / "elsewhere" / "film"
        for typed in (str(film), "elsewhere/film", "./elsewhere/film/",
                      "elsewhere/api/../film"):
            with self.subTest(typed=typed):
                self.assertEqual(config.find_directory(typed), film)

    def test_a_home_folder_is_expanded(self):
        with mock.patch.dict(os.environ, {"HOME": str(self.base)}):
            self.assertEqual(config.find_directory("~/elsewhere/film"),
                             self.base / "elsewhere" / "film")

    def test_a_dot_is_the_folder_you_are_in(self):
        os.chdir(self.base / "elsewhere" / "film")
        self.assertEqual(config.find_directory("."),
                         self.base / "elsewhere" / "film")

    def test_its_name_works_from_inside_it(self):
        for stood in ("film", "film/cuts"):
            with self.subTest(stood=stood):
                os.chdir(self.base / "elsewhere" / stood)
                self.assertEqual(config.find_directory("film"),
                                 self.base / "elsewhere" / "film")

    def test_a_project_wins_over_a_folder_of_the_same_name(self):
        os.chdir(self.base / "elsewhere" / "api")
        self.assertEqual(config.find_directory("api"), self.root / "api")

    def test_the_folder_holding_the_projects_is_not_one_of_them(self):
        os.chdir(self.root / "api")
        self.assertIsNone(config.find_directory("projects"))

    def test_a_linked_project_keeps_its_name_from_the_inside(self):
        os.chdir(self.root / "site")
        self.assertEqual(config.find_directory("."), self.root / "site")

    def test_a_file_or_a_missing_folder_is_not_somewhere_to_work(self):
        (self.base / "notes.txt").write_text("")
        for typed in ("./notes.txt", "./nope", "/"):
            with self.subTest(typed=typed):
                self.assertIsNone(config.find_directory(typed))

    def test_a_deleted_folder_is_no_answer_rather_than_a_traceback(self):
        gone = self.base / "gone"
        gone.mkdir()
        os.chdir(gone)
        gone.rmdir()
        self.assertIsNone(config.find_directory("."))
        self.assertIsNone(config.find_directory("gone"))
        self.assertEqual(config.find_directory("api"), self.root / "api")

    def test_kill_does_not_claim_to_have_looked_there(self):
        """The sweep never offers a process outside the roots, so "nothing to
        quit" on a folder out there would be a false all clear."""
        os.chdir(self.base / "elsewhere" / "film")
        self.assertIsNone(config.project_path("film"))


class NamesThatCannotBeTyped(unittest.TestCase):
    """A directory whose name carries a control character is not a project.

    `workmap projects` prints one name per line and `work` picks by line
    number, so a newline in a name is two entries in the list and neither is a
    directory. An escape character is worse: the name is printed unquoted into
    the picker and into the tab title, where it can repaint the screen.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def make(self, name):
        (self.root / name).mkdir()

    def names(self):
        with mock.patch.object(config, "ROOTS", [self.root]):
            return [n for n, _ in config.project_dirs()]

    def test_shell_metacharacters_are_ordinary_names(self):
        """Quoting is the shell function's job and it does it. These are
        legal directory names and must stay usable."""
        wanted = ['sub$(touch X)', 'bt`touch X`', 'semi;touch X', 'dq"name',
                  "sq'name", 'sp ace', 'back\\slash', 'star*glob', 'trail\\']
        for name in wanted:
            self.make(name)
        self.assertEqual(sorted(self.names()), sorted(wanted))

    def test_a_newline_in_a_name_takes_it_off_the_list(self):
        self.make("two\nlines")
        self.make("fine")
        self.assertEqual(self.names(), ["fine"])

    def test_an_escape_character_takes_it_off_the_list(self):
        self.make("red\x1b[31m")
        self.make("bell\x07")
        self.make("delete\x7f")
        self.make("fine")
        self.assertEqual(self.names(), ["fine"])

    def test_the_rule_itself(self):
        self.assertTrue(config.addressable("acme-api"))
        self.assertTrue(config.addressable('quote"and$dollar'))
        self.assertFalse(config.addressable(""))
        self.assertFalse(config.addressable("a\nb"))
        self.assertFalse(config.addressable("a\x1bb"))
        self.assertFalse(config.addressable("a\x7fb"))

    def test_nothing_it_allows_is_a_line_break_to_python(self):
        """The rule exists because a name that is two lines breaks `work`,
        which picks by line number. The ASCII version of it allowed three
        characters that `str.splitlines()` breaks on anyway."""
        for cp in range(0x110000):
            ch = chr(cp)
            if len(f"a{ch}b".splitlines()) > 1:
                self.assertFalse(config.addressable(f"a{ch}b"),
                                 f"U+{cp:04X} is a line break and is allowed")

    def test_a_name_that_reverses_what_it_says_is_refused(self):
        """A right-to-left override in a directory name makes the tab title
        and the kill prompt read as a different name than the one they open.
        These survive every sanitiser downstream, so they stop here."""
        for ch, what in (("‮", "right-to-left override"),
                         ("‭", "left-to-right override"),
                         ("⁦", "left-to-right isolate"),
                         ("⁩", "pop directional isolate")):
            with self.subTest(what=what):
                self.assertFalse(config.addressable(f"acme{ch}api"))

    def test_a_name_you_cannot_see_all_of_is_refused(self):
        """Two projects whose names differ only by a zero-width character
        are one name on screen and two different directories on disk."""
        for ch, what in (("​", "zero width space"),
                         ("‌", "zero width non-joiner"),
                         ("﻿", "byte order mark"),
                         ("­", "soft hyphen")):
            with self.subTest(what=what):
                self.assertFalse(config.addressable(f"acme{ch}api"))

    def test_it_still_allows_the_names_people_actually_use(self):
        """Refusing too much is its own bug: the name has to match the
        directory it came from, so anything refused here is unreachable."""
        for name in ("acme-api", "my app", "café", "日本語", "emoji-🚀",
                     "v1.2.3", "a_b.c", "ハイ　ワイド"):
            with self.subTest(name=name):
                self.assertTrue(config.addressable(name), name)


class Agents(unittest.TestCase):
    """Resolution must not depend on what happens to be installed here.

    Every test patches AGENT_DEFAULTS: the machine this suite runs on has
    claude, codex and cursor-agent, and a test that quietly relies on that is
    the same mistake as verifying the whole tool against one laptop.
    """

    def setUp(self):
        patcher = mock.patch.object(config, "AGENT_DEFAULTS", {})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_only_agents_actually_installed_are_offered(self):
        cfg = {"agents": {"real": "sh", "imaginary": "definitely-not-a-binary"}}
        available = config.available_agents(cfg)
        self.assertIn("real", available)
        self.assertNotIn("imaginary", available,
                         "never offer a tool the user does not have")

    def test_the_configured_command_is_kept_whole(self):
        """Flags and all: only the first word is looked up on PATH.

        This used to be written with `claude` as the command, which made it a
        test of whether claude was installed on the machine running it. It
        passed here and failed on CI, which is the exact mistake this class's
        docstring warns about, committed inside the class that warns about it.
        `sh` is the command because it is the one that is always there.
        """
        self.assertTrue(shutil.which("sh"), "premise: sh exists everywhere")
        cfg = {"agents": {"agent": "sh -c 'echo hello' --with-flags"}}
        self.assertEqual(config.available_agents(cfg).get("agent"),
                         "sh -c 'echo hello' --with-flags")

    def picked(self, typed, *, current="agent", offered=("agent",)):
        """Run the picker against a typed answer. Returns (choice, screen)."""
        import io
        from workmap import cli
        err = io.StringIO()
        out = io.StringIO()
        with mock.patch.object(cli.config, "available_agents",
                               return_value={k: "sh" for k in offered}), \
             mock.patch.object(cli.config, "default_agent", return_value=current), \
             mock.patch.object(cli.config, "set_default_agent") as saved, \
             mock.patch("builtins.input", return_value=typed), \
             mock.patch.object(cli.sys, "stderr", err), \
             mock.patch.object(cli.sys, "stdout", out):
            choice = cli.pick_agent()
        self.assertEqual(out.getvalue(), "",
                         "the caller captures stdout, so only the answer goes there")
        return choice, err.getvalue(), saved

    def test_the_agent_picker_says_what_enter_will_do(self):
        """`work` asks this before it launches anything, and every word of it
        was checked by nothing at all."""
        choice, shown, saved = self.picked("")
        self.assertEqual(choice, "agent")
        self.assertIn("Enter=agent", shown.replace(" ", ""))
        saved.assert_called_once_with("agent")

    def test_the_picker_offers_each_agent_on_its_own_numbered_line(self):
        _, shown, _ = self.picked("", offered=("first", "second"))
        self.assertIn("1) first", shown)
        self.assertIn("2) second", shown)
        self.assertIn("3) none", shown, "declining has to be one of the choices")

    def test_the_picker_marks_which_one_enter_would_take(self):
        _, shown, _ = self.picked("", current="second",
                                  offered=("first", "second"))
        self.assertIn("2) second  (default)", shown)
        self.assertNotIn("1) first  (default)", shown)

    def test_a_number_picks_the_agent_on_that_line(self):
        choice, _, saved = self.picked("2", offered=("first", "second"))
        self.assertEqual(choice, "second")
        saved.assert_called_once_with("second")

    def test_a_number_nobody_offered_is_kept_as_typed(self):
        """Out of range is not silently rounded into a neighbour."""
        choice, _, _ = self.picked("9", offered=("first", "second"))
        self.assertEqual(choice, "9")

    def test_no_agent_test_here_depends_on_what_is_installed(self):
        """The guard for the rest of this class, run rather than inspected.

        Every other test here is re-run with PATH effectively emptied down to
        `sh`. If one of them needs a tool that happens to be on the machine
        running the suite, it fails here, on that machine, instead of on
        somebody else's. That is how the claude one got out: it passed on the
        laptop it was written on and failed the first time CI saw it.
        """
        real_which = shutil.which

        def only_sh(command, *args, **kwargs):
            return real_which(command, *args, **kwargs) if command == "sh" else None

        suite = unittest.TestLoader().loadTestsFromTestCase(Agents)
        others = [t for t in suite if t.id() != self.id()]
        self.assertGreater(len(others), 3, "the guard found nothing to guard")

        result = unittest.TestResult()
        with mock.patch.object(config.shutil, "which", only_sh):
            for test in others:
                test.run(result)
        broken = [f"{t.id().rsplit('.', 1)[-1]}: {err.splitlines()[-1]}"
                  for t, err in result.failures + result.errors]
        self.assertEqual(broken, [], "\n".join(broken))

    def test_a_default_pointing_at_something_uninstalled_is_not_used(self):
        cfg = {"agents": {"real": "sh", "gone": "definitely-not-a-binary"},
               "default_agent": "gone"}
        self.assertEqual(config.default_agent(cfg), "real")

    def test_none_is_a_legitimate_default(self):
        cfg = {"agents": {"real": "sh"}, "default_agent": "none"}
        self.assertEqual(config.default_agent(cfg), "none")

    def test_no_agents_installed_degrades_to_none(self):
        cfg = {"agents": {"gone": "definitely-not-a-binary"}}
        self.assertEqual(config.default_agent(cfg), "none")

    def test_an_agent_can_be_switched_off(self):
        """Merging with the defaults would otherwise make that impossible."""
        with mock.patch.object(config, "AGENT_DEFAULTS", {"claude": "sh"}):
            self.assertIn("claude", config.available_agents({}))
            self.assertNotIn("claude", config.available_agents(
                {"agents": {"claude": ""}}))
            self.assertNotIn("claude", config.available_agents(
                {"agents": {"claude": None}}))

    def test_the_defaults_are_offered_without_any_config(self):
        with mock.patch.object(config, "AGENT_DEFAULTS", {"sh": "sh"}):
            self.assertEqual(list(config.available_agents({})), ["sh"])


class GeneratedShellSource(unittest.TestCase):
    def test_it_parses_as_zsh(self):
        self._check("zsh")

    def test_it_parses_as_bash(self):
        self._check("bash")

    def _check(self, sh):
        binary = shutil.which(sh)
        if not binary:
            self.skipTest(f"{sh} not installed")
        src = shell.shell_init(sh, name="wm_test_fn")
        with tempfile.NamedTemporaryFile("w", suffix=f".{sh}", delete=False) as fh:
            fh.write(src)
            path = fh.name
        self.addCleanup(os.unlink, path)
        proc = subprocess.run([binary, "-n", path], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0,
                         f"{sh} could not parse it:\n{proc.stderr}")

    def test_it_never_declares_a_variable_named_path(self):
        """In zsh `path` is tied to $PATH. Declaring it local inside a function
        empties the command search path and every command below becomes "not
        found" — which is exactly what happened the first time."""
        src = shell.shell_init("zsh")
        for line in src.splitlines():
            stripped = line.strip()
            if stripped.startswith("local "):
                self.assertNotIn(" path", stripped,
                                 "`path` is special in zsh; use another name")

    def test_zsh_really_does_break_on_a_local_path(self):
        """The bug this guards against, demonstrated rather than asserted."""
        zsh = shutil.which("zsh")
        if not zsh:
            self.skipTest("zsh not installed")
        broken = 'f() { local path; command -v ls >/dev/null && echo ok || echo broken; }; f'
        out = subprocess.run([zsh, "-c", broken], capture_output=True, text=True)
        self.assertEqual(out.stdout.strip(), "broken")

    def test_the_function_can_be_renamed(self):
        src = shell.shell_init("zsh", name="proj")
        self.assertIn("proj() {", src)
        self.assertNotIn("work() {", src)

    def test_an_unknown_shell_is_refused(self):
        with self.assertRaises(ValueError):
            shell.shell_init("fish")

    def test_a_name_that_is_not_an_identifier_is_refused(self):
        for bad in ("rm -rf /", "two words", "", "1st", "has-dash", "a;b"):
            with self.assertRaises(ValueError):
                shell.shell_init("zsh", name=bad)

    def test_a_shell_keyword_is_refused(self):
        """`if() { ... }` is a parse error, not a function definition, and the
        generated source is evaluated from the user's rc file — so accepting
        one of these costs a shell that will not start. str.isidentifier(),
        which used to be the whole test, says yes to every one of them.

        Named one by one rather than looped over `SHELL_KEYWORDS`: reading
        the list this is meant to be checking makes a word dropped from it a
        word the test stops asking about. `do` was exactly that.
        """
        for word in ("if", "then", "elif", "else", "fi", "for", "while",
                     "until", "do", "done", "case", "esac", "select",
                     "function", "in", "time", "coproc", "declare", "local",
                     "return", "exit"):
            self.assertTrue(word.isidentifier(), "premise of this test")
            with self.assertRaises(ValueError, msg=word):
                shell.shell_init("zsh", name=word)

    def test_the_picker_reads_the_line_exactly_as_typed(self):
        """`read` without `-r` treats a backslash as an escape, so a project
        whose name has one in it can never be picked by typing it."""
        for sh in ("zsh", "bash"):
            src = shell.shell_init(sh)
            self.assertIn("read -r ", src)
            self.assertNotRegex(src, r"(?m)^\s*read\s+(?!-r\b)")

    def test_a_non_ascii_name_is_refused(self):
        """Python calls it an identifier; bash will not define it."""
        self.assertTrue("工作".isidentifier(), "premise of this test")
        with self.assertRaises(ValueError):
            shell.shell_init("bash", name="工作")

    def test_a_renamed_function_still_parses(self):
        for sh in ("zsh", "bash"):
            binary = shutil.which(sh)
            if not binary:
                continue
            src = shell.shell_init(sh, name="wm_renamed")
            with tempfile.NamedTemporaryFile("w", suffix=f".{sh}",
                                             delete=False) as fh:
                fh.write(src)
                path = fh.name
            self.addCleanup(os.unlink, path)
            proc = subprocess.run([binary, "-n", path], capture_output=True,
                                  text=True)
            self.assertEqual(proc.returncode, 0, f"{sh}: {proc.stderr}")

    def test_every_prompt_it_prints_says_what_enter_does(self):
        """The same rule the setup screens are held to, in the one place it
        was not: `work` with no argument. Its project prompt read "Which
        project? (number or name)" and answered Enter by returning silently,
        with no line saying anything happened.

        It is also the first prompt a new user meets, because setup ends by
        telling them to run `work`. The agent prompt after it has said what
        Enter does since it was written, and is checked above.
        """
        for sh in ("zsh", "bash"):
            for line in shell.shell_init(sh).splitlines():
                if "printf" not in line or "read" in line:
                    continue
                text = line.split("printf", 1)[1]
                if "?" not in text:
                    continue        # not a question
                with self.subTest(shell=sh, prompt=text.strip()[:40]):
                    self.assertIn("Enter", text,
                                  "a prompt that does not name its default "
                                  "is one you have to guess at")

    def test_enter_at_the_project_prompt_does_what_it_says(self):
        """Naming it is half the rule. The other half is that an empty
        answer takes the branch the prompt promised, rather than falling
        through to `workmap path ''`."""
        src = shell.shell_init("zsh")
        prompt = next(ln for ln in src.splitlines()
                      if "Which project?" in ln)
        self.assertIn("cancel", prompt)
        # The case arm for an empty pick, whatever else moves around it.
        empty_arm = next(ln for ln in src.splitlines()
                         if ln.strip().startswith("''"))
        self.assertIn("return 1", empty_arm)

    def test_it_only_calls_commands_workmap_ships(self):
        """The generated source is the one place that could reintroduce a
        dependency on an unshipped tool."""
        src = shell.shell_init("zsh")
        for line in src.splitlines():
            code = line.split("#", 1)[0]     # comments may mention anything
            if "devstack" in code:
                self.assertIn("command -v devstack", code,
                              "devstack must be guarded by a presence check")


class Onboarding(unittest.TestCase):
    """`workmap setup`: the three things nobody can guess for you.

    Where projects live, which agent to launch, and whether the shell has been
    told `work` exists. Before this, all three were README-only — you could
    install workmap and never learn the half you would use every day.
    """

    def setUp(self):
        from workmap import setup
        self.setup = setup
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)

    def test_only_agents_present_on_the_machine_are_detected(self):
        found = self.setup.detect_agents(
            {"real": "sh", "imaginary": "definitely-not-a-binary"})
        self.assertEqual(list(found), ["real"])

    def test_a_candidate_name_that_is_wrong_costs_nothing(self):
        """The list only decides what gets offered, never what gets run."""
        found = self.setup.detect_agents({"nonsense": "no-such-command-xyz"})
        self.assertEqual(found, {})

    def test_the_shell_comes_from_the_environment(self):
        for shell_path, expected in (("/bin/zsh", "zsh"), ("/bin/bash", "bash"),
                                     ("/usr/bin/fish", "zsh"), ("", "zsh")):
            with mock.patch.dict(os.environ, {"SHELL": shell_path}):
                self.assertEqual(self.setup.current_shell(), expected)

    def test_the_init_line_matches_the_shell(self):
        self.assertEqual(self.setup.init_line("bash"),
                         'eval "$(workmap shell-init bash)"')
        self.assertIn("--name proj", self.setup.init_line("zsh", name="proj"))

    def test_wiring_the_rc_file_is_idempotent(self):
        rc = self.home / ".zshrc"
        rc.write_text("# existing setup\nexport FOO=1\n")
        line = self.setup.init_line("zsh")
        self.assertTrue(self.setup.append_init(rc, line))
        self.assertFalse(self.setup.append_init(rc, line),
                         "re-running setup must not append twice")
        self.assertEqual(rc.read_text().count("workmap shell-init"), 1)

    def test_it_never_clobbers_what_is_already_in_the_rc_file(self):
        rc = self.home / ".zshrc"
        rc.write_text("export PATH=/custom:$PATH\n")
        self.setup.append_init(rc, self.setup.init_line("zsh"))
        self.assertIn("export PATH=/custom:$PATH", rc.read_text())

    def test_a_missing_rc_file_is_created(self):
        rc = self.home / ".bashrc"
        self.assertTrue(self.setup.append_init(rc, self.setup.init_line("bash")))
        self.assertIn("workmap shell-init bash", rc.read_text())

    def test_an_unwritable_rc_file_is_reported_not_raised(self):
        rc = Path("/definitely/not/writable/.zshrc")
        self.assertFalse(self.setup.append_init(rc, "eval x"))

    def test_a_rewired_rc_is_recognised_even_if_renamed(self):
        """`--name proj` still counts as already set up."""
        rc = self.home / ".zshrc"
        rc.write_text('eval "$(workmap shell-init zsh --name proj)"\n')
        self.assertTrue(self.setup.already_wired(rc, self.setup.init_line("zsh")))

    def test_setup_without_a_terminal_changes_nothing(self):
        """Piping into it must not silently rewrite someone's config."""
        import io
        from workmap.tui import onboarding as ui
        # ui.render writes to sys.stdout directly, so patching print is not
        # enough to keep the panels out of the test output.
        with mock.patch.object(self.setup.config, "save_config",
                               side_effect=AssertionError("wrote config")), \
             mock.patch.object(self.setup.sys, "stdin", io.StringIO()), \
             mock.patch.object(self.setup, "append_init",
                               side_effect=AssertionError("wrote rc file")), \
             mock.patch.object(ui.sys, "stdout", io.StringIO()), \
             mock.patch("builtins.print"):
            self.assertEqual(self.setup.run([]), 0)


class TheFunctionActuallyRuns(unittest.TestCase):
    """`work` parsing is not `work` working.

    Everything above checks that the generated source is syntax. This runs it,
    in both shells, against a `workmap` that records what it was asked, which
    is the only way to see that the project goes where a project goes and the
    directory survives having a space in it. It is also the one piece of this
    tool that is evaluated straight out of somebody's rc file.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.out = self.root / "out"
        self.bin = self.root / "bin"
        self.bin.mkdir()
        # Two projects, one with a space, because the quoting is the point.
        for name in ("acme-api", "my proj"):
            (self.root / name).mkdir()
        stub = self.bin / "workmap"
        stub.write_text(f"""#!/bin/sh
case "$1" in
  projects) printf '%s\\n' 'acme-api' 'my proj' ;;
  path)     printf '%s\\n' "{self.root}/$2" ;;
  agent)
     case "$2" in
       --pick)    printf 'picked\\n' ;;
       --command) printf '%s\\n' "printf 'AGENT=%s\\\\n' '$3' >> {self.out}" ;;
     esac ;;
  paint|title) printf '%s %s %s\\n' "$1" "$2" "$3" >> {self.out} ;;
esac
exit 0
""")
        stub.chmod(0o755)

    def run_work(self, sh, args, stdin=""):
        binary = shutil.which(sh)
        if not binary:
            self.skipTest(f"{sh} not installed")
        src = self.root / f"init.{sh}"
        src.write_text(shell.shell_init(sh, name="wm_test_fn"))
        script = f'eval "$(cat {src})"\nwm_test_fn {args}\nprintf "CWD=%s\\n" "$PWD" >> {self.out}\n'
        env = dict(os.environ, PATH=f"{self.bin}:/usr/bin:/bin")
        done = subprocess.run([binary, "-c", script], input=stdin, env=env,
                              capture_output=True, text=True, timeout=60,
                              cwd=self.root)
        return done, (self.out.read_text() if self.out.exists() else "")

    def test_it_lands_in_the_project_directory(self):
        for sh in ("zsh", "bash"):
            with self.subTest(shell=sh):
                self.out.unlink(missing_ok=True)
                _, log = self.run_work(sh, "acme-api picked")
                self.assertIn(f"CWD={self.root}/acme-api", log)

    def test_a_typed_folder_is_painted_by_its_name(self):
        """`work .` used to have no answer. It must not title the tab "."."""
        for sh in ("zsh", "bash"):
            with self.subTest(shell=sh):
                self.out.unlink(missing_ok=True)
                _, log = self.run_work(sh, "'./my proj' claude")
                self.assertIn("paint my proj", log)
                self.assertIn("title my proj claude", log)

    def test_servers_start_only_for_the_folder_it_lands_in(self):
        """devstack may know another project by the same name."""
        stub = self.bin / "devstack"
        for known, started in ((self.root / "acme-api", True),
                               (Path("/somewhere/else/acme-api"), False)):
            stub.write_text(f"""#!/bin/sh
case "$1" in path) printf '%s' '{known}' ;; up) echo "UP $2" >> {self.out} ;; esac
""")
            stub.chmod(0o755)
            for sh in ("zsh", "bash"):
                with self.subTest(shell=sh, known=known):
                    self.out.unlink(missing_ok=True)
                    _, log = self.run_work(sh, "acme-api claude")
                    self.assertEqual("UP acme-api" in log, started)
                    self.assertIn(f"CWD={self.root}/acme-api", log)

    def test_a_server_manager_it_does_not_ship_is_never_just_run(self):
        """`devstack` is optional and absent here, exactly as it is on a
        machine that has not installed it. Run unguarded it puts "command not
        found" on the screen of everyone who types `work`, every time. The
        presence check being on the line is not the same as the line being
        conditional on it, which is what a source-level check can miss."""
        for sh in ("zsh", "bash"):
            with self.subTest(shell=sh):
                self.out.unlink(missing_ok=True)
                done, _ = self.run_work(sh, "acme-api picked")
                self.assertNotIn("devstack", done.stderr)
                self.assertNotIn("devstack", done.stdout)

    def test_a_directory_with_a_space_in_it_is_not_split(self):
        """`cd $dir` unquoted lands in `/tmp/.../my`, which does not exist, so
        the function returns from the wrong place having changed nothing."""
        for sh in ("zsh", "bash"):
            with self.subTest(shell=sh):
                self.out.unlink(missing_ok=True)
                _, log = self.run_work(sh, "'my proj' picked")
                self.assertIn(f"CWD={self.root}/my proj", log)

    def test_the_project_is_the_first_word_and_the_agent_the_second(self):
        """Swapped, `work acme-api claude` starts the agent `acme-api` in a
        project called `claude`, and both names exist often enough to look
        like it worked."""
        for sh in ("zsh", "bash"):
            with self.subTest(shell=sh):
                self.out.unlink(missing_ok=True)
                _, log = self.run_work(sh, "acme-api claude")
                self.assertIn("AGENT=claude", log)
                self.assertIn(f"CWD={self.root}/acme-api", log)
                self.assertIn("title acme-api claude", log)

    def test_with_no_agent_named_it_asks_which_one(self):
        for sh in ("zsh", "bash"):
            with self.subTest(shell=sh):
                self.out.unlink(missing_ok=True)
                _, log = self.run_work(sh, "acme-api")
                self.assertIn("AGENT=picked", log)

    def test_picking_by_number_takes_that_line_of_the_list(self):
        for sh in ("zsh", "bash"):
            with self.subTest(shell=sh):
                self.out.unlink(missing_ok=True)
                _, log = self.run_work(sh, "", stdin="2\n")
                self.assertIn(f"CWD={self.root}/my proj", log)

    def test_picking_by_name_takes_the_name(self):
        for sh in ("zsh", "bash"):
            with self.subTest(shell=sh):
                self.out.unlink(missing_ok=True)
                _, log = self.run_work(sh, "", stdin="acme-api\n")
                self.assertIn(f"CWD={self.root}/acme-api", log)

    def test_the_tab_is_titled_project_then_what_is_running(self):
        for sh in ("zsh", "bash"):
            with self.subTest(shell=sh):
                self.out.unlink(missing_ok=True)
                _, log = self.run_work(sh, "'my proj' claude")
                self.assertIn("title my proj claude", log)
                self.assertIn("paint my proj", log)


class TheShellArgumentIsPositional(unittest.TestCase):
    """`--name` used to be filtered out of the positionals by value.

    So `shell-init bash --name bash` lost the shell and silently generated
    for zsh, and `shell-init fish --name fish` skipped the supported-shell
    check and handed a fish user POSIX source their shell cannot parse.
    """

    def run_cli(self, *argv):
        import io
        from contextlib import redirect_stderr, redirect_stdout
        from workmap import cli
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_a_name_equal_to_the_shell_keeps_both(self):
        code, out, _ = self.run_cli("shell-init", "bash", "--name", "bash")
        self.assertEqual(code, 0)
        self.assertIn("bash() {", out)

    def test_an_unsupported_shell_is_refused_even_when_it_names_the_function(self):
        code, out, err = self.run_cli("shell-init", "fish", "--name", "fish")
        self.assertEqual(code, 1)
        self.assertEqual(out, "", "it must not print shell source fish cannot parse")
        self.assertIn("fish", err)

    def test_the_flag_may_come_first(self):
        code, out, _ = self.run_cli("shell-init", "--name", "proj")
        self.assertEqual(code, 0)
        self.assertIn("proj() {", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
