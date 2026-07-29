#!/usr/bin/env python3
"""The scripts the Terminal.app driver builds by hand.

It is the one module that assembles a program out of strings, and the strings
are names off the disk and out of the config file. Everything here is
about one question: does a name stay data, or can it become code?

The scripts are checked by decoding them the way AppleScript would rather than
by re-deriving the escaping. Asserting `as_string` produces some exact byte
sequence would only restate the implementation; reading the literal back and
finding the original name proves the property that matters.
"""
from __future__ import annotations

import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

import _helpers  # noqa: F401  (redirects state dir before workmap imports)

# The driver itself, not the selector in terminal.py. Everything here is about
# the AppleScript one specifically: how it escapes a name, what it does with a
# window Terminal refuses to close. A second driver gets its own file, and
# `test_driver_contract.py` is what both have to satisfy.
from workmap.drivers import apple_terminal as terminal

# Names that end a string literal early if the escaping is wrong, plus the
# ones a directory on a real disk can actually have.
HOSTILE = [
    'Basic\\',                       # the one that shipped as a shell exec
    'Basic\\" & (do shell script "touch /tmp/x") --',
    'plain"quote',
    "single'quote",
    'back\\slash\\\\double',
    'new\nline',
    'carriage\rreturn',
    'tab\there',
    'esc\x1b[31mred',
    'bell\x07',
    'sp ace',
    'unicode ✳ 日本語',
    '',
]


def literals(script: str) -> list[str]:
    """Every string literal in `script`, decoded as AppleScript reads them.

    An independent reader, deliberately: it knows only the rule that `\\`
    escapes the next character inside a literal and a bare `"` ends it. If the
    escaping in terminal.py is wrong, this walks off the end of the intended
    literal and the decoded values stop matching what was put in.
    """
    out: list[str] = []
    i, n = 0, len(script)
    while i < n:
        if script[i] != '"':
            i += 1
            continue
        i += 1
        buf = []
        while i < n and script[i] != '"':
            if script[i] == "\\" and i + 1 < n:
                buf.append(script[i + 1])
                i += 2
            else:
                buf.append(script[i])
                i += 1
        out.append("".join(buf))
        i += 1  # past the closing quote
    return out


def captured(fn, *args, **kwargs) -> str:
    """Run a terminal.py entry point and return the script it would have run."""
    seen = {}

    def fake(script, **_):
        seen["script"] = script
        return ""

    with mock.patch.object(terminal, "_osascript", fake):
        fn(*args, **kwargs)
    return seen.get("script", "")


def flatten(value: str) -> str:
    """What as_string() is allowed to change about a name before quoting it.

    Control characters are dropped and the line breaks become spaces, so the
    decoded literal is compared against this rather than the raw input.
    """
    return "".join(" " if ch in "\t\n\r" else ch
                   for ch in value if ch >= " " or ch in "\t\n\r")


class Escaping(unittest.TestCase):
    def test_a_name_survives_the_round_trip_as_data(self):
        for name in HOSTILE:
            with self.subTest(name=name):
                script = f'set x to "{terminal.as_string(name)}"'
                self.assertEqual(literals(script), [flatten(name)])

    def test_the_literal_always_closes(self):
        """An odd number of literal delimiters means the rest of the script
        was swallowed, which is the same failure as an early close."""
        for name in HOSTILE:
            with self.subTest(name=name):
                body = terminal.as_string(name)
                bare = 0
                i = 0
                while i < len(body):
                    if body[i] == "\\":
                        i += 2
                        continue
                    if body[i] == '"':
                        bare += 1
                    i += 1
                self.assertEqual(bare, 0, "unescaped quote left in the body")

    def test_control_characters_never_reach_the_script(self):
        """DEL is the one that does not sort below space. Testing `ch < " "`
        alone let 0x7f through, and it is a control character wherever it
        sorts: it is why as_string names it separately rather than taking
        everything under space and calling the job done."""
        for name in HOSTILE + ["del\x7fhere", "\x7f", "trailing\x7f"]:
            with self.subTest(name=name):
                body = terminal.as_string(name)
                bad = [ch for ch in body if ch < " " or ch == "\x7f"]
                self.assertEqual(bad, [], f"control chars survived: {bad!r}")


class EveryScriptBuilder(unittest.TestCase):
    """Each function that concatenates a name into a script, with the payload
    that used to execute. A new builder that forgets as_string() fails here."""

    PAYLOAD = 'Basic\\" & (do shell script "touch /tmp/workmap-pwned") --'

    def assert_contained(self, script: str, value: str) -> None:
        self.assertIn(flatten(value), literals(script),
                      "the name did not survive as a single literal")
        # "do shell script" may appear inside a literal; it must never appear
        # as code, i.e. outside every literal.
        code = script
        for lit in literals(script):
            code = code.replace(f'"{terminal.as_string(lit)}"', '""', 1)
        self.assertNotIn("do shell script", code)

    def test_paint_front_window(self):
        self.assert_contained(
            captured(terminal.paint_front_window, self.PAYLOAD), self.PAYLOAD)

    def test_apply_profile(self):
        self.assert_contained(
            captured(terminal.apply_profile, [1, 2], self.PAYLOAD), self.PAYLOAD)

    def test_set_window_titles(self):
        self.assert_contained(
            captured(terminal.set_window_titles, {7: self.PAYLOAD}), self.PAYLOAD)

    def test_set_front_title(self):
        self.assert_contained(
            captured(terminal.set_front_title, self.PAYLOAD), self.PAYLOAD)

    def test_window_ids_are_numbers_not_text(self):
        """Ids are interpolated bare, so they must never be able to carry
        anything but digits. They come from int() at parse time; this pins it."""
        script = captured(terminal.apply_profile, [12345], "Ocean")
        self.assertIn("12345", script)
        with self.assertRaises((TypeError, ValueError)):
            captured(terminal.apply_profile, [int("nope")], "Ocean")


