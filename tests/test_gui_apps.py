#!/usr/bin/env python3
"""GUI applications are never leftovers.

Regression tests for a live incident: ChatGPT.app's renderer processes were
classified as orphaned `codex` leftovers and SIGKILLed on every `k`. The kill
worked perfectly — the app just respawned them, so the count never went down
and the user was force-quitting pieces of a running application on a loop.

The command strings below are verbatim from the machine it happened on.
"""
from __future__ import annotations

import unittest

import _helpers  # noqa: F401  (path setup, state redirect)

from workmap.model import classify_cmd, executable_of, is_gui_app

# The renderer whose --user-data-dir argument contains the literal "codex --".
CHATGPT_RENDERER = (
    "/Applications/ChatGPT.app/Contents/Frameworks/Codex Framework.framework/"
    "Versions/150.0.7871.128/Helpers/Codex (Renderer).app/Contents/MacOS/"
    "Codex (Renderer) --type=renderer "
    "--user-data-dir=/Users/glendonchin/Library/Application Support/Codex "
    "--standard-schemes=app,codex-sandbox --enable-zero-copy"
)
CHATGPT_CODEX_CLI = (
    "/Applications/ChatGPT.app/Contents/Resources/codex "
    "-c features.code_mode_host=true app-server"
)
CURSOR_HELPER = (
    "/Applications/Cursor.app/Contents/Frameworks/Cursor Helper.app/"
    "Contents/MacOS/Cursor Helper --type=utility"
)
CLAUDE_DESKTOP = (
    "/Applications/Claude.app/Contents/Frameworks/Claude Helper.app/"
    "Contents/MacOS/Claude Helper --type=renderer"
)

# Genuine terminal processes that must still be recognised.
REAL_LEFTOVERS = {
    "npm run dev:web": "npm dev:web",
    "node /Users/x/dev/app/node_modules/vite/bin/vite.js": "vite",
    "/opt/homebrew/bin/node /Users/x/.nvm/versions/node/bin/claude": "claude",
    "/Users/x/.local/bin/cursor-agent --resume": "cursor-agent",
}


class ExecutablePath(unittest.TestCase):
    def test_stops_at_the_first_flag(self):
        self.assertEqual(executable_of("npm run dev:web"), "npm run dev:web")
        self.assertEqual(
            executable_of("/usr/bin/codex -c features=true"), "/usr/bin/codex")

    def test_keeps_spaces_inside_a_path(self):
        """Splitting on whitespace would truncate "Codex (Renderer)"."""
        self.assertTrue(
            executable_of(CHATGPT_RENDERER).endswith("Codex (Renderer)"))

    def test_a_bundle_path_in_an_argument_is_not_the_executable(self):
        cmd = "node build.js --icon /Applications/Foo.app/Contents/icon.png"
        self.assertEqual(executable_of(cmd), "node build.js")
        self.assertFalse(is_gui_app(cmd))


class GuiAppsAreNotLeftovers(unittest.TestCase):
    def test_the_chatgpt_renderer_that_caused_this(self):
        self.assertTrue(is_gui_app(CHATGPT_RENDERER))
        self.assertIsNone(classify_cmd(CHATGPT_RENDERER))

    def test_the_argument_that_fooled_the_old_matcher(self):
        """`--user-data-dir=.../Application Support/Codex --standard-schemes`
        contains "codex --", which used to be enough to mark it killable."""
        self.assertIn("codex --", CHATGPT_RENDERER.lower())
        self.assertIsNone(classify_cmd(CHATGPT_RENDERER))

    def test_bundled_cli_resources_are_owned_by_their_app(self):
        self.assertIsNone(classify_cmd(CHATGPT_CODEX_CLI))

    def test_other_desktop_agents_are_covered_by_the_same_rule(self):
        for cmd in (CURSOR_HELPER, CLAUDE_DESKTOP):
            self.assertIsNone(classify_cmd(cmd), cmd)


class RealLeftoversStillDetected(unittest.TestCase):
    """The fix must not buy safety by making the tool useless."""

    def test_terminal_processes_are_still_classified(self):
        for cmd, expected in REAL_LEFTOVERS.items():
            self.assertEqual(classify_cmd(cmd), expected, cmd)

    def test_none_of_them_look_like_gui_apps(self):
        for cmd in REAL_LEFTOVERS:
            self.assertFalse(is_gui_app(cmd), cmd)


