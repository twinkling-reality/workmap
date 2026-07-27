# How workmap is put together

For anyone changing it. Users want the [README](README.md).

## Layers

Each imports only from the ones above it:

| module | responsibility |
| --- | --- |
| `themes.py` | profile names and how each is drawn |
| `audit.py` | the append-only record of every signal sent |
| `config.py` | settings file, colour assignment, **what counts as a project** |
| `model.py` | dataclasses, **what a process is**, and what has a claim on it |
| `procs.py` | `ps` / `lsof` / `vm_stat` / signals |
| `multiplexer.py` | what tmux is holding, **the only tmux** |
| `drivers/` | one module per terminal emulator, **the only AppleScript** |
| `terminal.py` | picks a driver from `$TERM_PROGRAM` and re-exports it |
| `scan.py` | build the map |
| `layout.py` | screen geometry for `organize` |
| `actions.py` | everything that changes the world |
| `tui/` | `text` (width model) → `widgets` (panels) → `app` (state) |

`cli.py`, `setup.py`, `demo.py` and `shell.py` are entry points that sit
outside the stack. Nothing in the stack may import one, which is checked:
`tui/app.py` used to reach back into `cli.py` for the text fallback, and the
layering test could not see it because `cli` was not one of the layers.

That order is checked, not just described: `test_scan.Layering` parses every
module's imports against it, and fails if a module reaches sideways or down.
It is written that way because the previous version checked the layering by
grepping for two strings, and passed for months while `config.py` imported
`terminal.py`, the settings file reaching four layers down for the driver.

## The two ideas the tool is built on

Everything the tool does rests on two questions, and both used to be answered
in several places at once by rules that had drifted apart.

### Ownership: what still has a claim on this process

The sweep asks one thing of every process it recognises: is there still a way
back to this. A yes is a `model.Hold`, and it carries what produced it, because
the answers are not the same fact. Least specific first, which is the order
`model.SPECIFIC` puts them in and the order that decides which one a process
keeps when two of them reach it:

| kind | what it means | for how long |
| --- | --- | --- |
| `app` | it belongs to a running application | while the app runs |
| `window` | a Terminal window has it | while the tab is open |
| `multiplexer` | something is running and could not be asked what it holds | until it can be |
| `shown` | a multiplexer that answered is drawing this, without giving it a pane | while it is on screen |
| `pane` | a multiplexer pane has it | while the pane exists |

The `multiplexer` row is why this is a record and not the `set[int]` it
replaced. A set can say held and not held. It cannot say **I could not find
out**, so the code answered that case by permanently treating every
multiplexer server as a pane. Naming it makes the fallback both conservative
and temporary: the moment tmux answers, the server holds nothing and its panes
hold their own.

The nearest claim wins, so the `why` a person reads is true: a pane inside a
Terminal window is a better answer than the window.

**A live pane is a claim whether or not anyone is attached.** Surviving the
terminal is the whole point of a multiplexer, and `tmux attach` reaches a
detached session, which is exactly what an orphan cannot offer. Detaching is
something you do on purpose. `attached` is read and shown; it decides nothing.

**A multiplexer is not a driver, and it is a seam.** A driver answers what
windows it has *and changes them*. workmap will never retitle a pane, move one
or close one, so there is nothing here shaped like the driver contract. And the
blind spot is inherited by every driver, so the rule cannot live behind that
seam. `multiplexer.py` is one module rather than a package with a contract, and
the reason is not that only one multiplexer exists: it is that **anything that
cannot be asked ends up holding everything under it**, so a multiplexer nobody
has written code for degrades to the old behaviour rather than to danger. It
becomes a package when two modules would answer the same question two different
ways.

Considered and rejected:

- **Keep the flat `set[int]` and fix the two gaps locally.** Rejected because
  the two gaps are the same shape twice: a rule that stands in for the thing it
  cannot see. Patching each leaves the substitution in place, and the set has
  nowhere to put "I could not ask", which is the answer that makes removing the
  server's claim safe.
