#!/usr/bin/env python3
"""workmap tests — no Terminal, no AppleScript, no real processes.

Run:  python3 ~/.local/share/workmap/test_workmap.py

Covers the two things that can actually hurt: the kill path (which pids get
signalled) and the layout engine (which silently mis-renders). Everything that
touches the OS is stubbed, so this is safe to run anywhere, any time.
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: E402
import tui  # noqa: E402


def sess(kind="bg", label="codex", mb=100, pids=None, wid=None):
    return core.Session(kind=kind, label=label, mb=mb, window_id=wid,
                        pids=pids if pids is not None else [])


def proj(name, profile="Basic", sessions=None):
    return core.Project(name=name, path=None, profile=profile,
                        sessions=sessions or [])


# --------------------------------------------------------------- kill safety
class KillSafety(unittest.TestCase):
    def test_never_signals_self_or_ancestors(self):
        forbidden = [0, 1, os.getpid(), os.getppid()]
        self.assertEqual(core._killable(forbidden), [])

    def test_dedupes_and_keeps_order(self):
        self.assertEqual(core._killable([42, 7, 42, 7, 9]), [42, 7, 9])

    def test_sigkill_skips_pids_that_already_exited(self):
        """The old code SIGKILLed every pid unconditionally after the grace
        period — fatal if the pid had exited and been recycled."""
        sent = []
        alive = {101: True, 102: False}  # 102 exits on SIGTERM

        def fake_kill(pid, sig):
            sent.append((pid, sig))
            if sig == 0 and not alive.get(pid, False):
                raise ProcessLookupError

        with mock.patch.object(core.os, "kill", side_effect=fake_kill), \
             mock.patch.object(core.time, "sleep"):
            core._kill_pids([101, 102])

        killed = {pid for pid, sig in sent if sig == core.signal.SIGKILL}
        self.assertIn(101, killed)      # still alive -> escalate
        self.assertNotIn(102, killed)   # already gone -> hands off

    def test_returns_early_when_everything_exits_gracefully(self):
        sent = []

        def fake_kill(pid, sig):
            sent.append((pid, sig))
            if sig == 0:
                raise ProcessLookupError  # all gone after SIGTERM

        with mock.patch.object(core.os, "kill", side_effect=fake_kill), \
             mock.patch.object(core.time, "sleep"):
            n = core._kill_pids([555, 556])

        self.assertEqual(n, 2)
        self.assertEqual([s for _, s in sent if s == core.signal.SIGKILL], [])


class KillTargeting(unittest.TestCase):
    """kill_sessions must act on the sessions it was handed — not a re-scan."""

    def test_kills_exactly_the_given_sessions(self):
        given = [sess(pids=[11, 12], mb=50), sess(pids=[13], mb=20)]
        with mock.patch.object(core, "_kill_pids", return_value=3) as kp, \
             mock.patch.object(core, "build_projects",
                               side_effect=AssertionError("must not re-scan")):
            result = core.kill_sessions(given)
        kp.assert_called_once_with([11, 12, 13])
        self.assertEqual(result["sessions"], 2)
        self.assertEqual(result["mb"], 70)

    def test_background_sessions_uses_supplied_scan(self):
        scan = [proj("a", sessions=[sess(pids=[1]), sess(kind="window", wid=9)]),
                proj("b", sessions=[sess(pids=[2])])]
        with mock.patch.object(core, "build_projects",
                               side_effect=AssertionError("must not re-scan")):
            got = core.background_sessions(projects=scan)
            only_a = core.background_sessions("a", projects=scan)
        self.assertEqual([n for n, _ in got], ["a", "b"])
        self.assertEqual(len(only_a), 1)

    def test_unsorted_project_is_addressable_by_empty_name(self):
        """The nameless bucket is a real project; "" must not mean "all"."""
        scan = [proj("", sessions=[sess(pids=[1])]),
                proj("seorak", sessions=[sess(pids=[2])])]
        got = core.background_sessions("", projects=scan)
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0][1].pids, [1])


# ------------------------------------------------------------ scan internals
class ProcessSnapshot(unittest.TestCase):
    PS = (
        "  1     0  1000 ??         /sbin/launchd\n"
        "500     1 20480 ttys001    node /x/vite.js --port 3000\n"
        "501   500  4096 ttys001    esbuild\n"
    )

    def test_one_pass_yields_table_and_child_map(self):
        with mock.patch.object(core, "run_safe", return_value=self.PS):
            rows, kids = core.process_snapshot()
        self.assertEqual([r["pid"] for r in rows], [1, 500, 501])
        self.assertEqual(rows[1]["tty"], "ttys001")
        self.assertEqual(rows[0]["tty"], "")  # "??" normalised away
        self.assertEqual(rows[1]["cmd"], "node /x/vite.js --port 3000")
        self.assertEqual(kids[500], [501])
        self.assertEqual(core.descendant_pids(500, kids), {500, 501})

    def test_survives_a_failed_ps(self):
        with mock.patch.object(core, "run_safe", return_value=""):
            rows, kids = core.process_snapshot()
        self.assertEqual(rows, [])
        self.assertEqual(dict(kids), {})


class Classification(unittest.TestCase):
    def test_agents_and_dev_servers(self):
        self.assertEqual(core.classify_cmd("node claude --resume"), "claude")
        self.assertEqual(core.classify_cmd("/usr/local/bin/codex --model x"), "codex")
        self.assertEqual(core.classify_cmd("node /p/node_modules/vite/bin"), "vite")
        self.assertEqual(core.classify_cmd("npm run dev:web"), "npm dev:web")

    def test_never_classifies_workmap_itself(self):
        self.assertIsNone(core.classify_cmd("python3 share/workmap/tui.py"))
        self.assertIsNone(core.classify_cmd("devstack up seorak"))

    def test_clean_label_strips_spinner_noise(self):
        self.assertEqual(core.clean_label("✳ Refactoring   the  thing"),
                         "Refactoring the thing")
        self.assertEqual(core.clean_label("-zsh"), "shell")

    def test_project_from_path_uses_roots(self):
        root = Path("/tmp/wm-roots")
        with mock.patch.object(core, "ROOTS", [root]):
            self.assertEqual(core.project_from_path(root / "seorak" / "web")[0],
                             "seorak")
            self.assertEqual(core.project_from_path(None)[0], "other")

    def test_no_hardcoded_username(self):
        src = (Path(__file__).parent / "core.py").read_text()
        self.assertNotIn("glendonchin", src)


class Formatting(unittest.TestCase):
    def test_fmt_mb(self):
        self.assertEqual(core.fmt_mb(512), "512M")
        self.assertEqual(core.fmt_mb(2048), "2.0G")

    def test_tui_fmt_mem_handles_the_string_floats_sysctl_returns(self):
        self.assertEqual(tui.fmt_mem("12347.06"), "12.1G")
        self.assertEqual(tui.fmt_mem(512), "512M")
        self.assertEqual(tui.fmt_mem("?"), "?")


# ------------------------------------------------------------ layout engine
class WidthModel(unittest.TestCase):
    def test_display_width_not_len(self):
        self.assertEqual(tui.disp_width("監査"), 4)      # len() == 2
        self.assertEqual(tui.disp_width("🚀"), 2)        # len() == 1
        self.assertEqual(tui.disp_width("é"), 1)   # combining accent

    def test_cell_pads_to_exact_display_columns(self):
        for text in ["ok", "監査 report", "🚀 ship", "", "x" * 50]:
            self.assertEqual(tui.disp_width(tui.cell(text, 20)), 20, text)

    def test_cell_right_align(self):
        self.assertEqual(tui.cell("1.2G", 7, align="right"), "   1.2G")

    def test_pad_ansi_ignores_escapes_when_measuring(self):
        styled = f"{tui.BOLD}hi{tui.RESET}"
        self.assertEqual(tui.visible_len(tui.pad_ansi(styled, 10)), 10)

    def test_strip_ansi_removes_every_sequence(self):
        self.assertEqual(tui.strip_ansi(f"{tui.REV}a{tui.RESET}{tui.fg(9)}b"), "ab")


class RowGeometry(unittest.TestCase):
    INNERS = [39, 40, 50, 62]

    def test_project_and_session_rows_are_exact_width(self):
        for inner in self.INNERS:
            p = tui.project_row("proj", "Ocean", "1.2G", inner,
                                rail="|", selected=True)
            s = tui.session_row("|", " └─ 監査 a really long agent title",
                                "leftover", "99M", inner)
            self.assertEqual(tui.visible_len(p), inner, f"project@{inner}")
            self.assertEqual(tui.visible_len(s), inner, f"session@{inner}")

    def test_ram_lands_in_one_column_whatever_the_label(self):
        labels = ["plain", "監査 Orchescope against seorak", "ship 🚀 fix", "a" * 80]
        cols = set()
        for label in labels:
            row = tui.strip_ansi(tui.session_row("|", " └─ " + label, "", "141M", 62))
            cols.add(tui.disp_width(row[:row.rindex("141M")]))
        self.assertEqual(len(cols), 1, f"RAM column drifted: {cols}")

    def test_header_and_rows_share_column_anchors(self):
        d = tui.Desk.__new__(tui.Desk)
        for inner in self.INNERS:
            head = tui.strip_ansi(d._column_head(inner))
            row = tui.strip_ansi(tui.project_row("proj", "Ocean", "1G", inner,
                                                 rail="|", selected=False))
            self.assertEqual(head.index("THEME"), row.index("Ocean"), f"@{inner}")
            self.assertEqual(tui.disp_width(head), tui.disp_width(row))

    def test_boxes_are_exact_width(self):
        for inner in self.INNERS:
            for line in (tui.box_top(inner, title=f"{tui.BOLD}t{tui.RESET}"),
                         tui.box_row(inner, "x" * 200),
                         tui.box_bot(inner, tail="↓ more")):
                self.assertEqual(tui.visible_len(line), inner + 4)


class CommandStrip(unittest.TestCase):
    def test_fit_strip_always_keeps_the_way_out(self):
        bits = [("f", "front"), ("k", "leftovers"), ("c", "theme"),
                ("r", "refresh"), ("q", "quit")]
        for width in range(10, 60):
            strip = tui.fit_strip(bits, width)
            self.assertLessEqual(tui.visible_len(strip), width)
            if strip:
                self.assertIn("quit", tui.strip_ansi(strip))

    def test_chips_are_fixed_width_so_labels_line_up(self):
        for key in ("t", "O", "Esc", "q"):
            self.assertEqual(tui.disp_width(tui.strip_ansi(tui.chip(key))),
                             tui.CHIP_W)

    def test_panel_rows_are_exact_and_min_rows_pads(self):
        items = [("t", "rename all tabs", "rename"), ("q", "quit", "quit")]
        lines = tui.panel(34, "Always", items, min_rows=5)
        self.assertEqual(len(lines), 7)  # top + 5 + bottom
        for line in lines:
            self.assertEqual(tui.visible_len(line), 34)


class FrameAssembly(unittest.TestCase):
    """Whole-screen render must never exceed the terminal, in any state."""

    SIZES = [(120, 40), (100, 30), (80, 24), (60, 16), (46, 20), (40, 12)]

    def _desk(self):
        d = tui.Desk.__new__(tui.Desk)
        d.projects = [
            proj("other", "Clear Dark", [
                sess("window", "Audit codebase and improve UI/UX", 200, wid=1),
                sess("bg", "vite", 90, pids=[7]),
            ]),
            proj("", "Basic", [sess("bg", "codex", 404, pids=[8])]),
            proj("seorak", "Homebrew", [sess("window", "監査 🚀", 12, wid=2)]),
        ]
        d.mem = {"free_mb": 67, "swap_mb": "12347.06"}
        d.tracked, d.bg_all = 706, 2
        d.profiles = list(tui.PROFILE_ANSI)
        d.cursor, d.scroll, d.color_cursor = 1, 0, 0
        d.expanded, d.mode = set(), "list"
        d.message, d.pending, d.blocked = "", None, ""
        d._proj_spans, d._armed_sessions = [], []
        return d

    def _render(self, d, cols, rows):
        inner = tui.inner_width(cols)
        narrow = not tui.boxed(cols)
        header = d._header_lines(cols)
        body = d._build_body(cols)
        close = [] if narrow else [tui.box_bot(inner)]
        footer = d._fit_footer(cols, rows, len(header) + len(close), len(body))
        view = max(1, rows - len(header) - len(close) - len(footer))
        d._ensure_selection_visible(len(body), view)
        win = body[d.scroll:d.scroll + view]
        win = ([tui.pad_ansi(x, inner) for x in win] if narrow
               else [tui.box_row(inner, x) for x in win])
        return header + win + close + footer

    def test_every_state_fits_every_size(self):
        states = ["list", "none", "confirm", "color", "empty", "blocked"]
        for cols, rows in self.SIZES:
            for state in states:
                d = self._desk()
                if state == "none":
                    d.cursor = -1
                elif state == "confirm":
                    d.pending, d.message = "kill_bg", "Quit 6 leftover(s)?" * 3
                elif state == "color":
                    d.mode = "color"
                elif state == "empty":
                    d.projects, d.cursor = [], -1
                elif state == "blocked":
                    d.projects, d.cursor = [], -1
                    d.blocked = "macOS hasn't authorised Terminal automation"
                lines = self._render(d, cols, rows)
                for i, ln in enumerate(lines):
                    self.assertLessEqual(
                        tui.visible_len(ln), cols,
                        f"{state}@{cols}x{rows} line {i + 1} overflows")
                self.assertLessEqual(len(lines), rows,
                                     f"{state}@{cols}x{rows} too tall")

    def test_boxed_rows_all_share_one_width(self):
        for cols, rows in self.SIZES:
            if not tui.boxed(cols):
                continue
            d = self._desk()
            widths = {tui.visible_len(ln) for ln in self._render(d, cols, rows)
                      if tui.strip_ansi(ln).startswith("│")}
            self.assertEqual(len(widths), 1, f"ragged rows at {cols}: {widths}")

    def test_blocked_state_explains_itself(self):
        d = self._desk()
        d.projects, d.cursor = [], -1
        d.blocked = "Terminal isn't responding"
        text = " ".join(tui.strip_ansi(x) for x in self._render(d, 90, 24))
        self.assertIn("Can't read Terminal", text)
        self.assertNotIn("Nothing open right now", text)

    def test_selection_is_visible_after_moving_to_the_last_project(self):
        d = self._desk()
        d.cursor = len(d.projects) - 1
        body = d._build_body(80)
        d._ensure_selection_visible(len(body), 4)
        start, end = d._proj_spans[d.cursor]
        self.assertTrue(d.scroll <= start < d.scroll + 4)


class ContextSensitiveK(unittest.TestCase):
    """`k` means one thing at a time: this project, or everything."""

    def _desk(self):
        d = tui.Desk.__new__(tui.Desk)
        d.projects = [proj("a", sessions=[sess(pids=[1], mb=10)]),
                      proj("b", sessions=[sess(pids=[2], mb=20)])]
        d.mem, d.tracked, d.bg_all = {}, 30, 2
        d.profiles, d.expanded = [], set()
        d.cursor, d.scroll, d.color_cursor = 0, 0, 0
        d.mode, d.message, d.pending, d.blocked = "list", "", None, ""
        d._proj_spans, d._armed_sessions = [], []
        return d

    def test_selected_project_arms_only_that_project(self):
        d = self._desk()
        d._handle_list("k")
        self.assertEqual(d.pending, "kill_bg")
        self.assertEqual([s.pids for s in d._armed_sessions], [[1]])

    def test_no_selection_arms_everything(self):
        d = self._desk()
        d.cursor = -1
        d._handle_list("k")
        self.assertEqual(d.pending, "kill_bg_all")
        self.assertEqual([s.pids for s in d._armed_sessions], [[1], [2]])

    def test_confirm_kills_the_armed_set_not_a_fresh_scan(self):
        d = self._desk()
        d._handle_list("k")
        armed = list(d._armed_sessions)
        with mock.patch.object(core, "kill_sessions",
                               return_value={"sessions": 1, "pids": 1, "mb": 10}) as ks, \
             mock.patch.object(d, "refresh_data"):
            d._confirm_pending()
        ks.assert_called_once_with(armed)

    def test_command_list_never_offers_both_meanings_of_k(self):
        d = self._desk()
        for cursor in (0, -1):
            d.cursor = cursor
            keys = [k for k, *_ in d.always_items()]
            if cursor >= 0:
                keys += [k for k, *_ in d.project_items(d.current())]
            self.assertEqual(keys.count("k"), 1, f"cursor={cursor}: {keys}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
