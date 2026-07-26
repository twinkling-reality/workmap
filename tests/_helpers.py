"""Shared fixtures. Nothing here touches Terminal, AppleScript or real pids."""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Redirect writable state before anything imports it. The kill path appends to
# an audit log; a test run must never add lines to the real user's kill
# history, and CI must not depend on a home directory being writable.
_STATE = tempfile.mkdtemp(prefix="workmap-test-state-")
os.environ["WORKMAP_STATE_DIR"] = _STATE

from workmap.model import Project, Session  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
TEST_STATE_DIR = Path(_STATE)


def sess(kind="bg", label="codex", mb=100, pids=None, wid=None) -> Session:
    return Session(kind=kind, label=label, mb=mb, window_id=wid,
                   pids=[] if pids is None else pids)


def proj(name, profile="Basic", sessions=None) -> Project:
    return Project(name=name, path=None, profile=profile,
                   sessions=sessions or [])
