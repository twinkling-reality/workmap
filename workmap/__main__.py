"""`python3 -m workmap`, for when the installed script is not on PATH.

`install.sh` says so itself when the bin directory is missing from PATH, and
the next thing a reader tries is the module. Without this they get "'workmap'
is a package and cannot be directly executed", which reads like a broken
install rather than a PATH they have not exported yet.
"""
from __future__ import annotations

import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
