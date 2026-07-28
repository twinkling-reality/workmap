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
import re
import shutil
import sys
from pathlib import Path

from . import config, shell
from .tui import onboarding as ui

# Command-line coding agents worth looking for. This list only decides what
# gets *offered*: every entry is checked with shutil.which first, so a name
# that is wrong or that you have never heard of simply never appears. Anything
# not here is still usable: type the command at the prompt, or put it under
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


def name_is_taken(name: str, rc: Path) -> bool:
    """Does the reader already have a command by this name?

    `work` is an ordinary English word and a very ordinary personal alias,
    which `shell.shell_init` says out loud as the reason `--name` exists.
    Adding ours on top shadows theirs in every new tab, and the person least
    able to work out why is the person this screen is written for.

    Two places, because the likely collision is not on PATH. A shell function
    or alias in their own startup file is what `work` usually is, and
    `shutil.which` cannot see one.
    """
    if shutil.which(name):
        return True
    try:
        body = rc.read_text(encoding="utf-8")
    except OSError:
        return False
    pattern = re.compile(
        r"^\s*(alias\s+%s=|(function\s+)?%s\s*\(\s*\))" % (re.escape(name),
                                                           re.escape(name)))
    # Never read our own line back as a command of theirs, or a second run of
    # setup renames the command on every pass until it runs out of names.
    # Redundant while the pattern above only matches `alias x=` and `x()`,
    # since the line we write is an `eval`, and kept because the day somebody
    # widens that pattern is the day it stops being redundant.
    return any(pattern.match(ln) for ln in body.splitlines()
               if not ln.lstrip().startswith("#")
               and "workmap shell-init" not in ln)


def free_name(rc: Path) -> str:
    """`work`, or the first thing near it that nobody is using."""
    for name in ("work", "wm", "wk", "workon"):
        if not name_is_taken(name, rc):
            return name
    return "workmap-work"


def already_wired(rc: Path, line: str) -> bool:
    """Is the init line already live in this rc file? Setup must be re-runnable.

    Live, not merely present. A substring test over the whole file counted a
    commented-out line, so someone who had switched `work` off by putting a
    `#` in front of it was told "Already done" and could never switch it back
    on from here.
    """
    try:
        body = rc.read_text(encoding="utf-8")
    except OSError:
        return False
    return any("workmap shell-init" in ln
               for ln in body.splitlines() if not ln.lstrip().startswith("#"))


def append_init(rc: Path, line: str, *, name: str = "work") -> bool:
    """Add the init line to an rc file. True if it wrote anything.

    `name` only labels the line. It is what somebody reads when they open
    their own startup file six months later and want to know what put this
    here, so it has to be the command they actually got rather than the one
    it is usually called.
    """
    if already_wired(rc, line):
        return False
    try:
        rc.parent.mkdir(parents=True, exist_ok=True)
        existing = rc.read_text(encoding="utf-8") if rc.exists() else ""
        prefix = "" if existing.endswith("\n") or not existing else "\n"
        with open(rc, "a", encoding="utf-8") as fh:
            fh.write(f"{prefix}\n# workmap: the `{name}` command\n{line}\n")
        return True
    except OSError:
        return False


def _setup_roots(interactive: bool) -> list[str]:
    """Confirm or ask where projects live."""
    current = ui.spin("Looking for your projects", config.configured_roots)
    shown = current or config.detect_roots()
    body = []
    if shown:
        body.append(ui.note("Looks like you keep them here:"))
        body.append("")
        body += [ui.bullet(ui.path_label(root)) for root in shown]
        body.append("")
        body.append(ui.note("Every folder directly inside becomes a project,"))
        example = ui.path_label(Path(str(shown[0])) / "my-app")
        body.append(ui.note(f"so {example} shows up as \u201cmy-app\u201d."))
    else:
        body.append(ui.warn("We couldn't find a projects folder."))
        body.append("")
        body.append(ui.note("Tell us where you keep your code and we'll"))
        body.append(ui.note("remember it. Something like ~/dev or ~/code."))
    ui.render(ui.panel("Where do you keep your projects?", body,
                       step=1, total=3))

    if not interactive:
        return [str(r) for r in shown]

    if shown:
        default = ":".join(str(r) for r in shown)
        answer = ui.ask("Use these?",
                        enter_does="yes", default=default)
    else:
        answer = ui.ask("Where are they?",
                        enter_does="skip for now", default="")

    chosen = [p for p in answer.split(":") if p]
    for path in chosen:
        if not Path(path).expanduser().is_dir():
            ui.say("    " + ui.warn(f"Heads up: {path} doesn't exist yet."))
    return chosen


