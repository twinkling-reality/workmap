#!/usr/bin/env python3
"""What the tool says, checked against the rules it is supposed to follow.

The frame tests in test_tui.py feed the screen invented message strings,
because what they are measuring is geometry. That leaves the actual wording
pinned by nothing, which is how half of it stayed in a register the rest had
moved on from. These drive the real handlers and read the real strings.
"""
from __future__ import annotations

import io
import re
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from _helpers import bare_desk, proj, sess

from workmap import cli, model
from workmap.tui import app as tui
from workmap.tui import onboarding as ui
from workmap.tui.text import strip_ansi

REPO = Path(__file__).resolve().parent.parent

# The only em dashes in the package, all of them in scan.py, all of them
# matching the separator Terminal puts in its own window titles. This is data
# that arrives from outside, not prose anybody wrote, which is why it is the
# one exemption. Naming the literals rather than the file is the point: the
# exemption used to be `path.name == "scan.py"`, which covered every string in
# the module that reads titles, including the ones it prints.
SEPARATOR_LITERALS = frozenset({r"\s—\s*\d+×\d+\s*$", "—"})

SKIP_DIRS = frozenset({"tests", "__pycache__"})
BINARY_SUFFIXES = frozenset({".gif", ".png", ".jpg", ".ico", ".pyc"})


def package_literals():
    """(path, node) for every string literal in the package that is not a
    docstring. Docstrings are for whoever reads the source, not the user."""
    import ast
    for path in sorted(REPO.joinpath("workmap").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        docs = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef,
                                 ast.AsyncFunctionDef)):
                doc = ast.get_docstring(node, clean=False)
                if doc is not None:
                    docs.add(doc)
        for node in ast.walk(tree):
            if (isinstance(node, ast.Constant)
                    and isinstance(node.value, str)
                    and node.value not in docs):
                yield path, node


def gif_seconds(path: Path) -> float:
    """How long a GIF plays, by summing the delay on each of its frames.

    Written out rather than shelled out to ffprobe, which is a build-time
    dependency of the recordings and not of the suite. Checked against
    `ffprobe -count_frames` on both files: 7.56s and 6.24s, exactly.
    """
    d = path.read_bytes()
    assert d[:3] == b"GIF", path

    def sub_blocks(j: int) -> int:
        """Past the end of a chain of length-prefixed blocks."""
        while d[j]:
            j += d[j] + 1
        return j + 1

    i = 13
    if d[10] & 0x80:                       # global colour table
        i += 3 * (2 ** ((d[10] & 7) + 1))
    hundredths = 0
    while i < len(d) and d[i] != 0x3B:     # 0x3B is the trailer
        if d[i] == 0x21:                   # extension block
            if d[i + 1] == 0xF9:           # graphic control: carries the delay
                hundredths += int.from_bytes(d[i + 4:i + 6], "little")
            i = sub_blocks(i + 3 + d[i + 2])
        elif d[i] == 0x2C:                 # image descriptor
            local = d[i + 9]
            i += 10
            if local & 0x80:               # local colour table
                i += 3 * (2 ** ((local & 7) + 1))
            i = sub_blocks(i + 1)          # past the LZW code size
        else:
            raise AssertionError(f"unknown block {d[i]:#x} in {path.name}")
    return hundredths / 100.0


def tracked_files() -> list[Path]:
    """Every file the repository actually ships, relative to REPO.

    Asking git rather than walking the tree, so that a scratch file somebody
    left in the checkout cannot fail the suite. Falls back to a walk where
    there is no git, which is how this runs from an unpacked sdist.
    """
    import subprocess
    try:
        out = subprocess.run(["git", "-C", str(REPO), "ls-files", "-z"],
                             capture_output=True, text=True, timeout=30)
        if out.returncode == 0 and out.stdout:
            return sorted(Path(p) for p in out.stdout.split("\0") if p)
    except (OSError, subprocess.SubprocessError):
        pass
    return sorted(p.relative_to(REPO) for p in REPO.rglob("*")
                  if p.is_file() and ".git" not in p.parts)


def desk():
    d = bare_desk()
    d.projects = [
        proj("acme-web", "Homebrew", [
            sess("window", "Redesign the bottom bar", 862, wid=1),
            sess("bg", "npm dev:worker", 479, pids=[50479]),
            sess("bg", "npm dev:web", 83, pids=[42141]),
        ]),
        proj("marketing-site", "Ocean", [sess("window", "Refine it", 469, wid=2)]),
    ]
    d.mem = {"free_mb": 109, "swap_mb": "9800.5"}
    d.tracked, d.bg_all = 1414, 2
    d.profiles = ["Ocean", "Grass", "Homebrew"]
    d.cursor, d.scroll, d.color_cursor = 0, 0, 0
    d.expanded, d.mode = set(), "list"
    d.message, d.pending, d.blocked, d.advice = "", None, "", ""
    d._armed_sessions = []
    return d


def messages() -> dict:
    """Every message the list-mode handlers can produce, by the key that made
    it. Driven through _handle_list so these are the strings users get."""
    out = {}
    for key in ("k", "s", "w", "f", "o", "r", "t"):
        d = desk()
        with mock.patch.object(tui.actions, "retitle_all", return_value=3), \
             mock.patch.object(tui.actions, "focus_project"), \
             mock.patch.object(tui.actions, "organize_project",
                               return_value={"ok": True, "windows": 2}), \
             mock.patch.object(d, "refresh_data"):
            d._handle_list(key)
        if d.message:
            out[key] = strip_ansi(d.message)
    # The two that need a project with nothing to act on.
    d = desk()
    d.projects[0].sessions = [s for s in d.projects[0].sessions
                              if s.kind != "bg"]
    d._handle_list("k")
    out["k/none"] = strip_ansi(d.message)
    d = desk()
    d.cursor = -1
    d._handle_list("k")
    out["k/all"] = strip_ansi(d.message)
    out.update(answers())
    return out


