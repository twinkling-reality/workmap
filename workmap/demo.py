"""A throwaway machine to try the first run on.

The first thing a new user sees is the one screen its author can never see
again, because their machine is already configured. Reproducing it normally
means deleting your own config, which is a bad enough trade that the screen
just goes untested and undesigned.

So: build a complete fake home in a temp directory, projects, config, state,
shell rc, then run the real setup inside it as a child process with HOME
pointed there. Nothing is stubbed and no code path is special-cased for demo
mode, which is what makes what you see the actual first run.

PATH is deliberately inherited, so the agents it detects are your real ones.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# Enough projects that the picker has to sort and number something.
SAMPLE_PROJECTS = ("acme-api", "acme-web", "marketing-site", "sandbox")


def build_home(base: Path, *, projects=SAMPLE_PROJECTS) -> Path:
    """A believable empty machine: a projects directory and nothing else."""
    home = base / "home"
    for name in projects:
        (home / "dev" / name).mkdir(parents=True, exist_ok=True)
    (home / ".zshrc").write_text("# a shell rc that was already here\n"
                                 "export EDITOR=vim\n", encoding="utf-8")
    return home


def child_env(home: Path) -> dict:
    """The environment the demo runs in.

    HOME does all the work: config, state, rc file and root detection are all
    derived from it, so one variable moves the entire footprint into the
    sandbox without workmap needing to know it is being demoed.
    """
    env = dict(os.environ)
    env["HOME"] = str(home)
    env["SHELL"] = env.get("SHELL", "/bin/zsh")
    # Roots must be discovered, not inherited: these are what make it a *first*
    # run rather than this machine's run.
    env.pop("WORKMAP_ROOTS", None)
    env.pop("WORKMAP_STATE_DIR", None)
    env.pop("DEVSTACK_ROOTS", None)
    return env


def run(argv: list[str] | None = None) -> int:
    argv = list(argv or [])
    keep = "--keep" in argv
    base = Path(tempfile.mkdtemp(prefix="workmap-demo-"))
    home = build_home(base)

    print()
    print("  This is a practice run on a pretend computer.")
    print("  Answer anything you like. Your real settings, shell files")
    print("  and projects are not touched.")
    print()
    # The child writes straight to this terminal; flush first or the header
    # lands after the screens it introduces.
    sys.stdout.flush()

    try:
        proc = subprocess.run(
            [sys.executable, "-m", "workmap.cli", "setup"],
            env=child_env(home),
        )
    except OSError as exc:
        print(f"  could not start the demo: {exc}", file=sys.stderr)
        return 1
    finally:
        if keep:
            print()
            print(f"  The pretend computer is still here: {home}")
            # HOME alone is not the environment the demo ran in: roots are
            # read from WORKMAP_ROOTS and DEVSTACK_ROOTS first, so this
            # command used to show the real machine's projects.
            print("  Look around it with:")
            print(f"    env -u WORKMAP_ROOTS -u DEVSTACK_ROOTS "
                  f"-u WORKMAP_STATE_DIR HOME={home} workmap projects")
        else:
            shutil.rmtree(base, ignore_errors=True)
            print()
            print("  That was a practice run, so nothing was saved.")
            print("  Run `workmap setup` when you want to do it for real.")
    return proc.returncode
