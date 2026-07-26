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
                proj("seorak", sessions=[sess(pids=[2])])]
        got = scan.background_sessions("", projects=desk)
        self.assertEqual([s.pids for _, s in got], [[1]])

    def test_windows_are_never_treated_as_leftovers(self):
        desk = [proj("a", sessions=[sess("window", wid=1, pids=[99])])]
        self.assertEqual(scan.background_sessions(projects=desk), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
