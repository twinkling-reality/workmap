# workmap

**Keep six projects and their coding agents running at once without your Mac
falling over.**

`macOS` · `Terminal.app` · `Python 3.9+, no dependencies`

If you run agents in Terminal tabs, you know the state this gets into. Twenty
tabs, every one of them called `-zsh`. A dev server you closed the tab on last
Tuesday, still holding a port and 300MB. macOS saying it's out of application
memory while Activity Monitor shows forty `node` processes and no hint which
project any of them belongs to.

workmap reads the Terminal windows you already have, groups them by project,
and shows what each project is costing you.

<img src="docs/desk.svg" alt="workmap grouping Terminal windows by project with the RAM each is using" width="100%">

The lines marked **leftover** have no Terminal window left to close: the dev
server or agent that outlived its tab. They are usually most of the total.
`k` quits them, and tells you exactly which processes it means first, because
a count and a size are not something you can check.

<img src="docs/confirm.svg" alt="the confirmation prompt naming each process it will signal" width="100%">

It doesn't own your sessions. No tmux, no wrapper, no new way to open a
terminal. It reads what's already there and gets out of the way.

## Install

```sh
uv tool install git+https://github.com/athledev-labs/workmap
# or: pipx install git+https://github.com/athledev-labs/workmap
# or, with neither: ./install.sh
```

Then:

```sh
workmap setup
```

It asks where your projects are, shows which agents you actually have
installed, and offers to add one line to your shell. Nothing is written
without asking, and it's safe to re-run. `workmap demo` runs that same first
run against a fake machine in a temp directory if you'd rather look first.

The first launch asks for Automation permission, because reading your windows
means talking to Terminal. Decline it and workmap says so rather than showing
you an empty desk.

## Use

```sh
workmap                 # the map above
workmap list            # the same thing as text
workmap kill -n         # name what quitting the leftovers would signal
workmap kill            # quit them
workmap log             # everything workmap has ever signalled
```

`workmap --help` has the rest, with your own project names in the examples.

Every signal is written to `~/.local/state/workmap/kills.jsonl` before it's
sent and the outcome after, so a kill that surprises you can be read back.

## `work`: starting a session

The other half is getting *into* a project: pick one, land in its directory,
colour and title the tab, launch your agent.

```sh
work                     # pick a project, then an agent
work acme-api            # that project, ask which agent
work acme-api claude     # no questions
work acme-api "npm test" # anything unrecognised is run literally
```

Only your own shell can change its own directory, so `work` is a shell
function workmap prints and your shell evaluates, the same arrangement
`zoxide init` and `direnv hook` use. `workmap setup` offers to add it:

```sh
eval "$(workmap shell-init zsh)"    # ~/.zshrc, or bash in ~/.bashrc
```

Already have a `work` command? `--name proj` renames it.

## Configure

**A project is the first directory _under_ a root**, so a root is the
directory that *contains* your projects. If your work is in
`~/dev/Company/api` and `~/dev/Company/web`, the root is `~/dev/Company`;
pointing at `~/dev` would name every project "Company". It's the one setting
worth getting right, and `workmap setup` asks about it.

To edit directly, `~/.config/workmap/projects.json`:

```json
{
  "roots": ["~/dev/Company", "~/oss"],
  "profiles": { "api": "Ocean", "web": "Grass" },
  "agents": { "claude": "claude --dangerously-skip-permissions" },
  "default_agent": "claude"
}
```

`profiles` gives a project a Terminal colour so its windows are recognisable
at a glance; `c` in the map changes it, and anything you haven't picked gets a
colour derived from its name. Set an agent to `""` to take it off the list.
`WORKMAP_ROOTS="$HOME/dev/Company:$HOME/oss"` overrides the file.

## Known limits

- **macOS only, and not by accident.** Three separate dependencies: the
  AppleScript that reads Terminal, the memory figures (`top -l 1` for
  phys_footprint, `vm_stat`, `sysctl vm.swapusage`), and the `.app` bundle
  rule that stops the sweep force-quitting a running application. Only the
  first is behind a seam. Elsewhere, workmap says so and exits rather than
  reporting an empty desk.
- Terminal.app only, within macOS. Drivers are pluggable and the contract has
  a conformance suite, but one driver exists, so the seam is untested.
- Some background processes are not classified, `node .../bin/daemon.mjs`
  among them. Naming them from their path is what once had workmap SIGKILLing
  a running app's helpers in a loop, so it's deliberately left alone. The cost
  is a missed leftover.
- A process whose executable is inside a `.app` bundle is assumed to belong to
  a running application and is never swept, unless it's an interpreter (every
  macOS Python lives inside a `Python.app`).
- `w` can't close a window whose foreground process has already exited, the
  ones showing `[Process completed]`; Terminal ignores the request without
  reporting an error. workmap counts what actually closed and tells you the
  difference rather than claiming them.
- Of the eight agents offered, only claude, codex and cursor-agent have been
  confirmed to exist under those names. `shutil.which` gates all of them.
- Verified against one machine: ~1000 processes, one roots layout, one user.

## Contributing

[ARCHITECTURE.md](ARCHITECTURE.md) has the layering, the rules worth knowing
before changing anything, the contract a second terminal driver has to meet,
and how to run the tests. The images above are generated by
`tools/render_svg.py`, so they can't drift from what the tool actually draws.

## Licence

MIT
