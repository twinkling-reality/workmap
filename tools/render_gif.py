#!/usr/bin/env python3
"""Animate the desk, without a desk.

Same trick as render_svg.py, one step further: drive the real key handlers
through a short session, render every frame the way draw() would, and stitch
the frames into a GIF. Nothing is recorded and nothing is acted out. Press `k`
here and the real _handle_list runs, arms the real confirmation with the real
processes on it, and `y` calls the real kill path against a stubbed signal.

That matters for more than tidiness: a recorded GIF drifts the moment a
column moves, and a hand-made one can show a tool that never existed. This one
cannot claim anything the code does not do.

    python3 tools/render_gif.py        # writes docs/desk.gif, docs/work.gif

Needs Chrome to turn SVG into pixels and ffmpeg to assemble. Both are
build-time only; the package itself still has no dependencies.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tools"))

from render_svg import (desk, frame, ink_width, to_svg, CW, LH, PAD, FS,  # noqa: E402
                        BG, FG, runs)
from unittest import mock                                                  # noqa: E402

CHROME = ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
          "/Applications/Chromium.app/Contents/MacOS/Chromium",
          shutil.which("chromium") or "", shutil.which("google-chrome") or "")

COLS, ROWS = 94, 30


def chrome() -> str:
    for path in CHROME:
        if path and Path(path).exists():
            return path
    sys.exit("needs Chrome or Chromium to rasterise the frames")


# Rasterise at twice the layout size. The README displays these at their
# logical width, so a 1x render was being scaled up by the browser and every
# glyph came out interpolated. Chrome does the supersampling for us.
SCALE = 2


def png(svg_text: str, out: Path, tmp: Path, width: int, height: int) -> None:
    src = tmp / "frame.svg"
    src.write_text(svg_text, encoding="utf-8")
    subprocess.run(
        [chrome(), "--headless", "--disable-gpu", "--hide-scrollbars",
         f"--force-device-scale-factor={SCALE}",
         f"--screenshot={out}", f"--window-size={width},{height}",
         f"file://{src}"],
        capture_output=True, check=False,
    )


def assemble(frames: list[Path], out: Path, holds: list[int], fps: int = 10) -> None:
    """Frames into a looping GIF, with per-frame durations.

    ffmpeg's concat demuxer takes a duration per entry, which is what lets a
    frame sit still while the reader takes it in and then move quickly through
    the parts that are just motion.
    """
    listing = out.parent / "_frames.txt"
    lines = []
    for path, hold in zip(frames, holds):
        lines.append(f"file '{path}'")
        lines.append(f"duration {hold / fps:.2f}")
    lines.append(f"file '{frames[-1]}'")     # concat needs the last one twice
    listing.write_text("\n".join(lines), encoding="utf-8")
    palette = out.parent / "_palette.png"
    common = ["-f", "concat", "-safe", "0", "-i", str(listing)]
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *common,
                    "-vf", "palettegen=stats_mode=diff", str(palette)],
                   check=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *common,
                    "-i", str(palette), "-lavfi",
                    "paletteuse=dither=bayer:bayer_scale=3", "-loop", "0",
                    str(out)], check=True)
    listing.unlink(missing_ok=True)
    palette.unlink(missing_ok=True)


# --------------------------------------------------------------- the desk gif
def desk_frames() -> list[tuple[list[str], int]]:
    """(frame, how long to hold it), driving the real handlers.

    The story is the one the tool is for: here is everything you have open,
    here is what is already dead, here is it gone.
    """
    d = desk()
    out = [(frame(d, COLS, ROWS), 14)]           # the desk, long enough to read

    d._handle_list("down")                       # move to acme-web
    out.append((frame(d, COLS, ROWS), 5))
    d._handle_list("down")                       # marketing-site: three orphans
    out.append((frame(d, COLS, ROWS), 8))

    d._handle_list("k")                          # the confirmation, by name
    out.append((frame(d, COLS, ROWS), 22))

    # `y` runs the real kill path. Only the signal itself is stubbed, and the
    # scan that would follow is replaced with the desk minus what was quit.
    quit_pids = {p for s in d._armed_sessions for p in s.pids}

    def rescanned():
        """What build_projects() would return once those pids are gone."""
        for project in d.projects:
            project.sessions = [s for s in project.sessions
                                if not (set(s.pids) & quit_pids)]
        return [p for p in d.projects if p.sessions]

    # The real refresh_data() runs. A stub of it used to stand in, and its
    # cursor rule was `min(cursor, len - 1)` where the real one keeps the
    # selection by project name and falls back to the first: after the project
    # under the cursor disappeared the two landed on different rows, so the
    # payoff frame showed a selection the shipped code cannot produce.
    app = sys.modules["workmap.tui.app"]
    with mock.patch.object(app.actions, "kill_sessions",
                           return_value={"sessions": 3, "pids": 3, "mb": 433}), \
         mock.patch.object(app.scan, "build_projects", rescanned), \
         mock.patch.object(app.procs, "mem_summary", return_value=d.mem), \
         mock.patch.object(app.terminal, "list_profiles",
                           return_value=[{"name": n} for n in d.profiles]), \
         mock.patch.object(app.terminal, "terminal_status",
                           return_value={"ok": True, "reason": "", "fix": ""}), \
         mock.patch.object(app.terminal, "unsupported_host", return_value=""), \
         mock.patch.object(app, "roots_advice", return_value=""):
        d._handle_list("y")
    out.append((frame(d, COLS, ROWS), 26))       # gone, and the total is down
    return out


# --------------------------------------------------------------- the work gif
WORK_SESSION = [
    ("$ work", 6),
    ("$ work\n   1) acme-api\n   2) acme-web\n   3) docs-site\n"
     "   4) marketing-site\nWhich project? (number or name)  ", 14),
    ("$ work\n   1) acme-api\n   2) acme-web\n   3) docs-site\n"
     "   4) marketing-site\nWhich project? (number or name)  1", 6),
    ("$ work\n   1) acme-api\n   2) acme-web\n   3) docs-site\n"
     "   4) marketing-site\nWhich project? (number or name)  1\n"
     "Agent:\n  1) claude  (default)\n  2) codex\n  3) none\n"
     "Pick a number or name [Enter=claude]: ", 16),
    ("$ work\n   1) acme-api\n   2) acme-web\n   3) docs-site\n"
     "   4) marketing-site\nWhich project? (number or name)  1\n"
     "Agent:\n  1) claude  (default)\n  2) codex\n  3) none\n"
     "Pick a number or name [Enter=claude]: \n"
     "~/dev/acme-api $ claude", 20),
]


def work_frames() -> list[tuple[list[str], int]]:
    """`work` is shell output, so these are the lines it prints.

    Written out rather than driven, because the parts with logic in them are
    already covered: cli.pick_agent and cli.print_no_such_project are tested,
    and what is left is a shell function printing a list.
    """
    from workmap.tui.text import BOLD, DIM, RESET, fg
    out = []
    for text, hold in WORK_SESSION:
        lines = []
        for raw in text.split("\n"):
            if raw.startswith("$ ") or raw.startswith("~/"):
                prompt, _, rest = raw.partition("$ ")
                lines.append(f"{DIM}{prompt}${RESET} {BOLD}{rest}{RESET}"
                             if prompt else f"{DIM}${RESET} {BOLD}{rest}{RESET}")
            elif raw.strip().startswith(tuple("1234")) and ")" in raw:
                num, _, name = raw.partition(")")
                lines.append(f"{fg(111)}{num}){RESET}{name}")
            else:
                lines.append(f"{DIM}{raw}{RESET}" if raw else "")
        while len(lines) < 12:
            lines.append("")
        out.append((lines, hold))
    return out


def build(name: str, frames, title: str) -> None:
    docs = REPO / "docs"
    docs.mkdir(exist_ok=True)
    # One canvas for every frame, measured across all of them first. Sizing
    # each as it is rendered gives ffmpeg a stream whose dimensions change
    # halfway through, which it refuses to concatenate, and rightly: the
    # frames would jump.
    cols = max((_ink(line) for lines, _ in frames for line in lines),
               default=80)
    rows = max(len(lines) for lines, _ in frames)
    width = int(cols * CW + PAD * 2) + 20
    height = int(rows * LH + PAD * 2) + 20

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        paths, holds = [], []
        for i, (lines, hold) in enumerate(frames):
            # Pad every frame to the tallest, so the canvas never resizes.
            padded = list(lines) + [""] * (rows - len(lines))
            out = tmp / f"{i:03d}.png"
            # One canvas for every frame. to_svg used to size each one from
            # its own longest line, so a shorter frame produced a smaller
            # document inside this fixed window and the picture shrank and
            # showed a white band partway through the animation.
            png(to_svg(padded, title, cols=cols, rows=rows), out, tmp,
                width, height)
            paths.append(out)
            holds.append(hold)
        assemble(paths, docs / name, holds)
    size = (docs / name).stat().st_size
    print(f"  wrote {docs / name}  ({size // 1024} KB, {len(frames)} frames)")


def _ink(line: str) -> int:
    return ink_width(line)


def main() -> int:
    build("desk.gif", desk_frames(), "workmap")
    build("work.gif", work_frames(), "work")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