class AnInterpreterIsNotAnApplication(unittest.TestCase):
    """A .app around an interpreter is packaging, not an application.

    Every Python on macOS lives inside one, including /usr/bin/python3, so
    the bundle rule made every Python dev server invisible to the sweep. That
    is a whole language's worth of exactly what the tool exists to find, and
    it was verified by starting a detached one and watching workmap report
    that there was nothing to quit.
    """

    SYSTEM_PYTHON = (
        "/Applications/Xcode.app/Contents/Developer/Library/Frameworks/"
        "Python3.framework/Versions/3.9/Resources/Python.app/Contents/MacOS/"
        "Python /Users/x/dev/app/node_modules/.bin/vite"
    )
    BREW_PYTHON = (
        "/opt/homebrew/Cellar/python@3.14/3.14.6/Frameworks/Python.framework/"
        "Versions/3.14/Resources/Python.app/Contents/MacOS/Python "
        "/Users/x/dev/app/server.py"
    )

    def test_the_bundle_is_still_there(self):
        """Premise: these really do sit inside a .app, which is why the old
        rule caught them."""
        for cmd in (self.SYSTEM_PYTHON, self.BREW_PYTHON):
            self.assertIn(".app/Contents/", executable_of(cmd))

    def test_but_they_are_not_applications(self):
        for cmd in (self.SYSTEM_PYTHON, self.BREW_PYTHON):
            self.assertFalse(is_gui_app(cmd), cmd)

    def test_so_a_python_dev_server_is_visible_again(self):
        self.assertEqual(classify_cmd(self.SYSTEM_PYTHON), "vite")

    def test_a_real_application_is_untouched_by_the_exception(self):
        """The narrowing keys on the executable being an interpreter. None of
        the processes the original incident was about are."""
        for cmd in (CHATGPT_RENDERER, CHATGPT_CODEX_CLI, CURSOR_HELPER,
                    CLAUDE_DESKTOP):
            self.assertTrue(is_gui_app(cmd), cmd)
            self.assertIsNone(classify_cmd(cmd), cmd)

    def test_an_interpreter_a_real_app_launched_is_still_owned(self):
        """What protects an app's helpers is the ancestry walk, not this rule.

        Verbatim from the live table: ChatGPT.app ships its own node, which
        this exception does un-exempt, and it stays protected because the app
        itself is above it.
        """
        rows = [
            {"pid": 75885, "ppid": 1,
             "cmd": "/Applications/ChatGPT.app/Contents/MacOS/ChatGPT"},
            {"pid": 75919, "ppid": 75885,
             "cmd": "/Applications/ChatGPT.app/Contents/Resources/codex "
                    "-c features.code_mode_host=true app-server"},
            {"pid": 92998, "ppid": 75919,
             "cmd": "/Applications/ChatGPT.app/Contents/Resources/cua_node/"
                    "bin/node --experimental-vm-modules /var/folders/x/k.js"},
        ]
        gui = {r["pid"] for r in rows if is_gui_app(r["cmd"])}
        parent = {r["pid"]: r["ppid"] for r in rows}
        self.assertNotIn(92998, gui, "premise: the bundled node is un-exempt")

        def owned(pid):
            seen = set()
            while pid and pid > 1 and pid not in seen:
                if pid in gui:
                    return True
                seen.add(pid)
                pid = parent.get(pid, 0)
            return False

        self.assertTrue(owned(92998),
                        "a bundled interpreter lost its app's protection")


class Ancestry(unittest.TestCase):
    """Second line of defence: a plain binary spawned BY a GUI app is still
    owned by it, even though its own path is not bundled."""

    def test_gui_owned_walks_the_parent_chain(self):
        rows = [
            {"pid": 100, "ppid": 1, "cmd": "/Applications/X.app/Contents/MacOS/X"},
            {"pid": 200, "ppid": 100, "cmd": "/opt/homebrew/bin/node helper.js"},
            {"pid": 300, "ppid": 200, "cmd": "npm run dev"},
            {"pid": 400, "ppid": 1, "cmd": "npm run dev:web"},
        ]
        gui = {r["pid"] for r in rows if is_gui_app(r["cmd"])}
        parent = {r["pid"]: r["ppid"] for r in rows}

        def owned(pid):
            seen = set()
            while pid and pid > 1 and pid not in seen:
                if pid in gui:
                    return True
                seen.add(pid)
                pid = parent.get(pid, 0)
            return False

        self.assertTrue(owned(200), "direct child of a GUI app")
        self.assertTrue(owned(300), "grandchild of a GUI app")
        self.assertFalse(owned(400), "a genuine orphan is still a leftover")


if __name__ == "__main__":
    unittest.main(verbosity=2)
