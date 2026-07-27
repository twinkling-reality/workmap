# workmap

A desk map for the Terminal windows you already have.

Six projects open, twenty tabs, three agents still running somewhere, and macOS
telling you it's out of application memory. `workmap` groups your live
Terminal.app windows by project, tells you what each project is costing you in
RAM, and gives you one key to quit the leftovers.

It does **not** own your sessions. No tmux, no wrapper, no new way to open a
terminal. It reads the windows you already have and gets out of the way.

```
╭─ workmap ──────────────── 2.1G tracked   free 81M   swap 6.7G ─╮
│  PROJECT        THEME                                      RAM │
│ ▏other          Clear Dark                                1.2G │
│ ▏ ├─ Refactor terminal UI and overview polling            428M │
│ ▏ ├─ Polish workmap TUI layout and command hierarchy      321M │
│ ▏ └─ +2 more · x to show                                       │
│                                                                │
│ ▊orchescope     Red Sands                                 101M │
│ ▊ └─ Audit Orchescope against seorak monorepo             101M │
│                                                                │
│ ▏unsorted       Basic                                     354M │
│ ▏ ├─ codex · leftover                                     179M │
│ ▏ └─ codex · leftover                                      62M │
╰────────────────────────────────────────────────────────────────╯

╭─ Always ─────────────────╮ ╭─ For orchescope ──────────────────╮
│  t   rename all tabs     │ │  f   bring to front               │
│  O   organize all        │ │  o   organize windows             │
│  r   refresh             │ │  c   change theme                 │
│  Esc clear selection     │ │  x   expand sessions              │
│  q   quit workmap        │ │  k   quit leftovers               │
│                          │ │  s   stop servers + leftovers     │
│                          │ │  w   close windows                │
╰──────────────────────────╯ ╰───────────────────────────────────╯
```

A **leftover** is a process with no Terminal window left to close: the dev
server or agent that outlived its tab. Those are what quietly eat your RAM, and
`k` is what quits them.

## Install

Pure standard library, so there is nothing to resolve and nothing to compile:

```sh
uv tool install git+https://github.com/athledev-labs/workmap
# or: pipx install git+https://github.com/athledev-labs/workmap
```

From a checkout, `uv tool install .` does the same. With neither tool
installed, `./install.sh` puts it in a private virtualenv under
`~/.local/share/workmap` and links `~/.local/bin/workmap`. Nothing points back
at the checkout, so you can move or delete the source afterwards.

Then:

```sh
workmap setup
```

It asks where your projects live, shows which agents you actually have
installed, and offers to add the one line your shell needs for `work` to
exist. Nothing is written without asking, and it is safe to re-run.

To see that first run again once you're set up, or before committing to
anything, `workmap demo` builds a complete fake machine in a temp directory
and runs the real setup inside it. Your own config, state and shell files are
untouched, and nothing is stubbed, so what you see is the actual first run.
`--keep` leaves the sandbox behind to poke at.

Runs on the Python that ships with macOS (3.9), so there is no interpreter to
install first. macOS and Terminal.app specifically; the first run asks for
Automation permission, and if you decline, workmap says so rather than
pretending your desk is empty.

## Use

```
workmap                 interactive desk map
workmap list            the same thing as text
workmap kill [proj]     quit leftover background processes
workmap kill -n [proj]  name what `kill` would signal, without signalling
workmap log [n]         what workmap has signalled, and what happened
workmap titles          rename every tab to "project · what"
workmap organize [proj] lay a project out on screen
```

`workmap --help` lists the rest, with your own project names in the examples.

`workmap list` marks which lines are leftovers and ends with the two commands
that act on them:

```
  workmap                   4.7G tracked   82M free   9.7G swap

  PROJECT                                          RAM  THEME
  seorak                                          1.4G  Homebrew
    Redesign mobile bottom bar navigation                  864M
    npm dev:worker                               leftover  482M
    npm dev:web                                  leftover   83M

  2 projects open.
  13 leftovers holding 2.1G, with no window left to close.
  See what quitting them would signal:  workmap kill -n
  Quit them:                            workmap kill
```

Every signal workmap sends is written to `~/.local/state/workmap/kills.jsonl`
first, then the outcome for each pid, so a kill that surprises you can be read
back afterwards. `workmap kill -n` runs every safety check and prints the
command line of each process it would signal, without sending anything.

## Configure

A project is the first directory *under* a root, so a root must be the
directory that **contains** your projects. If your work lives in
`~/dev/Company/api` and `~/dev/Company/web`, the root is `~/dev/Company`.
Pointing at `~/dev` would name every project "Company".

workmap guesses on first run (`~/dev`, `~/code`, `~/src`, `~/projects`,
`~/work`, `~/Developer`). Set it properly in
`~/.config/workmap/projects.json`:

```json
{
  "roots": ["~/dev/Company", "~/oss"],
  "profiles": { "api": "Ocean", "web": "Grass" }
}
```

`WORKMAP_ROOTS="$HOME/dev/Company:$HOME/oss"` overrides the file if you'd
rather use the environment.

`profiles` maps each project to a Terminal colour profile, so a project's
windows are recognisable at a glance. `c` changes it; anything you haven't
picked a colour for gets one derived from its name, the same one every time.

A directory whose name contains a control character is left off the list. The
project list is one name per line and `work` picks from it by number, so a
newline in a name would be two entries and neither would be a directory.
Quotes, backticks, `$(...)` and spaces are all fine.