class TheListingScriptAsksForTheWholeDesk(unittest.TestCase):
    """What the desk is *built from*, which no test read at all.

    Everything else here stubs `_osascript` and hands the parser a canned
    string, so the parsing is well covered and the query it parses was not
    checked in any way. Three separate one-word changes to it kept all 548
    tests green while emptying or misattributing the desk.

    Measured on the machine this was written on: 9 Terminal windows, every one
    of them holding exactly one tab, and two further entries in `every window`
    that answer `missing value` to `id` and raise on every other property.
    Those two are why the enumeration is wrapped in `try` and keyed on id.
    """

    def script(self) -> str:
        return captured(terminal.list_terminal_tabs)

    def test_it_asks_every_window_and_not_a_subset(self):
        """`whose visible is true` reads like a safe narrowing and is not:
        Terminal sets `visible` false for a minimised window, and for every
        window while the application is hidden. Those windows and their
        memory would leave the desk, and their ttys would leave the set the
        orphan sweep treats as accounted for."""
        script = self.script()
        self.assertIn("id of every window", script)
        self.assertNotIn("whose visible", script)
        self.assertNotIn("visible is true", script)

    def test_it_reads_each_window_own_tabs_and_not_the_front_one(self):
        """`tty of every tab of front window` returns the same ttys for every
        window on the desk, so every tab is attributed to whichever project
        happens to be in front."""
        script = self.script()
        self.assertIn("tty of every tab of w", script)
        self.assertIn("name of current settings of every tab of w", script)
        self.assertNotIn("front window", script)

    def test_it_walks_every_tab_and_not_all_but_one(self):
        """Off by one here costs the last tab of every window, which on a
        desk of single-tab windows is the entire desk."""
        self.assertIn("repeat with i from 1 to (count of ttys)", self.script())

    def test_it_survives_a_window_that_will_not_answer(self):
        """Terminal lists windows that are not terminal windows. On this
        machine two of the eleven raise on every property including `name`,
        so an enumeration without `try` around it returns nothing at all."""
        script = self.script()
        self.assertIn("try", script)
        self.assertGreaterEqual(script.count("try"), 2,
                                "the per-window body needs its own guard")

    def test_every_record_it_prints_is_one_the_parser_reads(self):
        """The script and the parser are two halves of one format written in
        two languages, and only one half was pinned."""
        script = self.script()
        for tag in ("WINDOW|", "TAB|"):
            self.assertIn(tag, script)
        self.assertIn("profile=", script)

    def test_the_free_text_field_is_last_in_both_records(self):
        """A window title is written by whatever is running in the tab, so it
        can contain the separator. The parser splits up to a fixed count and
        keeps the remainder whole, which only works while the free text is
        last in the line."""
        script = self.script()
        self.assertIn('"WINDOW|" & wid & "|" & (name of w)', script,
                      "the window id has to come before the title")
        self.assertIn('"|profile=" & sn', script,
                      "the profile name has to be the last field on a TAB row")


class ReadingTheDesk(unittest.TestCase):
    """Parsing what the listing script prints back.

    The script builds a line-oriented format by hand and window titles go in
    it, so the separator is the interesting case: a title containing a pipe
    must not become an extra field.
    """

    def parse(self, raw: str) -> list[dict]:
        with mock.patch.object(terminal, "_osascript", return_value=raw):
            return terminal.list_terminal_tabs()

    def test_a_window_and_its_tabs(self):
        tabs = self.parse(
            "WINDOW|101|proj — zsh\n"
            "TAB|101|/dev/ttys001|profile=Ocean\n"
            "TAB|101|/dev/ttys002|profile=Grass\n"
        )
        self.assertEqual(len(tabs), 2)
        self.assertEqual(tabs[0]["window_id"], 101)
        self.assertEqual(tabs[0]["title"], "proj — zsh")
        self.assertEqual(tabs[0]["tty"], "/dev/ttys001")
        self.assertEqual([t["profile"] for t in tabs], ["Ocean", "Grass"])

    def test_a_pipe_in_the_title_is_not_a_field_boundary(self):
        tabs = self.parse("WINDOW|101|a|b|c\nTAB|101|/dev/ttys001|profile=Pro\n")
        self.assertEqual(tabs[0]["title"], "a|b|c")
        self.assertEqual(tabs[0]["profile"], "Pro")

    def test_a_pipe_in_the_profile_name_keeps_the_whole_name(self):
        tabs = self.parse("WINDOW|9|t\nTAB|9|/dev/ttys001|profile=we|ird\n")
        self.assertEqual(tabs[0]["profile"], "we|ird")

    def test_missing_tty_or_profile_is_empty_not_a_crash(self):
        tabs = self.parse("WINDOW|9|t\nTAB|9||profile=\n")
        self.assertEqual(tabs[0]["tty"], "")
        self.assertEqual(tabs[0]["profile"], "")

    def test_a_tab_whose_window_was_never_announced(self):
        tabs = self.parse("TAB|77|/dev/ttys001|profile=Pro\n")
        self.assertEqual(tabs[0]["title"], "")

    def test_an_empty_answer_is_an_empty_desk(self):
        self.assertEqual(self.parse(""), [])
        self.assertEqual(self.parse("   \n"), [])

    def test_rubbish_does_not_raise(self):
        self.assertEqual(self.parse("not a line\nWINDOW|notanumber|x\n"), [])

    def test_a_line_that_merely_starts_with_TAB_is_not_a_tab(self):
        """The separator is part of the tag. Accepting any `TAB` prefix turns
        a malformed line into a session with empty fields that then shows up
        on the desk."""
        tabs = self.parse(
            "WINDOW|9|t\n"
            "TABLE|9|/dev/ttys001|profile=Pro\n"
            "TAB|9|/dev/ttys002|profile=Ocean\n"
        )
        self.assertEqual(len(tabs), 1)
        self.assertEqual(tabs[0]["tty"], "/dev/ttys002")
        self.assertEqual(tabs[0]["profile"], "Ocean")

    def test_an_unlabelled_fourth_field_is_not_a_profile_name(self):
        """The profile is `profile=...`. A bare fourth field is not one, and
        treating it as the name invents a profile the window never had."""
        tabs = self.parse("WINDOW|9|t\nTAB|9|/dev/ttys001|Ocean\n")
        self.assertEqual(tabs[0]["profile"], "")
        self.assertEqual(tabs[0]["tty"], "/dev/ttys001")


