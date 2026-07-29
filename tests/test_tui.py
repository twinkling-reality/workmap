#!/usr/bin/env python3
"""The interface: width model, row geometry, frame assembly, key handling.

A TUI fails silently — a column drifts two places and nothing raises. So the
assertions here are about exact display columns, at every size and in every
state the screen can be in.
"""
from __future__ import annotations

import io
import subprocess
import unicodedata
import unittest
from unittest import mock

from _helpers import bare_desk, proj, sess

from workmap import actions, themes
from workmap.tui import app as tui
from workmap.tui import text as T
from workmap.tui import widgets as W


class WidthModel(unittest.TestCase):
    def test_display_width_is_not_len(self):
        self.assertEqual(T.disp_width("監査"), 4)   # len() == 2
        self.assertEqual(T.disp_width("🚀"), 2)     # len() == 1
        self.assertEqual(T.disp_width("é"), 1)     # combining accent

    def test_cell_pads_to_exact_display_columns(self):
        for text in ["ok", "監査 report", "🚀 ship", "", "x" * 50]:
            self.assertEqual(T.disp_width(T.cell(text, 20)), 20, text)

    def test_cell_right_aligns(self):
        self.assertEqual(T.cell("1.2G", 7, align="right"), "   1.2G")

    def test_cell_drops_control_characters(self):
        """A cell is dropped into a screen the caller has already laid out.
        Escapes measure zero columns and still move the cursor, and both
        project names and session labels come off the machine, not from here.
        """
        for text in ["red\x1b[31m", "bell\x07", "del\x7f", "nul\x00"]:
            with self.subTest(text=text):
                out = T.cell(text, 12)
                self.assertNotIn("\x1b", out)
                self.assertEqual([c for c in out if c < " " or c == "\x7f"], [])
                self.assertEqual(T.disp_width(out), 12)

    def test_cell_turns_line_breaks_into_spaces(self):
        self.assertEqual(T.cell("a\nb\tc\rd", 8), "a b c d ")

    def test_pad_ansi_ignores_escapes_when_measuring(self):
        self.assertEqual(T.visible_len(T.pad_ansi(f"{T.BOLD}hi{T.RESET}", 10)), 10)

    def test_strip_ansi_removes_every_sequence(self):
        self.assertEqual(T.strip_ansi(f"{T.REV}a{T.RESET}{T.fg(9)}b"), "ab")

    def test_wrap_never_exceeds_the_measure(self):
        for line in T.wrap_plain("Quit 6 orphan(s) across every project?", 14):
            self.assertLessEqual(T.disp_width(line), 14)

    def test_wrap_does_not_break_before_a_word_that_fits(self):
        """The other half of the measure. "never exceeds" is satisfied by
        wrapping after every word, which throws away a column of a screen
        that is already short of them."""
        self.assertEqual(T.wrap_plain("aaa bbb", 7), ["aaa bbb"])
        self.assertEqual(T.wrap_plain("aaa bbb ccc ddd", 11),
                         ["aaa bbb ccc", "ddd"])

    def test_a_cell_never_starts_with_a_mark_that_lands_on_its_neighbour(self):
        """A combining mark has nothing to attach to at the front of a cell,
        so the terminal draws it on the column to the left, which belongs to
        somebody else. Session labels come from window titles, and a title
        can start with anything."""
        for width in range(1, 8):
            for text in ("́̂monitor", "́監査 a long title",
                         "́x", "́"):
                with self.subTest(width=width, text=text):
                    out = T.cell(text, width)
                    self.assertFalse(
                        out and unicodedata.combining(out[0]),
                        f"cell({text!r}, {width}) begins with a combining mark")
                    self.assertEqual(T.disp_width(out), width)

    def test_wrap_still_moves_on_a_word_wider_than_the_measure(self):
        """Without the `or not cur` guard the loop appends an empty line and
        retries the same word forever. That is a hang, not a wrong column."""
        word = "x" * 40
        lines = T.wrap_plain(word, 10)
        self.assertEqual(lines, [word])


class RowGeometry(unittest.TestCase):
    INNERS = [39, 40, 50, 62]

    def test_rows_are_exactly_the_measure(self):
        for inner in self.INNERS:
            p = W.project_row("proj", "Ocean", "1.2G", inner,
                              rail="|", selected=True)
            s = W.session_row("|", " └─ 監査 a really long agent title",
                              "orphaned", "99M", inner)
            self.assertEqual(T.visible_len(p), inner, f"project@{inner}")
            self.assertEqual(T.visible_len(s), inner, f"session@{inner}")

    def test_a_long_label_never_eats_the_orphaned_tag(self):
        """The desk picture is checked for defining "orphaned", but a long
        enough session label could still push the tag off its own row.
        Truncate the label, never the word the whole tool turns on."""
        label = " └─ " + ("agent title that goes on and on " * 4)
        for inner in self.INNERS:
            row = T.strip_ansi(W.session_row("|", label, "orphaned", "99M",
                                             inner))
            self.assertIn("orphaned", row, f"tag missing @{inner}: {row!r}")
            self.assertEqual(T.visible_len(
                W.session_row("|", label, "orphaned", "99M", inner)), inner)

    def test_ram_lands_in_one_column_whatever_the_label(self):
        labels = ["plain", "監査 Orchescope against acme-web", "ship 🚀 fix", "a" * 80]
        cols = set()
        for label in labels:
            row = T.strip_ansi(W.session_row("|", " └─ " + label, "", "141M", 62))
            cols.add(T.disp_width(row[:row.rindex("141M")]))
        self.assertEqual(len(cols), 1, f"RAM column drifted: {cols}")

    def test_header_and_rows_share_column_anchors(self):
        desk = bare_desk()
        for inner in self.INNERS:
            head = T.strip_ansi(desk._column_head(inner))
            row = T.strip_ansi(W.project_row("proj", "Ocean", "1G", inner,
                                             rail="|", selected=False))
            self.assertEqual(head.index("THEME"), row.index("Ocean"), f"@{inner}")
            self.assertEqual(T.disp_width(head), T.disp_width(row))

    def test_selection_never_shifts_a_column(self):
        plain = T.strip_ansi(W.project_row("p", "Ocean", "1G", 50,
                                           rail="|", selected=False))
        picked = T.strip_ansi(W.project_row("p", "Ocean", "1G", 50,
                                            rail="|", selected=True))
        self.assertEqual(plain, picked)

    def test_boxes_are_exactly_the_measure(self):
        for inner in self.INNERS:
            for line in (W.box_top(inner, title=f"{T.BOLD}t{T.RESET}"),
                         W.box_row(inner, "x" * 200),
                         W.box_bot(inner, tail="↓ more")):
                self.assertEqual(T.visible_len(line), inner + 4)

    def test_a_box_edge_holds_the_measure_against_a_title_that_does_not_fit(self):
        """The same rule, at the sizes where it has to do some work.

        Above, the title and tail always fit and the edge only has to count.
        A panel title is a project name and a tail is a scroll hint, so both
        can be longer than the box: every branch that trims them is reached
        only here, and an edge that overruns pushes the whole frame sideways
        on one line and nowhere else.
        """
        long_title = "a project name that is far too long to fit in this box"
        long_tail = "↓ a great deal more than there is room for"
        for inner in [6, 10] + self.INNERS:
            for title in ("", "t", long_title):
                for tail in ("", "↓ more", long_tail):
                    with self.subTest(inner=inner, title=len(title),
                                      tail=len(tail)):
                        self.assertEqual(
                            T.visible_len(W.box_top(inner, title, tail)),
                            inner + 4)
                        self.assertEqual(
                            T.visible_len(W.box_bot(inner, title, tail)),
                            inner + 4)