`s` (stop servers) shells out to `devstack`, a separate per-project stack
manager that is **not published**: if you have no command by that name, and
you almost certainly don't, `s` still quits the leftovers and tells you the
server half didn't run. Nothing else depends on it.

## `work`: starting a session

The map is half of it. The other half is getting *into* a project: pick one,
land in its directory, colour and title the tab, and launch whatever agent you
work with. That's `work`.

```sh
work                 # pick a project, then an agent
work seorak          # that project, ask which agent
work seorak claude   # that project, that agent, no questions
work seorak "npm test"   # anything unrecognised is run literally
```

Changing directory is something only your own shell can do to itself, so
`work` is a shell function that workmap prints and your shell evaluates. It is
the same arrangement `zoxide init` and `direnv hook` use:

```sh
# ~/.zshrc  (or ~/.bashrc with: bash)
eval "$(workmap shell-init zsh)"
```

Already have something called `work`? Give it another name:

```sh
eval "$(workmap shell-init zsh --name proj)"
```

Which agents it offers comes from what you actually have installed.
`workmap agent` shows the list and the current default, `workmap agent codex`
changes it. Set `"agents"` in the config file to change a launch command, or
to `""` to take one off the list:

```json
{
  "agents": { "claude": "claude --dangerously-skip-permissions", "cursor": "" },
  "default_agent": "claude"
}
```

The pieces are ordinary commands, so you can build your own flow instead:

| | |
|---|---|
| `workmap projects` | every project directory under your roots |
| `workmap path <p>` | where a project lives |
| `workmap paint <p>` | apply that project's colour to the front tab |
| `workmap title <p> <what>` | set the front tab to "project · what" |

`paint` and `title` touch the front tab only, with no desk scan, so they are
cheap enough to run on every directory change.

If a `devstack` command exists on your PATH, `work` also brings the project's
servers up. If it doesn't, that step is skipped silently.

## How it's put together

Each layer imports only from the ones above it:

| module | responsibility |
| --- | --- |
| `themes.py` | profile names and how each is drawn |
| `config.py` | settings file, colour assignment |
| `model.py` | dataclasses and the classification rules |
| `procs.py` | `ps` / `lsof` / `vm_stat` / signals |
| `terminal.py` | **the only AppleScript in the codebase** |
| `scan.py` | build the map |
| `layout.py` | screen geometry for `organize` |
| `actions.py` | everything that changes the world |
| `tui/` | `text` (width model) → `widgets` (panels) → `app` (state) |

That order is checked rather than just described: `test_scan.Layering` parses
every module's imports against it. `cli.py`, `setup.py`, `demo.py`, `shell.py`
and `audit.py` are entry points and leaves that sit outside the stack.

Three rules earn their keep:

**Scan once.** Building the map costs about a second, most of it AppleScript
and one `top` sample overlapped on a thread. Every action takes an optional
`projects=` scan rather than fetching its own, so a keypress never pays twice.

**Kill what you were shown.** `kill_sessions()` takes the exact sessions behind
the confirmation prompt. Re-scanning at that moment would mean confirming one
set of processes and killing another. The prompt names those processes, because
a count and a size are not something anyone can check.

**Ask the emulator per window, not per tab.** Every AppleScript property access
is an Apple Event onto Terminal's main thread, at roughly 5ms each. Reading
`tty of every tab` in one go is what keeps a scan proportional to windows
rather than tabs: asking tab by tab measured 0.57s at 9 tabs and 3.7s at 49,
on the way to a timeout.

## Tests

```sh
python3 -m unittest discover -s tests -t tests
```

322 tests, about six seconds, no Terminal and no real processes: every OS call
is stubbed. They cover the kill path (who gets signalled, and who is spared),
the AppleScript the driver builds by hand (a name has to stay data and never
become code), the display-width model (CJK and emoji in tab titles skew any
`len()`-based layout), a whole-screen render at six terminal sizes in seven
states, and the wording of everything the tool says.

Two are skipped by default. They put a real AppleScript injection payload
through `osascript` to check both that it no longer executes and that it still
would have against the escaping this replaced:

```sh
WORKMAP_LIVE_APPLESCRIPT=1 python3 -m unittest discover -s tests -t tests
```

## Known limits

- `node .../bin/daemon.mjs` style processes are not classified. Naming them
  from their path is what once had workmap SIGKILLing ChatGPT.app's renderer
  processes in a loop, so it is left alone. The cost is a missed leftover; the
  alternative cost was force-quitting a running app.
- A process whose executable sits inside a `.app` bundle is taken to be part
  of a running application and never swept, unless it is an interpreter (every
  macOS Python is inside a `Python.app`). Helpers a real application launched
  are protected by their ancestry rather than by that rule, which is what
  makes the exception safe, but the rule itself is still a guess about what a
  path means.
- One terminal driver exists (Terminal.app via AppleScript). The contract a
  second one would have to meet is written at the top of `terminal.py`, but
  none has been written.
- Of the eight agents offered, only claude, codex and cursor-agent have been
  confirmed to exist under those names. `shutil.which` gates all of them, so
  a wrong name costs nothing, but it is still a wrong name.
- The behaviour is verified on one machine: about 1000 live processes and up
  to 49 Terminal tabs, one roots setting, one user. CI runs the suite and the
  install on a clean macOS runner with none of these agents present, which
  catches tests that quietly depend on the author's laptop but says nothing
  about a different desk.

## Licence

MIT
