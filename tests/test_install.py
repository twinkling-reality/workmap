#!/usr/bin/env python3
"""`install.sh`, driven with every installer stubbed out.

Nothing here builds a real virtualenv or reaches the network: `uv`, `pipx` and
`python3` are all replaced by scripts that record being called. What is under
test is the two decisions the script makes on its own, which is where it was
wrong: which installer to use, and what to claim afterwards.

Every run gets its own HOME, so a test can never read or write the real
installation at ~/.local/bin/workmap.
"""
from __future__ import annotations

import contextlib
import io
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import _helpers  # noqa: F401  (path setup, state redirect)

REPO = Path(__file__).resolve().parent.parent

# `python3 -m venv <dir>` has to leave behind the two files install.sh then
# uses: the interpreter it runs pip with, and the entry point it links.
FAKE_PYTHON = """#!/bin/sh
if [ "$1" = "-m" ] && [ "$2" = "venv" ]; then
    mkdir -p "$3/bin"
    printf '#!/bin/sh\\nexit 0\\n' > "$3/bin/python"
    printf '#!/bin/sh\\necho "workmap %s"\\n' > "$3/bin/workmap"
    chmod +x "$3/bin/python" "$3/bin/workmap"
fi
exit 0
"""

FAKE_INSTALLER = """#!/bin/sh
echo ran >> "%s"
exit 0
"""

FAKE_ON_PATH = """#!/bin/sh
[ "$1" = "--version" ] && echo "workmap %s"
exit 0
"""


