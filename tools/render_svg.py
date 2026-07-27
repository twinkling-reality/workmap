#!/usr/bin/env python3
"""Draw the desk as an SVG, without a desk.

The README needs a picture, and the two ways of getting one are both bad: a
photograph of the author's screen puts private repository names in a public
file, and a hand-drawn mockup drifts from what the tool actually renders the
first time a column moves.

So this composes a real frame through the real render path, with a process
table that never existed, and converts the ANSI it produces into SVG. Nothing
is redrawn by hand: if the layout changes, re-running this changes the picture.
Terminal is never opened and no process is read.

    python3 tools/render_svg.py            # writes docs/*.svg
"""
from __future__ import annotations

import re
import sys
from pathlib import Path
from xml.sax.saxutils import escape

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from workmap.model import Project, Session          # noqa: E402
from workmap.tui import app as tui                  # noqa: E402
from workmap.tui import text as T                   # noqa: E402
from workmap.tui import widgets as W                # noqa: E402

# ------------------------------------------------------------------ palette
# xterm-256. A terminal's own theme decides these, so the choice here is a
# choice about what the picture looks like, not about what workmap emits.
BASE16 = [
    "#1c1f26", "#e06c75", "#98c379", "#e5c07b", "#61afef", "#c678dd",
    "#56b6c2", "#abb2bf", "#5c6370", "#e06c75", "#98c379", "#e5c07b",
    "#61afef", "#c678dd", "#56b6c2", "#ffffff",
]
BG = "#15181e"
FG = "#c8ccd4"


def xterm(n: int) -> str:
    if n < 16:
        return BASE16[n]
    if n < 232:
        n -= 16
        levels = [0, 95, 135, 175, 215, 255]
        r, g, b = levels[n // 36], levels[(n // 6) % 6], levels[n % 6]
        return f"#{r:02x}{g:02x}{b:02x}"
    v = 8 + (n - 232) * 10
    return f"#{v:02x}{v:02x}{v:02x}"


# ------------------------------------------------------------------ ansi
_SGR = re.compile(r"\033\[([0-9;]*)m")


class Pen:
    __slots__ = ("fg", "bg", "bold", "dim", "rev")

    def __init__(self):
        self.reset()

    def reset(self):
        self.fg, self.bg, self.bold, self.dim, self.rev = None, None, False, False, False

    def apply(self, params: str) -> None:
        codes = [int(c) for c in params.split(";") if c] or [0]
        i = 0
        while i < len(codes):
            c = codes[i]
            if c == 0:
                self.reset()
            elif c == 1:
                self.bold = True
            elif c == 2:
                self.dim = True
            elif c == 7:
                self.rev = True
            elif c == 22:
                self.bold = self.dim = False
            elif c == 27:
                self.rev = False
            elif c in (38, 48) and i + 2 < len(codes) and codes[i + 1] == 5:
                colour = xterm(codes[i + 2])
                if c == 38:
                    self.fg = colour
                else:
                    self.bg = colour
                i += 2
            elif 30 <= c <= 37:
                self.fg = BASE16[c - 30]
            elif 90 <= c <= 97:
                self.fg = BASE16[c - 90 + 8]
            elif 40 <= c <= 47:
                self.bg = BASE16[c - 40]
            i += 1

    def style(self) -> tuple[str, str, str]:
        """(fill, background, extra attrs), with reverse and dim resolved."""
        fg = self.fg or FG
        bg = self.bg
        if self.rev:
            fg, bg = BG, self.fg or FG
        extra = ' font-weight="600"' if self.bold else ""
        if self.dim and not self.rev:
            extra += ' opacity="0.55"'
        return fg, bg or "", extra


def runs(line: str):
    """(text, Pen) pairs, splitting wherever the styling changes."""
    pen = Pen()
    out, buf = [], ""
    i = 0
    while i < len(line):
        m = _SGR.match(line, i)
        if m:
            if buf:
                out.append((buf, pen.style()))
                buf = ""
            pen.apply(m.group(1))
            i = m.end()
            continue
        buf += line[i]
        i += 1
    if buf:
        out.append((buf, pen.style()))
    return out


CW, LH, PAD, FS = 8.42, 19.0, 18.0, 14.0

# Vertical box and block glyphs, drawn as rectangles rather than as text.
#
# A terminal draws these edge to edge, so a column of them is one unbroken
# line. A font draws them inside the em box, so at a 19px line height with a
# 14px font every border and every colour rail came out dashed. The values are
# (left offset, width), both as a fraction of one cell.
BLOCKS = {
    "│": (0.46, 0.10),   # panel border
    "▏": (0.00, 0.12),   # the hairline rail: a project that is not selected
    "▊": (0.00, 0.72),   # and the one that is
    "█": (0.00, 1.00),
}


def ink_width(line: str) -> int:
    """Display columns up to the last thing that puts ink on the canvas.

    Trailing padding is real width in a terminal, which is as wide as it is
    whatever is written in it, and no width at all in a picture. Measuring it
    made desk.svg 93 columns wide around a 66 column box, a third of the
    image blank.
    """
    used = end = 0
    for chunk, style in runs(line):
        width = T.disp_width(chunk)
        if style[1]:                       # a background colour is ink
            end = used + width
        elif chunk.rstrip():
            end = used + T.disp_width(chunk.rstrip())
        used += width
    return end


def to_svg(lines: list[str], title: str = "", *,
           cols: int | None = None, rows: int | None = None) -> str:
    """One frame as SVG. `cols`/`rows` fix the canvas across a set of frames.

    Without them every frame sizes itself, and a shorter frame produced a
    smaller SVG document inside the fixed window Chrome was given: both GIFs
    visibly shrank and showed a white band partway through.
    """
    if cols is None:
        cols = max((ink_width(ln) for ln in lines), default=80)
    if rows is None:
        rows = len(lines)
    w = cols * CW + PAD * 2
    h = rows * LH + PAD * 2
    body = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.0f}" '
        f'height="{h:.0f}" viewBox="0 0 {w:.0f} {h:.0f}" '
        f'font-family="ui-monospace,SFMono-Regular,Menlo,Consolas,monospace" '
        f'font-size="{FS}">',
        f'<title>{escape(title or "workmap")}</title>',
        f'<rect width="100%" height="100%" rx="10" fill="{BG}"/>',
    ]
    for row, line in enumerate(lines):
        y = PAD + row * LH + FS
        x = PAD
        for chunk, (fg, bg, extra) in runs(line):
            wide = T.disp_width(chunk)
            if not wide:
                continue
            top = y - FS + 3.5
            if bg:
                body.append(
                    f'<rect x="{x:.2f}" y="{top:.2f}" '
                    f'width="{wide * CW:.2f}" height="{LH:.2f}" fill="{bg}"/>')
            # Split the run into block glyphs (rects) and everything else
            # (text), so a column of borders joins up instead of dashing.
            text, tx = "", x
            cx = x
            for ch in chunk:
                if ch in BLOCKS:
                    if text.strip():
                        body.append(
                            f'<text x="{tx:.2f}" y="{y:.2f}" fill="{fg}"'
                            f'{extra} xml:space="preserve">{escape(text)}</text>')
                    text, tx = "", cx + CW
                    off, w = BLOCKS[ch]
                    body.append(
                        f'<rect x="{cx + off * CW:.2f}" y="{top:.2f}" '
                        f'width="{max(w * CW, 1.0):.2f}" height="{LH:.2f}" '
                        f'fill="{fg}"/>')
                else:
                    text += ch
                cx += T.disp_width(ch) * CW
            if text.strip():
                body.append(
                    f'<text x="{tx:.2f}" y="{y:.2f}" fill="{fg}"'
                    f'{extra} xml:space="preserve">{escape(text)}</text>')
            x += wide * CW
    body.append("</svg>")
    return "\n".join(body)


