#!/usr/bin/env python3
"""Configurations that are not the author's.

Every finding in this codebase was verified against one machine: one roots
setting, one user, about a thousand processes. These cover the setups a
stranger installing it will actually have.
"""
from __future__ import annotations

import os
import time
import unittest
from pathlib import Path
from unittest import mock

from _helpers import ps_row, ps_table

from workmap import config, model, multiplexer, procs, scan
from workmap.config import ProjectId, ProjectIndex
from workmap.model import classify_cmd


def index(*projects) -> ProjectIndex:
    """An index over (root, name) pairs, without needing them on disk."""
    return ProjectIndex(
        [ProjectId(name=name, path=Path(root) / name, real=Path(root) / name)
         for root, name in projects],
        home=Path.home(),
    )


def scan_with(ps_output, roots, *, terminal_ok=True, cwd=None, tabs=(),
              projects=()):
    """build_projects() over a fixed process table.

    `projects` names the (root, name) pairs that are on the disk. It is
    separate from `roots` on purpose: a root is where the user says projects
    live, and a project is a directory that is actually there. The two used to
    be the same fact, which is how a path under a root got a project that did
    not exist.
    """
    with mock.patch.object(scan, "build_project_index",
                           return_value=index(*projects)), \
         mock.patch.object(config, "ROOTS", list(roots)), \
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
         mock.patch.object(multiplexer, "unix_socket_paths", return_value={}), \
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

    def test_no_path_at_all_is_a_project(self):
        """With nothing on disk to be a project, nothing is one.

        This used to answer "api" for /opt/things/api with no roots
        configured: the name was read off the path itself, so every directory
        on the machine was a project waiting for something to run in it.
        """
        empty = index()
        self.assertIsNone(empty.of_path(Path("/opt/things/api")))
        self.assertIsNone(empty.of_path(Path.home()))

    def test_a_window_somewhere_that_is_not_a_project_still_gets_a_bucket(self):
        """A window belongs on the desk wherever it is; an orphan does not."""
        empty = index()
        self.assertEqual(empty.bucket_for(Path.home())[0], "home")
        self.assertEqual(empty.bucket_for(Path.home() / "notes")[0], "home")
        self.assertEqual(empty.bucket_for(Path("/opt/things/api"))[0], "api")
        self.assertEqual(empty.bucket_for(None)[0], "other")

    def test_a_home_reached_through_a_symlink_is_still_home(self):
        """The comparison has to be resolved on both sides.

        A working directory comes back from the kernel already resolved, and
        this compared it against a raw Path.home(). A stock /Users/name is not
        a symlink so it never showed here; anywhere it is one, every directory
        beside home became a project named after itself. Caught by running the
        suite with HOME set to a temp directory, which on macOS is /var/...
        reached through a symlink to /private/var.
        """
        import os
        import tempfile
        real = Path(tempfile.mkdtemp())
        link = real.parent / (real.name + "-link")
        os.symlink(real, link)
        self.addCleanup(os.unlink, link)
        self.addCleanup(lambda: real.rmdir() if real.exists() else None)
        self.assertNotEqual(link, link.resolve(), "premise: it is a symlink")

        with mock.patch.object(config, "ROOTS", []), \
             mock.patch.dict(os.environ, {"HOME": str(link)}), \
             mock.patch.object(config.Path, "home", staticmethod(lambda: link)):
            built = config.build_project_index()
        # A working directory comes back from the kernel resolved, which is
        # what the index has to match against.
        self.assertEqual(built.bucket_for(real.resolve())[0], "home")
        self.assertEqual(built.bucket_for(real.resolve() / "notes")[0], "home")


class OutsideEveryRoot(unittest.TestCase):
    """Roots are configured, but the process is somewhere else entirely."""

    ROOT = Path("/Users/someone/dev")

    def test_a_dev_server_in_tmp_is_not_offered_for_killing(self):
        ps = ps_table([dict(pid=700, cmd="node /tmp/scratch/node_modules/"
                                         ".bin/vite")])
        found = scan_with(ps, [self.ROOT], cwd=Path("/tmp/scratch"),
                          projects=[(self.ROOT, "app")])
        self.assertEqual(leftovers(found), [],
                         "a project is a directory under a root, not anywhere")

    def test_the_same_server_under_a_root_is_offered(self):
        ps = ps_table([dict(pid=700, cmd=f"node {self.ROOT}/app/node_modules/"
                                         ".bin/vite")])
        found = scan_with(ps, [self.ROOT], projects=[(self.ROOT, "app")])
        self.assertEqual(leftovers(found), [("app", "vite")])

    def test_a_directory_under_a_root_that_is_not_a_project_is_not_one(self):
        """Under a root and being a project were two answers to one question.

        A dot directory, a directory that has been deleted, and the root
        itself all passed "is it under a root" and were then given a project
        name by a rule that read the path rather than the disk. `workmap kill`
        named things `workmap projects` had never listed.
        """
        for where in (".cache", "gone", ""):
            with self.subTest(where=where or "the root itself"):
                cwd = self.ROOT / where if where else self.ROOT
                ps = ps_table([dict(pid=700, cmd="node /x/node_modules/"
                                                 ".bin/vite")])
                found = scan_with(ps, [self.ROOT], cwd=cwd,
                                  projects=[(self.ROOT, "app")])
                self.assertEqual(leftovers(found), [])


