#!/usr/bin/env python3
"""The contract every terminal driver has to meet.

One driver exists, so today this is a suite that one module passes. That is
still worth having: it turns a paragraph at the top of a file into something
that fails, and it is the thing a second driver gets written against instead
of against somebody's memory of what the first one did.

Every test here runs against *every* module in `workmap.drivers`. Adding
`drivers/iterm2.py` adds a column, not a file.

Nothing here talks to a real application. Where a driver has to be called to
prove something, its transport is stubbed and only its own parsing and
assembly run.
"""
from __future__ import annotations

import inspect
import pkgutil
import unittest
from importlib import import_module
from unittest import mock

import _helpers  # noqa: F401  (path setup, state redirect)

from workmap import drivers


def every_driver():
    """Each driver module in the package, by name."""
    found = []
    for info in pkgutil.iter_modules(drivers.__path__):
        if not info.name.startswith("_"):
            found.append((info.name, import_module(f"workmap.drivers.{info.name}")))
    return sorted(found)


DRIVERS = every_driver()


class ThereIsAtLeastOne(unittest.TestCase):
    def test_drivers_were_found(self):
        """Every other test loops over DRIVERS, so an empty list would make
        this whole file pass by doing nothing."""
        self.assertTrue(DRIVERS, "no drivers found in workmap.drivers")

    def test_the_contract_is_not_empty(self):
        self.assertGreater(len(drivers.CONTRACT), 10)


class EveryDriverDefinesTheContract(unittest.TestCase):
    def test_nothing_is_missing(self):
        for name, mod in DRIVERS:
            missing = [fn for fn in drivers.CONTRACT if not hasattr(mod, fn)]
            self.assertEqual(missing, [], f"{name} is missing {missing}")

    def test_they_are_all_callable(self):
        for name, mod in DRIVERS:
            for fn in drivers.CONTRACT:
                self.assertTrue(callable(getattr(mod, fn)),
                                f"{name}.{fn} is not callable")

    def test_the_selector_re_exports_every_one(self):
        """terminal.py names the contract explicitly rather than star
        importing, so a driver missing a name fails at import instead of at
        the keypress that happens to need it."""
        from workmap import terminal
        missing = [fn for fn in drivers.CONTRACT if not hasattr(terminal, fn)]
        self.assertEqual(missing, [])

    def test_the_contract_documents_each_name(self):
        for fn, why in drivers.CONTRACT.items():
            self.assertTrue(why.strip(), f"{fn} has no description")


class Signatures(unittest.TestCase):
    """Callers pass the same arguments whichever driver answers."""

    EXPECTED = {
        "list_terminal_tabs": 0,
        "terminal_status": 0,
        "owner_pids": 1,
        "list_profiles": 0,
        "available_profile_names": 0,
        "unsupported_host": 0,
        "desktop_bounds": 0,
        "set_window_titles": 1,
        "set_front_title": 1,
        "paint_front_window": 1,
        "apply_profile": 2,
        "place_windows": 1,
        "close_windows": 1,
        "focus_window": 1,
        "ensure_title_settings": 0,
    }

    def test_the_expected_arity_covers_the_contract(self):
        self.assertEqual(sorted(self.EXPECTED), sorted(drivers.CONTRACT))

    def test_each_takes_what_the_contract_says(self):
        for name, mod in DRIVERS:
            for fn, arity in self.EXPECTED.items():
                sig = inspect.signature(getattr(mod, fn))
                required = [p for p in sig.parameters.values()
                            if p.default is inspect.Parameter.empty
                            and p.kind in (p.POSITIONAL_ONLY,
                                           p.POSITIONAL_OR_KEYWORD)]
                self.assertEqual(len(required), arity,
                                 f"{name}.{fn}{sig} wants {len(required)} "
                                 f"required args, contract says {arity}")


class OwnerPids(unittest.TestCase):
    """The one that is easy to leave out and expensive to get wrong.

    The leftover sweep decides a process is nobody's by walking its ancestry.
    If a driver cannot name the emulator's own processes, every live session
    in every tab looks unowned and gets offered for killing. On the
    Terminal.app driver this worked by accident for a while, because
    Terminal.app is a .app bundle and the sweep already skips those. A driver
    whose emulator is a plain Homebrew binary has no such luck.
    """

    def test_it_finds_the_emulator_in_a_process_table(self):
        for name, mod in DRIVERS:
            host = getattr(mod, "HOST_EXECUTABLE", None)
            self.assertTrue(host, f"{name} does not say what it drives")
            rows = [
                {"pid": 1, "cmd": "/sbin/launchd"},
                {"pid": 42, "cmd": f"/Applications/{host} -psn_0_1"},
                {"pid": 99, "cmd": "node /x/node_modules/.bin/vite"},
            ]
            self.assertEqual(mod.owner_pids(rows), {42},
                             f"{name} cannot find its own emulator")

    def test_it_claims_nothing_when_the_emulator_is_absent(self):
        rows = [{"pid": 1, "cmd": "/sbin/launchd"},
                {"pid": 99, "cmd": "npm run dev"}]
        for name, mod in DRIVERS:
            self.assertEqual(mod.owner_pids(rows), set(), name)

    def test_it_survives_an_empty_table(self):
        for name, mod in DRIVERS:
            self.assertEqual(mod.owner_pids([]), set(), name)


