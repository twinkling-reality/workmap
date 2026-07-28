"""How setup looks.

Setup is the first thing anybody sees, and it is the only screen that has to
sell the tool before the tool has done anything. So it uses the same vocabulary
as the desk, rounded panels, the hairline rail, one restrained palette, and
not a second style invented for the occasion.

Presentation only. Every decision setup makes lives in `workmap/setup.py`;
nothing here knows what a root or an agent is, which is why it can be rendered
into a string and asserted on.
"""
from __future__ import annotations

import itertools
import os
import sys
import threading
import time

from .text import (AMBER, BOLD, DIM, RESET, cell, fg, strip_ansi)
from .widgets import RAIL_ON, box_bot, box_row, box_top, frame_width

# Progress glyphs. Filled / current / not yet, the same "state at a glance"
# idea as the project rail, so the two screens read as one product.
DONE, CURRENT, TODO = "●", "◆", "○"
CHECK, CROSS = "✓", "·"

ACCENT = 111        # the blue the panels lean on
MUTED = 244

SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
FRAME_S = 0.08
REVEAL_S = 0.035    # per-row stagger; small enough to feel like one motion


def colour() -> bool:
    """Style output? Not when piped, and not when asked not to.

    NO_COLOR is honoured because a setup screen is exactly the kind of thing
    people capture into an issue or a terminal recording.
    """
    if os.environ.get("NO_COLOR"):
        return False
    return sys.stdout.isatty()


def animate() -> bool:
    """Motion is for people watching. Never for pipes, CI, or a recording."""
    return colour() and not os.environ.get("WORKMAP_NO_ANIM")


def _style(s: str, *codes: str) -> str:
    return "".join(codes) + s + RESET if colour() else s


def plain(line: str) -> str:
    """Drop styling when nobody can see it.

    The panel helpers in widgets.py always colour their borders, they were
    written for a TUI, which is only ever on a terminal. Setup is not: people
    pipe it, capture it into issues, and run it in CI, and escape codes in a
    pasted transcript are noise.
    """
    return line if colour() else strip_ansi(line)


def say(line: str = "") -> None:
    """One line, styled only if it will be seen."""
    print(plain(line))


def width() -> int:
    try:
        cols = os.get_terminal_size().columns
    except OSError:
        cols = 80
    # No cap of its own: `frame_width` already stops at FRAME_MAX. This used
    # to read `min(cols, 100)`, which says a setup panel can be a hundred
    # columns wide. It cannot, at any width, and a second ceiling written in
    # a different number is a ceiling somebody will one day raise.
    return frame_width(max(46, cols))


def rail(step: int, total: int) -> str:
    """● ● ◆ ○, where you are, without spending a line saying so."""
    marks = []
    for i in range(1, total + 1):
        if i < step:
            marks.append(_style(DONE, fg(ACCENT)))
        elif i == step:
            marks.append(_style(CURRENT, fg(ACCENT), BOLD))
        else:
            marks.append(_style(TODO, DIM))
    return " ".join(marks)


def panel(title: str, body: list[str], *, step: int, total: int) -> list[str]:
    """One step, framed. `body` lines may carry ANSI; they are padded safely."""
    inner = width() - 4
    head = _style("workmap setup", BOLD)
    lines = [box_top(inner, title=head, tail=rail(step, total)), box_row(inner)]
    lines.append(box_row(inner, "  " + _style(title, BOLD)))
    lines.append(box_row(inner))
    for line in body:
        lines.append(box_row(inner, "  " + line if line else ""))
    lines.append(box_row(inner))
    lines.append(box_bot(inner))
    return lines


def render(lines: list[str], *, stagger: bool = True) -> None:
    """Print a panel, one row at a time when someone is watching."""
    delay = REVEAL_S if (stagger and animate()) else 0
    for line in lines:
        sys.stdout.write(plain(line) + "\n")
        if delay:
            sys.stdout.flush()
            time.sleep(delay)
    if not delay:
        sys.stdout.flush()


def found(label: str, detail: str = "", *, ok: bool = True) -> str:
    """A checklist row: mark, name, and a dim detail column."""
    mark = _style(CHECK, fg(ACCENT)) if ok else _style(CROSS, DIM)
    name = cell(label, 12)
    name = _style(name, BOLD) if ok else _style(name, DIM)
    return f"{mark} {name}{_style(detail, DIM)}"


