"""Where workmap keeps its settings, and which colour each project gets."""
from __future__ import annotations

import json
import os
from pathlib import Path

from . import terminal
from .themes import ASSIGN_ORDER, PROFILE_SWATCHES


ROOTS = [
    Path(p).expanduser()
    for p in os.environ.get("DEVSTACK_ROOTS", str(Path.home() / "dev/Technology")).split(":")
    if p
]

CONFIG_DIR = Path.home() / ".config" / "workmap"

CONFIG_PATH = CONFIG_DIR / "projects.json"

SESSION_VISIBLE = 3

# Curated distinct Terminal profiles + UI swatches (approx).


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
