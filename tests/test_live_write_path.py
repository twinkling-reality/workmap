#!/usr/bin/env python3
"""The three driver calls that change a window, against a real Terminal.

`close_windows`, `set_window_titles` and `place_windows` are the only things
in workmap that can alter a window you are working in, and they were the part
of the driver never run against Terminal at all. Every other test hands
`_osascript` a canned string, which checks the script workmap builds and not
what Terminal does when it receives it. A script can be well formed, escape
every name correctly, and still address the wrong window.

Skipped unless you set `WORKMAP_LIVE_WRITE=1`, because running it opens and
closes a Terminal window and brings Terminal to the front.

It never acts on a window it did not create. Every window id that exists when
the test starts is recorded first and treated as untouchable: `only_mine`
raises rather than let a pre-existing id reach the driver, and the run ends by
checking that each of those windows still exists with the bounds it began
with. That check is the point of the file. It is the one property no stub can
tell you, because a stub answers for the window you asked about whether or not
the real call would have.

Run it when you are not in the middle of something, and without the audit
guard on PATH, since `_osascript` resolves `osascript` through PATH and the
guard refuses every verb this file is here to exercise:

    cd tests && WORKMAP_LIVE_WRITE=1 python3 -m unittest test_live_write_path -v

If your Terminal is set to prompt before closing a window, `close_windows`
reports 0 closed and leaves the window wearing a sheet. That is the documented
behaviour rather than a failure of the test, and the cleanup says so.
"""
from __future__ import annotations

import os
import subprocess
import sys
import unittest

import _helpers  # noqa: F401  (redirects state dir before workmap imports)

from workmap.drivers import apple_terminal as terminal

LIVE = os.environ.get("WORKMAP_LIVE_WRITE") and sys.platform == "darwin"

# A window Terminal will not answer for is skipped rather than guessed at.
# Two on the machine this was written against raise on every property they
# have, including `id`, so enumeration cannot assume a window has one.
#
# Having a tab is the test for open, the same one the driver uses, and the
# reason is measured: a closed window stays in `windows` answering `exists`
# true, `visible` false and no tabs, until Terminal gets round to reaping it.
# Counting those as open put each test's own closed window into the next
# test's untouchable set, and the reaping that followed then read as the
# driver closing a window it was never given.
_IDS = '''
tell application "Terminal"
  set out to ""
  repeat with w in windows
    try
      if (count of tabs of w) > 0 then set out to out & (id of w) & linefeed
    end try
  end repeat
  return out
end tell
'''


def osa(script: str, timeout: float = 20.0) -> str:
    """Straight to osascript, deliberately not through the driver.

    The test needs to know what is open without asking the code it is
    testing. Routing this through `list_terminal_tabs` would make the safety
    check agree with the driver by construction, which is the one thing it
    must not do.
    """
    return subprocess.run(["osascript"], input=script, text=True,
                          capture_output=True, timeout=timeout).stdout


def window_ids() -> set[int]:
    out = osa(_IDS)
    ids = set()
    for line in out.splitlines():
        line = line.strip()
        if line.isdigit():
            ids.add(int(line))
    return ids


def bounds_of(wid: int) -> str:
    return osa(f'tell application "Terminal" to return bounds of window id {wid}').strip()


class Trespass(AssertionError):
    """Raised instead of letting a pre-existing window reach the driver."""


def only_mine(ids, foreign):
    """The guard, on its own so it can be tested without a Terminal.

    Everything below routes through this. It is the piece that decides
    whether somebody's live session is safe, so it is the piece that must
    not be trusted on inspection: it is checked on every run of the suite,
    by the tests underneath, while the calls that use it are skipped.
    """
    trespass = sorted(set(ids) & set(foreign))
    if trespass:
        raise Trespass(
            "refusing to call the driver on windows this test did not "
            "create: %r" % (trespass,))
    return list(ids)


class TheGuardThatProtectsWindowsYouAreUsing(unittest.TestCase):
    """Not skipped, and deliberately so.

    The rest of this file only runs when you ask for it, which would leave
    the one thing standing between it and somebody's work checked by nothing
    but reading it.
    """

    def test_a_window_it_did_not_create_never_reaches_the_driver(self):
        with self.assertRaises(Trespass):
            only_mine([11], foreign={11, 12})

    def test_it_refuses_the_whole_batch_for_one_trespasser(self):
        """Partial obedience is the more dangerous answer: it would act on
        some windows and report nothing wrong."""
        with self.assertRaises(Trespass):
            only_mine([99, 11], foreign={11})

    def test_a_window_it_created_passes_through_unchanged(self):
        self.assertEqual(only_mine([99], foreign={11, 12}), [99])

    def test_an_empty_desk_is_not_a_reason_to_refuse(self):
        self.assertEqual(only_mine([99], foreign=set()), [99])

    def test_it_names_what_it_refused(self):
        with self.assertRaises(Trespass) as caught:
            only_mine([11, 12], foreign={11, 12})
        self.assertIn("11", str(caught.exception))
        self.assertIn("12", str(caught.exception))


