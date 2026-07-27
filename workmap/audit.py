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
# and keeps the newest lines.
MAX_LINES = 5000
_TRIM_AT = MAX_LINES * 2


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
    try:
        if not path.exists() or path.stat().st_size < _TRIM_AT * 200:
            return
        lines = path.read_text(encoding="utf-8").splitlines()
        if len(lines) <= _TRIM_AT:
            return
        keep = lines[-MAX_LINES:]
        tmp = path.with_suffix(".jsonl.tmp")
        tmp.write_text("\n".join(keep) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


def record_intent(reason: str, targets: list[dict], *, dry_run: bool) -> str:
    """Note what is about to be signalled, before anything is signalled.

    Returns an id that ties this to the outcome record. `targets` is one dict
    per pid: {"pid", "cmd", "project", "label"}.
    """
    event_id = f"{int(time.time() * 1000)}-{os.getpid()}"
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
