#!/usr/bin/env python3
"""The half that changes the world, and the arithmetic that aims it.

`layout.py` decides the rectangle every window is moved to and was reached by
one statement in the whole suite; `actions.py` is every function that retitles,
recolours, tiles, closes or signals, and the CLI and TUI tests stub all of them
out. So the code that moves somebody's windows was tested by nothing.

Nothing here talks to Terminal: the driver is replaced with a recorder, and
what is asserted is what workmap *asked* it to do.
"""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _helpers import proj, sess

from workmap import actions, layout, procs


class TellingThemTerminalsSettingsWereChanged(unittest.TestCase):
    """`ensure_title_settings` rewrites twelve of Terminal's built-in profiles.

    That is a change to the reader's own application settings, made on their
    behalf, the first time they lay a project out. README.md discloses it in
    full and the tool did not, so somebody who ran `./install.sh` and then
    pressed `o`, having never opened the README, had no way to find out.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for patch in (mock.patch.dict(os.environ,
                                      {"WORKMAP_STATE_DIR": self.tmp.name}),
                      mock.patch.object(actions, "terminal",
                                        mock.MagicMock())):
            patch.start()
            self.addCleanup(patch.stop)
        actions._title_notice = ""
        self.addCleanup(setattr, actions, "_title_notice", "")

    def test_the_first_rewrite_is_disclosed(self):
        actions.ensure_titles()
        said = actions.take_title_notice()
        self.assertIn("Terminal", said)

    def test_the_notice_names_the_way_back(self):
        """A disclosure that does not say how to undo it is an announcement.
        The reader is not expected to know where Terminal keeps this."""
        actions.ensure_titles()
        said = actions.take_title_notice()
        for step in ("Settings", "Profiles", "Window", "Title"):
            with self.subTest(step=step):
                self.assertIn(step, said)

    def test_the_profiles_are_still_actually_rewritten(self):
        """The notice must not quietly become the whole of what this does."""
        actions.ensure_titles()
        actions.terminal.ensure_title_settings.assert_called_once()

    def test_draining_it_is_what_makes_it_once(self):
        actions.ensure_titles()
        self.assertTrue(actions.take_title_notice())
        self.assertEqual(actions.take_title_notice(), "")

    def test_a_second_action_in_the_same_run_does_not_repeat_it(self):
        """`t` then `o` is two rewrites and one reader."""
        actions.ensure_titles()
        self.assertTrue(actions.take_title_notice())
        actions.ensure_titles()
        self.assertEqual(actions.take_title_notice(), "")

    def test_the_record_of_saying_it_is_on_disk_and_not_in_memory(self):
        """The rewrite outlives the process, so the note of having mentioned
        it has to as well. Held in memory, this is said on every run of the
        tool for ever."""
        actions.ensure_titles()
        self.assertTrue((Path(self.tmp.name) / actions.TOLD_MARKER).exists())

    def test_a_machine_already_told_says_nothing(self):
        """The marker as the next run finds it: on disk, with no module state
        behind it."""
        (Path(self.tmp.name) / actions.TOLD_MARKER).write_text("")
        actions.ensure_titles()
        self.assertEqual(actions.take_title_notice(), "")

    @unittest.skipIf(os.geteuid() == 0, "root can read an unreadable directory")
    def test_a_state_directory_it_cannot_read_repeats_rather_than_drops(self):
        """`Path.exists()` swallows "no such file" and "not a directory" and
        answers False, but it re-raises a permission error rather than
        guessing. Unhandled, that ends `o` with a traceback in place of a
        layout, on a machine whose only fault is a state directory somebody
        chmodded."""
        shut = Path(self.tmp.name) / "shut"
        shut.mkdir()
        shut.chmod(0o000)
        self.addCleanup(shut.chmod, 0o700)
        with mock.patch.object(actions.audit, "state_dir",
                               return_value=shut / "state"):
            actions.ensure_titles()
            self.assertTrue(actions.take_title_notice())
            actions.ensure_titles()
            self.assertTrue(actions.take_title_notice())

    def test_a_state_directory_it_cannot_write_repeats_rather_than_drops(self):
        """Then we cannot show we ever said it. For a disclosure the honest
        direction to fail in is saying it twice, not never."""
        blocker = Path(self.tmp.name) / "not-a-directory"
        blocker.write_text("")
        with mock.patch.object(actions.audit, "state_dir",
                               return_value=blocker / "state"):
            actions.ensure_titles()
            self.assertTrue(actions.take_title_notice())
            actions.ensure_titles()
            self.assertTrue(actions.take_title_notice())


class GridShape(unittest.TestCase):
    """Every window has to land somewhere, and the grid is what decides."""

    def test_it_always_has_room_for_every_window(self):
        for n in range(1, 30):
            rows, cols = layout._grid_shape(n)
            self.assertGreaterEqual(rows * cols, n, f"{n} windows in {rows}x{cols}")

    def test_it_never_asks_for_a_zero_dimension(self):
        for n in range(0, 30):
            rows, cols = layout._grid_shape(n)
            self.assertGreaterEqual(rows, 1, n)
            self.assertGreaterEqual(cols, 1, n)

    def test_it_does_not_waste_a_whole_row(self):
        """A grid one row taller than it needs leaves a band of empty desk."""
        for n in range(1, 30):
            rows, cols = layout._grid_shape(n)
            self.assertGreater(rows * cols, (rows - 1) * cols if rows > 1 else 0)
            if rows > 1:
                self.assertGreater(n, (rows - 1) * cols,
                                   f"{n} fits in {rows - 1}x{cols}")

    def test_two_windows_sit_side_by_side(self):
        """Terminal windows are taller than they are wide, so columns first."""
        self.assertEqual(layout._grid_shape(2), (1, 2))


class Tiling(unittest.TestCase):
    RECT = (0, 0, 1600, 1000)

    def placements(self, ids, rect=None):
        seen = {}
        with mock.patch.object(layout.terminal, "place_windows",
                               side_effect=lambda p, **k: seen.update(dict(p))):
            layout.tile_windows_in_rect(list(ids), rect or self.RECT)
        return seen

    def test_every_window_gets_a_rectangle(self):
        got = self.placements([1, 2, 3, 4, 5])
        self.assertEqual(sorted(got), [1, 2, 3, 4, 5])

    def test_none_of_them_overlap(self):
        got = self.placements([1, 2, 3, 4, 5, 6])
        boxes = list(got.values())
        for i, a in enumerate(boxes):
            for b in boxes[i + 1:]:
                apart = (a[2] <= b[0] or b[2] <= a[0]
                         or a[3] <= b[1] or b[3] <= a[1])
                self.assertTrue(apart, f"{a} overlaps {b}")

    def test_all_of_them_stay_inside_the_rectangle(self):
        left, top, right, bottom = self.RECT
        for box in self.placements([1, 2, 3, 4, 5]).values():
            self.assertGreaterEqual(box[0], left)
            self.assertGreaterEqual(box[1], top)
            self.assertLessEqual(box[2], right)
            self.assertLessEqual(box[3], bottom)

    def test_every_rectangle_has_a_positive_size(self):
        """A window placed with right <= left disappears."""
        for n in (1, 2, 3, 7, 12):
            for box in self.placements(range(1, n + 1)).values():
                self.assertGreater(box[2], box[0], f"{n} windows: {box}")
                self.assertGreater(box[3], box[1], f"{n} windows: {box}")

    def test_a_tiny_screen_still_produces_usable_windows(self):
        """The floor exists so a small display does not make slivers."""
        for box in self.placements([1, 2, 3, 4], (0, 0, 200, 150)).values():
            self.assertGreater(box[2] - box[0], 0)
            self.assertGreater(box[3] - box[1], 0)

    def test_a_display_left_of_the_main_one_is_handled(self):
        """Negative coordinates are ordinary on a second display."""
        got = self.placements([1, 2], (-1512, -240, 0, 700))
        for box in got.values():
            self.assertGreaterEqual(box[0], -1512)
            self.assertLessEqual(box[2], 0)
            self.assertGreater(box[2], box[0])

    def test_nothing_to_place_asks_for_nothing(self):
        with mock.patch.object(layout.terminal, "place_windows") as place:
            layout.tile_windows_in_rect([], self.RECT)
        place.assert_not_called()

    def test_the_front_flag_reaches_the_driver_unflipped(self):
        """`front_first=not front` raises the other project's windows.
        Geometry tests already pin the rectangles; this is the targeting
        half, and it was free."""
        with mock.patch.object(layout.terminal, "place_windows") as place:
            layout.tile_windows_in_rect([1, 2], self.RECT, front=True)
            self.assertTrue(place.call_args.kwargs["front_first"])
            layout.tile_windows_in_rect([1, 2], self.RECT, front=False)
            self.assertFalse(place.call_args.kwargs["front_first"])

    DISPLAY = (0, 0, 1512, 945)

    def test_the_usable_desktop_leaves_room_for_the_menu_bar_and_dock(self):
        with mock.patch.object(layout.terminal, "desktop_bounds",
                               return_value=self.DISPLAY):
            left, top, right, bottom = layout._usable_desktop()
        self.assertGreater(top, 0, "the menu bar would be covered")
        self.assertLess(bottom, 945, "the dock would be covered")
        self.assertGreater(right, left)
        self.assertGreater(bottom, top)

    def test_the_usable_desktop_is_inside_the_display(self):
        """How wide the margins should be is taste. Being on the screen is
        not, and only the top and bottom margins had anything holding them:
        the sides could go either way and still leave a rectangle with room
        for a menu bar, a dock, and positive width.
        """
        x1, y1, x2, y2 = self.DISPLAY
        with mock.patch.object(layout.terminal, "desktop_bounds",
                               return_value=self.DISPLAY):
            left, top, right, bottom = layout._usable_desktop()
        self.assertGreaterEqual(left, x1, "starts left of the display")
        self.assertGreaterEqual(top, y1, "starts above the display")
        self.assertLessEqual(right, x2, "ends right of the display")
        self.assertLessEqual(bottom, y2, "ends below the display")

    def test_gathering_leaves_every_window_on_the_display(self):
        """`gather_windows` is the one place the rectangle is worked out
        rather than handed in, so it is the one place the four numbers can
        be passed in the wrong order, and every test above supplies its own
        rectangle and would not notice.

        Swapped, the result is still a rectangle and windows are still
        tiled inside it: on a display wider than it is tall they go off the
        bottom, where the title bar is not there to drag them back by.
        """
        x1, y1, x2, y2 = self.DISPLAY
        seen = {}
        with mock.patch.object(layout.terminal, "desktop_bounds",
                               return_value=self.DISPLAY), \
             mock.patch.object(layout.terminal, "place_windows",
                               side_effect=lambda p, **k: seen.update(dict(p))):
            layout.gather_windows([1, 2, 3, 4, 5])
        self.assertEqual(sorted(seen), [1, 2, 3, 4, 5])
        for wid, (left, top, right, bottom) in sorted(seen.items()):
            with self.subTest(window=wid):
                self.assertGreaterEqual(left, x1, f"window {wid} off the left")
                self.assertGreaterEqual(top, y1, f"window {wid} above the top")
                self.assertLessEqual(right, x2, f"window {wid} off the right")
                self.assertLessEqual(bottom, y2, f"window {wid} below the desk")


class WhatTheDriverIsAskedToDo(unittest.TestCase):
    """actions.py is the only place that changes anything. What it asks for
    is the contract with the driver, and nothing was checking it."""

    def setUp(self):
        self.desk = [
            proj("acme-web", "Homebrew", [
                sess("window", "claude", 500, wid=11),
                sess("window", "vite", 100, wid=12),
                sess("bg", "npm dev", 90, pids=[901]),
            ]),
            # A second project with an orphan of its own. Without one, every
            # "act on this project" test passed just as well against code
            # that acted on the whole desk, because there was nothing else on
            # the desk to act on.
            proj("api", "Ocean", [
                sess("window", "shell", 50, wid=21),
                sess("bg", "npm api", 80, pids=[902, 903]),
            ]),
        ]
        self.driver = mock.MagicMock()
        self.driver.close_windows.return_value = 1
        # Every window moves, unless a test says otherwise. Left as a bare
        # MagicMock this returns an object that is truthy, orderable against
        # ints and subtractable from them, so "how many were stuck" came back
        # as a mock that no assertion could distinguish from a real count.
        self.driver.place_windows.side_effect = \
            lambda placements, **kw: len(placements)
        self.driver.desktop_bounds.return_value = (0, 0, 1512, 945)
        self.driver.available_profile_names.return_value = {"Ocean", "Homebrew",
                                                            "Basic"}
        patches = [
            mock.patch.object(actions, "terminal", self.driver),
            mock.patch.object(layout, "terminal", self.driver),
            mock.patch.object(actions, "build_projects",
                              side_effect=AssertionError("scanned again")),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def test_retitling_names_every_window_project_then_what(self):
        n = actions.retitle_all(projects=self.desk)
        titles = self.driver.set_window_titles.call_args.args[0]
        self.assertEqual(n, len(titles))
        self.assertEqual(titles[11], "acme-web · claude")
        self.assertEqual(titles[21], "api · shell")

    def test_retitling_skips_orphans_that_have_no_window(self):
        """An orphan's window_id is None. Titling it is a write the driver
        drops, and counting it makes the reported total a lie."""
        n = actions.retitle_all(projects=self.desk)
        titles = self.driver.set_window_titles.call_args.args[0]
        self.assertNotIn(None, titles)
        self.assertEqual(n, 3)
        self.assertEqual(sorted(titles), [11, 12, 21])

    def test_organizing_one_project_titles_its_windows_not_its_orphans(self):
        actions.organize_project("acme-web", projects=self.desk)
        titles = self.driver.set_window_titles.call_args.args[0]
        self.assertEqual(sorted(titles), [11, 12])
        self.assertNotIn(None, titles)

    def test_retitling_one_project_leaves_the_others_alone(self):
        actions.retitle_project("api", projects=self.desk)
        titles = self.driver.set_window_titles.call_args.args[0]
        self.assertEqual(sorted(titles), [21])

    def test_organizing_asks_for_the_projects_own_windows_only(self):
        result = actions.organize_project("acme-web", projects=self.desk)
        self.assertTrue(result["ok"])
        placed = dict(self.driver.place_windows.call_args.args[0])
        self.assertEqual(sorted(placed), [11, 12])
        self.assertEqual(result["windows"], 2)

    def test_organizing_reports_the_windows_that_would_not_move(self):
        """The driver is the only thing that can know: macOS tiling accepts
        `set bounds` and discards it, so a window that did not move looks
        exactly like one that did from up here. Deriving the number from
        `len(ids)` instead of from the answer is how `organize` came to report
        laying out windows that had not moved."""
        self.driver.place_windows.side_effect = None
        self.driver.place_windows.return_value = 1
        result = actions.organize_project("acme-web", projects=self.desk)
        self.assertTrue(result["ok"])
        self.assertEqual(result["windows"], 2)
        self.assertEqual(result["placed"], 1)
        self.assertEqual(result["stuck"], 1)

    def test_organizing_reports_nothing_stuck_when_they_all_move(self):
        result = actions.organize_project("acme-web", projects=self.desk)
        self.assertEqual(result["placed"], 2)
        self.assertEqual(result["stuck"], 0)
        self.assertEqual(actions.stuck_words(result), "",
                         "said something about tiling when nothing was tiled")

    def test_organizing_everything_adds_up_the_projects_it_laid_out(self):
        """`organize_all` places each project in a call of its own, so a total
        that keeps only the last answer under-reports every desk with more
        than one project on it.

        The numbers here are deliberately not all zero. One window moving in
        each of the two projects tells `moved +=` from `moved =`; nothing
        moving anywhere gives 0 either way, and a fixture that makes two
        different bugs look the same is worse than no test."""
        self.driver.place_windows.side_effect = None
        self.driver.place_windows.return_value = 1
        result = actions.organize_all(projects=self.desk)
        self.assertTrue(result["ok"])
        self.assertEqual(result["windows"], 3)
        self.assertEqual(result["placed"], 2, "kept one project's answer")
        self.assertEqual(result["stuck"], 1)

    def test_organizing_everything_totals_the_stuck_windows_across_projects(self):
        self.driver.place_windows.side_effect = None
        self.driver.place_windows.return_value = 0
        result = actions.organize_all(projects=self.desk)
        self.assertTrue(result["ok"])
        self.assertEqual(result["windows"], 3)
        self.assertEqual(result["placed"], 0)
        self.assertEqual(result["stuck"], 3)

    def test_the_words_name_the_count_and_the_way_out(self):
        """The reader is holding workmap responsible until something tells
        them otherwise, so the sentence has to name the cause and give them
        something to do that does not involve reading the source."""
        said = actions.stuck_words({"stuck": 2})
        self.assertIn("2 windows", said)
        self.assertIn("macOS", said)
        self.assertIn("tile", said)
        self.assertIn("System Settings", said)

    def test_the_words_agree_with_themselves_for_one_window(self):
        """"1 windows" and "drag them out of their tiles" for a single window
        is the kind of line that makes a reader distrust the number."""
        said = actions.stuck_words({"stuck": 1})
        self.assertIn("1 window", said)
        self.assertNotIn("1 windows", said)
        self.assertNotIn("them", said)
        self.assertNotIn("tiles", said)

    def test_the_words_say_nothing_when_there_is_nothing_to_say(self):
        for result in ({}, {"stuck": 0}, {"stuck": None}):
            with self.subTest(result=result):
                self.assertEqual(actions.stuck_words(result), "")

    def test_organizing_a_project_with_no_windows_says_so_and_moves_nothing(self):
        result = actions.organize_project("nope", projects=self.desk)
        self.assertFalse(result["ok"])
        self.assertIn("reason", result)
        self.driver.place_windows.assert_not_called()

    def test_organizing_a_known_project_that_has_only_orphans_says_so(self):
        """`if not hit` alone lets a project with window_ids=[] fall through
        and report ok after tiling nothing. The name has to be on the desk
        so the missing-project path is not what fails."""
        desk = self.desk + [
            proj("agents-only", "Basic", [sess("bg", "codex", 40, pids=[99])]),
        ]
        result = actions.organize_project("agents-only", projects=desk)
        self.assertFalse(result["ok"])
        self.assertEqual(result["windows"], 0)
        self.driver.place_windows.assert_not_called()

    def test_organizing_an_empty_desk_does_not_report_success(self):
        result = actions.organize_all(projects=[])
        self.assertFalse(result["ok"])
        self.assertEqual(result["projects"], 0)
        self.driver.place_windows.assert_not_called()
        self.driver.apply_profile.assert_not_called()

    def test_organizing_everything_gives_each_project_its_own_region(self):
        result = actions.organize_all(projects=self.desk)
        self.assertTrue(result["ok"])
        self.assertEqual(result["projects"], 2)
        rects = [dict(c.args[0]) for c in self.driver.place_windows.call_args_list]
        web = {k: v for r in rects for k, v in r.items() if k in (11, 12)}
        api = {k: v for r in rects for k, v in r.items() if k == 21}
        self.assertTrue(web and api)
        # The two projects must not be laid out on top of each other.
        for a in web.values():
            for b in api.values():
                apart = (a[2] <= b[0] or b[2] <= a[0]
                         or a[3] <= b[1] or b[3] <= a[1])
                self.assertTrue(apart, f"{a} overlaps {b}")

    def test_closing_returns_what_the_driver_says_closed(self):
        self.driver.close_windows.return_value = 1
        self.assertEqual(
            actions.close_project_windows("acme-web", projects=self.desk), 1)
        self.assertEqual(self.driver.close_windows.call_args.args[0], [11, 12])

    def test_closing_a_project_with_no_windows_asks_nothing(self):
        self.assertEqual(
            actions.close_project_windows("nope", projects=self.desk), 0)
        self.driver.close_windows.assert_not_called()

    def test_painting_the_front_tab_costs_no_scan_and_no_titles(self):
        with mock.patch.object(actions, "load_config", return_value={}), \
             mock.patch.object(actions, "save_config"):
            actions.paint_project("acme-web")
        self.driver.paint_front_window.assert_called_once()
        self.driver.set_window_titles.assert_not_called()

    def test_painting_the_front_tab_uses_the_projects_colour(self):
        """The cheap path looked the colour up and then painted Basic.
        Window ids are checked on the full-paint path; the colour on this
        one was not, so a hardcoded profile still passed."""
        with mock.patch.object(actions, "load_config", return_value={}), \
             mock.patch.object(actions, "save_config"), \
             mock.patch.object(actions, "ensure_project_profile",
                               return_value="Homebrew") as ensure:
            got = actions.paint_project("acme-web")
        self.assertEqual(got, "Homebrew")
        ensure.assert_called_once()
        self.driver.paint_front_window.assert_called_once_with("Homebrew")

    def test_organizing_everything_paints_each_project_its_own_colour(self):
        """`apply_profile(..., scan[0].profile)` paints the whole desk one
        colour, which is the opposite of what colours are for."""
        actions.organize_all(projects=self.desk)
        by_profile = {c.args[1]: c.args[0]
                      for c in self.driver.apply_profile.call_args_list}
        self.assertEqual(by_profile["Homebrew"], [11, 12])
        self.assertEqual(by_profile["Ocean"], [21])

    def test_organizing_everything_leaves_the_first_project_in_front(self):
        """`front=(i != 0)` raises every project but the first. Costs a
        focus change and no more, and the rectangles do not catch it."""
        actions.organize_all(projects=self.desk)
        by_ids = {}
        for call in self.driver.place_windows.call_args_list:
            ids = sorted(dict(call.args[0]))
            by_ids[tuple(ids)] = call.kwargs["front_first"]
        self.assertTrue(by_ids[(11, 12)], "acme-web was not left in front")
        self.assertFalse(by_ids[(21,)], "api was raised over acme-web")

    # -- whose windows get recoloured ------------------------------------
    #
    # `apply_profile` is how every colour reaches the screen and no test
    # named it, so the three callers could each hand it another project's
    # windows, or the whole desk, and stay green. The desk above has two
    # projects with windows precisely so that "this project" and "every
    # project" are different answers.

    def test_painting_a_whole_project_asks_for_its_own_windows(self):
        with mock.patch.object(actions, "load_config", return_value={}), \
             mock.patch.object(actions, "save_config"):
            actions.paint_project("api", all_windows=True, projects=self.desk)
        self.assertEqual(self.driver.apply_profile.call_args.args[0], [21])
        self.driver.paint_front_window.assert_not_called()

    def test_organizing_recolours_that_projects_windows_and_no_others(self):
        actions.organize_project("acme-web", projects=self.desk)
        self.assertEqual(self.driver.apply_profile.call_args.args[0], [11, 12])

    def test_choosing_a_colour_paints_only_that_project(self):
        actions.set_project_profile("api", "Ocean", projects=self.desk)
        self.assertEqual(self.driver.apply_profile.call_args.args[0], [21])
        self.assertEqual(self.driver.apply_profile.call_args.args[1], "Ocean")

    def test_choosing_a_colour_without_applying_it_paints_nothing(self):
        actions.set_project_profile("api", "Ocean", apply=False,
                                    projects=self.desk)
        self.driver.apply_profile.assert_not_called()

    def test_choosing_a_colour_remembers_it_under_the_project_name(self):
        """Written the other way round, the settings file collects colour
        names as if they were projects, and the project never keeps a colour.
        `_helpers` points the config at a temp directory, so this reads the
        real writer against a file that is not the user's."""
        from workmap import config
        actions.set_project_profile("api", "Ocean", apply=False,
                                    projects=self.desk)
        profiles = config.load_config().get("profiles", {})
        self.assertEqual(profiles.get("api"), "Ocean")
        self.assertNotIn("Ocean", profiles, "wrote the colour as the project")

    # -- what `s` says when the server manager does not cooperate ---------
    #
    # `devstack` is a separate tool workmap does not ship. Each of these is a
    # different reason it did not run, and the desk turns each into a
    # different sentence, so collapsing two of them tells the reader
    # something untrue about their machine.

    def stopping(self, **run_kwargs):
        with mock.patch.object(actions.subprocess, "run", **run_kwargs), \
             mock.patch.object(actions, "kill_pids", return_value=0):
            return actions.stop_project_stack("api", projects=self.desk)

    def test_a_server_manager_that_failed_is_reported_not_raised(self):
        """`s` still has orphans to quit after it. Letting the failure out
        ends the keypress in a traceback with the orphans still running."""
        done = mock.Mock(returncode=1, stderr="could not reach the daemon",
                         stdout="")
        result = self.stopping(return_value=done)
        self.assertFalse(result["servers_stopped"])
        self.assertEqual(result["reason"], "could not reach the daemon")

    def test_the_error_is_preferred_to_whatever_it_printed_first(self):
        """A tool that logs progress on stdout and the reason on stderr
        otherwise reports its chatter as the explanation."""
        done = mock.Mock(returncode=1, stdout="bringing services down...\n",
                         stderr="no such project\n")
        self.assertEqual(self.stopping(return_value=done)["reason"],
                         "no such project")

    def test_a_server_manager_that_is_not_there_says_so(self):
        result = self.stopping(side_effect=FileNotFoundError)
        self.assertEqual(result["reason"], "devstack not installed")

    def test_one_that_hung_is_not_reported_as_missing(self):
        """They lead to different sentences and different next steps: one is
        "install it", the other is "it is still running somewhere"."""
        result = self.stopping(
            side_effect=actions.subprocess.TimeoutExpired("devstack", 60))
        self.assertEqual(result["reason"], "devstack timed out")

    def test_an_os_error_is_still_a_reason(self):
        """An empty reason is the code for "there were no servers to stop",
        which is an all clear, and this is not one."""
        result = self.stopping(side_effect=OSError("permission denied"))
        self.assertTrue(result["reason"])
        self.assertIn("permission denied", result["reason"])

    def test_nothing_wrong_leaves_the_reason_empty(self):
        done = mock.Mock(returncode=0, stdout="", stderr="")
        result = self.stopping(return_value=done)
        self.assertTrue(result["servers_stopped"])
        self.assertEqual(result["reason"], "")

    def test_stopping_a_stack_signals_the_orphans_rather_than_pretending(self):
        """`s` reports that it quit them. Handing the kill a dry run leaves a
        message saying processes were signalled and a machine where none
        were, which is the failure this whole module is written against."""
        seen = {}

        def spy(pids, expected=None, *, dry_run=False, outcomes=None):
            seen["dry_run"] = dry_run
            seen["pids"] = list(pids)
            return len(pids)

        with mock.patch.object(actions.subprocess, "run",
                               side_effect=FileNotFoundError), \
             mock.patch.object(actions, "kill_pids", side_effect=spy):
            result = actions.stop_project_stack("api", projects=self.desk)
        self.assertFalse(seen.get("dry_run"), "reported a kill, ran a dry run")
        self.assertEqual(seen["pids"], [902, 903])
        self.assertEqual(result["background"]["pids"], 2)
        self.assertFalse(result["servers_stopped"])

    def test_bringing_a_project_to_the_front_uses_its_first_window(self):
        actions.focus_project(self.desk[0])
        self.driver.focus_window.assert_called_once_with(11)

    def test_a_project_with_no_windows_is_not_brought_to_the_front(self):
        actions.focus_project(proj("empty"))
        self.driver.focus_window.assert_not_called()

    def test_killing_acts_on_the_scan_it_was_given(self):
        with mock.patch.object(actions, "kill_pids", return_value=1) as killed:
            actions.kill_background("acme-web", projects=self.desk)
        self.assertEqual(killed.call_args.args[0], [901])

    def test_killing_one_project_signals_no_other_projects_processes(self):
        """`workmap kill acme-web` must not touch what `api` is running. The
        desk used to hold one project with orphans, so code that ignored the
        name entirely produced the same pid list and every test agreed."""
        with mock.patch.object(actions, "kill_pids", return_value=1) as killed:
            actions.kill_background("acme-web", projects=self.desk)
        sent = killed.call_args.args[0]
        self.assertEqual(sent, [901])
        for stranger in (902, 903):
            self.assertNotIn(stranger, sent, "signalled another project")

    def test_killing_with_no_project_named_reaches_every_project(self):
        """The other half of the same rule: scoping to a project must not be
        a no-op that happens to look right."""
        with mock.patch.object(actions, "kill_pids", return_value=3) as killed:
            actions.kill_background(None, projects=self.desk)
        self.assertEqual(sorted(killed.call_args.args[0]), [901, 902, 903])

    def test_the_record_says_which_project_the_kill_was_for(self):
        """The audit log is read after something goes wrong, when the only
        question is what this kill was supposed to cover."""
        with mock.patch.object(actions, "kill_pids", return_value=1), \
             mock.patch.object(actions.audit, "record_intent",
                               return_value="e1") as intent:
            actions.kill_background("acme-web", projects=self.desk)
        self.assertEqual(intent.call_args.args[0], "orphans:acme-web")
        with mock.patch.object(actions, "kill_pids", return_value=3), \
             mock.patch.object(actions.audit, "record_intent",
                               return_value="e2") as intent:
            actions.kill_background(None, projects=self.desk)
        self.assertEqual(intent.call_args.args[0], "orphans:all")

    def test_the_record_names_every_process_not_just_the_first(self):
        """One line per pid, because the record exists to say what was
        signalled and a session can hold a whole tree."""
        with mock.patch.object(actions, "kill_pids", return_value=2), \
             mock.patch.object(actions.audit, "record_intent",
                               return_value="e") as intent:
            actions.kill_background("api", projects=self.desk)
        targets = intent.call_args.args[1]
        self.assertEqual(sorted(t["pid"] for t in targets), [902, 903])

    def test_a_dry_run_is_recorded_as_one_and_a_real_kill_is_not(self):
        """Inverting this makes the log say the opposite of what happened,
        which is worse than having no log."""
        for dry in (True, False):
            with self.subTest(dry_run=dry):
                with mock.patch.object(actions, "kill_pids", return_value=1), \
                     mock.patch.object(actions.audit, "record_intent",
                                       return_value="e") as intent:
                    result = actions.kill_background("acme-web",
                                                     projects=self.desk,
                                                     dry_run=dry)
                self.assertIs(intent.call_args.kwargs["dry_run"], dry)
                self.assertIs(result["dry_run"], dry)

    def test_the_count_of_processes_is_not_the_count_of_sessions(self):
        """`api` is one session holding two processes, so a prompt that reads
        the wrong one is off by exactly the amount that matters."""
        with mock.patch.object(actions, "kill_pids", return_value=2):
            result = actions.kill_background("api", projects=self.desk)
        self.assertEqual(result["sessions"], 1)
        self.assertEqual(result["pids"], 2)

    def test_stopping_one_stack_leaves_the_other_projects_running(self):
        with mock.patch.object(actions.subprocess, "run",
                               side_effect=FileNotFoundError), \
             mock.patch.object(actions, "kill_pids", return_value=1) as killed:
            result = actions.stop_project_stack("acme-web", projects=self.desk)
        self.assertEqual(killed.call_args.args[0], [901])
        self.assertEqual(result["background"]["sessions"], 1)

    def test_a_stack_is_stopped_for_the_project_it_was_asked_about(self):
        with mock.patch.object(actions.subprocess, "run") as ran, \
             mock.patch.object(actions, "kill_pids", return_value=1):
            ran.return_value.returncode = 0
            actions.stop_project_stack("api", projects=self.desk)
        self.assertEqual(ran.call_args.args[0], ["devstack", "down", "api"])

    def test_stopping_a_stack_still_quits_the_orphans_without_devstack(self):
        with mock.patch.object(actions.subprocess, "run",
                               side_effect=FileNotFoundError), \
             mock.patch.object(actions, "kill_pids", return_value=1):
            result = actions.stop_project_stack("acme-web", projects=self.desk)
        self.assertFalse(result["servers_stopped"])
        self.assertIn("devstack", result["reason"])
        self.assertEqual(result["background"]["sessions"], 1)

    def test_a_dry_run_stop_calls_no_server_manager_at_all(self):
        with mock.patch.object(actions.subprocess, "run",
                               side_effect=AssertionError("ran devstack")), \
             mock.patch.object(actions, "kill_pids", return_value=0):
            result = actions.stop_project_stack("acme-web", projects=self.desk,
                                                dry_run=True)
        self.assertTrue(result["background"]["dry_run"])

    def test_check_true_cannot_turn_a_failed_devstack_into_a_traceback(self):
        """`return_value=` on the mock never sees `check=`. A real
        subprocess.run with check=True raises CalledProcessError on a
        non-zero exit, which used to end the keypress before orphans were
        signalled. The mock has to behave like that for the guard to matter."""
        import subprocess

        def like_subprocess(*args, check=False, **kwargs):
            done = mock.Mock(returncode=1, stderr="could not reach the daemon",
                             stdout="")
            if check and done.returncode != 0:
                raise subprocess.CalledProcessError(
                    done.returncode, args[0], stderr=done.stderr)
            return done

        with mock.patch.object(actions.subprocess, "run",
                               side_effect=like_subprocess), \
             mock.patch.object(actions, "kill_pids", return_value=2) as killed:
            result = actions.stop_project_stack("api", projects=self.desk)
        self.assertFalse(result["servers_stopped"])
        self.assertEqual(result["reason"], "could not reach the daemon")
        self.assertEqual(killed.call_args.args[0], [902, 903])

    def test_organize_all_skips_projects_that_have_no_windows(self):
        """An empty project must not take a cell. Giving it one shrinks every
        real project's region, and with enough empties the grid itself moves."""
        desk = self.desk + [
            proj("agents-only", "Basic",
                 [sess("bg", "codex", 40, pids=[99])]),
        ]
        result = actions.organize_all(projects=desk)
        self.assertTrue(result["ok"])
        self.assertEqual(result["projects"], 2)
        placed_ids = sorted(
            wid for call in self.driver.place_windows.call_args_list
            for wid in dict(call.args[0]))
        self.assertEqual(placed_ids, [11, 12, 21])

    def test_organize_all_keeps_every_region_on_the_desktop(self):
        """Wrong cell divisors or swapped row/col put a project past the
        right or bottom edge on a non-square grid. Two projects sit in a
        1x2 and do not show it; five do."""
        desk = [
            proj(f"p{i}", "Ocean",
                 [sess("window", "shell", 10, wid=100 + i)])
            for i in range(5)
        ]
        left, top, right, bottom = layout._usable_desktop()
        actions.organize_all(projects=desk)
        for call in self.driver.place_windows.call_args_list:
            for box in dict(call.args[0]).values():
                self.assertGreaterEqual(box[0], left, box)
                self.assertGreaterEqual(box[1], top, box)
                self.assertLessEqual(box[2], right, box)
                self.assertLessEqual(box[3], bottom, box)

    def test_organize_all_lays_projects_out_row_major(self):
        """`row, col = i // cols, i % cols` is the order the cells are
        meant. Swapping them walks down the first column instead of across
        the first row.

        The expected shape comes from `_grid_shape` itself so a pure grid
        preference (portrait vs landscape for five windows) is not pinned
        here; only the indexing into whatever grid that function returns.
        """
        desk = [
            proj(f"p{i}", "Ocean",
                 [sess("window", "shell", 10, wid=100 + i)])
            for i in range(5)
        ]
        rows, cols = layout._grid_shape(5)
        self.assertGreaterEqual(cols, 2, "premise: a multi-column grid")
        actions.organize_all(projects=desk)
        origins = []
        for call in self.driver.place_windows.call_args_list:
            for box in dict(call.args[0]).values():
                origins.append((box[0], box[1]))
        # First `cols` projects share a top edge (row 0); the next is lower.
        for i in range(cols - 1):
            self.assertEqual(origins[i][1], origins[i + 1][1], origins)
            self.assertLess(origins[i][0], origins[i + 1][0], origins)
        if rows > 1:
            self.assertLess(origins[0][1], origins[cols][1], origins)