class Commands(unittest.TestCase):
    def test_chips_are_fixed_width_so_labels_line_up(self):
        for key in ("t", "O", "Esc", "q"):
            self.assertEqual(T.disp_width(T.strip_ansi(W.chip(key))), W.CHIP_W)

    BITS = [("f", "front"), ("k", "orphans"), ("c", "theme"),
            ("r", "refresh"), ("q", "quit")]

    def test_strip_always_keeps_the_way_out(self):
        for width in range(10, 60):
            strip = W.fit_strip(self.BITS, width)
            self.assertLessEqual(T.visible_len(strip), width)
            if strip:
                self.assertIn("quit", T.strip_ansi(strip))

    def test_strip_sheds_from_the_back_so_the_first_command_outlives_the_rest(self):
        """Which commands go, not just how many.

        The strip is ordered: the first pair is the one this screen is for
        and the last is the way out. Keeping the width and the tail is
        satisfied just as well by shedding from the front, which takes the
        command the user came for and leaves the ones they did not.
        """
        labels = [lab for _, lab in self.BITS]
        for width in range(10, 60):
            kept = [lab for lab in labels
                    if lab in T.strip_ansi(W.fit_strip(self.BITS, width))]
            if not kept:
                continue
            with self.subTest(width=width):
                self.assertIn(kept, [labels[:n] + labels[-1:]
                                     for n in range(len(labels))],
                              f"@{width} kept {kept}, which is not a run from "
                              f"the front plus the way out")

    def test_a_strip_that_fits_is_shown_whole(self):
        """Shedding is for strips that do not fit. One that does, at exactly
        the width it needs, has nothing to shed and a command dropped there
        is a command dropped for nothing."""
        whole = W.fit_strip(self.BITS, 999)
        need = T.visible_len(whole)
        self.assertEqual(W.fit_strip(self.BITS, need), whole)

    def test_panel_rows_are_exact_and_min_rows_pads(self):
        items = [("t", "rename all tabs", "rename"), ("q", "quit", "quit")]
        lines = W.panel(34, "Always", items, min_rows=5)
        self.assertEqual(len(lines), 7)  # top + 5 + bottom
        for line in lines:
            self.assertEqual(T.visible_len(line), 34)

    LABELLED = [("a", "quit every orphan"), ("b", "rename all the tabs"),
                ("c", "change this colour"), ("d", "close the window")]

    def test_a_panel_measured_for_its_longest_label_shows_them_all(self):
        """`longest_label` is how the desk decides a panel's width, and every
        row is padded to the measure afterwards, so a panel that cuts its
        labels is still a panel of exactly the right width with rows of
        exactly the right length. The only thing that says otherwise is the
        text a reader was supposed to be able to read.
        """
        widest = W.longest_label(self.LABELLED)
        for columns in (1, 2):
            width = columns * (W.CHIP_W + widest) + 2 * (columns - 1) + 4
            body = "\n".join(T.strip_ansi(ln) for ln in
                             W.panel(width, "Always", self.LABELLED,
                                     columns=columns))
            for _, label in self.LABELLED:
                with self.subTest(columns=columns, label=label):
                    self.assertIn(label, body,
                                  f"{columns}-column panel of {width} cut it")

    def test_a_borderless_panel_fits_the_width_it_was_given(self):
        """The narrow layout has no border to overrun, which is exactly why
        nothing else catches a row one column too wide: it is the terminal
        edge it runs into, not a frame."""
        for width in (W.TABLE_MIN, 45, 60):
            for line in W.flat_panel(width, "Always", self.LABELLED):
                with self.subTest(width=width):
                    self.assertLessEqual(T.visible_len(line), width)


class FrameAssembly(unittest.TestCase):
    """The whole screen, at every size, in every state it can reach."""

    SIZES = [(120, 40), (100, 30), (80, 24), (60, 16), (46, 20), (40, 12)]
    STATES = ["list", "none", "confirm", "color", "empty", "blocked", "expanded"]

    def desk(self):
        d = bare_desk()
        d.projects = [
            proj("other", "Clear Dark", [
                sess("window", "Audit codebase and improve UI/UX", 200, wid=1),
                sess("window", "監査 a second window 🚀", 90, wid=2),
                sess("window", "third", 10, wid=3),
                sess("window", "fourth, hidden by default", 5, wid=4),
                sess("bg", "vite", 90, pids=[7]),
            ]),
            proj("", "Basic", [sess("bg", "codex", 404, pids=[8])]),
            proj("acme-web", "Homebrew", [sess("window", "npm", 12, wid=5)]),
        ]
        d.mem = {"free_mb": 67, "swap_mb": "12347.06"}
        d.tracked, d.bg_all = 811, 2
        d.profiles = list(themes.PROFILE_ANSI)
        d.cursor, d.scroll, d.color_cursor = 1, 0, 0
        d.expanded, d.mode = set(), "list"
        d.message, d.pending, d.blocked, d.advice = "", None, "", ""
        d._armed_sessions = []
        return d

    def render(self, d, cols, rows):
        """The frame draw() would paint, from the code that paints it.

        This used to assemble the frame itself out of the same parts in the
        same order. A copy of the thing under test measures the copy: it had
        already drifted, missing the scroll hint _compose() puts on the bottom
        edge, so "every state fits every size" was checked against a screen
        the tool does not draw.
        """
        return d._compose(cols, rows)

    def in_state(self, state):
        d = self.desk()
        if state == "none":
            d.cursor = -1
        elif state == "confirm":
            d.pending, d.message = "kill_bg", "Quit 6 orphans on other, holding about 1.2G? " * 3
        elif state == "color":
            d.mode = "color"
        elif state == "empty":
            d.projects, d.cursor = [], -1
        elif state == "blocked":
            d.projects, d.cursor = [], -1
            d.blocked = "macOS hasn't authorised Terminal automation"
        elif state == "expanded":
            d.expanded = {"other"}
        return d

    def test_every_state_fits_every_size(self):
        for cols, rows in self.SIZES:
            for state in self.STATES:
                lines = self.render(self.in_state(state), cols, rows)
                for i, ln in enumerate(lines):
                    self.assertLessEqual(
                        T.visible_len(ln), cols,
                        f"{state}@{cols}x{rows} line {i + 1} overflows")
                self.assertLessEqual(len(lines), rows,
                                     f"{state}@{cols}x{rows} too tall")

    def test_boxed_rows_all_share_one_width(self):
        for cols, rows in self.SIZES:
            if not W.boxed(cols):
                continue
            for state in self.STATES:
                widths = {T.visible_len(ln)
                          for ln in self.render(self.in_state(state), cols, rows)
                          if T.strip_ansi(ln).startswith("│")}
                self.assertLessEqual(len(widths), 1,
                                     f"ragged rows {state}@{cols}: {widths}")

    def test_blocked_terminal_explains_itself(self):
        text = " ".join(T.strip_ansi(x)
                        for x in self.render(self.in_state("blocked"), 90, 24))
        self.assertIn("Can't read Terminal", text)
        self.assertNotIn("Nothing open right now", text)

    def test_the_way_out_of_a_blocked_desk_survives_the_panel(self):
        """This screen is one instruction, and the instruction did not fit.

        `AUTOMATION_FIX` is 65 columns and the panel's inner measure is 62,
        capped by `FRAME_MAX`, so widening the window does not help: it
        arrived as "... > Privacy & Security > Automat…" at 80, 90, 100 and
        120 columns alike. The word it lost was the name of the pane the
        reader has to go and find, on the one screen where nothing else on
        it is any use to them.
        """
        from workmap.drivers.apple_terminal import AUTOMATION_FIX
        for cols in (80, 90, 120):
            d = self.in_state("blocked")
            d.blocked_fix = AUTOMATION_FIX
            text = " ".join(T.strip_ansi(x) for x in self.render(d, cols, 24))
            with self.subTest(cols=cols):
                self.assertNotIn("…", text, "cut the instruction short")
                for word in AUTOMATION_FIX.rstrip(".").split():
                    self.assertIn(word, text, f"lost {word!r} at {cols}")

    def test_nameless_project_is_labelled_not_blank(self):
        text = " ".join(T.strip_ansi(x)
                        for x in self.render(self.desk(), 100, 30))
        self.assertIn(tui.UNNAMED, text)

    def test_selection_stays_on_screen_at_the_end_of_the_list(self):
        d = self.desk()
        d.cursor = len(d.projects) - 1
        body, spans = d._build_body(80)
        scroll = d._scroll_for(len(body), 4, spans)
        start, _ = spans[d.cursor]
        self.assertTrue(scroll <= start < scroll + 4)


