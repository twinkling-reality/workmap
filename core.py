#!/usr/bin/env python3
"""workmap core — scan Terminal windows, RAM, gather, themes."""
from __future__ import annotations

import fcntl
import json
import os
import re
import signal
import subprocess
import time
from collections import defaultdict
from dataclasses import dataclass, field, asdict
from pathlib import Path

# Serialize all Terminal AppleScript. Concurrent osascript calls + Shell/Window
# menus = Terminal UI freeze (dropdown stuck open until force-quit).
_TERMINAL_LOCK = Path.home() / ".local" / "share" / "workmap" / ".terminal.lock"
_titles_simplified = False

ROOTS = [
    Path(p).expanduser()
    for p in os.environ.get("DEVSTACK_ROOTS", str(Path.home() / "dev/Technology")).split(":")
    if p
]
CONFIG_DIR = Path.home() / ".config" / "workmap"
CONFIG_PATH = CONFIG_DIR / "projects.json"
SESSION_VISIBLE = 3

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
ASSIGN_ORDER = [
    "Ocean", "Grass", "Red Sands", "Homebrew", "Pro",
    "Silver Aerogel", "Novel", "Man Page", "Solid Colors", "Clear Dark",
]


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


def run(cmd: list[str], *, timeout: float = 8.0, **kwargs) -> str:
    """Capture a command's stdout. Always bounded — lsof on a stale network
    mount, or a wedged Finder, would otherwise hang the whole tool forever."""
    return subprocess.check_output(
        cmd, text=True, stderr=subprocess.DEVNULL, timeout=timeout, **kwargs
    )


def run_safe(cmd: list[str], *, timeout: float = 8.0, default: str = "") -> str:
    """run() that degrades to `default` instead of propagating."""
    try:
        return run(cmd, timeout=timeout)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired,
            OSError, ValueError):
        return default


# Why the last Terminal query failed, so the UI can say so instead of
# rendering an empty desk and implying nothing is open.
_terminal_status: dict = {"ok": True, "reason": ""}


def terminal_status() -> dict:
    return dict(_terminal_status)


def _note_terminal(ok: bool, reason: str = "") -> None:
    _terminal_status["ok"] = ok
    _terminal_status["reason"] = reason


def _osascript(script: str, *, timeout: float = 8.0) -> str:
    """Run AppleScript against Terminal under a process lock + timeout.

    Without this, paint/refresh/organize pile up Apple Events on Terminal's
    main thread and menus (Shell → New Tab, etc.) freeze mid-open.
    """
    _TERMINAL_LOCK.parent.mkdir(parents=True, exist_ok=True)
    with open(_TERMINAL_LOCK, "a+", encoding="utf-8") as lf:
        fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
        try:
            out = subprocess.check_output(
                ["osascript"],
                input=script,
                text=True,
                stderr=subprocess.PIPE,
                timeout=timeout,
            )
            _note_terminal(True)
            return out
        except subprocess.TimeoutExpired:
            _note_terminal(False, "Terminal isn't responding")
        except subprocess.CalledProcessError as exc:
            err = (exc.stderr or "").strip()
            if "-1743" in err or "not allowed" in err.lower():
                reason = "macOS hasn't authorised Terminal automation"
            elif "-600" in err or "not running" in err.lower():
                reason = "Terminal isn't running"
            else:
                reason = "Terminal automation failed"
            _note_terminal(False, reason)
        except OSError:
            _note_terminal(False, "could not run osascript")
        return ""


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


_profiles_cache: list[dict] | None = None


def list_profiles(*, refresh: bool = False) -> list[dict]:
    """Terminal's settings sets. Cached — an osascript round-trip per redraw
    for a list that only changes when you edit Terminal's preferences."""
    global _profiles_cache
    if _profiles_cache is not None and not refresh:
        return list(_profiles_cache)
    script = '''
tell application "Terminal"
  set out to ""
  repeat with s in settings sets
    set out to out & (name of s) & linefeed
  end repeat
  return out
end tell
'''
    raw = _osascript(script, timeout=4.0)
    if not raw.strip():
        raw = "\n".join(PROFILE_SWATCHES.keys())
    names = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    out = []
    for name in names:
        sw = PROFILE_SWATCHES.get(name, {"bg": "#333", "fg": "#eee", "rail": "#666"})
        out.append({"name": name, "swatch": sw})
    # stable order: assign order first, then the rest
    order = {n: i for i, n in enumerate(ASSIGN_ORDER)}
    out.sort(key=lambda p: (order.get(p["name"], 100), p["name"]))
    _profiles_cache = out
    return list(out)


