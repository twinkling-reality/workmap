# workmap

**Your Terminal windows, grouped by project, with the RAM each one is costing
you and one key to quit what's left over.**

<!-- GIF: docs/desk.gif -->
![the desk map](docs/desk.gif)

Six projects open, twenty tabs, three agents running somewhere, and macOS
saying it's out of application memory. `workmap` reads the Terminal windows you
already have and tells you where it all went.

A **leftover** is a process with no Terminal window left to close: the dev
server or agent that outlived its tab. Those are what eat the RAM. `k` quits
them.

> **macOS and Terminal.app only.** Not iTerm2, Ghostty, Warp or tmux. If you
> run it elsewhere it says so rather than showing you an empty desk. The first
> run asks for Automation permission.

## Install

```sh
uv tool install git+https://github.com/athledev-labs/workmap
# or: pipx install git+https://github.com/athledev-labs/workmap
# or, with neither: ./install.sh
```

Pure standard library, so nothing to resolve and nothing to compile. Then:

```sh
workmap setup
```

It asks where your projects are, shows which coding agents you actually have
installed, and offers to add one line to your shell. Nothing is written without
asking, and it is safe to re-run.

Want to see that first run before committing to anything? `workmap demo` builds
a fake machine in a temp directory and runs the real setup inside it. Your own
config and shell files are untouched.

## Use

```sh
workmap                 # the interactive map
workmap list            # the same thing as text
workmap kill -n         # name what quitting the leftovers would signal
workmap kill            # quit them
workmap log             # everything workmap has ever signalled
```

`workmap --help` has the rest, with your own project names in the examples.

Every signal is written to `~/.local/state/workmap/kills.jsonl` before it is
sent and the outcome after, so a kill that surprises you can be read back.
`kill -n` runs every safety check and prints the command line of each process
it would signal, without sending anything.

## `work`: starting a session

The other half is getting *into* a project: pick one, land in its directory,
colour and title the tab, launch your agent.

<!-- GIF: docs/work.gif -->
![starting a session](docs/work.gif)

```sh
work                     # pick a project, then an agent
work acme-api            # that project, ask which agent
work acme-api claude     # no questions
work acme-api "npm test" # anything unrecognised is run literally
```

Only your own shell can change its own directory, so `work` is a shell function
workmap prints and your shell evaluates, the same arrangement `zoxide init` and
`direnv hook` use. `workmap setup` offers to add this for you:

```sh
eval "$(workmap shell-init zsh)"    # ~/.zshrc, or bash in ~/.bashrc
```

Already have a `work` command? `--name proj` renames it.

## Configure

**A project is the first directory _under_ a root**, so a root is the directory
that *contains* your projects. If your work is in `~/dev/Company/api` and
`~/dev/Company/web`, the root is `~/dev/Company`. Pointing at `~/dev` would
name every project "Company". This is the one setting worth getting right.

`workmap setup` guesses and asks. To edit it directly,
`~/.config/workmap/projects.json`:

```json
{
  "roots": ["~/dev/Company", "~/oss"],
  "profiles": { "api": "Ocean", "web": "Grass" },
  "agents": { "claude": "claude --dangerously-skip-permissions" },
  "default_agent": "claude"
}
```

`profiles` gives a project a Terminal colour so its windows are recognisable at
a glance; `c` in the map changes it, and anything you haven't picked gets a
colour derived from its name. Set an agent to `""` to take it off the list.
`WORKMAP_ROOTS="$HOME/dev/Company:$HOME/oss"` overrides the file.

## Known limits

- Terminal.app only. A second driver reimplements one file and the contract is
  written down, but none has been written, so that seam is untested.
- Some background processes are not classified, `node .../bin/daemon.mjs` among
  them. Naming them from their path is what once had workmap SIGKILLing a
  running app's helpers in a loop, so it is deliberately left alone. The cost
  is a missed leftover.
- A process whose executable is inside a `.app` bundle is assumed to belong to
  a running application and is never swept, unless it is an interpreter (every
  macOS Python lives inside a `Python.app`).
- Of the eight agents offered, only claude, codex and cursor-agent have been
  confirmed to exist under those names. `shutil.which` gates all of them.
- `w` cannot close a window whose foreground process has already exited, the
  ones showing `[Process completed]`. Terminal ignores the request without
  reporting an error. workmap counts what actually closed and tells you the
  difference rather than claiming them, but it cannot do anything about it.
  Terminal will also ask you before ending anything still running in a tab.
- The behaviour is verified against one machine: ~1000 processes, one roots
  layout, one user. CI runs the suite and the install on a clean macOS runner,
  which catches tests that depend on the author's laptop but says nothing about
  a different desk.

## Contributing

[ARCHITECTURE.md](ARCHITECTURE.md) has the layering, the rules worth knowing
before changing anything, the contract for a second terminal driver, and how to
run the tests.

## Licence

MIT
