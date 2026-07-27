"""Command line entry point.

    workmap              interactive desk map (default)
    workmap list         one-shot text snapshot
    workmap <project>    gather that project's windows on screen
    workmap paint <p>    apply the remembered colour to a project
    workmap title <p> [what]   set the front tab to "project · what"
    workmap titles       rename every Terminal tab to "project · what"
    workmap kill [p]     quit leftover background processes
    workmap kill -n [p]  show what `kill` would quit, without signalling
    workmap log [n]      what workmap has signalled, and what happened
    workmap organize [p] lay one project out on screen
    workmap organize-all give every project its own screen region
"""
from __future__ import annotations

import sys

from . import actions, audit, layout, scan, terminal
from .config import roots_advice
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
    advice = terminal.unsupported_host() or roots_advice()
    if advice:
        print(f"  {advice}")
        print()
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


def print_log(limit: int = 20) -> None:
    """What workmap has signalled, most recent last."""
    records = audit.read_recent(limit * 2)
    intents = {r["id"]: r for r in records if r.get("event") == "intent"}
    outcomes = {r["id"]: r for r in records if r.get("event") == "outcome"}
    if not intents:
        print(f"\n  no kills recorded yet ({audit.log_path()})\n")
        return
    print()
    for event_id, intent in list(intents.items())[-limit:]:
        done = outcomes.get(event_id)
        tag = "DRY RUN" if intent.get("dry_run") else "kill"
        print(f"  {intent['at']}  {tag}  {intent['reason']}  "
              f"({intent['count']} pids)")
        if done is None:
            print("      no outcome recorded: workmap did not finish this kill")
            continue
        by_pid = {t["pid"]: t for t in intent.get("targets", [])}
        for o in done.get("outcomes", []):
            cmd = by_pid.get(o["pid"], {}).get("cmd", "")
            sig = o.get("signal") or "-"
            print(f"      {o['pid']:>7}  {sig:<8} {o['result']:<18} {cmd[:60]}")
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
        rest = [a for a in args[1:] if a not in ("-n", "--dry-run")]
        dry = len(rest) != len(args) - 1
        name = rest[0] if rest else None
        result = actions.kill_background(name, dry_run=dry)
        verb = "would quit" if dry else "quit"
        print(
            f"{verb} {result['sessions']} leftover(s) on {name or 'all projects'} "
            f"(~{fmt_mb(result['mb'])}, {result['pids']} pids)"
        )
        if dry:
            for o in result["outcomes"]:
                print(f"    {o['pid']:>7}  {o['result']}")
        return 0

    if cmd == "log":
        n = int(args[1]) if len(args) >= 2 and args[1].isdigit() else 20
        print_log(n)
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
        # Cheap path for shell wrappers: title the front tab only, no
        # profile rewrite and no desk scan.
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
