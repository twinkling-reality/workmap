#!/usr/bin/env python3
"""The desk stays up.

Every refresh shells out to ps, lsof, top and AppleScript, and the TUI is
something you leave open all day. Before this, one bad line from any of them
ended the session with a traceback.
"""
from __future__ import annotations

import io
import subprocess
import sys
import unittest
from unittest import mock

from _helpers import proj, sess

from workmap.tui import app as tui
from workmap.tui import text as T
from workmap.tui.text import strip_ansi


FAKE_TERMIOS = [0, 0, 0, 0, 0, 0, []]  # shape of termios.tcgetattr


def desk():
    d = tui.Desk.__new__(tui.Desk)
    d.projects = [proj("seorak", "Basic", [sess("bg", "vite", 90, pids=[7])])]
    d.mem = {"free_mb": 67, "swap_mb": "100"}
    d.tracked, d.bg_all = 90, 1
    d.profiles = ["Basic"]
    d.cursor, d.scroll, d.color_cursor = 0, 0, 0
    d.expanded, d.mode = set(), "list"
    d.message, d.pending, d.blocked, d.advice = "", None, "", ""
    d._armed_sessions = []
    return d


def painted(d, cols=80, rows=24):
    buf = io.StringIO()
    with mock.patch.object(tui, "term_size", return_value=(cols, rows)), \
         mock.patch.object(sys, "stdout", buf):
        d.draw()
    return T.strip_ansi(buf.getvalue())


class DrawAlwaysPaints(unittest.TestCase):
    def test_a_render_failure_shows_the_error_instead_of_a_blank_desk(self):
        d = desk()
        with mock.patch.object(tui.Desk, "_compose",
                               side_effect=ValueError("bad width")):
            out = painted(d)
        self.assertIn("workmap hit an error", out)
        self.assertIn("bad width", out)
        self.assertIn("q", out, "the way out must still be on screen")

    def test_the_error_screen_uses_no_layout_helpers(self):
        """It is the fallback for layout being broken, so it cannot need it."""
        d = desk()
        with mock.patch.object(tui, "inner_width",
                               side_effect=ZeroDivisionError("nope")), \
             mock.patch.object(tui.Desk, "_compose",
                               side_effect=ZeroDivisionError("nope")):
            out = painted(d)
        self.assertIn("workmap hit an error", out)

    def test_a_normal_frame_is_unaffected(self):
        self.assertIn("seorak", painted(desk()))


class GuardKeepsTheLoopAlive(unittest.TestCase):
    def test_a_failing_action_becomes_a_message(self):
        d = desk()
        result = d._guard(lambda: (_ for _ in ()).throw(OSError("lsof died")),
                          default="fallback")
        self.assertEqual(result, "fallback")
        self.assertIn("lsof died", d.message)

    def test_a_failing_action_disarms_any_pending_kill(self):
        """Never leave a confirm armed against a scan that failed to finish."""
        d = desk()
        d.pending = "kill_bg_all"
        d._armed_sessions = [sess("bg", "vite", 90, pids=[7])]
        d._guard(lambda: (_ for _ in ()).throw(RuntimeError("scan blew up")))
        self.assertIsNone(d.pending)
        self.assertEqual(d._armed_sessions, [])

    def test_quitting_is_never_swallowed(self):
        d = desk()
        for exc in (KeyboardInterrupt, SystemExit):
            with self.assertRaises(exc):
                d._guard(lambda: (_ for _ in ()).throw(exc()))

    def test_a_scan_that_throws_does_not_end_the_session(self):
        d = desk()
        with mock.patch.object(d, "refresh_data",
                               side_effect=OSError("ps unavailable")):
            still_running = d._guard(d.refresh_data, default=True)
        self.assertTrue(still_running)
        self.assertIn("ps unavailable", d.message)


class RunLoopExits(unittest.TestCase):
    def test_unreadable_input_ends_the_session_rather_than_spinning(self):
        d = desk()
        d._fd = 0
        d._old = None
        with mock.patch.object(tui.termios, "tcgetattr", return_value=FAKE_TERMIOS), \
             mock.patch.object(tui.termios, "tcsetattr"), \
             mock.patch.object(tui.tty, "setcbreak"), \
             mock.patch.object(d, "refresh_data"), \
             mock.patch.object(d, "draw"), \
             mock.patch.object(d, "_read_key", side_effect=OSError("fd gone")), \
             mock.patch.object(sys, "stdout", io.StringIO()):
            d.run()  # must return, not loop forever

    def test_ctrl_c_leaves_cleanly(self):
        d = desk()
        d._fd = 0
        d._old = None
        with mock.patch.object(tui.termios, "tcgetattr", return_value=FAKE_TERMIOS), \
             mock.patch.object(tui.termios, "tcsetattr") as restore, \
             mock.patch.object(tui.tty, "setcbreak"), \
             mock.patch.object(d, "refresh_data"), \
             mock.patch.object(d, "draw"), \
             mock.patch.object(d, "_read_key", side_effect=KeyboardInterrupt), \
             mock.patch.object(sys, "stdout", io.StringIO()):
            d.run()
        restore.assert_called_once()




