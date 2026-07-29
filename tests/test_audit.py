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


class Trimming(unittest.TestCase):
    """Rotation, which no test reached at all.

    It is the one piece of this module that deletes rather than appends, and
    it runs on the write that follows a kill. Getting it backwards keeps the
    oldest records and throws away the ones describing what just happened,
    which is exactly the history somebody goes looking for.

    The real ceiling is 4 MB, so these lower it rather than writing 4 MB per
    test: what is under test is which end survives and when, not the number.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.dict(os.environ,
                                  {"WORKMAP_STATE_DIR": self.tmp.name})
        patcher.start()
        self.addCleanup(patcher.stop)

    def small_ceiling(self, max_bytes=2000, keep_bytes=1000, max_lines=5000):
        for name, value in (("MAX_BYTES", max_bytes), ("KEEP_BYTES", keep_bytes),
                            ("MAX_LINES", max_lines)):
            if value is None:
                continue
            p = mock.patch.object(audit, name, value)
            p.start()
            self.addCleanup(p.stop)

    def fill(self, n: int) -> Path:
        """n records, numbered so which ones survived can be read back."""
        path = audit.log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(
            json.dumps({"event": "intent", "id": str(i), "pad": "x" * 80}) + "\n"
            for i in range(n)), encoding="utf-8")
        return path

    def ids(self) -> list[int]:
        return [int(json.loads(x)["id"])
                for x in audit.log_path().read_text().splitlines() if x.strip()]

    def test_a_file_under_the_ceiling_is_left_exactly_as_it_was(self):
        self.small_ceiling()
        path = self.fill(5)
        before = path.read_text()
        audit._trim_if_huge(path)
        self.assertEqual(path.read_text(), before)

    def test_a_file_past_half_the_ceiling_is_still_left_alone(self):
        """It cuts back to half the ceiling so that it runs rarely. Trimming
        anything already past that half would mean trimming on every write
        from then on, reading and rewriting the whole file each time."""
        self.small_ceiling()
        path = self.fill(14)
        size = path.stat().st_size
        self.assertGreater(size, audit.KEEP_BYTES, "premise: past the target")
        self.assertLess(size, audit.MAX_BYTES, "premise: under the ceiling")
        before = path.read_text()
        audit._trim_if_huge(path)
        self.assertEqual(path.read_text(), before)

    def test_it_keeps_the_newest_records_and_drops_the_oldest(self):
        """The direction that matters. Keeping the wrong end would still
        leave a plausible-looking log of the right size."""
        self.small_ceiling()
        path = self.fill(200)
        self.assertGreater(path.stat().st_size, audit.MAX_BYTES)
        audit._trim_if_huge(path)
        kept = self.ids()
        self.assertTrue(kept, "everything was thrown away")
        self.assertEqual(kept[-1], 199, "the newest record did not survive")
        self.assertEqual(kept, sorted(kept), "the order was not preserved")
        self.assertEqual(kept, list(range(200 - len(kept), 200)),
                         "what survived is not the tail of the file")
        self.assertLess(len(kept), 200, "nothing was trimmed at all")

    def test_what_is_left_is_still_one_record_per_line(self):
        self.small_ceiling()
        path = self.fill(200)
        audit._trim_if_huge(path)
        text = path.read_text()
        self.assertTrue(text.endswith("\n"), "no trailing newline to append to")
        self.assertNotIn("\n\n", text, "a blank line would read back as corrupt")
        for line in text.splitlines():
            json.loads(line)

    def test_writing_a_record_is_what_triggers_the_trim(self):
        """Rotation that is never called is rotation that does not exist, and
        the log grows without bound while every test of the trimming itself
        goes on passing."""
        self.small_ceiling()
        path = self.fill(200)
        was = path.stat().st_size
        audit.record_intent("kill", [{"pid": 4242, "cmd": "node vite"}],
                            dry_run=False)
        self.assertLess(path.stat().st_size, was,
                        "the write grew the log and never trimmed it")
        self.assertLessEqual(path.stat().st_size, audit.MAX_BYTES)

    def test_the_record_just_written_survives_the_trim_it_triggers(self):
        """`_write` appends and then trims, so the trim can eat the very
        record that caused it."""
        self.small_ceiling()
        self.fill(200)
        event = audit.record_intent("kill", [{"pid": 4242, "cmd": "node vite"}],
                                    dry_run=False)
        recent = audit.read_recent(limit=5)
        self.assertEqual(recent[-1]["id"], event)
        self.assertEqual(recent[-1]["targets"][0]["pid"], 4242)

    def test_it_stays_under_the_ceiling_after_trimming(self):
        self.small_ceiling()
        path = self.fill(400)
        audit._trim_if_huge(path)
        self.assertLessEqual(path.stat().st_size, audit.MAX_BYTES)

    def test_a_line_count_ceiling_also_stops_it(self):
        """Bounded both ways: many tiny records must not run to a huge count.
        """
        self.small_ceiling(max_bytes=200, keep_bytes=10 ** 9, max_lines=10)
        path = self.fill(100)
        audit._trim_if_huge(path)
        self.assertLessEqual(len(self.ids()), 10)
        self.assertEqual(self.ids()[-1], 99)

    def test_one_record_larger_than_the_whole_budget_is_still_kept(self):
        """Otherwise the log empties itself the first time somebody kills a
        process with a very long command line."""
        self.small_ceiling(max_bytes=100, keep_bytes=10)
        path = audit.log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"event": "intent", "id": "0",
                                    "pad": "x" * 500}) + "\n")
        audit._trim_if_huge(path)
        self.assertEqual(self.ids(), [0])

    def test_it_leaves_no_temporary_file_behind(self):
        self.small_ceiling()
        path = self.fill(200)
        audit._trim_if_huge(path)
        leftovers = [p.name for p in path.parent.iterdir()
                     if p.name != path.name]
        self.assertEqual(leftovers, [])

    def test_a_log_that_cannot_be_rewritten_does_not_stop_a_kill(self):
        """Same rule as `_write`: the record is important and it is not more
        important than ending the process somebody asked to end."""
        self.small_ceiling()
        path = self.fill(200)
        with mock.patch.object(audit.os, "replace",
                               side_effect=OSError("read-only")):
            audit._trim_if_huge(path)          # must not raise

    def test_the_keep_target_is_half_the_ceiling(self):
        """KEEP_BYTES is derived from MAX_BYTES so that trimming cuts the file
        in half. Patching both constants independently left `// 4000` free:
        every behavioural test then used the patched target and never saw the
        real ratio."""
        self.assertEqual(audit.KEEP_BYTES, audit.MAX_BYTES // 2)

    def test_after_a_trim_the_file_is_back_under_the_half(self):
        """Cutting only to just under MAX_BYTES means the next write trims
        again, reading and rewriting the whole file every time. The half is
        what makes rotation rare."""
        self.small_ceiling()
        path = self.fill(400)
        audit._trim_if_huge(path)
        # One record may push a few bytes past KEEP_BYTES because the loop
        # accepts the line that crosses the line, then stops.
        self.assertLessEqual(path.stat().st_size,
                             audit.KEEP_BYTES + 200)

    def test_the_line_ceiling_is_not_one(self):
        """Bounded by count as well as bytes, but the bound has to leave a
        history. Patching MAX_LINES in every other test left `= 1` uncaught."""
        self.small_ceiling(max_bytes=200, keep_bytes=10 ** 9, max_lines=None)
        # Leave MAX_LINES at the module value. Many tiny records then prove
        # the count ceiling is large enough to keep a trail.
        path = self.fill(100)
        audit._trim_if_huge(path)
        self.assertGreater(len(self.ids()), 1,
                           "the line ceiling collapsed the log to one record")
        self.assertEqual(self.ids()[-1], 99)


class WhatTheRecordActuallySays(unittest.TestCase):
    """The record read after something went wrong.

    Every fixture above signals exactly one pid, which makes "names every
    process" and "names the first process" the same assertion, and leaves the
    counts checked by nothing. These use three, because that is the smallest
    number where writing one, writing all and miscounting are three different
    answers.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.dict(os.environ,
                                  {"WORKMAP_STATE_DIR": self.tmp.name})
        patcher.start()
        self.addCleanup(patcher.stop)

    TARGETS = [{"pid": 11, "cmd": "node vite", "label": "vite", "mb": 90},
               {"pid": 22, "cmd": "npm run api", "label": "api", "mb": 50},
               {"pid": 33, "cmd": "python worker.py", "label": "worker",
                "mb": 20}]
    OUTCOMES = [{"pid": 11, "signal": "SIGTERM", "result": "sent"},
                {"pid": 22, "signal": "SIGKILL", "result": "sent"},
                {"pid": 33, "signal": None, "result": "already-gone"}]

    def lines(self) -> list[dict]:
        return [json.loads(x) for x in
                audit.log_path().read_text().splitlines() if x.strip()]

    def test_every_process_it_was_given_is_in_the_record(self):
        audit.record_intent("orphans:api", self.TARGETS, dry_run=False)
        written = self.lines()[0]["targets"]
        self.assertEqual([t["pid"] for t in written], [11, 22, 33])
        self.assertEqual([t["cmd"] for t in written],
                         [t["cmd"] for t in self.TARGETS])

    def test_the_count_is_how_many_there_were(self):
        """A count that disagrees with the list is worse than no count: it is
        the first thing read and the last thing checked."""
        audit.record_intent("orphans:api", self.TARGETS, dry_run=False)
        record = self.lines()[0]
        self.assertEqual(record["count"], 3)
        self.assertEqual(record["count"], len(record["targets"]))

    def test_every_outcome_is_in_the_record(self):
        audit.record_outcome("e1", self.OUTCOMES)
        written = self.lines()[0]["outcomes"]
        self.assertEqual([o["pid"] for o in written], [11, 22, 33])
        self.assertEqual([o["result"] for o in written],
                         ["sent", "sent", "already-gone"])

    def test_the_outcome_count_is_how_many_there_were(self):
        audit.record_outcome("e1", self.OUTCOMES)
        record = self.lines()[0]
        self.assertEqual(record["count"], 3)
        self.assertEqual(record["count"], len(record["outcomes"]))

    def test_a_dry_run_is_written_down_as_a_dry_run(self):
        audit.record_intent("orphans:all", self.TARGETS, dry_run=True)
        self.assertIs(self.lines()[0]["dry_run"], True)

    def test_a_real_kill_is_written_down_as_a_real_kill(self):
        audit.record_intent("orphans:all", self.TARGETS, dry_run=False)
        self.assertIs(self.lines()[0]["dry_run"], False)

    def test_the_reason_is_kept_as_given(self):
        audit.record_intent("orphans:acme-web", self.TARGETS, dry_run=False)
        self.assertEqual(self.lines()[0]["reason"], "orphans:acme-web")

    def test_the_outcome_can_be_found_from_the_intent(self):
        """Two records are only better than one if they can be paired."""
        event = audit.record_intent("orphans:all", self.TARGETS, dry_run=True)
        audit.record_outcome(event, self.OUTCOMES)
        intent, outcome = self.lines()
        self.assertEqual(intent["id"], outcome["id"])
        self.assertTrue(event)

    def test_the_timestamp_is_the_time_it_happened(self):
        """Read months after the fact by someone working out what ran when.
        Hours and minutes the wrong way round is a record that looks fine and
        points at the wrong part of the day."""
        import time
        # `audit.time` is the time module itself, so patching its strftime
        # replaces the one this lambda would otherwise call.
        real = time.strftime
        fixed = time.struct_time((2026, 7, 27, 13, 45, 5, 0, 208, 0))
        with mock.patch.object(audit.time, "strftime",
                               side_effect=lambda fmt: real(fmt, fixed)):
            audit.record_intent("orphans:all", self.TARGETS, dry_run=True)
        self.assertTrue(self.lines()[0]["at"].startswith("2026-07-27T13:45:05"),
                        self.lines()[0]["at"])

    def test_two_kills_in_the_same_millisecond_get_different_ids(self):
        """`workmap log` pairs an intent to its outcome by this id, so two
        records sharing one overwrite each other: the log shows fewer kills
        than happened, and can file one kill's outcome under another kill's
        intent. Twenty in a loop came back as two."""
        ids = [audit.record_intent("orphans:p%d" % i, self.TARGETS,
                                   dry_run=True) for i in range(20)]
        self.assertEqual(len(set(ids)), 20)

    def test_the_id_still_carries_the_process_that_wrote_it(self):
        event = audit.record_intent("orphans:all", self.TARGETS, dry_run=True)
        self.assertIn(str(os.getpid()), event)

    def test_asking_for_no_records_gets_none_rather_than_all_of_them(self):
        """`lines[-0:]` is the whole file, not none of it, so this needs a
        guard. `workmap log 0` has one of its own, and with that one standing
        this cannot be shown to matter, so it is checked here on its own."""
        for i in range(3):
            audit.record_intent("orphans:p%d" % i, self.TARGETS, dry_run=True)
        self.assertEqual(audit.read_recent(0), [])
        self.assertEqual(audit.read_recent(-1), [])
        self.assertEqual(len(audit.read_recent(2)), 2)

    def test_the_first_kill_on_a_machine_is_still_recorded(self):
        """The state directory does not exist until something writes to it,
        so a first run that cannot create it logs nothing at all, and the one
        kill nobody has a record of is the first one."""
        fresh = Path(self.tmp.name) / "never" / "existed" / "state"
        with mock.patch.dict(os.environ, {"WORKMAP_STATE_DIR": str(fresh)}):
            audit.record_intent("orphans:all", self.TARGETS, dry_run=True)
            self.assertTrue(audit.log_path().exists(),
                            "the first kill on a new machine went unrecorded")
            self.assertEqual(len(audit.read_recent(10)), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
