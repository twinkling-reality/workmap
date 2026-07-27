#!/usr/bin/env python3
"""Build a believable desk to record, out of projects nobody owns.

The README needs a picture of a busy machine, and the author's own machine is
the wrong one to photograph: the project names are private repositories and
every path has a real username in it. It also demos badly, because a real
roots directory has a project called "1321" and another called "Music" in it,
and a reader learns the wrong thing about what a project is.

So this stages a desk instead. What it is *not* is a mock: the dev servers are
real processes with real memory, running in real Terminal windows, and workmap
scans them the same way it scans anything. Only the names are invented. That
is the same rule `workmap demo` follows.

    python3 tools/stage_desk.py up      # build it, print what to export
    python3 tools/stage_desk.py down    # close the windows, quit the processes

`down` only ever touches what `up` started. It records the window ids and pids
it created and refuses to close anything it does not recognise, because a
script that guesses which of your windows are disposable is a script that will
one day be wrong about it.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(tempfile.gettempdir()) / "workmap-staged-desk"
LEDGER = ROOT / ".staged.json"

# Projects that read like projects, and are obviously not anyone's.
PROJECTS = ("acme-api", "acme-web", "marketing-site", "docs-site", "sandbox")

# Each entry becomes a real process under a project. `tool` decides how workmap
# classifies it: the name of the script is what the classifier reads.
#   window   -> opened in a Terminal window, so it is a live session
#   leftover -> started detached, so nothing owns it and `k` offers to quit it
DESK = [
    ("acme-api",       "vite",   "window"),
    ("acme-api",       "esbuild", "leftover"),
    ("acme-web",       "astro",  "window"),
    ("marketing-site", "astro",  "leftover"),
    ("marketing-site", "vite",   "leftover"),
    ("docs-site",      "next",   "leftover"),
]

# A "dev server" that holds a plausible amount of memory and then waits. Real
# work, just not useful work: the leftover floor is 4 MB and the point is to
# sit above it the way a genuine idle server does.
SERVER = """\
import sys, time
ballast = bytearray({mb} * 1024 * 1024)
for i in range(0, len(ballast), 4096):
    ballast[i] = 1