class ClosingWindows(unittest.TestCase):
    """close_windows() reports what closed, not what it asked to close.

    Terminal puts a sheet on any window with something still running in it and
    `close` returns immediately without waiting for the answer, so the window
    stays on screen while workmap calls it closed. Verified against a real
    Terminal: closing an idle window and a `sleep 900` window together closes
    one of the two.
    """

    def close_with(self, ids, survivors, *, open_first=None):
        """Run close_windows against a Terminal that answers this way.

        `open_first` is which of the ids were open before the close, and
        defaults to all of them. It exists because the count is a
        difference, not a headcount: an id that was already gone is one
        this call did not close, and only asking twice can tell.
        """
        started = ids if open_first is None else open_first
        answer = ("\n".join(str(s) for s in started) + "\n--\n"
                  + "\n".join(str(s) for s in survivors))
        with mock.patch.object(terminal, "_osascript", return_value=answer), \
             mock.patch.object(terminal, "terminal_status",
                               return_value={"ok": True, "reason": ""}):
            return terminal.close_windows(ids)

    def test_all_closed(self):
        self.assertEqual(self.close_with([1, 2, 3], []), 3)

    def test_a_window_holding_a_sheet_is_not_counted(self):
        self.assertEqual(self.close_with([1, 2, 3], [2]), 2)

    def test_nothing_closed(self):
        self.assertEqual(self.close_with([1, 2], [1, 2]), 0)

    def test_a_window_that_had_already_gone_is_not_one_this_call_closed(self):
        """Ids come off the last refresh, and a window the reader closed by
        hand a moment ago is an id that is already gone. Counting how many
        of them are absent afterwards counts that one, so `w` on a project
        whose window you just closed reported closing it.

        Measured against a real Terminal with the confirmation sheet turned
        off: closing an id, then closing the same id again, reported one
        closed both times.
        """
        self.assertEqual(self.close_with([1, 2], [], open_first=[1]), 1)
        self.assertEqual(self.close_with([1], [], open_first=[]), 0)

    def test_it_asks_twice_with_the_close_between_the_questions(self):
        """The count is a difference, so the shape of the script is the
        method: measure, act, measure again.

        Every assertion here is one of the three, because each was a way to
        break it that the canned answers above cannot see. Ask once before
        and never after, and the script returns a variable it never set, so
        osascript errors and `w` reports nothing closed on every machine.
        Ask twice but both before the close, and the two answers are equal
        by construction, so the count is nought for ever. Both are still
        valid AppleScript and both leave a stubbed `_osascript` answering
        exactly as it did.
        """
        seen = {}
        with mock.patch.object(terminal, "_osascript",
                               side_effect=lambda s, **k: seen.setdefault("s", s) or ""):
            terminal.close_windows([42])
        script = seen["s"]
        probe = "count of tabs of window id 42"
        closing = script.index("close (first window")
        self.assertEqual(script.count(probe), 2,
                         "asked once; a difference needs two answers")
        self.assertLess(script.index(probe), closing,
                        "never asked what was open before closing it")
        self.assertGreater(script.rindex(probe), closing,
                           "asked twice, both times before the close")

    def test_every_variable_it_returns_is_one_it_set(self):
        """AppleScript does not declare, so a probe that stops being built
        leaves the return line naming something that does not exist. That is
        a runtime error for the whole script, not a wrong number, and the
        driver reads a failed script as nothing closed."""
        seen = {}
        with mock.patch.object(terminal, "_osascript",
                               side_effect=lambda s, **k: seen.setdefault("s", s) or ""):
            terminal.close_windows([7, 8])
        script = seen["s"]
        returned = script[script.rindex("return "):].split("\n")[0]
        names = [w for w in returned.replace("return", "").split()
                 if w.isidentifier()]
        self.assertTrue(names, "the script returns nothing named")
        for name in names:
            with self.subTest(variable=name):
                self.assertIn(f"set {name} to ", script,
                              f"returns {name} without ever setting it")

    def test_nothing_asked_for(self):
        self.assertEqual(terminal.close_windows([]), 0)

    def test_a_failed_applescript_reports_nothing_closed(self):
        """An empty answer means the query failed, not that every window went.
        Reading it as success would claim the whole desk had been closed."""
        with mock.patch.object(terminal, "_osascript", return_value=""), \
             mock.patch.object(terminal, "terminal_status",
                               return_value={"ok": False, "reason": "wedged"}):
            self.assertEqual(terminal.close_windows([1, 2, 3]), 0)

    def test_it_asks_about_tabs_not_existence(self):
        """A closed window stays addressable in Terminal, answering with no
        tabs rather than raising, so `exists` is not the question."""
        seen = {}
        with mock.patch.object(terminal, "_osascript",
                               side_effect=lambda s, **k: seen.setdefault("s", s) or ""):
            terminal.close_windows([42])
        self.assertIn("count of tabs of window id 42", seen["s"])

    def test_it_asks_about_every_window_not_just_the_first(self):
        """The count is built from the answer, so a window the script never
        asked about is silently counted as closed."""
        seen = {}
        with mock.patch.object(terminal, "_osascript",
                               side_effect=lambda s, **k: seen.setdefault("s", s) or ""):
            terminal.close_windows([7, 8, 9])
        for wid in (7, 8, 9):
            self.assertIn(f"count of tabs of window id {wid}", seen["s"])

    def test_a_survivor_is_matched_by_its_whole_id(self):
        """Window ids are not unique as substrings of each other. Asking
        whether "1" appears anywhere in an answer of "11" says window 1
        survived when it closed, and the reverse case reports a window closed
        that is still on screen holding a sheet."""
        self.assertEqual(self.close_with([1, 11], [11]), 1)
        self.assertEqual(self.close_with([1, 11], [1]), 1)
        self.assertEqual(self.close_with([2, 21, 212], [212]), 2)

    def test_it_waits_before_asking_what_is_left(self):
        """Terminal keeps answering for a window for a moment after it takes
        it down, so the survivor check races the close it just asked for."""
        seen = {}
        with mock.patch.object(terminal, "_osascript",
                               side_effect=lambda s, **k: seen.setdefault("s", s) or ""):
            terminal.close_windows([42])
        self.assertIn("delay", seen["s"])


