#!/usr/bin/env python3
"""workmap launcher — keeps ~/.local/bin/workmap working while the code lives
in the repo at ~/.local/share/workmap. Replaceable by `uv tool install .`."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path.home() / ".local" / "share" / "workmap"))

from workmap.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
