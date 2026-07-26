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
if command -v workmap >/dev/null 2>&1; then
    say "installed: $(command -v workmap) ($(workmap --version))"
else
    say "installed, but $BIN is not on your PATH. Add:"
    say "    export PATH=\"$BIN:\$PATH\""
fi

say ""
say "workmap needs to know where your projects live. If they are not directly"
say "under ~/dev, ~/code, ~/src, ~/projects, ~/work or ~/Developer, set roots:"
say ""
say "    mkdir -p ~/.config/workmap"
say "    echo '{\"roots\": [\"~/dev/YourCompany\"]}' > ~/.config/workmap/projects.json"
say ""
say "macOS will ask to allow controlling Terminal the first time you run it."
