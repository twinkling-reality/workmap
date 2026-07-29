"""Terminal drivers, and the contract every one of them meets.

One driver exists. The point of this package is that the second one is a new
file rather than a diff against the first, and that "the contract" is a list
something can be checked against instead of a paragraph at the top of a module.

    CONTRACT   the names a driver must define, and what each is for
    for_host() pick the driver for the terminal we are actually running in

A driver is a plain module. There is no base class, because there is nothing
to share: two drivers speaking to two different applications have no
implementation in common, only a shape. `tests/test_driver_contract.py` checks
the shape.
"""
from __future__ import annotations

import os

# Every name a driver has to define, and why it exists. The prose is here
# rather than in a docstring because the conformance test reads these keys, so
# adding a capability to the contract and forgetting to check for it is not
# possible.
CONTRACT = {
    # -- reading ----------------------------------------------------------
    "list_terminal_tabs":
        "-> [{window_id:int, title:str, tty:str, profile:str}] for every tab "
        "open. The desk is built from this and nothing else.",
    "terminal_status":
        '-> {"ok": bool, "reason": str, "fix": str}. Why the last query '
        "failed, so the UI can say so instead of drawing an empty desk and "
        "implying the machine is idle, and what the reader can do about it. "
        "`fix` is empty when there is nothing useful to suggest: only one of "
        "these failures is a permission problem, and the Automation "
        "instructions were once printed for all of them.",
    "owner_pids":
        "(ps rows) -> pids of the emulator itself. The orphan sweep decides "
        "a process is nobody's by walking its ancestry, and this is what "
        "makes a live session somebody's. The one that is easy to leave out "
        "and expensive to get wrong.",
    "list_profiles":
        "-> [{name, swatch}] of the colour schemes this emulator has.",
    "available_profile_names":
        "-> {str}. Just the names, for validating a remembered choice.",
    "unsupported_host":
        '-> "" if this driver can drive the terminal we are in, else why not.',
    "desktop_bounds":
        "-> (left, top, right, bottom) of the usable screen.",
    # -- changing ---------------------------------------------------------
    "set_window_titles": "({window_id: title}) -> None. Batched.",
    "set_front_title": "(title) -> None. The front tab only, no scan.",
    "paint_front_window": "(profile) -> None. The front tab only, no scan.",
    "apply_profile": "([window_id], profile) -> None.",
    "place_windows":
        "([(window_id, (l, t, r, b))]) -> int, how many actually moved. One "
        "call, not one per window. Not how many were asked to: macOS window "
        "tiling accepts the write and discards it, so an emulator that cannot "
        "move a window has to say so rather than let the caller claim it did.",
    "close_windows":
        "([window_id]) -> int, how many actually closed. Not how many were "
        "asked to: an emulator may refuse, and saying so is the contract.",
    "focus_window": "(window_id) -> None.",
    "ensure_title_settings":
        "() -> None. Idempotent. Turn off whatever noise the emulator puts in "
        "a title by default, once per process.",
}

# What each driver answers to, by $TERM_PROGRAM. A terminal absent from here
# is not unsupported, it is undriven: workmap still runs, and says which desk
# it is actually showing you.
BY_TERM_PROGRAM = {
    "Apple_Terminal": "apple_terminal",
}

DEFAULT = "apple_terminal"


def for_host(term_program: str | None = None):
    """The driver for the terminal we are running in, or the default.

    Falling back rather than failing is deliberate. Running workmap from
    inside another emulator is not an error, it just means the desk you are
    shown is not the desk in front of you, and `unsupported_host()` is what
    says so. Refusing to start would be worse: the orphans are still real.
    """
    if term_program is None:
        term_program = os.environ.get("TERM_PROGRAM", "")
    name = BY_TERM_PROGRAM.get(term_program.strip(), DEFAULT)
    return load(name)


def load(name: str):
    from importlib import import_module
    return import_module(f".{name}", __name__)
