#!/usr/bin/env python3
"""Terminal desk UI for workmap — no browser, no deps."""
from __future__ import annotations

import os
import re
import select
import sys
import termios
import tty
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core

# Profile → ANSI 256 (approx of Terminal themes)
PROFILE_ANSI = {
    "Ocean": 31,
    "Grass": 34,
    "Homebrew": 40,
    "Red Sands": 166,
    "Pro": 245,
    "Novel": 136,
    "Silver Aerogel": 248,
    "Man Page": 178,
    "Basic": 250,
    "Clear Dark": 240,
    "Clear Light": 252,
    "Solid Colors": 27,
}

RESET = "\033[0m"
DIM = "\033[2m"
BOLD = "\033[1m"
REV = "\033[7m"
HIDE = "\033[?25l"
SHOW = "\033[?25h"
ALT_ON = "\033[?1049h"
ALT_OFF = "\033[?1049l"
HOME = "\033[H"
CLEAR_LINE = "\033[2K"

# Restrained palette: borders recede, chips pop, amber = needs attention.
BORDER = "\033[38;5;240m"
CHIP_BG = "\033[48;5;238m"
CHIP_TX = "\033[38;5;231m"
AMBER = "\033[38;5;208m"  # real warnings only: swap pressure, confirmations
TAG = "\033[38;5;137m"  # muted marker for inline "leftover" tags
GOOD = "\033[38;5;114m"

UNNAMED = "unsorted"  # projects with no root of their own


def fg(n: int) -> str:
    return f"\033[38;5;{n}m"


def fmt_mb(mb: int) -> str:
    return core.fmt_mb(mb)


def fmt_mem(value) -> str:
    return core.fmt_mem(value)


def term_size() -> tuple[int, int]:
    try:
        sz = os.get_terminal_size()
        return max(40, sz.columns), max(12, sz.lines)
    except Exception:
        return 80, 24


# ---------------------------------------------------------------- width model
# Every pad/truncate goes through display columns, not len(). Terminal titles
# carry CJK and emoji; len() would silently skew whole columns.
_ANSI_RE = re.compile(r"\033\[[0-9;?]*[ -/]*[@-~]")


def _char_w(ch: str) -> int:
    if unicodedata.combining(ch):
        return 0
    o = ord(ch)
    if o < 32 or o == 0x7F:
        return 0
    if unicodedata.east_asian_width(ch) in ("W", "F"):
        return 2
    if 0x1F300 <= o <= 0x1FAFF or 0x1F004 <= o <= 0x1F0CF:
        return 2
    return 1


def disp_width(s: str) -> int:
    """Display columns of PLAIN text."""
    return sum(_char_w(c) for c in s)


def strip_ansi(s: str) -> str:
    return _ANSI_RE.sub("", s)


def visible_len(s: str) -> int:
    """Display columns of possibly-styled text."""
    return disp_width(strip_ansi(s))


def cell(text: str, width: int, *, align: str = "left") -> str:
    """Exact-width PLAIN cell. Truncate/pad before any ANSI is applied."""
    text = text.replace("\n", " ")
    if width <= 0:
        return ""
    w = disp_width(text)
    if w > width:
        if width == 1:
            return "…"
        out = ""
        used = 0
        for ch in text:
            cw = _char_w(ch)
            if used + cw > width - 1:
                break
            out += ch
            used += cw
        return out + "…" + " " * (width - 1 - used)
    return (" " * (width - w)) + text if align == "right" else text + (" " * (width - w))


def pad_ansi(s: str, width: int) -> str:
    """Pad/truncate styled text to exact display columns (ANSI-safe)."""
    w = visible_len(s)
    if w <= width:
        return s + " " * (width - w)
    out: list[str] = []
    used = 0
    i = 0
    while i < len(s):
        if s[i] == "\033":
            m = _ANSI_RE.match(s, i)
            if m:
                out.append(m.group())
                i = m.end()
                continue
        cw = _char_w(s[i])
        if used + cw > max(0, width - 1):
            break
        out.append(s[i])
        used += cw
        i += 1
    return "".join(out) + "…" + RESET + " " * max(0, width - used - 1)


