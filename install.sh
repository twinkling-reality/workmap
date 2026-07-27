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

# The version in this tree, so the report at the end can tell the copy we
# just installed apart from one that was already on PATH.
WANT="$(sed -n 's/^version = "\(.*\)"$/\1/p' "$SRC/pyproject.toml" | head -1)"

say() { printf '%s\n' "$*"; }

# uv and pipx each install where they install and have no notion of a prefix,
# so naming one has to mean the virtualenv. It used to mean uv ran anyway:
# nothing arrived where it was asked for, and the report below then found the
# copy that was already on PATH and called it the new one.
if [ -n "${WORKMAP_PREFIX:-}${WORKMAP_VENV:-}" ]; then
    say "installing into $VENV, because you named where to put it"
    mkdir -p "$(dirname "$VENV")" "$BIN"
    python3 -m venv "$VENV"
    "$VENV/bin/python" -m pip install --quiet --upgrade pip >/dev/null 2>&1 || true
    "$VENV/bin/python" -m pip install --quiet "$SRC"
    ln -sf "$VENV/bin/workmap" "$BIN/workmap"
    say "linked $BIN/workmap"
elif command -v uv >/dev/null 2>&1; then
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
    # uv and pipx put it somewhere of their own choosing, so the only copy we
    # can name is whatever PATH resolves to. Check it is the one just built
    # before saying so: reporting a stale installation as the new one is the
    # single most misleading thing this script can do, because the next thing
    # the reader does is run it.
    GOT="$(workmap --version 2>/dev/null | awk '{print $NF}')"
    if [ "$GOT" = "$WANT" ]; then
        say "installed: $(command -v workmap) (workmap $GOT)"
    else
        say "warning: this tree is $WANT and the workmap on your PATH is $GOT."
        say "$(command -v workmap) is a different installation."
        say "Whatever was just installed is not what you will run."
    fi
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
