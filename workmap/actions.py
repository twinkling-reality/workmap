"""Everything that changes the world: kill, stop, organize, retitle, recolour.

Every function takes an optional `projects=` scan so a caller that already has
one doesn't pay for a second. For the kill path it matters more than that:
it is what makes an action work on exactly the sessions the user was shown."""
from __future__ import annotations

import subprocess

from . import audit, terminal
from .config import load_config, remembered_profile, save_config
from .layout import _usable_desktop, _grid_shape, tile_windows_in_rect
from .model import Project, Session, plural, short_tool
from .procs import kill_pids
from .scan import background_sessions, build_projects


# Rewriting twelve of Terminal's built-in profiles is a change to the reader's
# own application settings, made on their behalf, by a tool they ran once.
# README.md discloses it in full and nothing on screen did, so somebody who
# ran ./install.sh and then pressed `o` had no reason to know it had happened.
TITLE_SETTINGS_NOTICE = (
    "One thing worth knowing: workmap just turned off Terminal's own window "
    "titles on its built-in profiles, so it can name windows after your "
    "projects instead. To put them back, open Terminal, then Settings, then "
    "Profiles, then the Window tab, and tick the boxes under Title."
)

# The rewrite outlives the process, so the record of having mentioned it has
# to as well. A per-process flag would say this again on every single run.
TOLD_MARKER = "told-about-title-settings"

_title_notice = ""


def ensure_titles() -> None:
    """Turn Terminal's own title bits off, and line up the notice once.

    Said once, because a paragraph repeated on every layout is a paragraph
    nobody reads. Said again if the marker cannot be written, because at that
    point we cannot show that we ever said it, and for a disclosure the honest
    direction to fail in is repeating it rather than dropping it.
    """
    global _title_notice
    terminal.ensure_title_settings()
    marker = audit.state_dir() / TOLD_MARKER
    try:
        if marker.exists():
            return
    except OSError:
        pass
    _title_notice = TITLE_SETTINGS_NOTICE
    try:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("", encoding="utf-8")
    except OSError:
        # Said anyway. See above.
        pass


def take_title_notice() -> str:
    """The notice, and nothing the next caller can say twice.

    Draining it here is what makes it once per run as well as once per
    machine: `organize_all` reaches `ensure_titles` through every project on
    the desk, and the reader needs one paragraph, not one per project.
    """
    global _title_notice
    said, _title_notice = _title_notice, ""
    return said


def stuck_words(result: dict) -> str:
    """What to tell the reader about windows that would not move, or "".

    One sentence, in one place, because `workmap organize` and the `o` and `O`
    keys all have to say the same thing and none of them can measure it: only
    the driver knows, and only after it has asked.

    It names macOS tiling because that is the cause measured on a real
    machine, and because the reader is holding the tool responsible until
    something tells them otherwise. It gives the way out first in the form
    they can do without leaving the keyboard they are at.
    """
    stuck = result.get("stuck") or 0
    if stuck <= 0:
        return ""
    one = stuck == 1
    return (f"macOS is holding {plural(stuck, 'window')} in place, so workmap "
            f"could not move {'it' if one else 'them'}. Drag "
            f"{'it out of its tile' if one else 'them out of their tiles'}, "
            f"or turn tiling off in System Settings, under Desktop and Dock.")


def focus_project(project: Project) -> None:
    if project.window_ids:
        terminal.focus_window(project.window_ids[0])


def ensure_project_profile(name: str, cfg: dict) -> str:
    """The colour this project is painted in, chosen and remembered once.

    The join between the settings file and the terminal driver, which is what
    this module is for. config.py holds the preference and terminal.py knows
    which colours the emulator actually has; neither is allowed to reach for
    the other, so the pairing happens here.
    """
    return remembered_profile(name, cfg, terminal.available_profile_names())


