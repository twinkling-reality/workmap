# tools

Not part of the package. Nothing here is installed by `pip`.

## `render_svg.py`

Draws the README's pictures, with no desk and no Terminal.

```sh
python3 tools/render_svg.py     # writes docs/desk.svg, docs/confirm.svg
```

It composes a real frame through the real render path against a process table
that never existed, then turns the ANSI into SVG. Nothing is drawn by hand, so
the pictures cannot claim a layout the tool no longer has. A test regenerates
them and fails if what is committed has drifted, which is the part that keeps
it true.

Re-run it after any change to `tui/`, and commit the result.

## `render_gif.py`

Animates the desk, also without a desk.

```sh
python3 tools/render_gif.py     # writes docs/desk.gif, docs/work.gif
```

Drives the real key handlers through a short session and renders every frame
the way draw() would. Press `k` in it and the real handler arms the real
confirmation with the real processes on it; `y` runs the real kill path with
only the signal stubbed. The memory figures move because the code computed
them, not because somebody typed a smaller number in.

Needs Chrome to rasterise and ffmpeg to assemble, both build-time only. Their
output is not byte-stable, so unlike the SVGs no test compares them; re-run it
after a change to `tui/` and look at the result.

## `stage_desk.py`

Builds a desk worth photographing, out of projects nobody owns.

```sh
python3 tools/stage_desk.py up      # build it
python3 tools/stage_desk.py down    # take it down
```

The README needs a picture of a busy machine, and the author's own machine is
the wrong one to photograph: the project names are private repositories and
every path has a real username in it. It also demos badly, because a real
roots directory has a project called `1321` in it and another called `Music`,
and a reader learns the wrong thing about what a project is.

What this is **not** is a mock. The dev servers are real processes holding real
memory in real Terminal windows, and workmap scans them exactly as it scans
anything else. Only the names are invented. Same rule `workmap demo` follows.

### Run it when you are not working

`up` opens Terminal windows. If you have agents running in tabs, do this at a
break, not in the middle of something. `down` only ever touches what `up`
started, and it records window ids and pids rather than guessing which of your
windows look disposable, but the recording itself wants a quiet desk anyway:
the desk map shows *every* Terminal window you have open, so your real work
will be in the shot.

If you cannot get a quiet desk, a throwaway macOS user account is the clean
way to do it.

### Order matters, and it is not the obvious one

Windows are closed *first*, while their shells are still alive, and only then
are the leftovers quit.

Terminal will not close a window whose foreground process has already exited.
`close` returns without error and does nothing, and the window sits there
showing `[Process completed]` until somebody presses Cmd-W. So quitting the
servers first strands every window this script opened. It did exactly that the
first time it ran.

## Recording

Only `ffmpeg` is needed and it is probably already installed.

1. `python3 tools/stage_desk.py up`, then export the two variables it prints.
2. Record with Cmd-Shift-5 (or `screencapture -v out.mov`). Keep the window
   about 100 columns wide so nothing truncates.
3. Convert:

```sh
ffmpeg -i out.mov -vf "fps=12,scale=900:-1:flags=lanczos,split[a][b];\
[a]palettegen[p];[b][p]paletteuse" -loop 0 docs/desk.gif
```

4. `python3 tools/stage_desk.py down`.

### What to record

**`docs/desk.gif`** is the one that matters, and it is the whole product in
about twelve seconds:

```
workmap            the desk draws, projects with their RAM
↓ ↓                land on a project that has leftovers
k                  the prompt names the processes it will signal
y                  they go, the tracked figure drops
q
```

**`docs/work.gif`**, about eight seconds, needs no staged windows at all, so
it is the cheap one:

```
work               numbered list of projects
2                  lands in the directory, tab takes the project's colour
                   agent starts
```

Both belong in the README, which already references them.
