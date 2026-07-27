"""The terminal driver, whichever one this machine needs.

Everything above this line in the layer order talks to `terminal.something()`
and does not know or care which emulator is answering. Everything below it is
one module per emulator in `drivers/`.

This file used to *be* the Terminal.app driver, which meant the seam the
README described was really just a promise that nobody had reached past it.
Now it is a selector: it picks a driver once, at import, from $TERM_PROGRAM,
and re-exports its contract. Consumers were not changed, because there was
nothing about them to change, which is the evidence the seam was in the right
place.

To add an emulator: write `drivers/<name>.py` satisfying `drivers.CONTRACT`,
add it to `drivers.BY_TERM_PROGRAM`, and make it pass
`tests/test_driver_contract.py`. Nothing else in the package should need to
know it exists.
"""
from __future__ import annotations

from . import drivers

driver = drivers.for_host()

# The contract, re-exported. Written out rather than star-imported so that
# reading this file tells you the whole surface, and so a driver that is
# missing one of these fails at import here rather than at the keypress that
# happens to need it.
list_terminal_tabs = driver.list_terminal_tabs
terminal_status = driver.terminal_status
owner_pids = driver.owner_pids
list_profiles = driver.list_profiles
available_profile_names = driver.available_profile_names
unsupported_host = driver.unsupported_host
desktop_bounds = driver.desktop_bounds

set_window_titles = driver.set_window_titles
set_front_title = driver.set_front_title
paint_front_window = driver.paint_front_window
apply_profile = driver.apply_profile
place_windows = driver.place_windows
close_windows = driver.close_windows
focus_window = driver.focus_window
ensure_title_settings = driver.ensure_title_settings

# Not part of the contract, but the escaping helper is exercised directly by
# tests and by anyone writing the next driver, so it stays reachable.
as_string = getattr(driver, "as_string", None)

__all__ = sorted(drivers.CONTRACT) + ["driver", "as_string"]