class SigkillOnlyReachesWhatSurvived(unittest.TestCase):
    """"SIGTERM, wait, then SIGKILL only what is still alive" is the whole
    contract of kill_pids, and the escalation half was executed by nothing.

    The re-check is the point: without it a pid that exited during the grace
    period and was handed back out by the OS took an unrelated process with
    it.
    """

    STARTS = {}

    def test_a_process_that_goes_quietly_is_never_sigkilled(self):
        import signal
        sent = []
        with mock.patch.object(procs, "still_the_same", return_value=[4242]), \
             mock.patch.object(procs, "killable_pids", return_value=[4242]), \
             mock.patch.object(procs, "pid_alive", return_value=False), \
             mock.patch.object(procs.os, "kill",
                               side_effect=lambda p, s: sent.append(s)):
            procs.kill_pids([4242])
        self.assertEqual(sent, [signal.SIGTERM])

    def test_a_process_that_ignores_sigterm_is_escalated(self):
        import signal
        sent = []
        with mock.patch.object(procs, "still_the_same", return_value=[4242]), \
             mock.patch.object(procs, "killable_pids", return_value=[4242]), \
             mock.patch.object(procs, "pid_alive", return_value=True), \
             mock.patch.object(procs.os, "kill",
                               side_effect=lambda p, s: sent.append(s)):
            procs.kill_pids([4242])
        self.assertEqual(sent, [signal.SIGTERM, signal.SIGKILL])

    def test_only_the_survivors_are_escalated(self):
        import signal
        sent = []
        alive = {1: False, 2: True}
        with mock.patch.object(procs, "still_the_same", return_value=[1, 2]), \
             mock.patch.object(procs, "killable_pids", return_value=[1, 2]), \
             mock.patch.object(procs, "pid_alive", side_effect=alive.get), \
             mock.patch.object(procs.os, "kill",
                               side_effect=lambda p, s: sent.append((p, s))):
            procs.kill_pids([1, 2])
        self.assertIn((2, signal.SIGKILL), sent)
        self.assertNotIn((1, signal.SIGKILL), sent,
                         "a pid that had already exited was signalled again")

    def test_the_escalation_is_written_down(self):
        outcomes = []
        with mock.patch.object(procs, "still_the_same", return_value=[4242]), \
             mock.patch.object(procs, "killable_pids", return_value=[4242]), \
             mock.patch.object(procs, "pid_alive", return_value=True), \
             mock.patch.object(procs.os, "kill"):
            procs.kill_pids([4242], outcomes=outcomes)
        self.assertEqual([o["signal"] for o in outcomes],
                         ["SIGTERM", "SIGKILL"])

    def test_a_dry_run_signals_nothing_and_says_what_it_would_have(self):
        outcomes = []
        with mock.patch.object(procs, "still_the_same", return_value=[4242]), \
             mock.patch.object(procs, "killable_pids", return_value=[4242]), \
             mock.patch.object(procs.os, "kill",
                               side_effect=AssertionError("dry run signalled")):
            n = procs.kill_pids([4242], dry_run=True, outcomes=outcomes)
        self.assertEqual(n, 1)
        self.assertEqual([o["result"] for o in outcomes], ["dry-run"])

    def test_something_is_given_time_to_go_quietly_before_sigkill(self):
        """The re-check is what makes escalation safe; the wait is what makes
        it polite. With no wait, every dev server and agent that would have
        shut down cleanly in a tenth of a second is killed outright, and the
        re-check still spares nothing because nothing has had time to exit.
        """
        import signal
        slept = []
        alive = iter([True, True, False])
        with mock.patch.object(procs, "still_the_same", return_value=[4242]), \
             mock.patch.object(procs, "killable_pids", return_value=[4242]), \
             mock.patch.object(procs, "pid_alive",
                               side_effect=lambda p: next(alive, False)), \
             mock.patch.object(procs.time, "sleep", slept.append), \
             mock.patch.object(procs.os, "kill",
                               side_effect=lambda p, s: None) as killed:
            procs.kill_pids([4242])
        self.assertTrue(slept, "escalated without waiting at all")
        self.assertEqual([c.args[1] for c in killed.call_args_list],
                         [signal.SIGTERM],
                         "killed something that was about to exit anyway")


