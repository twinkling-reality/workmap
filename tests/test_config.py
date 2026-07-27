#!/usr/bin/env python3
"""Configuration: where projects live, and what's optional.

These guard the two things that differ between the author's machine and a
stranger's — project roots, and whether devstack exists.
"""
from __future__ import annotations

import unittest
from pathlib import Path
from unittest import mock

from _helpers import proj

from workmap import actions, config, themes


class Roots(unittest.TestCase):
    def test_env_wins_over_the_config_file(self):
        with mock.patch.dict(config.os.environ,
                             {"WORKMAP_ROOTS": "/tmp/a:/tmp/b"}, clear=False), \
             mock.patch.object(config, "load_config",
                               return_value={"roots": ["/ignored"]}):
            self.assertEqual(config.configured_roots(),
                             [Path("/tmp/a"), Path("/tmp/b")])

    def test_legacy_devstack_env_still_honoured(self):
        env = {"DEVSTACK_ROOTS": "/tmp/legacy"}
        with mock.patch.dict(config.os.environ, env, clear=True), \
             mock.patch.object(config, "load_config", return_value={}):
            self.assertEqual(config.configured_roots(), [Path("/tmp/legacy")])

    def test_config_file_wins_over_guessing(self):
        with mock.patch.dict(config.os.environ, {}, clear=True), \
             mock.patch.object(config, "load_config",
                               return_value={"roots": ["~/dev/Company"]}), \
             mock.patch.object(config, "detect_roots",
                               side_effect=AssertionError("must not guess")):
            self.assertEqual(config.configured_roots(),
                             [Path.home() / "dev" / "Company"])

    def test_falls_back_to_guessing_when_nothing_is_set(self):
        with mock.patch.dict(config.os.environ, {}, clear=True), \
             mock.patch.object(config, "load_config", return_value={}), \
             mock.patch.object(config, "detect_roots", return_value=[Path("/x")]):
            self.assertEqual(config.configured_roots(), [Path("/x")])

    def test_guessing_only_returns_directories_that_exist(self):
        for root in config.detect_roots():
            self.assertTrue(root.is_dir())

    def test_no_personal_path_is_baked_into_the_source(self):
        """Every module, not just this one.

        It used to read config.py alone, which is where the roots live and so
        the obvious place for one to be typed. It is not the only place: a
        docstring recording what was measured names whatever was measured, and
        the machine it was measured on is somebody's. A user id is the same
        kind of leak, and it appears in socket paths.
        """
        package = Path(config.__file__).parent
        offenders = []
        for path in sorted(package.rglob("*.py")):
            src = path.read_text()
            for word in ("Technology", "glendonchin", "tmux-501"):
                if word in src:
                    offenders.append(f"{path.name}: {word}")
        self.assertEqual(offenders, [], "\n".join(offenders))


