"""Build the desk map: which projects exist, and what each one is holding.

This is the one expensive call in the tool (~1s, dominated by AppleScript).
Everything downstream takes the result as an argument rather than calling it
again — see actions.py."""
from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

from . import procs, terminal
from .config import ROOTS, ensure_project_profile, load_config
from .model import (Project, Session, classify_cmd, clean_label, is_gui_app,
                    path_in_cmd,
                    project_from_path, tty_short)
from .procs import (cwd_for_pid, cwd_for_pids, descendant_pids,
                    process_snapshot, rss_tree_mb)


def build_projects() -> list[Project]:
    cfg = load_config()
    tabs = terminal.list_terminal_tabs()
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

    # A leftover is a process nothing owns any more. Anything descended from a
    # running GUI app still has an owner that will respawn it, so it is not a
    # leftover no matter what its command line looks like.
    gui_pids = {r["pid"] for r in rows if is_gui_app(r["cmd"])}
    parent_of = {r["pid"]: r["ppid"] for r in rows}

    def gui_owned(pid: int) -> bool:
        seen: set[int] = set()
        while pid and pid > 1 and pid not in seen:
            if pid in gui_pids:
                return True
            seen.add(pid)
            pid = parent_of.get(pid, 0)
        return False

    for r in rows:
        if r["pid"] in claimed_pids:
            continue
        kind = classify_cmd(r["cmd"])
        if not kind:
            continue
        if gui_owned(r["pid"]):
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


def snapshot() -> dict:
    projects = build_projects()
    mem = procs.mem_summary()
    tracked = sum(p.mb for p in projects)
    return {
        "mem": mem,
        "tracked_mb": tracked,
        "profiles": terminal.list_profiles(),
        "projects": [p.to_dict() for p in projects if p.sessions],
    }