class TheLastNetBeforeASignal(unittest.TestCase):
    """`killable_pids` is the final check before `os.kill`, and every test of
    the kill path patched it out, so it ran in the suite exactly never.
    """

    def test_it_refuses_the_pids_that_would_take_the_machine_with_them(self):
        import os as _os
        for pid, what in ((0, "every process in our group"),
                          (1, "launchd"),
                          (_os.getpid(), "workmap itself"),
                          (_os.getppid(), "the shell that started us")):
            with self.subTest(what=what):
                self.assertEqual(procs.killable_pids([pid]), [])

    def test_a_negative_pid_is_refused_because_it_means_a_whole_group(self):
        """`kill(-N)` signals process group N. Nothing upstream produces one,
        which is exactly why the last net is where it has to be caught."""
        self.assertEqual(procs.killable_pids([-1, -4242]), [])

    def test_our_own_process_group_leader_is_refused(self):
        import os as _os
        try:
            leader = _os.getpgid(0)
        except OSError:
            self.skipTest("no process groups here")
        self.assertEqual(procs.killable_pids([leader]), [])

    def test_an_ordinary_pid_passes_and_keeps_its_place_in_the_queue(self):
        pids = [4242, 4243, 4242, 4244]
        self.assertEqual(procs.killable_pids(pids), [4242, 4243, 4244])

    def test_the_net_is_really_in_the_path_that_signals(self):
        """Asserting on killable_pids() proves nothing if kill_pids() does not
        call it, which is the shape every other test here had."""
        import os as _os
        sent = []
        with mock.patch.object(procs, "still_the_same",
                               side_effect=lambda pids, exp, live=None: pids), \
             mock.patch.object(procs, "pid_alive", return_value=False), \
             mock.patch.object(procs.os, "kill",
                               side_effect=lambda p, s: sent.append(p)):
            procs.kill_pids([1, _os.getpid(), 4242])
        self.assertEqual(sent, [4242])