def wrap_plain(text: str, width: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    cur = ""
    for w in words:
        trial = f"{cur} {w}".strip()
        if disp_width(trial) <= width or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines or [""]


# ------------------------------------------------------------------- geometry
# One measure for the whole UI: header, list and command panels share edges.
FRAME_MIN = 44
FRAME_MAX = 66
RAIL_W = 1
PROJ_W = 14
THEME_W = 14
RAM_W = 7
META_GAP = 2  # THEME → RAM
TABLE_MIN = RAIL_W + PROJ_W + 1 + THEME_W + META_GAP + RAM_W  # 39
CHIP_W = 5  # widest chip is " Esc "
RAIL_OFF = "▏"  # hairline rail — distinct from the panel's own │ border
RAIL_ON = "▊"  # selected project's rail lights up


def frame_width(cols: int) -> int:
    """Total width of the boxed UI, borders included."""
    return max(FRAME_MIN, min(cols - 2, FRAME_MAX))


def boxed(cols: int) -> bool:
    return cols >= FRAME_MIN + 2


def inner_width(cols: int) -> int:
    """Content measure. Same column engine boxed or not — only borders differ."""
    return frame_width(cols) - 4 if boxed(cols) else max(TABLE_MIN, cols - 1)


# ---------------------------------------------------------------------- boxes
TL, TR, BL, BR, HBAR, VBAR = "╭", "╮", "╰", "╯", "─", "│"


def _edge(inner: int, left: str, right: str, title: str = "", tail: str = "") -> str:
    """Rounded rule with optional inline title (left) and tail (right)."""
    span = inner + 2
    t = f" {title} " if title else ""
    e = f" {tail} " if tail else ""
    fill = span - 2 - visible_len(t) - visible_len(e)
    if fill < 1 and e:
        e = ""
        fill = span - 2 - visible_len(t)
    if fill < 1 and t:
        t = cell(strip_ansi(title), max(1, span - 4))
        t = f" {t} "
        fill = max(0, span - 2 - visible_len(t))
    bar = BORDER + HBAR + RESET
    return (
        f"{BORDER}{left}{RESET}{bar}{t}{BORDER}{HBAR * fill}{RESET}"
        f"{e}{bar}{BORDER}{right}{RESET}"
    )


def box_top(inner: int, title: str = "", tail: str = "") -> str:
    return _edge(inner, TL, TR, title, tail)


def box_bot(inner: int, title: str = "", tail: str = "") -> str:
    return _edge(inner, BL, BR, title, tail)


def box_row(inner: int, content: str = "") -> str:
    v = f"{BORDER}{VBAR}{RESET}"
    return f"{v} {pad_ansi(content, inner)} {v}"


# ------------------------------------------------------------- command panels
def chip(key: str, width: int = CHIP_W) -> str:
    """Key glyph on a solid chip so the eye lands on keys before labels."""
    body = f" {key} "
    pad = max(0, width - disp_width(body))
    return f"{CHIP_BG}{CHIP_TX}{BOLD}{body}{RESET}" + " " * pad


def cmd_cell(key: str, label: str, width: int) -> str:
    # Labels may carry ANSI (dim counts) — measure and pad in display columns.
    return chip(key) + pad_ansi(label, max(0, width - CHIP_W))


def longest_label(items: list[tuple], short: bool = False) -> int:
    idx = 2 if short else 1
    return max(visible_len(str(i[idx])) for i in items) if items else 0


def panel(width: int, title: str, items: list[tuple], *, columns: int = 1,
          short: bool = False, min_rows: int = 0) -> list[str]:
    """A titled command panel exactly `width` display columns wide.

    min_rows pads with empty rows so side-by-side panels close on the same
    line — uneven bottom edges read as a layout bug, not as design.
    """
    inner = width - 4
    idx = 2 if short else 1
    lines = [box_top(inner, title=title)]
    per = (inner - 2 * (columns - 1)) // columns
    for i in range(0, len(items), columns):
        chunk = items[i : i + columns]
        cells = [cmd_cell(it[0], str(it[idx]), per) for it in chunk]
        while len(cells) < columns:
            cells.append(" " * per)
        lines.append(box_row(inner, "  ".join(cells)))
    while len(lines) - 1 < min_rows:
        lines.append(box_row(inner, ""))
    lines.append(box_bot(inner))
    return lines


def flat_panel(width: int, title: str, items: list[tuple], *,
               short: bool = False) -> list[str]:
    """Borderless panel for terminals too narrow to spend 2 columns on chrome."""
    idx = 2 if short else 1
    return [f" {title}"] + [
        " " + cmd_cell(it[0], str(it[idx]), width - 1) for it in items
    ]


def fit_strip(bits: list[tuple[str, str]], width: int) -> str:
    """Chip strip that sheds commands rather than getting cut mid-label.

    Sheds from the back but keeps the last pair pinned — the tail is the way
    out (`q quit`), and a strip that can't tell you how to leave is a trap.
    """
    items = list(bits)

    def render(seq):
        return " ".join(f"{chip(k, disp_width(k) + 2)} {lab}" for k, lab in seq)

    while len(items) > 1:
        if visible_len(render(items)) <= width:
            return render(items)
        items.pop(-2)
    return render(items) if items and visible_len(render(items)) <= width else ""


def side_by_side(left: list[str], lw: int, right: list[str], rw: int) -> list[str]:
    """Two panels on one row; short one is padded so both bottoms line up."""
    n = max(len(left), len(right))
    out = []
    for i in range(n):
        a = left[i] if i < len(left) else " " * lw
        b = right[i] if i < len(right) else " " * rw
        out.append(f"{pad_ansi(a, lw)} {pad_ansi(b, rw)}")
    return out


# ------------------------------------------------------------------ list rows
def project_row(name: str, theme: str, ram: str, inner: int, *,
                rail: str, selected: bool) -> str:
    """rail | PROJECT | THEME … RAM — identity clustered left, size anchored right."""
    gutter = max(META_GAP, inner - TABLE_MIN + META_GAP)
    p = cell(name, PROJ_W)
    t = cell(theme, THEME_W)
    r = cell(ram, RAM_W, align="right")
    p_out = f"{REV}{p}{RESET}" if selected else p
    return f"{rail}{p_out} {DIM}{t}{RESET}{' ' * gutter}{BOLD}{r}{RESET}"


def session_row(rail: str, label: str, extra: str, ram: str, inner: int) -> str:
    """Session lines get the full measure — long agent titles stay readable."""
    label_w = inner - RAIL_W - META_GAP - RAM_W
    tail = f" · {extra}" if extra else ""
    # Truncate the label, never the "· leftover" tag it's qualified by.
    keep = max(1, min(disp_width(label), label_w - disp_width(tail)))
    accent = TAG if extra == "leftover" else DIM
    body = f"{DIM}{cell(label, keep)}{RESET}{accent}{cell(tail, label_w - keep)}{RESET}"
    r = cell(ram, RAM_W, align="right")
    return f"{rail}{body}{' ' * META_GAP}{DIM}{r}{RESET}"


class Desk:
    def __init__(self) -> None:
        self.projects: list[core.Project] = []
        self.mem: dict = {}
        self.tracked = 0
        self.bg_all = 0  # leftover bg count from last refresh (render must not rescan)
        self.profiles: list[str] = []
        self.cursor = 0  # index into projects, or -1 if nothing selected
        self.scroll = 0  # first body line index into full body buffer
        self.expanded: set[str] = set()
        self.mode = "list"  # list | color
        self.color_cursor = 0
        self.message = ""
        self.pending: str | None = None  # confirm: kill_bg | stop | close_wins
        self._armed_sessions: list[core.Session] = []  # exactly what `y` will kill
        self.blocked = ""  # why Terminal couldn't be read, if it couldn't
        self._fd = sys.stdin.fileno()
        self._old = None
        self._proj_spans: list[tuple[int, int]] = []

    # ------------------------------------------------------------------ data
    def refresh_data(self) -> None:
        """Full desk scan. Call on start / r / after mutating actions — never on ↑↓."""
        keep = self.current().name if self.current() else None
        cleared = self.cursor < 0
        # One build_projects() pass (snapshot() would scan again for dict export).
        self.projects = [p for p in core.build_projects() if p.sessions]
        self.mem = core.mem_summary()
        self.tracked = sum(p.mb for p in self.projects)
        self.bg_all = sum(
            1 for p in self.projects for s in p.sessions if s.kind == "bg"
        )
        self.profiles = [p["name"] for p in core.list_profiles()]
        status = core.terminal_status()
        # An empty desk and a wedged Terminal look identical otherwise.
        self.blocked = "" if status["ok"] else status["reason"]
        if cleared:
            self.cursor = -1
        elif keep is not None:
            for i, p in enumerate(self.projects):
                if p.name == keep:
                    self.cursor = i
                    break
            else:
                self.cursor = 0 if self.projects else -1
        elif not self.projects:
            self.cursor = -1
        elif self.cursor >= len(self.projects):
            self.cursor = len(self.projects) - 1
        elif self.cursor < 0:
            self.cursor = 0

    def current(self) -> core.Project | None:
        if self.cursor < 0 or not self.projects:
            return None
        if self.cursor >= len(self.projects):
            return None
        return self.projects[self.cursor]

    def rail(self, profile: str) -> int:
        return PROFILE_ANSI.get(profile, 250)

    @staticmethod
    def label_of(p: core.Project) -> str:
        return p.name or UNNAMED

    # --------------------------------------------------------------- commands
    def always_items(self) -> list[tuple[str, str, str]]:
        items = [
            ("t", "rename all tabs", "rename tabs"),
            ("O", "organize all", "organize all"),
            ("r", "refresh", "refresh"),
            ("q", "quit workmap", "quit"),
        ]
        if self.current() is None:
            # Nothing selected: `k` means every project, and there is no
            # selection to clear — don't offer a key that does nothing.
            count = f" {DIM}·{self.bg_all}{RESET}" if self.bg_all else ""
            items.insert(1, ("k", "quit all leftovers" + count,
                             "quit leftovers" + count))
        else:
            items.insert(3, ("Esc", "clear selection", "clear pick"))
        return items

    def project_items(self, p: core.Project) -> list[tuple[str, str, str]]:
        bg_n = sum(1 for s in p.sessions if s.kind == "bg")
        tag = f" {DIM}·{bg_n}{RESET}" if bg_n else ""
        expanded = p.name in self.expanded
        return [
            ("f", "bring to front", "bring to front"),
            ("o", "organize windows", "organize"),
            ("c", "change theme", "change theme"),
            ("x", "collapse sessions" if expanded else "expand sessions",
             "collapse" if expanded else "expand"),
            ("k", "quit leftovers" + tag, "quit leftovers" + tag),
            ("s", "stop servers + leftovers", "stop servers"),
            ("w", "close windows", "close windows"),
        ]

    def _command_block(self, cols: int) -> list[str]:
        """Always / For <project> as two distinct panels, stacked or side by side."""
        frame = frame_width(cols)
        inner = frame - 4
        p = self.current()
        always = self.always_items()
        title_a = f"{DIM}Always{RESET}"
        title_p = ""
        if p is not None:
            title_p = (
                f"{DIM}For{RESET} {fg(self.rail(p.profile))}{BOLD}"
                f"{self.label_of(p)}{RESET}"
            )

        if not boxed(cols):
            w = inner_width(cols)
            out = flat_panel(w, title_a, always, short=True)
            if p is not None:
                out += [""] + flat_panel(w, title_p, self.project_items(p),
                                         short=True)
            return out

        if p is None:
            block = panel(frame, title_a, always,
                          columns=2 if inner >= 2 * (CHIP_W + 16) + 2 else 1)
            if not self.projects:
                return block
            hint = "↑↓ pick a project for its own commands"
            return block + [f"  {DIM}{cell(hint, max(0, cols - 2))}{RESET}"]

        proj = self.project_items(p)
        for short in (False, True):
            need_a = 4 + CHIP_W + longest_label(always, short)
            need_p = 4 + CHIP_W + longest_label(proj, short)
            if need_a + 1 + need_p <= frame:
                slack = frame - 1 - need_a - need_p
                lw = need_a + slack // 2
                rw = frame - 1 - lw
                tall = max(len(always), len(proj))
                return side_by_side(
                    panel(lw, title_a, always, short=short, min_rows=tall), lw,
                    panel(rw, title_p, proj, short=short, min_rows=tall), rw,
                )
        cols_n = 2 if inner >= 2 * (CHIP_W + longest_label(proj, True)) + 2 else 1
        return (
            panel(frame, title_a, always, columns=cols_n, short=True)
            + panel(frame, title_p, proj, columns=cols_n, short=True)
        )

    def _confirm_block(self, cols: int) -> list[str]:
        frame = frame_width(cols)
        inner = frame - 4
        if not boxed(cols):
            w = inner_width(cols)
            return (
                [f" {AMBER}{BOLD}Confirm{RESET}"]
                + [f" {ln}" for ln in wrap_plain(self.message, w - 1)]
                + [" " + fit_strip([("y", "yes"), ("n", "cancel")], w - 1)]
            )
        lines = [box_top(inner, title=f"{AMBER}{BOLD}Confirm{RESET}")]
        for line in wrap_plain(self.message, inner):
            lines.append(box_row(inner, line))
        lines.append(box_row(inner, ""))
        keys = cmd_cell("y", "yes", CHIP_W + 8) + cmd_cell("n", "cancel", CHIP_W + 8)
        lines.append(box_row(inner, keys))
        lines.append(box_bot(inner))
        return lines

    def _compact_block(self, cols: int) -> list[str]:
        """Short terminals: one command strip so the list keeps the screen."""
        p = self.current()
        if self.pending:
            bits = [("y", "yes"), ("n", "cancel")]
        elif p is None:
            bits = [("k", "quit all leftovers"), ("t", "rename tabs"),
                    ("r", "refresh"), ("q", "quit")]
        else:
            bits = [("f", "front"), ("k", "leftovers"), ("c", "theme"),
                    ("r", "refresh"), ("q", "quit")]
        strip = fit_strip(bits, cols - 2)
        head = (
            f"{AMBER}{cell(self.message, cols - 2)}{RESET}" if self.pending else ""
        )
        return ([f" {head}"] if head else []) + [f" {strip}"]

    # ----------------------------------------------------------------- render
    def _top_bar(self, inner: int) -> str:
        free = fmt_mem(self.mem.get("free_mb", "?"))
        swap_raw = self.mem.get("swap_mb", "?")
        swap = fmt_mem(swap_raw)
        try:
            swap_warn = float(swap_raw) > 3000
        except (TypeError, ValueError):
            swap_warn = False
        swap_bit = f"{AMBER if swap_warn else DIM}swap {swap}{RESET}"
        title = f"{BOLD}workmap{RESET}"
        stats = [
            f"{BOLD}{fmt_mb(self.tracked)}{RESET} {DIM}tracked{RESET}"
            f"   {DIM}free {free}{RESET}   {swap_bit}",
            f"{BOLD}{fmt_mb(self.tracked)}{RESET} {DIM}tracked{RESET}  {swap_bit}",
            f"{BOLD}{fmt_mb(self.tracked)}{RESET}",
        ]
        for tail in stats:
            if 4 + visible_len(title) + visible_len(tail) + 4 <= inner + 2:
                return box_top(inner, title=title, tail=tail)
        return box_top(inner, title=title)

    def _column_head(self, inner: int) -> str:
        gutter = max(META_GAP, inner - TABLE_MIN + META_GAP)
        return (
            " " * RAIL_W
            + DIM
            + cell("PROJECT", PROJ_W)
            + " "
            + cell("THEME", THEME_W)
            + " " * gutter
            + cell("RAM", RAM_W, align="right")
            + RESET
        )

    def _header_lines(self, cols: int) -> list[str]:
        inner = inner_width(cols)
        p = self.current()
        if not boxed(cols):
            free = fmt_mem(self.mem.get("free_mb", "?"))
            if self.mode == "color":
                who = self.label_of(p) if p else ""
                return [f"{BOLD}Theme{RESET} {DIM}for{RESET} {BOLD}{who}{RESET}",
                        DIM + "─" * inner + RESET]
            head = (
                f"{BOLD}workmap{RESET} {DIM}·{RESET} {BOLD}{fmt_mb(self.tracked)}"
                f"{RESET} {DIM}tracked · free {free}{RESET}"
            )
            if not self.projects:
                return [head, DIM + "─" * inner + RESET]
            return [head, self._column_head(inner)]
        if self.mode == "color":
            who = self.label_of(p) if p else ""
            return [
                box_top(inner, title=f"{BOLD}Theme{RESET}",
                        tail=f"{DIM}for{RESET} {BOLD}{who}{RESET}" if who else ""),
                box_row(inner, f"{DIM}↑↓ choose   Enter apply   Esc cancel{RESET}"),
            ]
        if not self.projects:  # no rows to head
            return [self._top_bar(inner)]
        return [self._top_bar(inner), box_row(inner, self._column_head(inner))]

    def _project_block(self, p: core.Project, selected: bool,
                       inner: int) -> list[str]:
        # The colour rail is the project's theme; it thickens on selection so
        # the highlight reads without touching column positions.
        c = self.rail(p.profile)
        rail = fg(c) + (RAIL_ON if selected else RAIL_OFF) + RESET
        name = self.label_of(p)
        out = [
            project_row(name, p.profile, fmt_mb(p.mb), inner,
                        rail=rail, selected=selected)
        ]

        show_all = p.name in self.expanded
        visible = p.sessions if show_all else p.sessions[: core.SESSION_VISIBLE]
        hidden = 0 if show_all else max(0, len(p.sessions) - core.SESSION_VISIBLE)

        for j, s in enumerate(visible):
            last = j == len(visible) - 1 and hidden == 0
            branch = "└─" if last else "├─"
            # A window is the norm and goes unmarked; only flag the exception,
            # in the same word the command uses — a "leftover" is what `k` quits.
            where = "" if s.kind == "window" else "leftover"
            label = core.clean_label(s.label.replace("\n", " "))
            out.append(session_row(rail, f" {branch} {label}", where,
                                   fmt_mb(s.mb), inner))
        if hidden:
            out.append(session_row(rail, f" └─ +{hidden} more", "x to show",
                                   "", inner))
        return out

    def _color_body(self, inner: int) -> list[str]:
        p = self.current()
        if not p:
            return [f"{DIM}no project selected{RESET}"]
        names = self.profiles or list(PROFILE_ANSI.keys())
        lines = []
        for i, name in enumerate(names):
            c = self.rail(name)
            cur = i == self.color_cursor
            check = "●" if name == p.profile else "○"
            body = f"{fg(c)}{check}{RESET} " + cell(name, max(1, inner - 5))
            lines.append(f" {REV} {RESET} {body}" if cur else f"   {body}")
        return lines

    def _build_body(self, cols: int) -> list[str]:
        self._proj_spans = []
        inner = inner_width(cols)
        if self.mode == "color":
            return self._color_body(inner)
        if not self.projects:
            if self.blocked:
                return [
                    "",
                    f"{AMBER}{BOLD}Can't read Terminal{RESET}",
                    "",
                    f"{DIM}{self.blocked}.{RESET}",
                    f"{DIM}Check System Settings → Privacy & Security →{RESET}",
                    f"{DIM}Automation, then press{RESET} {BOLD}r{RESET}{DIM}.{RESET}",
                    "",
                ]
            msg = self.message or "Nothing open right now"
            return [
                "",
                f"{BOLD}{msg}{RESET}",
                "",
                f"{DIM}Start one with{RESET}  {BOLD}work <name>{RESET}",
                f"{DIM}Then press{RESET}  {BOLD}r{RESET}  {DIM}to remap the desk{RESET}",
                "",
            ]
        body: list[str] = []
        for i, p in enumerate(self.projects):
            if body:
                body.append("")  # one breath between projects, none at the ends
            start = len(body)
            body.extend(self._project_block(p, i == self.cursor, inner))
            self._proj_spans.append((start, len(body)))
        return body

    def _ensure_selection_visible(self, body_len: int, view_h: int) -> None:
        if view_h <= 0:
            return
        if self.mode == "color":
            row = self.color_cursor
            if row < self.scroll:
                self.scroll = row
            elif row >= self.scroll + view_h:
                self.scroll = row - view_h + 1
            self.scroll = max(0, min(self.scroll, max(0, body_len - view_h)))
            return
        if self.cursor < 0 or not self._proj_spans:
            self.scroll = max(0, min(self.scroll, max(0, body_len - view_h)))
            return
        if not (0 <= self.cursor < len(self._proj_spans)):
            self.scroll = max(0, min(self.scroll, max(0, body_len - view_h)))
            return
        start, end = self._proj_spans[self.cursor]
        if start < self.scroll:
            self.scroll = start
        elif end > self.scroll + view_h:
            self.scroll = max(0, end - view_h)
        if start >= self.scroll + view_h:
            self.scroll = start
        self.scroll = max(0, min(self.scroll, max(0, body_len - view_h)))

    def _footer(self, cols: int) -> list[str]:
        if self.mode == "color":
            return []
        if self.pending:
            return [""] + self._confirm_block(cols)
        if self.blocked and self.projects:
            note = [f" {AMBER}{cell(self.blocked, max(0, cols - 2))}{RESET}"]
        elif self.message and self.projects:
            note = [f" {GOOD}{cell(self.message, max(0, cols - 2))}{RESET}"]
        else:
            note = [""]  # one breath between the map and its commands
        return note + self._command_block(cols)

    def _fit_footer(self, cols: int, rows: int, chrome: int,
                    body_n: int) -> list[str]:
        """Full panels only when a real list still fits above them."""
        full = self._footer(cols)
        compact = self._compact_block(cols) if self.mode != "color" else []
        min_body = min(10, max(3, body_n))
        if chrome + len(full) + min_body <= rows:
            return full
        if compact and chrome + len(compact) + 1 <= rows:
            return compact
        if self.mode == "color":
            return []
        return [f" {chip('q', 3)} quit  {chip('r', 3)} refresh"]

    def draw(self) -> None:
        cols, rows = term_size()
        inner = inner_width(cols)
        narrow = not boxed(cols)

        header = self._header_lines(cols)
        body = self._build_body(cols)
        close = [] if narrow else [box_bot(inner)]
        footer = self._fit_footer(cols, rows, len(header) + len(close), len(body))

        view_h = max(1, rows - len(header) - len(close) - len(footer))
        self._ensure_selection_visible(len(body), view_h)

        window = body[self.scroll : self.scroll + view_h]
        more_below = self.scroll + len(window) < len(body)
        more_above = self.scroll > 0
        if close and (more_above or more_below):
            hint = ("↑" if more_above else " ") + ("↓" if more_below else " ")
            close = [box_bot(inner, tail=f"{DIM}{hint.strip()} more{RESET}")]

        rendered = (
            [pad_ansi(ln, inner) for ln in window] if narrow
            else [box_row(inner, ln) for ln in window]
        )
        frame_lines = header + rendered + close + footer

        out = [HOME, HIDE]
        for r in range(rows):
            out.append(f"\033[{r + 1};1H{CLEAR_LINE}")
            if r < len(frame_lines):
                out.append(pad_ansi(frame_lines[r], cols).rstrip() + RESET)
        sys.stdout.write("".join(out))
        sys.stdout.flush()

    # ------------------------------------------------------------------ input
    def run(self) -> None:
        self._old = termios.tcgetattr(self._fd)
        sys.stdout.write(ALT_ON + HIDE)
        sys.stdout.flush()
        try:
            tty.setcbreak(self._fd)
            # Paint immediately so large windows aren't a blank void during scan.
            self.message = "Scanning Terminal…"
            self.draw()
            self.refresh_data()
            if self.message == "Scanning Terminal…":
                self.message = ""
            while True:
                self.draw()
                key = self._read_key()
                if self.mode == "color":
                    if not self._handle_color(key):
                        break
                else:
                    if not self._handle_list(key):
                        break
        finally:
            if self._old is not None:
                termios.tcsetattr(self._fd, termios.TCSADRAIN, self._old)
            sys.stdout.write(ALT_OFF + SHOW + RESET)
            sys.stdout.flush()

    def _read_key(self) -> str:
        ch = os.read(self._fd, 1)
        if ch == b"\x1b":
            rest = b""
            if select.select([self._fd], [], [], 0.05)[0]:
                rest += os.read(self._fd, 8)
            if rest.startswith(b"[A"):
                return "up"
            if rest.startswith(b"[B"):
                return "down"
            if rest.startswith(b"[C"):
                return "right"
            if rest.startswith(b"[D"):
                return "left"
            return "esc"
        try:
            return ch.decode()
        except Exception:
            return ""

    def _move(self, delta: int) -> None:
        n = len(self.projects)
        if n == 0:
            self.cursor = -1
            return
        if self.cursor < 0:
            self.cursor = 0 if delta > 0 else n - 1
        else:
            self.cursor = (self.cursor + delta) % n
        self.pending = None

    def _arm(self, kind: str, message: str,
             sessions: list[core.Session] | None = None) -> None:
        # Pin the sessions now: `y` must kill what the prompt just quoted.
        self.pending = kind
        self.message = message
        self._armed_sessions = list(sessions or [])

    def _cancel_pending(self) -> None:
        self.pending = None
        self.message = "cancelled"

    def _confirm_pending(self) -> None:
        kind = self.pending
        self.pending = None
        p = self.current()
        if kind == "kill_bg_all":
            result = core.kill_sessions(self._armed_sessions)
            self.refresh_data()
            self.message = (
                f"quit {result['sessions']} leftover(s) across all projects "
                f"(~{core.fmt_mb(result['mb'])})"
            )
            return
        if kind == "kill_bg" and p:
            result = core.kill_sessions(self._armed_sessions)
            self.refresh_data()
            self.message = (
                f"quit {result['sessions']} leftover(s) on {self.label_of(p)} "
                f"(~{core.fmt_mb(result['mb'])})"
            )
            return
        if kind == "stop" and p:
            core.stop_project_stack(p.name, projects=self.projects)
            self.refresh_data()
            self.message = f"stopped servers + leftovers for {self.label_of(p)}"
            return
        if kind == "close_wins" and p:
            n = core.close_project_windows(p.name, projects=self.projects)
            self.refresh_data()
            self.message = f"closed {n} Terminal window(s) for {self.label_of(p)}"
            return
        self.message = ""

    def _handle_list(self, key: str) -> bool:
        if self.pending:
            if key in ("y", "Y", "\r", "\n"):
                self._confirm_pending()
            elif key in ("n", "N", "esc"):
                self._cancel_pending()
            return True

        if key in ("q", "Q", "\x03"):
            return False
        if key == "esc":
            self.cursor = -1
            self.message = ""
            self.pending = None
            return True
        if key in ("r", "R"):
            self.refresh_data()
            self.message = "refreshed"
            return True
        if key == "up":
            self._move(-1)
            self.message = ""
            return True
        if key == "down":
            self._move(1)
            self.message = ""
            return True

        p = self.current()

        # General commands (footer) — not a project
        if key == "t":
            n = core.retitle_all(projects=self.projects)
            self.refresh_data()
            self.message = f"renamed {n} terminal tabs"
            return True

        if key in ("k", "K"):
            # One key, one meaning: selected project → that project only;
            # nothing selected → all leftovers. (No overlapping k / K.)
            if p is not None:
                sessions = [s for s in p.sessions if s.kind == "bg"]
                if not sessions:
                    self.message = f"no leftovers on {self.label_of(p)}"
                    return True
                mb = sum(s.mb for s in sessions)
                self._arm(
                    "kill_bg",
                    f"Quit {len(sessions)} leftover(s) on {self.label_of(p)} "
                    f"(~{core.fmt_mb(mb)})?",
                    sessions,
                )
                return True
            sessions = [
                s for proj in self.projects for s in proj.sessions if s.kind == "bg"
            ]
            if not sessions:
                self.message = "no leftover background processes"
                return True
            mb = sum(s.mb for s in sessions)
            self._arm(
                "kill_bg_all",
                f"Quit ALL {len(sessions)} leftover(s) across every project "
                f"(~{core.fmt_mb(mb)})?",
                sessions,
            )
            return True

        if key == "O":
            result = core.organize_all(projects=self.projects)
            self.refresh_data()
            if not result.get("ok"):
                self.message = result.get("reason", "organize failed")
            else:
                self.message = (
                    f"organized {result.get('projects', 0)} projects "
                    f"into a {result.get('grid', '?')} screen layout"
                )
            return True

        # Project-only commands
        if not p:
            return True

        if key in ("f", "F"):
            if p.window_ids:
                core.focus_project(p)
                self.message = f"brought {self.label_of(p)} to front"
            else:
                self.message = "no Terminal windows for this project"
            return True
        if key == "o":
            if not p.window_ids:
                self.message = "no Terminal windows for this project"
                return True
            result = core.organize_project(p.name, projects=self.projects)
            self.refresh_data()
            if not result.get("ok"):
                self.message = result.get("reason", "organize failed")
            elif result.get("merged"):
                self.message = f"organized {self.label_of(p)} into one tabbed window"
            else:
                self.message = (
                    f"organized {self.label_of(p)}: {result.get('windows', 0)} "
                    f"window(s) grouped on screen"
                )
            return True
        if key in ("c", "C"):
            self.mode = "color"
            self.scroll = 0
            try:
                self.color_cursor = self.profiles.index(p.profile)
            except ValueError:
                self.color_cursor = 0
            self.message = ""
            return True
        if key in ("x", "X", " "):
            if p.name in self.expanded:
                self.expanded.discard(p.name)
            else:
                self.expanded.add(p.name)
            return True
        if key in ("s", "S"):
            self._arm(
                "stop",
                f"Stop servers + quit leftovers for {self.label_of(p)}?",
            )
            return True
        if key in ("w", "W"):
            if not p.window_ids:
                self.message = "no Terminal windows to close"
                return True
            self._arm(
                "close_wins",
                f"Close {len(p.window_ids)} Terminal window(s) for "
                f"{self.label_of(p)}?",
            )
            return True
        return True

    def _handle_color(self, key: str) -> bool:
        names = self.profiles or list(PROFILE_ANSI.keys())
        if key in ("esc", "q", "Q"):
            self.mode = "list"
            self.scroll = 0
            return True
        if key == "up":
            self.color_cursor = (self.color_cursor - 1) % max(1, len(names))
            return True
        if key == "down":
            self.color_cursor = (self.color_cursor + 1) % max(1, len(names))
            return True
        if key in ("\r", "\n", " "):
            p = self.current()
            if p and names:
                profile = names[self.color_cursor]
                core.set_project_profile(p.name, profile, apply=True,
                                         projects=self.projects)
                self.refresh_data()
                self.message = f"{self.label_of(p)} → {profile}"
            self.mode = "list"
            self.scroll = 0
            return True
        return True


def main() -> None:
    if not sys.stdin.isatty():
        print("workmap needs an interactive Terminal. Run: workmap")
        snap = core.snapshot()
        print(
            f"tracked {core.fmt_mb(snap['tracked_mb'])}  "
            f"swap {fmt_mem(snap['mem']['swap_mb'])}"
        )
        for p in snap["projects"]:
            name = p["name"] or UNNAMED
            print(f"  {name:18} {core.fmt_mb(p['mb']):>6}  {p['profile']}")
        return
    Desk().run()


if __name__ == "__main__":
    main()
