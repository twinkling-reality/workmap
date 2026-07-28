#!/usr/bin/env python3
"""Reading the machine: process parsing, classification, formatting."""
from __future__ import annotations

import ast
import unittest
from pathlib import Path
from unittest import mock

from _helpers import REPO, TEST_STATE_DIR, ps_table

from workmap import model, procs


class ProcessSnapshot(unittest.TestCase):
    PS = ps_table([
        dict(pid=1, ppid=0, rss_kb=1000, cmd="/sbin/launchd"),
        dict(pid=500, ppid=1, rss_kb=20480, tty="ttys001",
             cmd="node /x/vite.js --port 3000"),
        dict(pid=501, ppid=500, rss_kb=4096, tty="ttys001", cmd="esbuild"),
    ])

    def test_one_pass_yields_both_table_and_child_map(self):
        with mock.patch.object(procs, "run_safe", return_value=self.PS):
            rows, kids = procs.process_snapshot()
        self.assertEqual([r["pid"] for r in rows], [1, 500, 501])
        self.assertEqual(rows[0]["tty"], "")            # "??" normalised away
        self.assertEqual(rows[1]["tty"], "ttys001")
        self.assertEqual(rows[1]["cmd"], "node /x/vite.js --port 3000")
        self.assertEqual(kids[500], [501])

    def test_descendants_walk_the_tree(self):
        with mock.patch.object(procs, "run_safe", return_value=self.PS):
            _, kids = procs.process_snapshot()
        self.assertEqual(procs.descendant_pids(500, kids), {500, 501})

    def test_survives_a_failed_ps(self):
        with mock.patch.object(procs, "run_safe", return_value=""):
            rows, kids = procs.process_snapshot()
        self.assertEqual(rows, [])
        self.assertEqual(dict(kids), {})

    def test_tree_totals_the_tree_in_mb(self):
        rows = [{"pid": 1, "rss_kb": 1024}, {"pid": 2, "rss_kb": 2048}]
        self.assertEqual(procs.tree_mb({1, 2}, rows), 3)

    def test_tree_prefers_footprint_over_rss(self):
        """ps rss omits whatever the compressor took; footprint doesn't."""
        rows = [{"pid": 1, "rss_kb": 1024}, {"pid": 2, "rss_kb": 2048}]
        self.assertEqual(procs.tree_mb({1, 2}, rows, {1: 10240, 2: 20480}), 30)

    def test_tree_falls_back_per_pid_when_footprint_is_partial(self):
        """top and ps are separate samples — one can miss a live process."""
        rows = [{"pid": 1, "rss_kb": 1024}, {"pid": 2, "rss_kb": 2048}]
        self.assertEqual(procs.tree_mb({1, 2}, rows, {1: 10240}), 12)


