#!/usr/bin/env python3
"""Configurations that are not the author's.

Every finding in this codebase was verified against one machine: one roots
setting, one user, about a thousand processes. These cover the setups a
stranger installing it will actually have.
"""
from __future__ import annotations

import time
import unittest
from pathlib import Path
from unittest import mock

from _helpers import ps_row, ps_table

from workmap import model, procs, scan
from workmap.model import classify_cmd, project_from_path


def scan_with(ps_output, roots, *, terminal_ok=True, cwd=None, tabs=()):
    with mock.patch.object(model, "ROOTS", list(roots)), \
         mock.patch.object(scan, "ROOTS", list(roots)), \
         mock.patch.object(scan.terminal, "list_terminal_tabs",
                           return_value=list(tabs)), \
         mock.patch.object(scan.terminal, "terminal_status",
                           return_value={"ok": terminal_ok, "reason": ""}), \
         mock.patch.object(scan.procs, "run_safe", return_value=ps_output), \
         mock.patch.object(scan, "footprint_by_pid", return_value={}), \
         mock.patch.object(
             scan, "cwd_for_pids",
             side_effect=lambda pids: ({p: cwd for p in pids} if cwd else {})), \
         mock.patch.object(scan, "cwd_for_pid", return_value=cwd), \
         mock.patch.object(scan, "profile_for", return_value="Basic"):
        return scan.build_projects()


def leftovers(projects):
    return [(p.name, s.label) for p in projects for s in p.sessions
            if s.kind == "bg"]


class NoRootsConfigured(unittest.TestCase):
    """A fresh install on a machine with no ~/dev, ~/code or ~/src."""

    PS = ps_table([
        dict(pid=400, cmd="npm run dev"),
        dict(pid=401, ppid=400, cmd="node /somewhere/else/vite"),
    ])

    def test_nothing_is_attributed_and_nothing_is_offered_for_killing(self):
        """With no roots, no path can be a project, so nothing is a leftover.

        Failing closed matters: the alternative is treating every directory on
        the machine as a project and offering the lot for killing.
        """
        found = scan_with(self.PS, [], cwd=Path("/somewhere/else"))
        self.assertEqual(leftovers(found), [])

    def test_the_user_is_told_why_nothing_is_ever_found(self):
        """Failing closed silently is its own bug: a fresh install would just
        never find anything and never say why."""
        from workmap import config
        with mock.patch.object(config, "ROOTS", []):
            advice = config.roots_advice()
        # It has to name the command that fixes it. The old wording asked the
        # reader to hand-edit a JSON file and never mentioned `workmap setup`,
        # which is the thing that exists to answer this.
        self.assertIn("workmap setup", advice)
        # A root that exists has nothing to say.
        with mock.patch.object(config, "ROOTS", [Path(__file__).parent]):
            self.assertEqual(config.roots_advice(), "")

    def test_a_root_that_is_not_there_is_not_answered_with_silence(self):
        """A typo in the config file, an unmounted disk, a renamed folder:
        project_dirs() steps over an unreadable root without a word, so the
        desk came up empty and looked exactly like having nothing open."""
        from workmap import config
        with mock.patch.object(config, "ROOTS", [Path("/definitely/not/here")]):
            advice = config.roots_advice()
        self.assertIn("/definitely/not/here", advice)
        self.assertIn("workmap setup", advice)

    def test_one_missing_root_among_several_is_named(self):
        from workmap import config
        here = Path(__file__).parent
        with mock.patch.object(config, "ROOTS", [here, Path("/gone")]):
            advice = config.roots_advice()
        self.assertIn("/gone", advice)
        self.assertNotIn(str(here), advice, "the one that works is not news")

    def test_project_from_path_still_answers(self):
        with mock.patch.object(model, "ROOTS", []):
            name, path = project_from_path(Path("/opt/things/api"))
        self.assertEqual(name, "api")

    def test_a_home_directory_project_is_not_a_project(self):
        with mock.patch.object(model, "ROOTS", []):
            self.assertEqual(project_from_path(Path.home())[0], "home")
            self.assertEqual(project_from_path(Path.home() / "notes")[0], "home")

    def test_a_home_reached_through_a_symlink_is_still_home(self):
        """The comparison has to be resolved on both sides.

        Everything else in project_from_path compares resolved paths, and this
        one compared a resolved path against a raw Path.home(). A stock
        /Users/name is not a symlink so it never showed here; anywhere it is
        one, every directory beside home became a project named after itself.
        Caught by running the suite with HOME set to a temp directory, which
        on macOS is /var/... reached through a symlink to /private/var.
        """
        import os
        import tempfile
        real = Path(tempfile.mkdtemp())
        link = real.parent / (real.name + "-link")
        os.symlink(real, link)
        self.addCleanup(os.unlink, link)
        self.addCleanup(lambda: real.rmdir() if real.exists() else None)
        self.assertNotEqual(link, link.resolve(), "premise: it is a symlink")

        with mock.patch.object(model, "ROOTS", []), \
             mock.patch.dict(os.environ, {"HOME": str(link)}), \
             mock.patch.object(model.Path, "home",
                               staticmethod(lambda: link)):
            model._resolved_roots.clear()
            self.addCleanup(model._resolved_roots.clear)
            self.assertEqual(project_from_path(link)[0], "home")
            self.assertEqual(project_from_path(real)[0], "home")


