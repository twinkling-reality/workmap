#!/usr/bin/env python3
"""Reading the machine: process parsing, classification, formatting."""
from __future__ import annotations

import unittest
from pathlib import Path
from unittest import mock

from _helpers import REPO, ps_table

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

    def test_project_from_path_uses_roots(self):
        root = Path("/tmp/wm-roots")
        with mock.patch.object(model, "ROOTS", [root]):
            self.assertEqual(
                model.project_from_path(root / "seorak" / "web")[0], "seorak")
        self.assertEqual(model.project_from_path(None)[0], "other")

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


class Layering(unittest.TestCase):
    """AppleScript stays behind the driver seam, so another terminal emulator
    only ever needs a new terminal.py."""

    def test_only_terminal_py_speaks_applescript(self):
        offenders = []
        for path in REPO.joinpath("workmap").rglob("*.py"):
            if path.name == "terminal.py":
                continue
            body = path.read_text()
            if 'tell application' in body or "osascript" in body:
                offenders.append(path.name)
        self.assertEqual(offenders, [])

    def test_pure_layers_import_nothing_from_the_impure_ones(self):
        for leaf in ("themes.py", "procs.py"):
            body = REPO.joinpath("workmap", leaf).read_text()
            self.assertNotIn("from .terminal", body)
            self.assertNotIn("from .scan", body)


if __name__ == "__main__":
    unittest.main(verbosity=2)