class ContextSensitiveK(unittest.TestCase):
    """`k` means one thing at a time: this project, or everything."""

    def desk(self):
        d = bare_desk()
        d.projects = [proj("a", sessions=[sess(pids=[1], mb=10)]),
                      proj("b", sessions=[sess(pids=[2], mb=20)])]
        d.mem, d.tracked, d.bg_all = {}, 30, 2
        d.profiles, d.expanded = [], set()
        d.cursor, d.scroll, d.color_cursor = 0, 0, 0
        d.mode, d.message, d.pending, d.blocked = "list", "", None, ""
        d.advice = ""
        d._armed_sessions = []
        return d

    def test_selected_project_arms_only_that_project(self):
        d = self.desk()
        d._handle_list("k")
        self.assertEqual(d.pending, "kill_bg")
        self.assertEqual([s.pids for s in d._armed_sessions], [[1]])

    def test_no_selection_arms_everything(self):
        d = self.desk()
        d.cursor = -1
        d._handle_list("k")
        self.assertEqual(d.pending, "kill_bg_all")
        self.assertEqual([s.pids for s in d._armed_sessions], [[1], [2]])

    def test_confirm_kills_the_armed_set_not_a_fresh_scan(self):
        d = self.desk()
        d._handle_list("k")
        armed = list(d._armed_sessions)
        with mock.patch.object(
                actions, "kill_sessions",
                return_value={"sessions": 1, "pids": 1, "mb": 10}) as ks, \
             mock.patch.object(d, "refresh_data"):
            d._confirm_pending()
        ks.assert_called_once()
        self.assertEqual(ks.call_args.args[0], armed)

    def test_cancelling_kills_nothing(self):
        d = self.desk()
        d._handle_list("k")
        with mock.patch.object(actions, "kill_sessions",
                               side_effect=AssertionError("must not kill")):
            d._handle_list("n")
        self.assertIsNone(d.pending)

    def test_the_key_that_fires_the_kill_is_the_one_that_is_tested(self):
        """Every other test called _confirm_pending() directly, so the routing
        between the keystroke and the kill was executed by nothing. It is the
        only keystroke in the tool that sends a signal."""
        for key in ("y", "Y", "\r", "\n"):
            with self.subTest(key=key):
                d = self.desk()
                d._handle_list("k")
                armed = list(d._armed_sessions)
                with mock.patch.object(
                        actions, "kill_sessions",
                        return_value={"sessions": 1, "pids": 1, "mb": 10}) as ks, \
                     mock.patch.object(d, "refresh_data"):
                    d._handle_list(key)
                ks.assert_called_once()
                self.assertEqual(ks.call_args.args[0], armed)

    def test_no_other_key_answers_the_question(self):
        """The prompt is modal. Anything that is not yes or no leaves it up
        and signals nothing."""
        for key in ("x", "t", "O", "q", "f", " ", "left"):
            with self.subTest(key=key):
                d = self.desk()
                d._handle_list("k")
                with mock.patch.object(
                        actions, "kill_sessions",
                        side_effect=AssertionError(f"{key!r} killed")):
                    d._handle_list(key)
                self.assertEqual(d.pending, "kill_bg", f"{key!r} cleared it")

    def test_what_was_typed_before_the_question_is_not_an_answer(self):
        """A paste is one burst of bytes: `s` arms and the Return that ends
        any pasted command line says yes, with nobody having read the
        prompt."""
        import os
        read_fd, write_fd = os.pipe()
        self.addCleanup(os.close, read_fd)
        d = self.desk()
        d._fd = read_fd
        os.write(write_fd, b"y\n")
        os.close(write_fd)
        d._handle_list("k")
        self.assertEqual(os.read(read_fd, 16), b"",
                         "the queued answer survived the prompt going up")

    def test_never_offers_both_meanings_of_k_at_once(self):
        d = self.desk()
        for cursor in (0, -1):
            d.cursor = cursor
            keys = [k for k, *_ in d.always_items()]
            if cursor >= 0:
                keys += [k for k, *_ in d.project_items(d.current())]
            self.assertEqual(keys.count("k"), 1, f"cursor={cursor}: {keys}")

    def test_moving_the_cursor_disarms_a_pending_confirm(self):
        d = self.desk()
        d._handle_list("k")
        d._handle_list("down")
        self.assertIsNone(d.pending)


class WhenAKeyCannotDoWhatItSays(unittest.TestCase):
    """Every key that can decline to act, and what it says when it does.

    A key that quietly does nothing is the worst answer the desk can give:
    the user cannot tell it from a key that worked, or from a desk that has
    stopped responding, and the next thing they do is press it again.
    """

    def desk(self):
        """A project with an orphan and no window: `window_ids` is derived
        from the sessions, so this is what one really looks like once the
        window that started it has been closed."""
        d = bare_desk()
        d.projects = [proj("acme-web", "Ocean",
                           [sess("bg", "vite", 90, pids=[7])])]
        self.assertEqual(d.projects[0].window_ids, [])
        d.mem, d.tracked, d.bg_all = {}, 90, 1
        d.profiles, d.expanded = ["Ocean"], set()
        d.cursor, d.scroll, d.color_cursor = 0, 0, 0
        d.mode, d.message, d.pending, d.blocked = "list", "", None, ""
        d.advice = ""
        d._armed_sessions = []
        return d

    def test_a_project_with_no_windows_is_told_so_by_every_key_that_needs_one(self):
        for key in ("f", "o", "w", "F"):
            with self.subTest(key=key):
                d = self.desk()
                d._handle_list(key)
                self.assertTrue(d.message,
                                f"{key!r} did nothing and said nothing")
                self.assertIn("acme-web", d.message,
                              f"{key!r} did not say which project")

    def test_a_key_that_rewrites_terminals_settings_says_so_and_still_reports(self):
        """Picked up once for the whole keypress rather than inside `t`, `o`
        and `O` separately, and appended rather than substituted: pressing `t`
        has to keep telling you how many windows it renamed."""
        d = bare_desk()
        d.projects = [proj("acme-web", "Ocean",
                           [sess("window", "claude", 90, wid=11)])]
        d.mem, d.tracked, d.bg_all = {}, 90, 0
        d.profiles, d.expanded = ["Ocean"], set()
        d.cursor, d.scroll, d.color_cursor = 0, 0, 0
        d.mode, d.message, d.pending, d.blocked = "list", "", None, ""
        d.advice = ""
        d._armed_sessions = []
        with mock.patch.object(tui.actions, "retitle_all", return_value=3), \
             mock.patch.object(tui.actions, "take_title_notice",
                               return_value="Terminal's titles changed"), \
             mock.patch.object(d, "refresh_data"):
            d._handle_key("t")
        said = T.strip_ansi(d.message)
        self.assertIn("3", said, "stopped saying what the key actually did")
        self.assertIn("Terminal's titles changed", said)

    def test_O_says_when_macos_would_not_let_the_windows_move(self):
        """`O` lays out every project and is a separate branch from `o`, with
        its own message. Testing one and not the other is how the desk came to
        have two ways of saying the same thing and only one of them true."""
        d = bare_desk()
        d.projects = [proj("acme-web", "Ocean",
                           [sess("window", "claude", 90, wid=11)]),
                      proj("api", "Grass",
                           [sess("window", "shell", 50, wid=21)])]
        d.mem, d.tracked, d.bg_all = {}, 140, 0
        d.profiles, d.expanded = ["Ocean", "Grass"], set()
        d.cursor, d.scroll, d.color_cursor = -1, 0, 0
        d.mode, d.message, d.pending, d.blocked = "list", "", None, ""
        d.advice = ""
        d._armed_sessions = []
        with mock.patch.object(tui.actions, "organize_all",
                               return_value={"ok": True, "projects": 2,
                                             "windows": 2, "placed": 0,
                                             "stuck": 2}), \
             mock.patch.object(d, "refresh_data"):
            d._handle_list("O")
        said = T.strip_ansi(d.message)
        self.assertIn("2 projects", said, "stopped saying what it laid out")
        self.assertIn("System Settings", said)

    def test_O_says_only_what_it_did_when_everything_moved(self):
        d = bare_desk()
        d.projects = [proj("acme-web", "Ocean",
                           [sess("window", "claude", 90, wid=11)])]
        d.mem, d.tracked, d.bg_all = {}, 90, 0
        d.profiles, d.expanded = ["Ocean"], set()
        d.cursor, d.scroll, d.color_cursor = -1, 0, 0
        d.mode, d.message, d.pending, d.blocked = "list", "", None, ""
        d.advice = ""
        d._armed_sessions = []
        with mock.patch.object(tui.actions, "organize_all",
                               return_value={"ok": True, "projects": 1,
                                             "windows": 1, "placed": 1,
                                             "stuck": 0}), \
             mock.patch.object(d, "refresh_data"):
            d._handle_list("O")
        said = T.strip_ansi(d.message)
        self.assertIn("1 project", said)
        self.assertNotIn("macOS", said)

    def test_o_says_when_macos_would_not_let_the_windows_move(self):
        """The quietest failure in the tool. `o` painted, retitled and
        reported a layout while every window stayed where it was, because
        macOS tiling accepts `set bounds` and discards it without an error.
        The desk can only know by being told, so it has to say so when it is."""
        d = bare_desk()
        d.projects = [proj("acme-web", "Ocean",
                           [sess("window", "claude", 90, wid=11),
                            sess("window", "vite", 90, wid=12)])]
        d.mem, d.tracked, d.bg_all = {}, 90, 0
        d.profiles, d.expanded = ["Ocean"], set()
        d.cursor, d.scroll, d.color_cursor = 0, 0, 0
        d.mode, d.message, d.pending, d.blocked = "list", "", None, ""
        d.advice = ""
        d._armed_sessions = []
        with mock.patch.object(tui.actions, "organize_project",
                               return_value={"ok": True, "windows": 2,
                                             "placed": 0, "stuck": 2}), \
             mock.patch.object(d, "refresh_data"):
            d._handle_list("o")
        said = T.strip_ansi(d.message)
        self.assertIn("0 of 2 windows", said)
        self.assertIn("System Settings", said)

    def test_nothing_anywhere_to_quit_is_said_rather_than_armed(self):
        """`k` with no selection means every project. With nothing running
        loose it must not arm a confirmation over an empty list, which
        would ask the reader to approve quitting nothing."""
        d = self.desk()
        d.projects[0].sessions = []
        d.cursor = -1
        d._handle_list("k")
        self.assertIsNone(d.pending, "armed a kill with nothing to kill")
        self.assertTrue(d.message)
        self.assertIn("nothing", d.message.lower())