class OnlyNamesWhatItShips(unittest.TestCase):
    """Instructions on screen must name commands the user actually has.

    The empty desk used to say "Start one with `work <name>`". `work` was a
    zsh function in the author's ~/.zshrc that shelled out to another unshipped
    tool — so the first screen a new user saw told them to run something that
    did not exist for them and could not be installed.
    """

    # Anything the UI tells you to type has to be one of these.
    SHIPPED = ("workmap",)

    def empty_desk_text(self):
        d = desk()
        d.projects, d.cursor = [], -1
        return T.strip_ansi(painted(d))

    def test_the_empty_desk_does_not_name_an_unshipped_command(self):
        text = self.empty_desk_text()
        for absent in ("work <name>", "devstack", "dev init"):
            self.assertNotIn(absent, text)

    def test_the_empty_desk_still_says_how_to_get_going(self):
        text = self.empty_desk_text()
        self.assertIn("Terminal window", text)
        self.assertIn("r", text, "the refresh key must be on screen")

    def test_no_screen_tells_the_user_to_run_a_tool_we_do_not_ship(self):
        """Sweep every reachable state, not just the empty one."""
        import io
        from workmap.tui import app as tui_app
        seen = []
        for cursor in (-1, 0):
            for mode in ("list", "color"):
                for pending in (None, "kill_bg_all"):
                    d = desk()
                    d.cursor, d.mode, d.pending = cursor, mode, pending
                    d.message = "Quit 1 leftover on other, holding about 90M?" if pending else ""
                    seen.append(T.strip_ansi(painted(d)))
                    d.projects, d.cursor = [], -1
                    seen.append(T.strip_ansi(painted(d)))
        for text in seen:
            self.assertNotIn("work <name>", text)
            self.assertNotIn("devstack", text)


class TheHeaderSaysTheSameThingAtEveryWidth(unittest.TestCase):
    """The wide header was rewritten to drop "tracked" and "free"; the narrow
    one was not, so under 46 columns it still said both, long after the
    reasons for removing them were written down next door."""

    def head(self, cols, **state):
        from _helpers import proj, sess
        d = tui.Desk.__new__(tui.Desk)
        d.projects = [proj("a", sessions=[sess("bg", "vite", 120, pids=[1])])]
        d.mem = {"free_mb": 214, "swap_mb": "6704.5"}
        d.tracked, d.bg_all = 900, 1
        d.profiles, d.expanded = [], set()
        d.cursor, d.scroll, d.color_cursor = 0, 0, 0
        d.mode, d.message, d.pending = "list", "", None
        d.blocked, d.blocked_fix, d.advice = "", "", ""
        d._armed_sessions = []
        for k, v in state.items():
            setattr(d, k, v)
        return strip_ansi(d._header_lines(cols)[0])

    def test_neither_width_says_tracked_or_free(self):
        for cols in (40, 44, 46, 60, 80, 200):
            with self.subTest(cols=cols):
                head = self.head(cols)
                self.assertNotIn("tracked", head)
                self.assertNotIn("free", head)

    def test_both_widths_say_what_is_held_and_what_is_orphaned(self):
        for cols in (40, 44, 46, 60, 80, 200):
            with self.subTest(cols=cols):
                head = self.head(cols)
                self.assertIn("in use", head)
                self.assertIn("orphaned", head)

    def test_neither_width_claims_a_figure_it_could_not_read(self):
        """An unreadable Terminal has no orphan count, and "nothing orphaned"
        on the same screen as "Can't read Terminal" is a contradiction."""
        for cols in (40, 80):
            with self.subTest(cols=cols):
                head = self.head(cols, blocked="Terminal isn't responding",
                                 projects=[], tracked=0)
                self.assertNotIn("orphaned", head)


