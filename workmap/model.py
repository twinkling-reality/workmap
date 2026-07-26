"""Data shapes and the pure classification rules.

No I/O of any kind lives here — every function is a total function of its
arguments, which is why this is the easiest module to test and the one that
changes least."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .config import ROOTS, SESSION_VISIBLE
from .themes import PROFILE_SWATCHES


@dataclass


class Session:
    kind: str
    label: str
    mb: int
    window_id: int | None = None
    tty: str | None = None
    title: str = ""
    profile: str | None = None
    pids: list[int] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "label": self.label,
            "mb": self.mb,
            "window_id": self.window_id,
            "tty": self.tty,
            "title": self.title,
            "profile": self.profile,
        }


@dataclass


class Project:
    name: str
    path: Path | None
    sessions: list[Session] = field(default_factory=list)
    profile: str = "Basic"

    @property
    def mb(self) -> int:
        return sum(s.mb for s in self.sessions)

    @property
    def window_ids(self) -> list[int]:
        seen: list[int] = []
        for s in self.sessions:
            if s.window_id is not None and s.window_id not in seen:
                seen.append(s.window_id)
        return seen

    def to_dict(self) -> dict:
        sw = PROFILE_SWATCHES.get(self.profile, PROFILE_SWATCHES["Basic"])
        visible = self.sessions[:SESSION_VISIBLE]
        hidden = self.sessions[SESSION_VISIBLE:]
        return {
            "name": self.name,
            "path": str(self.path) if self.path else None,
            "mb": self.mb,
            "profile": self.profile,
            "swatch": sw,
            "window_ids": self.window_ids,
            "window_count": len(self.window_ids),
            "session_count": len(self.sessions),
            "sessions": [s.to_dict() for s in visible],
            "hidden_sessions": [s.to_dict() for s in hidden],
            "hidden_count": len(hidden),
        }


def tty_short(tty: str) -> str:
    return tty.replace("/dev/", "") if tty else ""


def project_from_path(path: Path | None) -> tuple[str, Path | None]:
    if path is None:
        return "other", None
    try:
        resolved = path.resolve()
    except Exception:
        resolved = path
    for root in ROOTS:
        try:
            root_r = root.resolve()
        except Exception:
            root_r = root
        if resolved == root_r:
            return root_r.name, root_r
        try:
            rel = resolved.relative_to(root_r)
        except ValueError:
            continue
        parts = rel.parts
        if not parts:
            return root_r.name, root_r
        return parts[0], root_r / parts[0]
    home = Path.home()
    if resolved == home or resolved.parent == home:
        return "home", home
    return resolved.name, resolved


def executable_of(cmd: str) -> str:
    """Best-effort executable path: everything before the first flag.

    Split on " -" rather than whitespace — macOS executable paths are full of
    spaces ("Codex (Renderer)"), so splitting on space would truncate them.
    """
    return cmd.split(" -", 1)[0].strip()


def is_gui_app(cmd: str) -> bool:
    """Does this command's executable live inside a macOS .app bundle?

    A GUI application's helper processes are never terminal leftovers. They
    have a live parent that respawns them the instant they die, so "quitting"
    them is useless *and* harmful — it force-quits pieces of a running app.

    Checking only the executable matters: ChatGPT.app's renderer carries
    `--user-data-dir=.../Application Support/Codex --standard-schemes=...`,
    whose literal `codex --` fragment matched the agent patterns below and got
    six of its processes SIGKILLed on a loop.
    """
    return ".app/Contents/" in executable_of(cmd)


def classify_cmd(cmd: str) -> str | None:
    c = cmd.lower()
    if "workmap" in c:
        return None
    if is_gui_app(cmd):  # subsumes the old per-app Cursor exclusion
        return None
    if "devstack" in c:
        return None
    if any(m in c for m in ("claude", "codex-cli", "/bin/codex", "codex --", "cursor-agent")):
        if "claude" in c:
            return "claude"
        if "cursor-agent" in c:
            return "cursor-agent"
        if "codex" in c:
            return "codex"
    if any(m in c for m in ("vite", "esbuild", "astro", "next-server", "next dev")):
        if "vite" in c:
            return "vite"
        if "astro" in c:
            return "astro"
        if "esbuild" in c:
            return "esbuild"
        return "node-dev"
    if re.search(r"\bnpm (run|exec)\b", c):
        m = re.search(r"npm (?:run|exec) ([^ ]+)", cmd)
        return f"npm {m.group(1)}" if m else "npm"
    return None


def path_in_cmd(cmd: str) -> Path | None:
    for root in ROOTS:
        idx = cmd.find(str(root) + "/")
        if idx >= 0:
            rest = cmd[idx:]
            m = re.match(re.escape(str(root)) + r"/([^/ \n]+)", rest)
            if m:
                return root / m.group(1)
    return None


def clean_label(label: str) -> str:
    """Strip spinner glyphs / noise from agent titles."""
    s = label.strip()
    s = re.sub(r"^[\W_\d]*[✳✱*·•◦⠂⠐←◂◀▷▹►]+\s*", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    if s in ("-zsh", "zsh"):
        return "shell"
    return s


def short_tool(label: str, kind: str) -> str:
    low = label.lower()
    if "claude" in low:
        return "claude"
    if "codex" in low:
        return "codex"
    if "cursor" in low:
        return "cursor"
    if kind == "bg":
        return clean_label(label).removesuffix(" (bg)").strip() or "service"
    cleaned = clean_label(label)
    if cleaned in ("shell", "claude", "codex", "cursor-agent", "cursor"):
        return "cursor" if "cursor" in cleaned else cleaned
    # task-style title from the agent — keep it short
    if len(cleaned) > 42:
        return cleaned[:41] + "…"
    return cleaned


def fmt_mb(mb: int) -> str:
    if mb >= 1024:
        return f"{mb/1024:.1f}G"
    return f"{mb}M"


def fmt_mem(value) -> str:
    """Format system figures that arrive as str/float (sysctl gives "6498.25").

    Same units as fmt_mb so every size on screen reads the same way.
    """
    try:
        mb = float(value)
    except (TypeError, ValueError):
        return str(value)
    return f"{mb / 1024:.1f}G" if mb >= 1024 else f"{int(round(mb))}M"
