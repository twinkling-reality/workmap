"""Where workmap keeps its settings, and which colour each project gets."""
from __future__ import annotations

import json
import os
from pathlib import Path

from . import terminal
from .themes import ASSIGN_ORDER, PROFILE_SWATCHES

CONFIG_DIR = Path.home() / ".config" / "workmap"
CONFIG_PATH = CONFIG_DIR / "projects.json"
SESSION_VISIBLE = 3

# Directories that commonly hold a developer's projects, tried in order when
# nothing has been configured. Only used to guess; `roots` in the config file
# is what actually decides.
ROOT_GUESSES = ("dev", "code", "src", "projects", "work", "Developer")


def load_config() -> dict:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    if not CONFIG_PATH.exists():
        return {"profiles": {}}
    try:
        return json.loads(CONFIG_PATH.read_text())
    except Exception:
        return {"profiles": {}}


def save_config(cfg: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2) + "\n")


def detect_roots() -> list[Path]:
    home = Path.home()
    return [home / name for name in ROOT_GUESSES if (home / name).is_dir()]


def configured_roots() -> list[Path]:
    """Where projects live, in order of precedence.

    A project is the first directory *under* a root, so the root has to be the
    directory that contains your projects, not its parent. Pointing at ~/dev
    when your work is in ~/dev/Company would name every project "Company".
    That's why this is configuration and not a guess baked into the source.
    """
    env = os.environ.get("WORKMAP_ROOTS") or os.environ.get("DEVSTACK_ROOTS", "")
    if env:
        return [Path(p).expanduser() for p in env.split(":") if p]
    configured = load_config().get("roots") or []
    if configured:
        return [Path(p).expanduser() for p in configured]
    return detect_roots()


ROOTS = configured_roots()


def ensure_project_profile(name: str, cfg: dict) -> str:
    profiles = cfg.setdefault("profiles", {})
    if name in profiles:
        return profiles[name]
    used = set(profiles.values())
    pick = next((p for p in ASSIGN_ORDER if p not in used), "Basic")
    available = terminal.available_profile_names()
    if pick not in available:
        pick = "Basic" if "Basic" in available else (next(iter(available), "Basic"))
    profiles[name] = pick
    save_config(cfg)
    return pick
