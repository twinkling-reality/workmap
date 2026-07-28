"""ANSI styling and the display-width model.

Terminal titles carry CJK and emoji, so every pad/truncate measures display
columns rather than len(). Pure string maths, no state, no I/O."""
from __future__ import annotations

import re
import unicodedata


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

TAG = "\033[38;5;137m"  # muted marker for the inline "orphaned" tag

GOOD = "\033[38;5;114m"


def fg(n: int) -> str:
    return f"\033[38;5;{n}m"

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
    """Exact-width PLAIN cell. Truncate/pad before any ANSI is applied.

    Control characters are dropped rather than measured. They are zero columns
    wide, so the arithmetic here was always right, but a cell is composed into
    a screen the caller has already laid out and an escape character carries no
    width while still moving the cursor. Project names come from directory
    names and session labels from window titles, so this is the last point
    where either can still be text rather than instructions.

    A combining mark at the front is dropped for the same reason. It has
    nothing inside the cell to attach to, so the terminal draws it over
    whatever occupies the column to the left: the rail glyph, or the last
    character of the cell before. One cell putting a mark in another one is
    the same class of problem as an escape moving the cursor.
    """
    text = "".join(" " if ch in "\t\n\r" else ch
                   for ch in text if (ch >= " " and ch != "\x7f") or ch in "\t\n\r")
    lead = 0
    while lead < len(text) and unicodedata.combining(text[lead]):
        lead += 1
    text = text[lead:]
    if width <= 0:
        return ""
    w = disp_width(text)
    if w > width:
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