class Classification(unittest.TestCase):
    def test_agents_and_dev_servers(self):
        self.assertEqual(model.classify_cmd("node claude --resume"), "claude")
        self.assertEqual(model.classify_cmd("/usr/bin/codex --model x"), "codex")
        self.assertEqual(model.classify_cmd("node /p/node_modules/vite/bin"), "vite")
        self.assertEqual(model.classify_cmd("npm run dev:web"), "npm dev:web")

    def test_never_classifies_workmap_or_devstack_itself(self):
        self.assertIsNone(model.classify_cmd("python3 share/workmap/tui.py"))
        self.assertIsNone(model.classify_cmd("devstack up seorak"))

    def test_unremarkable_processes_are_ignored(self):
        self.assertIsNone(model.classify_cmd("/sbin/launchd"))

    def test_clean_label_strips_spinner_noise(self):
        self.assertEqual(model.clean_label("✳ Refactoring   the  thing"),
                         "Refactoring the thing")
        self.assertEqual(model.clean_label("-zsh"), "shell")

    def test_it_strips_a_run_of_glyphs_and_the_spaces_between_them(self):
        for raw, want in (("· ✳ nested glyphs", "nested glyphs"),
                          ("✳✱• many glyphs", "many glyphs"),
                          ("  ✳ leading space", "leading space"),
                          ("✳", "")):
            with self.subTest(raw=raw):
                self.assertEqual(model.clean_label(raw), want)

    def test_it_keeps_the_digits_and_punctuation_a_title_starts_with(self):
        """The class in front of the glyph was every digit and every
        punctuation mark, so a title was eaten back to its first letter as
        long as a glyph turned up later on the line. "#42 • fix the parser"
        lost the issue number and "v1.2.3 • release" kept everything, the
        only difference being which one starts with a letter."""
        for title in ("3 * 4 grid layout", "100% ✳ working",
                      "2024-01-15 • sprint notes", "v1.2.3 • release",
                      "#42 • fix the parser", "(1) • step one"):
            with self.subTest(title=title):
                self.assertEqual(model.clean_label(title), title)

    def test_a_title_naming_an_agent_is_not_a_title_written_by_one(self):
        """The window title is written by the agent sitting in the window, so
        it is the least trustworthy text this tool reads. Searching all of it
        for a tool name is the bug already fixed five times on command lines.
        """
        for title in ("unclaudeable", "fix the unclaudeable bug",
                      "codexpress rewrite", "precursor analysis",
                      "why claude keeps timing out",
                      "port the cursor bindings"):
            with self.subTest(title=title):
                self.assertEqual(model.short_tool(title, "window"), title)

    def test_a_title_that_is_an_agent_still_collapses_to_its_name(self):
        for title, want in (("claude --dangerously-skip-permissions", "claude"),
                            ("✳ claude", "claude"),
                            ("Claude Code", "claude"),
                            ("codex", "codex"),
                            ("cursor-agent", "cursor"),
                            ("cursor", "cursor")):
            with self.subTest(title=title):
                self.assertEqual(model.short_tool(title, "window"), want)

    def test_a_background_service_keeps_the_name_it_was_classified_as(self):
        """`npm run claude-watch` classifies correctly as "npm claude-watch",
        and was then relabelled "claude": the wrong program named on the one
        line somebody reads before deciding to quit it."""
        for label in ("npm claude-watch", "npm cursor-sync", "npm codex-build"):
            with self.subTest(label=label):
                self.assertEqual(model.short_tool(label, "bg"), label)

    def test_every_agent_the_classifier_knows_is_a_title_it_knows(self):
        """Two tables naming the same tools is how they drift apart."""
        for name in model.AGENTS:
            self.assertIn(name, model.AGENT_TITLES,
                          f"classify_cmd knows {name} and short_tool does not")

    def test_a_path_is_placed_by_the_project_it_is_in(self):
        from _helpers import index_for
        root = Path("/tmp/wm-roots")
        index = index_for(root, "seorak")
        self.assertEqual(index.of_path(root / "seorak" / "web").name, "seorak")
        self.assertIsNone(index.of_path(None))
        self.assertEqual(index.bucket_for(None)[0], "other")

    def test_no_hardcoded_username_anywhere(self):
        offenders = [p.name for p in REPO.joinpath("workmap").rglob("*.py")
                     if "glendonchin" in p.read_text()]
        self.assertEqual(offenders, [])


class Formatting(unittest.TestCase):
    def test_fmt_mb(self):
        self.assertEqual(model.fmt_mb(512), "512M")
        self.assertEqual(model.fmt_mb(2048), "2.0G")

    def test_fmt_mem_handles_the_string_floats_sysctl_returns(self):
        self.assertEqual(model.fmt_mem("12347.06"), "12.1G")
        self.assertEqual(model.fmt_mem(512), "512M")
        self.assertEqual(model.fmt_mem("?"), "?")


