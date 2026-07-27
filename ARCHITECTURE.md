# How workmap is put together

For anyone changing it. Users want the [README](README.md).

## Layers

Each imports only from the ones above it:

| module | responsibility |
| --- | --- |
| `themes.py` | profile names and how each is drawn |
| `audit.py` | the append-only record of every signal sent |
| `config.py` | settings file, colour assignment |
| `model.py` | dataclasses and the classification rules |
| `procs.py` | `ps` / `lsof` / `vm_stat` / signals |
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
offered for killing until `scan.build_projects` learned to count a multiplexer
as an owner too. That rule sits in `scan.py` rather than behind the seam
because every driver inherits the same blind spot, and because a multiplexer is
not the terminal you are in, it is a second one running inside it.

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

## Known gaps, left on purpose

Each of these was found, reproduced, and then not fixed. The reason matters as
much as the gap.

**Orphans inside a multiplexer are never found.** `scan.build_projects` counts a
running `tmux` or `screen` as owning everything under it, which is what stops it
offering a pane you are sitting in. The cost is the other half: a dev server
left behind inside a pane is invisible too. Telling those apart means asking the
multiplexer which panes are attached, which is a driver for tmux, not a rule.

**`_is_self` still swallows one shape.** `npm run dev --prefix ~/dev/workmap`
names us in an argument, and `_is_self` reads every token, so it is never
classified. That rule is deliberately the loose one: a false positive costs a
missed orphan, a false negative costs the tool killing its own process tree.
The window-drop decision, where being wrong costs a live window, uses the tight
`is_self_process` instead.

**Nested roots are ambiguous.** With both `~/dev` and `~/dev/Company`
configured, `config.project_dirs()` offers names from each and
`model.project_from_path()` resolves by first match, so an orphan under the
inner root is filed under the outer root's name. The README says a root is the
directory that *contains* your projects; nesting them is the configuration that
sentence exists to prevent, and unpicking it would mean a project having two
names.

**A project that is a symlink out of its root is half-supported.** It appears in
`workmap projects` and `work` lands in it, because `project_dirs()` follows the
link; its orphans are dropped, because `under_a_root()` resolves the path first
and lands outside. That errs toward not killing, which is the right direction to
be wrong in.

**A collapsed project's orphans still count toward the total.** The header sums
every orphan; the rows show three sessions per project until you press `x`. The
`+N more` row says so, and expanding is one key, so the number is right and the
disclosure is on screen.

## Tests

```sh
python3 -m unittest discover -s tests -t tests
```

449 tests, about seven seconds, no Terminal and no real processes: every OS
call is stubbed. They cover the kill path (who gets signalled, and who is spared),
the AppleScript the driver builds by hand, the display-width model (CJK and
emoji in tab titles skew any `len()`-based layout), a whole-screen render at
six terminal sizes in seven states, and the wording of everything the tool
says.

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

`tools/stage_desk.py` is the other half: it builds a real desk out of a
sandbox root, for when you want to record an actual screen rather than
generate one. See `tools/README.md`.