class TheStartTimeMeansTheSameThingAtBothEnds(unittest.TestCase):
    """A scan records when each process started; the kill re-reads it and
    refuses any pid whose answer has changed, because macOS recycles pids and
    a desk can sit on screen for hours.

    That only works while both ends spell the time the same way. They are two
    different `ps` invocations in two different functions, and nothing checked
    that they agree: ask `start=` at one end and `lstart=` at the other and
    every pid looks recycled, so `workmap kill` signals nothing at all and
    reports that it did.
    """

    RAW = "  4242 Sun Jul 26 09:00:00 2026\n"

    def scan_start(self):
        from _helpers import ps_table
        rows = ps_table([dict(pid=4242, cmd="npm run dev")])
        with mock.patch.object(procs, "run_safe", return_value=rows):
            table, _ = procs.process_snapshot()
        return table[0]["started"]

    def kill_start(self):
        with mock.patch.object(procs, "run_partial", return_value=self.RAW):
            return procs.current_starts([4242])[4242]

    def test_both_ends_produce_the_same_string_for_the_same_process(self):
        self.assertEqual(self.scan_start(), self.kill_start())

    def test_a_process_that_has_not_moved_is_still_signalled(self):
        expected = {4242: self.scan_start()}
        with mock.patch.object(procs, "run_partial", return_value=self.RAW):
            self.assertEqual(procs.still_the_same([4242], expected), [4242])

    def test_a_recycled_pid_is_spared(self):
        expected = {4242: "Sun Jul 26 08:00:00 2026"}
        with mock.patch.object(procs, "run_partial", return_value=self.RAW):
            self.assertEqual(procs.still_the_same([4242], expected), [])

    def test_the_kill_time_read_asks_for_the_long_start_format(self):
        """`start=` is the short one and prints a different string for the
        same process, which reads as recycled every time."""
        seen = {}
        with mock.patch.object(procs, "run_partial",
                               side_effect=lambda cmd, **kw:
                                   seen.setdefault("cmd", cmd) and "" or ""):
            procs.current_starts([4242])
        self.assertIn("lstart=", " ".join(seen["cmd"]))