def answers() -> dict:
    """What each confirmation says *after* `y`, by the key that armed it.

    These were reachable by no test at all, which is how `window(s)` and two
    lowercase log lines survived a rule that exists to stop exactly those.
    """
    out = {}
    plans = {
        "k": dict(kill_sessions=mock.Mock(
            return_value={"sessions": 2, "mb": 562, "pids": 2})),
        "k/all": dict(kill_sessions=mock.Mock(
            return_value={"sessions": 2, "mb": 562, "pids": 2})),
        "s": dict(stop_project_stack=mock.Mock(
            return_value={"servers_stopped": False, "reason": "",
                          "background": {"sessions": 2}})),
        "s/ok": dict(stop_project_stack=mock.Mock(
            return_value={"servers_stopped": True, "reason": "",
                          "background": {"sessions": 2}})),
        "w": dict(close_project_windows=mock.Mock(return_value=1)),
        "w/some": dict(close_project_windows=mock.Mock(return_value=0)),
    }
    for key, patched in plans.items():
        d = desk()
        if key == "k/all":
            d.cursor = -1
        with mock.patch.multiple(tui.actions, **patched), \
             mock.patch.object(d, "refresh_data"):
            d._handle_list(key[0])
            d._handle_list("y")
        if d.message:
            out[f"{key} confirmed"] = strip_ansi(d.message)
    # The two "there is nothing to lay out" branches, which put an internal
    # reason string on the bar with no sentence around it.
    for key, patched in (("o", dict(organize_project=mock.Mock(
                                return_value={"ok": False,
                                              "reason": "no Terminal windows"}))),
                         ("O", dict(organize_all=mock.Mock(
                                return_value={"ok": False,
                                              "reason": "no Terminal windows"})))):
        d = desk()
        with mock.patch.multiple(tui.actions, **patched), \
             mock.patch.object(d, "refresh_data"):
            d._handle_list(key)
        if d.message:
            out[f"{key} failed"] = strip_ansi(d.message)
    return out


def screens() -> dict:
    """Every other surface the tool prints, by what it is.

    `messages()` reaches what `_handle_list` puts on the status bar, and for a
    long time that was the whole of what the copy rules were held against. The
    bar is one line that appears after you press a key. The help text, the
    desk's own command strips and the footer, and all three setup screens are
    on screen far longer and were checked by nothing.
    """
    out = {"help text": cli.help_text()}

    # The widths that change what the desk draws, in the modes that change
    # what it says. The command strips and the footer live in here.
    for cols, rows in ((100, 40), (72, 24), (46, 14)):
        for name, key in (("desk", None), ("desk confirming", "k"),
                          ("desk colours", "c")):
            d = desk()
            if key:
                with mock.patch.object(d, "refresh_data"):
                    d._handle_list(key)
            out[f"{name} at {cols}x{rows}"] = "\n".join(
                strip_ansi(line) for line in d._compose(cols, rows))

    from workmap import setup
    buf = io.StringIO()
    with mock.patch.object(setup.ui, "ask",
                           lambda q, *, enter_does, default="": default), \
         mock.patch.object(setup.sys.stdin, "isatty", return_value=True), \
         mock.patch.object(setup.config, "save_config"), \
         mock.patch.object(setup, "append_init", return_value=True), \
         mock.patch.object(ui.sys, "stdout", buf), \
         redirect_stdout(buf):
        setup.run([])
    out["setup"] = strip_ansi(buf.getvalue())
    return out


class EveryOtherSurface(unittest.TestCase):
    """The same rules as EveryMessage, against the rest of the words.

    Splitting them is deliberate: a message is a sentence and is held to
    starting like one, while a command strip is a list of labels and is not.
    What both have to obey is the vocabulary.
    """

    def setUp(self):
        self.shown = screens()
        self.assertTrue(self.shown, "nothing was rendered at all")
        for what, text in self.shown.items():
            self.assertTrue(text.strip(), f"{what} rendered blank")

    def test_none_of_them_say_leftover(self):
        for what, text in self.shown.items():
            self.assertNotIn("leftover", text.lower(), what)

    def test_none_of_them_make_the_reader_do_the_agreement(self):
        for what, text in self.shown.items():
            self.assertNotIn("(s)", text, what)

    def test_none_of_them_contain_an_em_dash(self):
        for what, text in self.shown.items():
            self.assertNotIn("—", text, what)

    def test_the_desk_legend_and_the_setup_screens_are_really_in_here(self):
        """A gathering function that quietly stops gathering passes forever,
        which is how this whole surface went unchecked in the first place."""
        joined = "\n".join(self.shown.values())
        for expected in ("close windows", "workmap kill", "Let's get you set up."):
            self.assertIn(expected, joined)


class NoBannedWordAnywhereInThePackage(unittest.TestCase):
    """The rendering checks above only reach what a fixture can make happen.

    This reads the source instead, so a string that only shows up on a machine
    with a tmux server on it, or in a branch no fixture reaches, is still held
    to the vocabulary. Docstrings are excluded: they are for whoever is
    reading the code, same as the em dash rule above.
    """

    # The one literal that is the old word and is not copy: `reason_words`
    # matches it to translate records written before the tool settled on one
    # word, so that a log full of them reads as English. Named here rather
    # than exempting the file, the same way the em dash separators are, so a
    # second one has to be looked at instead of inheriting this.
    OLD_WORD_AS_DATA = frozenset({"leftovers"})

    def test_no_string_a_user_can_see_says_leftover(self):
        offenders = []
        for path, node in package_literals():
            if node.value in self.OLD_WORD_AS_DATA:
                continue
            if "leftover" in node.value.lower():
                offenders.append(f"{path.name}:{node.lineno}: {node.value[:60]}")
        self.assertEqual(offenders, [], "\n".join(offenders))

    def test_the_exemption_is_one_literal_and_it_is_still_a_token(self):
        """An exemption nobody checks is a hole. This one is only safe while
        the string is compared against and never printed, so it has to be
        exactly the token and nothing a sentence could contain."""
        from workmap import cli
        for word in self.OLD_WORD_AS_DATA:
            self.assertNotIn(" ", word, "an exempt literal that is prose")
            self.assertEqual(cli.reason_words(f"{word}:alpha"),
                             "orphans on alpha",
                             "exempt but not actually translating anything")
        found = {n.value for _, n in package_literals()
                 if "leftover" in n.value.lower()}
        self.assertEqual(found, set(self.OLD_WORD_AS_DATA),
                         "the package gained another one")

    def test_no_string_a_user_can_see_makes_them_pick_an_ending(self):
        """model.plural() exists so nobody writes "3 window(s)"."""
        offenders = []
        for path, node in package_literals():
            if "(s)" in node.value:
                offenders.append(f"{path.name}:{node.lineno}: {node.value[:60]}")
        self.assertEqual(offenders, [], "\n".join(offenders))

    def test_it_is_reading_a_realistic_number_of_strings(self):
        """If the walk breaks, both checks above pass on an empty list."""
        self.assertGreater(len(list(package_literals())), 200)