def paint_project(name: str, *, all_windows: bool = False,
                  projects: list[Project] | None = None) -> str | None:
    """Apply remembered profile.

    Default: paint the front tab only. No full desk scan, no profile-title
    rewrite. Those are what freeze Terminal when Shell → New Tab is open.
    Full project paint is opt-in for the TUI.

    The cheap path exists for shell wrappers that call `workmap paint`
    on every `cd` into a project. No such wrapper ships here.
    """
    cfg = load_config()
    profile = ensure_project_profile(name, cfg)
    if all_windows:
        scan = projects if projects is not None else build_projects()
        hit = next((p for p in scan if p.name == name), None)
        if hit and hit.window_ids:
            terminal.apply_profile(hit.window_ids, profile)
            return profile
    terminal.paint_front_window(profile)
    return profile


def organize_project(name: str, *, projects: list[Project] | None = None) -> dict:
    """Tile one project's windows as a group on screen."""
    ensure_titles()
    cfg = load_config()
    profile = ensure_project_profile(name, cfg)
    scan = projects if projects is not None else build_projects()
    hit = next((p for p in scan if p.name == name), None)
    if not hit or not hit.window_ids:
        return {"ok": False, "reason": "no Terminal windows", "merged": False, "windows": 0}

    titles: dict[int, str] = {}
    for s in hit.sessions:
        if s.window_id is None:
            continue
        titles[s.window_id] = f"{name} · {short_tool(s.label, s.kind)}"
    terminal.set_window_titles(titles)
    terminal.apply_profile(hit.window_ids, profile)
    ids = hit.window_ids

    left, top, right, bottom = _usable_desktop()
    placed = tile_windows_in_rect(ids, (left, top, right, bottom), front=True)
    return {
        "ok": True,
        "project": name,
        "merged": False,
        "windows": len(ids),
        "placed": placed,
        "stuck": len(ids) - placed,
        "mode": "tiled-group",
    }


def organize_all(*, projects: list[Project] | None = None) -> dict:
    """Give every project with Terminal windows its own screen region."""
    ensure_titles()
    scan = projects if projects is not None else build_projects()
    scan = [p for p in scan if p.window_ids]
    if not scan:
        return {"ok": False, "reason": "no Terminal windows", "projects": 0}

    titles: dict[int, str] = {}
    for p in scan:
        for s in p.sessions:
            if s.window_id is None:
                continue
            titles[s.window_id] = f"{p.name} · {short_tool(s.label, s.kind)}"
    terminal.set_window_titles(titles)

    left, top, right, bottom = _usable_desktop()
    width = right - left
    height = bottom - top
    n = len(scan)
    rows, cols = _grid_shape(n)
    cell_w = width // cols
    cell_h = height // rows

    placed = 0
    windows = 0
    moved = 0
    for i, p in enumerate(scan):
        terminal.apply_profile(p.window_ids, p.profile)
        row, col = i // cols, i % cols
        ids = list(p.window_ids)
        r = (
            left + col * cell_w + 3,
            top + row * cell_h + 3,
            left + (col + 1) * cell_w - 3,
            top + (row + 1) * cell_h - 3,
        )
        moved += tile_windows_in_rect(ids, r, front=(i == 0))
        windows += len(ids)
        placed += 1

    return {"ok": True, "projects": placed, "grid": f"{rows}x{cols}",
            "windows": windows, "placed": moved, "stuck": windows - moved}


def retitle_all(*, projects: list[Project] | None = None) -> int:
    """Rename every tracked Terminal window to: project · what."""
    ensure_titles()
    titles: dict[int, str] = {}
    for proj in (projects if projects is not None else build_projects()):
        for s in proj.sessions:
            if s.window_id is None:
                continue
            what = short_tool(s.label, s.kind)
            titles[s.window_id] = f"{proj.name} · {what}"
    terminal.set_window_titles(titles)
    return len(titles)


def retitle_project(name: str, *, projects: list[Project] | None = None) -> int:
    ensure_titles()
    titles: dict[int, str] = {}
    for proj in (projects if projects is not None else build_projects()):
        if proj.name != name:
            continue
        for s in proj.sessions:
            if s.window_id is None:
                continue
            what = short_tool(s.label, s.kind)
            titles[s.window_id] = f"{proj.name} · {what}"
    terminal.set_window_titles(titles)
    return len(titles)