class ProfileAssignment(unittest.TestCase):
    """Scanning is a read. It used to rewrite the config file on every
    refresh, and persist every synthetic bucket name the scanner invented."""

    def test_profile_for_never_writes(self):
        with mock.patch.object(config, "save_config",
                               side_effect=AssertionError("a read wrote to disk")):
            config.profile_for("brand-new", {"profiles": {}})

    def test_an_explicit_choice_always_wins(self):
        cfg = {"profiles": {"seorak": "Homebrew"}}
        self.assertEqual(config.profile_for("seorak", cfg), "Homebrew")

    def test_the_derived_colour_is_stable_across_processes(self):
        """Python's hash() is salted per process; this must not use it."""
        import subprocess
        import sys
        code = ("import sys; sys.path.insert(0, %r);"
                "from workmap.config import default_profile;"
                "print(default_profile('seorak'), default_profile('1321'))"
                % str(Path(config.__file__).resolve().parent.parent))
        runs = {subprocess.run([sys.executable, "-c", code], text=True,
                               capture_output=True).stdout.strip()
                for _ in range(3)}
        self.assertEqual(len(runs), 1, f"colour moved between runs: {runs}")

    def test_the_derived_colour_does_not_depend_on_what_else_is_open(self):
        """The old order-based assignment did, which is why it needed a file."""
        alone = config.profile_for("api", {"profiles": {}})
        crowded = config.profile_for("api", {"profiles": {
            "a": "Ocean", "b": "Grass", "c": "Red Sands", "d": "Homebrew"}})
        self.assertEqual(alone, crowded)

    def test_every_derived_colour_is_a_real_profile(self):
        for name in ("api", "web", "", "other", "home", "a" * 200, "é"):
            self.assertIn(config.profile_for(name, {}), themes.PROFILE_ANSI)

    def test_remembering_a_colour_still_persists_when_the_user_means_it(self):
        cfg = {"profiles": {}}
        with mock.patch.object(config, "save_config") as save:
            got = config.remembered_profile("api", cfg,
                                            set(themes.PROFILE_ANSI))
        save.assert_called_once()
        self.assertEqual(cfg["profiles"]["api"], got)

    def test_a_colour_the_terminal_does_not_have_falls_back(self):
        """Which colours exist is the driver's answer, so it is passed in.
        Looking it up here is what used to put config underneath terminal."""
        cfg = {"profiles": {}}
        with mock.patch.object(config, "save_config"):
            got = config.remembered_profile("api", cfg, {"Basic"})
        self.assertEqual(got, "Basic")

    def test_a_colour_already_chosen_is_never_second_guessed(self):
        cfg = {"profiles": {"api": "Something Custom"}}
        with mock.patch.object(config, "save_config") as save:
            got = config.remembered_profile("api", cfg, {"Basic"})
        self.assertEqual(got, "Something Custom")
        save.assert_not_called()

    def test_the_join_between_settings_and_driver_lives_in_actions(self):
        from workmap import actions
        cfg = {"profiles": {}}
        with mock.patch.object(config, "save_config"), \
             mock.patch.object(actions.terminal, "available_profile_names",
                               return_value={"Ocean", "Basic"}) as ask:
            got = actions.ensure_project_profile("api", cfg)
        ask.assert_called_once()
        self.assertIn(got, {"Ocean", "Basic"})


