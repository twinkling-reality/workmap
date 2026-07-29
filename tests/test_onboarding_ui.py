#!/usr/bin/env python3
"""How setup looks, and the sandbox you can look at it in.

The first-run screen is the one its author can never see again, because their
machine is already configured. `workmap demo` builds a throwaway one so it can
be looked at without deleting anything; these tests make sure it stays
throwaway, and that the rendering degrades honestly when nobody is watching.
"""
from __future__ import annotations

import io
import os
import unittest
from pathlib import Path
from unittest import mock

import _helpers  # noqa: F401  (path setup, state redirect)

from workmap import demo
from workmap.tui import onboarding as ui
from workmap.tui import text as T


class Degrades(unittest.TestCase):
    """A setup screen gets piped into issues and CI logs more than most."""

    def test_no_colour_when_piped(self):
        with mock.patch.object(ui.sys.stdout, "isatty", return_value=False):
            self.assertFalse(ui.colour())
            self.assertEqual(ui.plain("\033[1mhi\033[0m"), "hi")

    def test_no_colour_when_NO_COLOR_is_set(self):
        with mock.patch.object(ui.sys.stdout, "isatty", return_value=True), \
             mock.patch.dict(os.environ, {"NO_COLOR": "1"}):
            self.assertFalse(ui.colour())

    def test_no_motion_without_a_terminal(self):
        with mock.patch.object(ui.sys.stdout, "isatty", return_value=False):
            self.assertFalse(ui.animate())

    def test_motion_can_be_turned_off_on_a_terminal(self):
        env = {k: v for k, v in os.environ.items() if k != "NO_COLOR"}
        env["WORKMAP_NO_ANIM"] = "1"
        with mock.patch.object(ui.sys.stdout, "isatty", return_value=True), \
             mock.patch.dict(os.environ, env, clear=True):
            self.assertTrue(ui.colour())
            self.assertFalse(ui.animate(), "recordings and CI get no animation")

    def test_a_piped_panel_carries_no_escape_codes(self):
        with mock.patch.object(ui.sys.stdout, "isatty", return_value=False):
            lines = ui.panel("Title", [ui.note("body")], step=1, total=3)
            for line in lines:
                self.assertEqual(ui.plain(line), T.strip_ansi(line))


class Layout(unittest.TestCase):
    def test_every_panel_row_is_one_exact_width(self):
        for cols in (46, 60, 80, 100, 200):
            with mock.patch.object(ui.os, "get_terminal_size",
                                   return_value=os.terminal_size((cols, 40))):
                lines = ui.panel("Where your projects live", [
                    ui.bullet("~/dev/Company"),
                    "",
                    ui.found("claude", "claude"),
                    ui.listing("not installed: aider, gemini"),
                    ui.warn("something needs attention"),
                ], step=2, total=3)
            widths = {T.visible_len(x) for x in lines}
            self.assertEqual(len(widths), 1, f"ragged panel at {cols}: {widths}")

    def test_a_panel_never_exceeds_the_terminal(self):
        for cols in (46, 60, 80, 100):
            with mock.patch.object(ui.os, "get_terminal_size",
                                   return_value=os.terminal_size((cols, 40))):
                for line in ui.panel("t", [ui.note("x" * 300)], step=1, total=3):
                    self.assertLessEqual(T.visible_len(line), cols)

    def test_what_you_have_is_not_marked_like_what_you_do_not(self):
        """The agent screen exists to answer one question, and both rows on
        it are drawn by the same pair of functions with a flag between them.
        Flip either default and the screen still lists the right agents in
        the right order, at the right width, with the right words: it just
        stops distinguishing the ones you have from the ones you do not.
        """
        with mock.patch.object(ui.sys.stdout, "isatty", return_value=False):
            have = ui.found("claude", "claude")
            havent = ui.listing("Not found: aider, gemini")
        self.assertNotEqual(have[0], havent[0],
                            f"both rows start with {have[0]!r}")
        self.assertIn("claude", have)
        self.assertIn("aider", havent)

    def test_the_step_rail_shows_where_you_are(self):
        with mock.patch.object(ui.sys.stdout, "isatty", return_value=False):
            self.assertEqual(ui.rail(1, 3), "◆ ○ ○")
            self.assertEqual(ui.rail(2, 3), "● ◆ ○")
            self.assertEqual(ui.rail(3, 3), "● ● ◆")

    def test_home_paths_are_shortened(self):
        home = Path.home()
        self.assertEqual(ui.path_label(home), "~")
        self.assertEqual(ui.path_label(home / "dev" / "api"), "~/dev/api")
        self.assertEqual(ui.path_label(Path("/opt/x")), "/opt/x")


