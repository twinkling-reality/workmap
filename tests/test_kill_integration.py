#!/usr/bin/env python3
"""The kill path against real processes.

Every other test in this suite stubs os.kill, so none of them prove that
workmap can actually end a process, or that its guards hold when the pids are
real. These spawn their own children and signal those, and nothing else.

Two rules keep this safe to run anywhere, including CI:
  - every target is a child this module started, tracked in a registry
  - the registry is asserted against before any signal is sent
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
import unittest
from unittest import mock

import _helpers  # noqa: F401  (path setup, state redirect)

from workmap import actions, procs
from workmap.model import Session


def sleeper(seconds: int = 60) -> subprocess.Popen:
    """A child that does nothing, slowly, and ignores nothing."""
    return subprocess.Popen(
        [sys.executable, "-c", f"import time; time.sleep({seconds})"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


def stubborn(seconds: int = 60) -> subprocess.Popen:
    """A child that ignores SIGTERM, so only SIGKILL ends it."""
    code = (
        "import signal, time\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        f"time.sleep({seconds})\n"
    )
    return subprocess.Popen(
        [sys.executable, "-c", code],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


def gone(proc: subprocess.Popen, timeout: float = 5.0) -> bool:
    """Did this child actually die?

    Asks through Popen.wait, which reaps it. procs.pid_alive() cannot answer
    this here: a killed child that its parent has not reaped is a zombie, and
    os.kill(pid, 0) succeeds on a zombie. That is the right answer for
    workmap, which never parents the processes it signals and so never sees
    one, but it makes this test the wrong place to use it.
    """
    try:
        proc.wait(timeout=timeout)
        return True
    except subprocess.TimeoutExpired:
        return False


class RealProcessesBase(unittest.TestCase):
    def setUp(self):
        self.spawned: list[subprocess.Popen] = []

    def spawn(self, factory=sleeper, **kw) -> subprocess.Popen:
        proc = factory(**kw)
        self.spawned.append(proc)
        self.addCleanup(self.reap, proc)
        return proc

    def reap(self, proc: subprocess.Popen) -> None:
        if proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass

    def settled_start(self, proc: subprocess.Popen) -> str:
        """This child's start time, once ps agrees on what it is.

        A just-forked child is briefly reported by ps under its parent's
        command line, before execve lands. Nothing in workmap ever reads a
        process that young, but a test that spawns its own targets does.
        """
        deadline = time.time() + 5
        while time.time() < deadline:
            starts = procs.current_starts([proc.pid])
            if proc.pid in starts:
                return starts[proc.pid]
            time.sleep(0.05)
        self.fail("ps never reported our own child")

    def assert_ours(self, pids: list[int]) -> None:
        mine = {p.pid for p in self.spawned}
        stray = set(pids) - mine
        self.assertEqual(stray, set(),
                         f"test would signal something it did not spawn: {stray}")


class ItActuallyKills(RealProcessesBase):
    def test_sigterm_ends_a_cooperative_process(self):
        proc = self.spawn()
        self.assert_ours([proc.pid])
        n = procs.kill_pids([proc.pid])
        self.assertEqual(n, 1)
        self.assertTrue(gone(proc), "process survived SIGTERM")

    def test_sigkill_ends_one_that_ignores_sigterm(self):
        """The escalation exists for exactly this, and was never tested."""
        proc = self.spawn(stubborn)
        self.assert_ours([proc.pid])
        outcomes: list[dict] = []
        procs.kill_pids([proc.pid], outcomes=outcomes)
        self.assertTrue(gone(proc), "process survived SIGKILL")
        self.assertIn("SIGKILL", [o["signal"] for o in outcomes])

    def test_a_whole_tree_goes_together(self):
        parent = self.spawn()
        child = self.spawn()
        self.assert_ours([parent.pid, child.pid])
        procs.kill_pids([parent.pid, child.pid])
        self.assertTrue(gone(parent))
        self.assertTrue(gone(child))

    def test_an_already_dead_pid_is_reported_not_raised(self):
        proc = self.spawn()
        proc.kill()
        proc.wait(timeout=5)
        outcomes: list[dict] = []
        procs.kill_pids([proc.pid], outcomes=outcomes)
        self.assertEqual([o["result"] for o in outcomes], ["already-gone"])


class GuardsHoldOnRealPids(RealProcessesBase):
    def test_dry_run_leaves_a_real_process_alive(self):
        proc = self.spawn()
        self.assert_ours([proc.pid])
        procs.kill_pids([proc.pid], dry_run=True)
        time.sleep(0.3)
        self.assertTrue(procs.pid_alive(proc.pid),
                        "dry run killed something")

    def test_a_recycled_pid_is_spared_for_real(self):
        """Record one start time, then ask to kill a pid that started later."""
        proc = self.spawn()
        self.assert_ours([proc.pid])
        stale = {proc.pid: "Wed Jan  1 00:00:01 2020"}  # not when this started
        outcomes: list[dict] = []
        procs.kill_pids([proc.pid], stale, outcomes=outcomes)
        time.sleep(0.3)
        self.assertTrue(procs.pid_alive(proc.pid),
                        "the recycling guard did not hold against a real pid")
        self.assertEqual([o["result"] for o in outcomes], ["skipped-recycled"])

    def test_the_same_process_is_killed(self):
        """The other half: the guard must not block a legitimate kill."""
        proc = self.spawn()
        self.assert_ours([proc.pid])
        live = self.settled_start(proc)
        outcomes: list[dict] = []
        procs.kill_pids([proc.pid], {proc.pid: live}, outcomes=outcomes)
        self.assertTrue(gone(proc), f"survived; outcomes={outcomes}")

    def test_a_process_that_rewrites_its_argv_is_still_killable(self):
        """Identity is the start time precisely so this works.

        Comparing command lines instead made any process that changes its own
        argv look recycled, and therefore permanently un-killable.
        """
        proc = self.spawn()
        self.assert_ours([proc.pid])
        start = self.settled_start(proc)
        # Same pid, same start time, completely different command line.
        procs.kill_pids([proc.pid], {proc.pid: start})
        self.assertTrue(gone(proc))

    def test_workmap_never_signals_itself(self):
        """Checked without handing a live pid we did not spawn to the real
        signalling path.

        This used to call kill_pids([getpid(), getppid(), 1, 0]) with os.kill
        unpatched. os.getppid() is whatever started the test runner: your
        shell, make, an IDE. The only thing standing between that and a
        SIGTERM was killable_pids, which is the function under test, and a
        test cannot be its own guard. When it regressed, the way you found out
        was your terminal dying.
        """
        protected = [os.getpid(), os.getppid(), 1, 0]
        self.assertEqual(procs.killable_pids(protected), [],
                         "workmap would have signalled its own tree")

        # And end to end, with the signal itself recorded rather than sent.
        with mock.patch.object(procs.os, "kill") as signalled:
            procs.kill_pids(protected)
        signalled.assert_not_called()

        before = os.getpid()
        self.assertTrue(procs.pid_alive(before), "workmap killed itself")


class AuditRecordsRealKills(RealProcessesBase):
    def test_the_log_matches_what_actually_happened(self):
        proc = self.spawn()
        self.assert_ours([proc.pid])
        session = Session(kind="bg", label="test-sleeper", mb=1,
                          pids=[proc.pid],
                          cmds={proc.pid: "python -c time.sleep"},
                          starts={proc.pid: self.settled_start(proc)})
        result = actions.kill_sessions([session], reason="integration-test")
        self.assertTrue(gone(proc), f"survived; outcomes={result['outcomes']}")
        sent = [o for o in result["outcomes"] if o["result"] == "sent"]
        self.assertEqual({o["pid"] for o in sent}, {proc.pid},
                         "the return value must name every pid signalled")
        self.assertEqual(result["pids"], 1)

        # Read it back off disk. The name of this test says "the log", and it
        # only ever asserted on the in-memory list kill_pids had just filled
        # in: record_outcome could have written an empty array and this stayed
        # green.
        from workmap import audit
        records = audit.read_recent(50)
        outcome = [r for r in records
                   if r.get("event") == "outcome" and r["id"] == result["event_id"]]
        self.assertEqual(len(outcome), 1, "no outcome record was written")
        on_disk = {o["pid"] for o in outcome[0]["outcomes"]
                   if o["result"] == "sent"}
        self.assertEqual(on_disk, {proc.pid})
        intent = [r for r in records
                  if r.get("event") == "intent" and r["id"] == result["event_id"]]
        self.assertEqual(len(intent), 1, "no intent record was written")
        self.assertEqual({t["pid"] for t in intent[0]["targets"]}, {proc.pid})


if __name__ == "__main__":
    unittest.main(verbosity=2)
