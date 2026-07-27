#!/bin/sh
# Install workmap for the current user.
#
# Prefers a real Python tool installer. Falls back to a private virtualenv,
# which needs nothing but the Python that ships with macOS: workmap has no
# dependencies, so there is nothing for the venv to resolve.
#
# The point of doing it any of these ways rather than pointing a script at a
# checkout is that the installed copy does not care where the source lives.
set -eu

PREFIX="${WORKMAP_PREFIX:-$HOME/.local}"
BIN="$PREFIX/bin"
VENV="${WORKMAP_VENV:-$PREFIX/share/workmap/venv}"
SRC="$(cd "$(dirname "$0")" && pwd)"

say() { printf '%s\n' "$*"; }

if command -v uv >/dev/null 2>&1; then
    say "installing with uv"
    uv tool install --force "$SRC"
elif command -v pipx >/dev/null 2>&1; then
    say "installing with pipx"
    pipx install --force "$SRC"
else
    say "no uv or pipx; installing into $VENV"
    mkdir -p "$(dirname "$VENV")" "$BIN"
    python3 -m venv "$VENV"
    "$VENV/bin/python" -m pip install --quiet --upgrade pip >/dev/null 2>&1 || true
    "$VENV/bin/python" -m pip install --quiet "$SRC"
    ln -sf "$VENV/bin/workmap" "$BIN/workmap"
    say "linked $BIN/workmap"
fi

say ""
# Report the copy we just installed, not whatever `workmap` happens to
# resolve to: with WORKMAP_PREFIX set, that is a different installation
# entirely, and this said the new one was in place when it was not.
if [ -x "$BIN/workmap" ]; then
    say "installed: $BIN/workmap ($("$BIN/workmap" --version))"
    case ":$PATH:" in
        *":$BIN:"*) ;;
        *) say ""
           say "$BIN is not on your PATH yet. Add:"
           say "    export PATH=\"$BIN:\$PATH\"" ;;
    esac
elif command -v workmap >/dev/null 2>&1; then
    say "installed: $(command -v workmap) ($(workmap --version))"
else
    say "installed, but $BIN is not on your PATH. Add:"
    say "    export PATH=\"$BIN:\$PATH\""
fi

say ""
say "Next, run:"
say ""
say "    workmap setup"
say ""
say "It asks where your projects live, which agent you want \`work\` to launch,"
say "and offers to add the one line your shell needs for \`work\` to exist."
say "Nothing is written without asking, and it is safe to re-run."
say ""
say "macOS will ask to allow controlling Terminal the first time you run it."
