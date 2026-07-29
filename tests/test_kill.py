#!/usr/bin/env python3
"""The kill path: who gets signalled, and on whose authority.

This is the only part of workmap that can do irreversible damage, so it gets
the most tests. No real process is ever signalled here.
"""
from __future__ import annotations

import os
import unittest
from unittest import mock

from _helpers import proj, sess

from workmap import actions, procs, scan


class KillSafety(unittest.TestCase):
    def test_never_signals_self_or_ancestors(self):
        self.assertEqual(
            procs.killable_pids([0, 1, os.getpid(), os.getppid()]), [])

    def test_dedupes_and_keeps_order(self):
        self.assertEqual(procs.killable_pids([42, 7, 42, 7, 9]), [42, 7, 9])

    def test_sigkill_skips_pids_that_already_exited(self):
        """The old code SIGKILLed every pid unconditionally after the grace
        period — fatal if a pid had exited and been recycled by the OS."""
        sent = []
        alive = {101: True, 102: False}  # 102 goes quietly on SIGTERM

        def fake_kill(pid, sig):
            sent.append((pid, sig))
            if sig == 0 and not alive.get(pid, False):
                raise ProcessLookupError

        with mock.patch.object(procs.os, "kill", side_effect=fake_kill), \
             mock.patch.object(procs.time, "sleep"):
            procs.kill_pids([101, 102])

        killed = {pid for pid, sig in sent if sig == procs.signal.SIGKILL}
        self.assertIn(101, killed)      # still alive -> escalate
        self.assertNotIn(102, killed)   # already gone -> hands off

    def test_returns_early_when_everything_exits_gracefully(self):
        sent = []

        def fake_kill(pid, sig):
            sent.append((pid, sig))
            if sig == 0:
                raise ProcessLookupError

        with mock.patch.object(procs.os, "kill", side_effect=fake_kill), \
             mock.patch.object(procs.time, "sleep"):
            n = procs.kill_pids([555, 556])

        self.assertEqual(n, 2)
        self.assertEqual([s for _, s in sent if s == procs.signal.SIGKILL], [])

    def test_permission_denied_is_not_fatal(self):
        with mock.patch.object(procs.os, "kill", side_effect=PermissionError), \
             mock.patch.object(procs.time, "sleep"):
            procs.kill_pids([4242])  # must not raise


class KillTargeting(unittest.TestCase):
    """kill_sessions acts on what it was handed — never on a fresh scan."""

    def test_kills_exactly_the_given_sessions(self):
        given = [sess(pids=[11, 12], mb=50), sess(pids=[13], mb=20)]
        with mock.patch.object(actions, "kill_pids", return_value=3) as kp, \
             mock.patch.object(actions, "build_projects",
                               side_effect=AssertionError("must not re-scan")):
            result = actions.kill_sessions(given)
        kp.assert_called_once()
        self.assertEqual(kp.call_args.args[0], [11, 12, 13])
        self.assertEqual(kp.call_args.args[1], {})
        self.assertEqual(result["sessions"], 2)
        self.assertEqual(result["mb"], 70)

    def test_background_sessions_uses_the_supplied_scan(self):
        desk = [proj("a", sessions=[sess(pids=[1]), sess("window", wid=9)]),
                proj("b", sessions=[sess(pids=[2])])]
        with mock.patch.object(scan, "build_projects",
                               side_effect=AssertionError("must not re-scan")):
            everything = scan.background_sessions(projects=desk)
            just_a = scan.background_sessions("a", projects=desk)
        self.assertEqual([n for n, _ in everything], ["a", "b"])
        self.assertEqual(len(just_a), 1)

    def test_unsorted_bucket_is_addressable_by_its_empty_name(self):
        """Regression: `""` used to fall through the filter and mean "every
        project", so quitting leftovers on the nameless bucket killed the lot."""
        desk = [proj("", sessions=[sess(pids=[1])]),
                proj("acme-web", sessions=[sess(pids=[2])])]
        got = scan.background_sessions("", projects=desk)
        self.assertEqual([s.pids for _, s in got], [[1]])

    def test_windows_are_never_treated_as_leftovers(self):
        desk = [proj("a", sessions=[sess("window", wid=1, pids=[99])])]
        self.assertEqual(scan.background_sessions(projects=desk), [])