class OutsideEveryRoot(unittest.TestCase):
    """Roots are configured, but the process is somewhere else entirely."""

    ROOT = Path("/Users/someone/dev")

    def test_a_dev_server_in_tmp_is_not_offered_for_killing(self):
        ps = ps_table([dict(pid=700, cmd="node /tmp/scratch/node_modules/"
                                         ".bin/vite")])
        found = scan_with(ps, [self.ROOT], cwd=Path("/tmp/scratch"))
        self.assertEqual(leftovers(found), [],
                         "a project is a directory under a root, not anywhere")

    def test_the_same_server_under_a_root_is_offered(self):
        ps = ps_table([dict(pid=700, cmd=f"node {self.ROOT}/app/node_modules/"
                                         ".bin/vite")])
        found = scan_with(ps, [self.ROOT])
        self.assertEqual(leftovers(found), [("app", "vite")])


class SeveralRoots(unittest.TestCase):
    """`WORKMAP_ROOTS=~/work:~/oss` — two unrelated trees."""

    A = Path("/Users/someone/work")
    B = Path("/Users/someone/oss")

    def test_each_root_names_its_own_projects(self):
        with mock.patch.object(model, "ROOTS", [self.A, self.B]):
            self.assertEqual(project_from_path(self.A / "api" / "src")[0], "api")
            self.assertEqual(project_from_path(self.B / "lib")[0], "lib")

    def test_the_first_matching_root_wins(self):
        """Order is precedence, so an ambiguous path must resolve the same way
        every time rather than by dict iteration luck."""
        for _ in range(5):
            with mock.patch.object(model, "ROOTS", [self.A, self.B]):
                self.assertEqual(
                    project_from_path(self.A / "api")[1], self.A / "api")

    def test_a_path_under_no_root_is_not_forced_into_one(self):
        with mock.patch.object(model, "ROOTS", [self.A, self.B]):
            name, _ = project_from_path(Path("/tmp/scratch"))
        self.assertEqual(name, "scratch")

    def test_leftovers_are_found_under_the_second_root_too(self):
        ps = ps_table([dict(pid=500, cmd=f"node {self.B}/lib/node_modules/"
                                          ".bin/vite")])
        found = scan_with(ps, [self.A, self.B])
        self.assertEqual(leftovers(found), [("lib", "vite")])