class PlacingWindows(unittest.TestCase):
    """place_windows() reports what moved, not what it asked to move.

    macOS window tiling takes `set bounds` and throws it away. Measured
    against a real Terminal: a window sitting in a tile group answered
    `0,69,1728,1117` before the write and `0,69,1728,1117` after it, with no
    error raised anywhere in the script and nothing for the caller to notice.
    `organize` was reporting that it had laid out windows which had not moved
    a pixel, which is the one thing this tool is not allowed to do.

    The same read measured what a move that does take looks like, and it is
    why the check is "did the bounds change" rather than "are they the
    rectangle we asked for". Terminal keeps the size it is given and slides
    the origin to keep the window on screen: asked for `50,10,700,400` under a
    36 pixel menu bar it answered `50,33,700,423`, the same height, moved
    down. Holding it to the requested rectangle would call that a failure.
    """

    def blob(self, bounds):
        return "\n".join(f"{wid}={rect}" for wid, rect in bounds.items())

    def place_with(self, placements, before, after):
        """Run place_windows against a Terminal that answers this way.

        `before` and `after` are {window_id: "l,t,r,b"}, the two probes the
        script makes either side of the write.
        """
        answer = self.blob(before) + "\n--\n" + self.blob(after)
        with mock.patch.object(terminal, "_osascript", return_value=answer), \
             mock.patch.object(terminal, "terminal_status",
                               return_value={"ok": True, "reason": ""}):
            return terminal.place_windows(placements)

    RECT = (100, 100, 500, 400)

    def test_a_window_that_moved_is_counted(self):
        self.assertEqual(
            self.place_with([(7, self.RECT)],
                            before={7: "0,0,300,200"},
                            after={7: "100,100,500,400"}), 1)

    def test_a_window_macos_is_tiling_is_not_counted(self):
        """The bug this exists for. The write is accepted, discarded, and
        nothing raises: the only evidence is that the bounds did not change."""
        self.assertEqual(
            self.place_with([(7, self.RECT)],
                            before={7: "0,69,1728,1117"},
                            after={7: "0,69,1728,1117"}), 0)

    def test_the_tiled_ones_are_subtracted_and_the_rest_still_count(self):
        """A desk is usually a mix: `organize` has to report the real number
        rather than all-or-nothing."""
        self.assertEqual(
            self.place_with([(7, self.RECT), (8, self.RECT), (9, self.RECT)],
                            before={7: "0,0,300,200", 8: "0,69,1728,1117",
                                    9: "5,5,50,50"},
                            after={7: "100,100,500,400", 8: "0,69,1728,1117",
                                   9: "100,100,500,400"}), 2)

    def test_a_window_already_where_it_was_asked_to_go_counts_as_placed(self):
        """Nothing changed, and nothing needed to. Counting this as stuck
        would tell somebody their windows would not move every time they
        pressed `o` twice."""
        self.assertEqual(
            self.place_with([(7, self.RECT)],
                            before={7: "100,100,500,400"},
                            after={7: "100,100,500,400"}), 1)

    def test_a_window_clamped_onto_the_screen_counts_as_placed(self):
        """Terminal keeps the height and slides the origin down past the menu
        bar. Measured: asked 50,10,700,400 it answered 50,33,700,423. That is
        a window that moved, and holding it to the requested rectangle would
        report every top-row window as stuck."""
        self.assertEqual(
            self.place_with([(7, (50, 10, 700, 400))],
                            before={7: "0,0,300,200"},
                            after={7: "50,33,700,423"}), 1)

    def test_a_window_that_is_gone_is_not_counted_as_placed(self):
        """It answered before and not after, so it is not on screen where
        this asked it to be. Missing from the answer must not read as
        unchanged-and-therefore-fine, nor as moved."""
        self.assertEqual(
            self.place_with([(7, self.RECT), (8, self.RECT)],
                            before={7: "0,0,300,200", 8: "0,0,300,200"},
                            after={7: "100,100,500,400"}), 1)

    def test_an_id_is_matched_whole_and_not_as_a_substring(self):
        """Window ids are not unique as substrings of each other. Reading the
        answer by search rather than by key makes window 1 and window 11 the
        same window."""
        self.assertEqual(
            self.place_with([(1, self.RECT), (11, self.RECT)],
                            before={1: "0,0,300,200", 11: "0,69,1728,1117"},
                            after={1: "100,100,500,400", 11: "0,69,1728,1117"}),
            1)

    def test_it_asks_twice_with_the_write_between_the_questions(self):
        """The count is a difference, so the shape of the script is the
        method: measure, write, measure again. Asking once and never after
        returns a variable the script never set; asking twice before the write
        makes the two answers equal by construction and reports nothing ever
        moves. Both are valid AppleScript and both leave a stubbed
        `_osascript` answering exactly as it did."""
        seen = {}
        with mock.patch.object(terminal, "_osascript",
                               side_effect=lambda s, **k: seen.setdefault("s", s) or ""):
            terminal.place_windows([(42, self.RECT)])
        script = seen["s"]
        probe = "bounds of window id 42"
        writing = script.index("set bounds of w to")
        self.assertEqual(script.count(probe), 2,
                         "asked once; a difference needs two answers")
        self.assertLess(script.index(probe), writing,
                        "never asked where the window was before moving it")
        self.assertGreater(script.rindex(probe), writing,
                           "asked twice, both times before the write")

    def test_it_asks_about_every_window_not_just_the_first(self):
        seen = {}
        with mock.patch.object(terminal, "_osascript",
                               side_effect=lambda s, **k: seen.setdefault("s", s) or ""):
            terminal.place_windows([(7, self.RECT), (8, self.RECT),
                                    (9, self.RECT)])
        for wid in (7, 8, 9):
            self.assertIn(f"bounds of window id {wid}", seen["s"])

    def test_it_separates_the_numbers_it_asks_for(self):
        """AppleScript joins a list with the current text item delimiters, and
        the default is the empty string. Without setting them, `0,69,1728,1117`
        comes back as `06917281117`: four numbers no reader can split, so
        every window compares equal to every other and nothing is ever
        reported as stuck."""
        seen = {}
        with mock.patch.object(terminal, "_osascript",
                               side_effect=lambda s, **k: seen.setdefault("s", s) or ""):
            terminal.place_windows([(42, self.RECT)])
        self.assertIn("text item delimiters", seen["s"])

    def test_every_variable_it_returns_is_one_it_set(self):
        """AppleScript does not declare, so a probe that stops being built
        leaves the return line naming something that does not exist. That is a
        runtime error for the whole script rather than a wrong number."""
        seen = {}
        with mock.patch.object(terminal, "_osascript",
                               side_effect=lambda s, **k: seen.setdefault("s", s) or ""):
            terminal.place_windows([(7, self.RECT), (8, self.RECT)])
        script = seen["s"]
        returned = script[script.rindex("return "):].split("\n")[0]
        names = [w for w in returned.replace("return", "").split()
                 if w.isidentifier()]
        self.assertTrue(names, "the script returns nothing named")
        for name in names:
            with self.subTest(variable=name):
                self.assertIn(f"set {name} to ", script,
                              f"returns {name} without ever setting it")

    def test_it_waits_before_asking_where_the_windows_ended_up(self):
        """Terminal reports the old frame for a moment after accepting a move,
        so without a settle the check races the write and every window reads
        as stuck."""
        seen = {}
        with mock.patch.object(terminal, "_osascript",
                               side_effect=lambda s, **k: seen.setdefault("s", s) or ""):
            terminal.place_windows([(42, self.RECT)])
        self.assertIn("delay", seen["s"])

    def test_nothing_asked_for(self):
        self.assertEqual(terminal.place_windows([]), 0)

    def test_a_failed_applescript_reports_nothing_placed(self):
        """An empty answer means the query failed, not that every window
        moved. Reading it as success would claim a whole desk had been laid
        out while Terminal was refusing to answer at all."""
        with mock.patch.object(terminal, "_osascript", return_value=""), \
             mock.patch.object(terminal, "terminal_status",
                               return_value={"ok": False, "reason": "wedged"}):
            self.assertEqual(
                terminal.place_windows([(1, self.RECT), (2, self.RECT)]), 0)