_available_profiles: set[str] | None = None


def available_profile_names() -> set[str]:
    global _available_profiles
    if _available_profiles is None:
        _available_profiles = {p["name"] for p in list_profiles()}
    return _available_profiles


def ensure_project_profile(name: str, cfg: dict) -> str:
    profiles = cfg.setdefault("profiles", {})
    if name in profiles:
        return profiles[name]
    used = set(profiles.values())
    pick = next((p for p in ASSIGN_ORDER if p not in used), "Basic")
    available = available_profile_names()
    if pick not in available:
        pick = "Basic" if "Basic" in available else (next(iter(available), "Basic"))
    profiles[name] = pick
    save_config(cfg)
    return pick


def paint_front_window(profile: str) -> None:
    safe = profile.replace('"', '\\"')
    script = f'''
tell application "Terminal"
  set current settings of selected tab of front window to settings set "{safe}"
end tell
'''
    _osascript(script, timeout=3.0)


def paint_project(name: str, *, all_windows: bool = False,
                  projects: list[Project] | None = None) -> str | None:
    """Apply remembered profile.

    Default (used by `work`): paint the front tab only — no full desk scan,
    no profile-title rewrite. Those are what freeze Terminal when Shell →
    New Tab is open. Full project paint is opt-in for the TUI.
    """
    cfg = load_config()
    profile = ensure_project_profile(name, cfg)
    if all_windows:
        scan = projects if projects is not None else build_projects()
        hit = next((p for p in scan if p.name == name), None)
        if hit and hit.window_ids:
            apply_profile(hit.window_ids, profile)
            return profile
    paint_front_window(profile)
    return profile


def desktop_bounds() -> tuple[int, int, int, int]:
    raw = run_safe([
        "osascript", "-e",
        'tell application "Finder" to get bounds of window of desktop'
    ], timeout=5.0).strip()
    nums = [int(x) for x in re.findall(r"\d+", raw)]
    if len(nums) >= 4:
        return nums[0], nums[1], nums[2], nums[3]
    return 0, 0, 1440, 900


def list_terminal_tabs() -> list[dict]:
    """List Terminal windows/tabs with a light, race-safe AppleScript.

    Snapshot window ids first (don't iterate a live `windows` list — that
    throws -1728 when tabs open/close mid-scan and blocks Shell menus).
    Skip `busy` / `processes` — ps already has that, and those queries are
    the expensive main-thread work.
    """
    script = r'''
tell application "Terminal"
  set out to ""
  set widList to {}
  try
    set widList to id of every window
  end try
  repeat with wid in widList
    try
      set w to first window whose id is wid
      set wname to name of w
      set out to out & "WINDOW|" & wid & "|" & wname & linefeed
      set tabCount to count of tabs of w
      repeat with i from 1 to tabCount
        try
          set t to tab i of w
          set ttyName to ""
          set setName to ""
          try
            set ttyName to tty of t
          end try
          try
            set setName to name of current settings of t
          end try
          set out to out & "TAB|" & wid & "|" & ttyName & "|profile=" & setName & linefeed
        end try
      end repeat
    end try
  end repeat
  return out
end tell
'''
    raw = _osascript(script, timeout=6.0)
    if not raw.strip():
        return []
    windows: dict[int, str] = {}
    tabs: list[dict] = []
    for line in raw.splitlines():
        if line.startswith("WINDOW|"):
            _, wid, name = line.split("|", 2)
            windows[int(wid)] = name
        elif line.startswith("TAB|"):
            parts = line.split("|")
            wid = int(parts[1])
            tty = parts[2]
            profile = ""
            for p in parts:
                if p.startswith("profile="):
                    profile = p.removeprefix("profile=")
            tabs.append({
                "window_id": wid,
                "title": windows.get(wid, ""),
                "tty": tty,
                "busy": False,
                "procs": "",
                "profile": profile,
            })
    return tabs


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


def cwd_for_pid(pid: int) -> Path | None:
    return cwd_for_pids([pid]).get(pid)