class NothingInHereNamesTheMachineItWasWrittenOn(unittest.TestCase):
    """This repository is meant to be handed to other people.

    Two narrower versions of this check used to live in `test_config.py` and
    `test_scan.py`, and both read `workmap/` alone. Everything they were
    guarding against had settled in `tests/` instead: a username in a sample
    `--user-data-dir`, a home directory in a list of home directories, a
    window title copied off a real desk. One check over everything that gets
    published replaces both, because the package was never the risky part. The
    risky part is a fixture, which is where real output gets pasted.

    Fixture project names are held to the same rule by convention rather than
    by a list, since a list of every private name is itself the thing you do
    not want to write down: the sample projects are the ones `demo.py` ships,
    `acme-api`, `acme-web`, `marketing-site` and `sandbox`.
    """

    # A username, the directory this happened to be developed under, and a
    # uid, which turns up inside socket paths. Kept as one tuple in one file
    # so that the exemption below can be exactly that file and nothing else.
    PRIVATE = ("glendonchin", "Technology", "tmux-501", "chesstinker")

    # The binary assets, which `read_text` cannot answer for and which are
    # checked as pictures by `TheReadmeImages` instead.
    BINARY_SUFFIXES = {".gif", ".png", ".jpg", ".ico"}

    def published_files(self):
        """What `git ls-files` says ships, so a scratch file in the checkout
        cannot fail this and nothing outside the repository is read."""
        for rel in tracked_files():
            path = REPO / rel
            if path.suffix in self.BINARY_SUFFIXES or not path.is_file():
                continue
            # The one file allowed to contain the words is the one that has to
            # name them in order to look for them. Exempted by path rather than
            # by spelling them some other way, so the list stays readable and a
            # second exempt file has to be argued for here.
            if path.resolve() == Path(__file__).resolve():
                continue
            yield path

    def offenders_in(self, paths):
        found = []
        for path in paths:
            try:
                src = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            for word in self.PRIVATE:
                if word in src:
                    found.append(f"{path.name}: {word}")
        return found

    def test_no_published_file_names_the_author_or_their_machine(self):
        offenders = self.offenders_in(self.published_files())
        self.assertEqual(offenders, [], "\n".join(offenders))

    def test_it_is_reading_a_realistic_number_of_files(self):
        """If the walk breaks, the check above passes on an empty list, which
        is the failure mode every source-reading test has."""
        found = list(self.published_files())
        self.assertGreater(len(found), 40, "the walk found almost nothing")
        names = {p.name for p in found}
        for expected in ("cli.py", "README.md", "ARCHITECTURE.md",
                         "install.sh", "pyproject.toml"):
            with self.subTest(file=expected):
                self.assertIn(expected, names)

    def test_it_would_actually_catch_one(self):
        """The check is a search for words that are not there, and a search
        that finds nothing passes whether or not it works."""
        with tempfile.TemporaryDirectory() as tmp:
            planted = Path(tmp) / "leak.py"
            planted.write_text(f'HOME = "/Users/{self.PRIVATE[0]}/dev"\n',
                               encoding="utf-8")
            self.assertTrue(self.offenders_in([planted]),
                            "a file with the word in it was reported clean")


class EveryMessage(unittest.TestCase):
    def setUp(self):
        self.said = messages()
        self.assertTrue(self.said, "no messages were produced")

    def test_none_of_them_make_the_reader_do_the_agreement(self):
        """"3 leftover(s)" asks the reader to pick the ending themselves, on
        every line it appears on. model.plural() exists so they do not."""
        for key, text in self.said.items():
            self.assertNotIn("(s)", text, f"{key}: {text}")

    def test_none_of_them_contain_an_em_dash(self):
        for key, text in self.said.items():
            self.assertNotIn("—", text, f"{key}: {text}")

    def test_none_of_them_say_leftover(self):
        """A word this tool made up, which the first person shown the screen
        did not understand. It is "orphaned", and the desk defines it inline.
        The `s` prompt kept saying it long after everything else stopped."""
        for key, text in self.said.items():
            self.assertNotIn("leftover", text.lower(), f"{key}: {text}")

    def test_they_are_sentences_not_log_lines(self):
        for key, text in self.said.items():
            self.assertTrue(text[0].isupper(), f"{key} starts lowercase: {text}")

    def test_every_confirmation_names_what_it_will_act_on(self):
        """A count and a size are not consent. The prompt has to say which
        project, because `k` means something different with and without one."""
        for key in ("k", "s", "w"):
            d = desk()
            d._handle_list(key)
            self.assertTrue(d.pending, f"{key} did not arm a confirmation")
            text = strip_ansi(d.message)
            self.assertIn("acme-web", text, f"{key}: {text}")
            # A question mark, not necessarily the last character: `w` asks
            # and then says who will ask again about what is still running.
            self.assertIn("?", text, f"{key} is not a question: {text}")

    def test_quitting_everything_says_so_rather_than_naming_a_project(self):
        d = desk()
        d.cursor = -1
        d._handle_list("k")
        self.assertIn("every project", strip_ansi(d.message))

    def test_a_confirmation_names_the_processes_it_will_signal(self):
        d = desk()
        d._handle_list("k")
        preview = " ".join(strip_ansi(x) for x in d._armed_preview(70))
        self.assertIn("50479", preview)
        self.assertIn("42141", preview)


