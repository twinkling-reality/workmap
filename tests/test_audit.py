#!/usr/bin/env python3
"""The kill record, and the dry run that lets you check it first.

A tool that sends SIGKILL and keeps no trail cannot be debugged after it gets
something wrong, which is the only time anyone looks. These tests pin both
halves: that every signal is written down, and that nothing is written to the
real user's history while the suite runs.
"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _helpers import TEST_STATE_DIR

from workmap import actions, audit, procs
from workmap.model import Session


class LogLocation(unittest.TestCase):
    def test_the_suite_cannot_touch_the_real_log(self):
        """_helpers redirects WORKMAP_STATE_DIR before workmap is imported."""
        self.assertEqual(audit.state_dir(), TEST_STATE_DIR)
        real = Path.home() / ".local" / "state" / "workmap" / "kills.jsonl"
        self.assertNotEqual(audit.log_path(), real)

    def test_the_override_is_read_per_call_not_at_import(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"WORKMAP_STATE_DIR": tmp}):
                self.assertEqual(audit.log_path(), Path(tmp) / "kills.jsonl")

    def test_it_falls_back_to_the_state_dir_when_unset(self):
        env = {k: v for k, v in os.environ.items() if k != "WORKMAP_STATE_DIR"}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(
                audit.state_dir(),
                Path.home() / ".local" / "state" / "workmap")


class Recording(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.dict(os.environ,
                                  {"WORKMAP_STATE_DIR": self.tmp.name})
        patcher.start()
        self.addCleanup(patcher.stop)

    def lines(self) -> list[dict]:
        return [json.loads(x) for x in
                audit.log_path().read_text().splitlines() if x.strip()]

    def test_intent_is_written_before_the_signal_and_outcome_after(self):
        given = [Session(kind="bg", label="vite", mb=90, pids=[4242],
                         cmds={4242: "node vite"})]
        with mock.patch.object(procs.os, "kill"), \
             mock.patch.object(procs, "still_the_same", return_value=[4242]), \
             mock.patch.object(procs, "pid_alive", return_value=False):
            actions.kill_sessions(given, reason="test")
        events = [r["event"] for r in self.lines()]
        self.assertEqual(events, ["intent", "outcome"],
                         "intent must be on disk before anything is signalled")

    def test_a_crash_mid_kill_still_leaves_the_intent(self):
        """Which is the whole reason intent is a separate record."""
        given = [Session(kind="bg", label="x", mb=1, pids=[1234],
                         cmds={1234: "boom"})]
        with mock.patch.object(procs, "still_the_same",
                               side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                actions.kill_sessions(given, reason="test")
        records = self.lines()
        self.assertEqual(records[0]["event"], "intent")
        self.assertEqual(records[0]["targets"][0]["cmd"], "boom")

    def test_the_record_names_the_process_not_just_the_pid(self):
        given = [Session(kind="bg", label="astro", mb=146, pids=[77],
                         cmds={77: "npm exec astro preview --port 4321"})]
        actions.kill_sessions(given, reason="test", dry_run=True)
        target = self.lines()[0]["targets"][0]
        self.assertEqual(target["cmd"], "npm exec astro preview --port 4321")
        self.assertEqual(target["label"], "astro")

    def test_why_a_pid_was_spared_is_recorded(self):
        """"Nothing happened" has several causes and they are not the same."""
        outcomes: list[dict] = []
        with mock.patch.object(procs, "still_the_same", return_value=[999]):
            procs.kill_pids([999, os.getpid()], {}, dry_run=True,
                            outcomes=outcomes)
        by_pid = {o["pid"]: o["result"] for o in outcomes}
        self.assertEqual(by_pid[os.getpid()], "skipped-recycled")

    def test_protected_pids_are_recorded_as_protected(self):
        outcomes: list[dict] = []
        procs.kill_pids([os.getpid()], {}, dry_run=True, outcomes=outcomes)
        self.assertEqual(outcomes,
                         [{"pid": os.getpid(), "signal": None,
                           "result": "skipped-protected"}])

    def test_logging_failure_never_blocks_a_kill(self):
        with mock.patch.object(audit, "log_path",
                               side_effect=OSError("read-only fs")):
            audit.record_intent("test", [{"pid": 1}], dry_run=True)
            audit.record_outcome("id", [{"pid": 1}])


class DryRun(unittest.TestCase):
    def test_dry_run_sends_no_signal(self):
        with mock.patch.object(procs.os, "kill") as k, \
             mock.patch.object(procs, "still_the_same", return_value=[4242]):
            n = procs.kill_pids([4242], {}, dry_run=True)
        k.assert_not_called()
        self.assertEqual(n, 1, "it still reports what it would have signalled")

    def test_dry_run_still_applies_every_safety_check(self):
        """A preview that skips the guards would preview the wrong thing."""
        outcomes: list[dict] = []
        with mock.patch.object(procs, "current_starts",
                               return_value={5: "Sun Jul 26 18:30:00 2026"}):
            procs.kill_pids([5], {5: "Sun Jul 26 09:00:00 2026"}, dry_run=True,
                            outcomes=outcomes)
        self.assertEqual([o["result"] for o in outcomes], ["skipped-recycled"])

    def test_kill_sessions_reports_the_dry_run_in_its_result(self):
        given = [Session(kind="bg", label="x", mb=1, pids=[4242],
                         cmds={4242: "x"})]
        with mock.patch.object(procs.os, "kill") as k:
            result = actions.kill_sessions(given, dry_run=True)
        k.assert_not_called()
        self.assertTrue(result["dry_run"])
        self.assertTrue(result["event_id"])


class LogReadback(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.dict(os.environ,
                                  {"WORKMAP_STATE_DIR": self.tmp.name})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_no_log_reads_as_empty_not_an_error(self):
        self.assertEqual(audit.read_recent(), [])

    def test_a_corrupt_line_does_not_lose_the_rest(self):
        p = audit.log_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text('{"event": "intent", "id": "a"}\nnot json\n'
                     '{"event": "outcome", "id": "a"}\n')
        self.assertEqual([r["event"] for r in audit.read_recent()],
                         ["intent", "outcome"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
