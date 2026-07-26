"""Process and memory facts, straight from the OS.

Portable POSIX territory: ps, lsof, vm_stat, signals. Nothing here knows what
a Terminal window is."""
from __future__ import annotations

import os
import re
import signal
import subprocess
import time
from collections import defaultdict
from pathlib import Path


def run(cmd: list[str], *, timeout: float = 8.0, **kwargs) -> str:
    """Capture a command's stdout. Always bounded — lsof on a stale network
    mount, or a wedged Finder, would otherwise hang the whole tool forever."""
    return subprocess.check_output(
        cmd, text=True, stderr=subprocess.DEVNULL, timeout=timeout, **kwargs
    )


def run_safe(cmd: list[str], *, timeout: float = 8.0, default: str = "") -> str:
    """run() that degrades to `default` instead of propagating."""
    try:
        return run(cmd, timeout=timeout)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired,
            OSError, ValueError):
        return default


def process_snapshot() -> tuple[list[dict], dict[int, list[int]]]:
    """One `ps` pass for both the process table and the parent→child map.

    These used to be two separate full-table scans of the same data.
    """
    out = run_safe(["ps", "-axo", "pid=,ppid=,rss=,tty=,command="], timeout=6.0)
    rows: list[dict] = []
    kids: dict[int, list[int]] = defaultdict(list)
    for line in out.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split(None, 4)
        if len(parts) < 5:
            continue
        pid_s, ppid_s, rss_s, tty, cmd = parts
        try:
            pid, ppid, rss = int(pid_s), int(ppid_s), int(rss_s)
        except ValueError:
            continue
        rows.append({
            "pid": pid,
            "ppid": ppid,
            "rss_kb": rss,
            "tty": tty if tty != "??" else "",
            "cmd": cmd,
        })
        kids[ppid].append(pid)
    return rows, kids


def process_table() -> list[dict]:
    return process_snapshot()[0]


def children_map() -> dict[int, list[int]]:
    return process_snapshot()[1]


def descendant_pids(root: int, kids: dict[int, list[int]]) -> set[int]:
    seen: set[int] = set()
    stack = [root]
    while stack:
        pid = stack.pop()
        if pid in seen:
            continue
        seen.add(pid)
        stack.extend(kids.get(pid, []))
    return seen


def rss_tree_mb(pids: set[int], rows: list[dict]) -> int:
    by_pid = {r["pid"]: r["rss_kb"] for r in rows}
    return sum(by_pid.get(pid, 0) for pid in pids) // 1024


def cwd_for_pid(pid: int) -> Path | None:
    return cwd_for_pids([pid]).get(pid)


def cwd_for_pids(pids: list[int]) -> dict[int, Path]:
    """One lsof for many pids (per-pid lsof was a big slice of refresh cost)."""
    out: dict[int, Path] = {}
    uniq = []
    seen: set[int] = set()
    for pid in pids:
        if pid and pid not in seen:
            seen.add(pid)
            uniq.append(pid)
    if not uniq:
        return out
    # lsof arg length limits — chunk
    for i in range(0, len(uniq), 40):
        chunk = uniq[i : i + 40]
        # lsof exits non-zero when any pid is gone, and can block on stale
        # network mounts — bounded and tolerant on both counts.
        raw = run_safe(
            ["lsof", "-a", "-d", "cwd", "-p", ",".join(str(p) for p in chunk), "-Fn"],
            timeout=6.0,
        )
        if not raw:
            continue
        cur_pid: int | None = None
        for line in raw.splitlines():
            if line.startswith("p"):
                try:
                    cur_pid = int(line[1:])
                except ValueError:
                    cur_pid = None
            elif line.startswith("n") and cur_pid is not None:
                p = Path(line[1:])
                if cur_pid not in out and p.exists():
                    out[cur_pid] = p
    return out


def mem_summary() -> dict:
    free_mb: int | str = "?"
    swap_mb: str = "?"
    try:
        vm = run(["vm_stat"])
        page_size = 4096
        m = re.search(r"page size of (\d+) bytes", vm)
        if m:
            page_size = int(m.group(1))
        m = re.search(r"Pages free:\s+(\d+)", vm)
        if m:
            free_mb = int(m.group(1)) * page_size // 1024 // 1024
    except Exception:
        pass
    try:
        swap = run(["sysctl", "-n", "vm.swapusage"])
        m = re.search(r"used = ([0-9.]+)M", swap)
        if m:
            swap_mb = m.group(1)
    except Exception:
        pass
    return {"free_mb": free_mb, "swap_mb": swap_mb}


def pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # exists, just not ours


def killable_pids(pids: list[int]) -> list[int]:
    """Drop pids we must never signal: ourselves, our own ancestry, init."""
    forbidden = {0, 1, os.getpid(), os.getppid()}
    try:
        forbidden.add(os.getpgid(0))
    except OSError:
        pass
    out: list[int] = []
    for pid in pids:
        if pid and pid > 1 and pid not in forbidden and pid not in out:
            out.append(pid)
    return out


def kill_pids(pids: list[int]) -> int:
    """SIGTERM, wait, then SIGKILL only what is still alive.

    The liveness re-check matters: the old code SIGKILLed every pid
    unconditionally after the grace period, so a pid that had already exited
    and been recycled by the OS could take an unrelated process with it.
    """
    uniq = killable_pids(pids)
    n = 0
    for pid in uniq:
        try:
            os.kill(pid, signal.SIGTERM)
            n += 1
        except (ProcessLookupError, PermissionError):
            pass
    if not uniq:
        return 0
    # Give them a moment to go quietly, then re-check before escalating.
    deadline = time.time() + 0.5
    while time.time() < deadline:
        if not any(pid_alive(p) for p in uniq):
            return n
        time.sleep(0.05)
    for pid in uniq:
        if not pid_alive(pid):
            continue
        try:
            os.kill(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    return n