def set_project_profile(name: str, profile: str, apply: bool = True, *,
                        projects: list[Project] | None = None) -> Project | None:
    cfg = load_config()
    cfg.setdefault("profiles", {})[name] = profile
    save_config(cfg)
    scan = projects if projects is not None else build_projects()
    hit = next((p for p in scan if p.name == name), None)
    if hit and apply:
        terminal.apply_profile(hit.window_ids, profile)
    return hit


def kill_sessions(sessions: list[Session], *, reason: str = "kill",
                  dry_run: bool = False) -> dict:
    """Kill exactly these sessions: the ones the caller already showed the user.

    This is the honest entry point: the confirmation prompt quotes a count and
    a size from a scan, and this kills that scan's pids. Re-scanning here (as
    the old kill_background did) meant you confirmed one set and killed another.

    Every call is written to the audit log, intent first and outcome after, so
    a kill that goes wrong can be reconstructed afterwards. It is the only
    place in the package that signals anything, which is what makes one log
    call enough.
    """
    pids: list[int] = []
    expected: dict[int, str] = {}
    targets: list[dict] = []
    for s in sessions:
        pids.extend(s.pids)
        expected.update(s.starts)
        for pid in s.pids:
            targets.append({"pid": pid, "cmd": s.cmds.get(pid, ""),
                            "label": s.label, "mb": s.mb})

    event_id = audit.record_intent(reason, targets, dry_run=dry_run)
    outcomes: list[dict] = []
    try:
        signaled = kill_pids(pids, expected, dry_run=dry_run, outcomes=outcomes)
    finally:
        audit.record_outcome(event_id, outcomes)
    return {
        "sessions": len(sessions),
        "pids": signaled,
        "mb": sum(s.mb for s in sessions),
        "dry_run": dry_run,
        "event_id": event_id,
        "outcomes": outcomes,
    }


def kill_background(
    project_name: str | None = None, *, projects: list[Project] | None = None,
    dry_run: bool = False,
) -> dict:
    """Kill orphaned processes that have no Terminal window.

    project_name=None → all projects. Pass `projects` to act on a scan you
    already have instead of paying for (and diverging from) a fresh one.
    """
    found = background_sessions(project_name, projects=projects)
    reason = f"orphans:{project_name}" if project_name else "orphans:all"
    return kill_sessions([s for _, s in found], reason=reason, dry_run=dry_run)


def stop_project_stack(name: str, *, projects: list[Project] | None = None,
                       dry_run: bool = False) -> dict:
    """Bring a project's servers down, then quit whatever it left behind.

    Servers are stopped by shelling out to `devstack`, which is optional. If
    it isn't installed we still quit the orphans, and say which half ran
    rather than reporting success for something that never happened.
    """
    stopped, reason = False, ""
    if dry_run:
        bg = kill_background(name, projects=projects, dry_run=True)
        return {"project": name, "servers_stopped": False,
                "reason": "dry run: devstack not called", "background": bg}
    try:
        proc = subprocess.run(
            ["devstack", "down", name],
            check=False, capture_output=True, text=True, timeout=60,
        )
        stopped = proc.returncode == 0
        if not stopped:
            # The other two reasons here are codes the desk translates before
            # anybody sees them. This one is shown as written, because when
            # there is output it is the tool's own diagnostic and that is the
            # useful thing. So the fallback has to read as English and must
            # not name a program the reader never installed: "devstack failed"
            # went on screen, in a sentence that had just avoided saying it.
            reason = (proc.stderr or proc.stdout
                      or "it exited without saying why").strip()
    except FileNotFoundError:
        reason = "devstack not installed"
    except subprocess.TimeoutExpired:
        reason = "devstack timed out"
    except OSError as exc:
        reason = str(exc)
    bg = kill_background(name, projects=projects)
    return {"project": name, "servers_stopped": stopped, "reason": reason,
            "background": bg}


def close_project_windows(name: str, *, projects: list[Project] | None = None) -> int:
    """Close Terminal windows belonging to a project. Returns count closed."""
    scan = projects if projects is not None else build_projects()
    hit = next((p for p in scan if p.name == name), None)
    if not hit or not hit.window_ids:
        return 0
    return terminal.close_windows(hit.window_ids)