- **Ownership from the tty instead of from ancestry.** Much cheaper: no
  subprocess, and it would cover screen, zellij, dtach, ssh and any emulator at
  once. Rejected on a measurement. A child of a pty whose master has closed
  keeps reporting that tty in `ps` indefinitely: with the master open it read
  `ttys010`, and after closing the master, and again a second later, it still
  read `ttys010`. A closed tab and a closed pane are exactly that shape, so a
  tty says nothing about whether anybody can reach a process, and a tool that
  believed otherwise would go blind to the orphans it exists to find. The tty
  is used in one narrow place where it does mean something, below.
- **Give the multiplexer its own `sessions/` package with a contract.**
  Rejected for now: there is one question with one answer shape, and only tmux
  can answer it. A conformance suite over one module proves nothing, which is
  already true of `drivers/` and does not need saying twice.

### Project identity: which project a path belongs to

A project is a **directory that is there**, not a path prefix. That distinction
is the whole of it. The prefix rule invented projects, and three functions
implemented it three different ways: measured on one configured root, the root
itself was a project named after the root, `<root>/.hidden` was a project, and
so was `<root>/nosuchdir`, while `project_dirs()` refused all three. So
`workmap kill` could name something `workmap projects` never listed and `work`
could not reach.

`config.ProjectIndex` is built once per scan from the directories that are
actually there, and a path belongs to the project whose own path is the longest
one above it, compared by path component and not by string. One rule replaces
three: `scan.under_a_root()` is gone, and so is the roots-most-specific-first
precedence, because with two nested roots the inner project's path is simply the
longer match.

Each project is held under both spellings of itself. `path` is how you reached
it, `<root>/offsite`, which is where `work offsite` has to land. `real` is what
the kernel says, `/elsewhere/offsite`, because a working directory comes back
already resolved and there is no call that returns the link it came through.
Keeping both is the whole of what it takes to support a project that is a
symlink; keeping one was the whole of why it did not work.

A symlink may leave its root, which is the point of supporting one. It may not
resolve to somewhere projects live: `<root>/dotfiles -> ~` and
`<root>/current -> ..` are not projects, because following them would make every
directory in the home folder part of one, and `workmap kill dotfiles` would
signal a dev server in `~/scratch`.

Considered and rejected:

- **Keep the derivation and add a symlink map beside it.** Rejected: that is a
  fourth answer to the same question, and the three that existed had already
  drifted apart. The listing costs 2ms.
- **Make the index lazy rather than per-scan.** Rejected: the answer has to be
  a fact about the disk as it is now, and a cache that survives a scan is the
  bug `model._resolve()`'s never-cleared dict already was.
- **Keep a pure "is it under a root" test alongside the index**, so an
  unreadable root degrades to the prefix rule instead of to nothing. Rejected:
  that is the three-definitions bug walking back in, and it restores the
  invented projects. An unreadable root is reported instead, see below.

## Rules that earn their keep

**Scan once.** Building the map costs about a second, most of it AppleScript
and one `top` sample overlapped on a thread. Every action takes an optional
`projects=` scan rather than fetching its own, so a keypress never pays twice.

**Kill what you were shown.** `kill_sessions()` takes the exact sessions behind
the confirmation prompt. Re-scanning at that moment would mean confirming one
set of processes and killing another. The prompt names those processes, because
a count and a size are not something anyone can check. It names five and counts
the rest, because the footer cannot scroll; `workmap kill -n` names them all.

**Ask the emulator per window, not per tab.** Every AppleScript property access
is an Apple Event onto Terminal's main thread, at roughly 5ms each. Reading
`tty of every tab` in one go keeps a scan proportional to windows rather than
tabs: asking tab by tab measured 0.57s at 9 tabs and 3.7s at 49, on the way to
a timeout.

**A name is data, never code.** `terminal.py` builds AppleScript by
concatenation out of directory names and profile names. Everything that goes
into a script goes through `as_string()`, which escapes the backslash before
the quote and drops control characters. Getting that order wrong is not
cosmetic: a profile name ending in a backslash used to close the string literal
early, after which the rest was parsed as AppleScript and `do shell script`
would run it.

## Writing another terminal driver

Three steps:

1. Write `drivers/<name>.py` defining everything in `drivers.CONTRACT`. There
   is no base class, because two drivers talking to two different applications
   have no implementation in common, only a shape.
2. Add it to `drivers.BY_TERM_PROGRAM`.
3. Make it pass `tests/test_driver_contract.py`, which runs against every
   module in the package. Adding a driver adds a column, not a file.