class TheLastNetBeforeASignal(unittest.TestCase):
    """`still_the_same` and the filtering around it.

    This is the only thing between a scan that has been on screen for hours
    and a signal sent to whatever now holds those pid numbers, so each of
    these is about the guard failing open rather than the tool failing to do
    its job.
    """

    def test_a_pid_with_no_recorded_start_is_spared(self):
        """The scanner records a start time only for pids `ps` listed, so a
        pid it could not read arrives with nothing to compare against. Keeping
        it let the one case the guard exists for walk straight through it."""
        kept = procs.still_the_same([5], {9: "Sun Jul 26 09:00:00 2026"},
                                    {5: "Sun Jul 26 11:00:00 2026"})
        self.assertEqual(kept, [], "signalled a pid it never identified")

    def test_it_is_spared_whether_or_not_ps_can_still_see_it(self):
        """The two ways a pid arrives unidentified are separate branches. A
        pid `ps` still lists is dropped by the comparison anyway; a pid it no
        longer lists reaches the "has exited, keeping it costs nothing" rule
        and would be signalled by it. Only the second needs the guard, so
        only the second proves the guard is there."""
        self.assertEqual(procs.still_the_same([5, 6], {6: "t"}, {6: "t"}), [6])

    def test_a_pid_whose_start_matches_is_still_signalled(self):
        """The other half: this must not become a guard that spares
        everything, which would be a tool that quietly does nothing."""
        when = "Sun Jul 26 09:00:00 2026"
        self.assertEqual(procs.still_the_same([5], {5: when}, {5: when}), [5])

    def test_a_pid_that_has_since_restarted_is_spared(self):
        self.assertEqual(
            procs.still_the_same([5], {5: "Sun Jul 26 09:00:00 2026"},
                                 {5: "Sun Jul 26 11:00:00 2026"}), [])

    def test_asking_for_no_identity_check_still_signals(self):
        """`expected` empty means the caller never recorded identities, which
        is a different thing from recording none for a particular pid."""
        self.assertEqual(procs.still_the_same([5, 6], {}), [5, 6])

    def test_the_log_says_it_was_never_recorded_not_that_it_was_reused(self):
        """"pid was reused" is a fact about the machine. Reporting it for a
        pid workmap simply never wrote down is the audit log inventing one."""
        outcomes: list = []
        with mock.patch.object(procs, "current_starts",
                               return_value={5: "now", 9: "then"}), \
             mock.patch.object(procs.os, "kill"), \
             mock.patch.object(procs.time, "sleep"):
            procs.kill_pids([5], {9: "then"}, dry_run=True, outcomes=outcomes)
        self.assertEqual([o["result"] for o in outcomes],
                         ["skipped-unrecorded"])

    def test_pid_zero_is_never_asked_about(self):
        """os.kill(0, sig) signals every process in the caller's own process
        group, so a zero reaching this list is not a harmless no-op.
        killable_pids drops it, but it should never travel that far: it would
        be written to the audit log as a process workmap considered and
        protected, and there was no such process."""
        def fake_kill(pid, sig):
            if sig == 0:
                raise ProcessLookupError

        outcomes: list = []
        with mock.patch.object(procs.os, "kill", side_effect=fake_kill), \
             mock.patch.object(procs.time, "sleep"):
            procs.kill_pids([0, 4242], outcomes=outcomes)
        self.assertNotIn(0, [o["pid"] for o in outcomes],
                         "pid 0 reached the kill list")
        self.assertIn(4242, [o["pid"] for o in outcomes])

    def test_a_process_we_may_not_signal_is_not_treated_as_gone(self):
        """EPERM means it is there and belongs to somebody else. Reading it
        as gone ends the grace period early and skips the SIGKILL that the
        whole wait exists to set up."""
        with mock.patch.object(procs.os, "kill", side_effect=PermissionError):
            self.assertTrue(procs.pid_alive(4242))

    def test_a_process_that_has_exited_is_treated_as_gone(self):
        with mock.patch.object(procs.os, "kill",
                               side_effect=ProcessLookupError):
            self.assertFalse(procs.pid_alive(4242))


class WhatTheMemoryFiguresMean(unittest.TestCase):
    def test_free_memory_is_reported_in_megabytes(self):
        """vm_stat counts pages. Two divisions turn them into megabytes and
        dropping one reports a machine with a thousand times the memory it
        has, in the figure the desk puts at the top of the screen."""
        def fake_run(argv, **kw):
            if argv[0] == "vm_stat":
                return ("Mach Virtual Memory Statistics: "
                        "(page size of 4096 bytes)\n"
                        "Pages free:                          262144.\n")
            return "total = 2048.00M  used = 512.00M  free = 1536.00M\n"

        with mock.patch.object(procs, "run", side_effect=fake_run):
            summary = procs.mem_summary()
        self.assertEqual(summary["free_mb"], 1024)
        self.assertEqual(summary["swap_mb"], "512.00")

    def test_a_page_size_that_is_not_four_kilobytes_is_honoured(self):
        def fake_run(argv, **kw):
            if argv[0] == "vm_stat":
                return ("Mach Virtual Memory Statistics: "
                        "(page size of 16384 bytes)\n"
                        "Pages free:                          65536.\n")
            return "used = 0.00M"

        with mock.patch.object(procs, "run", side_effect=fake_run):
            self.assertEqual(procs.mem_summary()["free_mb"], 1024)


if __name__ == "__main__":
    unittest.main(verbosity=2)
