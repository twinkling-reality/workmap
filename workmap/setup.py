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
from .tui import onboarding as ui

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
    current = ui.spin("looking for project directories", config.configured_roots)
    body = []
    if current:
        body += [ui.bullet(ui.path_label(root)) for root in current]
        body.append("")
        body.append(ui.note("a project is any directory directly inside one"))
    else:
        body.append(ui.warn("none set, so nothing can be a project yet"))
        guesses = config.detect_roots()
        if guesses:
            body.append("")
            body += [ui.bullet(ui.path_label(g)) for g in guesses]
            body.append(ui.note("found these — press enter to use them"))
    ui.render(ui.panel("Where your projects live", body, step=1, total=3))

    if not interactive:
        return [str(r) for r in (current or config.detect_roots())]

    if current:
        answer = ui.ask("change them? colon-separated paths", "keep")
        if answer == "keep":
            return [str(r) for r in current]
    else:
        default = ":".join(str(g) for g in config.detect_roots())
        answer = ui.ask("where do your projects live?", default)

    chosen = [p for p in answer.split(":") if p]
    for path in chosen:
        if not Path(path).expanduser().is_dir():
            ui.say("    " + ui.warn(f"{path} does not exist yet"))
    return chosen


def _setup_agents(interactive: bool) -> tuple[dict, str]:
    """Offer what's installed, and let anything else be typed in."""
    print()
    found = ui.spin("looking for installed agents", detect_agents)
    missing = [k for k in AGENT_CANDIDATES if k not in found]

    body = []
    if found:
        body += [ui.found(key, command) for key, command in found.items()]
    else:
        body.append(ui.warn("none of the ones workmap knows about are here"))
    if missing:
        body.append(ui.listing("not installed: " + ", ".join(missing)))
    body.append("")
    body.append(ui.note("anything else works too — type the command to run"))
    ui.render(ui.panel("Which agent `work` launches", body, step=2, total=3))

    keys = list(found) + ["none"]
    default = keys[0] if keys else "none"
    if not interactive:
        return {}, default
    answer = ui.ask("default agent", default)

    agents = {}
    if answer not in keys and answer != "none":
        # A literal command. Give it a name so it can be picked later.
        words = answer.split()
        key = Path(words[0]).name if words else answer
        if words and not shutil.which(words[0]):
            ui.say("    " + ui.warn(
                f"{words[0]} is not on your PATH yet, so `work` falls back"))
        agents[key] = answer
        return agents, key
    return agents, answer


def _setup_shell(interactive: bool) -> None:
    print()
    shell_name = current_shell()
    rc = rc_path(shell_name)
    line = init_line(shell_name)

    if already_wired(rc, line):
        ui.render(ui.panel("The `work` command", [
            ui.listing(f"already set up in {ui.path_label(rc)}", ok=True),
        ], step=3, total=3))
        return

    ui.render(ui.panel("The `work` command", [
        ui.note("changing directory is something only your own shell can do"),
        ui.note("to itself, so `work` is a function your shell evaluates."),
        "",
        ui.bullet(line),
        ui.note(f"   goes in {ui.path_label(rc)}"),
    ], step=3, total=3))
    if not interactive:
        return
    if ui.ask("add it now? y/N", "n").lower().startswith("y"):
        if append_init(rc, line):
            ui.say("    " + ui.listing(f"added — open a new tab, or: source {ui.path_label(rc)}", ok=True))
        else:
            ui.say("    " + ui.warn(f"could not write {rc}; add the line by hand"))


def run(argv: list[str] | None = None) -> int:
    """Walk through everything workmap needs to know."""
    interactive = sys.stdin.isatty()
    print()
    ui.render(ui.title_card(), stagger=False)
    if not interactive:
        ui.say(ui.note("  not a terminal: showing what setup would ask, "
                       "changing nothing"))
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
        ui.say("    " + ui.listing(f"saved to {ui.path_label(config.CONFIG_PATH)}", ok=True))
    _setup_shell(interactive)

    print()
    ui.render(ui.done_card([
        f"{ui.bullet('work')}      pick a project and start on it",
        f"{ui.bullet('workmap')}   the desk map",
    ]), stagger=False)
    print()
    return 0