Nothing else in the codebase should need to know it exists. `terminal.py`
picks one at import and re-exports the contract, so consumers never name a
driver.

The contract lives in `drivers/__init__.py` as a dict of name to purpose, and
the conformance suite reads those keys, so adding a capability and forgetting
to check for it is not possible.

**`owner_pids` is the one that is easy to leave out and expensive to get
wrong.** The orphan sweep decides a process is nobody's by walking its
ancestry, and the emulator is what makes a process somebody's. On the
Terminal.app driver that worked for free, because Terminal.app is a `.app`
bundle and the sweep already skips anything descended from one, so every
session was protected by accident rather than by intent. A driver whose
emulator is a plain Homebrew binary has no such luck: get this wrong and
workmap offers every live session on the machine for killing.

**A multiplexer is not the driver's problem, and it is still a problem.** tmux
and screen daemonise their server to pid 1 and give each pane a pty of their
own, so a pane is neither on a tty the driver reports nor descended from the
emulator: both protections miss at once. A live `vite` in an attached pane was
offered for killing until the sweep learned to count a multiplexer too. That
rule sits outside the driver seam because every driver inherits the same blind
spot, and because a multiplexer is not the terminal you are in, it is a second
one running inside it. What it holds is now asked rather than assumed; see
`multiplexer.py` and the two ideas above.

That is worth knowing when picking which emulator to support next. iTerm2 maps
onto this contract almost one to one and has by far the most users, but it is
also a `.app`, so it would inherit the same accident and prove nothing about
whether the contract is load-bearing. WezTerm and kitty install as plain
binaries, which makes them a real test of the seam and a smaller audience.

One driver exists, so the suite is currently one module passing its own exam.
It is still worth having: it turns a paragraph into something that fails, and
it is what a second driver gets written against instead of somebody's memory
of what the first one did. Checked by writing a deliberately broken driver:
six of its checks bit, including `owner_pids`.

## What the multiplexer is asked, and what happens when it will not say

`multiplexer.live_panes(rows)` returns three things, and the third is the one
that matters: the panes it found, the servers it asked, and the servers it
could not. **Every multiplexer starts in the last of those and leaves only on a
positive answer**, which is what makes it safe to have removed the server's
blanket claim. Everything else falls into it by construction: not being tmux,
`lsof` not reading the process, `tmux` not on PATH, the server going away
between the process table and the query, a socket path past the kernel's limit,
a timeout, an answer that does not parse, an answer with only dead panes in it.
A live tmux server always has at least one pane, because it exits when its last
one closes, so **zero panes is always a broken query and never an empty
server**.

Two more measured details hold that up. The socket comes from `lsof` on the
running servers rather than from listing tmux's socket directory: the directory
misses `-S /some/path` entirely, misses a `$TMUX_TMPDIR` somebody else set, and
finds sockets of servers that have died. And a server that answered still holds
what it is *showing*: `tmux display-popup -E <cmd>` is a direct child of the
server, drawn on the screen, and absent from `list-panes -a`. tmux gives a
terminal to what it displays and to nothing it merely runs, so a child with a
controlling terminal is held and a `run-shell -b` job, measured at tty `??`, is
not. That is the one place a tty is read, and it is read as evidence about the
*server*, never as evidence that a process is reachable.

`screen` degrades to holding everything under it, by necessity rather than
choice. Measured against the 4.00.03 that macOS ships: `screen -ls` names
sessions and says attached or detached and stops there, `screen -Q` arrived in
4.5, and screen 4 talks over FIFOs rather than unix sockets, so there is not
even a socket to find. zellij, dtach, abduco and byobu are not measured at all
and degrade the same way.

Cost, measured over ~1000 processes: **1.8ms and no subprocess at all** when no
multiplexer is running, **28.6ms** when one is, of which one `lsof` is ~19ms and
one `tmux` query is ~6ms. A whole scan is about 0.85s.

## Known gaps, left on purpose

The two that were here have been closed, and both were reproduced closed on a
real tmux on a private socket: a `run-shell -b` dev server in a live session is
found and named after the right project, and an orphan in a symlinked project
is attributed to it. What is left is smaller and is written down with what it
would cost.