class EveryQueryIsBounded(unittest.TestCase):
    """Terminal is a GUI application on one main thread, and workmap is often
    run from a tab inside it. A query with no deadline is a tool that hangs
    with no output and no way to tell what it is waiting for."""

    def sent(self, call, **kw):
        seen = {}

        def fake(cmd, **kwargs):
            seen.update(kwargs)
            return ""

        with mock.patch.object(terminal.subprocess, "check_output",
                               side_effect=fake):
            call(**kw)
        return seen

    def test_the_timeout_asked_for_is_the_timeout_used(self):
        for want in (3.0, 8.0, 12.5):
            with self.subTest(timeout=want):
                seen = self.sent(terminal._osascript, script="return 1",
                                 timeout=want)
                self.assertEqual(seen.get("timeout"), want)

    def test_the_default_is_a_number_a_person_would_wait(self):
        seen = self.sent(terminal._osascript, script="return 1")
        self.assertIsNotNone(seen.get("timeout"), "no deadline at all")
        self.assertGreater(seen["timeout"], 0)
        self.assertLessEqual(seen["timeout"], 30,
                             "long enough that it reads as a hang")


class WhyTheDeskIsEmpty(unittest.TestCase):
    """What `_osascript` records when Terminal will not answer.

    The desk shows this instead of drawing nothing and implying a quiet
    machine, and only one of the failures is a permission problem, so the
    "allow it under Privacy" instructions must not be printed for the others.
    Each of these is a mutation that made two different failures read alike.
    """

    def setUp(self):
        before = terminal.terminal_status()
        self.addCleanup(lambda: terminal._note_terminal(
            before["ok"], before["reason"], before["fix"]))
        terminal._note_terminal(True)

    def fail_with(self, stderr):
        boom = terminal.subprocess.CalledProcessError(1, "osascript")
        boom.stderr = stderr
        with mock.patch.object(terminal.subprocess, "check_output",
                               side_effect=boom):
            terminal._osascript("return 1")
        return terminal.terminal_status()

    def test_a_permission_refusal_is_recognised_by_its_code(self):
        got = self.fail_with("execution error: Not authorised (-1743)")
        self.assertFalse(got["ok"])
        self.assertIn("authorised", got["reason"])
        self.assertEqual(got["fix"], terminal.AUTOMATION_FIX)

    def test_a_permission_refusal_is_recognised_by_its_words(self):
        """The code and the phrase are two ways of spotting the same
        failure, not two conditions that both have to hold."""
        got = self.fail_with("execution error: not allowed to send Apple events")
        self.assertEqual(got["fix"], terminal.AUTOMATION_FIX)

    def test_terminal_not_running_is_recognised_either_way(self):
        for stderr in ("execution error: (-600)",
                       "execution error: Terminal is not running"):
            with self.subTest(stderr=stderr):
                terminal._note_terminal(True)
                got = self.fail_with(stderr)
                self.assertIn("isn't running", got["reason"])
                self.assertEqual(got["fix"], "Open Terminal.")

    def test_any_other_failure_suggests_nothing_rather_than_guessing(self):
        got = self.fail_with("execution error: something else entirely (-1)")
        self.assertFalse(got["ok"])
        self.assertEqual(got["fix"], "",
                         "offered the Automation instructions for a failure "
                         "that is not a permission problem")

    def test_a_query_that_works_clears_the_last_failure(self):
        """Otherwise one refusal leaves the desk claiming Terminal is broken
        for the rest of the session, including after you grant permission."""
        self.fail_with("execution error: Not authorised (-1743)")
        self.assertFalse(terminal.terminal_status()["ok"])
        with mock.patch.object(terminal.subprocess, "check_output",
                               return_value="ok"):
            terminal._osascript("return 1")
        self.assertTrue(terminal.terminal_status()["ok"])
        self.assertEqual(terminal.terminal_status()["reason"], "")

    def test_a_wedged_terminal_is_reported_as_busy_not_forbidden(self):
        with mock.patch.object(
                terminal.subprocess, "check_output",
                side_effect=terminal.subprocess.TimeoutExpired("osascript", 8)):
            terminal._osascript("return 1")
        got = terminal.terminal_status()
        self.assertIn("responding", got["reason"])
        self.assertNotEqual(got["fix"], terminal.AUTOMATION_FIX)

    def test_osascript_missing_altogether_is_still_a_reason(self):
        """The one failure that is not Terminal's fault at all.

        Every case above is osascript running and reporting something. If
        the binary is not there, or is not executable, `subprocess` raises
        before any of that, and an unhandled OSError here would take the
        desk down on the first refresh. Reported, it is the difference
        between a desk that explains itself and a machine that looks quiet.
        """
        for boom in (FileNotFoundError(2, "No such file or directory"),
                     PermissionError(13, "Permission denied")):
            with self.subTest(error=type(boom).__name__):
                terminal._note_terminal(True)
                with mock.patch.object(terminal.subprocess, "check_output",
                                       side_effect=boom):
                    self.assertEqual(terminal._osascript("return 1"), "")
                got = terminal.terminal_status()
                self.assertFalse(got["ok"])
                self.assertIn("osascript", got["reason"])
                self.assertNotEqual(got["fix"], terminal.AUTOMATION_FIX,
                                    "a missing binary is not a permission "
                                    "problem and the Privacy pane will not "
                                    "fix it")