def cwd_for_pids(pids: list[int]) -> dict[int, Path]:
    """One lsof for many pids (per-pid lsof was a big slice of refresh cost)."""
    out: dict[int, Path] = {}
    uniq = []
    seen: set[int] = set()
    for pid in pids:
        if pid and pid not in seen:
            seen.add(pid)
            uniq.append(pid)
    if not uniq:
        return out
    # lsof arg length limits — chunk
    for i in range(0, len(uniq), 40):
        chunk = uniq[i : i + 40]
        # lsof exits non-zero when any pid is gone, and can block on stale
        # network mounts — bounded and tolerant on both counts.
        raw = run_safe(
            ["lsof", "-a", "-d", "cwd", "-p", ",".join(str(p) for p in chunk), "-Fn"],
            timeout=6.0,
        )
        if not raw:
            continue
        cur_pid: int | None = None
        for line in raw.splitlines():
            if line.startswith("p"):
                try:
                    cur_pid = int(line[1:])
                except ValueError:
                    cur_pid = None
            elif line.startswith("n") and cur_pid is not None:
                p = Path(line[1:])
                if cur_pid not in out and p.exists():
                    out[cur_pid] = p
    return out


def process_snapshot() -> tuple[list[dict], dict[int, list[int]]]:
    """One `ps` pass for both the process table and the parent→child map.

    These used to be two separate full-table scans of the same data.
    """
    out = run_safe(["ps", "-axo", "pid=,ppid=,rss=,tty=,command="], timeout=6.0)
    rows: list[dict] = []
    kids: dict[int, list[int]] = defaultdict(list)
    for line in out.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split(None, 4)
        if len(parts) < 5:
            continue
        pid_s, ppid_s, rss_s, tty, cmd = parts
        try:
            pid, ppid, rss = int(pid_s), int(ppid_s), int(rss_s)
        except ValueError:
            continue
        rows.append({
            "pid": pid,
            "ppid": ppid,
            "rss_kb": rss,
            "tty": tty if tty != "??" else "",
            "cmd": cmd,
        })
        kids[ppid].append(pid)
    return rows, kids


def process_table() -> list[dict]:
    return process_snapshot()[0]


def classify_cmd(cmd: str) -> str | None:
    c = cmd.lower()
    if "workmap" in c:
        return None
    if "/Applications/Cursor" in cmd or "Cursor Helper" in cmd:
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


def rss_tree_mb(pids: set[int], rows: list[dict]) -> int:
    by_pid = {r["pid"]: r["rss_kb"] for r in rows}
    return sum(by_pid.get(pid, 0) for pid in pids) // 1024


def children_map() -> dict[int, list[int]]:
    return process_snapshot()[1]


def descendant_pids(root: int, kids: dict[int, list[int]]) -> set[int]:
    seen: set[int] = set()
    stack = [root]
    while stack:
        pid = stack.pop()
        if pid in seen:
            continue
        seen.add(pid)
        stack.extend(kids.get(pid, []))
    return seen


def mem_summary() -> dict:
    free_mb: int | str = "?"
    swap_mb: str = "?"
    try:
        vm = run(["vm_stat"])
        page_size = 4096
        m = re.search(r"page size of (\d+) bytes", vm)
        if m:
            page_size = int(m.group(1))
        m = re.search(r"Pages free:\s+(\d+)", vm)
        if m:
            free_mb = int(m.group(1)) * page_size // 1024 // 1024
    except Exception:
        pass
    try:
        swap = run(["sysctl", "-n", "vm.swapusage"])
        m = re.search(r"used = ([0-9.]+)M", swap)
        if m:
            swap_mb = m.group(1)
    except Exception:
        pass
    return {"free_mb": free_mb, "swap_mb": swap_mb}