**A pane you cannot ask about keeps everything under it.** For `screen` that is
permanent; for tmux it lasts until the query works. Both say so on the desk
rather than looking like a quiet machine, which is the part that mattered. The
only way to do better for `screen` is a newer screen, which is not this
repository's to ship.

**An orphan in a directory that has been deleted is no longer found.** A
project is a directory that is there, so a dev server whose project has been
removed and whose working directory cannot be read is dropped rather than filed
under a name that no longer exists. Narrow: `procs.cwd_for_pids` already
discards a working directory that does not exist, so this only reaches a
process whose command line names the deleted directory. It errs toward not
killing.

**A dot directory under a root is not a project.** `workmap projects` never
offered one and `work` cannot reach one, so this makes the three answers agree,
but it does mean an orphan under `<root>/.worktrees/feat-x` is not swept. The
answer is to configure `<root>/.worktrees` as a root of its own, which makes
each checkout in it a project by the same rule as everywhere else.

**A project created during a scan is missed by that scan.** The index is built
at the top and read at the bottom, about a second apart. The next scan has it.

**Not a gap:** `_is_self` still treats `npm run dev --prefix ~/dev/workmap` as
ourselves, because it reads every token. That rule is deliberately the loose
one, it costs a single missed orphan in one shape, and the decision where being
wrong is expensive uses the tight `is_self_process` instead.

## Tests

```sh
python3 -m unittest discover -s tests -t tests
```

548 tests, about eight seconds, no Terminal and no real processes and no tmux:
every OS call is stubbed. They cover the kill path (who gets signalled, and who
is spared), what a multiplexer says it is holding and what happens when it will
not say, which directories are projects on a disk with symlinks and nested
roots in it, the AppleScript the driver builds by hand, the display-width model
(CJK and emoji in tab titles skew any `len()`-based layout), a whole-screen
render at six terminal sizes in seven states, and the wording of everything the
tool says.

That count is checked, not just written: `test_copy.EveryNumberInTheDocs` reads
it back out of this file and fails if it has drifted. It said 449 while the
suite ran 456, which is the one number in the repository that is easiest to
check and was the only one nothing checked.

`test_kill_integration.py` is the exception: it spawns its own children and
signals those, because every other test stubs `os.kill` and none of them prove
workmap can end a process. Two rules keep it safe to run anywhere: every
target is a child that module started, and the registry is asserted against
before any signal is sent. It broke both once, handing `os.getppid()` to the
real signalling path with only the function under test standing between that
and your shell.

Two tests are skipped by default. They put a real AppleScript injection payload
through `osascript` to check both that it no longer executes and that it still
would have against the escaping it replaced:

```sh
WORKMAP_LIVE_APPLESCRIPT=1 python3 -m unittest discover -s tests -t tests
```

CI runs the suite and the install on a clean macOS runner with none of these
agents present, which catches tests that quietly depend on the author's
laptop. One did: an agent test that asserted `claude` was installed passed
locally for weeks and failed the first time CI saw it.

Run a file directly and you get the same tests discovery does. That was not
always true: five files defined classes below their `if __name__` guard, which
`unittest.main()` never reaches, so running one printed OK having silently
skipped 38 tests. `test_scan.EveryTestInAFileActuallyRuns` now fails if it
comes back.

## Recording the screenshots

`tools/render_svg.py` and `tools/render_gif.py` draw the README's stills and
animations by composing real frames through the real render path against a
process table that never existed. No recording, no private repository names,
and nothing that can claim a layout the tool does not have. A test regenerates
the SVGs and fails if what is committed has drifted. The GIFs go through Chrome
and ffmpeg, whose output is not byte-stable, so they are checked for existence
and re-run by hand. They are rasterised at twice their layout size, because the
README shows them at that size and a browser scaling a GIF up interpolates
every glyph.

Of the two SVGs, only `confirm.svg` is in the README. `desk.svg` is drawn and
compared anyway, because it is the one picture of the desk that can be read as
text: the checks that the screen still says "orphaned" and still defines the
word run against it, and a GIF cannot be asked what words are on it. It is a
fixture that happens to live in `docs/`, which a test says out loud so that
the next person does not delete it as an asset nobody links.

`tools/stage_desk.py` is the other half: it builds a real desk out of a
sandbox root, for when you want to record an actual screen rather than
generate one. See `tools/README.md`.