class TheWholeTreeIsFound(unittest.TestCase):
    """A session's pids come from walking the child map. Missing a branch
    leaves the process that respawns the others alive, which reads as a kill
    that did not work."""

    def test_every_child_of_every_child_is_found(self):
        kids = {1: [2, 3], 2: [4, 5], 3: [6], 6: [7]}
        self.assertEqual(procs.descendant_pids(1, kids), {1, 2, 3, 4, 5, 6, 7})

    def test_a_wide_tree_does_not_stop_at_the_first_child(self):
        kids = {1: [2, 3, 4, 5]}
        self.assertEqual(procs.descendant_pids(1, kids), {1, 2, 3, 4, 5})

    def test_a_deep_tree_does_not_stop_partway_down(self):
        kids = {n: [n + 1] for n in range(1, 40)}
        self.assertEqual(procs.descendant_pids(1, kids), set(range(1, 41)))

    def test_a_process_that_is_its_own_ancestor_does_not_hang_the_walk(self):
        """`ps` is a snapshot of a moving target and its links can disagree
        with themselves. This has to terminate, not be trusted."""
        self.assertEqual(procs.descendant_pids(1, {1: [2], 2: [1]}), {1, 2})

    def test_a_leaf_is_its_own_whole_tree(self):
        self.assertEqual(procs.descendant_pids(9, {}), {9})


if __name__ == "__main__":
    unittest.main(verbosity=2)
