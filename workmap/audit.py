"""The record of what workmap killed.

Every signal this tool sends is written here before and after it is sent. That
ordering is the point: a crash between the two leaves an "attempted" line, so
"we never got that far" and "we killed it and something went wrong" stay
distinguishable. A process killer with no trail cannot be debugged after the
fact, which is exactly when you need it.

The log lives outside the source tree and outside the config, in the state
directory, because it is neither settings nor code. It is JSON Lines: one
self-contained object per line, append-only, greppable, and safe to truncate
from the front.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

# Resolved per call, not at import: WORKMAP_STATE_DIR lets a test (or a
# sandboxed run) redirect the log without monkeypatching module constants.
# Nothing in the suite may append to the real user's kill history.
def state_dir() -> Path:
    override = os.environ.get("WORKMAP_STATE_DIR")
    if override:
        return Path(override).expanduser()
    return Path.home() / ".local" / "state" / "workmap"


def log_path() -> Path:
    return state_dir() / "kills.jsonl"


# Keep the file bounded without needing logrotate. Trimming happens on write
# and keeps the newest records.
#
# Bounded by bytes, not by a line count times a guessed line length. One
# record holds every target's command line, so on this machine they average
# 3.4 KB and the old 200-byte guess put the "is it worth reading?" gate at
# about 600 records instead of the 10000 it was aiming for. Past that, every
# kill read and split the whole file before deciding it had nothing to do.
MAX_BYTES = 4 * 1024 * 1024
KEEP_BYTES = MAX_BYTES // 2
MAX_LINES = 5000


def _write(record: dict) -> None:
    """Append one record. Never raises: logging must not block a kill."""
    try:
        path = log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(record, sort_keys=True, default=str)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
        _trim_if_huge(path)
    except OSError:
        pass


def _trim_if_huge(path: Path) -> None:
    """Drop the oldest records once the file gets large.

    Cut back to half the ceiling rather than to just under it, so this runs
    rarely instead of on every write from the moment the limit is first
    reached.
    """
    try:
        if not path.exists() or path.stat().st_size < MAX_BYTES:
            return
        lines = path.read_text(encoding="utf-8").splitlines()
        keep: list[str] = []
        total = 0
        for line in reversed(lines):
            total += len(line.encode("utf-8")) + 1
            if keep and (total > KEEP_BYTES or len(keep) >= MAX_LINES):
                break
            keep.append(line)
        keep.reverse()
        tmp = path.with_suffix(".jsonl.tmp")
        tmp.write_text("\n".join(keep) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


# Two records written in the same millisecond by the same process used to get
# the same id, and `workmap log` pairs intents to outcomes by id: colliding
# records overwrite each other, so the log showed fewer kills than happened
# and could file one kill's outcome under another's intent. Twenty in a loop
# came back as two. A counter costs nothing and the id only has to be unique,
# not meaningful; the timestamp is still in there for reading by eye.
_event_seq = 0


def _next_event_id() -> str:
    global _event_seq
    _event_seq += 1
    return f"{int(time.time() * 1000)}-{os.getpid()}-{_event_seq}"


def record_intent(reason: str, targets: list[dict], *, dry_run: bool) -> str:
    """Note what is about to be signalled, before anything is signalled.

    Returns an id that ties this to the outcome record. `targets` is one dict
    per pid: {"pid", "cmd", "project", "label"}.
    """
    event_id = _next_event_id()
    _write({
        "event": "intent",
        "id": event_id,
        "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "reason": reason,
        "dry_run": dry_run,
        "count": len(targets),
        "targets": targets,
    })
    return event_id


def record_outcome(event_id: str, outcomes: list[dict]) -> None:
    """Note what actually happened to each pid.

    `outcomes` is one dict per pid: {"pid", "signal", "result"} where result is
    one of sent / already-gone / not-permitted / skipped-recycled /
    skipped-unchecked / skipped-protected / dry-run.
    """
    _write({
        "event": "outcome",
        "id": event_id,
        "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "count": len(outcomes),
        "outcomes": outcomes,
    })


def read_recent(limit: int = 20) -> list[dict]:
    """The most recent records, newest last. For `workmap log`."""
    if limit <= 0:
        # `lines[-0:]` is the whole list, so `workmap log 0` printed every
        # record it had rather than none.
        return []
    try:
        lines = log_path().read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out: list[dict] = []
    for line in lines[-limit:]:
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out