def _setup_agents(interactive: bool) -> tuple[dict, str]:
    """Offer what's installed, and let anything else be typed in."""
    print()
    found = ui.spin("Checking what you have installed", detect_agents)
    missing = [k for k in AGENT_CANDIDATES if k not in found]

    body = []
    if found:
        body.append(ui.note("You already have these:"))
        body.append("")
        body += [ui.found(key, command) for key, command in found.items()]
    else:
        body.append(ui.warn("We didn't find any of the agents we know about."))
    if missing:
        body.append("")
        body.append(ui.listing("Not found: " + ", ".join(missing)))
    body.append("")
    body.append(ui.note("Use something else? Type its command instead,"))
    body.append(ui.note("like \u201caider --model sonnet\u201d. Type \u201cnone\u201d to"))
    body.append(ui.note("just open the folder without starting anything."))
    ui.render(ui.panel("Which one should `work` start for you?", body,
                       step=2, total=3))

    keys = list(found) + ["none"]
    # Whatever they picked last time, if it is still installed. This used to
    # be "the first agent that happens to be on PATH", so re-running setup and
    # pressing Enter, which the screen invites, silently replaced a choice the
    # user had already made.
    chosen = config.default_agent()
    default = chosen if chosen in keys else (keys[0] if keys else "none")
    if not interactive:
        return {}, default
    answer = ui.ask("Which one?", enter_does=default, default=default)

    agents = {}
    if answer not in keys and answer != "none":
        # A literal command. Give it a name so it can be picked later.
        words = answer.split()
        key = Path(words[0]).name if words else answer
        if words and not shutil.which(words[0]):
            ui.say("    " + ui.warn(
                f"Heads up: {words[0]} isn't installed yet, so `work` will"
                f" use something else until it is."))
        agents[key] = answer
        return agents, key
    return agents, answer


def _a_project_under(roots: list[str]) -> str:
    """A project name from the roots just chosen.

    Not config.project_dirs(): config.ROOTS is read once at import, so it
    still holds whatever this process started with, and the closing screen
    would offer a project from the roots the reader had just replaced.
    """
    candidates = roots or [str(r) for r in config.ROOTS]
    for root in candidates:
        try:
            entries = sorted(Path(root).expanduser().iterdir())
        except OSError:
            continue
        for entry in entries:
            if (not entry.name.startswith(".") and config.addressable(entry.name)
                    and entry.is_dir()):
                return entry.name
    return ""