# ------------------------------------------------------- a desk that is not real
def session(kind, label, mb, wid=None, pids=()):
    return Session(kind=kind, label=label, mb=mb, window_id=wid,
                   pids=list(pids), cmds={p: label for p in pids})


def desk() -> tui.Desk:
    """Projects nobody owns, holding memory nobody is using."""
    d = tui.Desk.__new__(tui.Desk)
    d.projects = [
        Project(name="acme-api", path=None, profile="Homebrew", sessions=[
            session("window", "Rework the billing webhook retries", 612, wid=1),
            session("bg", "npm dev:worker", 318, pids=[41201]),
            session("bg", "esbuild", 96, pids=[41208]),
        ]),
        Project(name="acme-web", path=None, profile="Ocean", sessions=[
            session("window", "Ship the new pricing page", 447, wid=2),
            session("window", "vite", 128, wid=3),
        ]),
        Project(name="marketing-site", path=None, profile="Grass", sessions=[
            session("bg", "astro", 146, pids=[38210]),
            session("bg", "astro", 146, pids=[38402]),
            session("bg", "astro", 141, pids=[39118]),
        ]),
        Project(name="docs-site", path=None, profile="Red Sands", sessions=[
            session("window", "claude", 88, wid=4),
        ]),
    ]
    d.mem = {"free_mb": 214, "swap_mb": "6704.5"}
    d.tracked = sum(p.mb for p in d.projects)
    d.bg_all = sum(1 for p in d.projects for s in p.sessions if s.kind == "bg")
    d.profiles = ["Ocean", "Grass", "Red Sands", "Homebrew", "Pro"]
    d.cursor, d.scroll, d.color_cursor = 0, 0, 0
    d.expanded, d.mode = set(), "list"
    d.message, d.pending, d.blocked, d.advice = "", None, "", ""
    d._armed_sessions = []
    return d


def frame(d: tui.Desk, cols: int, rows: int) -> list[str]:
    """One composed frame, through the same path draw() uses."""
    inner = W.inner_width(cols)
    header = d._header_lines(cols)
    body, spans = d._build_body(cols)
    close = [W.box_bot(inner)]
    footer = d._fit_footer(cols, rows, len(header) + len(close), len(body))
    view = max(1, rows - len(header) - len(close) - len(footer))
    d.scroll = d._scroll_for(len(body), view, spans)
    window = body[d.scroll:d.scroll + view]
    return (header + [W.box_row(inner, ln) for ln in window] + close + footer)


def main() -> int:
    docs = REPO / "docs"
    docs.mkdir(exist_ok=True)

    d = desk()
    (docs / "desk.svg").write_text(
        to_svg(frame(d, 94, 30), "workmap: the desk map"), encoding="utf-8")
    print(f"  wrote {docs / 'desk.svg'}")

    # The same desk with `k` pressed on acme-api: the prompt that names every
    # process before anything is signalled. That is the screen worth showing,
    # because it is the one that says a count and a size are not consent.
    d = desk()
    d._handle_list("k")
    (docs / "confirm.svg").write_text(
        to_svg(frame(d, 94, 30), "workmap: confirming a kill"), encoding="utf-8")
    print(f"  wrote {docs / 'confirm.svg'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
