"""Command line entry point.

    workmap setup        first run: roots, agent, and the `work` command
    workmap demo [--keep]  try that first run on a throwaway machine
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

  Starting work (the pieces `work` is built from):

    workmap projects     every project directory under your roots
    workmap path <p>     where a project lives
    workmap agent [name] show or set which agent `work` launches
    workmap shell-init [zsh|bash] [--name work]
                         print the `work` shell function; eval it in your shell
"""
from __future__ import annotations

import difflib
import sys

from . import actions, audit, config, layout, scan, shell, terminal
from . import demo as demo_mod
from . import setup as setup_mod
from .config import roots_advice
from .model import fmt_mb, fmt_mem

UNNAMED = "unsorted"

# Every word `main` answers to. Used to tell a mistyped command apart from a
# project name, which is what a bare word otherwise means.
COMMANDS = (
    "setup", "demo", "list", "kill", "log", "titles", "title", "paint",
    "organize", "organize-all", "projects", "path", "agent", "shell-init",
    "help", "version",
)


def flag_value(args: list[str], flag: str, default: str = "") -> str:
    """The argument after `flag`, or `default` if there isn't one.

    `args[args.index(flag) + 1]` reads past the end whenever the flag is last,
    which is the ordinary way to find out what a flag wants: type it and press
    enter. That printed a traceback.
    """
    try:
        i = args.index(flag)
    except ValueError:
        return default
    return args[i + 1] if i + 1 < len(args) else default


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


def pick_agent() -> str:
    """Ask which agent to launch, remembering the answer as the new default.

    The prompt goes to stderr because the caller is a shell function capturing
    stdout — the only thing on stdout is the answer.
    """
    agents = config.available_agents()
    if not agents:
        return "none"
    keys = list(agents) + ["none"]
    current = config.default_agent()
    print("Agent:", file=sys.stderr)
    for i, key in enumerate(keys, 1):
        mark = "  (default)" if key == current else ""
        print(f"  {i}) {key}{mark}", file=sys.stderr)
    print(f"Pick a number or name [Enter={current}]: ", end="", file=sys.stderr)
    sys.stderr.flush()
    try:
        choice = input().strip()
    except (EOFError, KeyboardInterrupt):
        print(file=sys.stderr)
        return current
    if not choice:
        choice = current
    elif choice.isdigit() and 1 <= int(choice) <= len(keys):
        choice = keys[int(choice) - 1]
    config.set_default_agent(choice)
    return choice


def print_no_such_project(name: str) -> str:
    """Why that name did not work, and what would."""
    known = [n for n, _ in config.project_dirs()]
    if not known:
        return (f"There's no project called \"{name}\".\n"
                + (config.roots_advice() or
                   "In fact there are no projects yet — check your roots."))
    lower = name.lower()
    # Substring first (typing a fragment is deliberate), then edit distance
    # for actual typos — "seorack" is not a substring of "seorak".
    close = [n for n in known if lower in n.lower() or n.lower() in lower]
    close += [n for n in difflib.get_close_matches(name, known, n=3, cutoff=0.6)
              if n not in close]
    lines = [f"There's no project called \"{name}\"."]
    if close:
        lines.append("Did you mean: " + ", ".join(close[:5]) + "?")
    else:
        shown = ", ".join(known[:8])
        more = f", and {len(known) - 8} more" if len(known) > 8 else ""
        lines.append(f"You have: {shown}{more}")
    lines.append("Run `work` with no name to pick from a list.")
    return "\n".join(lines)


def print_agents() -> None:
    agents = config.configured_agents()
    available = config.available_agents()
    current = config.default_agent()
    print()
    print(f"  default: {current}")
    for key, command in sorted(agents.items()):
        state = "" if key in available else "   (not installed)"
        mark = "*" if key == current else " "
        print(f"  {mark} {key:<10} {command}{state}")
    print()
    print(f"  set with: workmap agent <name>   ({config.CONFIG_PATH})")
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

    if cmd == "setup":
        return setup_mod.run(args[1:])

    if cmd == "demo":
        return demo_mod.run(args[1:])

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

    # --- the pieces `work` is built from -------------------------------
    if cmd == "projects":
        found = config.project_dirs()
        if not found:
            advice = config.roots_advice() or (
                "no project directories under: "
                + ", ".join(str(r) for r in config.ROOTS)
            )
            print(advice, file=sys.stderr)
            return 1
        for name, _ in found:
            print(name)
        return 0

    if cmd == "path" and len(args) >= 2:
        path = config.project_path(args[1])
        if path is None:
            # A dead end is where a CLI feels unfriendly: say what went wrong
            # and what to type instead, in the same breath.
            print(print_no_such_project(args[1]), file=sys.stderr)
            return 1
        print(path)
        return 0

    if cmd == "agent":
        if "--pick" in args:
            print(pick_agent())
            return 0
        if "--command" in args:
            key = flag_value(args, "--command")
            agents = config.available_agents()
            if key in agents:
                print(agents[key])
            elif key and key != "none":
                # Anything unrecognised is taken literally, so
                # `work seorak "npm test"` launches that instead of an agent.
                print(key)
            return 0
        if len(args) >= 2:
            print(f"default agent → {config.set_default_agent(args[1])}")
            return 0
        print_agents()
        return 0

    if cmd == "shell-init":
        name = flag_value(args, "--name", "work")
        skip = {"--name", name}
        rest = [a for a in args[1:] if not a.startswith("--") and a not in skip]
        try:
            print(shell.shell_init(rest[0] if rest else "zsh", name=name))
        except (ValueError, IndexError) as exc:
            print(str(exc), file=sys.stderr)
            return 1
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

    # A bare word means a project: lay that project's windows out on screen.
    # Before paying a second for a desk scan, rule out the likelier reading —
    # that it was meant to be one of the commands above and got mistyped.
    mistyped = difflib.get_close_matches(cmd, COMMANDS, n=1, cutoff=0.7)
    if cmd.startswith("-") or (mistyped and config.project_path(cmd) is None):
        if mistyped:
            print(f"workmap has no {cmd!r} command. Did you mean "
                  f"`workmap {mistyped[0]}`?", file=sys.stderr)
        else:
            print(f"workmap has no {cmd!r} option. Run `workmap --help` to "
                  "see what it does understand.", file=sys.stderr)
        return 1

    hit = next((p for p in scan.build_projects() if p.name == cmd), None)
    if not hit or not hit.window_ids:
        if config.project_path(cmd) is None:
            print(print_no_such_project(cmd), file=sys.stderr)
        else:
            print(f"{cmd} has no Terminal windows open, so there is nothing "
                  f"to lay out. Start one with `work {cmd}`.", file=sys.stderr)
        return 1
    layout.gather_windows(hit.window_ids)
    print(f"laid out {len(hit.window_ids)} window(s) for {cmd}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
