"""Terminal profile names and how each one is drawn.

Three views of one table: hex swatches for anything graphical, a 256-colour
approximation for the TUI rails, and the order new projects are assigned
colours in. Depends on nothing, so both config and terminal can read it.
"""
from __future__ import annotations

# Curated distinct Terminal profiles + UI swatches (approx).
PROFILE_SWATCHES = {
    "Ocean": {"bg": "#0b3d5c", "fg": "#7ec8e3", "rail": "#1f7a9c"},
    "Grass": {"bg": "#143d1c", "fg": "#8fd19a", "rail": "#2f8f44"},
    "Homebrew": {"bg": "#0c0c0c", "fg": "#39ff14", "rail": "#1a9e2f"},
    "Red Sands": {"bg": "#5c2418", "fg": "#f0c0a0", "rail": "#c45a32"},
    "Pro": {"bg": "#111111", "fg": "#f0f0f0", "rail": "#5a5a5a"},
    "Novel": {"bg": "#3e3228", "fg": "#efe6d4", "rail": "#8a6a4a"},
    "Silver Aerogel": {"bg": "#4a4f55", "fg": "#e6e8ea", "rail": "#8b9299"},
    "Man Page": {"bg": "#5c5428", "fg": "#f5efc8", "rail": "#b5a64a"},
    "Basic": {"bg": "#f4f4f4", "fg": "#222222", "rail": "#888888"},
    "Clear Dark": {"bg": "#1a1d22", "fg": "#d7dbe0", "rail": "#6b7280"},
    "Clear Light": {"bg": "#f0f2f5", "fg": "#222222", "rail": "#9aa3ad"},
    "Solid Colors": {"bg": "#001a66", "fg": "#ffffff", "rail": "#3355cc"},
}

# Profile → ANSI 256 (approx of Terminal themes)
PROFILE_ANSI = {
    "Ocean": 31,
    "Grass": 34,
    "Homebrew": 40,
    "Red Sands": 166,
    "Pro": 245,
    "Novel": 136,
    "Silver Aerogel": 248,
    "Man Page": 178,
    "Basic": 250,
    "Clear Dark": 240,
    "Clear Light": 252,
    "Solid Colors": 27,
}

# Order in which unseen projects are handed a colour.
ASSIGN_ORDER = [
    "Ocean", "Grass", "Red Sands", "Homebrew", "Pro",
    "Silver Aerogel", "Novel", "Man Page", "Solid Colors", "Clear Dark",
]