class WhichWindowEachCallTouches(unittest.TestCase):
    """The write path builds a script per window id. These pin which id."""

    def script_from(self, call, *args, **kw):
        seen = {}
        with mock.patch.object(terminal, "_osascript",
                               side_effect=lambda s, **k:
                               seen.setdefault("s", s) or ""):
            call(*args, **kw)
        return seen.get("s", "")

    def test_placing_nothing_does_not_talk_to_terminal_at_all(self):
        """It ends with `activate`, so a call with an empty list pulls
        Terminal in front of whatever you were reading and moves nothing."""
        self.assertEqual(self.script_from(terminal.place_windows, []), "")

    def test_placing_a_window_brings_it_forward_when_asked(self):
        script = self.script_from(terminal.place_windows, [(7, (0, 0, 10, 10))])
        self.assertIn("set index of w to 1", script)
        self.assertIn("id is 7", script)

    def test_and_leaves_the_order_alone_when_not(self):
        script = self.script_from(terminal.place_windows,
                                  [(7, (0, 0, 10, 10))], front_first=False)
        self.assertNotIn("set index of w to 1", script)

    def test_focusing_a_window_puts_it_first_and_not_second(self):
        script = self.script_from(terminal.focus_window, 7)
        self.assertIn("set index of w to 1", script)
        self.assertNotIn("set index of w to 2", script)

    def test_painting_the_front_tab_paints_the_selected_one(self):
        """`workmap paint` colours the tab you are in. Repainting every tab
        of the window recolours the other projects sharing it."""
        script = self.script_from(terminal.paint_front_window, "Ocean")
        self.assertIn("selected tab of front window", script)
        self.assertNotIn("repeat with", script)

    def test_setting_a_title_on_the_front_tab_does_the_same(self):
        script = self.script_from(terminal.set_front_title, "acme-web")
        self.assertIn("selected tab of front window", script)