def build_projects() -> list[Project]:
    cfg = load_config()
    tabs = list_terminal_tabs()
    rows, kids = process_snapshot()  # one ps pass, not two
    by_tty: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        if r["tty"]:
            by_tty[r["tty"]].append(r)

    projects: dict[str, Project] = {}
    claimed_pids: set[int] = set()

    def ensure(name: str, path: Path | None) -> Project:
        if name not in projects:
            projects[name] = Project(
                name=name,
                path=path,
                profile=ensure_project_profile(name, cfg),
            )
        elif path and projects[name].path is None:
            projects[name].path = path
        return projects[name]

    # Batch cwd lookups for every tty process once (not lsof-per-pid in the loop).
    tty_pids: list[int] = []
    for tab in tabs:
        for r in by_tty.get(tty_short(tab["tty"]), []):
            tty_pids.append(r["pid"])
    cwd_by_pid = cwd_for_pids(tty_pids)

    for tab in tabs:
        tty = tty_short(tab["tty"])
        procs_on_tty = by_tty.get(tty, [])
        cwd = None
        for r in sorted(procs_on_tty, key=lambda x: 0 if "zsh" in x["cmd"] else 1):
            cwd = cwd_by_pid.get(r["pid"])
            if cwd:
                break
        name, path = project_from_path(cwd)
        if cwd is None and tab["title"]:
            prefix = tab["title"].split("—", 1)[0].strip()
            if prefix and prefix != Path.home().name:
                for root in ROOTS:
                    cand = root / prefix
                    if cand.is_dir():
                        name, path = prefix, cand
                        break

        label = "shell"
        session_pids: set[int] = set()
        for r in procs_on_tty:
            session_pids |= descendant_pids(r["pid"], kids)
            kind = classify_cmd(r["cmd"])
            if kind in ("claude", "codex", "cursor-agent"):
                label = kind
            elif kind and label == "shell":
                label = kind
        if not session_pids:
            session_pids = {r["pid"] for r in procs_on_tty}

        # Skip the workmap desk window itself
        joined_cmds = " ".join(r["cmd"] for r in procs_on_tty)
        if "workmap" in joined_cmds or "share/workmap/tui.py" in joined_cmds:
            claimed_pids |= session_pids
            continue

        title = re.sub(r"\s—\s*\d+×\d+\s*$", "", tab["title"])
        pretty = label
        if "—" in title:
            # Prefer middle segment (custom / agent task), not cwd user prefix
            parts = [p.strip() for p in title.split("—")]
            # drop trailing raw command segments
            parts = [p for p in parts if p and not p.startswith(("claude ", "codex", "cursor-agent", "caffeinate"))]
            if len(parts) >= 2:
                cand = parts[-1]
                if cand not in ("zsh", "-zsh", "login"):
                    pretty = cand
            elif parts:
                pretty = parts[0]
        pretty = clean_label(pretty) if pretty != label else label
        # If title is "project · something", keep the something
        if " · " in pretty:
            maybe = pretty.split(" · ", 1)[1].strip()
            if maybe:
                pretty = maybe

        mb = rss_tree_mb(session_pids, rows)
        claimed_pids |= session_pids
        proj = ensure(name, path)
        proj.sessions.append(Session(
            kind="window",
            label=pretty if pretty != label else label,
            mb=mb,
            window_id=tab["window_id"],
            tty=tty,
            title=tab["title"],
            profile=tab.get("profile") or None,
            pids=sorted(session_pids),
        ))

    for r in rows:
        if r["pid"] in claimed_pids:
            continue
        kind = classify_cmd(r["cmd"])
        if not kind:
            continue
        path = path_in_cmd(r["cmd"]) or cwd_for_pid(r["pid"])
        if path is None:
            continue
        name, proj_path = project_from_path(path)
        if name in ("home", "other") and path_in_cmd(r["cmd"]) is None:
            continue
        pids = descendant_pids(r["pid"], kids)
        if pids & claimed_pids:
            continue
        mb = rss_tree_mb(pids, rows)
        if mb < 8:
            continue
        claimed_pids |= pids
        proj = ensure(name, proj_path)
        proj.sessions.append(Session(
            kind="bg",
            label=kind,
            mb=mb,
            pids=sorted(pids),
        ))

    items = list(projects.values())
    items.sort(key=lambda p: (-bool(p.window_ids), -p.mb, p.name))
    for p in items:
        p.sessions.sort(key=lambda s: (0 if s.kind == "window" else 1, -s.mb, s.label))
    return items


def _usable_desktop() -> tuple[int, int, int, int]:
    """left, top, right, bottom — leaves room for menu bar + dock."""
    x1, y1, x2, y2 = desktop_bounds()
    return x1 + 6, y1 + 28, x2 - 6, y2 - 56


