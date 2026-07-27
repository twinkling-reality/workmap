# workmap

A desk map for the Terminal windows you already have.

Six projects open, twenty tabs, three agents still running somewhere, and macOS
telling you it's out of application memory. `workmap` groups your live
Terminal.app windows by project, tells you what each project is costing you in
RAM, and gives you one key to quit the leftovers.

It does **not** own your sessions. No tmux, no wrapper, no new way to open a
terminal — it reads the windows you already have and gets out of the way.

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

A **leftover** is a process with no Terminal window left to close — the dev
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
`~/.local/share/workmap` and links `~/.local/bin/workmap` — no dependencies to
resolve, and nothing that points back at the checkout, so you can move or
delete the source afterwards.

Runs on the Python that ships with macOS (3.9) — no interpreter to install
first. macOS and Terminal.app specifically; the first run asks for Automation
permission, and if you decline, workmap says so rather than pretending your
desk is empty.

## Use

```
workmap                 interactive desk map
workmap list            one-shot text snapshot
workmap kill [proj]     quit leftover background processes
workmap kill -n [proj]  show what `kill` would quit, without signalling
workmap log [n]         what workmap has signalled, and what happened
workmap titles          rename every tab to "project · what"
workmap organize        lay a project out on screen
```

Every signal workmap sends is written to `~/.local/state/workmap/kills.jsonl`
first, then the outcome for each pid — so a kill that surprises you can be
read back afterwards. `workmap kill -n` runs every safety check and reports
what it would do without sending anything.

## Configure

A project is the first directory *under* a root, so a root must be the
directory that **contains** your projects. If your work lives in
`~/dev/Company/api` and `~/dev/Company/web`, the root is `~/dev/Company` —
pointing at `~/dev` would name every project "Company".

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

`s` (stop servers) shells out to [`devstack`](https://github.com/athledev-labs),
which is optional. Without it, `s` still quits the leftovers and tells you the
server half didn't run.

## Hooking it into your shell

workmap reads the windows you already have; it does not open them. If you want
the colour and title applied as you move between projects, call it from
whatever you already use to `cd` — a shell function, a direnv hook, anything:

```sh
# in your ~/.zshrc
proj() {
  cd ~/dev/"$1" || return 1
  workmap paint "$1"          # apply that project's remembered colour
  workmap title "$1" shell    # set the tab title to "project · shell"
}
```

Both are deliberately cheap: they touch the front tab only, with no desk scan,
so they are safe to run on every directory change.

## How it's put together

Each layer imports only from the ones above it:

| module | responsibility |
| --- | --- |
| `themes.py` | profile names and how each is drawn |
| `config.py` | settings file, colour assignment |
| `model.py` | dataclasses and the pure classification rules |
| `procs.py` | `ps` / `lsof` / `vm_stat` / signals |
| `terminal.py` | **the only AppleScript in the codebase** |
| `scan.py` | build the map |
| `layout.py` | screen geometry for `organize` |
| `actions.py` | everything that changes the world |
| `tui/` | `text` (width model) → `widgets` (panels) → `app` (state) |

Two rules earn their keep:

**Scan once.** Building the map costs about a second, almost all of it
AppleScript. Every action takes an optional `projects=` scan rather than
fetching its own, so a keypress never pays for two.

**Kill what you were shown.** `kill_sessions()` takes the exact sessions behind
the confirmation prompt. Re-scanning at that moment would mean confirming one
set of processes and killing another.

## Tests

```sh
python3 -m unittest discover -s tests -t tests
```

48 tests, about a second, no Terminal and no real processes — every OS call is
stubbed. They cover the kill path (who gets signalled), the display-width model
(CJK and emoji in tab titles skew any `len()`-based layout), and a whole-screen
render at six terminal sizes in seven states.

## Licence

MIT
