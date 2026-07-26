"""workmap — a desk map for the Terminal windows you already have.

Groups live Terminal.app windows and leftover background processes by project,
attributes RAM to each, and gives you one key to clean up.

Layer order (each imports only from the ones above it):

    config     where settings live
    model      dataclasses + pure classification rules
    procs      ps / lsof / vm_stat / signals
    terminal   the only AppleScript in the codebase
    scan       build the map
    layout     screen geometry for `organize`
    actions    everything that changes the world
    tui        the interface
"""
from __future__ import annotations

from .model import Project, Session, fmt_mb, fmt_mem
from .scan import background_sessions, build_projects, snapshot
from .terminal import terminal_status

__version__ = "0.1.0"

__all__ = [
    "Project",
    "Session",
    "background_sessions",
    "build_projects",
    "fmt_mb",
    "fmt_mem",
    "snapshot",
    "terminal_status",
    "__version__",
]