def _grid_shape(n: int) -> tuple[int, int]:
    if n <= 1:
        return 1, 1
    if n == 2:
        return 1, 2
    if n <= 4:
        return 2, 2
    if n <= 6:
        return 2, 3
    cols = 3 if n <= 9 else 4
    rows = (n + cols - 1) // cols
    return rows, cols


def tile_windows_in_rect(
    window_ids: list[int],
    rect: tuple[int, int, int, int],
    *,
    front: bool = True,
) -> None:
    """Tile windows inside (left, top, right, bottom)."""
    if not window_ids:
        return
    left, top, right, bottom = rect
    width = max(320, right - left)
    height = max(240, bottom - top)
    n = len(window_ids)
    rows, cols = _grid_shape(n)
    cell_w = width // cols
    cell_h = height // rows
    gap = 4

    lines = ['tell application "Terminal"', "activate"]
    for i, wid in enumerate(window_ids):
        row, col = i // cols, i % cols
        bx1 = left + col * cell_w + gap
        by1 = top + row * cell_h + gap
        bx2 = left + (col + 1) * cell_w - gap
        by2 = top + (row + 1) * cell_h - gap
        lines.append("try")
        lines.append(f"  set w to first window whose id is {wid}")
        lines.append("  try")
        lines.append("    set visible of w to true")
        lines.append("  end try")
        lines.append("  try")
        lines.append("    set miniaturized of w to false")
        lines.append("  end try")
        lines.append(f"  set bounds of w to {{{bx1}, {by1}, {bx2}, {by2}}}")
        if front:
            lines.append("  set index of w to 1")
        lines.append("end try")
    lines.append("end tell")
    _osascript("\n".join(lines), timeout=6.0)


def gather_windows(window_ids: list[int]) -> None:
    """Legacy helper: tile across the full usable desktop."""
    left, top, right, bottom = _usable_desktop()
    tile_windows_in_rect(window_ids, (left, top, right, bottom), front=True)


def _try_merge_windows(window_ids: list[int]) -> bool:
    """Merge is intentionally a no-op.

    The old path used System Events to click Terminal → Window → Merge All
    Windows. That leaves menus wedged open (exactly the Shell dropdown freeze)
    and Merge is usually disabled on this machine anyway. Organize tiles instead.
    """
    return False


def organize_project(name: str, *, projects: list[Project] | None = None) -> dict:
    """Tile one project's windows as a group on screen."""
    ensure_title_settings()
    cfg = load_config()
    profile = ensure_project_profile(name, cfg)
    scan = projects if projects is not None else build_projects()
    hit = next((p for p in scan if p.name == name), None)
    if not hit or not hit.window_ids:
        return {"ok": False, "reason": "no Terminal windows", "merged": False, "windows": 0}

    titles: dict[int, str] = {}
    for s in hit.sessions:
        if s.window_id is None:
            continue
        titles[s.window_id] = f"{name} · {short_tool(s.label, s.kind)}"
    set_window_titles(titles)
    apply_profile(hit.window_ids, profile)
    ids = hit.window_ids

    left, top, right, bottom = _usable_desktop()
    tile_windows_in_rect(ids, (left, top, right, bottom), front=True)
    return {
        "ok": True,
        "project": name,
        "merged": False,
        "windows": len(ids),
        "mode": "tiled-group",
    }


def organize_all(*, projects: list[Project] | None = None) -> dict:
    """Give every project with Terminal windows its own screen region."""
    ensure_title_settings()
    scan = projects if projects is not None else build_projects()
    scan = [p for p in scan if p.window_ids]
    if not scan:
        return {"ok": False, "reason": "no Terminal windows", "projects": 0}

    titles: dict[int, str] = {}
    for p in scan:
        for s in p.sessions:
            if s.window_id is None:
                continue
            titles[s.window_id] = f"{p.name} · {short_tool(s.label, s.kind)}"
    set_window_titles(titles)

    left, top, right, bottom = _usable_desktop()
    width = right - left
    height = bottom - top
    n = len(scan)
    rows, cols = _grid_shape(n)
    cell_w = width // cols
    cell_h = height // rows

    placed = 0
    for i, p in enumerate(scan):
        apply_profile(p.window_ids, p.profile)
        row, col = i // cols, i % cols
        ids = list(p.window_ids)
        r = (
            left + col * cell_w + 3,
            top + row * cell_h + 3,
            left + (col + 1) * cell_w - 3,
            top + (row + 1) * cell_h - 3,
        )
        tile_windows_in_rect(ids, r, front=(i == 0))
        placed += 1

    return {"ok": True, "projects": placed, "grid": f"{rows}x{cols}"}