class Spinner(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(ui.sys, "stdout", io.StringIO())
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_it_returns_what_the_work_returned(self):
        with mock.patch.object(ui, "animate", return_value=True):
            self.assertEqual(ui.spin("thinking", lambda: 42), 42)

    def test_it_returns_the_same_without_animation(self):
        with mock.patch.object(ui, "animate", return_value=False):
            self.assertEqual(ui.spin("thinking", lambda: 42), 42)

    def test_with_nobody_watching_it_still_says_what_it_did(self):
        """The value comes back either way, so returning it says nothing
        about which branch ran. Piped, the settled line is the only record
        that the step happened at all, and the spinner's own writing is a
        carriage return and a clear-line escape: motion in a file nobody is
        watching move.
        """
        with mock.patch.object(ui, "animate", return_value=False), \
             mock.patch.object(ui, "colour", return_value=False):
            ui.spin("Looking for your projects", lambda: 42)
        out = ui.sys.stdout.getvalue()
        self.assertIn("Looking for your projects", out)
        self.assertNotIn("\r", out, "wrote a carriage return into a pipe")
        self.assertNotIn("\033", out, "wrote an escape sequence into a pipe")

    def test_an_error_in_the_work_is_not_swallowed_by_the_spinner(self):
        def boom():
            raise RuntimeError("ps failed")
        with mock.patch.object(ui, "animate", return_value=True):
            with self.assertRaises(RuntimeError):
                ui.spin("thinking", boom)


class DemoSandbox(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)

    def test_the_fake_home_looks_like_a_real_fresh_machine(self):
        home = demo.build_home(self.base)
        self.assertTrue((home / "dev" / "acme-api").is_dir())
        self.assertTrue((home / ".zshrc").exists())
        self.assertFalse((home / ".config" / "workmap").exists(),
                         "a fresh machine has no workmap config yet")

    def test_the_child_runs_entirely_inside_the_sandbox(self):
        home = demo.build_home(self.base)
        env = demo.child_env(home)
        self.assertEqual(env["HOME"], str(home))

    def test_this_machines_roots_are_not_inherited(self):
        """Otherwise it would demo your setup, not a first run."""
        home = demo.build_home(self.base)
        with mock.patch.dict(os.environ, {"WORKMAP_ROOTS": "/real/dev",
                                          "DEVSTACK_ROOTS": "/real/dev"}):
            env = demo.child_env(home)
        self.assertNotIn("WORKMAP_ROOTS", env)
        self.assertNotIn("DEVSTACK_ROOTS", env)

    def test_the_kill_log_is_redirected_too(self):
        home = demo.build_home(self.base)
        with mock.patch.dict(os.environ, {"WORKMAP_STATE_DIR": "/real/state"}):
            env = demo.child_env(home)
        self.assertNotIn("WORKMAP_STATE_DIR", env,
                         "state must follow HOME into the sandbox")

    def test_PATH_is_inherited_so_it_finds_your_real_agents(self):
        home = demo.build_home(self.base)
        env = demo.child_env(home)
        self.assertEqual(env.get("PATH"), os.environ.get("PATH"))

    def _run_demo(self, argv):
        """Run demo.run() without launching a child, capturing where it built."""
        import tempfile
        made = {}
        # demo.tempfile is the global module, so the replacement must close
        # over the real mkdtemp or it calls itself.
        real_mkdtemp = tempfile.mkdtemp

        def fake_mkdtemp(prefix=""):
            made["path"] = real_mkdtemp(prefix=prefix)
            return made["path"]

        with mock.patch.object(demo.tempfile, "mkdtemp", fake_mkdtemp), \
             mock.patch.object(demo.subprocess, "run",
                               return_value=mock.Mock(returncode=0)), \
             mock.patch("builtins.print"):
            demo.run(argv)
        return Path(made["path"])

    def test_the_sandbox_is_removed_afterwards(self):
        self.assertFalse(self._run_demo([]).exists())

    def test_keep_leaves_it_for_poking_at(self):
        import shutil
        kept = self._run_demo(["--keep"])
        self.addCleanup(shutil.rmtree, kept, True)
        self.assertTrue(kept.exists())

    def test_the_header_lands_before_the_screens_it_introduces(self):
        """Two writers, one file, and only one of them is buffered.

        The header goes through `print`, which writes into Python's buffer.
        The child inherits the descriptor and writes straight to it. Piped,
        the buffer is not handed over until the parent gets round to it, so
        the three lines saying this is a practice run arrive after the
        practice run and read as a verdict on it.

        The child is stood in for by a write to the same descriptor, which
        is all inheriting one amounts to. `_run_demo` above replaces
        `print` outright and could not see this either way, and a StringIO
        has no descriptor for the second writer to share.
        """
        import subprocess
        import tempfile
        with tempfile.TemporaryFile("w+") as fh:
            piped = open(fh.fileno(), "w", buffering=8192, closefd=False)

            def child(*args, **kwargs):
                os.write(fh.fileno(), b"[the first setup screen]\n")
                return subprocess.CompletedProcess(args[0] if args else [], 0)

            with mock.patch.object(demo.sys, "stdout", piped), \
                 mock.patch.object(demo.subprocess, "run", side_effect=child):
                demo.run([])
            piped.flush()
            fh.seek(0)
            out = fh.read()

        self.assertIn("practice run", out)
        self.assertIn("[the first setup screen]", out)
        self.assertLess(out.index("practice run"),
                        out.index("[the first setup screen]"),
                        "the header arrived after the screens it introduces")




# The sentinel for "the reader pressed Enter", so a test cannot
# accidentally type the empty string and mean something else.
ENTER = object()


class SpeaksToTheUser(unittest.TestCase):
    """Copy, held to the standard the first version failed.

    That version opened with "Three things it cannot guess for you." — third
    person, about the tool, telling you nothing — and prompted with
    "change them? colon-separated paths [keep]", which never mentions that
    Enter is what moves you on. The first person to use it did not know.
    """

    def prompts(self) -> list[tuple[str, str]]:
        """Every question setup can ask, as (question, what Enter does).

        The two are kept apart on purpose. This used to hand back one string
        the stub had built itself, `f"{question}  (Enter = {enter_does})"`,
        and the test below then looked for "Enter =" in it. That is a fact
        about the stub: it held whatever setup passed in, including nothing
        at all, so the check could not fail and did not for months.
        """
        import io
        from workmap import setup
        asked = []

        def record(question, *, enter_does, default=""):
            asked.append((question, enter_does))
            return default

        with mock.patch.object(setup.ui, "ask", record), \
             mock.patch.object(setup.sys.stdin, "isatty", return_value=True), \
             mock.patch.object(setup.config, "save_config"), \
             mock.patch.object(setup, "append_init", return_value=True), \
             mock.patch.object(ui.sys, "stdout", io.StringIO()), \
             mock.patch("builtins.print"):
            setup.run([])
        return asked

    def test_every_question_says_what_enter_will_do(self):
        found = self.prompts()
        self.assertTrue(found, "setup asked nothing at all")
        for question, enter_does in found:
            self.assertTrue(enter_does.strip(),
                            f"this prompt leaves you guessing: {question!r}")

    def test_what_enter_does_reads_as_an_answer_and_not_a_label(self):
        """"[keep]" was the version nobody understood. What goes here is the
        answer Enter picks, in the words the question was asked in."""
        for question, enter_does in self.prompts():
            with self.subTest(question=question):
                self.assertNotIn("Enter", enter_does,
                                 f"says Enter twice: {enter_does!r}")
                self.assertEqual(enter_does, enter_does.strip())
                self.assertFalse(enter_does.startswith(("[", "(")),
                                 f"a label, not an answer: {enter_does!r}")

    def test_the_hint_reaches_the_screen_beside_the_question(self):
        """The check above reads what setup hands to ask(). This one reads
        what the person actually sees, because a prompt that names its
        default and never prints it is the prompt that failed the first time.
        """
        seen = []
        with mock.patch("builtins.input", lambda p="": seen.append(p) or ""):
            ui.ask("Where do you keep your code?", enter_does="keep ~/dev")
        self.assertEqual(len(seen), 1)
        shown = T.strip_ansi(seen[0])
        self.assertIn("Where do you keep your code?", shown)
        self.assertIn("Enter = keep ~/dev", shown)

    def test_every_question_is_addressed_to_a_person(self):
        for question, _ in self.prompts():
            self.assertTrue(question[0].isupper(),
                            f"reads like a log line, not a question: {question!r}")
            self.assertTrue(question.split("(")[0].strip().endswith("?"),
                            f"not actually a question: {question!r}")

    def shell_step(self, answer, taken=()):
        """Run step three with one answer, and report what it did."""
        from workmap import setup
        wrote, seen = [], {}

        def record(q, *, enter_does, default=""):
            seen["enter_does"] = enter_does
            seen["default"] = default
            return default if answer is ENTER else answer

        with mock.patch.object(setup.ui, "ask", record), \
             mock.patch.object(setup.sys.stdin, "isatty", return_value=True), \
             mock.patch.object(setup, "already_wired", return_value=False), \
             mock.patch.object(setup, "name_is_taken",
                               side_effect=lambda n, rc: n in taken), \
             mock.patch.object(setup, "append_init",
                               side_effect=lambda rc, line, **kw:
                                   wrote.append((line, kw.get("name"))) or True), \
             mock.patch.object(ui.sys, "stdout", io.StringIO()), \
             mock.patch("builtins.print"):
            state, rc = setup._setup_shell(interactive=True)
        return {"state": state, "wrote": wrote, **seen}

    def test_pressing_enter_does_what_the_prompt_said_it_would(self):
        """The promise and the behaviour are two separate expressions, and
        only the promise was ever read. `(Enter = skip)` with a default of
        yes edits somebody's shell startup file after telling them it would
        not, which is the one thing this screen must never do.

        Which way round it should be is a decision, and the decision moved:
        Enter adds the line now, because the two questions before it are also
        taken by Enter and the likeliest guided run was ending with the
        command the tool is named for not installed. So this asserts the two
        agree rather than asserting one of them, and holds if it moves again.
        """
        got = self.shell_step(ENTER)
        promised = got["enter_does"].strip().lower()
        said_yes = promised.startswith(("yes", "add"))
        self.assertTrue(said_yes or promised.startswith(("skip", "no")),
                        f"Enter = {promised!r} answers neither way")
        self.assertEqual(bool(got["wrote"]), said_yes,
                         f"Enter = {promised!r}, and it "
                         f"{'wrote' if got['wrote'] else 'wrote nothing'}")
        self.assertEqual(got["state"], "wired" if said_yes else "skipped")

    def test_the_other_answer_is_the_one_that_is_left(self):
        """A prompt only one answer can reach is not a question. Whichever
        way Enter goes, typing the opposite has to work."""
        for typed, expect in (("y", "wired"), ("n", "skipped")):
            with self.subTest(typed=typed):
                got = self.shell_step(typed)
                self.assertEqual(got["state"], expect)
                self.assertEqual(bool(got["wrote"]), expect == "wired")

    def test_a_work_command_they_already_have_is_not_shadowed(self):
        """`work` is an ordinary word and an ordinary personal alias, and
        the code that generates the function says so. Enter answers yes now,
        so somebody with their own `work` would have had it taken over in
        every new tab without typing anything."""
        got = self.shell_step(ENTER, taken=("work",))
        self.assertEqual(len(got["wrote"]), 1)
        self.assertIn("--name", got["wrote"][0][0],
                      "installed itself as `work` over theirs")
        self.assertNotIn("--name work", got["wrote"][0][0])
        self.assertEqual(got["wrote"][0][1], "wm",
                         "labelled their file with the wrong name")

    def test_a_name_nobody_is_using_is_left_alone(self):
        """The other half: renaming when there is no clash would give
        everybody a command they never heard of."""
        got = self.shell_step(ENTER)
        self.assertEqual(len(got["wrote"]), 1)
        self.assertNotIn("--name", got["wrote"][0][0])

    def test_a_work_program_on_PATH_counts_as_taken_too(self):
        """Two ways to already have one, and only the startup file half was
        being exercised. A `work` script in ~/bin never appears in an rc
        file, and shadowing it is the same harm."""
        import tempfile
        from workmap import setup
        with tempfile.TemporaryDirectory() as tmp:
            rc = Path(tmp) / ".zshrc"
            rc.write_text("# nothing of theirs in here\n")
            self.assertFalse(setup.name_is_taken("work", rc),
                             "premise: nothing is taken yet")
            with mock.patch.object(setup.shutil, "which",
                                   side_effect=lambda n: "/usr/local/bin/work"
                                   if n == "work" else None):
                self.assertTrue(setup.name_is_taken("work", rc))
                self.assertEqual(setup.free_name(rc), "wm")

    def test_our_own_line_is_not_mistaken_for_a_command_of_theirs(self):
        """Setup has to be re-runnable, and the line it wrote last time
        mentions the name. Reading that back as a clash renames the command
        on every re-run until it runs out of names."""
        import tempfile
        from workmap import setup
        with tempfile.TemporaryDirectory() as tmp:
            rc = Path(tmp) / ".zshrc"
            setup.append_init(rc, setup.init_line("zsh"), name="work")
            self.assertFalse(setup.name_is_taken("work", rc))
            self.assertEqual(setup.free_name(rc), "work")

    def test_the_line_it_writes_is_labelled_with_what_it_installed(self):
        """Through the real `append_init`, because the tests above replace
        it and can only see what they were handed.

        This comment is what somebody reads when they open their own startup
        file months later and want to know what put a line there. Naming a
        command they were never given sends them looking for it.
        """
        import tempfile
        from workmap import setup
        with tempfile.TemporaryDirectory() as tmp:
            rc = Path(tmp) / ".zshrc"
            rc.write_text("alias work='cd ~/co'\n")
            name = setup.free_name(rc)
            self.assertEqual(name, "wm", "premise: `work` is taken here")
            setup.append_init(rc, setup.init_line("zsh", name=name), name=name)
            body = rc.read_text()
        comment = next(ln for ln in body.splitlines()
                       if ln.startswith("# workmap:"))
        self.assertIn(f"`{name}`", comment, f"comment reads {comment!r}")
        self.assertIn("alias work=", body, "edited a line that was theirs")

    def test_the_card_that_tells_you_to_do_it_by_hand_names_the_right_one(self):
        """The step offers `wm` when `work` is taken. This card used to print
        the `work` line regardless, so somebody who declined was told by hand
        to install a different command from the one they had just been shown.
        """
        import tempfile
        from workmap import setup
        buf = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            rc = Path(tmp) / ".zshrc"
            rc.write_text("alias work='cd ~/co'\n")
            with mock.patch.object(setup, "rc_path", return_value=rc), \
                 mock.patch.object(setup, "_setup_roots", return_value=[]), \
                 mock.patch.object(setup, "_setup_agents",
                                   return_value=({}, "none")), \
                 mock.patch.object(setup, "_setup_shell",
                                   return_value=("skipped", rc)), \
                 mock.patch.object(setup.sys.stdin, "isatty",
                                   return_value=False), \
                 mock.patch.object(ui.sys, "stdout", buf), \
                 mock.patch("builtins.print",
                            lambda *a, **k: buf.write(" ".join(map(str, a)) + "\n")):
                setup.run([])
        text = T.strip_ansi(buf.getvalue())
        self.assertIn("--name wm", text,
                      "told them to install a command they were not offered")

    def test_a_write_that_fails_is_not_reported_as_wired(self):
        """The same lie as the decline path, by a different route.

        Saying yes and then not being able to write the file lands on the
        finish card: "wired" heads it "you're all set" and tells the reader
        to open a new tab and run `work`, which is not there. A read-only rc
        file, a symlink into somewhere unwritable, a full disk. `append_init`
        already answers False for all of them and nothing was reading it.
        """
        from workmap import setup
        said = []
        with mock.patch.object(setup.ui, "ask",
                               lambda q, *, enter_does, default="": "y"), \
             mock.patch.object(setup.sys.stdin, "isatty", return_value=True), \
             mock.patch.object(setup, "already_wired", return_value=False), \
             mock.patch.object(setup, "append_init", return_value=False), \
             mock.patch.object(ui.sys, "stdout", io.StringIO()), \
             mock.patch("builtins.print",
                        lambda *a, **k: said.append(" ".join(map(str, a)))):
            state, rc = setup._setup_shell(interactive=True)
        self.assertEqual(state, "skipped")
        text = T.strip_ansi("\n".join(said))
        self.assertIn("by hand", text,
                      "said nothing about the line still needing adding")
        self.assertIn(str(rc.name), text, "did not name the file to edit")

    def test_a_line_already_there_is_not_added_twice(self):
        """Setup is meant to be safe to re-run, and this is the path a
        re-run takes. Appending a second `eval` is not fatal and is not
        invisible either: it is in the file the reader opens when they want
        to know what workmap did to their shell.
        """
        from workmap import setup
        asked, wrote = [], []
        with mock.patch.object(setup.ui, "ask",
                               lambda q, **k: asked.append(q) or "y"), \
             mock.patch.object(setup.sys.stdin, "isatty", return_value=True), \
             mock.patch.object(setup, "already_wired", return_value=True), \
             mock.patch.object(setup, "append_init",
                               side_effect=lambda rc, line: wrote.append(rc)), \
             mock.patch.object(ui.sys, "stdout", io.StringIO()), \
             mock.patch("builtins.print"):
            state, _ = setup._setup_shell(interactive=True)
        self.assertEqual(state, "already")
        self.assertEqual(wrote, [], "wrote the line a second time")
        self.assertEqual(asked, [], "asked to do something already done")

    def test_enter_keeps_the_agent_already_chosen(self):
        """It used to take the first agent on PATH, so re-running setup and
        pressing Enter, which the screen invites, replaced a choice that had
        already been made.

        The label beside Enter has to name that choice. Naming "none" while
        returning the real default is the same lie as the shell prompt above.
        """
        from workmap import setup
        seen = {}

        def record(q, *, enter_does, default=""):
            seen["enter_does"] = enter_does
            seen["default"] = default
            return default

        with mock.patch.object(setup.config, "default_agent",
                               return_value="codex"), \
             mock.patch.object(setup, "detect_agents",
                               return_value={"claude": "claude",
                                             "codex": "codex"}), \
             mock.patch.object(setup.ui, "ask", record), \
             mock.patch.object(setup.sys.stdin, "isatty", return_value=True), \
             mock.patch.object(ui.sys, "stdout", io.StringIO()), \
             mock.patch("builtins.print"):
            _, default = setup._setup_agents(interactive=True)
        self.assertEqual(seen["enter_does"], seen["default"])
        self.assertEqual(default, "codex")

    def test_enter_keeps_the_roots_already_configured(self):
        """"Use these? (Enter = yes)" has to mean yes. Answering nothing used
        to be read as an empty list, which wiped them.

        And the label has to say yes, not no: behaviour alone was pinned, so
        `enter_does="no"` with a default that kept the roots still passed.
        """
        from workmap import setup
        seen = {}

        def record(q, *, enter_does, default=""):
            seen["enter_does"] = enter_does
            seen["default"] = default
            return default

        with mock.patch.object(setup.config, "configured_roots",
                               return_value=[Path("/x/dev")]), \
             mock.patch.object(setup.ui, "ask", record), \
             mock.patch.object(setup.sys.stdin, "isatty", return_value=True), \
             mock.patch.object(ui.sys, "stdout", io.StringIO()), \
             mock.patch("builtins.print"):
            roots = setup._setup_roots(interactive=True)
        self.assertEqual(seen["enter_does"], "yes")
        self.assertEqual(roots, ["/x/dev"])

    def test_nothing_else_in_the_package_reads_a_line_from_the_person(self):
        """`ask()` makes `enter_does` mandatory, and that only holds for
        prompts that go through it. `setup.py` kept a private `_ask()` with no
        such argument sitting beside it: nothing called it, so nothing caught
        it, and it was a ready-made way around the rule for whoever added the
        next question. The two that are left both name what Enter does.
        """
        import ast
        repo = Path(__file__).resolve().parent.parent
        found = set()
        for path in sorted(repo.joinpath("workmap").rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                for inner in ast.walk(node):
                    if (isinstance(inner, ast.Call)
                            and isinstance(inner.func, ast.Name)
                            and inner.func.id == "input"):
                        found.add((path.relative_to(repo).as_posix(), node.name))
        self.assertEqual(sorted(found), [
            ("workmap/cli.py", "pick_agent"),
            ("workmap/tui/onboarding.py", "ask"),
        ], "a new prompt: does it say what Enter will do?")

    def test_ask_cannot_be_called_without_naming_the_default(self):
        """The signature is what stops this regressing."""
        with self.assertRaises(TypeError):
            ui.ask("Where?")

    def test_the_opening_card_says_what_is_about_to_happen(self):
        with mock.patch.object(ui.sys.stdout, "isatty", return_value=False):
            text = " ".join(ui.title_card(["First thing", "Second thing"]))
        self.assertIn("Let's get you set up", text)
        self.assertIn("First thing", text)
        self.assertIn("Second thing", text)
        self.assertIn("Press Enter", text, "the key affordance must be stated")

    def test_no_screen_talks_about_the_tool_in_the_third_person(self):
        import io
        from workmap import setup
        buf = io.StringIO()
        with mock.patch.object(setup.sys.stdin, "isatty", return_value=False), \
             mock.patch.object(ui.sys, "stdout", buf), \
             mock.patch("builtins.print", lambda *a, **k:
                        buf.write(" ".join(str(x) for x in a) + "\n")):
            setup.run([])
        text = T.strip_ansi(buf.getvalue())
        for phrase in ("it cannot", "it can't", "cannot guess"):
            self.assertNotIn(phrase, text.lower(),
                             f"talks about itself instead of to you: {phrase!r}")


class TellsYouWhatToType(unittest.TestCase):
    """Naming a command is not teaching it.

    The finish card said `work — pick a project and start working`, and the
    first person to read it typed `work ` and stopped, because nothing on
    screen showed that it takes a project name or that bare `work` offers a
    list.
    """

    def finish_card(self, *, shell_state: str, projects):
        import io
        from workmap import config, setup
        buf = io.StringIO()
        with mock.patch.object(setup, "_setup_roots", return_value=[]), \
             mock.patch.object(setup, "_setup_agents", return_value=({}, "claude")), \
             mock.patch.object(setup, "_setup_shell",
                               return_value=(shell_state, Path("~/.zshrc"))), \
             mock.patch.object(setup, "_a_project_under",
                               return_value=projects[0] if projects else ""), \
             mock.patch.object(config, "project_dirs",
                               return_value=[(n, Path(n)) for n in projects]), \
             mock.patch.object(setup.sys.stdin, "isatty", return_value=False), \
             mock.patch.object(ui.sys, "stdout", buf), \
             mock.patch("builtins.print", lambda *a, **k:
                        buf.write(" ".join(str(x) for x in a) + "\n")):
            setup.run([])
        return T.strip_ansi(buf.getvalue())

    def test_it_shows_the_command_takes_a_project_name(self):
        text = self.finish_card(shell_state="already", projects=["acme-api", "acme-web"])
        self.assertIn("work acme-api", text,
                      "the shape `work <project>` must be shown, not implied")

    def test_the_example_uses_a_project_you_actually_have(self):
        """A placeholder is the reason people type the placeholder."""
        text = self.finish_card(shell_state="already", projects=["zebra-service"])
        self.assertIn("work zebra-service", text)
        self.assertNotIn("my-app", text)

    def test_bare_work_is_explained_too(self):
        text = self.finish_card(shell_state="already", projects=["acme-api"])
        self.assertIn("pick one by number", text)

    def test_a_fresh_shell_is_demanded_before_anything_else(self):
        """Nothing on that card works in the tab that just ran setup."""
        text = self.finish_card(shell_state="wired", projects=["acme-api"])
        self.assertIn("open a new terminal tab", text.lower())
        self.assertLess(text.lower().index("open a new terminal tab"),
                        text.index("work acme-api"),
                        "the blocker has to come before the instructions")

    def test_no_new_tab_needed_when_the_shell_was_already_wired(self):
        text = self.finish_card(shell_state="already", projects=["acme-api"])
        self.assertNotIn("open a new terminal tab", text.lower())

    def test_it_survives_having_no_projects_at_all(self):
        text = self.finish_card(shell_state="already", projects=[])
        self.assertIn("work", text)

    def test_declining_does_not_end_by_telling_you_to_run_work(self):
        """Enter is the decline, so this is the likeliest first run. It used
        to finish on a card headed "you're all set" telling the reader to open
        a new tab and run a command that had just not been installed."""
        text = self.finish_card(shell_state="skipped", projects=["acme-api"])
        self.assertNotIn("work acme-api", text)
        self.assertNotIn("you're all set", text.lower(),
                         "a run where a step was skipped is not all set")
        # It has to leave them able to finish the job by hand.
        self.assertIn("workmap shell-init", text)
        self.assertIn(".zshrc", text)
        self.assertIn("workmap", text, "the half that does work is still there")


class WrongProjectName(unittest.TestCase):
    """A dead end is where a CLI stops feeling friendly."""

    def message(self, name, known):
        from workmap import cli, config
        with mock.patch.object(config, "project_dirs",
                               return_value=[(n, Path(n)) for n in known]):
            return cli.print_no_such_project(name)

    def test_a_typo_is_matched_to_the_real_name(self):
        text = self.message("acme-wbe", ["acme-web", "sandbox"])
        self.assertIn("Did you mean: acme-web?", text)

    def test_a_fragment_matches_too(self):
        text = self.message("market", ["marketing-site", "sandbox"])
        self.assertIn("marketing-site", text)

    def test_an_unrecognisable_name_gets_the_list_instead(self):
        text = self.message("zzzz", ["alpha", "beta"])
        self.assertIn("You have: alpha, beta", text)

    def test_a_long_list_is_summarised_not_dumped(self):
        text = self.message("zzzz", [f"p{i}" for i in range(30)])
        self.assertIn("and 22 more", text)

    def test_it_always_says_how_to_get_a_list(self):
        for known in ([], ["alpha"], ["acme-web"]):
            self.assertIn("no project called", self.message("nope", known))

    def test_no_projects_at_all_points_at_the_roots_setting(self):
        text = self.message("nope", [])
        self.assertIn("roots", text.lower())


class TheAnswerAQuestionComesBackWith(unittest.TestCase):
    """`ask` prints what Enter will do. This is whether it then does it.

    The prompts are checked elsewhere against the text they print. What that
    cannot see is the value handed back, and the two halves of the promise
    are only worth anything together.
    """

    def answered(self, typed):
        with mock.patch("builtins.input", **typed), \
             mock.patch.object(ui.sys, "stdout", io.StringIO()), \
             mock.patch("builtins.print"):
            return ui.ask("Use these?", enter_does="yes", default="~/dev")

    def test_pressing_enter_gives_back_what_it_said_it_would(self):
        self.assertEqual(self.answered({"return_value": ""}), "~/dev")

    def test_whitespace_alone_is_still_pressing_enter(self):
        self.assertEqual(self.answered({"return_value": "   "}), "~/dev")

    def test_typing_something_gives_back_that(self):
        self.assertEqual(self.answered({"return_value": "~/code"}), "~/code")

    def test_giving_up_keeps_the_answer_that_was_on_screen(self):
        """Ctrl-C and Ctrl-D at a prompt offering "Enter = yes" must not be
        read as "no". Setup writes the answer to the config file, so an empty
        one here is what takes the reader's roots away."""
        for interrupt in (EOFError, KeyboardInterrupt):
            with self.subTest(key=interrupt.__name__):
                self.assertEqual(self.answered({"side_effect": interrupt}),
                                 "~/dev")


class ShorteningAPathForTheScreen(unittest.TestCase):
    def test_a_directory_inside_home_is_shortened(self):
        home = Path(os.path.expanduser("~"))
        self.assertEqual(ui.path_label(home / "dev" / "Company"),
                         os.path.join("~", "dev", "Company"))

    def test_home_itself_is_just_a_tilde(self):
        self.assertEqual(ui.path_label(os.path.expanduser("~")), "~")

    def test_a_sibling_of_home_is_not_mistaken_for_a_child_of_it(self):
        """A string prefix test turns /Users/glen2/dev into ~2/dev, which is
        not a path and is not where their code is."""
        home = str(os.path.expanduser("~"))
        self.assertEqual(ui.path_label(home + "2/dev"), home + "2/dev")


class TheDemoRunsThisCopyInItsOwnHome(unittest.TestCase):
    """`workmap demo` walks a person through the real first run, so what
    keeps it a practice run is which program it starts and what HOME it
    starts it with.

    Both are already right. Neither was checked: the tests around it call
    `child_env` and `build_home` directly, and a helper that returns the
    correct environment proves nothing about whether `run` passes it on. This
    drives `run` and reads the call it made.
    """

    def invoked(self, argv=None, returncode=0):
        import sys as _sys
        seen = {}

        def fake_run(cmd, **kw):
            seen["cmd"] = list(cmd)
            seen["env"] = kw.get("env") or {}
            return mock.Mock(returncode=returncode)

        with mock.patch.object(demo.subprocess, "run", side_effect=fake_run), \
             mock.patch("builtins.print"):
            seen["code"] = demo.run(list(argv or []))
        seen["python"] = _sys.executable
        return seen

    def test_it_starts_this_copy_and_not_whatever_is_on_path(self):
        """A `workmap` on PATH is a different build, and on a machine that
        has none this fails with "command not found" in place of the walk
        through it is meant to be showing you."""
        seen = self.invoked()
        self.assertEqual(seen["cmd"][:3],
                         [seen["python"], "-m", "workmap.cli"])

    def test_the_demo_keeps_the_shell_the_reader_is_in(self):
        """Forcing SHELL to zsh shows a bash or fish user a ~/.zshrc line.
        current_shell is pinned; the demo's own copy of the choice was not."""
        with mock.patch.dict(os.environ, {"SHELL": "/bin/bash"}):
            env = demo.child_env(Path("/tmp/workmap-demo-home"))
        self.assertEqual(env["SHELL"], "/bin/bash")

    def test_it_walks_through_setup_and_not_another_command(self):
        self.assertEqual(self.invoked()["cmd"][-1], "setup")

    def test_the_child_gets_the_pretend_home_and_not_yours(self):
        """This is the whole safety property. Setup writes a config file and
        offers to edit a shell rc, and against the real HOME the practice run
        would do both to the machine you are sitting at."""
        seen = self.invoked()
        home = Path(seen["env"]["HOME"])
        self.assertNotEqual(home, Path.home())
        self.assertIn("workmap-demo-", str(home))

    def test_the_child_cannot_inherit_this_machines_roots(self):
        seen = self.invoked()
        for leaked in ("WORKMAP_ROOTS", "DEVSTACK_ROOTS", "WORKMAP_STATE_DIR"):
            self.assertNotIn(leaked, seen["env"])

    def test_what_setup_exited_with_is_what_the_demo_exits_with(self):
        self.assertEqual(self.invoked(returncode=3)["code"], 3)
        self.assertEqual(self.invoked(returncode=0)["code"], 0)


class WhatSetupWritesDown(unittest.TestCase):
    """The three answers, and what reaches the settings file.

    The questions are checked above. This is the step after them, where an
    answer is turned into a config file, and where the screen can say
    "Saved" having saved something other than what was asked.
    """

    def saved(self, *, roots, agents, default_agent, existing=None):
        import tempfile
        from workmap import setup
        cfg = dict(existing if existing is not None else
                   {"roots": ["/old/dev"], "agents": {"codex": "codex"},
                    "default_agent": "codex"})
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        written: dict = {}
        with mock.patch.object(setup, "_setup_roots", return_value=roots), \
             mock.patch.object(setup, "_setup_agents",
                               return_value=(agents, default_agent)), \
             mock.patch.object(setup, "_setup_shell",
                               return_value=("skipped", Path(tmp.name) / "rc")), \
             mock.patch.object(setup.config, "load_config", return_value=cfg), \
             mock.patch.object(setup.config, "save_config",
                               side_effect=lambda c: written.update(c)), \
             mock.patch.object(setup.sys.stdin, "isatty", return_value=True), \
             mock.patch.object(ui.sys, "stdout", io.StringIO()), \
             mock.patch("builtins.print"):
            setup.run([])
        return written

    def test_answering_nothing_leaves_the_roots_you_had(self):
        """Setup is meant to be safe to re-run. Writing an empty answer
        through takes away every root the reader already had, and the screen
        that follows says "Saved"."""
        got = self.saved(roots=[], agents={}, default_agent="codex")
        self.assertEqual(got["roots"], ["/old/dev"])

    def test_naming_roots_replaces_the_old_ones(self):
        got = self.saved(roots=["/new/dev"], agents={}, default_agent="codex")
        self.assertEqual(got["roots"], ["/new/dev"])

    def test_an_agent_you_typed_in_is_kept_under_its_own_name(self):
        got = self.saved(roots=[], agents={"aider": "aider --model sonnet"},
                         default_agent="aider")
        self.assertEqual(got["agents"]["aider"], "aider --model sonnet")
        self.assertEqual(got["agents"]["codex"], "codex",
                         "replaced the agents already configured")

    def test_changing_which_agent_starts_takes_effect(self):
        got = self.saved(roots=[], agents={}, default_agent="claude")
        self.assertEqual(got["default_agent"], "claude")

    def test_a_preview_saves_nothing_at_all(self):
        """Piped, setup says on screen that nothing will be saved."""
        from workmap import setup
        with mock.patch.object(setup, "_setup_roots", return_value=["/new"]), \
             mock.patch.object(setup, "_setup_agents",
                               return_value=({}, "claude")), \
             mock.patch.object(setup, "_setup_shell",
                               return_value=("skipped", Path("/tmp/rc"))), \
             mock.patch.object(setup.config, "save_config",
                               side_effect=AssertionError("wrote the config")), \
             mock.patch.object(setup.sys.stdin, "isatty", return_value=False), \
             mock.patch.object(ui.sys, "stdout", io.StringIO()), \
             mock.patch("builtins.print"):
            self.assertEqual(setup.run([]), 0)


class IsTheShellAlreadyWired(unittest.TestCase):
    """Setup has to be re-runnable, so it asks the rc file rather than
    remembering. What counts as an answer is the whole of it."""

    def wired(self, body):
        import tempfile
        from workmap import setup
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        rc = Path(tmp.name) / ".zshrc"
        rc.write_text(body, encoding="utf-8")
        return setup.already_wired(rc, setup.init_line("zsh"))

    def test_a_live_init_line_counts(self):
        self.assertTrue(self.wired('eval "$(workmap shell-init zsh)"\n'))

    def test_a_commented_out_one_does_not(self):
        """Someone who switched `work` off by putting a `#` in front of it
        was told "Already done" and had no way to switch it back on."""
        self.assertFalse(self.wired('# eval "$(workmap shell-init zsh)"\n'))
        self.assertFalse(self.wired('   #eval "$(workmap shell-init zsh)"\n'))

    def test_merely_mentioning_workmap_does_not(self):
        """An alias or a comment is not the `work` function."""
        self.assertFalse(self.wired("# workmap is great\nalias wm=workmap\n"))

    def test_a_rc_file_that_is_not_there_is_not_wired(self):
        from workmap import setup
        self.assertFalse(setup.already_wired(Path("/no/such/rc"),
                                             setup.init_line("zsh")))


class FindingTheAgentsYouHave(unittest.TestCase):
    def test_it_looks_up_the_program_and_not_the_whole_command_line(self):
        """`which("aider --model sonnet")` is never on PATH, so an agent
        configured with arguments reads as not installed."""
        from workmap import setup
        with mock.patch.object(
                setup.shutil, "which",
                side_effect=lambda w: "/usr/bin/aider" if w == "aider" else None):
            found = setup.detect_agents({"aider": "aider --model sonnet",
                                         "codex": "codex"})
        self.assertEqual(found, {"aider": "aider --model sonnet"})

    def test_the_table_here_is_the_table_the_rest_of_the_tool_uses(self):
        """Two lists of agent names in one program is one list that goes
        stale. Setup would offer one it cannot then save.

        Comparing keys alone left a command that changed on one side and not
        the other green: `cursor-agent` becoming `cursor` is exactly that.
        """
        from workmap import config, setup
        self.assertEqual(setup.AGENT_CANDIDATES, config.AGENT_DEFAULTS)


class TheAgentAnswerSetupTakes(unittest.TestCase):
    """What you type at the agent question, against what setup records.

    `detect_agents` and `workmap agent none` are pinned. The copy of each
    rule inside `_setup_agents` was not, so a typed-in command with
    arguments was filed under the whole line, and "none" could fall off the
    Enter default while the screen still offered it.
    """

    def answered(self, typed, *, found=None, previous="none"):
        from workmap import setup
        with mock.patch.object(setup, "detect_agents",
                               return_value=found or {"codex": "codex"}), \
             mock.patch.object(setup.config, "default_agent",
                               return_value=previous), \
             mock.patch.object(setup.ui, "ask",
                               lambda q, *, enter_does, default="": typed), \
             mock.patch.object(setup.sys.stdin, "isatty", return_value=True), \
             mock.patch.object(setup.shutil, "which",
                               side_effect=lambda w: "/bin/" + w
                               if w in ("aider", "codex") else None), \
             mock.patch.object(ui.sys, "stdout", io.StringIO()), \
             mock.patch("builtins.print"):
            return setup._setup_agents(interactive=True)

    def test_typing_none_turns_the_agent_off(self):
        agents, default = self.answered("none")
        self.assertEqual(agents, {})
        self.assertEqual(default, "none")

    def test_enter_keeps_none_when_the_agent_is_already_off(self):
        """Removing "none" from the key list still accepts the typed word,
        but drops it as an Enter default the moment the previous choice was
        none. The screen offers the word; Enter has to keep it."""
        from workmap import setup
        seen = {}

        def record(q, *, enter_does, default=""):
            seen["default"] = default
            return default

        with mock.patch.object(setup, "detect_agents",
                               return_value={"claude": "claude"}), \
             mock.patch.object(setup.config, "default_agent",
                               return_value="none"), \
             mock.patch.object(setup.ui, "ask", record), \
             mock.patch.object(setup.sys.stdin, "isatty", return_value=True), \
             mock.patch.object(ui.sys, "stdout", io.StringIO()), \
             mock.patch("builtins.print"):
            _, default = setup._setup_agents(interactive=True)
        self.assertEqual(seen["default"], "none")
        self.assertEqual(default, "none")

    def test_picking_a_known_agent_by_name_is_not_a_literal_command(self):
        """`answer not in keys or answer != "none"` treats every real name
        as a fresh command, and would rewrite the configured launch line."""
        agents, default = self.answered(
            "codex", found={"codex": "codex --x"})
        self.assertEqual(agents, {})
        self.assertEqual(default, "codex")

    def test_a_typed_command_is_filed_under_its_program_name(self):
        agents, default = self.answered("aider --model sonnet", found={})
        self.assertEqual(agents, {"aider": "aider --model sonnet"})
        self.assertEqual(default, "aider")

    def test_the_installed_check_looks_up_the_program_token(self):
        """Same shape as detect_agents: which of the whole line is never on
        PATH, so a typed-in agent with arguments always warned as missing."""
        from workmap import setup
        said = []
        with mock.patch.object(setup, "detect_agents", return_value={}), \
             mock.patch.object(setup.config, "default_agent",
                               return_value="none"), \
             mock.patch.object(setup.ui, "ask",
                               lambda q, *, enter_does, default="":
                               "aider --model sonnet"), \
             mock.patch.object(setup.sys.stdin, "isatty", return_value=True), \
             mock.patch.object(setup.shutil, "which",
                               side_effect=lambda w: "/bin/aider"
                               if w == "aider" else None), \
             mock.patch.object(setup.ui, "say",
                               side_effect=lambda m: said.append(T.strip_ansi(m))), \
             mock.patch.object(ui.sys, "stdout", io.StringIO()), \
             mock.patch("builtins.print"):
            agents, default = setup._setup_agents(interactive=True)
        self.assertEqual(agents, {"aider": "aider --model sonnet"})
        self.assertEqual(default, "aider")
        self.assertFalse(any("isn't installed" in m for m in said),
                         f"warned about a program that is on PATH: {said}")


class TheClosingExample(unittest.TestCase):
    """The name on `work <project>` at the end of setup.

    It has to be a project the reader can reach: a directory directly under
    the roots they just chose, addressable, and not a dot entry. Offering a
    plain file, a `.git`, or a name from the roots they just replaced is the
    screen contradicting the rule it explained a page ago.
    """

    def under(self, root_layout, *, roots=None, config_roots=None):
        """root_layout maps names to 'dir' / 'file' / 'dotdir'."""
        import tempfile
        from workmap import config, setup
        tmp = tempfile.mkdtemp(prefix="workmap-setup-ex-")
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, True))
        root = Path(tmp) / "dev"
        root.mkdir()
        for name, kind in root_layout.items():
            path = root / name
            if kind == "file":
                path.write_text("x")
            else:
                path.mkdir()
        chosen = roots if roots is not None else [str(root)]
        with mock.patch.object(config, "ROOTS",
                               [Path(p) for p in (config_roots or [])]):
            return setup._a_project_under(chosen)

    def test_a_plain_file_is_not_offered(self):
        self.assertEqual(self.under({"README.md": "file", "acme": "dir"}),
                         "acme")

    def test_a_dot_directory_is_not_offered(self):
        self.assertEqual(self.under({".git": "dotdir", "acme": "dir"}),
                         "acme")

    def test_a_name_a_shell_cannot_take_is_not_offered(self):
        """A zero-width space makes addressable() false. It has to be the
        only entry: with a real project beside it, sort order can hide the
        bug by returning the good name first."""
        self.assertEqual(self.under({"\u200bhidden": "dir"}), "")

    def test_the_example_comes_from_the_roots_just_chosen(self):
        import tempfile
        from workmap import config, setup
        tmp = tempfile.mkdtemp(prefix="workmap-setup-ex-")
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, True))
        stale = Path(tmp) / "old"
        fresh = Path(tmp) / "new"
        stale.mkdir()
        (stale / "stale-app").mkdir()
        fresh.mkdir()
        (fresh / "fresh-app").mkdir()
        with mock.patch.object(config, "ROOTS", [stale]):
            self.assertEqual(setup._a_project_under([str(fresh)]),
                             "fresh-app")