class AProjectNameWithASpaceInIt(unittest.TestCase):
    """`addressable()` allows spaces and `projects` offers such directories.

    Reading the project out of a command line stopped at the first space, so
    an orphan from `<root>/my project` was filed under `my`: `workmap kill
    "my project"` reported all clear, and `workmap kill my` signalled it.
    """

    def setUp(self):
        import tempfile
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "my project" / "node_modules" / ".bin").mkdir(parents=True)
        (self.root / "my").mkdir()

    def cmd(self):
        return f"node {self.root}/my project/node_modules/.bin/vite"

    def test_the_whole_name_is_read(self):
        with mock.patch.object(model, "ROOTS", [self.root]):
            self.assertEqual(model.path_in_cmd(self.cmd()),
                             self.root / "my project")

    def test_and_the_orphan_is_filed_under_it(self):
        ps = ps_table([dict(pid=500, cmd=self.cmd())])
        found = scan_with(ps, [self.root])
        self.assertEqual(leftovers(found), [("my project", "vite")])

    def test_a_name_with_no_space_is_unaffected(self):
        with mock.patch.object(model, "ROOTS", [self.root]):
            self.assertEqual(
                model.path_in_cmd(f"node {self.root}/my/node_modules/.bin/vite"),
                self.root / "my")


class WhereItRunsBeatsWhatItSays(unittest.TestCase):
    """A flag value that happens to contain a root must not decide the project.

    Reading a project out of an argument is the mistake this codebase keeps
    finding. The working directory is the fact; the command line is a guess,
    and it is only consulted when the fact cannot be read.
    """

    ROOT = Path("/Users/someone/dev")

    def test_the_working_directory_wins(self):
        ps = ps_table([dict(pid=500, cmd=f"node /opt/tool/vite "
                                          f"--cache {self.ROOT}/other/.cache")])
        found = scan_with(ps, [self.ROOT], cwd=self.ROOT / "real")
        self.assertEqual(leftovers(found), [("real", "vite")])

    def test_the_command_line_is_still_the_fallback(self):
        ps = ps_table([dict(pid=500,
                            cmd=f"node {self.ROOT}/app/node_modules/.bin/vite")])
        found = scan_with(ps, [self.ROOT], cwd=None)
        self.assertEqual(leftovers(found), [("app", "vite")])


class NestedRoots(unittest.TestCase):
    """~/dev and ~/dev/Company both configured, which is easy to do by hand."""

    OUTER = Path("/Users/someone/dev")
    INNER = OUTER / "Company"

    def test_the_more_specific_root_wins_whichever_order_they_are_in(self):
        """This used to depend on the order they were listed in, and a test
        pinned that as a deliberate choice. It is a trap rather than a choice:
        one way round a server in ~/dev/Company/api is "api" and the other it
        is "Company", nothing on screen says which happened, and `workmap kill
        api` quietly does nothing on one of the two. Configuring both roots
        can only mean "these are both places projects live"."""
        for order in ([self.INNER, self.OUTER], [self.OUTER, self.INNER]):
            with self.subTest(order=[str(p) for p in order]):
                with mock.patch.object(model, "ROOTS", order):
                    name, path = project_from_path(self.INNER / "api" / "web")
                self.assertEqual(name, "api")
                self.assertEqual(path, self.INNER / "api")

    def test_the_outer_root_still_claims_what_is_only_under_it(self):
        for order in ([self.INNER, self.OUTER], [self.OUTER, self.INNER]):
            with self.subTest(order=[str(p) for p in order]):
                with mock.patch.object(model, "ROOTS", order):
                    name, _ = project_from_path(self.OUTER / "solo" / "src")
                self.assertEqual(name, "solo")

    def test_a_root_is_not_offered_as_a_project_inside_another_root(self):
        """`work Company` used to land in the folder holding the projects."""
        import tempfile
        from workmap import config
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        outer = Path(tmp.name)
        inner = outer / "Company"
        (inner / "api").mkdir(parents=True)
        (outer / "solo").mkdir()
        with mock.patch.object(config, "ROOTS", [outer, inner]):
            names = [n for n, _ in config.project_dirs()]
        self.assertIn("api", names)
        self.assertIn("solo", names)
        self.assertNotIn("Company", names)

    def test_a_root_itself_is_named_after_itself(self):
        with mock.patch.object(model, "ROOTS", [self.OUTER]):
            self.assertEqual(project_from_path(self.OUTER)[0], "dev")