def focus_window(window_id: int) -> None:
    script = f'''
tell application "Terminal"
  activate
  set w to first window whose id is {window_id}
  set index of w to 1
end tell
'''
    _osascript(script, timeout=3.0)


def focus_project(project: Project) -> None:
    if project.window_ids:
        focus_window(project.window_ids[0])


def apply_profile(window_ids: list[int], profile: str) -> None:
    if not window_ids:
        return
    # escape quotes in profile name
    safe = profile.replace('"', '\\"')
    lines = ['tell application "Terminal"']
    for wid in window_ids:
        lines.append(f"set w to first window whose id is {wid}")
        lines.append("repeat with t in tabs of w")
        lines.append(f'set current settings of t to settings set "{safe}"')
        lines.append("end repeat")
    lines.append("end tell")
    _osascript("\n".join(lines), timeout=6.0)


def ensure_title_settings() -> None:
    """Idempotent: only rewrite profile title prefs once per process."""
    global _titles_simplified
    if _titles_simplified:
        return
    simplify_title_settings()
    _titles_simplified = True


def simplify_title_settings() -> None:
    """Turn off noisy Terminal title bits (command path, 80×24) on known profiles."""
    names = [
        "Basic", "Ocean", "Grass", "Homebrew", "Red Sands", "Pro", "Novel",
        "Silver Aerogel", "Man Page", "Solid Colors", "Clear Dark", "Clear Light",
    ]
    lines = ['tell application "Terminal"']
    for n in names:
        safe = n.replace('"', '\\"')
        lines.append(f'try')
        lines.append(f'  tell settings set "{safe}"')
        lines.append("    set title displays window size to false")
        lines.append("    set title displays shell path to false")
        lines.append("    set title displays custom title to true")
        lines.append("  end tell")
        lines.append("end try")
    lines.append("end tell")
    _osascript("\n".join(lines), timeout=5.0)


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


def set_window_title(window_id: int, title: str) -> None:
    set_window_titles({window_id: title})


def set_window_titles(titles: dict[int, str]) -> None:
    """Batch custom titles into one AppleScript (avoids N main-thread hits)."""
    if not titles:
        return
    lines = ['tell application "Terminal"']
    for wid, title in titles.items():
        safe = title.replace("\\", "\\\\").replace('"', '\\"')
        lines.append("try")
        lines.append(f"  set w to first window whose id is {wid}")
        lines.append("  repeat with t in tabs of w")
        lines.append(f'    set custom title of t to "{safe}"')
        lines.append("  end repeat")
        lines.append("end try")
    lines.append("end tell")
    _osascript("\n".join(lines), timeout=6.0)


def set_front_title(title: str) -> None:
    safe = title.replace("\\", "\\\\").replace('"', '\\"')
    script = f'''
tell application "Terminal"
  set custom title of selected tab of front window to "{safe}"
end tell
'''
    _osascript(script, timeout=3.0)


def retitle_all(*, projects: list[Project] | None = None) -> int:
    """Rename every tracked Terminal window to: project · what."""
    ensure_title_settings()
    titles: dict[int, str] = {}
    for proj in (projects if projects is not None else build_projects()):
        for s in proj.sessions:
            if s.window_id is None:
                continue
            what = short_tool(s.label, s.kind)
            titles[s.window_id] = f"{proj.name} · {what}"
    set_window_titles(titles)
    return len(titles)


def retitle_project(name: str, *, projects: list[Project] | None = None) -> int:
    ensure_title_settings()
    titles: dict[int, str] = {}
    for proj in (projects if projects is not None else build_projects()):
        if proj.name != name:
            continue
        for s in proj.sessions:
            if s.window_id is None:
                continue
            what = short_tool(s.label, s.kind)
            titles[s.window_id] = f"{proj.name} · {what}"
    set_window_titles(titles)
    return len(titles)