class CommandsReportInWords(unittest.TestCase):
    """`organize` and `organize-all` printed their return value.

    A raw dict on stdout tells the reader what shape the function returns,
    which is not a thing anyone typing a command wanted to know.
    """

    def say(self, argv, **patched) -> str:
        out, err = io.StringIO(), io.StringIO()
        from contextlib import redirect_stderr
        with mock.patch.multiple(cli.actions, **patched), \
             redirect_stdout(out), redirect_stderr(err):
            cli.main(list(argv))
        return out.getvalue() + err.getvalue()

    def test_organize_says_what_moved(self):
        said = self.say(["organize", "acme"],
                        organize_project=mock.Mock(
                            return_value={"ok": True, "windows": 3}))
        self.assertNotIn("{", said)
        self.assertIn("3 windows", said)
        self.assertIn("acme", said)

    def test_organize_all_says_what_moved(self):
        said = self.say(["organize-all"],
                        organize_all=mock.Mock(
                            return_value={"ok": True, "projects": 5,
                                          "grid": "2x3"}))
        self.assertNotIn("{", said)
        self.assertIn("5 projects", said)

    def test_nothing_to_organize_is_not_reported_as_success(self):
        for argv, patch in ((["organize", "acme"],
                             {"organize_project": mock.Mock(
                                 return_value={"ok": False,
                                               "reason": "no Terminal windows"})}),
                            (["organize-all"],
                             {"organize_all": mock.Mock(
                                 return_value={"ok": False,
                                               "reason": "no Terminal windows"})})):
            with self.subTest(argv=argv):
                said = self.say(argv, **patch)
                self.assertIn("Nothing to lay out", said)

    def test_renaming_nothing_says_nothing_was_renamed(self):
        said = self.say(["titles"], retitle_all=mock.Mock(return_value=0))
        self.assertIn("No Terminal windows", said)
        self.assertNotIn("Renamed 0", said)


class Pluralisation(unittest.TestCase):
    def test_one_is_singular(self):
        self.assertEqual(model.plural(1, "leftover"), "1 leftover")
        self.assertEqual(model.plural(1, "process"), "1 process")

    def test_the_rest_are_not(self):
        self.assertEqual(model.plural(0, "leftover"), "0 leftovers")
        self.assertEqual(model.plural(3, "leftover"), "3 leftovers")

    def test_words_ending_in_a_sibilant_take_es(self):
        self.assertEqual(model.plural(3, "process"), "3 processes")
        self.assertEqual(model.plural(2, "box"), "2 boxes")


class NoEmDashesAnywhereAUserCanSee(unittest.TestCase):
    """The owner asked for none, repeatedly, and they kept coming back.

    Only string literals are checked. Comments and docstrings are for whoever
    reads the source, and scan.py splits Terminal's own window titles on an
    em dash, which is data rather than prose and must stay.
    """

    @staticmethod
    def literals(path: Path):
        import ast
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                yield node

    def test_no_string_a_user_sees_contains_one(self):
        docstrings = set()
        import ast
        offenders = []
        for path in sorted(REPO.joinpath("workmap").rglob("*.py")):
            tree = ast.parse(path.read_text())
            for node in ast.walk(tree):
                if isinstance(node, (ast.Module, ast.ClassDef,
                                     ast.FunctionDef, ast.AsyncFunctionDef)):
                    doc = ast.get_docstring(node, clean=False)
                    if doc is not None:
                        docstrings.add(doc)
            for node in self.literals(path):
                text = node.value
                if "—" not in text or text in docstrings:
                    continue
                if text in SEPARATOR_LITERALS:
                    continue      # Terminal's own title separator
                offenders.append(f"{path.name}:{node.lineno}: {text[:60]}")
        self.assertEqual(offenders, [], "\n".join(offenders))

    def test_the_separator_exemption_is_three_literals_and_not_a_file(self):
        """It used to be `if path.name == "scan.py": continue`, which exempts
        every string in the file that parses titles, including the prose it
        prints. Naming the three literals means a fourth one has to be looked
        at rather than inherited."""
        import ast
        found = {n.value for n in self.literals(REPO / "workmap" / "scan.py")
                 if "—" in n.value}
        self.assertEqual(found, SEPARATOR_LITERALS,
                         "scan.py's em dashes changed: is the new one data?")

    def test_nothing_else_in_the_repository_has_one(self):
        """The guard checked `.md` and the package's own `.py` files, so
        `install.sh`, `tools/*.py`, `docs/*.svg` and `.github/*.yml` were all
        unchecked. Everything else a reader can reach is checked here.

        Two directories are not swept. `workmap/` keeps the narrower rule
        above, so a comment can explain the separator without tripping over
        it. `tests/` is exempt because the separator is the input here: the
        titles Terminal really produced are quoted verbatim, and a suite that
        may not contain the character it exists to parse is not one that can
        check the parsing.
        """
        bad = []
        for rel in tracked_files():
            path = REPO / rel
            if not path.is_file() or path.suffix in BINARY_SUFFIXES:
                continue
            if SKIP_DIRS & set(rel.parts):
                continue
            if rel.parts[0] == "workmap" and path.suffix == ".py":
                continue          # covered by the literals-only rule above
            try:
                text = path.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            for i, line in enumerate(text.splitlines(), 1):
                if "—" in line:
                    bad.append(f"{rel}:{i}: {line.strip()[:70]}")
        self.assertEqual(bad, [], "\n".join(bad))

    def test_that_sweep_actually_reaches_the_files_it_claims_to(self):
        """A walk that silently matches nothing passes forever."""
        seen = {p.as_posix() for p in tracked_files()}
        for expected in ("install.sh", "tools/render_svg.py", "docs/desk.svg",
                         "tools/README.md", "pyproject.toml", "README.md",
                         "ARCHITECTURE.md", ".github/workflows/test.yml"):
            self.assertIn(expected, seen)

    def test_scan_still_splits_terminal_titles_on_one(self):
        """The exemption above is only safe while that is what it is for."""
        from workmap import scan
        # Terminal builds a window name out of em-dash separated pieces: the
        # user or directory, the custom title, and what is running on the tty.
        # Only the middle one is worth showing, and finding it means splitting
        # on that character.
        self.assertEqual(
            scan.title_label("ada — my task — -zsh", [{"cmd": "-zsh"}]),
            "my task")