class WhyTheServersAreStillUp(unittest.TestCase):
    """`s` asks a separate tool to bring a project's servers down, then
    quits what is left. The tool is optional, so the half that ran and the
    half that did not have to be told apart on screen: "Quit 3 orphans" on
    its own reads as success for both.
    """

    def desk(self):
        d = bare_desk()
        d.projects = [proj("acme-web", "Ocean",
                           [sess("bg", "vite", 90, pids=[7])])]
        d.mem, d.tracked, d.bg_all = {}, 90, 1
        d.profiles, d.expanded = ["Ocean"], set()
        d.cursor, d.scroll, d.color_cursor = 0, 0, 0
        d.mode, d.message, d.pending, d.blocked = "list", "", None, ""
        d.advice = ""
        d._armed_sessions = []
        return d

    # How the server manager can end, as the shell reports it. The reasons
    # themselves are not written here: `stop_project_stack` derives them, and
    # a list of reasons copied into a test is a list that stops matching the
    # code the first time somebody adds one. A hand-written list did exactly
    # that here, and left out `actions.py`'s own fallback string, which was
    # the one that reached the screen naming the tool.
    ENDINGS = {
        "not installed": FileNotFoundError(),
        "took too long": subprocess.TimeoutExpired("devstack", 60),
        "failed with a message": subprocess.CompletedProcess(
            [], 1, stdout="", stderr="cannot connect to the daemon"),
        "failed silently": subprocess.CompletedProcess([], 1, stdout="",
                                                       stderr=""),
    }

    def message_for(self, ending):
        """Through the real `stop_project_stack`, not around it."""
        d = self.desk()
        d.pending = "stop"
        outcome = self.ENDINGS[ending] if isinstance(ending, str) else ending
        kw = ({"side_effect": outcome} if isinstance(outcome, BaseException)
              else {"return_value": outcome})
        with mock.patch.object(actions.subprocess, "run", **kw), \
             mock.patch.object(actions, "kill_sessions",
                               return_value={"sessions": 3, "pids": 3, "mb": 90}), \
             mock.patch.object(d, "refresh_data"):
            d._confirm_pending()
        return d.message

    def test_each_way_it_can_fail_reads_differently(self):
        said = {k: self.message_for(k) for k in self.ENDINGS}
        self.assertEqual(len(set(said.values())), len(self.ENDINGS),
                         f"two failures read alike: {said}")

    def test_none_of_them_name_a_tool_the_reader_never_installed(self):
        """workmap does not ship `devstack` and the README calls it a
        separate tool. Naming it sends the reader looking for something in
        workmap that is not there.

        The one ending exempt from this is a message the tool itself wrote:
        its own diagnostic is the useful thing and workmap passes it through
        as it stands. Everything workmap composes has to be its own words.
        """
        for ending in self.ENDINGS:
            if ending == "failed with a message":
                continue
            with self.subTest(ending=ending):
                self.assertNotIn("devstack", self.message_for(ending).lower())

    def test_a_message_from_the_tool_is_passed_through_as_it_stands(self):
        said = self.message_for("failed with a message")
        self.assertIn("cannot connect to the daemon", said)

    def test_the_orphans_that_were_quit_are_still_counted(self):
        """The servers failing is not a reason to stop reporting the half
        that worked."""
        for ending in self.ENDINGS:
            with self.subTest(ending=ending):
                self.assertIn("3 orphans", self.message_for(ending))

    def test_success_says_both_halves_happened(self):
        """Not just that the word "server" is in it: "no servers to stop" has
        that too, and so does every failure above. What has to be there is
        the claim that they were stopped."""
        said = self.message_for(
            subprocess.CompletedProcess([], 0, stdout="", stderr=""))
        self.assertIn("Stopped the servers", said)
        self.assertIn("3 orphans", said)
        for ending in self.ENDINGS:
            self.assertNotEqual(said, self.message_for(ending))