class WhatTerminalAnswersAboutItself(unittest.TestCase):
    def test_a_screen_it_cannot_measure_falls_back_rather_than_guessing(self):
        """Indexing past a short answer raises, and reading three numbers as
        four lays every window out against a rectangle that is not there."""
        for answer in ("", "0, 0, 1512", "nonsense"):
            with self.subTest(answer=answer):
                with mock.patch.object(terminal, "run_safe",
                                       return_value=answer):
                    self.assertEqual(terminal.desktop_bounds(),
                                     (0, 0, 1440, 900))

    def test_a_full_answer_is_used_as_given(self):
        with mock.patch.object(terminal, "run_safe",
                               return_value="0, 0, 1512, 945"):
            self.assertEqual(terminal.desktop_bounds(), (0, 0, 1512, 945))

    def test_the_profile_list_is_asked_for_once(self):
        """It changes only when you edit Terminal's preferences, and asking
        again is an Apple Event on the main thread per redraw."""
        with mock.patch.object(terminal, "_profiles_cache", None), \
             mock.patch.object(terminal, "_osascript",
                               return_value="Basic\nOcean\n") as asked:
            terminal.list_profiles()
            terminal.list_profiles()
            self.assertEqual(asked.call_count, 1)

    def test_asking_again_on_purpose_still_works(self):
        with mock.patch.object(terminal, "_profiles_cache", None), \
             mock.patch.object(terminal, "_osascript",
                               return_value="Basic\n") as asked:
            terminal.list_profiles()
            terminal.list_profiles(refresh=True)
            self.assertEqual(asked.call_count, 2)

    def test_a_terminal_that_will_not_answer_still_leaves_you_colours(self):
        """`c` has to offer something. An empty list is a picker with
        nothing in it."""
        with mock.patch.object(terminal, "_profiles_cache", None), \
             mock.patch.object(terminal, "_osascript", return_value=""):
            names = [p["name"] for p in terminal.list_profiles()]
        self.assertTrue(names)
        self.assertIn("Basic", names)

    def test_running_inside_terminal_is_not_reported_as_the_wrong_host(self):
        for value in ("Apple_Terminal", " Apple_Terminal ", ""):
            with self.subTest(term_program=repr(value)):
                with mock.patch.dict("os.environ",
                                     {"TERM_PROGRAM": value}):
                    self.assertEqual(terminal.unsupported_host(), "")

    def test_running_somewhere_else_says_so_and_names_it(self):
        with mock.patch.dict("os.environ", {"TERM_PROGRAM": "iTerm.app"}):
            said = terminal.unsupported_host()
        self.assertIn("iTerm.app", said)
        self.assertIn("Terminal.app", said)


class WhoTheEmulatorsOwnProcessesAre(unittest.TestCase):
    """`owner_pids` is what makes a live session somebody's. Widening it is
    safe and narrowing it is not, so it is the one worth pinning in both
    directions."""

    @staticmethod
    def rows(*cmds):
        return [{"pid": 100 + i, "cmd": c} for i, c in enumerate(cmds)]

    def test_the_real_terminal_is_an_owner(self):
        rows = self.rows("/System/Applications/Utilities/Terminal.app"
                         "/Contents/MacOS/Terminal")
        self.assertEqual(terminal.owner_pids(rows), {100})

    def test_something_merely_called_terminal_is_not(self):
        """Matching the last path component alone makes any program named
        Terminal protect everything under it, which on a developer's machine
        is a plausible name for something they wrote."""
        rows = self.rows("/usr/local/bin/Terminal",
                         "/opt/homebrew/bin/Terminal")
        self.assertEqual(terminal.owner_pids(rows), set())

    def test_a_process_that_merely_mentions_the_path_is_not(self):
        rows = self.rows("grep Terminal.app/Contents/MacOS/Terminal /tmp/x")
        self.assertEqual(terminal.owner_pids(rows), set())


