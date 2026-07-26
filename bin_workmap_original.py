#!/usr/bin/env python3
"""workmap — personal Terminal desk map (RAM + gather + project colors).

  workmap              interactive terminal UI  (default)
  workmap list         one-shot text snapshot
  workmap <project>    gather that project's windows
  workmap paint <name> apply remembered color to project / front window
  workmap title <proj> [what]  set front tab to "proj · what"
  workmap titles       rename all Terminal tabs to "project · what"
  workmap kill [proj]  quit leftover background processes (no window)
  workmap organize [proj]   smart-layout one project on screen
  workmap organize-all      one screen region per project
  workmap ui           optional browser UI (not recommended)
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

SHARE = Path.home() / ".local" / "share" / "workmap"
sys.path.insert(0, str(SHARE))

import core  # noqa: E402


def print_list() -> None:
    snap = core.snapshot()
    mem = snap["mem"]
    print()
    print(
        f"  workmap · free {core.fmt_mem(mem['free_mb'])}   "
        f"swap {core.fmt_mem(mem['swap_mb'])}   "
        f"tracked {core.fmt_mb(snap['tracked_mb'])}"
    )
    print("  " + "─" * 56)
    for i, p in enumerate(snap["projects"], 1):
        print(f"  {i:>2}) {p['name']:<18} {core.fmt_mb(p['mb']):>6}   {p['profile']}")
        rows = p["sessions"]
        for j, s in enumerate(rows):
            mark = "├─" if j < len(rows) - 1 or p["hidden_count"] else "└─"
            print(f"       {mark} {s['label'][:48]:<48} {core.fmt_mb(s['mb']):>6}")
        if p["hidden_count"]:
            print(f"       └─ +{p['hidden_count']} more")
        print()
    print()


def main() -> None:
    args = sys.argv[1:]
    if not args:
        os.execv(sys.executable, [sys.executable, str(SHARE / "tui.py")])
    if args[0] in ("-h", "--help", "help"):
        print(__doc__)
        return
    if args[0] == "list":
        print_list()
        return
    if args[0] == "ui":
        os.execv(sys.executable, [sys.executable, str(SHARE / "server.py")])
    if args[0] == "paint" and len(args) >= 2:
        profile = core.paint_project(args[1])
        print(f"{args[1]} → {profile}")
        return
    if args[0] == "titles":
        n = core.retitle_all()
        print(f"renamed {n} terminal tabs → project · what")
        return
    if args[0] == "kill":
        name = args[1] if len(args) >= 2 else None
        result = core.kill_background(name)
        scope = name or "all projects"
        print(
            f"quit {result['sessions']} leftover(s) on {scope} "
            f"(~{core.fmt_mb(result['mb'])}, {result['pids']} pids)"
        )
        return
    if args[0] in ("organize", "org") and len(args) >= 2:
        result = core.organize_project(args[1])
        print(result)
        return
    if args[0] in ("organize-all", "org-all"):
        result = core.organize_all()
        print(result)
        return
    if args[0] == "title" and len(args) >= 2:
        what = args[2] if len(args) >= 3 else "shell"
        # Cheap path for `work`: title the front tab only (no profile rewrite).
        core.set_front_title(f"{args[1]} · {what}")
        print(f"{args[1]} · {what}")
        return
    name = args[0]
    projects = core.build_projects()
    hit = next((p for p in projects if p.name == name), None)
    if not hit:
        print(f"no project '{name}' with sessions right now")
        sys.exit(1)
    core.gather_windows(hit.window_ids)


if __name__ == "__main__":
    main()