class InstallScript(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.home = self.tmp / "home"
        self.stubs = self.tmp / "stubs"
        self.home.mkdir()
        self.stubs.mkdir()
        self.ran = self.tmp / "ran"
        self.stub("python3", FAKE_PYTHON % self.version())

    def version(self) -> str:
        for line in REPO.joinpath("pyproject.toml").read_text().splitlines():
            if line.startswith("version = "):
                return line.split('"')[1]
        self.fail("pyproject.toml has no version")

    def stub(self, name: str, body: str):
        path = self.stubs / name
        path.write_text(body)
        path.chmod(0o755)

    def install(self, expect=0, **env):
        env = dict(HOME=str(self.home), PATH=f"{self.stubs}:/usr/bin:/bin",
                   **env)
        done = subprocess.run(["sh", str(REPO / "install.sh")], env=env,
                              capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, expect, done.stderr or done.stdout)
        return done.stdout

    def called(self, name: str) -> bool:
        return (self.tmp / f"{name}.ran").exists()

    def test_without_uv_or_pipx_it_uses_the_virtualenv(self):
        out = self.install()
        self.assertTrue((self.home / ".local/bin/workmap").exists())
        self.assertIn(f"installed: {self.home}/.local/bin/workmap", out)

    def test_naming_a_prefix_installs_there_even_when_uv_exists(self):
        """uv and pipx have no notion of a prefix, so asking for one used to
        run uv anyway: nothing arrived where it was asked for, and the report
        then found whatever was already on PATH and called it the new build.
        """
        self.stub("uv", FAKE_INSTALLER % (self.tmp / "uv.ran"))
        prefix = self.tmp / "elsewhere"
        out = self.install(WORKMAP_PREFIX=str(prefix))
        self.assertFalse(self.called("uv"), "uv ran despite a named prefix")
        self.assertTrue((prefix / "bin/workmap").exists(),
                        "nothing was installed where it was asked for")
        self.assertIn(f"installed: {prefix}/bin/workmap", out)

    def test_a_named_venv_also_wins_over_uv(self):
        self.stub("uv", FAKE_INSTALLER % (self.tmp / "uv.ran"))
        venv = self.tmp / "myvenv"
        self.install(WORKMAP_VENV=str(venv))
        self.assertFalse(self.called("uv"))
        self.assertTrue((venv / "bin/workmap").exists())

    def test_it_does_not_report_a_copy_it_did_not_install(self):
        """The single most misleading thing this script can do, because the
        next thing the reader does is run what it named."""
        self.stub("uv", FAKE_INSTALLER % (self.tmp / "uv.ran"))
        self.stub("workmap", FAKE_ON_PATH % "0.0.1-stale")
        out = self.install()
        self.assertTrue(self.called("uv"), "premise: uv is what ran")
        self.assertIn("is a different installation", out)
        self.assertNotIn("installed:", out)
        self.assertIn("0.0.1-stale", out)

    def test_it_does_report_the_copy_when_the_version_matches(self):
        self.stub("uv", FAKE_INSTALLER % (self.tmp / "uv.ran"))
        self.stub("workmap", FAKE_ON_PATH % self.version())
        out = self.install()
        self.assertIn("installed:", out)
        self.assertNotIn("different installation", out)

    def test_pipx_is_used_when_uv_is_not_there(self):
        self.stub("pipx", FAKE_INSTALLER % (self.tmp / "pipx.ran"))
        self.stub("workmap", FAKE_ON_PATH % self.version())
        self.install()
        self.assertTrue(self.called("pipx"))

    def test_it_always_says_what_to_run_next(self):
        out = self.install()
        self.assertIn("workmap setup", out)

    def test_the_path_advice_names_the_readers_own_shell_rc(self):
        """This advice is given on the one path where the reader is stuck:
        installed, but the command is not found. Naming ~/.zshrc at a bash
        user sends them to edit a file their shell never reads, so the fix
        they were handed silently does nothing and the tool stays missing.
        """
        for shell, rc in (("/bin/bash", "~/.bashrc"),
                          ("/bin/zsh", "~/.zshrc"),
                          ("/opt/homebrew/bin/bash", "~/.bashrc")):
            with self.subTest(shell=shell):
                out = self.install(SHELL=shell)
                self.assertIn("is not on your PATH", out,
                              "premise: the advice is being printed at all")
                self.assertIn(f">> {rc}", out)

    def test_a_shell_workmap_does_not_know_still_gets_whole_advice(self):
        """workmap knows zsh and bash. Somebody on fish still has to be told
        a file, because the sentence is the fix for a tool that is installed
        and cannot be found.

        Without a catch-all the variable is never set, and `install.sh` runs
        under `set -u`: it dies in the middle of printing the advice, having
        already installed. The reader is left with "Run this once and it is
        fixed for good:" and no line under it.

        $SHELL is passed explicitly rather than left out, because `/bin/sh`
        on macOS is bash, and bash fills $SHELL in from the passwd entry when
        it is absent. Omitting it would assert against whatever login shell
        the machine running the suite happens to have.
        """
        for shell in ("/bin/fish", "/usr/local/bin/nu", ""):
            with self.subTest(shell=shell or "(empty)"):
                out = self.install(SHELL=shell)
                self.assertIn(">> ~/.zshrc", out,
                              "an unknown shell gets the macOS default")
                self.assertIn("Then open a new terminal tab", out,
                              "the advice was cut off before it finished")

    def test_the_installer_names_the_rc_files_the_tool_knows(self):
        """Two places answer "which file does this shell read", and they used
        to disagree. Read out of `setup.RC_FILES` rather than listed here, so
        teaching workmap a third shell fails until the installer learns it."""
        from workmap import setup as setup_mod
        script = REPO.joinpath("install.sh").read_text()
        named = set(re.findall(r"RC=\"(~/\.\w+)\"", script))
        self.assertTrue(named, "install.sh stopped naming a shell rc at all")
        self.assertEqual(named, set(setup_mod.RC_FILES.values()))

    # A python3 whose venv works and whose `pip install <src>` does not, which
    # is what an offline machine or an unconfigured proxy looks like: making
    # the virtualenv is local, and only the build backend comes off the
    # network. Upgrading pip is allowed to succeed, because install.sh runs
    # that first and ignores its result either way.
    PIP_FAILS = r"""#!/bin/sh
if [ "$1" = "-m" ] && [ "$2" = "venv" ]; then
    mkdir -p "$3/bin"
    cat > "$3/bin/python" <<'INNER'
#!/bin/sh
for a in "$@"; do
    [ "$a" = "--upgrade" ] && exit 0
done
echo "ERROR: No matching distribution found for hatchling" >&2
exit 1
INNER
    chmod +x "$3/bin/python"
fi
exit 0
"""

    def test_a_failed_build_is_explained_in_workmaps_own_words(self):
        """pip's own answer names `hatchling`, a package the reader never
        asked for, and signs off with "likely not a problem with pip". It is
        the likeliest way an install fails for somebody else: workmap needs
        nothing to run, and pip still fetches the build backend, so an
        offline machine or a proxy nobody configured stops here.
        """
        self.stub("python3", self.PIP_FAILS)
        out = self.install(expect=1, WORKMAP_PREFIX=str(self.tmp / "prefix"))
        self.assertIn("pypi.org", out, "never said what it could not reach")
        self.assertNotIn("hatchling", out, "named the build tool at the reader")
        self.assertIn("run this", out, "did not say what to do about it")

    def test_a_failed_build_does_not_claim_it_installed_anything(self):
        """The report at the end is the most misleading thing this script can
        print, so a build that failed must not reach it."""
        self.stub("python3", self.PIP_FAILS)
        out = self.install(expect=1, WORKMAP_PREFIX=str(self.tmp / "prefix"))
        self.assertNotIn("installed:", out)
        self.assertNotIn("workmap setup", out,
                         "told them to run something that is not there")
        self.assertFalse((self.tmp / "prefix" / "bin" / "workmap").exists(),
                         "linked a workmap that was never built")


class TheOtherWayIn(unittest.TestCase):
    """`python3 -m workmap`, for the reader who has not exported PATH yet.

    `install.sh` prints the export line when the bin directory is not on
    PATH, which is the moment somebody reaches for the module instead. A
    package with no `__main__.py` answers that with "'workmap' is a package
    and cannot be directly executed", which reads as a broken install.
    """

    def run_module(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "workmap", *args],
            cwd=REPO, capture_output=True, text=True, timeout=60)

    def test_the_module_runs_the_same_cli(self):
        """Byte for byte against the in-process call, because "says workmap
        somewhere" is satisfied by a `print` that reaches nothing."""
        from workmap import cli
        direct = io.StringIO()
        with contextlib.redirect_stdout(direct):
            cli.main(["--version"])
        got = self.run_module("--version")
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertEqual(got.stdout, direct.getvalue())

    def test_it_hands_back_the_exit_code_the_cli_chose(self):
        """Piped into a script, the status is the whole answer."""
        self.assertNotEqual(self.run_module("nosuchcommand").returncode, 0)

    def test_it_offers_the_same_commands_as_the_installed_script(self):
        """Not the same bytes, and not every word after "workmap" either.

        `--help` puts the reader's own project names in its examples, off
        their own disk, and the child process does not inherit the suite's
        redirected config. So both sides carried a real directory name, and
        matched only because the same roots happened to be exported into
        both. Point the child somewhere else and it fails for a reason that
        has nothing to do with the entry point.

        The inventory is what has to match, so the comparison is narrowed to
        words `main` actually dispatches on. That also drops "the", which
        the old parse picked up out of "workmap    the interactive map".
        """
        from workmap import cli
        direct = io.StringIO()
        with contextlib.redirect_stdout(direct):
            try:
                cli.main(["--help"])
            except SystemExit:
                pass

        known = set(cli.COMMANDS)

        def commands(text):
            return {ln.split()[1] for ln in text.splitlines()
                    if ln.strip().startswith("workmap ")
                    and len(ln.split()) > 1} & known

        through_module = commands(self.run_module("--help").stdout)
        self.assertGreater(len(through_module), 5,
                           "the module printed almost no commands")
        self.assertEqual(through_module, commands(direct.getvalue()))


if __name__ == "__main__":
    unittest.main(verbosity=2)
