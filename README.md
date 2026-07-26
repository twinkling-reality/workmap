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

Pure standard library, so nothing to resolve:

```sh
uv tool install workmap        # or: pipx install workmap
```

From a checkout:

```sh
uv tool install .
```

macOS only, and Terminal.app specifically — the first run will ask for
Automation permission. If you decline, workmap tells you so rather than
pretending your desk is empty.

## Use

```
workmap              interactive desk map
workmap list         one-shot text snapshot
workmap kill [proj]  quit leftover background processes
workmap titles       rename every tab to "project · what"
workmap organize     lay a project out on screen
```

Projects are discovered from the working directory of each tab, relative to
your dev roots. Point it at yours:

```sh
export DEVSTACK_ROOTS="$HOME/dev:$HOME/work"
```

Each project remembers a Terminal colour profile, stored in
`~/.config/workmap/projects.json`, so a project's windows are recognisable at a
glance. `c` changes it.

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
