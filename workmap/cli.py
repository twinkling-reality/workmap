"""Command line entry point.

    workmap              interactive desk map (default)
    workmap list         one-shot text snapshot
    workmap <project>    gather that project's windows on screen
    workmap paint <p>    apply the remembered colour to a project
    workmap title <p> [what]   set the front tab to "project · what"
    workmap titles       rename every Terminal tab to "project · what"
    workmap kill [p]     quit leftover background processes
    workmap organize [p] lay one project out on screen
    workmap organize-all give every project its own screen region
"""
from __future__ import annotations

import sys

from . import actions, layout, scan
from .model import fmt_mb, fmt_mem

UNNAMED = "unsorted"


def print_list() -> None:
    snap = scan.snapshot()
    mem = snap["mem"]
    print()
    print(
        f"  workmap · free {fmt_mem(mem['free_mb'])}   "
        f"swap {fmt_mem(mem['swap_mb'])}   "
        f"tracked {fmt_mb(snap['tracked_mb'])}"
    )
    print("  " + "─" * 56)
    for i, p in enumerate(snap["projects"], 1):
        name = p["name"] or UNNAMED
        print(f"  {i:>2}) {name:<18} {fmt_mb(p['mb']):>6}   {p['profile']}")
        rows = p["sessions"]
        for j, s in enumerate(rows):
            mark = "├─" if j < len(rows) - 1 or p["hidden_count"] else "└─"
            print(f"       {mark} {s['label'][:48]:<48} {fmt_mb(s['mb']):>6}")
        if p["hidden_count"]:
            print(f"       └─ +{p['hidden_count']} more")
        print()
    print()


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)

    if not args:
        from .tui.app import run
        return run()

    cmd = args[0]

    if cmd in ("-h", "--help", "help"):
        print(__doc__)
        return 0

    if cmd in ("-V", "--version"):
        from . import __version__
        print(f"workmap {__version__}")
        return 0

    if cmd == "list":
        print_list()
        return 0

    if cmd == "paint" and len(args) >= 2:
        print(f"{args[1]} → {actions.paint_project(args[1])}")
        return 0

    if cmd == "titles":
        print(f"renamed {actions.retitle_all()} terminal tabs → project · what")
        return 0

    if cmd == "kill":
        name = args[1] if len(args) >= 2 else None
        result = actions.kill_background(name)
        print(
            f"quit {result['sessions']} leftover(s) on {name or 'all projects'} "
            f"(~{fmt_mb(result['mb'])}, {result['pids']} pids)"
        )
        return 0

    if cmd in ("organize", "org") and len(args) >= 2:
        print(actions.organize_project(args[1]))
        return 0

    if cmd in ("organize-all", "org-all"):
        print(actions.organize_all())
        return 0

    if cmd == "title" and len(args) >= 2:
        from . import terminal
        what = args[2] if len(args) >= 3 else "shell"
        # Cheap path for `work`: title the front tab only (no profile rewrite).
        terminal.set_front_title(f"{args[1]} · {what}")
        print(f"{args[1]} · {what}")
        return 0

    # Bare name: gather that project's windows.
    hit = next((p for p in scan.build_projects() if p.name == cmd), None)
    if not hit:
        print(f"no project '{cmd}' with sessions right now", file=sys.stderr)
        return 1
    layout.gather_windows(hit.window_ids)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