class Onboarding(unittest.TestCase):
    def test_every_prompt_says_what_enter_does(self):
        """ask() makes enter_does a required keyword for this reason: the
        first person to use the screen did not know Enter would move on."""
        import inspect
        sig = inspect.signature(ui.ask)
        param = sig.parameters["enter_does"]
        self.assertEqual(param.kind, inspect.Parameter.KEYWORD_ONLY)
        self.assertIs(param.default, inspect.Parameter.empty,
                      "enter_does must stay required")

    def test_a_prompt_renders_what_enter_does(self):
        with mock.patch("builtins.input", return_value=""):
            with mock.patch.object(ui, "colour", return_value=False):
                out = io.StringIO()
                with redirect_stdout(out):
                    ui.ask("Use these?", enter_does="yes", default="d")
        # input() writes the prompt itself, so check the composed string.
        with mock.patch("builtins.input") as fake:
            fake.return_value = ""
            with mock.patch.object(ui, "colour", return_value=False):
                ui.ask("Use these?", enter_does="yes", default="d")
        self.assertIn("Enter = yes", fake.call_args[0][0])


class HelpExamples(unittest.TestCase):
    def test_the_examples_use_a_project_the_user_has(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "acme-api").mkdir()
        (root / "acme-api" / ".git").mkdir()
        with mock.patch.object(cli.config, "ROOTS", [root]):
            self.assertEqual(cli.sample_project(), "acme-api")
            self.assertIn("workmap kill acme-api", cli.help_text())

    def test_a_repository_is_preferred_to_a_plain_folder(self):
        """"Music" is a directory under a root on a real machine and is not
        something anyone runs a dev server in."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "Music").mkdir()
        (root / "acme-web").mkdir()
        (root / "acme-web" / ".git").mkdir()
        with mock.patch.object(cli.config, "ROOTS", [root]):
            self.assertEqual(cli.sample_project(), "acme-web")

    def test_with_no_projects_it_still_reads(self):
        with mock.patch.object(cli.config, "ROOTS", []):
            self.assertEqual(cli.sample_project(), "acme-api")
            self.assertIn("acme-api", cli.help_text())




class TheReadmeImages(unittest.TestCase):
    """The pictures are generated from the real render path, so they can go
    stale the same way a hand-drawn mockup does, just more slowly.

    These do not compare pixels. They check that every image the README points
    at exists, and that regenerating produces what is committed, so a layout
    change that nobody re-rendered fails here instead of shipping a picture of
    a tool that no longer looks like that.
    """

    def readme_images(self):
        import re
        body = REPO.joinpath("README.md").read_text()
        return sorted(set(re.findall(r'(docs/[\w.-]+\.(?:svg|gif|png))', body)))

    def test_every_image_the_readme_points_at_exists(self):
        referenced = self.readme_images()
        self.assertTrue(referenced, "the README points at no images at all")
        missing = [p for p in referenced if not REPO.joinpath(p).exists()]
        self.assertEqual(missing, [], "README links a file that is not there, "
                                      "which renders as a broken image")

    def test_they_are_still_what_the_tool_draws(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "render_svg", REPO / "tools" / "render_svg.py")
        render = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(render)

        # SVGs only. The GIFs go through Chrome and ffmpeg, whose output is
        # not byte-stable, so they are checked for existence rather than
        # equality and rebuilt by hand with tools/render_gif.py.
        fresh = {
            "docs/desk.svg": render.to_svg(
                render.frame(render.desk(), 94, 30), "workmap: the desk map"),
        }
        d = render.desk()
        d._handle_list("k")
        fresh["docs/confirm.svg"] = render.to_svg(
            render.frame(d, 94, 30), "workmap: confirming a kill")

        for name, expected in fresh.items():
            with self.subTest(image=name):
                self.assertEqual(
                    REPO.joinpath(name).read_text(), expected,
                    f"{name} is out of date. Run: python3 tools/render_svg.py")

    def test_the_readme_leads_with_motion(self):
        """A still cannot show the thing worth showing, which is the total
        dropping when the orphans go."""
        body = REPO.joinpath("README.md").read_text()
        self.assertIn("docs/desk.gif", body)
        self.assertIn("docs/work.gif", body)

    def test_every_picture_in_docs_is_either_shown_or_accounted_for(self):
        """`docs/` is published, so a file in it that nothing points at is
        either a broken link or dead weight, and `desk.svg` looked like the
        second: committed, regenerated by a test, referenced by no document.

        It is neither. It is the still the two checks around this one read,
        and it has to be an SVG because they read the desk's *words*, which a
        GIF cannot be asked for. Saying that here is what makes it different
        from an asset somebody forgot to delete."""
        linked = set(self.readme_images())
        fixtures = {"docs/desk.svg"}
        on_disk = {f"docs/{p.name}" for p in REPO.joinpath("docs").iterdir()
                   if p.suffix in (".svg", ".gif", ".png")}
        self.assertEqual(
            on_disk - linked - fixtures, set(),
            "a picture in docs/ that no document shows and nothing explains")
        self.assertEqual(
            fixtures - on_disk, set(),
            "listed here as a fixture and not actually there")
        self.assertEqual(
            fixtures & linked, set(),
            "this is shown in the README now, so stop calling it a fixture")

    def test_the_desk_picture_shows_an_orphan_and_says_what_one_is(self):
        """It is the whole point of the tool, so it had better be in the
        picture of the tool, and the picture had better define the word.
        The first person shown this screen asked what a marked row meant."""
        body = REPO.joinpath("docs", "desk.svg").read_text()
        self.assertIn("orphaned", body)
        self.assertIn("no Terminal window left to close", body)


class SayingWhySomethingIsNotOnTheDesk(unittest.TestCase):
    """"Nothing is running without a window" described two machines.

    One with nothing to quit, and one where a tmux pane is holding the thing
    you were looking for. They read identically and only one of them means
    everything is fine.
    """

    @staticmethod
    def holds(*kinds):
        return [model.Hold(pid=100 + i, kind=k, why=w)
                for i, (k, w) in enumerate(kinds)]

    def test_a_quiet_machine_says_nothing_extra(self):
        self.assertEqual(model.held_note([]), "")

    def test_a_pane_holding_something_says_so_and_defines_the_word(self):
        note = model.held_note(self.holds(("pane", "open in tmux work:0.0")))
        self.assertEqual(note, "1 process is open in a tmux pane, "
                               "so it is not orphaned.")
        note = model.held_note(self.holds(("pane", "a"), ("pane", "b")))
        self.assertEqual(note, "2 processes are open in a tmux pane, "
                               "so they are not orphaned.")

    def test_not_being_able_to_ask_comes_first_and_names_the_program(self):
        """A pane holding something is the tool working. Not being able to
        ask is the tool saying it cannot see, which is the one worth reading
        first and the only one that gets better if you try again."""
        note = model.held_note(self.holds(
            ("pane", "open in tmux work:0.0"),
            ("multiplexer", "inside screen, which could not say what it holds"),
        ))
        self.assertEqual(note, "1 process is inside screen, which could not "
                               "say what it is holding.")

    def test_it_reads_as_a_sentence_at_every_count(self):
        for n in (1, 2, 5):
            for kind in ("pane", "multiplexer"):
                with self.subTest(n=n, kind=kind):
                    note = model.held_note(self.holds(*[(kind, "inside tmux, x")] * n))
                    self.assertTrue(note.endswith("."), note)
                    self.assertEqual(note[0].upper(), note[0])
                    self.assertNotIn("(s)", note)
                    self.assertNotIn("—", note)
                    self.assertNotIn("leftover", note)

    def test_the_kill_command_says_it_instead_of_reporting_all_clear(self):
        """The one place an all clear can be a lie."""
        held = self.holds(("multiplexer", "inside tmux, which could not say "
                                          "what it holds"))
        out = io.StringIO()
        with mock.patch.object(cli.scan, "build_projects",
                               side_effect=lambda **kw: (
                                   kw.get("held", []).extend(held) or [])), \
             mock.patch.object(cli.scan, "background_sessions", return_value=[]), \
             redirect_stdout(out):
            cli.main(["kill", "-n"])
        text = out.getvalue()
        self.assertIn("nothing to quit", text)
        self.assertIn("could not say what it is holding", text)


class EveryNumberInTheDocs(unittest.TestCase):
    """No unbacked claims, starting with the easiest one to check.

    ARCHITECTURE.md said "449 tests" while the suite ran 456. Nothing checked
    it, so it could only ever drift, and a document that is wrong about the
    thing it can see is not trustworthy about the things it cannot.
    """

    def test_the_table_of_claims_lists_every_kind_there_is(self):
        """A kind added to the code and not to the table is a document that is
        wrong about the thing it is describing, which is worse than one that
        does not describe it. They are listed in the order that decides which
        claim a process keeps, so the table has to keep that order too."""
        import re
        body = REPO.joinpath("ARCHITECTURE.md").read_text()
        listed = re.findall(r"^\| `(\w+)` \|", body, re.M)
        self.assertEqual(listed, list(model.SPECIFIC))

    def test_the_number_of_agents_offered_is_the_number_there_are(self):
        """A count in the README that nothing reads is the test-count bug
        again, in the one list a reader is most likely to check against."""
        import re
        from workmap import config
        words = {"four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
                 "nine": 9, "ten": 10, "eleven": 11, "twelve": 12}
        body = REPO.joinpath("README.md").read_text()
        said = re.search(r"Of the (\w+) agents offered", body)
        self.assertIsNotNone(said, "the README stopped saying how many")
        self.assertIn(said.group(1), words, f"{said.group(1)!r} is not a number")
        self.assertEqual(words[said.group(1)], len(config.AGENT_DEFAULTS))

    def test_the_agents_it_vouches_for_are_the_ones_the_code_knows(self):
        """The README names three as confirmed to exist. Those are the three
        `classify_cmd` can recognise on a command line, and if the two lists
        stop matching, one of them is telling the reader something untrue."""
        import re
        # Collapsed, because the sentence wraps and a regex that cannot cross
        # a line break would quietly match nothing and pass forever.
        body = re.sub(r"\s+", " ", REPO.joinpath("README.md").read_text())
        said = re.search(r"only ([\w, -]+?) have been confirmed to exist", body)
        self.assertIsNotNone(said, "the README stopped naming them")
        named = {n.strip() for n in re.split(r",|\band\b", said.group(1))
                 if n.strip()}
        self.assertEqual(named, set(model.AGENTS))

    def test_the_recordings_are_as_long_as_the_docs_say(self):
        """Both were wrong: twelve seconds and eight for a 7.6s and a 6.2s
        recording. They are the numbers in this repository that nothing could
        check, because the GIFs are re-run by hand rather than regenerated by
        a test, so the prose kept a length the files no longer had."""
        import re
        body = REPO.joinpath("tools", "README.md").read_text()
        words = {"four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
                 "nine": 9, "ten": 10, "eleven": 11, "twelve": 12}
        claims = re.findall(r"`docs/(\w+\.gif)`\*\*.{0,80}?about (\w+) seconds",
                            body, re.S)
        self.assertEqual(len(claims), 2,
                         f"expected a length for each GIF, found {claims}")
        for name, word in claims:
            with self.subTest(gif=name):
                self.assertIn(word, words, f"{word!r} is not a number")
                actual = gif_seconds(REPO / "docs" / name)
                self.assertEqual(
                    words[word], round(actual),
                    f"{name} says about {word} seconds and runs {actual:.2f}")

    def test_the_test_count_is_the_number_of_tests(self):
        import re
        import unittest as ut
        body = REPO.joinpath("ARCHITECTURE.md").read_text()
        claimed = re.search(r"^(\d+) tests, about", body, re.M)
        self.assertIsNotNone(claimed, "ARCHITECTURE.md stopped claiming one")
        suite = ut.defaultTestLoader.discover(
            str(REPO / "tests"), top_level_dir=str(REPO / "tests"))
        actual = suite.countTestCases()
        self.assertEqual(
            int(claimed.group(1)), actual,
            f"ARCHITECTURE.md says {claimed.group(1)}, the suite has {actual}")


def code_spans(text: str) -> list[str]:
    """Fenced blocks and inline spans: everywhere the docs show you a command.

    Prose is deliberately left out. "workmap says so rather than showing you
    an empty desk" is a sentence about the tool, not an instruction to type,
    and reading it as one is how a checker like this ends up with a list of
    English words to look up in the dispatch table.
    """
    spans: list[str] = []
    for block in re.finditer(r"```[^\n]*\n(.*?)```", text, re.S):
        spans.extend(block.group(1).splitlines())
    spans.extend(re.findall(r"`([^`\n]+)`", text))
    return spans


def commands_shown(spans) -> set:
    """The word after `workmap` in each span, if there is one.

    Two things have to be trimmed first or the help text answers with English.
    A trailing `# comment` is not part of the command, and the help is laid
    out in two columns, so the description of `workmap` with no arguments sits
    on the same line as the command and begins "the interactive map". Cutting
    at the first run of two spaces takes the command column and leaves the
    prose column, which is what the eye does too.
    """
    words = set()
    for span in spans:
        first = re.split(r"\s{2,}", span.split("#", 1)[0].strip())[0]
        words.update(re.findall(r"\bworkmap\s+(--?[\w-]+|[a-z][\w-]*)", first))
    return words


class WhatTheDocsTellYouToType(unittest.TestCase):
    """Commands, paths, keys and flags, against the code that answers them.

    The number checks above came from ARCHITECTURE.md being wrong about the
    test count. The same drift is available to everything else a document
    states as fact, and a command that no longer exists is worse than a stale
    number: the reader types it and gets told they made a mistake.

    Nothing here runs a command. What it checks is that the word the docs put
    after `workmap` is a word `main` dispatches on, read out of `cli.py`
    rather than listed here, so a command renamed in one place and not the
    other cannot pass.
    """

    DOCS = ("README.md", "ARCHITECTURE.md", "tools/README.md")

    @staticmethod
    def dispatched() -> set:
        """Every literal `main` compares `cmd` against."""
        import ast
        tree = ast.parse(REPO.joinpath("workmap", "cli.py").read_text())
        found = set()
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Compare)
                    and isinstance(node.left, ast.Name)
                    and node.left.id == "cmd"):
                continue
            for comparator in node.comparators:
                if isinstance(comparator, ast.Constant):
                    found.add(comparator.value)
                elif isinstance(comparator, (ast.Tuple, ast.List, ast.Set)):
                    found.update(e.value for e in comparator.elts
                                 if isinstance(e, ast.Constant))
        found.update(cli.WANTS_AN_ARGUMENT)
        return found

    def test_every_command_the_docs_show_is_one_the_cli_answers(self):
        known = self.dispatched()
        self.assertIn("kill", known, "the dispatch table was not read at all")
        for name in self.DOCS:
            with self.subTest(doc=name):
                shown = commands_shown(code_spans(REPO.joinpath(name).read_text()))
                self.assertTrue(shown, f"{name} stopped showing any command")
                self.assertEqual(
                    shown - known, set(),
                    f"{name} tells you to type a command workmap does not have")

    def test_every_command_the_help_shows_is_one_the_cli_answers(self):
        """The help is generated, so it can drift from the dispatch below it
        without anybody editing a document."""
        known = self.dispatched() | {cli.sample_project()}
        shown = commands_shown(cli.help_text().splitlines())
        self.assertTrue(shown, "the help stopped showing any command")
        self.assertEqual(shown - known, set(),
                         "the help offers a command workmap does not have")

    def test_the_help_shows_every_command_that_takes_an_argument(self):
        """These are the ones with a failure mode: typed bare they print an
        instruction, so a reader who never saw the form is being corrected by
        the tool instead of told by the help."""
        shown = commands_shown(cli.help_text().splitlines())
        self.assertEqual(
            set(cli.WANTS_AN_ARGUMENT) - shown - {"org", "organize", "title"},
            set(), "a command that needs an argument is not in the help")

    def test_the_files_the_docs_name_are_the_files_the_code_writes(self):
        from workmap import audit, config
        readme = REPO.joinpath("README.md").read_text()
        self.assertIn("~/.local/state/workmap/kills.jsonl", readme)
        self.assertIn("~/.config/workmap/projects.json", readme)
        # Read the config path out of the source rather than the module.
        # `_helpers` repoints CONFIG_DIR and CONFIG_PATH at a temp directory
        # before any test can import them, which is what stops a run
        # rewriting the real roots and colours, so the live value here is a
        # temp path and says nothing about what ships. The log path is
        # resolved per call and honours an env var, so that one can be asked
        # directly with the override taken away.
        source = REPO.joinpath("workmap", "config.py").read_text()
        self.assertRegex(
            source, r'CONFIG_DIR\s*=\s*Path\.home\(\)\s*/\s*"\.config"\s*/\s*"workmap"')
        self.assertRegex(source, r'CONFIG_PATH\s*=\s*CONFIG_DIR\s*/\s*"projects\.json"')
        with mock.patch.dict("os.environ", {}, clear=True):
            self.assertEqual(audit.log_path().parts[-4:],
                             (".local", "state", "workmap", "kills.jsonl"))
        help_body = cli.help_text()
        self.assertIn(str(config.CONFIG_PATH), help_body)

    def test_the_config_keys_the_readme_shows_are_the_ones_it_reads(self):
        """The sample block is the only documentation of the file format, so
        a key renamed in config.py leaves the reader editing something
        nothing loads, with no error to tell them."""
        import json
        readme = REPO.joinpath("README.md").read_text()
        block = re.search(r"```json\n(.*?)```", readme, re.S)
        self.assertIsNotNone(block, "the README stopped showing the file")
        shown = set(json.loads(block.group(1)))
        source = REPO.joinpath("workmap", "config.py").read_text()
        for key in shown:
            with self.subTest(key=key):
                self.assertRegex(
                    source, rf'(get|setdefault)\(\s*"{key}"',
                    f'the README documents "{key}" and config.py never reads it')

    def test_the_roots_override_is_the_variable_the_code_reads(self):
        from workmap import config
        readme = REPO.joinpath("README.md").read_text()
        said = re.search(r'`(WORKMAP_\w+)="([^"]+)"` overrides the file', readme)
        self.assertIsNotNone(said, "the README stopped naming the override")
        name, example = said.group(1), said.group(2)
        self.assertIn(":", example, "the example stopped showing a separator")
        with mock.patch.dict("os.environ", {name: "/one:/two"}, clear=True):
            self.assertEqual([str(p) for p in config.configured_roots()],
                             ["/one", "/two"])

    def test_the_confirmation_names_as_many_as_the_readme_says(self):
        readme = REPO.joinpath("README.md").read_text()
        words = {"three": 3, "four": 4, "five": 5, "six": 6, "seven": 7}
        said = re.search(r"names them before it does,\s*(\w+) at a time", readme)
        self.assertIsNotNone(said, "the README stopped saying how many")
        self.assertIn(said.group(1), words)
        self.assertEqual(words[said.group(1)], tui.Desk.PREVIEW_ROWS)

    def test_the_memory_figures_come_from_the_commands_it_names(self):
        """The README offers these three as the reason workmap is macOS only.
        If the code stopped using one of them, that reason is not a reason."""
        source = REPO.joinpath("workmap", "procs.py").read_text()
        readme = REPO.joinpath("README.md").read_text()
        for shown, argv in (("libproc", '"/usr/lib/libproc.dylib"'),
                            ("vm_stat", '["vm_stat"]'),
                            ("sysctl vm.swapusage", '["sysctl", "-n", "vm.swapusage"]')):
            with self.subTest(source=shown):
                self.assertIn(shown, readme)
                self.assertIn(argv, source)

    def test_the_python_it_asks_for_is_the_python_it_declares(self):
        readme = REPO.joinpath("README.md").read_text()
        pyproject = REPO.joinpath("pyproject.toml").read_text()
        said = re.search(r"Python (\d+\.\d+)\+", readme)
        self.assertIsNotNone(said, "the README stopped naming a version")
        declared = re.search(r'requires-python\s*=\s*">=(\d+\.\d+)"', pyproject)
        self.assertIsNotNone(declared, "pyproject stopped declaring one")
        self.assertEqual(said.group(1), declared.group(1))

    def test_the_version_it_publishes_is_the_version_it_reports(self):
        """Two files hold the version and nothing made them agree.

        `release.yml` checks the tag against `pyproject.toml`, and
        `workmap --version` prints `__init__.__version__`. Bump one and not
        the other and the release is stopped by nothing: the wheel goes out
        as 0.1.1 and every copy of it says 0.1.0, which is the number the
        reader puts in a bug report.
        """
        from workmap import __version__
        pyproject = REPO.joinpath("pyproject.toml").read_text()
        declared = re.search(r'^version\s*=\s*"([^"]+)"', pyproject, re.M)
        self.assertIsNotNone(declared, "pyproject stopped declaring a version")
        self.assertEqual(
            declared.group(1), __version__,
            "pyproject.toml and workmap/__init__.py disagree about the "
            "version, so the package and the tool inside it would not match")

    def test_no_dependencies_means_no_dependencies(self):
        """Checked against the interpreter rather than a list kept here, so a
        third-party import cannot pass by being added to both."""
        import ast
        import importlib.util
        import os
        import sys
        import sysconfig
        self.assertIn("no dependencies", REPO.joinpath("README.md").read_text())
        self.assertRegex(REPO.joinpath("pyproject.toml").read_text(),
                         r"dependencies\s*=\s*\[\s*\]")
        # 3.10 and later can just be asked. On 3.9, the CI floor, fall back to
        # where the module's file lives, through realpath at both ends:
        # Homebrew reports its stdlib under `opt/python@X` and resolves module
        # origins under `Cellar/python@X/X.Y.Z`, so comparing the two as
        # written makes every stdlib module look like a dependency.
        known = getattr(sys, "stdlib_module_names", None)
        stdlib = os.path.realpath(sysconfig.get_paths()["stdlib"])
        roots = set()
        for path in sorted(REPO.joinpath("workmap").rglob("*.py")):
            tree = ast.parse(path.read_text())
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    roots.update(a.name.split(".")[0] for a in node.names)
                elif isinstance(node, ast.ImportFrom) and not node.level:
                    roots.add((node.module or "").split(".")[0])
        self.assertIn("subprocess", roots, "nothing was read")
        for root in sorted(roots - {""}):
            with self.subTest(module=root):
                if known is not None:
                    self.assertIn(
                        root, known,
                        f"workmap imports {root}, which is not in the "
                        f"standard library")
                    continue
                spec = importlib.util.find_spec(root)
                origin = (spec.origin if spec else "") or ""
                self.assertTrue(
                    origin in ("built-in", "frozen")
                    or os.path.realpath(origin).startswith(stdlib),
                    f"workmap imports {root}, which is not in the standard "
                    f"library ({origin})")


if __name__ == "__main__":
    unittest.main(verbosity=2)