class AnUnreadableSettingsFileIsKept(unittest.TestCase):
    """load_config() turns a parse failure into an empty default and says
    nothing, and every write is a read-modify-write on top of that. One stray
    comma used to cost the user their roots, their agents and every colour
    they had chosen, silently, at the next thing that wrote."""

    BROKEN = '{\n  "roots": ["~/dev/Company"],\n  "default_agent": "claude",\n}\n'

    def setUp(self):
        import tempfile
        from workmap import config
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.path = self.dir / "projects.json"
        self.config = config
        for name, value in (("CONFIG_DIR", self.dir), ("CONFIG_PATH", self.path)):
            patch = mock.patch.object(config, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_writing_over_a_broken_file_keeps_it(self):
        self.path.write_text(self.BROKEN)
        self.config.save_config({"profiles": {"x": "Pro"}})
        self.assertEqual(self.config.kept_path().read_text(), self.BROKEN)

    def test_and_the_new_file_is_the_one_that_was_asked_for(self):
        self.path.write_text(self.BROKEN)
        self.config.save_config({"profiles": {"x": "Pro"}})
        self.assertEqual(self.config.load_config(), {"profiles": {"x": "Pro"}})

    def test_a_readable_file_is_not_copied_aside(self):
        self.path.write_text('{"profiles": {"a": "Ocean"}}')
        self.config.save_config({"profiles": {"a": "Grass"}})
        self.assertFalse(self.config.kept_path().exists())

    def test_a_write_leaves_no_half_file_behind(self):
        """Written beside and renamed, so a reader never sees a truncated one."""
        self.config.save_config({"profiles": {"a": "Ocean"}})
        leftovers = [p.name for p in self.dir.iterdir() if p.suffix == ".tmp"]
        self.assertEqual(leftovers, [])


class LeftoverFloor(unittest.TestCase):
    """The threshold only means something next to how memory is measured."""

    def test_the_floor_sits_below_the_smallest_real_dev_server(self):
        """It used to sit above most of them, which hid a 1.6 GB leak."""
        self.assertLess(config.LEFTOVER_FLOOR_MB,
                        config.SMALLEST_REAL_DEV_SERVER_MB)

    def test_the_old_rss_era_threshold_would_now_be_wrong(self):
        """8 MB was tuned for ps RSS. Pinned so nobody quietly restores it."""
        self.assertNotEqual(config.LEFTOVER_FLOOR_MB, 8)

    def test_a_leftover_at_the_floor_is_reported(self):
        from workmap import scan
        self.assertGreaterEqual(
            config.SMALLEST_REAL_DEV_SERVER_MB, scan.LEFTOVER_FLOOR_MB,
            "scan must use the configured floor, not its own number")


class OptionalDevstack(unittest.TestCase):
    """`s` must work for people who don't have the author's other tool."""

    def _stop(self, run_side_effect):
        with mock.patch.object(actions.subprocess, "run",
                               side_effect=run_side_effect), \
             mock.patch.object(actions, "kill_background",
                               return_value={"sessions": 2, "pids": 2, "mb": 40}):
            return actions.stop_project_stack("api", projects=[proj("api")])

    def test_missing_devstack_still_quits_leftovers_and_says_so(self):
        result = self._stop(FileNotFoundError())
        self.assertFalse(result["servers_stopped"])
        self.assertEqual(result["reason"], "devstack not installed")
        self.assertEqual(result["background"]["sessions"], 2)

    def test_successful_devstack_is_reported_as_such(self):
        ok = mock.Mock(returncode=0, stdout="", stderr="")
        result = self._stop(lambda *a, **k: ok)
        self.assertTrue(result["servers_stopped"])

    def test_failing_devstack_surfaces_its_reason(self):
        failed = mock.Mock(returncode=1, stdout="", stderr="no such stack")
        result = self._stop(lambda *a, **k: failed)
        self.assertFalse(result["servers_stopped"])
        self.assertEqual(result["reason"], "no such stack")


class AccentsAreComparedTheSameWayOnBothSides(unittest.TestCase):
    """macOS filesystems disagree about whether "é" is one character or two.

    APFS keeps what you gave it, HFS+ decomposes, and a keyboard composes. So
    a project read off one volume did not match itself typed at a prompt, and
    the tool answered `There's no project called "café-api". Did you mean:
    café-api?` with the two spellings identical on screen.
    """

    def setUp(self):
        import tempfile, unicodedata
        from workmap import config
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.nfd = unicodedata.normalize("NFD", "café-api")
        self.nfc = unicodedata.normalize("NFC", "café-api")
        (self.root / self.nfd).mkdir()
        self.config = config
        patch = mock.patch.object(config, "ROOTS", [self.root])
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_premise(self):
        self.assertNotEqual(self.nfc, self.nfd, "the two spellings differ")

    def test_a_composed_name_finds_a_decomposed_directory(self):
        self.assertIsNotNone(self.config.project_path(self.nfc))

    def test_and_the_other_way_round(self):
        self.assertIsNotNone(self.config.project_path(self.nfd))

    def test_a_genuinely_different_name_is_still_not_found(self):
        self.assertIsNone(self.config.project_path("cafe-api"))

    def test_the_kill_filter_agrees(self):
        from workmap import scan
        from _helpers import proj, sess
        desk = [proj(self.nfd, sessions=[sess("bg", "vite", 10, pids=[1])])]
        found = scan.background_sessions(self.nfc, projects=desk)
        self.assertEqual(len(found), 1, "typed one spelling, desk has the other")


if __name__ == "__main__":
    unittest.main(verbosity=2)
