"""First run: roots, agents, and the one line that turns on `work`.

Three things have to be true before workmap is useful, and none of them can be
guessed reliably: where your projects live, which agent you want launched, and
whether your shell has been told about `work`. Leaving all three to the README
means most people get a tool that maps an empty desk and never mentions the
half they'd actually use every day.

Everything here is a plain function over its inputs; `run()` is the only part
that talks to a person, so the rest is testable.
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

from . import config, shell

# Command-line coding agents worth looking for. This list only decides what
# gets *offered*: every entry is checked with shutil.which first, so a name
# that is wrong or that you have never heard of simply never appears. Anything
# not here is still usable — type the command at the prompt, or put it under
# "agents" in the config file.
AGENT_CANDIDATES = {
    "claude": "claude",
    "codex": "codex",
    "cursor": "cursor-agent",
    "aider": "aider",
    "gemini": "gemini",
    "opencode": "opencode",
    "goose": "goose",
    "amp": "amp",
}

RC_FILES = {
    "zsh": "~/.zshrc",
    "bash": "~/.bashrc",
}


def detect_agents(candidates: dict | None = None) -> dict:
    """Which candidate agents are actually installed here."""
    found = {}
    for key, command in (candidates or AGENT_CANDIDATES).items():
        words = (command or "").split()
        if words and shutil.which(words[0]):
            found[key] = command
    return found


def current_shell() -> str:
    """zsh or bash, from $SHELL. Defaults to zsh, which is the macOS default."""
    name = Path(os.environ.get("SHELL", "")).name
    return name if name in shell.SUPPORTED_SHELLS else "zsh"


def rc_path(shell_name: str) -> Path:
    return Path(RC_FILES.get(shell_name, "~/.zshrc")).expanduser()


def init_line(shell_name: str, *, name: str = "work") -> str:
    extra = f" --name {name}" if name != "work" else ""
    return f'eval "$(workmap shell-init {shell_name}{extra})"'


def already_wired(rc: Path, line: str) -> bool:
    """Is the init line already in this rc file? Setup must be re-runnable."""
    try:
        body = rc.read_text(encoding="utf-8")
    except OSError:
        return False
    return "workmap shell-init" in body


def append_init(rc: Path, line: str) -> bool:
    """Add the init line to an rc file. True if it wrote anything."""
    if already_wired(rc, line):
        return False
    try:
        rc.parent.mkdir(parents=True, exist_ok=True)
        existing = rc.read_text(encoding="utf-8") if rc.exists() else ""
        prefix = "" if existing.endswith("\n") or not existing else "\n"
        with open(rc, "a", encoding="utf-8") as fh:
            fh.write(f"{prefix}\n# workmap: the `work` command\n{line}\n")
        return True
    except OSError:
        return False


def _ask(prompt: str, default: str = "") -> str:
    try:
        answer = input(prompt).strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return default
    return answer or default


def _setup_roots(interactive: bool) -> list[str]:
    """Confirm or ask where projects live."""
    print("Project roots")
    current = config.configured_roots()
    if current:
        for root in current:
            print(f"  {root}")
        print("  (a project is a directory directly inside one of these)")
        if not interactive:
            return [str(r) for r in current]
        answer = _ask("  Change them? path, colon-separated [keep]: ")
        if not answer:
            return [str(r) for r in current]
        chosen = [p for p in answer.split(":") if p]
    else:
        print("  none set, so nothing can be a project yet")
        guesses = config.detect_roots()
        if guesses:
            print("  found: " + ", ".join(str(g) for g in guesses))
        if not interactive:
            return [str(g) for g in guesses]
        default = ":".join(str(g) for g in guesses)
        answer = _ask(f"  Where do your projects live?{f' [{default}]' if default else ''}: ",
                      default)
        chosen = [p for p in answer.split(":") if p]

    for path in chosen:
        if not Path(path).expanduser().is_dir():
            print(f"  note: {path} does not exist yet")
    return chosen


def _setup_agents(interactive: bool) -> tuple[dict, str]:
    """Offer what's installed, and let anything else be typed in."""
    print()
    print("Agents")
    found = detect_agents()
    missing = [k for k in AGENT_CANDIDATES if k not in found]
    if found:
        for key, command in found.items():
            print(f"  {key:<10} {command}")
    else:
        print("  none of the ones workmap knows about are installed")
    if missing:
        print(f"  not installed: {', '.join(missing)}")

    keys = list(found) + ["none"]
    default = keys[0] if keys else "none"
    if not interactive:
        return {}, default
    print("  Anything else works too: type the command to run.")
    answer = _ask(f"  Which should `work` launch by default? [{default}]: ",
                  default)

    agents = {}
    if answer not in keys and answer != "none":
        # A literal command. Give it a name so it can be picked later.
        words = answer.split()
        key = Path(words[0]).name if words else answer
        if words and not shutil.which(words[0]):
            print(f"  note: {words[0]} is not on your PATH yet, so `work` will"
                  f" fall back until it is")
        agents[key] = answer
        return agents, key
    return agents, answer


def _setup_shell(interactive: bool) -> None:
    print()
    print("The `work` command")
    shell_name = current_shell()
    rc = rc_path(shell_name)
    line = init_line(shell_name)
    if already_wired(rc, line):
        print(f"  already set up in {rc}")
        return
    print(f"  add this to {rc}:")
    print(f"      {line}")
    if not interactive:
        return
    answer = _ask("  Add it now? [y/N]: ", "n").lower()
    if answer.startswith("y"):
        if append_init(rc, line):
            print(f"  added. Open a new tab, or run: source {rc}")
        else:
            print(f"  could not write {rc}; add the line by hand")


def run(argv: list[str] | None = None) -> int:
    """Walk through everything workmap needs to know."""
    interactive = sys.stdin.isatty()
    print()
    print("workmap setup")
    print()
    if not interactive:
        print("(not a terminal: showing what setup would ask, changing nothing)")
        print()

    roots = _setup_roots(interactive)
    agents, default_agent = _setup_agents(interactive)
    if interactive:
        cfg = config.load_config()
        if roots:
            cfg["roots"] = roots
        if agents:
            cfg.setdefault("agents", {}).update(agents)
        cfg["default_agent"] = default_agent
        config.save_config(cfg)
        print()
        print(f"  saved to {config.CONFIG_PATH}")
    _setup_shell(interactive)

    print()
    print("Then:")
    print("  work              pick a project and start")
    print("  workmap           the desk map")
    print()
    return 0