sys.stderr.write("staged {name} holding {mb}MB\\n")
sys.stderr.flush()
time.sleep(36000)
"""

FOOTPRINT = {"vite": 120, "astro": 90, "esbuild": 30, "next": 150}


def osascript(script: str) -> str:
    out = subprocess.run(["osascript"], input=script, text=True,
                         capture_output=True, timeout=30)
    if out.returncode:
        print(f"  osascript: {out.stderr.strip()[:120]}", file=sys.stderr)
    return out.stdout.strip()


def make_projects() -> None:
    """A tree that looks like the real thing to the classifier.

    workmap names a process from the executable, or from the script an
    interpreter was handed. `node_modules/.bin/vite` is what makes a process
    "vite" rather than "python", so the layout has to be the real layout.
    """
    for project in PROJECTS:
        (ROOT / project / "node_modules" / ".bin").mkdir(parents=True, exist_ok=True)
        (ROOT / project / ".git").mkdir(exist_ok=True)
    for project, tool, _ in DESK:
        script = ROOT / project / "node_modules" / ".bin" / tool
        script.write_text(
            "#!/usr/bin/env python3\n"
            + SERVER.format(mb=FOOTPRINT.get(tool, 60), name=tool)
        )
        script.chmod(0o755)


def start_leftover(project: str, tool: str) -> int:
    """Detached, in its own session: nothing owns it, which is the definition."""
    script = ROOT / project / "node_modules" / ".bin" / tool
    proc = subprocess.Popen(
        [sys.executable, str(script)], cwd=str(ROOT / project),
        start_new_session=True, stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    return proc.pid


def open_window(project: str, tool: str) -> int:
    """A Terminal window sitting in the project, running the server."""
    script = ROOT / project / "node_modules" / ".bin" / tool
    command = f"cd {ROOT / project} && exec {sys.executable} {script}"
    wid = osascript(f'''
tell application "Terminal"
  do script "{command}"
  delay 0.4
  return id of front window
end tell
''')
    return int(wid) if wid.isdigit() else 0


def up() -> int:
    if LEDGER.exists():
        print("A staged desk is already up. Run `down` first.", file=sys.stderr)
        return 1
    ROOT.mkdir(parents=True, exist_ok=True)
    make_projects()

    made: dict = {"windows": [], "pids": [], "started": time.time()}
    for project, tool, kind in DESK:
        if kind == "window":
            wid = open_window(project, tool)
            if wid:
                made["windows"].append(wid)
                print(f"  window   {project:<16} {tool:<8} id={wid}")
            time.sleep(0.5)
        else:
            pid = start_leftover(project, tool)
            made["pids"].append(pid)
            print(f"  leftover {project:<16} {tool:<8} pid={pid}")
    LEDGER.write_text(json.dumps(made, indent=2))

    print()
    print("  Staged. The processes are real; only the names are invented.")
    print()
    print(f"    export WORKMAP_ROOTS={ROOT}")
    print(f"    export WORKMAP_STATE_DIR={ROOT}/.state")
    print("    workmap")
    print()
    print("  Tear it down with:  python3 tools/stage_desk.py down")
    return 0


def staged_pids() -> list[int]:
    """Every live process *running* out of the staged tree.

    By path, because the windows run servers this script never got a pid for.
    But by the path it is executing, not by the path appearing anywhere in its
    command line: `str(ROOT) in cmd` is membership of a substring in an
    arbitrary argument, which is the mistake this repository has now shipped
    three times, and here it decides what gets SIGTERMed. Anything holding the
    staged root in a `--config`, a log path or an editor argument was ours to
    kill by that rule, including the editor you are reading this in.

    So: the executable, or the one argument an interpreter runs. Same
    discipline as workmap.model, and workmap is right here to ask.
    """
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from workmap.model import executable_of, _script_words, _program_name
    from workmap.model import INTERPRETERS

    root = str(ROOT)
    out = subprocess.run(["ps", "-axo", "pid=,command="],
                         capture_output=True, text=True).stdout
    found = []
    for line in out.splitlines():
        pid, _, cmd = line.strip().partition(" ")
        if not pid.isdigit() or not cmd:
            continue
        runs_here = executable_of(cmd).startswith(root)
        tokens = cmd.split()
        if not runs_here and tokens and _program_name(tokens[0]) in INTERPRETERS:
            script = " ".join(_script_words(tokens[1:]))
            runs_here = script.startswith(root)
        if runs_here:
            found.append(int(pid))
    return found


def down() -> int:
    if not LEDGER.exists():
        print("Nothing staged (no ledger). Nothing to tear down.", file=sys.stderr)
        return 1
    made = json.loads(LEDGER.read_text())

    # Windows first, while their shells are still alive. Terminal will not
    # close a window whose foreground process has already exited: `close`
    # returns without error and does nothing, and the window sits there
    # forever showing [Process completed]. Killing the servers first therefore
    # strands every window this script opened, which is exactly what it did
    # the first time. Learned the expensive way, on a desk with real work on
    # it. Windows go down while there is still something in them to close.
    ids = made.get("windows", [])
    if ids:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from workmap import terminal
        closed = terminal.close_windows(ids)
        print(f"  closed {closed} of {len(ids)} window(s)")
        if closed < len(ids):
            # Terminal asks before ending anything still running in a tab.
            print("  Terminal is asking whether to terminate what's running")
            print("  in the rest. Answer it, then re-run `down`.")
            return 1

    for pid in sorted(set(made.get("pids", [])) | set(staged_pids())):
        try:
            os.kill(pid, signal.SIGTERM)
            print(f"  quit  pid={pid}")
        except ProcessLookupError:
            print(f"  gone  pid={pid}")
        except PermissionError:
            # Not ours any more, so the pid was recycled. Leave it: a teardown
            # script has no business being less careful than the tool it is
            # staging, which re-checks start times for exactly this reason.
            print(f"  SKIP  pid={pid} is not ours any more")

    LEDGER.unlink()
    print(f"\n  Down. The project tree is still at {ROOT} if you want it;")
    print("  delete it whenever.")
    return 0


def main(argv: list[str]) -> int:
    action = argv[0] if argv else ""
    if action == "up":
        return up()
    if action == "down":
        return down()
    print(__doc__)
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
