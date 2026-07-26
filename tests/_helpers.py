"""Shared fixtures. Nothing here touches Terminal, AppleScript or real pids."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from workmap.model import Project, Session  # noqa: E402

REPO = Path(__file__).resolve().parent.parent


def sess(kind="bg", label="codex", mb=100, pids=None, wid=None) -> Session:
    return Session(kind=kind, label=label, mb=mb, window_id=wid,
                   pids=[] if pids is None else pids)


def proj(name, profile="Basic", sessions=None) -> Project:
    return Project(name=name, path=None, profile=profile,
                   sessions=sessions or [])