def set_project_profile(name: str, profile: str, apply: bool = True, *,
                        projects: list[Project] | None = None) -> Project | None:
    cfg = load_config()
    cfg.setdefault("profiles", {})[name] = profile
    save_config(cfg)
    scan = projects if projects is not None else build_projects()
    hit = next((p for p in scan if p.name == name), None)
    if hit and apply:
        apply_profile(hit.window_ids, profile)
    return hit


def snapshot() -> dict:
    projects = build_projects()
    mem = mem_summary()
    tracked = sum(p.mb for p in projects)
    return {
        "mem": mem,
        "tracked_mb": tracked,
        "profiles": list_profiles(),
        "projects": [p.to_dict() for p in projects if p.sessions],
    }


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


def pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # exists, just not ours


def _killable(pids: list[int]) -> list[int]:
    """Drop pids we must never signal: ourselves, our own ancestry, init."""
    forbidden = {0, 1, os.getpid(), os.getppid()}
    try:
        forbidden.add(os.getpgid(0))
    except OSError:
        pass
    out: list[int] = []
    for pid in pids:
        if pid and pid > 1 and pid not in forbidden and pid not in out:
            out.append(pid)
    return out


def _kill_pids(pids: list[int]) -> int:
    """SIGTERM, wait, then SIGKILL only what is still alive.

    The liveness re-check matters: the old code SIGKILLed every pid
    unconditionally after the grace period, so a pid that had already exited
    and been recycled by the OS could take an unrelated process with it.
    """
    uniq = _killable(pids)
    n = 0
    for pid in uniq:
        try:
            os.kill(pid, signal.SIGTERM)
            n += 1
        except (ProcessLookupError, PermissionError):
            pass
    if not uniq:
        return 0
    # Give them a moment to go quietly, then re-check before escalating.
    deadline = time.time() + 0.5
    while time.time() < deadline:
        if not any(pid_alive(p) for p in uniq):
            return n
        time.sleep(0.05)
    for pid in uniq:
        if not pid_alive(pid):
            continue
        try:
            os.kill(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    return n


def background_sessions(
    project_name: str | None = None, *, projects: list[Project] | None = None
) -> list[tuple[str, Session]]:
    out: list[tuple[str, Session]] = []
    for p in projects if projects is not None else build_projects():
        if project_name is not None and p.name != project_name:
            continue
        for s in p.sessions:
            if s.kind == "bg":
                out.append((p.name, s))
    return out


def kill_sessions(sessions: list[Session]) -> dict:
    """Kill exactly these sessions — the ones the caller already showed the user.

    This is the honest entry point: the confirmation prompt quotes a count and
    a size from a scan, and this kills that scan's pids. Re-scanning here (as
    the old kill_background did) meant you confirmed one set and killed another.
    """
    pids: list[int] = []
    for s in sessions:
        pids.extend(s.pids)
    signaled = _kill_pids(pids)
    return {
        "sessions": len(sessions),
        "pids": signaled,
        "mb": sum(s.mb for s in sessions),
    }


def kill_background(
    project_name: str | None = None, *, projects: list[Project] | None = None
) -> dict:
    """Kill leftover processes that have no Terminal window.

    project_name=None → all projects. Pass `projects` to act on a scan you
    already have instead of paying for (and diverging from) a fresh one.
    """
    found = background_sessions(project_name, projects=projects)
    return kill_sessions([s for _, s in found])


def stop_project_stack(name: str, *, projects: list[Project] | None = None) -> dict:
    """devstack down + kill no-window leftovers for that project."""
    try:
        subprocess.run(
            ["devstack", "down", name],
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
        )
    except Exception:
        pass
    bg = kill_background(name, projects=projects)
    return {"project": name, "background": bg}


def close_project_windows(name: str, *, projects: list[Project] | None = None) -> int:
    """Close Terminal windows belonging to a project. Returns count closed."""
    scan = projects if projects is not None else build_projects()
    hit = next((p for p in scan if p.name == name), None)
    if not hit or not hit.window_ids:
        return 0
    lines = ['tell application "Terminal"']
    for wid in hit.window_ids:
        lines.append("try")
        lines.append(f"  close (first window whose id is {wid})")
        lines.append("end try")
    lines.append("end tell")
    _osascript("\n".join(lines), timeout=6.0)
    return len(hit.window_ids)