class AFailureSaysWhatToDoAboutThatFailure(unittest.TestCase):
    """The Automation instructions were printed for every Terminal failure,
    including the four that are not a permission problem."""

    def test_only_the_permission_failure_sends_you_to_automation(self):
        from workmap.drivers import apple_terminal as driver
        cases = {
            "execution error: Not allowed to send Apple events (-1743)": True,
            "execution error: Application isn't running (-600)": False,
            "execution error: something else entirely (-1)": False,
        }
        for err, expects_automation in cases.items():
            with self.subTest(err=err):
                exc = subprocess.CalledProcessError(1, "osascript", stderr=err)
                with mock.patch.object(driver.subprocess, "check_output",
                                       side_effect=exc):
                    driver._osascript("return 1")
                status = driver.terminal_status()
                self.assertFalse(status["ok"])
                self.assertEqual("Automation" in status["fix"],
                                 expects_automation, status)

    def tearDown(self):
        from workmap.drivers import apple_terminal as driver
        driver._note_terminal(True)


class AFailureIsNotOverwrittenByALaterSuccess(unittest.TestCase):
    """Every driver call writes the same status global.

    list_profiles() is cheaper than the desk query and touches no windows, so
    it can succeed where the desk query failed. Reading the status after it
    erased the one thing the field exists to report, and the desk said
    "Nothing open right now" over a Terminal it could not read.
    """

    def test_the_desk_query_failure_is_the_one_reported(self):
        from _helpers import proj
        d = tui.Desk.__new__(tui.Desk)
        d.projects, d.cursor, d.expanded = [], -1, set()
        d.mode, d.message, d.pending = "list", "", None
        d.blocked, d.blocked_fix, d.advice = "", "", ""
        d._armed_sessions = []
        # The real shape: the desk query fails and writes the global, then
        # list_profiles succeeds and overwrites it. So the answer depends on
        # when the status is read, which is the whole bug.
        overwritten = {"yet": False}

        def profiles():
            overwritten["yet"] = True
            return []

        def status():
            return ({"ok": True, "reason": "", "fix": ""} if overwritten["yet"]
                    else {"ok": False, "reason": "Terminal isn't responding",
                          "fix": ""})

        with mock.patch.object(tui.scan, "build_projects", return_value=[]), \
             mock.patch.object(tui.procs, "mem_summary", return_value={}), \
             mock.patch.object(tui.terminal, "list_profiles", profiles), \
             mock.patch.object(tui.terminal, "unsupported_host", return_value=""), \
             mock.patch.object(tui, "roots_advice", return_value=""), \
             mock.patch.object(tui.terminal, "terminal_status", status):
            d.refresh_data()
        self.assertEqual(d.blocked, "Terminal isn't responding")


class ClosingSaysWhichKindOfNothingHappened(unittest.TestCase):
    """close_windows() answers 0 both for "none of them closed" and for
    "Terminal never answered". Only one means a sheet is up."""

    def desk_with_windows(self):
        from _helpers import proj, sess
        d = tui.Desk.__new__(tui.Desk)
        d.projects = [proj("a", sessions=[sess("window", "x", 10, wid=1)])]
        d.mem, d.tracked, d.bg_all = {}, 10, 0
        d.profiles, d.expanded = [], set()
        d.cursor, d.scroll, d.color_cursor = 0, 0, 0
        d.mode, d.message = "list", ""
        d.pending, d.blocked, d.blocked_fix, d.advice = "close_wins", "", "", ""
        d._armed_sessions = []
        return d

    def test_an_unanswered_query_is_not_reported_as_a_sheet(self):
        d = self.desk_with_windows()
        with mock.patch.object(tui.actions, "close_project_windows",
                               return_value=0), \
             mock.patch.object(tui.terminal, "terminal_status",
                               return_value={"ok": False,
                                             "reason": "Terminal isn't responding",
                                             "fix": ""}), \
             mock.patch.object(d, "refresh_data"):
            d._confirm_pending()
        self.assertIn("Couldn't ask Terminal", d.message)
        self.assertNotIn("still running", d.message)

    def test_a_refused_close_still_names_the_sheet(self):
        d = self.desk_with_windows()
        with mock.patch.object(tui.actions, "close_project_windows",
                               return_value=0), \
             mock.patch.object(tui.terminal, "terminal_status",
                               return_value={"ok": True, "reason": "", "fix": ""}), \
             mock.patch.object(d, "refresh_data"):
            d._confirm_pending()
        self.assertIn("still running", d.message)


if __name__ == "__main__":
    unittest.main(verbosity=2)