class ThePromptAgreesWithWhatGetsKilled(unittest.TestCase):
    """The last thing between a person and SIGKILL is what this panel says.

    The existing checks used a desk of one pid per project, so "name five and
    count the rest" was pinned only by a documentation screenshot with two
    processes on it, and a preview that named the session label instead of
    each pid's real command looked identical to one that did not.
    """

    def desk(self):
        d = bare_desk()
        d.projects = [
            proj("acme-web", sessions=[
                # A live window with processes of its own. It carries pids on
                # purpose: with an empty list, arming every session and arming
                # only the orphans produce the same pids, and every check
                # below passes against either.
                sess("window", "claude", 500, wid=11, pids=[601, 602]),
                self.bg("npm dev:web", 90, {701: "npm run dev:web"}),
                self.bg("npm dev:api", 80, {702: "npm run dev:api",
                                            703: "esbuild --watch",
                                            704: "node server.js",
                                            705: "node worker.js",
                                            706: "node cron.js"}),
            ]),
            proj("api", sessions=[
                sess("window", "shell", 40, wid=21, pids=[651]),
                self.bg("vite", 70, {801: "node vite"}),
            ]),
        ]
        d.mem, d.tracked, d.bg_all = {}, 740, 3
        d.profiles, d.expanded = [], set()
        d.cursor, d.scroll, d.color_cursor = 0, 0, 0
        d.mode, d.message, d.pending, d.blocked = "list", "", None, ""
        d.advice = ""
        d._armed_sessions = []
        return d

    @staticmethod
    def bg(label, mb, cmds):
        s = sess("bg", label, mb, pids=sorted(cmds))
        s.cmds = dict(cmds)
        return s

    def preview(self, d):
        return [T.strip_ansi(x) for x in d._armed_preview(70)]

    def test_a_live_window_is_never_armed_by_the_kill_key(self):
        d = self.desk()
        d._handle_list("k")
        armed = [p for s in d._armed_sessions for p in s.pids]
        self.assertNotIn(11, armed)
        self.assertEqual(armed, [701, 702, 703, 704, 705, 706])

    def test_the_prompt_names_five_processes_and_counts_the_rest(self):
        """The footer cannot scroll, so it stops at five and says how many
        it did not name, and where the whole list is."""
        d = self.desk()
        d._handle_list("k")
        named = [ln for ln in self.preview(d) if ln.strip()]
        pids = [ln.split()[0] for ln in named if ln.split()[0].isdigit()]
        self.assertEqual(pids, ["701", "702", "703", "704", "705"])
        self.assertIn("+1 more", named[-1])
        self.assertIn("workmap kill -n", named[-1],
                      "it has to say where the rest of the list is")

    def test_nothing_is_hidden_when_everything_fits(self):
        d = self.desk()
        d.cursor = 1                       # `api`, one process
        d._handle_list("k")
        joined = " ".join(self.preview(d))
        self.assertIn("801", joined)
        self.assertNotIn("more", joined)

    def test_the_prompt_shows_each_process_own_command_not_the_label(self):
        """Six processes all reading "npm dev:api" is a list nobody can use
        to decide anything."""
        d = self.desk()
        d._handle_list("k")
        joined = " ".join(self.preview(d))
        for cmd in ("npm run dev:web", "npm run dev:api", "esbuild --watch"):
            self.assertIn(cmd, joined)

    def test_the_question_counts_orphans_and_the_list_names_processes(self):
        """Two different numbers on purpose: an orphan is a tree, and the
        list underneath is every process in it. The question has to match the
        sessions armed, and the list has to match their pids, or one of the
        two is describing something that will not happen."""
        d = self.desk()
        d._handle_list("k")
        self.assertIn("2 orphans", T.strip_ansi(d.message))
        self.assertEqual(len(d._armed_sessions), 2)
        self.assertEqual(sum(len(s.pids) for s in d._armed_sessions), 6)
        self.assertIn("170M", T.strip_ansi(d.message))

    def test_what_is_named_is_exactly_what_is_signalled(self):
        """A prompt that lists one set and a call that takes another is the
        failure this whole panel exists to prevent."""
        d = self.desk()
        d._handle_list("k")
        shown = {int(ln.split()[0]) for ln in self.preview(d)
                 if ln.split() and ln.split()[0].isdigit()}
        with mock.patch.object(
                actions, "kill_sessions",
                return_value={"sessions": 3, "pids": 6, "mb": 170}) as ks, \
             mock.patch.object(d, "refresh_data"):
            d._handle_list("y")
        passed = [p for s in ks.call_args.args[0] for p in s.pids]
        self.assertEqual(passed, [701, 702, 703, 704, 705, 706])
        self.assertTrue(shown <= set(passed),
                        "the prompt named a process the kill will not touch")

    def test_arming_a_second_time_does_not_inherit_the_first_list(self):
        d = self.desk()
        d._handle_list("k")            # acme-web: six processes
        d._handle_list("n")
        d.cursor = 1
        d._handle_list("k")            # api: one
        self.assertEqual([p for s in d._armed_sessions for p in s.pids], [801])

    def test_arming_after_a_kill_does_not_inherit_the_list_it_just_killed(self):
        """Confirming leaves the armed list where it was, so this is the path
        where a stale one could be re-offered: the second prompt would name
        processes that were signalled a moment ago and are already gone."""
        d = self.desk()
        d._handle_list("k")
        with mock.patch.object(
                actions, "kill_sessions",
                return_value={"sessions": 2, "pids": 6, "mb": 170}), \
             mock.patch.object(d, "refresh_data"):
            d._handle_list("y")
        d.cursor = 1
        d._handle_list("k")
        self.assertEqual([p for s in d._armed_sessions for p in s.pids], [801])
        joined = " ".join(self.preview(d))
        for dead in ("701", "702", "706"):
            self.assertNotIn(dead, joined,
                             "the prompt named a process already killed")

    def test_a_key_that_is_not_an_answer_neither_kills_nor_dismisses(self):
        d = self.desk()
        d._handle_list("k")
        with mock.patch.object(actions, "kill_sessions",
                               side_effect=AssertionError("must not kill")):
            for key in ("x", "k", "s", "t", "1", "Y".lower()[:0] or "z"):
                d._handle_list(key)
        self.assertEqual(d.pending, "kill_bg", "the question went away")

    def test_the_stop_key_arms_the_same_set_it_will_bring_down(self):
        """`s` names a set and then hands a project *name* to
        stop_project_stack, which works the set out again. Nothing forced the
        two derivations to agree, so the prompt could name the agent in the
        live window while the kill correctly took the dev server. No extra
        process dies; what breaks is the consent."""
        d = self.desk()
        d.cursor = 1                       # not the first project on the desk
        d._handle_list("s")
        self.assertEqual(d.pending, "stop")
        armed = [p for s in d._armed_sessions for p in s.pids]
        self.assertEqual(armed, [801])
        self.assertNotIn(651, armed, "a live window was named on the prompt")
        self.assertIn("1 orphan", T.strip_ansi(d.message))
        with mock.patch.object(
                actions, "stop_project_stack",
                return_value={"servers_stopped": True, "reason": "",
                              "background": {"sessions": 1}}) as stop, \
             mock.patch.object(d, "refresh_data"):
            d._handle_list("y")
        self.assertEqual(stop.call_args.args[0], "api",
                         "brought down a project other than the one named")
        acted = [s for s in d.projects[1].sessions if s.kind == "bg"]
        self.assertEqual([p for s in acted for p in s.pids], armed,
                         "the prompt and the stop derive different sets")

    def test_the_kill_all_prompt_counts_every_project(self):
        d = self.desk()
        d.cursor = -1
        d._handle_list("k")
        self.assertEqual(d.pending, "kill_bg_all")
        self.assertIn("3 orphans", T.strip_ansi(d.message))
        self.assertIn("every project", T.strip_ansi(d.message))
        self.assertEqual([p for s in d._armed_sessions for p in s.pids],
                         [701, 702, 703, 704, 705, 706, 801])


class ScrollingKeepsThePlaceItIsShowing(unittest.TestCase):
    """A project with more sessions than the viewport has lines."""

    def desk(self, expanded=True):
        d = bare_desk()
        big = proj("acme-web", "Ocean", [sess("window", "claude", 500, wid=1)]
                   + [sess("bg", f"astro {i}", 100, pids=[9000 + i])
                      for i in range(20)])
        d.projects = [proj("first", "Ocean", [sess("window", "x", 10, wid=9)]),
                      big]
        d.mem, d.tracked, d.bg_all = {}, 2500, 20
        d.profiles = []
        d.expanded = {"acme-web"} if expanded else set()
        d.cursor, d.scroll, d.color_cursor = 1, 0, 0
        d.mode, d.message, d.pending = "list", "", None
        d.blocked, d.blocked_fix, d.advice = "", "", ""
        d._armed_sessions = []
        return d

    def test_the_selected_project_is_still_named_on_screen(self):
        """It used to scroll the name, the theme and the total off the top so
        the project's *last* session could be visible: you were reading rows
        belonging to something the screen no longer named."""
        for cols in (80, 44):
            with self.subTest(cols=cols):
                frame = [T.strip_ansi(l) for l in self.desk()._compose(cols, 20)]
                self.assertTrue(any("acme-web" in l for l in frame),
                                "the selected project's own row scrolled away")

    @staticmethod
    def scroll_hint(frame):
        """The "↓ more" that says the list continues past the viewport, as
        opposed to the "+N more" that says a project has collapsed rows."""
        return [l for l in frame if "↓ more" in l or "↑ more" in l]

    def test_a_list_that_continues_says_so_at_every_width(self):
        """The hint rides the bottom edge, and a narrow terminal has none."""
        for cols in (80, 44):
            with self.subTest(cols=cols):
                frame = [T.strip_ansi(l) for l in self.desk()._compose(cols, 20)]
                self.assertTrue(self.scroll_hint(frame),
                                "nothing said the list continues")

    def test_a_list_that_fits_says_nothing(self):
        for cols in (80, 44):
            with self.subTest(cols=cols):
                frame = [T.strip_ansi(l)
                         for l in self.desk(expanded=False)._compose(cols, 40)]
                self.assertEqual(self.scroll_hint(frame), [])


