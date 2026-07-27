"""Where workmap keeps its settings, and which colour each project gets."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import unicodedata
from pathlib import Path

from .themes import ASSIGN_ORDER, PROFILE_SWATCHES

CONFIG_DIR = Path.home() / ".config" / "workmap"
CONFIG_PATH = CONFIG_DIR / "projects.json"
SESSION_VISIBLE = 3

# Below this, a leftover tree is not worth a line on screen.
#
# The number only means something alongside how memory is measured. It was 8,
# chosen against `ps` RSS, where it sat *above* most real leftovers: eleven
# orphaned astro servers holding 1.6 GB reported 1-2 MB of RSS each and were
# silently filtered out. The tool was blind to exactly the leak it exists to
# find. Against phys_footprint the smallest genuine dev server on a real
# machine is about 10 MB (a bare esbuild service), so this is set below that
# on purpose. It excludes processes that are already effectively gone and
# nothing else.
#
# Erring low is the right direction: a leftover is worth quitting because it
# holds a port and a file watcher, not only because it holds memory.
LEFTOVER_FLOOR_MB = 4
# The smallest real dev-server footprint observed, which the floor must stay
# under. Tested, so raising the floor past it fails loudly.
SMALLEST_REAL_DEV_SERVER_MB = 10

# Directories that commonly hold a developer's projects, tried in order when
# nothing has been configured. Only used to guess; `roots` in the config file
# is what actually decides.
ROOT_GUESSES = ("dev", "code", "src", "projects", "work", "Developer")


def load_config() -> dict:
    """The settings, or the empty default. Reading must never raise.

    It used to make the directory first, and that call sat outside the try.
    ROOTS is computed at import, so on a machine where ~/.config cannot hold a
    directory (it exists as a file, the home is read-only) importing workmap
    at all ended in a traceback: `workmap --help`, `workmap --version` and
    `import workmap` in someone else's program all died before reaching the
    line that would have explained anything.

    Making the directory belongs to writing, which is where it now happens.
    """
    try:
        return json.loads(CONFIG_PATH.read_text())
    except Exception:
        return {"profiles": {}}


# Where an unreadable settings file is kept rather than thrown away.
KEPT_SUFFIX = ".unreadable"


def kept_path() -> Path:
    return CONFIG_PATH.with_name(CONFIG_PATH.name + KEPT_SUFFIX)


def _keep_anything_unreadable() -> None:
    """Move a settings file we cannot parse aside instead of over-writing it.

    load_config() turns any parse failure into an empty default and says
    nothing, and every write path here is a read-modify-write built on it. So
    one stray comma in projects.json cost the user their roots, their agents
    and every colour they had chosen, permanently and silently, at the next
    thing that happened to write: `workmap paint`, `workmap agent`, or the
    `work` function, which writes twice per invocation.

    Failing to parse is not the same as having nothing to say. Keep it.
    """
    if not CONFIG_PATH.exists():
        return
    try:
        json.loads(CONFIG_PATH.read_text())
        return
    except (OSError, ValueError):
        pass
    try:
        os.replace(CONFIG_PATH, kept_path())
    except OSError:
        pass


def save_config(cfg: dict) -> None:
    """Write the settings file in one step, keeping anything unreadable.

    write_text() truncates and then writes, so the file is empty for the gap
    between the two and a crash in it leaves nothing. A reader that catches
    that moment sees no settings and, being a read-modify-write itself, makes
    it permanent. Writing beside it and renaming is atomic: a reader gets the
    old file or the new one, never half of either.
    """
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    _keep_anything_unreadable()
    tmp = CONFIG_PATH.with_name(CONFIG_PATH.name + ".tmp")
    tmp.write_text(json.dumps(cfg, indent=2) + "\n")
    os.replace(tmp, CONFIG_PATH)


def detect_roots() -> list[Path]:
    home = Path.home()
    return [home / name for name in ROOT_GUESSES if (home / name).is_dir()]


def configured_roots() -> list[Path]:
    """Where projects live, in order of precedence.

    A project is the first directory *under* a root, so the root has to be the
    directory that contains your projects, not its parent. Pointing at ~/dev
    when your work is in ~/dev/Company would name every project "Company".
    That's why this is configuration and not a guess baked into the source.
    """
    env = os.environ.get("WORKMAP_ROOTS") or os.environ.get("DEVSTACK_ROOTS", "")
    if env:
        return [Path(p).expanduser() for p in env.split(":") if p]
    configured = load_config().get("roots") or []
    if configured:
        return [Path(p).expanduser() for p in configured]
    return detect_roots()


ROOTS = configured_roots()

NO_ROOTS_ADVICE = (
    "workmap doesn't know where you keep your projects yet. Run: workmap setup"
)


def roots_advice() -> str:
    """What to tell the user when nothing can be a project.

    Without roots the scanner cannot say which directories are projects, so it
    declines to call anything an orphan rather than treating every directory
    on the machine as one. That is the safe answer but a silent one: a fresh
    install would just never find anything and never explain why.

    A root that is set but is not there is the same silence with a harder
    cause to guess: a typo in the config file, a disk that is not mounted, a
    directory that has been renamed. project_dirs() steps over an unreadable
    root without a word, so `workmap projects` printed nothing and `workmap`
    drew an empty desk, both of which look exactly like having no work open.
    """
    if not ROOTS:
        return NO_ROOTS_ADVICE
    missing = [str(r) for r in ROOTS if not r.is_dir()]
    if not missing:
        return ""
    named = ", ".join(missing)
    if len(missing) == len(ROOTS):
        return (f"workmap can't find where you keep your projects: {named}. "
                f"Run: workmap setup")
    return f"one of your project folders isn't there: {named}"


def default_profile(name: str) -> str:
    """The colour a project gets when the user has not chosen one.

    Derived from the name rather than handed out in first-seen order, so it is
    the same on every scan, every machine, and whatever else is open at the
    time. The order-based version had to be written to disk to be stable,
    which meant a scan, something that happens on every keypress, rewrote
    the config file, and every synthetic bucket name the scanner produced
    ("other", "home", and once an empty string) was saved as if it were a
    project the user cared about.

    Two projects can land on the same colour. That is a much smaller problem
    than colours moving around between refreshes.
    """
    if not name:
        return "Basic"
    # A stable hash: Python's is randomised per process, which would defeat
    # the entire point.
    digest = hashlib.sha256(name.encode("utf-8")).digest()
    return ASSIGN_ORDER[digest[0] % len(ASSIGN_ORDER)]


def profile_for(name: str, cfg: dict) -> str:
    """The colour to draw this project in. Reads only; never writes.

    An explicit choice always wins; everything else is derived. This is what
    the scanner calls, so scanning cannot touch the disk.
    """
    chosen = cfg.get("profiles", {}).get(name)
    return chosen if chosen else default_profile(name)


def addressable(name: str) -> bool:
    """Can this directory name be used as a project name?

    Everything a project name touches is line-oriented or goes straight to a
    terminal. `workmap projects` prints one per line and the `work` function
    picks by line number, so a name containing a newline is two entries in the
    list and neither of them is a directory. A name containing an escape
    character is worse than useless: it is printed unquoted into the picker and
    into the tab title, where it can move the cursor and repaint the screen.

    Refusing is better than rewriting. A sanitised name no longer matches the
    directory it came from, so `work` would land somewhere else or nowhere;
    a name that cannot be typed safely is one the tool should not offer.
    """
    return bool(name) and all(ch >= " " and ch != "\x7f" for ch in name)


def project_dirs() -> list[tuple[str, Path]]:
    """Every project that exists on disk, whether or not anything is running.

    build_projects() only knows about projects with live sessions, which is
    the wrong list for starting work: the project you want next is usually the
    one with nothing open. A project is the first directory under a root, same
    definition as everywhere else.
    """
    def resolved(path: Path) -> Path:
        try:
            return path.resolve()
        except OSError:
            return path

    # A directory that is itself a configured root holds projects, it is not
    # one. With ~/dev and ~/dev/Company both set, "Company" was offered as a
    # project and `work Company` landed in the folder holding the real ones.
    root_paths = {resolved(r) for r in ROOTS}
    seen: dict[str, Path] = {}
    for root in ROOTS:
        try:
            entries = sorted(root.iterdir())
        except OSError:
            continue
        for entry in entries:
            if entry.name.startswith(".") or not addressable(entry.name):
                continue
            if not entry.is_dir():
                continue
            if resolved(entry) in root_paths:
                continue
            seen.setdefault(entry.name, entry)
    return sorted(seen.items())


def same_name(a: str, b: str) -> bool:
    """Do these name the same project?

    Compared with accents composed on both sides. macOS filesystems disagree
    about whether "é" is one character or two: APFS keeps what you gave it,
    HFS+ decomposes, and a name typed at a keyboard is composed. So a project
    read off one volume did not match itself typed at a prompt, and the tool
    answered `There's no project called "café-api". Did you mean: café-api?`
    with the two spellings looking identical on screen.
    """
    return (unicodedata.normalize("NFC", a) == unicodedata.normalize("NFC", b))


def project_path(name: str) -> Path | None:
    """Where a project lives, by name. None if there is no such directory."""
    for candidate, path in project_dirs():
        if same_name(candidate, name):
            return path
    return None


# The agents worth offering, and how to launch each one. A key is only shown
# if its binary is actually on PATH, so nobody is offered a tool they do not
# have. Override any of these under "agents" in the config file.
AGENT_DEFAULTS = {
    "claude": "claude",
    "codex": "codex",
    "cursor": "cursor-agent",
    "aider": "aider",
    "gemini": "gemini",
    "opencode": "opencode",
    "goose": "goose",
    "amp": "amp",
}


def configured_agents(cfg: dict | None = None) -> dict:
    """The defaults, with anything in the config layered on top.

    Merging rather than replacing means installing workmap is enough to get
    the agents you already have offered to you. To take one off the list,
    set it to "" or null. Otherwise there would be no way to say no.
    """
    cfg = load_config() if cfg is None else cfg
    agents = dict(AGENT_DEFAULTS)
    agents.update(cfg.get("agents") or {})
    return agents


def available_agents(cfg: dict | None = None) -> dict:
    """Configured agents whose command exists on this machine."""
    out = {}
    for key, command in configured_agents(cfg).items():
        words = (command or "").split()
        if words and shutil.which(words[0]):
            out[key] = command
    return out


def default_agent(cfg: dict | None = None) -> str:
    cfg = load_config() if cfg is None else cfg
    chosen = cfg.get("default_agent")
    available = available_agents(cfg)
    if chosen in available or chosen == "none":
        return chosen
    return next(iter(available), "none")


def set_default_agent(name: str) -> str:
    cfg = load_config()
    cfg["default_agent"] = name
    save_config(cfg)
    return name


def remembered_profile(name: str, cfg: dict, available: set) -> str:
    """profile_for(), but remember the answer, and only pick a real colour.

    Only for paths where the user has expressed intent about this project:
    painting it, organizing it, choosing its colour. Writing is the point
    here, so unlike profile_for() this one is not safe to call from a scan.

    `available` is passed in rather than looked up. Which colours exist is a
    question for the terminal driver, and this module sits above the driver:
    it used to import terminal to ask, which put the settings file underneath
    the thing that reads it and made the layer order in the README false.
    """
    profiles = cfg.setdefault("profiles", {})
    if name in profiles:
        return profiles[name]
    pick = default_profile(name)
    if pick not in available:
        pick = "Basic" if "Basic" in available else (next(iter(available), "Basic"))
    profiles[name] = pick
    save_config(cfg)
    return pick