class OtherPeoplesUsernames(unittest.TestCase):
    def test_classification_does_not_depend_on_the_home_directory(self):
        for home in ("/Users/ada", "/Users/glendonchin", "/home/l", "/Users/x y"):
            cmd = f"node {home}/dev/app/node_modules/.bin/vite"
            self.assertEqual(classify_cmd(cmd), "vite", home)

    def test_a_username_that_looks_like_a_tool_does_not_classify(self):
        """Someone called "codex" or "claude" must not have every process of
        theirs read as an agent. This is the original bug in another dress."""
        for user in ("codex", "claude", "vite"):
            cmd = f"/bin/zsh -c cd /Users/{user}/dev && ls"
            self.assertIsNone(classify_cmd(cmd), cmd)
            self.assertIsNone(classify_cmd(f"/Users/{user}/bin/somethingelse"))

    def test_a_project_named_after_a_tool_is_still_just_a_path(self):
        cmd = "node /Users/ada/dev/vite/scripts/build.js"
        self.assertIsNone(classify_cmd(cmd),
                          "a directory called vite is not a running vite")


class ABigMachine(unittest.TestCase):
    """Everything was measured at ~1000 processes. Check the shape holds."""

    def test_five_thousand_processes_parse_and_stay_fast(self):
        rows = [dict(pid=i, ppid=1, cmd=f"/usr/bin/thing{i}")
                for i in range(2, 5002)]
        ps = ps_table(rows)
        start = time.time()
        with mock.patch.object(procs, "run_safe", return_value=ps):
            parsed, kids = procs.process_snapshot()
        elapsed = time.time() - start
        self.assertEqual(len(parsed), 5000)
        self.assertLess(elapsed, 2.0, f"parsing took {elapsed:.2f}s")

    def test_a_deep_process_tree_does_not_recurse_to_death(self):
        kids = {i: [i + 1] for i in range(1, 10000)}
        self.assertEqual(len(procs.descendant_pids(1, kids)), 10000)

    def test_a_cycle_in_the_parent_map_terminates(self):
        """ps is a snapshot of a moving target; do not trust it to be a tree."""
        kids = {1: [2], 2: [3], 3: [1]}
        self.assertEqual(procs.descendant_pids(1, kids), {1, 2, 3})

    def test_a_malformed_ps_line_does_not_lose_the_table(self):
        ps = (ps_row(pid=10, cmd="npm run dev")
              + "garbage without enough fields\n"
              + "not-a-pid x y z Sun Jul 26 09:00:00 2026 thing\n"
              + ps_row(pid=11, cmd="npm run build"))
        with mock.patch.object(procs, "run_safe", return_value=ps):
            rows, _ = procs.process_snapshot()
        self.assertEqual([r["pid"] for r in rows], [10, 11])


class AHomeThatCannotHoldSettings(unittest.TestCase):
    """ROOTS is computed at import, so anything load_config() raises kills
    the import: `workmap --help`, `workmap --version` and `import workmap` in
    somebody else's program all died before reaching a line that could
    explain. Making the directory belongs to writing."""

    def setUp(self):
        import tempfile
        from workmap import config
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        blocked = Path(tmp.name) / ".config"
        blocked.write_text("a file where a directory should be")
        self.config = config
        for name, value in (("CONFIG_DIR", blocked / "workmap"),
                            ("CONFIG_PATH", blocked / "workmap" / "p.json")):
            patch = mock.patch.object(config, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_reading_the_settings_never_raises(self):
        self.assertEqual(self.config.load_config(), {"profiles": {}})

    def test_and_neither_does_working_out_the_roots(self):
        with mock.patch.dict("os.environ", {}, clear=False) as env:
            import os
            os.environ.pop("WORKMAP_ROOTS", None)
            os.environ.pop("DEVSTACK_ROOTS", None)
            self.assertIsInstance(self.config.configured_roots(), list)

    def test_writing_still_says_it_could_not(self):
        """Reading degrades; writing must not pretend it worked."""
        with self.assertRaises(OSError):
            self.config.save_config({"profiles": {}})


if __name__ == "__main__":
    unittest.main(verbosity=2)