class TheWidthModelInDetail(unittest.TestCase):
    """Each rule in `_char_w`, on a character that exercises only that rule.

    The three cases at the top of this file are a real CJK string, a real
    emoji and a precomposed "é", and between them they never reach the
    combining-mark branch, the fullwidth branch or the control branch. Every
    tab title in the tool goes through this, and a wrong answer skews the
    column the eye follows down the page.
    """

    def test_a_combining_mark_takes_no_column_of_its_own(self):
        """Decomposed, not precomposed: "e" then U+0301 is two codepoints
        drawn in one column, and "é" as a single codepoint never asks."""
        self.assertEqual(T.disp_width("é"), 1)
        self.assertEqual(T.disp_width("à́̂"), 1)

    def test_a_fullwidth_form_takes_two(self):
        """East Asian Width F, which is a different class from the W that
        ordinary CJK gets and was reached by nothing."""
        self.assertEqual(T.disp_width("ＡＢ"), 4)   # ＡＢ
        self.assertEqual(T.disp_width("監査"), 4)   # 監査, class W

    def test_a_control_character_takes_none(self):
        self.assertEqual(T.disp_width("\x00\x1b\x7f"), 0)
        self.assertEqual(T.disp_width("a\x7fb"), 2)

    def test_a_tilde_is_one_column_and_del_is_none(self):
        """They are next to each other in the table, so a boundary moved by
        one swaps the answers for both."""
        self.assertEqual(T.disp_width("~"), 1)
        self.assertEqual(T.disp_width("\x7f"), 0)

    def test_the_emoji_everyone_recognises_takes_two(self):
        """Named characters, so a reader can check the answer by looking.

        It pins the answer and not the route: each of these is both W or F
        in the East Asian Width table and inside the emoji range below it,
        so either branch on its own would get them right. The two tests
        after it are the ones that reach the range, and they have to find
        their characters rather than name them.
        """
        for ch in ("\U0001F680", "\U0001F300", "\U0001F004", "\U0001FA79"):
            with self.subTest(char=hex(ord(ch))):
                self.assertEqual(T.disp_width(ch), 2)

    def emoji_the_table_calls_narrow(self, lo, hi):
        """Symbols in a range that only the emoji fallback makes wide.

        Which ones they are depends on the interpreter's Unicode version, so
        they are found rather than written down. A character hardcoded here
        was W on 3.9 and on 3.14, and the test that named the fallback never
        reached it: deleting the whole range left the suite green.

        Unassigned codepoints are excluded, and that is the point of the
        filter rather than tidiness. The last Neutral codepoint in each range
        is U+1FAFF, which has no character at all. Picking it would pin the
        numeric end of the range, so tightening the fallback to stop claiming
        two columns for codepoints that do not exist yet, which is a better
        rule than the one shipped, would turn the suite red.
        """
        found = [o for o in range(lo, hi + 1)
                 if unicodedata.east_asian_width(chr(o)) not in ("W", "F")
                 and unicodedata.category(chr(o)) == "So"]
        self.assertTrue(
            found,
            f"no assigned symbol in {hex(lo)}..{hex(hi)} is Neutral under "
            f"Unicode {unicodedata.unidata_version}, so the emoji range in "
            f"_char_w is now dead and should be deleted rather than left to "
            f"rot")
        return found

    def test_an_emoji_the_width_table_calls_narrow_still_takes_two(self):
        """The fallback's whole reason for being. Terminal draws these two
        columns wide whatever the table says, and a tab title carrying one
        skews every column to its right."""
        found = self.emoji_the_table_calls_narrow(0x1F300, 0x1FAFF)
        for o in (found[0], found[len(found) // 2], found[-1]):
            with self.subTest(char=hex(o), name=unicodedata.name(chr(o))):
                self.assertEqual(T.disp_width(chr(o)), 2)

    def test_a_recent_emoji_past_the_older_block_still_takes_two(self):
        """U+1FA00 and up were added after Unicode 13, so a range that stops
        short of them measures a modern emoji as one column."""
        found = self.emoji_the_table_calls_narrow(0x1FA00, 0x1FAFF)
        for o in (found[0], found[-1]):
            with self.subTest(char=hex(o), name=unicodedata.name(chr(o))):
                self.assertEqual(T.disp_width(chr(o)), 2)

    def test_an_ordinary_letter_takes_one(self):
        self.assertEqual(T.disp_width("workmap"), 7)

    def test_a_zero_width_cell_is_empty_rather_than_an_ellipsis(self):
        """A column with no room left has to disappear, not spend its one
        remaining place saying there was something there."""
        self.assertEqual(T.cell("anything", 0), "")
        self.assertEqual(T.cell("anything", -3), "")

    def test_a_one_column_cell_is_exactly_one_column(self):
        self.assertEqual(T.disp_width(T.cell("anything", 1)), 1)

    def test_the_ansi_pattern_matches_a_private_mode_sequence(self):
        """`\\033[?25l` hides the cursor and is written on every frame. Left
        in, it is counted as five columns of text that are not there."""
        self.assertEqual(T.strip_ansi("\033[?25la\033[?25h"), "a")
        self.assertEqual(T.visible_len("\033[?25lab"), 2)


class ReadingAKey(unittest.TestCase):
    """The escape sequences, which are the only keys that arrive as more
    than one byte and the only ones that can be told apart wrongly."""

    def key_for(self, seq, more=True):
        d = bare_desk()
        d._fd = 0
        reads = [seq[:1], seq[1:]]
        with mock.patch.object(tui.os, "read", side_effect=reads), \
             mock.patch.object(tui.select, "select",
                               return_value=(([0], [], []) if more
                                             else ([], [], []))):
            return d._read_key()

    def test_the_arrows_are_not_swapped(self):
        """Up reported as down walks the selection the other way, and the
        selection is what `k` acts on."""
        self.assertEqual(self.key_for(b"\x1b[A"), "up")
        self.assertEqual(self.key_for(b"\x1b[B"), "down")
        self.assertEqual(self.key_for(b"\x1b[C"), "right")
        self.assertEqual(self.key_for(b"\x1b[D"), "left")

    def test_escape_on_its_own_is_escape(self):
        self.assertEqual(self.key_for(b"\x1b", more=False), "esc")

    def test_an_ordinary_key_arrives_as_itself(self):
        self.assertEqual(self.key_for(b"k"), "k")
        self.assertEqual(self.key_for(b"q"), "q")


class TheLoopThatDispatchesEveryKeypress(unittest.TestCase):
    """Which handler a key reaches, and what makes the loop stop.

    Routing by mode matters more than it looks: in the colour picker the
    ordinary list keys are not meant to be live, and `k` is one of them.
    """

    def drive(self, keys, mode="list"):
        d = bare_desk()
        d.projects, d.mode = [], mode
        d.message, d.pending, d.blocked, d.advice, d.held = "", None, "", "", ""
        d._armed_sessions = []
        d._fd = 0
        d._old = None
        seen = {"list": [], "color": []}

        def to_list(key):
            seen["list"].append(key)
            return key != "q"

        def to_color(key):
            seen["color"].append(key)
            return key != "q"

        pressed = list(keys)

        def next_key():
            if not pressed:
                raise KeyboardInterrupt
            return pressed.pop(0)

        with mock.patch.object(d, "_handle_list", side_effect=to_list), \
             mock.patch.object(d, "_handle_color", side_effect=to_color), \
             mock.patch.object(d, "_read_key", side_effect=next_key), \
             mock.patch.object(d, "draw", return_value=[]), \
             mock.patch.object(d, "refresh_data"), \
             mock.patch.object(tui.termios, "tcgetattr", return_value=None), \
             mock.patch.object(tui.termios, "tcsetattr"), \
             mock.patch.object(tui.tty, "setcbreak"), \
             mock.patch.object(tui.sys, "stdout", io.StringIO()):
            d.run()
        return seen

    def test_list_keys_go_to_the_list_handler(self):
        seen = self.drive(["r", "t"])
        self.assertEqual(seen["list"], ["r", "t"])
        self.assertEqual(seen["color"], [])

    def test_colour_picker_keys_do_not_reach_the_list_handler(self):
        """`k` in the colour picker would arm a kill from a screen that is
        asking which colour you want."""
        seen = self.drive(["k", "j"], mode="color")
        self.assertEqual(seen["color"], ["k", "j"])
        self.assertEqual(seen["list"], [])

    def test_a_handler_saying_stop_stops_the_loop(self):
        """Otherwise `q` redraws and asks again, and the only way out of a
        full-screen program is to close the window it is running in."""
        seen = self.drive(["q", "r"])
        self.assertEqual(seen["list"], ["q"])

    def test_the_real_handler_is_the_one_that_says_stop_on_q(self):
        """The test above replaces `_handle_list` with `key != "q"`, so the
        stub is what knows q quits. That is the whole exit, and nothing was
        asking the code about it.

        Ctrl-C is here because a full-screen program has taken the terminal
        over: the shell will not see it, and the loop is the only thing that
        can act on it.
        """
        d = bare_desk()
        d.projects, d.mode = [], "list"
        d.message, d.pending, d.blocked, d.advice, d.held = "", None, "", "", ""
        d._armed_sessions = []
        for key in ("q", "Q", "\x03"):
            with self.subTest(key=repr(key)):
                self.assertFalse(d._handle_list(key), f"{key!r} did not quit")
        for key in ("r", "esc", "up", "down", "x"):
            with self.subTest(key=key):
                self.assertTrue(d._handle_list(key),
                                f"{key!r} ended the session")

    def test_a_confirmation_swallows_q_rather_than_quitting_under_it(self):
        """Modal means modal. Leaving while a kill is armed and unanswered
        would be the one keystroke that resolves a confirmation by walking
        away from it."""
        d = bare_desk()
        d.projects, d.mode = [], "list"
        d.message, d.blocked, d.advice, d.held = "", "", "", ""
        d.pending, d._armed_sessions = "kill_bg_all", []
        self.assertTrue(d._handle_list("q"), "quit out of an armed kill")
        self.assertEqual(d.pending, "kill_bg_all")


class TheCursorAfterARefresh(unittest.TestCase):
    def desk_of(self, *names):
        d = bare_desk()
        d.projects = [proj(n, sessions=[sess("bg", "x", 1, pids=[i + 1])])
                      for i, n in enumerate(names)]
        d.mem, d.tracked, d.bg_all = {}, 0, 0
        d.profiles, d.expanded = [], set()
        d.cursor, d.scroll, d.color_cursor = 0, 0, 0
        d.mode, d.message, d.pending, d.blocked = "list", "", None, ""
        d.advice, d.held = "", ""
        d._armed_sessions = []
        return d

    def refreshed(self, before, after, cursor):
        d = self.desk_of(*before)
        d.cursor = cursor
        new = [proj(n, sessions=[sess("bg", "x", 1, pids=[9])]) for n in after]
        with mock.patch.object(tui.scan, "build_projects", return_value=new), \
             mock.patch.object(tui.terminal, "terminal_status",
                               return_value={"ok": True, "reason": "",
                                             "fix": ""}), \
             mock.patch.object(tui.procs, "mem_summary", return_value={}), \
             mock.patch.object(tui.terminal, "list_profiles", return_value=[]), \
             mock.patch.object(tui.terminal, "unsupported_host",
                               return_value=""):
            d.refresh_data()
        return d

    def test_it_stays_on_the_project_you_had_selected(self):
        """`r` is pressed with a project picked and `k` about to be pressed.
        Landing on a neighbour aims the next keystroke at another project."""
        d = self.refreshed(["a", "b", "c"], ["a", "b", "c"], cursor=2)
        self.assertEqual(d.current().name, "c")

    def test_it_follows_the_project_when_the_desk_reorders(self):
        d = self.refreshed(["a", "b", "c"], ["c", "a", "b"], cursor=2)
        self.assertEqual(d.current().name, "c")

    def test_a_project_that_has_gone_does_not_leave_the_cursor_past_the_end(self):
        d = self.refreshed(["a", "b", "c"], ["a"], cursor=2)
        self.assertTrue(d.cursor < len(d.projects))
        self.assertEqual(d.current().name, "a")

    def test_no_selection_stays_no_selection(self):
        d = self.refreshed(["a", "b"], ["a", "b"], cursor=-1)
        self.assertEqual(d.cursor, -1)
        self.assertIsNone(d.current())


class TheColourTable(unittest.TestCase):
    """Three views of one table, and the ways they can stop agreeing."""

    def test_the_swatch_every_unknown_profile_falls_back_to_is_there(self):
        """`Project.to_dict` reads `PROFILE_SWATCHES["Basic"]` directly as its
        default, so losing that one key is a KeyError on every project whose
        Terminal profile is not in the table, which is every custom one
        anybody has made."""
        self.assertIn("Basic", themes.PROFILE_SWATCHES)
        drawn = proj("x", profile="A Profile Nobody Has Heard Of").to_dict()
        self.assertEqual(drawn["swatch"], themes.PROFILE_SWATCHES["Basic"])

    def test_every_colour_it_hands_out_has_a_swatch(self):
        """`ASSIGN_ORDER` is what a project with no chosen colour gets. A
        name in it with no swatch draws that project as the fallback, so two
        projects that were meant to look different do not."""
        for name in themes.ASSIGN_ORDER:
            self.assertIn(name, themes.PROFILE_SWATCHES, name)

    def test_no_swatch_draws_its_text_in_its_own_background(self):
        for name, swatch in themes.PROFILE_SWATCHES.items():
            with self.subTest(profile=name):
                self.assertNotEqual(swatch["fg"], swatch["bg"])

    def test_every_swatch_has_all_three_parts(self):
        for name, swatch in themes.PROFILE_SWATCHES.items():
            with self.subTest(profile=name):
                self.assertEqual(sorted(swatch), ["bg", "fg", "rail"])


class WhatPressingYActuallyDoes(unittest.TestCase):
    """Arming is checked above. This is the step after it.

    Which sessions reach `kill_sessions`, under what reason, and whether a
    signal is sent at all. Every mutation here leaves the prompt, the key and
    the message the reader ends up looking at exactly as they were, so none
    of them is visible from the screen.
    """

    @staticmethod
    def bg(label, mb, cmds):
        s = sess("bg", label, mb, pids=sorted(cmds))
        s.cmds = dict(cmds)
        return s

    def desk(self):
        d = bare_desk()
        # The window sessions carry pids on purpose. With empty ones, arming
        # the orphans and arming every session on the desk produce the same
        # list of pids, and every assertion below passes against either.
        d.projects = [
            proj("alpha", sessions=[sess("window", "a", 10, wid=11,
                                         pids=[601, 602]),
                                    self.bg("npm dev", 90, {701: "npm run dev"})]),
            proj("beta", sessions=[sess("window", "b", 10, wid=21,
                                        pids=[651]),
                                   self.bg("vite", 70, {801: "node vite"})]),
        ]
        d.mem, d.tracked, d.bg_all = {}, 170, 2
        d.profiles, d.expanded = [], set()
        d.cursor, d.scroll, d.color_cursor = 0, 0, 0
        d.mode, d.message, d.pending, d.blocked = "list", "", None, ""
        d.advice = ""
        d._armed_sessions = []
        return d

    def press(self, keys):
        d = self.desk()
        killed = mock.Mock(return_value={"sessions": 1, "pids": 1, "mb": 90})
        with mock.patch.object(tui.actions, "kill_sessions", killed), \
             mock.patch.object(d, "refresh_data"):
            for key in keys:
                d._handle_list(key)
        return d, killed

    def test_quitting_one_projects_orphans_signals_only_that_project(self):
        d, killed = self.press(["k", "y"])
        killed.assert_called_once()
        signalled = killed.call_args.args[0]
        self.assertEqual(sorted(p for s in signalled for p in s.pids), [701])

    def test_and_files_it_against_the_project_it_was_for(self):
        """The log is read after something has gone wrong, when the only
        thing left is what was written down. A one-project kill recorded as
        "everywhere" sends the reader to the wrong desk."""
        d, killed = self.press(["k", "y"])
        self.assertEqual(killed.call_args.kwargs["reason"], "orphans:alpha")

    def test_quitting_everything_reaches_every_project(self):
        d, killed = self.press(["esc", "k", "y"])
        signalled = killed.call_args.args[0]
        self.assertEqual(sorted(p for s in signalled for p in s.pids),
                         [701, 801])
        self.assertEqual(killed.call_args.kwargs["reason"], "orphans:all")

    def test_pressing_y_signals_rather_than_rehearsing(self):
        """Both messages say "Quit". A dry run underneath leaves the desk
        reporting memory it never freed, and the processes still running."""
        for keys, scope in ((["k", "y"], "one project"),
                            (["esc", "k", "y"], "everything")):
            with self.subTest(scope=scope):
                d, killed = self.press(keys)
                self.assertNotEqual(killed.call_args.kwargs.get("dry_run"),
                                    True)

    def test_saying_no_signals_nothing(self):
        d, killed = self.press(["k", "n"])
        killed.assert_not_called()
        self.assertEqual(d._armed_sessions, [])

    def test_a_live_window_is_never_signalled_by_quitting_everything(self):
        """`k` with nothing selected quits the orphans on every project. Not
        every session on every project: those include the windows somebody is
        sitting in."""
        d, killed = self.press(["esc", "k", "y"])
        signalled = sorted(p for s in killed.call_args.args[0] for p in s.pids)
        self.assertEqual(signalled, [701, 801])
        for live in (601, 602, 651):
            self.assertNotIn(live, signalled)

    def test_the_desk_wide_badge_counts_orphans_and_not_every_session(self):
        """The count beside `k` in the Always panel, which is what a reader
        uses to decide whether to quit everything."""
        d = self.desk()
        with mock.patch.object(tui.scan, "build_projects",
                               return_value=d.projects), \
             mock.patch.object(tui.terminal, "terminal_status",
                               return_value={"ok": True, "reason": "",
                                             "fix": ""}), \
             mock.patch.object(tui.procs, "mem_summary", return_value={}), \
             mock.patch.object(tui.terminal, "list_profiles", return_value=[]), \
             mock.patch.object(tui.terminal, "unsupported_host",
                               return_value=""):
            d.refresh_data()
        self.assertEqual(d.bg_all, 2, "counted the live windows too")

    def test_the_badge_counts_orphans_and_not_open_windows(self):
        """It is the number beside `k`, so it is the number a reader uses to
        decide whether to press it."""
        d = self.desk()
        # Through strip_ansi: the dim escape around the badge is "\x1b[2m",
        # so a raw search for a digit finds the escape and not the count.
        label = T.strip_ansi(dict((k, long) for k, long, _ in
                                  d.project_items(d.projects[0]))["k"])
        self.assertTrue(label.endswith("·1"), label)


class ThemeChoiceReachesTheWindows(unittest.TestCase):
    """`c` then Enter has to paint, not only remember."""

    def test_confirming_a_theme_asks_for_it_to_be_applied(self):
        d = bare_desk()
        d.projects = [proj("api", "Basic",
                           [sess("window", "shell", 10, wid=1)])]
        d.profiles = ["Ocean", "Homebrew"]
        d.mode = "color"
        d.color_cursor = 0
        d.cursor = 0
        with mock.patch.object(actions, "set_project_profile") as set_p, \
             mock.patch.object(d, "refresh_data"):
            d._handle_color("\n")
        set_p.assert_called_once()
        self.assertTrue(set_p.call_args.kwargs.get("apply"),
                        "remembered the colour and left the windows alone")
        self.assertEqual(set_p.call_args.args[:2], ("api", "Ocean"))


class ClosingWindowsReportsWhatIsLeft(unittest.TestCase):
    """The sheet message after `w`, which is consent about what did not go."""

    def desk(self):
        d = bare_desk()
        d.projects = [proj("api", "Ocean",
                           [sess("window", "a", 10, wid=1),
                            sess("window", "b", 10, wid=2)])]
        d.cursor = 0
        d.pending = "close_wins"
        d.message = "Close 2 windows?"
        return d

    def confirm(self, closed, *, left=(), status_ok=True):
        """`left` is which of the two windows the refresh still finds.

        It is a separate answer from `closed` on purpose, because those are
        the two facts the message has to tell apart. Deriving what is left
        from `asked - closed`, which is what the desk used to do, makes a
        window that had already gone indistinguishable from one Terminal is
        holding a sheet over.
        """
        d = self.desk()

        def refreshed():
            if not left:
                d.projects = []
                d.cursor = -1
                return
            d.projects = [proj("api", "Ocean",
                               [sess("window", "a", 10, wid=w) for w in left])]

        with mock.patch.object(actions, "close_project_windows",
                               return_value=closed), \
             mock.patch.object(tui.terminal, "terminal_status",
                               return_value={"ok": status_ok, "reason": "",
                                             "detail": ""}), \
             mock.patch.object(d, "refresh_data", side_effect=refreshed):
            d._confirm_pending()
        return T.strip_ansi(d.message)

    def test_a_fully_closed_project_does_not_report_a_sheet(self):
        msg = self.confirm(2, left=())
        self.assertNotIn("asking about", msg)
        self.assertNotIn("still running", msg)

    def test_a_partial_close_names_how_many_are_waiting(self):
        """One closed, one still on screen wearing a sheet."""
        msg = self.confirm(1, left=(2,))
        self.assertIn("Closed 1 of 2 windows", msg)
        self.assertIn("asking about", msg)
        self.assertIn("other 1", msg)

    def test_a_window_that_had_already_gone_is_not_called_a_sheet(self):
        """The case the old wording could not see. One of the two ids came
        off a scan that is now out of date, because the reader closed that
        window by hand; the other closed here. Nothing is on screen waiting
        for an answer, and pointing at a dialog that is not there sends
        somebody looking through their windows for it.
        """
        msg = self.confirm(1, left=())
        self.assertNotIn("asking about", msg)
        self.assertNotIn("still running", msg)
        self.assertIn("Closed 1 Terminal window", msg)

    def test_terminal_status_is_read_before_the_refresh_overwrites_it(self):
        """Every driver call writes the same status global. Reading it after
        refresh_data reports the profile query's success in place of the
        close's failure."""
        d = self.desk()
        calls = []

        def status():
            calls.append("status")
            return {"ok": False, "reason": "not responding", "detail": ""}

        def refresh():
            calls.append("refresh")

        with mock.patch.object(actions, "close_project_windows",
                               return_value=0), \
             mock.patch.object(tui.terminal, "terminal_status",
                               side_effect=status), \
             mock.patch.object(d, "refresh_data", side_effect=refresh):
            d._confirm_pending()
        self.assertEqual(calls, ["status", "refresh"])
        self.assertIn("not responding", T.strip_ansi(d.message))


class CompactConfirm(unittest.TestCase):
    """The short-terminal confirm strip, which is what most people see.

    Whole-screen renders pin that it fits. They do not pin that the
    sentence naming what `y` will signal is still on it, or that the keys
    offered are the ones the handler will take.
    """

    def armed(self):
        d = bare_desk()
        d.pending = "kill_bg"
        d.message = "Quit 2 orphans on api, holding about 90M?"
        d._armed_sessions = [sess("bg", "vite", 90, pids=[1, 2])]
        return d

    def test_the_question_stays_above_yes_and_no(self):
        lines = [T.strip_ansi(x) for x in self.armed()._compact_block(60)]
        text = "\n".join(lines)
        self.assertIn("Quit 2 orphans on api", text)
        self.assertIn("yes", text)
        self.assertIn("cancel", text)

    def test_a_default_terminal_keeps_the_full_confirm_panel(self):
        """At Terminal's own 80x24 the confirm used to lose its budget
        exemption and fall back to the compact strip, which is a count and
        a size asking for a SIGKILL. The armed preview is what prevents that.

        Two orphans still fit the ordinary footer path, so the exemption is
        invisible there. This picks a chrome/body budget where only the
        pending branch keeps the full panel: one row of body left, not three.
        """
        d = self.armed()
        d._armed_sessions = [
            sess("bg", f"worker-{i}", 10, pids=[1000 + i]) for i in range(8)
        ]
        full = d._footer(80)
        compact = d._compact_block(80)
        self.assertGreater(len(full), len(compact))
        chrome = 5
        body_n = 10
        # Exactly the exemption threshold: chrome + len(full) + 1.
        rows = chrome + len(full) + 1
        got = d._fit_footer(80, rows, chrome, body_n)
        self.assertEqual(got, full, "fell back to the compact strip")
        self.assertIn("1000", "\n".join(T.strip_ansi(x) for x in got))

    def test_ordinary_keys_are_not_offered_while_a_kill_is_armed(self):
        """The question itself says "orphans", so look for the list-mode
        chips that only appear when the pending branch is skipped."""
        text = " ".join(T.strip_ansi(x)
                        for x in self.armed()._compact_block(60))
        for key in ("front", "theme", "refresh", "quit"):
            self.assertNotIn(key, text, f"offered {key!r} while armed")
        self.assertIn("yes", text)
        self.assertIn("cancel", text)

    def test_arming_with_no_sessions_clears_what_was_armed_before(self):
        """`sessions or self._armed_sessions` keeps a stale list whenever the
        new prompt has nothing to signal. The screen would not show it, but
        `y` would still find it."""
        d = bare_desk()
        d._armed_sessions = [sess("bg", "old", 10, pids=[99])]
        d._arm("kill_bg", "Nothing to quit", sessions=[])
        self.assertEqual(d._armed_sessions, [])
        self.assertEqual(d.pending, "kill_bg")


if __name__ == "__main__":
    unittest.main(verbosity=2)
