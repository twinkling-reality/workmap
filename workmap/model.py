"""Data shapes and the classification rules.

Nothing here runs a program or signals one, which is the property that
matters: the rules that decide what a process *is* are the rules that decide
what gets killed, and they are worth being able to test without a machine
underneath them. Every classification function is a total function of its
arguments.

The exception is honest rather than hidden. project_from_path() asks the
filesystem to resolve a path and reads the configured roots, because deciding
which project a directory belongs to is a question about a real disk. It is
the one function here that a test has to set up rather than just call."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .config import ROOTS, SESSION_VISIBLE
from .themes import PROFILE_SWATCHES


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
    # What each pid was running when the scan saw it. For the audit log and
    # the confirmation prompt: this is description, not identity.
    cmds: dict[int, str] = field(default_factory=dict)
    # When each pid started. This *is* identity. A scan can sit on screen for
    # hours before someone presses `k`, and macOS recycles pids, so it is
    # rechecked at kill time. See procs.still_the_same().
    starts: dict[int, str] = field(default_factory=dict)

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


def tty_short(tty: str) -> str:
    return tty.replace("/dev/", "") if tty else ""


_resolved_roots: dict = {}


def _resolve(root: Path) -> Path:
    """A root's real path, resolved once rather than once per lookup.

    project_from_path() runs for every Terminal tab and every leftover
    candidate, and it resolved every configured root each time. With forty
    roots configured that measured 1.3ms a call, which is a syscall storm to
    answer a question whose answer cannot change during a scan. Keyed on the
    root itself so patching ROOTS in a test still works.
    """
    hit = _resolved_roots.get(root)
    if hit is None:
        try:
            hit = root.resolve()
        except OSError:
            hit = root
        _resolved_roots[root] = hit
    return hit


def roots_most_specific_first() -> list[Path]:
    """The configured roots, innermost first.

    With both ~/dev and ~/dev/Company set, which one claimed a project used to
    depend on which was listed first: a server in ~/dev/Company/api was "api"
    one way round and "Company" the other, and nothing on screen said which
    had happened, so `workmap kill api` did nothing on half of the two
    orderings. The more specific root is the one that was meant either way.
    """
    return sorted(ROOTS, key=lambda r: len(str(_resolve(r))), reverse=True)


def project_from_path(path: Path | None) -> tuple[str, Path | None]:
    if path is None:
        return "other", None
    try:
        resolved = path.resolve()
    except Exception:
        resolved = path
    for root in roots_most_specific_first():
        root_r = _resolve(root)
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
    # Resolved on both sides. Everything above this point compares resolved
    # paths, and this one line compared a resolved path against a raw
    # Path.home(), so on any machine whose home directory is reached through a
    # symlink the "home" bucket simply never matched and every directory
    # beside it became a project named after itself. Not visible on a stock
    # /Users/name; visible immediately anywhere else, which is the whole
    # category of bug this file cannot check by running here.
    home = _resolve(Path.home())
    if resolved == home or resolved.parent == home:
        return "home", home
    return resolved.name, resolved


def executable_of(cmd: str) -> str:
    """Best-effort executable path: everything before the first flag.

    Split on " -" rather than whitespace, macOS executable paths are full of
    spaces ("Codex (Renderer)"), so splitting on space would truncate them.
    """
    return cmd.split(" -", 1)[0].strip()

def _executable_names(cmd: str) -> tuple:
    """The names this command's executable could be going by.

    There are two readings of where the executable ends and neither is right
    on its own, because `ps` does not quote:

        /Users/ada smith/bin/tmux -L work    the path runs past the first word
        tmux new-session -d                  the span runs past the executable

    executable_of() takes everything before the first flag, which is right for
    the first and wrong for the second; the first word is right for the second
    and wrong for the first. Telling them apart means asking the disk, and
    these are the rules that are meant not to. So a rule that decides "leave
    it alone" reads both, where being wrong costs a missed orphan, and a rule
    that decides "this is a target" reads neither and goes through _subject().
    """
    tokens = cmd.split()
    if not tokens:
        return ()
    first = _program_name(tokens[0])
    span = _program_name(executable_of(cmd))
    return (first,) if first == span else (first, span)


def is_gui_app(cmd: str) -> bool:
    """Is this a piece of a running macOS application?

    A GUI application's helper processes are never terminal leftovers. They
    have a live parent that respawns them the instant they die, so "quitting"
    them is useless *and* harmful: it force-quits pieces of a running app.

    Checking only the executable matters: ChatGPT.app's renderer carries
    `--user-data-dir=.../Application Support/Codex --standard-schemes=...`,
    whose literal `codex --` fragment matched the agent patterns below and got
    six of its processes SIGKILLed on a loop.

    An interpreter is the exception, because a `.app` around one is packaging
    rather than an application. Every Python on macOS lives in
    `Python.framework/.../Python.app/Contents/MacOS/Python`, including the one
    at /usr/bin/python3, so treating that as an app made every Python dev
    server invisible to the sweep. The tool was blind to a whole language's
    worth of exactly what it exists to find.

    That narrowing is safe because it is not what protects an app's helpers.
    scan.build_projects() walks a candidate's ancestry looking for an owner,
    and an interpreter a real application launched still has that application
    above it. Checked against the live process table: of ~1050 processes only
    five change answer here, and the two that are genuinely ChatGPT.app's
    (`Contents/Resources/cua_node/bin/node`) stay owned through their parent.
    """
    if ".app/Contents/" not in executable_of(cmd):
        return False
    tokens = cmd.split()
    program = _program_name(tokens[0]) if tokens else ""
    return program not in INTERPRETERS


def multiplexer_name(cmd: str) -> str:
    """Which terminal multiplexer this is, or "" if it is not one.

    A tmux or screen pane is a session somebody is sitting in, exactly like a
    tab, and the emulator cannot see it. Both of them daemonise their server
    to pid 1 and give each pane a pty of their own, so a pane is neither on a
    tty the driver reports nor descended from the emulator: the two things
    that make a process somebody's both miss at once, and the sweep offers
    live work for killing. Verified: a `vite` started in a pane under a
    configured root was listed as an orphan and `workmap kill -n` named it,
    while the pane was on screen and attached.

    Read from the executable, like every other rule here that reads a command
    line, so `screencapture` is not `screen`. Both spellings of it: see
    _executable_names. Reading only executable_of() meant `tmux new-session
    -d`, which is how a server is usually started, was not a multiplexer at
    all, because the subcommand carries no leading dash and so was swallowed
    into the executable. Every pane under such a server was offered for
    killing. This one decides "leave it alone", where being wrong the other
    way costs a missed orphan.
    """
    for name in _executable_names(cmd):
        if name in MULTIPLEXERS:
            return name
    return ""


def is_multiplexer(cmd: str) -> bool:
    return bool(multiplexer_name(cmd))


MULTIPLEXERS = frozenset({
    "tmux", "screen", "zellij", "dtach", "abduco", "byobu",
})

# A shell's arguments are an opaque program, not a command line we can read.
# `/bin/zsh -c source ~/.claude/shell-snapshots/snapshot-zsh-….sh && …` is a
# shell, not an agent. Matching "claude" anywhere in that string is how a
# plain shell got classified as a running claude session.
SHELLS = frozenset({"sh", "bash", "zsh", "dash", "ksh", "csh", "tcsh", "fish"})

# Programs that run *another* program named by their first non-flag argument.
INTERPRETERS = frozenset({
    "node", "nodejs", "bun", "deno", "python", "python2", "python3", "ruby",
    "perl", "php", "env",
})

# Package runners: `npm run dev`, `npx vite`, `pnpm exec astro`.
RUNNERS = frozenset({"npm", "npx", "pnpm", "yarn", "bun", "deno"})
RUNNER_VERBS = frozenset({"run", "exec", "x", "run-script", "task"})

AGENTS = {"claude": "claude", "codex": "codex", "cursor-agent": "cursor-agent"}
DEV_TOOLS = {
    "vite": "vite",
    "esbuild": "esbuild",
    "astro": "astro",
    "next": "node-dev",
    "next-server": "node-dev",
    "webpack": "node-dev",
    "webpack-dev-server": "node-dev",
    "rollup": "node-dev",
    "parcel": "node-dev",
    "nodemon": "node-dev",
    "wrangler": "node-dev",
}

# Never a target, however it was invoked. Matched loosely on purpose, see
# _is_self() for why this one rule gets to look at the whole command line.
SELF = frozenset({"workmap", "devstack"})

_SCRIPT_EXT = (".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".py", ".rb")


def _program_name(token: str) -> str:
    """The name a path or bare word refers to, minus decoration.

    `/opt/homebrew/bin/node` → node, `-zsh` → zsh, `./bin/vite.js` → vite,
    `…/node_modules/.bin/astro` → astro.
    """
    name = token.rsplit("/", 1)[-1].lstrip("-")
    for ext in _SCRIPT_EXT:
        if name.endswith(ext):
            name = name[: -len(ext)]
            break
    return name.lower()


def _package_of(token: str) -> str:
    """The npm package a script path belongs to, if it names one.

    `…/node_modules/wrangler/wrangler-dist/cli.js` is wrangler, not "cli".
    The last `node_modules/` wins: it is the innermost package that owns
    the file.
    """
    marker = "/node_modules/"
    idx = token.rfind(marker)
    if idx < 0:
        return ""
    rest = token[idx + len(marker):].split("/")
    if not rest or not rest[0]:
        return ""
    if rest[0] == ".bin":
        return rest[1].lower() if len(rest) > 1 else ""
    return rest[0].lower()


def _names_self(token: str) -> bool:
    """Does this argv token *name* workmap, rather than merely pass through it?

    The name a token refers to is its last path segment. `python3 -m
    workmap.cli` names the module, so the dotted head counts too.
    """
    name = _program_name(token)
    return name in SELF or name.split(".", 1)[0] in SELF


def _is_self(cmd: str) -> bool:
    """Is this workmap (or the devstack it drives) in any form?

    Deliberately the one rule that scans every token rather than only the
    executable: this decides "leave it alone", so a false positive costs a
    missed orphan and a false negative costs the tool killing its own process
    tree. `npx workmap` has to match, and it is not the executable.

    What it reads of each token is the name that token refers to, not every
    directory the token passes through. Those are different questions, and
    reading the second one is the third outing of the mistake that once had
    ChatGPT.app classified as codex: `workmap` is itself a project directory
    here, so a dev server started in it carried our name in its path and was
    treated as us. Its whole Terminal window dropped off the desk, and it
    could never be swept.
    """
    return any(_names_self(token) for token in cmd.split())


def is_self_process(cmd: str) -> bool:
    """Is this process workmap itself?

    Narrower than _is_self(), and the difference is the point. _is_self()
    answers "never make this a target", where being wrong costs one missed
    orphan, so it reads every token. This answers "this is the desk window,
    leave it off the map", where being wrong costs a live Terminal window
    disappearing along with the memory it is holding, so it reads only the
    argv positions any rule here is allowed to read: the executable, and the
    one argument an interpreter or a package runner is running.

    `npm run dev --prefix ~/dev/workmap` names us in an argument and is not
    us.
    """
    program, runs = _subject(cmd)
    if any(_names_self(name) for name in (program, runs) if name):
        return True
    # `python3 share/workmap/tui.py` runs a module of ours from a checkout.
    # The one directory that counts is the one holding the script, which is
    # the package it belongs to, and only for a Python file: a `.js` sitting
    # in a directory called workmap is somebody's project, not our package.
    if program in INTERPRETERS:
        script = _script_of(cmd.split()[1:])
        if script.endswith(".py"):
            parts = script.rsplit("/", 2)
            if len(parts) > 1 and _names_self(parts[-2]):
                return True
    return False


def _subject(cmd: str) -> tuple[str, str]:
    """(program, what that program was asked to run).

    Both are plain names taken from argv positions we can defend: the
    executable, and the first non-flag argument of an interpreter or package
    runner. Never a substring of an arbitrary argument.
    """
    tokens = cmd.split()
    if not tokens:
        return "", ""
    program = _program_name(tokens[0])
    args = tokens[1:]

    if program in RUNNERS:
        rest = _without_flag_values(args)
        if rest and rest[0].lower() in RUNNER_VERBS:
            rest = rest[1:]
        return program, (_program_name(rest[0]) if rest else "")

    if program in INTERPRETERS:
        span = _script_words(args)
        if not span:
            return program, ""
        # The shortest prefix that names an npm package wins. Taking the whole
        # span as one path made `node .../.bin/astro dev` a script called
        # "astro dev", which is not a name anything matches, so a dev server
        # invoked with a subcommand classified as nothing and was never swept.
        # The span still has to be allowed to be long, because a path can
        # contain spaces and ps does not quote: reading only the first word of
        # "/Users/ada smith/dev/app/node_modules/.bin/vite" finds "ada".
        for n in range(1, len(span) + 1):
            package = _package_of(" ".join(span[:n]))
            if package:
                return program, package
        return program, _program_name(" ".join(span))

    return program, ""


def _without_flag_values(args: list[str]) -> list[str]:
    """Arguments with the flags, and the values they take, removed.

    Dropping only the tokens that start with a dash leaves the *value* of the
    ones that take one, and then reads it as the thing being run: `npm
    --prefix /opt/vite ci` was classified as a running vite, which is a rule
    that decides "this IS a target" reading a flag value. That is the mistake
    this file keeps finding, so a bare flag takes the word after it with it.
    A flag written with an `=` carries its own value and takes nothing.
    """
    out: list[str] = []
    skip = False
    for tok in args:
        if skip:
            skip = False
            continue
        if tok.startswith("-"):
            skip = "=" not in tok and tok != "--"
            continue
        out.append(tok)
    return out


# Interpreter flags whose value names *another* module, which is not the
# program being run. Everything else a `node` flag can be is either a boolean
# or a number, so reading the word after it as the script is only wrong for
# these. Kept as a list rather than as "the word after any flag", because
# `node --experimental-vm-modules app.js` is far commoner than any of them and
# that rule would read `app.js` as the flag's value.
_MODULE_FLAGS = frozenset({
    "-r", "--require", "--import", "--loader", "--experimental-loader",
})


def _script_words(args: list[str]) -> list[str]:
    """The words of the path an interpreter was asked to run.

    Runs to the next flag rather than the next word, because a path can
    contain spaces. Empty when it was given no script: `-c <code>` is an
    inline program, not something we can name.
    """
    skip = False
    for i, tok in enumerate(args):
        if skip:
            skip = False
            continue
        if tok.startswith("-"):
            if tok == "-c":
                return []
            skip = tok in _MODULE_FLAGS
            continue
        rest = args[i:]
        end = next((j for j, t in enumerate(rest) if t.startswith("-")),
                   len(rest))
        return rest[:end]
    return []


def _script_of(args: list[str]) -> str:
    """_script_words joined back into a path."""
    return " ".join(_script_words(args))


def classify_cmd(cmd: str) -> str | None:
    """What kind of work this process is, or None if it is not ours to track.

    Reads the executable and (for interpreters and package runners) the one
    argument naming what they run. It never searches the whole command line:
    arguments carry paths, cache directories and flag values that collide with
    every tool name worth matching. Two live examples this rule exists for:

      /bin/zsh -c source ~/.claude/shell-snapshots/…       → a shell, not claude
      …/Codex (Renderer) --user-data-dir=…/Codex --standard-schemes=…
                                                           → a GUI app, not codex
    """
    if is_gui_app(cmd):  # subsumes the old per-app Cursor exclusion
        return None
    if _is_self(cmd):
        return None

    program, runs = _subject(cmd)
    if not program or program in SHELLS:
        # A shell's argument is a program in another language. Whatever it
        # spawns shows up in the process table on its own and is classified
        # there, so there is nothing to lose by declining to guess here.
        return None

    for name in (program, runs):
        if name in AGENTS:
            return AGENTS[name]
    for name in (program, runs):
        if name in DEV_TOOLS:
            return DEV_TOOLS[name]

    if program in RUNNERS:
        return f"{program} {runs}" if runs else None
    return None


def path_in_cmd(cmd: str) -> Path | None:
    """The project directory named in a command line, if one is.

    Only a fallback, for a process whose working directory cannot be read.
    Where a process is running is a better answer than what is written in its
    arguments, and scan.build_projects() asks in that order.

    The name used to stop at the first space, so an orphan from
    `<root>/my project` was filed under a project called `my`: `workmap kill
    "my project"` reported all clear while `workmap kill my` signalled it.
    config.addressable() allows spaces and project_dirs() offers such
    directories, so a name has to be allowed to contain one. Which of `my` and
    `my project` was meant is a question about the disk, so it asks the disk,
    longest first, and answers None rather than guessing short.
    """
    for root in roots_most_specific_first():
        prefix = str(root) + "/"
        idx = cmd.find(prefix)
        if idx < 0:
            continue
        rest = cmd[idx + len(prefix):].split("/", 1)[0].split("\n", 1)[0]
        words = [w for w in rest.split(" ") if w]
        if not words:
            continue
        for n in range(len(words), 0, -1):
            name = " ".join(words[:n])
            try:
                if (root / name).is_dir():
                    return root / name
            except OSError:
                break
        # No directory answered, so there is nothing better than the first
        # word. That is what this always did; it is only a guess now, and it
        # is only reached when the disk cannot settle it.
        return root / words[0]
    return None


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
    # task-style title from the agent, keep it short
    if len(cleaned) > 42:
        return cleaned[:41] + "…"
    return cleaned


def plural(n: int, noun: str) -> str:
    """"1 leftover", "3 leftovers", "3 processes".

    Cheaper than writing "leftover(s)", which asks the reader to do the
    agreement in their head on every line it appears on, and which appeared on
    every confirmation prompt in the tool.
    """
    if n == 1:
        return f"{n} {noun}"
    ending = "es" if noun.endswith(("s", "x", "z", "ch", "sh")) else "s"
    return f"{n} {noun}{ending}"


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