class TheSuiteTidiesUpAfterItself(unittest.TestCase):
    """Every run redirects state and settings into two scratch directories.

    They were never removed, so a machine that runs the suite accumulates two
    per run forever: four thousand of them had built up here, which is nothing
    in bytes and is still four thousand directories somebody has to look past.
    """

    def test_a_run_leaves_no_scratch_directory_behind(self):
        """Run a real interpreter rather than calling the cleanup by hand: an
        `atexit` hook registered wrongly still passes a direct call.

        The subprocess writes to both directories first, because that is what
        a real run does and it is what tells the two failures apart. Removing
        them at import time also leaves an empty machine at the end of *this*
        check, right up until something writes a settings file afterwards and
        leaks the directory it recreated.
        """
        import subprocess
        import sys
        code = (
            "import sys; sys.path.insert(0, %r)\n"
            "import _helpers\n"
            "from workmap import audit, config\n"
            "audit.record_intent('audit self-check', [], dry_run=True)\n"
            "config.save_config({'roots': []})\n"
            "assert audit.log_path().exists(), 'nothing was written'\n"
            "assert _helpers._config.CONFIG_PATH.exists(), 'nothing was written'\n"
            "print(_helpers.TEST_STATE_DIR)\n"
            "print(_helpers._config.CONFIG_DIR)\n"
        ) % str(REPO / "tests")
        done = subprocess.run([sys.executable, "-c", code],
                              capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        made = [Path(line) for line in done.stdout.split("\n") if line.strip()]
        self.assertEqual(len(made), 2, done.stdout)
        for path in made:
            self.assertFalse(path.exists(),
                             f"{path} is still there after the run that made it")

    def test_the_scratch_directories_are_still_outside_the_repository(self):
        """Cleaning them up must not turn into deleting part of the checkout."""
        from _helpers import _CONFIG
        for path in (TEST_STATE_DIR, _CONFIG):
            self.assertNotIn(REPO, Path(path).resolve().parents)

    def test_removing_one_that_is_already_gone_is_not_an_error(self):
        from _helpers import _remove
        _remove([REPO / "no-such-scratch-directory"])


class EveryTestInAFileActuallyRuns(unittest.TestCase):
    """`unittest.main()` collects, runs and exits where it is written.

    Five files defined test classes *below* their `if __name__ == "__main__"`
    guard, so running one directly, which the shebang and `verbosity=2` invite,
    silently ran a prefix of it and printed OK. 38 tests disappeared that way,
    including the regression suite for the substring-matching bug class.
    """

    def test_the_suite_cannot_reach_the_real_users_files(self):
        """Running the tests must not change anything the user owns.

        The kill log was redirected and the settings file was not, so any test
        touching `paint` or `organize` went through remembered_profile() and
        rewrote the real projects.json: roots, agents and every colour chosen,
        replaced by whatever the test had stubbed. It happened here.
        """
        import os
        from workmap import audit, config
        home = Path.home()
        for name, path in (("settings", config.CONFIG_PATH),
                           ("settings dir", config.CONFIG_DIR),
                           ("kill log", audit.log_path())):
            with self.subTest(what=name):
                self.assertFalse(
                    str(path.resolve()).startswith(str(home.resolve()) + os.sep),
                    f"the {name} still points inside the real home: {path}")

    def test_every_file_can_be_run_on_its_own(self):
        """`_helpers` is what puts the package on sys.path and redirects the
        kill log. A file without it imports only because some earlier file in
        the same run did the setup, so it passes under discovery and cannot be
        run by itself at all. test_gui_apps.py, the regression suite for the
        substring bug that started this, was one."""
        offenders = [p.name for p in sorted(REPO.joinpath("tests").glob("test_*.py"))
                     if "_helpers" not in p.read_text()]
        self.assertEqual(offenders, [], "no sys.path setup of their own")

    def test_no_test_class_is_defined_after_the_main_block(self):
        import ast
        offenders = []
        for path in sorted(REPO.joinpath("tests").glob("test_*.py")):
            tree = ast.parse(path.read_text())
            guard = next(
                (n.lineno for n in tree.body
                 if isinstance(n, ast.If) and "__main__" in ast.dump(n.test)),
                None)
            if guard is None:
                continue
            for node in tree.body:
                if isinstance(node, ast.ClassDef) and node.lineno > guard:
                    offenders.append(f"{path.name}:{node.lineno} {node.name}")
        self.assertEqual(offenders, [], "\n".join(offenders))


class Layering(unittest.TestCase):
    """The layer order in the README, checked rather than described.

    The old version of this asserted two things by grep: that only terminal.py
    said "tell application", and that two named leaves did not import two named
    modules. Both passed while config.py imported terminal.py, which is a
    module reaching four layers down for the driver. Reading the imports means
    the test cannot be true of a layering that is not.
    """

    # Each may import only from the ones above it.
    LAYERS = ["themes", "audit", "config", "model", "procs",
              "multiplexer", "drivers", "terminal", "scan", "layout", "actions", "tui"]

    # Entry points and leaves that sit outside the stack, by design. Nothing
    # in the stack may import one, or they are not leaves. `__main__` is the
    # `python3 -m workmap` door and imports `cli` like any other entry point.
    OUTSIDE = ("cli", "setup", "demo", "shell", "__main__")

    @staticmethod
    def local_imports(path: Path) -> set:
        """Modules of our own this file imports, by top-level name.

        Every spelling counts. This used to read relative `from .x import y`
        only, which left `import workmap.terminal` and `from workmap import
        terminal` invisible: the documented past failure, config.py reaching
        four layers down for the driver, still passed in either of those two
        spellings. A function-level import is a dependency too, so this walks
        the whole tree rather than the module body.
        """
        tree = ast.parse(path.read_text())
        found = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):      # import workmap.terminal
                for alias in node.names:
                    parts = alias.name.split(".")
                    if parts[0] == "workmap" and len(parts) > 1:
                        found.add(parts[1])
                continue
            if not isinstance(node, ast.ImportFrom):
                continue
            if node.level:
                if node.module:                   # from .scan import x
                    found.add(node.module.split(".")[0])
                else:                             # from . import scan
                    found.update(a.name.split(".")[0] for a in node.names)
            elif node.module == "workmap":        # from workmap import scan
                found.update(a.name.split(".")[0] for a in node.names)
            elif (node.module or "").startswith("workmap."):
                found.add(node.module.split(".")[1])
        return found

    def module_name(self, path: Path) -> str:
        """Which layer a file belongs to. A subpackage answers to its own name."""
        rel = path.relative_to(REPO / "workmap")
        return rel.parts[0][:-3] if len(rel.parts) == 1 else rel.parts[0]

    def test_every_module_imports_only_from_above_it(self):
        rank = {name: i for i, name in enumerate(self.LAYERS)}
        offenders = []
        for path in sorted(REPO.joinpath("workmap").rglob("*.py")):
            name = self.module_name(path)
            if name not in rank:
                continue
            if path.stem == "__init__" and path.parent.name == "workmap":
                continue
            for dep in sorted(self.local_imports(path)):
                if dep in rank and rank[dep] >= rank[name]:
                    offenders.append(f"{path.name} imports {dep}")
        self.assertEqual(offenders, [], "\n".join(offenders))

    def test_nothing_in_the_stack_imports_an_entry_point(self):
        """"Leaves that sit outside the stack" is only true if nothing in the
        stack reaches back into one. tui/app.py imported cli for a fallback
        printer, which is the top layer depending on an entry point, and the
        old check could not see it because `cli` is not in LAYERS."""
        rank = {name: i for i, name in enumerate(self.LAYERS)}
        offenders = []
        for path in sorted(REPO.joinpath("workmap").rglob("*.py")):
            name = self.module_name(path)
            if name not in rank:
                continue
            for dep in sorted(self.local_imports(path)):
                if dep in self.OUTSIDE:
                    offenders.append(f"{path.name} imports {dep}")
        self.assertEqual(offenders, [], "\n".join(offenders))

    def test_every_file_in_the_package_is_accounted_for(self):
        """A new subpackage used to escape both halves of this check: it is
        not in LAYERS, so the loop skipped it entirely."""
        rank = set(self.LAYERS) | set(self.OUTSIDE)
        stray = sorted({self.module_name(p)
                        for p in REPO.joinpath("workmap").rglob("*.py")
                        if self.module_name(p) not in rank
                        and p.name != "__init__.py"})
        self.assertEqual(stray, [], "not in the layer list or the leaf list")

    def test_the_layer_list_matches_the_modules_that_exist(self):
        """A layer nobody kept up to date would let anything through."""
        on_disk = {p.stem for p in REPO.joinpath("workmap").glob("*.py")
                   if p.stem != "__init__"}
        on_disk.update(("tui", "drivers"))
        # One list, not a second copy of it: the two drifted apart the moment
        # a new entry point was added, and the copy that was not updated is
        # the one that decides whether this test passes.
        self.assertEqual(sorted(on_disk - set(self.OUTSIDE)), sorted(self.LAYERS),
                         "a module appeared or moved without the layer list "
                         "or the README being updated")

    def test_only_a_driver_speaks_applescript(self):
        """The seam that makes a second emulator a new file rather than a
        diff. Nothing outside drivers/ may talk to an application."""
        offenders = []
        for path in REPO.joinpath("workmap").rglob("*.py"):
            if path.parent.name == "drivers":
                continue
            body = path.read_text()
            if "tell application" in body or "osascript" in body:
                offenders.append(str(path.relative_to(REPO)))
        self.assertEqual(offenders, [])

    def test_the_applescript_check_can_actually_fail(self):
        """The grep above is only worth having if it catches something. This
        is the same check run against a file that does speak AppleScript."""
        body = REPO.joinpath("workmap", "drivers", "apple_terminal.py").read_text()
        self.assertTrue("tell application" in body or "osascript" in body)

    @staticmethod
    def runs_a_multiplexer(path: Path) -> list:
        """Every place this file hands a multiplexer's name to a runner.

        A grep for "tmux" would be useless: model.py lists the multiplexers by
        name, scan.py explains them at length, and this file names them
        twice. The seam is about *running* one, so read the calls: any
        run/run_safe/run_partial/subprocess.* whose first argument is a list
        whose first element names a program in model.MULTIPLEXERS.
        """
        from workmap.model import MULTIPLEXERS, _program_name
        found = []
        for node in ast.walk(ast.parse(path.read_text())):
            if not isinstance(node, ast.Call) or not node.args:
                continue
            name = getattr(node.func, "attr", getattr(node.func, "id", ""))
            if name not in ("run", "run_safe", "run_partial", "check_output",
                            "Popen", "call"):
                continue
            first = node.args[0]
            if not isinstance(first, (ast.List, ast.Tuple)) or not first.elts:
                continue
            head = first.elts[0]
            if isinstance(head, ast.Constant) and isinstance(head.value, str):
                if _program_name(head.value) in MULTIPLEXERS:
                    found.append(f"{path.name}:{node.lineno}")
        return found

    def test_only_one_module_runs_a_multiplexer(self):
        """The same seam as the AppleScript one, one layer along.

        `drivers/` is the only place that speaks to an application;
        `multiplexer.py` is the only place that speaks to tmux. Written as a
        check rather than a sentence in a docstring, because the last time
        this repository described a boundary in prose the description was
        false for months.
        """
        offenders = []
        for path in sorted(REPO.joinpath("workmap").rglob("*.py")):
            if path.name == "multiplexer.py":
                continue
            offenders += self.runs_a_multiplexer(path)
        self.assertEqual(offenders, [], "\n".join(offenders))

    def test_the_multiplexer_check_can_actually_fail(self):
        """The check above is only worth having if it catches something."""
        found = self.runs_a_multiplexer(
            REPO.joinpath("workmap", "multiplexer.py"))
        self.assertTrue(found, "it does not even see the one place that does")

    def test_the_rules_cannot_run_or_signal_anything(self):
        """The rules that decide what a process is are the rules that decide
        what gets killed, so they have to be testable without a machine under
        them. model.py must never act, and now that project identity has moved
        to config.py it must never read a disk either: the resolve() and
        is_dir() calls it used to make were the one exception, and there is no
        longer one to make room for."""
        for leaf in ("themes.py", "model.py"):
            body = REPO.joinpath("workmap", leaf).read_text()
            for forbidden in ("subprocess", "os.kill", "signal.",
                              ".resolve()", ".is_dir()", ".iterdir()",
                              ".exists()", "open("):
                self.assertNotIn(forbidden, body,
                                 f"{leaf} can reach the machine")


if __name__ == "__main__":
    unittest.main(verbosity=2)