class StatusIsAlwaysAnswerable(unittest.TestCase):
    def test_the_shape_is_right(self):
        for name, mod in DRIVERS:
            status = mod.terminal_status()
            self.assertIsInstance(status, dict, name)
            self.assertIn("ok", status, name)
            self.assertIn("reason", status, name)
            self.assertIsInstance(status["ok"], bool, name)
            self.assertIsInstance(status["reason"], str, name)

    def test_it_is_a_copy_not_the_drivers_own_state(self):
        """A caller that mutated the answer would silently change what every
        later scan believes about the terminal."""
        for name, mod in DRIVERS:
            first = mod.terminal_status()
            first["ok"] = not first["ok"]
            self.assertNotEqual(mod.terminal_status(), first, name)


class UnsupportedHost(unittest.TestCase):
    def test_it_says_nothing_when_it_can_drive_what_we_are_in(self):
        for name, mod in DRIVERS:
            own = getattr(mod, "HOST_TERM_PROGRAM", None)
            self.assertTrue(own, f"{name} does not say what it answers to")
            with mock.patch.dict("os.environ", {"TERM_PROGRAM": own}):
                self.assertEqual(mod.unsupported_host(), "", name)

    def test_it_explains_itself_somewhere_else(self):
        for name, mod in DRIVERS:
            with mock.patch.dict("os.environ", {"TERM_PROGRAM": "Ghostty"}):
                said = mod.unsupported_host()
            self.assertTrue(said, f"{name} said nothing about a foreign host")
            self.assertIn("Ghostty", said,
                          "it has to name what the user is actually in")

    def test_an_unset_term_program_is_not_treated_as_foreign(self):
        """Plenty of ways to end up without one: a cron job, an ssh session,
        a pty. Guessing wrong here means telling people their desk is not
        their desk."""
        for name, mod in DRIVERS:
            with mock.patch.dict("os.environ", {"TERM_PROGRAM": ""}):
                self.assertEqual(mod.unsupported_host(), "", name)


class ClosingReportsReality(unittest.TestCase):
    def test_closing_nothing_closes_nothing(self):
        for name, mod in DRIVERS:
            self.assertEqual(mod.close_windows([]), 0, name)

    def test_it_returns_a_count_not_a_promise(self):
        """An emulator may refuse. Terminal.app does, for any window whose
        process has already exited, and it does not report an error. Returning
        len(asked) made workmap claim windows that were still on screen.

        Only the declared shape is checked here, because proving the count is
        real means stubbing a transport this suite cannot know the shape of.
        Each driver owes that test to itself: the Terminal.app one is
        test_applescript.ClosingWindows.
        """
        for name, mod in DRIVERS:
            returns = inspect.signature(mod.close_windows).return_annotation
            # `from __future__ import annotations` leaves these as strings.
            self.assertIn(returns, (int, "int"),
                          f"{name}.close_windows must return how many closed")

    def test_each_driver_proves_its_own_count_somewhere(self):
        """The generic check above is weak on purpose, so this makes sure the
        specific one exists rather than assuming somebody wrote it.

        It looks for a test that *imports the driver and calls its
        close_windows*. It used to look for the two words "close_windows" and
        the driver's name anywhere in any test file's text, which this file
        satisfies for itself: its own docstring says "Adding
        `drivers/iterm2.py` adds a column, not a file", so a driver called
        iterm2 passed with no test at all. Substring membership is not
        evidence, which is the lesson this codebase keeps relearning.
        """
        import ast
        from pathlib import Path
        suites = Path(__file__).parent
        proven = set()
        for path in suites.glob("test_*.py"):
            if path.name == Path(__file__).name:
                continue          # the generic checks live here; they are not it
            tree = ast.parse(path.read_text())
            imported = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.module:
                    if node.module.endswith("drivers"):
                        imported.update(a.name for a in node.names)
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        parts = alias.name.split(".")
                        if "drivers" in parts:
                            imported.add(parts[-1])
            calls = {n.func.attr for n in ast.walk(tree)
                     if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
            if "close_windows" in calls:
                proven |= imported
        for name, _ in DRIVERS:
            self.assertIn(name, proven,
                          f"no test imports {name} and calls its close_windows")


class SelectingADriver(unittest.TestCase):
    def test_the_host_map_points_at_drivers_that_exist(self):
        available = {name for name, _ in DRIVERS}
        for term_program, driver_name in drivers.BY_TERM_PROGRAM.items():
            self.assertIn(driver_name, available,
                          f"{term_program} maps to a driver that is not there")
        self.assertIn(drivers.DEFAULT, available)

    def test_a_known_terminal_gets_its_own_driver(self):
        for term_program, driver_name in drivers.BY_TERM_PROGRAM.items():
            picked = drivers.for_host(term_program)
            self.assertTrue(picked.__name__.endswith(driver_name),
                            f"{term_program} got {picked.__name__}")

    def test_an_unknown_terminal_falls_back_rather_than_failing(self):
        """Running from another emulator is not an error. The desk shown is
        not the desk in front of you, which unsupported_host() says, but the
        leftovers are still real and still worth quitting."""
        picked = drivers.for_host("Ghostty")
        self.assertTrue(picked.__name__.endswith(drivers.DEFAULT))

    def test_no_terminal_at_all_still_picks_something(self):
        self.assertIsNotNone(drivers.for_host(""))


if __name__ == "__main__":
    unittest.main(verbosity=2)
