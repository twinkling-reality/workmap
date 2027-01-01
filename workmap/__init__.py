"""workmap: a desk map for the Terminal windows you already have.

Groups live Terminal.app windows and orphaned background processes by project,
attributes RAM to each, and gives you one key to clean up.

The layer order lives in ARCHITECTURE.md and is checked by
`test_scan.Layering`. It was written out here too, and the copy went stale:
it omitted themes.py and drivers/, and said terminal.py was "the only
AppleScript in the codebase" long after the driver seam moved every line of
it into drivers/apple_terminal.py. One place to keep right is enough.
"""
from __future__ import annotations

from .model import Project, Session, fmt_mb, fmt_mem
from .scan import background_sessions, build_projects, snapshot
from .terminal import terminal_status

__version__ = "0.1.2"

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