def _setup_shell(interactive: bool) -> tuple[str, Path]:
    """Returns (what happened, rc_path).

    Three answers, not two. This used to return "needs a new tab" for every
    path including the one where the user declined, and Enter is the decline:
    the prompt is `enter_does="skip"`. So the likeliest first run ended on a
    card headed "you're all set" telling the reader to open a new tab and run
    `work`, a command that had just not been installed.

        wired    it is in the rc file, this shell has not read it yet
        already  it was in the rc file before we got here
        skipped  the reader said no, or we could not write
    """
    print()
    shell_name = current_shell()
    rc = rc_path(shell_name)
    line = init_line(shell_name)

    if already_wired(rc, line):
        ui.render(ui.panel("Switching on the `work` command", [
            ui.listing(f"Already done. It's in {ui.path_label(rc)}.", ok=True),
            "",
            ui.note("Nothing to do here."),
        ], step=3, total=3))
        return "already", rc

    # A name nobody is using. `work` is an ordinary word and an ordinary
    # personal alias, and since Enter now says yes, a reader who has one gets
    # theirs shadowed in every new tab without having typed anything.
    name = free_name(rc)
    line = init_line(shell_name, name=name)
    body = [
        ui.note(f"`{name}` moves you into a project folder, and only your"),
        ui.note("own shell can do that, so it lives in your shell,"),
        ui.note("not in workmap. It needs this one line:"),
        "",
        ui.bullet(line),
    ]
    if name != "work":
        body += [
            "",
            ui.warn(f"You already have a `work` command, so this one is"),
            ui.warn(f"called `{name}` instead. Yours is untouched."),
        ]
    body += ["", ui.note(f"We can add it to {ui.path_label(rc)} for you."),
             ui.note("Nothing else in that file is changed, and taking the"),
             ui.note("line out again switches it back off.")]
    ui.render(ui.panel(f"Last thing: switching on `{name}`", body,
                       step=3, total=3))
    if not interactive:
        return "skipped", rc
    # Enter adds it, like the two questions before this one. It used to skip,
    # which meant the likeliest guided run, three presses of Enter, ended with
    # the command the whole tool is named for not installed, and a card
    # telling the reader to edit a startup file by hand. The screen above
    # shows the exact line and names the file before asking, so Enter here is
    # still an answer to a question that was put.
    if not ui.ask("Add it for you?",
                  enter_does="yes", default="y").lower().startswith("n"):
        if append_init(rc, line, name=name):
            ui.say("    " + ui.listing("Added.", ok=True))
            return "wired", rc
        ui.say("    " + ui.warn(
            f"Couldn't write {ui.path_label(rc)}. Add the line by hand."))
        return "skipped", rc
    return "skipped", rc


def run(argv: list[str] | None = None) -> int:
    """Walk through everything workmap needs to know."""
    interactive = sys.stdin.isatty()
    print()
    ui.render(ui.title_card([
        "Where you keep your projects",
        "Which agent you want to start",
        "Switching on the `work` command",
    ]), stagger=False)
    if not interactive:
        ui.say(ui.note("  (Not a terminal, so this is only a preview. "
                       "Nothing will be saved.)"))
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
        ui.say("    " + ui.listing(f"Saved to {ui.path_label(config.CONFIG_PATH)}", ok=True))
    shell_state, rc = _setup_shell(interactive)

    print()
    # Show a project they actually have, read after the roots were saved: the
    # module-level ROOTS is frozen at import, so asking config directly would
    # answer for the roots this process started with rather than the ones the
    # reader just chose.
    sample = _a_project_under(roots)
    rows = []
    if shell_state == "wired":
        # Nothing below works in this tab until the shell reloads, so this
        # goes first and is the only amber thing on the screen.
        rows += [
            ui.warn("First, open a new terminal tab."),
            ui.note(f"Or run:  source {ui.path_label(rc)}"),
            "",
        ]
    if shell_state == "skipped":
        # The name the step above offered, which is not always `work`: this
        # card used to print the `work` line regardless, so a reader who had
        # been shown `wm` was told by hand to install something else.
        name = free_name(rc)
        # It was not switched on, so nothing below may suggest typing it.
        rows += [
            ui.note(f"`{name}` is not switched on. To do it yourself, add"),
            ui.note(f"this line to {ui.path_label(rc)}:"),
            "",
            ui.bullet(init_line(current_shell(), name=name)),
            "",
            ui.note("Then open a new terminal tab. In the meantime:"),
            "",
            ui.command("workmap"),
            ui.command_note("see everything you have open"),
            "",
            ui.note("Run `workmap setup` again any time to change this."),
        ]
        ui.render(ui.done_card(rows, "one thing left"), stagger=False)
        print()
        return 0
    rows.append(ui.note("Then try:"))
    rows.append("")
    rows.append(ui.command("work"))
    rows.append(ui.command_note("lists your projects, pick one by number"))
    rows.append("")
    if sample:
        rows.append(ui.command(f"work {sample}"))
        rows.append(ui.command_note("go straight to that one"))
        rows.append("")
    rows.append(ui.command("workmap"))
    rows.append(ui.command_note("see everything you have open"))
    rows.append("")
    rows.append(ui.note("Run `workmap setup` again any time to change this."))
    ui.render(ui.done_card(rows), stagger=False)
    print()
    return 0
