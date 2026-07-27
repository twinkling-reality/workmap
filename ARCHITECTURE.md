# How workmap is put together

For anyone changing it. Users want the [README](README.md).

## Layers

Each imports only from the ones above it:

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

`cli.py`, `setup.py`, `demo.py`, `shell.py` and `audit.py` are entry points and
leaves that sit outside the stack.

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
a count and a size are not something anyone can check.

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

Only one exists: Terminal.app, via AppleScript. A second one reimplements
`terminal.py` and nothing else, so what counts as "this file" is written down
at the top of it. The contract:

```
list_terminal_tabs()      -> [{window_id, title, tty, profile}]
terminal_status()         -> {"ok": bool, "reason": str}
owner_pids(rows)          -> pids of the emulator itself
list_profiles()           -> [{name, swatch}]
available_profile_names() -> {str}
unsupported_host()        -> "" or why this driver cannot drive what you are in

set_window_titles / apply_profile / place_windows / close_windows
paint_front_window / set_front_title / focus_window / ensure_title_settings
```

`owner_pids` is the one that is easy to leave out and expensive to get wrong.
The leftover sweep decides a process is nobody's by walking its ancestry, and
the emulator is what makes a process somebody's. On the Terminal.app driver
that happened to work for free, because Terminal.app is a `.app` bundle and the
sweep already skips anything descended from one, so every session was
protected by accident rather than by intent. A driver whose emulator is not an
app bundle would quietly lose that protection and start offering live sessions
for killing.

No second driver has been written, so the seam is an assertion, not a fact.

## Tests

```sh
python3 -m unittest discover -s tests -t tests
```

322 tests, about six seconds, no Terminal and no real processes: every OS call
is stubbed. They cover the kill path (who gets signalled, and who is spared),
the AppleScript the driver builds by hand, the display-width model (CJK and
emoji in tab titles skew any `len()`-based layout), a whole-screen render at
six terminal sizes in seven states, and the wording of everything the tool
says.

`test_kill_integration.py` is the exception: it spawns its own children and
signals those, because every other test stubs `os.kill` and none of them prove
workmap can end a process. Two rules keep it safe to run anywhere: every
target is a child that module started, and the registry is asserted against
before any signal is sent.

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

## Recording the screenshots

`tools/stage_desk.py` builds a believable desk out of a sandbox root, so the
GIFs in the README are not somebody's private repositories. The processes in
it are real. See `tools/README.md`.
