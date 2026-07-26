"""The visual vocabulary: rounded panels, key chips, and table rows.

Every function returns a string of an exact display width, so the caller can
compose without re-measuring."""
from __future__ import annotations

from .text import (AMBER, BOLD, CHIP_BG, CHIP_TX, DIM, RESET, REV, BORDER,
                   TAG, cell, disp_width, pad_ansi,
                   strip_ansi, visible_len)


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