class RewritingTerminalsPreferences(unittest.TestCase):
    """`simplify_title_settings` writes into the user's Terminal profiles.
    It is the one call here that changes something outside a window, so how
    often it happens is part of what it does."""

    def setUp(self):
        patch = mock.patch.object(terminal, "_titles_simplified", False)
        patch.start()
        self.addCleanup(patch.stop)

    def test_it_writes_once_however_often_it_is_asked(self):
        with mock.patch.object(terminal, "simplify_title_settings") as write:
            terminal.ensure_title_settings()
            terminal.ensure_title_settings()
            terminal.ensure_title_settings()
        self.assertEqual(write.call_count, 1,
                         "rewrote Terminal's preferences on every call")

    def test_it_does_write_the_first_time(self):
        with mock.patch.object(terminal, "simplify_title_settings") as write:
            terminal.ensure_title_settings()
        write.assert_called_once()

    def test_it_writes_to_every_profile_it_knows_about(self):
        """The one script here that nothing ever assembled.

        The tests above replace `simplify_title_settings` outright to count
        how often it is called, so its body, and the only script in this
        module that writes preferences rather than touching a window, was
        built by nothing at all.

        What this measures is drift between the list and the script: a
        profile dropped from either goes on showing Terminal's own title
        for its windows while every other profile shows workmap's. It is
        not an escaping test, and cannot be. The twelve names are literals
        a few lines above the loop and none of them contains a quote or a
        backslash, so replacing `as_string(n)` with `n` changes nothing
        here. `as_string` earns its place on the calls whose input is a
        project name or a window title, and those are checked against
        `HOSTILE` elsewhere in this file.
        """
        script = captured(terminal.simplify_title_settings)
        got = literals(script)
        for name in ("Basic", "Ocean", "Man Page", "Silver Aerogel",
                     "Clear Dark", "Clear Light", "Solid Colors", "Novel",
                     "Grass", "Homebrew", "Red Sands", "Pro"):
            with self.subTest(profile=name):
                self.assertIn(name, got,
                              f"{name} is in Terminal and not in the script")

    def test_it_switches_on_the_thing_the_other_call_relies_on(self):
        """Two functions, one decision, and only one of them is obviously
        about titles.

        `set_window_titles` gives a window a *custom title*, and Terminal
        draws one only where the profile is set to display it. That setting
        is written here. Turned off, workmap goes on naming every window
        correctly and Terminal goes on showing `zsh`, with nothing failing
        anywhere: the desk still reads the names back out of Terminal's
        properties, so even workmap's own view of it agrees.
        """
        titles = captured(terminal.set_window_titles, {7: "acme-api"})
        self.assertIn("custom title", titles,
                      "the titles call stopped setting a custom title")
        prefs = captured(terminal.simplify_title_settings)
        knobs = [ln.strip() for ln in prefs.splitlines()
                 if "custom title" in ln]
        self.assertTrue(knobs, "the preference write never mentions it")
        self.assertTrue(all(ln.endswith("true") for ln in knobs),
                        f"titles are set and then not displayed: {knobs}")


@unittest.skipUnless(
    os.environ.get("WORKMAP_LIVE_APPLESCRIPT") and sys.platform == "darwin",
    "set WORKMAP_LIVE_APPLESCRIPT=1 on macOS to run the payload for real",
)
class AgainstRealOsascript(unittest.TestCase):
    """The same payload through the actual AppleScript compiler.

    Skipped by default: it needs macOS and it is the slow kind of test. It is
    here because the hermetic tests above encode a belief about how AppleScript
    parses a literal, and that belief is worth checking against the parser
    itself at least once.
    """

    @staticmethod
    def exploit(canary: str) -> str:
        """The name that used to run a shell command, exactly as verified.

        Two details make it work where a naive payload does not. The `\\` before
        the quote is what closes the literal early under quote-only escaping.
        After that the injected part cannot contain a quote of its own (it would
        be escaped in turn), so the argument to `do shell script` is built out
        of `ASCII character` codes instead. The trailing `--` comments out the
        closing quote the caller appends, which is what keeps the whole script
        compiling rather than dying as a syntax error before it runs.
        """
        cmd = f"touch {canary}"
        chars = " & ".join(f"(ASCII character {ord(c)})" for c in cmd)
        return f'X\\" & (do shell script ({chars})) --'

    @staticmethod
    def run_script(body: str) -> subprocess.CompletedProcess:
        return subprocess.run(["osascript"], input=body, text=True,
                              capture_output=True, timeout=30)

    def test_the_payload_does_not_execute(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            canary = os.path.join(tmp, "PWNED")
            payload = self.exploit(canary)
            proc = self.run_script(f'set x to "{terminal.as_string(payload)}"\n'
                                   f'return x')
            self.assertFalse(os.path.exists(canary),
                             "AppleScript executed the injected command")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stdout.strip(), flatten(payload))

    def test_the_old_escaping_did_execute(self):
        """Proof the payload is live, so the test above is not passing by
        accident. This is exactly what the code did before as_string()."""
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            canary = os.path.join(tmp, "PWNED")
            old = self.exploit(canary).replace('"', '\\"')   # quotes only
            self.run_script(f'set x to "{old}"')
            self.assertTrue(os.path.exists(canary),
                            "payload is stale; it no longer proves anything")


class ItSurvivesADifferentMachine(unittest.TestCase):
    """Every finding here came from one screen and one home directory."""

    def test_a_display_left_of_the_main_one_keeps_its_sign(self):
        """A second display arranged left of or above the main one has
        negative coordinates. Reading the digits without the sign turned
        -1512 into 1512 and collapsed the rect `organize` lays out in."""
        from workmap.drivers import apple_terminal as driver
        with mock.patch.object(driver, "run_safe",
                               return_value="-1512, -240, 1512, 945"):
            self.assertEqual(driver.desktop_bounds(), (-1512, -240, 1512, 945))

    def test_an_unwritable_state_directory_is_not_fatal(self):
        """The lock is an optimisation. Setting it up sat outside its own
        try, so a read-only home ended with a traceback where the desk
        should be."""
        import tempfile
        from workmap.drivers import apple_terminal as driver
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        blocked = Path(tmp.name) / "state"
        blocked.write_text("this is a file, not a directory")
        with mock.patch.object(driver, "_TERMINAL_LOCK", blocked / "workmap" / "l"), \
             mock.patch.object(driver.subprocess, "check_output",
                               return_value="ok"):
            self.assertEqual(driver._osascript("return 1"), "ok")

    def test_one_stale_window_id_does_not_abort_the_batch(self):
        from workmap.drivers import apple_terminal as driver
        sent = {}
        with mock.patch.object(driver, "_osascript",
                               side_effect=lambda s, **k: sent.setdefault("s", s) or ""):
            driver.apply_profile([1, 2, 3], "Ocean")
        script = sent["s"]
        self.assertEqual(script.count("try"), 6, "one try/end try per window")
        for wid in (1, 2, 3):
            self.assertIn(f"id is {wid}", script)


if __name__ == "__main__":
    unittest.main(verbosity=2)