class SetupWarningsAndPreviews(unittest.TestCase):
    def test_a_tilde_path_is_expanded_before_the_missing_warning(self):
        """`Path("~/dev").is_dir()` is always false. The warning is for a
        path that really is not there, not for the tilde spelling."""
        from workmap import setup
        said = []
        with mock.patch.object(setup.config, "configured_roots",
                               return_value=[]), \
             mock.patch.object(setup.config, "detect_roots",
                               return_value=[]), \
             mock.patch.object(setup.ui, "ask",
                               lambda q, *, enter_does, default="": "~"), \
             mock.patch.object(setup.sys.stdin, "isatty", return_value=True), \
             mock.patch.object(setup.ui, "say",
                               side_effect=lambda m: said.append(T.strip_ansi(m))), \
             mock.patch.object(ui.sys, "stdout", io.StringIO()), \
             mock.patch("builtins.print"):
            roots = setup._setup_roots(interactive=True)
        self.assertEqual(roots, ["~"])
        self.assertFalse(any("doesn't exist" in m for m in said),
                         f"warned about a home directory that exists: {said}")

    def test_a_piped_preview_does_not_claim_it_wired_the_shell(self):
        from workmap import setup
        with mock.patch.object(setup.sys.stdin, "isatty", return_value=False), \
             mock.patch.object(setup, "already_wired", return_value=False), \
             mock.patch.object(ui.sys, "stdout", io.StringIO()), \
             mock.patch("builtins.print"):
            state, _ = setup._setup_shell(interactive=False)
        self.assertEqual(state, "skipped")


if __name__ == "__main__":
    unittest.main(verbosity=2)