@unittest.skipUnless(LIVE, "set WORKMAP_LIVE_WRITE=1 on macOS to move real windows")
class TheWritePathAgainstRealTerminal(unittest.TestCase):
    """One window, created here, written to here, closed here."""

    def setUp(self):
        self.foreign = window_ids()

        after = self._open_one()
        new = after - self.foreign
        self.assertEqual(
            len(new), 1,
            "expected exactly one new window, got %r. Refusing to touch "
            "anything: a window opened or closed while this was starting, "
            "and the test can no longer tell which one is its own." % (new,))
        self.mine = new.pop()
        self.addCleanup(self._close_mine)
        # After the window exists, not before. Opening one brings Terminal to
        # the front and puts the menu bar back, and a zoomed window then
        # moves down by its height: measured, a window that read
        # `0, 0, 3440, 1440` read `0, 36, 3440, 1440` a moment later without
        # the driver being called at all. This file is about what the driver
        # does, so the baseline is the desk as the driver finds it.
        self.before = {wid: bounds_of(wid) for wid in self.foreign}

    def _open_one(self) -> set[int]:
        osa('tell application "Terminal" to do script ""')
        osa('delay 0.6')
        return window_ids()

    def _close_mine(self):
        """Take the window away whatever happened above."""
        self.only_mine([self.mine])
        osa(f'tell application "Terminal" to try\nclose (first window whose '
            f'id is {self.mine})\nend try')
        if self.mine in window_ids():
            sys.stderr.write(
                "\nworkmap: window %d is still open. Terminal is likely set to "
                "prompt before closing; dismiss the sheet.\n" % self.mine)

    def only_mine(self, ids):
        """The guard. Nothing reaches the driver without passing through it."""
        return only_mine(ids, self.foreign)

    def assert_foreign_untouched(self):
        still = window_ids()
        gone = self.foreign - still
        self.assertFalse(gone, "the driver closed windows it was not given: %r"
                               % (gone,))
        for wid in sorted(self.foreign):
            self.assertEqual(bounds_of(wid), self.before[wid],
                             "window %d moved and was never named" % wid)

    # -- the three calls -------------------------------------------------

    def test_set_window_titles_names_the_window_it_was_given(self):
        marker = "workmap live write test"
        terminal.set_window_titles(dict.fromkeys(self.only_mine([self.mine]),
                                                 marker))
        got = osa('tell application "Terminal" to return custom title of '
                  f'tab 1 of window id {self.mine}').strip()
        self.assertEqual(got, marker)
        self.assert_foreign_untouched()

    def test_place_windows_moves_the_window_it_was_given(self):
        left, top, right, bottom = terminal.desktop_bounds()
        x1, y1 = left + 80, top + 80
        want = (x1, y1, min(x1 + 600, right), min(y1 + 400, bottom))
        started_at = bounds_of(self.mine)

        self.only_mine([self.mine])
        terminal.place_windows([(self.mine, want)])
        osa('delay 0.4')

        got = [int(n) for n in bounds_of(self.mine).replace(",", " ").split()]
        self.assertEqual(len(got), 4, "Terminal answered %r" % got)
        self.assertNotEqual(bounds_of(self.mine), started_at,
                            "the window never moved")
        # Terminal snaps a window to whole character cells, so the size it
        # settles on is near the rectangle asked for rather than equal to it.
        # The origin is what `organize` depends on and it is not snapped.
        self.assertAlmostEqual(got[0], want[0], delta=30)
        self.assertAlmostEqual(got[1], want[1], delta=30)
        self.assert_foreign_untouched()

    def test_close_windows_closes_the_window_it_was_given(self):
        closed = terminal.close_windows(self.only_mine([self.mine]))
        self.assertEqual(closed, 1, "close_windows did not report the close")
        self.assertNotIn(self.mine, window_ids())
        self.assert_foreign_untouched()

    def test_closing_an_id_that_is_already_gone_reports_nothing_closed(self):
        """The survivor count is the honest one: it asks what is left.

        Hermetic tests pin this against a canned answer. Terminal keeps
        answering for a window after it closes, with no tabs rather than an
        error, and that behaviour is what the count rests on.
        """
        self.assertEqual(terminal.close_windows(self.only_mine([self.mine])), 1)
        self.assertEqual(terminal.close_windows(self.only_mine([self.mine])), 0)
        self.assert_foreign_untouched()


if __name__ == "__main__":
    unittest.main(verbosity=2)