class SeveralRoots(unittest.TestCase):
    """`WORKMAP_ROOTS=~/work:~/oss` — two unrelated trees."""

    A = Path("/Users/someone/work")
    B = Path("/Users/someone/oss")

    def test_each_root_names_its_own_projects(self):
        both = index((self.A, "api"), (self.B, "lib"))
        self.assertEqual(both.of_path(self.A / "api" / "src").name, "api")
        self.assertEqual(both.of_path(self.B / "lib").name, "lib")

    def test_the_answer_does_not_depend_on_iteration_luck(self):
        """An ambiguous path has to resolve the same way every time."""
        both = index((self.A, "api"), (self.B, "lib"))
        for _ in range(5):
            self.assertEqual(both.of_path(self.A / "api").path, self.A / "api")

    def test_a_path_under_no_root_is_not_forced_into_one(self):
        both = index((self.A, "api"), (self.B, "lib"))
        self.assertIsNone(both.of_path(Path("/tmp/scratch")))

    def test_orphans_are_found_under_the_second_root_too(self):
        ps = ps_table([dict(pid=500, cmd=f"node {self.B}/lib/node_modules/"
                                          ".bin/vite")])
        found = scan_with(ps, [self.A, self.B],
                          projects=[(self.A, "api"), (self.B, "lib")])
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

    def built(self):
        with mock.patch.object(config, "ROOTS", [self.root]):
            return config.build_project_index()

    def test_the_whole_name_is_read(self):
        self.assertEqual(self.built().in_cmd(self.cmd()).name, "my project")

    def test_and_the_orphan_is_filed_under_it(self):
        ps = ps_table([dict(pid=500, cmd=self.cmd())])
        found = scan_with(ps, [self.root],
                          projects=[(self.root, "my project"),
                                    (self.root, "my")])
        self.assertEqual(leftovers(found), [("my project", "vite")])

    def test_a_name_with_no_space_is_unaffected(self):
        found = self.built().in_cmd(
            f"node {self.root}/my/node_modules/.bin/vite")
        self.assertEqual(found.name, "my")

    def test_a_longer_name_starting_the_same_way_is_not_matched(self):
        """`<root>/my` must not claim `<root>/myself`, which is a different
        project and only shares a prefix of the string."""
        (self.root / "myself").mkdir()
        found = self.built().in_cmd(f"node {self.root}/myself/x/vite")
        self.assertEqual(found.name, "myself")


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
        found = scan_with(ps, [self.ROOT], cwd=self.ROOT / "real",
                          projects=[(self.ROOT, "real"), (self.ROOT, "other")])
        self.assertEqual(leftovers(found), [("real", "vite")])

    def test_the_command_line_is_still_the_fallback(self):
        ps = ps_table([dict(pid=500,
                            cmd=f"node {self.ROOT}/app/node_modules/.bin/vite")])
        found = scan_with(ps, [self.ROOT], cwd=None,
                          projects=[(self.ROOT, "app")])
        self.assertEqual(leftovers(found), [("app", "vite")])

    def test_an_argument_naming_a_directory_that_is_not_a_project_finds_none(self):
        """The fallback can only ever answer with a project that is there.

        It used to read the word after a root out of any argument, so a cache
        directory or a log path named a project into existence and the process
        was offered for killing under it.
        """
        ps = ps_table([dict(pid=500, cmd=f"node /opt/tool/vite "
                                          f"--cache {self.ROOT}/nosuch/.cache")])
        found = scan_with(ps, [self.ROOT], cwd=None,
                          projects=[(self.ROOT, "app")])
        self.assertEqual(leftovers(found), [])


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
        can only mean "these are both places projects live".

        There is no precedence rule left to get wrong: the inner project's own
        path is simply the longer one above the process, so it matches first.
        """
        for order in ([(self.INNER, "api"), (self.OUTER, "solo")],
                      [(self.OUTER, "solo"), (self.INNER, "api")]):
            with self.subTest(order=[str(p) for p, _ in order]):
                found = index(*order).of_path(self.INNER / "api" / "web")
                self.assertEqual(found.name, "api")
                self.assertEqual(found.path, self.INNER / "api")

    def test_the_outer_root_still_claims_what_is_only_under_it(self):
        both = index((self.INNER, "api"), (self.OUTER, "solo"))
        self.assertEqual(both.of_path(self.OUTER / "solo" / "src").name, "solo")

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

    def test_a_root_itself_is_not_a_project(self):
        """It used to be one, named after the root.

        `project_dirs()` has always refused to offer a root as a project,
        because a root holds projects rather than being one. The path rule
        disagreed, so a dev server started in the root directory itself became
        a project that `workmap kill` named, `workmap projects` did not list,
        and `work` could not reach.
        """
        one = index((self.OUTER, "solo"))
        self.assertIsNone(one.of_path(self.OUTER))


class OtherPeoplesUsernames(unittest.TestCase):
    def test_classification_does_not_depend_on_the_home_directory(self):
        for home in ("/Users/ada", "/Users/o'brien", "/home/l", "/Users/x y"):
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


class ProjectsOnARealDisk(unittest.TestCase):
    """The index, built by listing directories that are really there.

    Everything above hands the answer over so a scan test can talk about
    /Users/someone/dev without creating one. This is the other half: the
    listing itself, over the shapes a stranger's disk actually has.
    """

    def setUp(self):
        import os
        import tempfile
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "dev"
        self.away = Path(tmp.name) / "elsewhere"
        (self.root / "plain").mkdir(parents=True)
        (self.away / "offsite").mkdir(parents=True)
        (self.root / "contextnook").mkdir()
        (self.root / "contextnook-site").mkdir()
        (self.root / "my project").mkdir()
        (self.root / ".hidden").mkdir()
        (self.root / "notes.txt").write_text("not a directory")
        os.symlink(self.away / "offsite", self.root / "offsite")
        os.symlink(self.away / "nothing-here", self.root / "dangling")
        self.built = self.build([self.root])

    def build(self, roots):
        with mock.patch.object(config, "ROOTS", list(roots)):
            return config.build_project_index()

    def names(self):
        return sorted(p.name for p in self.built.projects)

    def test_a_project_is_a_directory_that_is_there(self):
        self.assertEqual(self.names(),
                         ["contextnook", "contextnook-site", "my project",
                          "offsite", "plain"])

    def test_a_symlinked_project_is_found_by_the_path_a_process_reports(self):
        """The gap this closes. A working directory comes back from the kernel
        already resolved, so a server in <root>/offsite says it is in
        <elsewhere>/offsite, which is under no root and was dropped."""
        # Resolved, because that is the only spelling a process can give back.
        reported = (self.away / "offsite").resolve() / "src"
        found = self.built.of_path(reported)
        self.assertIsNotNone(found, "an orphan there used to be invisible")
        self.assertEqual(found.name, "offsite")

    def test_and_work_still_lands_where_you_reached_it_through(self):
        """The other half of the same fact: the resolved path is what a
        process reports, and the link is where the person meant to go."""
        found = self.built.of_path((self.away / "offsite").resolve())
        self.assertEqual(found.path, self.root / "offsite")
        self.assertEqual(found.real, (self.away / "offsite").resolve())

    def test_a_sibling_that_only_shares_a_prefix_is_a_different_project(self):
        """Longest match, by path component and not by string.

        These two are real neighbours on the machine this was written on, and
        a string prefix would put every orphan in the second under the first.
        """
        deeper = self.built.of_path(self.root / "contextnook-site" / "src")
        self.assertEqual(deeper.name, "contextnook-site")

    def test_and_a_sibling_that_is_not_a_project_belongs_to_nobody(self):
        """The case a longest-first walk cannot cover on its own.

        With both neighbours indexed, whichever way the comparison is written
        the longer one is tried first and wins. The comparison only shows its
        hand when the longer one is absent: by string, a server in
        `contextnook-site` is then filed under `contextnook` and
        `workmap kill contextnook` signals somebody else's work.
        """
        import shutil
        shutil.rmtree(self.root / "contextnook-site")
        built = self.build([self.root])
        self.assertIsNone(built.of_path(self.root / "contextnook-site" / "src"))
        self.assertIsNotNone(built.of_path(self.root / "contextnook" / "src"))

    def test_the_root_itself_and_a_dot_directory_are_not_projects(self):
        for where in (self.root, self.root / ".hidden",
                      self.root / "gone", self.root / "notes.txt"):
            with self.subTest(where=where.name or "the root"):
                self.assertIsNone(self.built.of_path(where))

    def test_a_dangling_symlink_is_not_a_project(self):
        self.assertNotIn("dangling", self.names())

    def test_a_link_to_the_place_projects_live_is_not_a_project(self):
        """A symlink may leave its root, which is the point of supporting one.
        It may not come back out above it, or land on the home directory:
        both of those are somewhere projects live rather than one of them, and
        following the link made every directory in there part of one project.
        """
        import os
        os.symlink(self.root.parent, self.root / "up")
        os.symlink(Path.home(), self.root / "dotfiles")
        os.symlink(self.root, self.root / "self")
        built = self.build([self.root])
        for name in ("up", "dotfiles", "self"):
            with self.subTest(name=name):
                self.assertNotIn(name, [p.name for p in built.projects])
        self.assertIsNone(built.of_path(Path.home() / "Downloads"),
                          "a dev server in the home folder is nobody's orphan")
        self.assertIn("offsite", [p.name for p in built.projects],
                      "a link that leaves the root sideways is still a project")

    def test_two_roots_with_the_same_name_both_keep_their_orphans(self):
        """Only one can answer to a typed name; both can hold work.

        The listing was keyed by name, so with an `api` under each of two
        roots the second one's projects were dropped outright: every orphan
        under it was invisible, permanently and silently.
        """
        other = self.root.parent / "oss"
        (other / "plain").mkdir(parents=True)
        (other / "solo").mkdir()
        built = self.build([self.root, other])
        self.assertEqual(built.of_path(self.root / "plain" / "x").path,
                         self.root / "plain")
        self.assertEqual(built.of_path(other / "plain" / "x").path,
                         other / "plain")
        with mock.patch.object(config, "ROOTS", [self.root, other]):
            offered = dict(config.project_dirs())
        self.assertEqual(offered["plain"], self.root / "plain",
                         "a typed name can only go one place, the first root")
        self.assertIn("solo", offered)

    def test_a_command_line_can_only_name_a_project_that_is_there(self):
        """The fallback for a process whose working directory cannot be read.

        Anchored on the project's whole path, so a project called `dev` or
        `api` cannot be matched out of the middle of a flag value, and a
        directory that is not a project cannot be named into being one.
        """
        cmd = f"node {self.root}/my project/node_modules/.bin/vite"
        self.assertEqual(self.built.in_cmd(cmd).name, "my project")
        self.assertIsNone(
            self.built.in_cmd(f"node /opt/tool/vite --cache {self.root}/gone/x"))
        self.assertIsNone(self.built.in_cmd("node /opt/plain/x/vite"),
                          "a project name loose in another path is not a match")

    def test_a_tab_is_placed_by_its_title_only_if_that_names_a_project(self):
        """Terminal puts the working directory in front of its own title, so
        a tab whose processes will not say where they are can still be placed
        by what it is called. Through the index like every other reading of a
        name: it used to accept any directory at all under a root, including
        one that is not a project and one that is not there."""
        self.assertEqual(self.built.named("plain").path, self.root / "plain")
        for prefix in (".hidden", "gone", "notes.txt", ""):
            with self.subTest(prefix=prefix or "(empty)"):
                self.assertIsNone(self.built.named(prefix))

    def test_a_command_line_match_has_to_end_where_the_project_does(self):
        """`<root>/plain` must not be read out of `<root>/plainer`.

        The match is anchored on the project's whole path, so the only way to
        get this wrong is to stop checking what follows it. A directory that
        is not a project then borrows the name of the one it starts like, and
        the orphan is charged to a project it has nothing to do with.
        """
        for suffix in ("er/src/x", "-2/src/x"):
            with self.subTest(suffix=suffix):
                self.assertIsNone(
                    self.built.in_cmd(f"node {self.root}/plain{suffix}/vite"))
        self.assertEqual(
            self.built.in_cmd(f"node {self.root}/plain/x/vite").name, "plain")

    def test_a_root_nobody_may_read_is_said_out_loud(self):
        """is_dir() answers True for it and iterdir() does not.

        Those are different questions and only the second is the one the tool
        depends on, so a folder whose permissions changed was reported as fine
        while every project in it and every orphan under it vanished.
        """
        import os
        shut = self.root.parent / "locked"
        shut.mkdir()
        (shut / "api").mkdir()
        os.chmod(shut, 0o000)
        self.addCleanup(os.chmod, shut, 0o755)
        self.assertTrue(shut.is_dir(), "premise: it still looks like a folder")
        built = self.build([self.root, shut])
        self.assertEqual(built.unreadable, [shut])
        with mock.patch.object(config, "ROOTS", [self.root, shut]):
            advice = config.roots_advice()
        self.assertIn(str(shut), advice)
        self.assertIn("can't be read", advice)

    def test_a_directory_nobody_may_traverse_does_not_take_the_scan_with_it(self):
        """Path.exists() raises EACCES on Python 3.9, which is the floor this
        ships against and the interpreter it installs into. Python 3.12
        swallows it and answers False, so nothing about this shows on a newer
        one. Three call sites read a path that a stranger's permissions can
        make unreadable, and the one in the scan runs on every keypress.
        """
        import os
        from workmap import cli, procs
        locked = self.root / "locked"
        locked.mkdir()
        (locked / "proj").mkdir()
        os.chmod(locked, 0o000)
        self.addCleanup(os.chmod, locked, 0o755)

        lsof = f"p900\nfcwd\nn{locked}/proj\n"
        with mock.patch.object(procs, "run_partial", return_value=lsof):
            found = procs.cwd_for_pids([900])
        self.assertEqual(found, {900: locked / "proj"},
                         "lsof just said a live process is in it, so it is there")

        # And the one it is really there to catch still answers no.
        gone = f"p901\nfcwd\nn{self.root}/deleted-since\n"
        with mock.patch.object(procs, "run_partial", return_value=gone):
            self.assertEqual(procs.cwd_for_pids([901]), {})

        with mock.patch.object(config, "ROOTS", [self.root]):
            self.assertIsInstance(cli.sample_project(), str)
            self.assertTrue(config.build_project_index().projects)

    def test_the_same_name_spelled_two_ways_is_one_project(self):
        """macOS filesystems disagree about whether "é" is one character."""
        import unicodedata
        composed = unicodedata.normalize("NFC", "café-api")
        decomposed = unicodedata.normalize("NFD", "café-api")
        (self.root / composed).mkdir()
        built = self.build([self.root])
        self.assertIsNotNone(built.named(decomposed))
        self.assertIsNotNone(built.named(composed))
        self.assertIsNone(built.named("cafe-api"))


class ADirectoryYouAreNotAllowedToLookInside(unittest.TestCase):
    """`procs._still_there` decides whether a working directory has been
    deleted, and only "no such file" is allowed to mean yes.

    It is the difference between dropping a process whose project folder has
    genuinely gone and dropping one whose folder is merely not yours to
    traverse. lsof has just said a live process is sitting in it, so it is
    there, and a scan that decides otherwise leaves that process unattributed
    and therefore outside the project its orphans get swept with.

    Every test that reached this replaced it with `return_value=True`, so the
    function itself had never been run against a real directory in the suite,
    and the branch it takes on the ordinary case had never been taken at all.
    """

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_a_directory_that_is_there(self):
        """The answer in every ordinary case, and the one nothing took."""
        self.assertTrue(procs._still_there(self.root))

    def test_a_directory_that_has_been_deleted(self):
        gone = self.root / "gone"
        gone.mkdir()
        gone.rmdir()
        self.assertFalse(procs._still_there(gone))

    @unittest.skipIf(os.geteuid() == 0, "root can traverse anything")
    def test_a_directory_nobody_may_traverse_is_still_there(self):
        """The case the whole function exists for, and the one that differs
        between the two interpreters this ships against: 3.9 propagates EACCES
        out of `exists()` and 3.12 answers False. Neither is the right answer,
        so it asks with `stat()` and tells the two errors apart."""
        shut = self.root / "shut"
        inside = shut / "project"
        inside.mkdir(parents=True)
        shut.chmod(0o000)
        self.addCleanup(shut.chmod, 0o700)
        with self.assertRaises(PermissionError):
            inside.stat()
        self.assertTrue(procs._still_there(inside),
                        "a directory you cannot read was called deleted")

    def test_a_file_is_not_a_deleted_directory(self):
        """`stat()` answers for a file too. Reading that as "gone" would drop
        a process whose working directory has been replaced by a file, which
        is a strange machine but not an absent one."""
        f = self.root / "notadir"
        f.write_text("")
        self.assertTrue(procs._still_there(f))


if __name__ == "__main__":
    unittest.main(verbosity=2)
