"""Shared fixtures. Nothing here touches Terminal, AppleScript or real pids."""
from __future__ import annotations

import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Redirect writable state before anything imports it. The kill path appends to
# an audit log; a test run must never add lines to the real user's kill
# history, and CI must not depend on a home directory being writable.
_STATE = tempfile.mkdtemp(prefix="workmap-test-state-")
os.environ["WORKMAP_STATE_DIR"] = _STATE

from workmap import config as _config  # noqa: E402

# And the settings file, which had no redirect at all. Anything that reaches
# remembered_profile() writes it, which `paint` and `organize` both do before
# they do anything else, so a test of either quietly rewrote the real user's
# roots and every colour they had chosen. It happened while this suite was
# being written. There is no env var for it, so the module constants are
# repointed here, once, before any test can read them.
_CONFIG = Path(tempfile.mkdtemp(prefix="workmap-test-config-"))
_config.CONFIG_DIR = _CONFIG
_config.CONFIG_PATH = _CONFIG / "projects.json"

from workmap.config import ProjectId, ProjectIndex  # noqa: E402
from workmap.model import Project, Session  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
TEST_STATE_DIR = Path(_STATE)


def _remove(paths) -> None:
    """Take the scratch directories away again.

    Two per run, and the suite runs on every commit and every push, so they
    had reached four thousand of them here. They are small, and none of them
    is ever read again after the run that made it.

    `ignore_errors` because this is the last thing that happens and there is
    nobody left to tell: a directory already gone is the normal case when the
    suite is re-run, and a directory that will not go is not worth a
    traceback printed after the results.
    """
    for path in paths:
        shutil.rmtree(path, ignore_errors=True)


atexit.register(_remove, [_STATE, _CONFIG])


def bare_desk():
    """A Desk with the state its own __init__ gives one, and no scan behind it.

    Built through __init__ rather than by setting fields on __new__, which is
    what the fixtures used to do: adding one field to the class then broke six
    tests with an AttributeError raised from inside draw(), and the field they
    were all missing was the one saying why the desk was shorter than the
    machine. A fixture that has to be kept in step by hand will not be.
    """
    from workmap.tui.app import Desk
    return Desk()


def index_for(root, *names) -> ProjectIndex:
    """A ProjectIndex over projects that do not have to be on disk.

    config.build_project_index() reads real directories, which is the point of
    it and is covered by its own tests against a real tree, symlinks and all.
    A scan test is about what the scanner does with the answer, so it gets the
    answer handed over instead and can keep talking about /Users/x/dev/app
    without creating one.
    """
    root = Path(root)
    return ProjectIndex(
        [ProjectId(name=n, path=root / n, real=root / n) for n in names],
        home=Path.home(),
    )


def sess(kind="bg", label="codex", mb=100, pids=None, wid=None) -> Session:
    return Session(kind=kind, label=label, mb=mb, window_id=wid,
                   pids=[] if pids is None else pids)


# One `ps` row, in the format process_snapshot() actually asks for:
#   pid ppid rss tty lstart command
# lstart is five whitespace-separated tokens and sits before the command, so
# building these by hand is exactly the kind of thing that silently rots when
# the format changes. Go through ps_row/ps_table instead.
DEFAULT_START = "Sun Jul 26 09:00:00 2026"


def ps_row(pid, ppid=1, rss_kb=40960, tty="??", cmd="npm run dev",
           started=DEFAULT_START) -> str:
    return f"{pid:>6} {ppid:>6} {rss_kb:>8} {tty:<10} {started} {cmd}\n"


def ps_table(rows) -> str:
    """rows: dicts of ps_row kwargs, or (pid, ppid, rss, tty, cmd) tuples."""
    out = []
    for r in rows:
        out.append(ps_row(**r) if isinstance(r, dict)
                   else ps_row(*r))
    return "".join(out)


def proj(name, profile="Basic", sessions=None) -> Project:
    return Project(name=name, path=None, profile=profile,
                   sessions=sessions or [])