def listing(text: str, *, ok: bool = False) -> str:
    """A checklist row whose label is prose, not a name to line up."""
    mark = _style(CHECK, fg(ACCENT)) if ok else _style(CROSS, DIM)
    return f"{mark} {_style(text, DIM)}"


def path_label(path) -> str:
    """`~/dev/Company` rather than the whole thing.

    Panels are a fixed measure and paths are the longest thing in them, so
    the part that identifies the directory is the part worth keeping.
    """
    text = str(path)
    home = str(os.path.expanduser("~"))
    if text == home:
        return "~"
    if text.startswith(home + os.sep):
        return "~" + text[len(home):]
    return text


def command(cmd: str) -> str:
    """Something you can literally type, on its own line.

    Paired with command_note() underneath rather than a description beside
    it: `work acme-api` plus a sentence does not fit across a panel, and a
    command that wraps is a command you cannot copy.
    """
    return f"{_style(RAIL_ON, fg(ACCENT))} {_style(cmd, BOLD)}"


def command_note(what: str) -> str:
    """What the command above does."""
    return f"  {_style(what, DIM)}"


def note(text: str) -> str:
    return _style(text, DIM)


def warn(text: str) -> str:
    return _style(text, AMBER)


def bullet(text: str) -> str:
    return f"{_style(RAIL_ON, fg(ACCENT))} {text}"


def spin(label: str, work):
    """Run `work()` behind a spinner. The spinner tracks real work only.

    If the work finishes instantly the spinner is never drawn, because a
    loader for something that did not take time is a small lie.
    """
    if not animate():
        result = work()
        say("  " + listing(label, ok=True))
        return result

    box: dict = {}

    def run():
        try:
            box["value"] = work()
        except BaseException as exc:  # surfaced by the caller
            box["error"] = exc

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    for frame in itertools.cycle(SPINNER):
        thread.join(timeout=FRAME_S)
        if not thread.is_alive():
            break
        sys.stdout.write(f"\r  {_style(frame, fg(ACCENT))} {note(label)}")
        sys.stdout.flush()
    sys.stdout.write("\r\033[2K")
    if "error" in box:
        raise box["error"]
    return box.get("value")


def ask(question: str, *, enter_does: str, default: str = "") -> str:
    """A question, and what the Enter key will do about it.

    `enter_does` is not optional on purpose. The first version of this screen
    rendered "change them? colon-separated paths [keep]" and the first person
    to use it did not know that pressing Enter would move on, a prompt that
    does not name its own default is a prompt you have to guess at.
    """
    arrow = _style("›", fg(ACCENT))
    hint = _style(f"(Enter = {enter_does})", DIM)
    try:
        answer = input(f"  {arrow} {question}  {hint}  ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return default
    return answer or default


def title_card(steps: list[str]) -> list[str]:
    """What is about to happen, and how to get through it.

    Listing the steps up front costs four lines and buys the thing every
    setup screen is missing: knowing how long this is and what it wants.
    """
    inner = width() - 4
    out = [
        box_top(inner, title=_style("workmap", BOLD)),
        box_row(inner),
        box_row(inner, "  " + _style("Let's get you set up.", BOLD)),
        box_row(inner),
    ]
    for i, step in enumerate(steps, 1):
        out.append(box_row(inner, f"  {_style(str(i), fg(ACCENT), BOLD)}  {step}"))
    out.append(box_row(inner))
    out.append(box_row(inner, "  " + _style(
        "Each question suggests an answer in grey.", DIM)))
    out.append(box_row(inner, "  " + _style(
        "Press Enter to take it, or type your own.", DIM)))
    out.append(box_row(inner))
    out.append(box_bot(inner))
    return out


def done_card(lines: list[str], title: str = "you're all set") -> list[str]:
    """The last screen. `title` because a run where a step was skipped is not
    one where you are all set, and saying so anyway is the kind of small lie
    that makes the rest of the screen worth less."""
    inner = width() - 4
    head = (fg(ACCENT) + BOLD + title + RESET if colour() else title)
    out = [box_top(inner, title=head), box_row(inner)]
    for line in lines:
        out.append(box_row(inner, "  " + line if line else ""))
    out.append(box_row(inner))
    out.append(box_bot(inner))
    return out
