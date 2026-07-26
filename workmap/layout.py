"""Screen geometry for `organize`: how to divide the desktop into regions.

Pure arithmetic plus one call into the terminal driver to place windows."""
from __future__ import annotations

from . import terminal


def _usable_desktop() -> tuple[int, int, int, int]:
    """left, top, right, bottom — leaves room for menu bar + dock."""
    x1, y1, x2, y2 = terminal.desktop_bounds()
    return x1 + 6, y1 + 28, x2 - 6, y2 - 56


def _grid_shape(n: int) -> tuple[int, int]:
    if n <= 1:
        return 1, 1
    if n == 2:
        return 1, 2
    if n <= 4:
        return 2, 2
    if n <= 6:
        return 2, 3
    cols = 3 if n <= 9 else 4
    rows = (n + cols - 1) // cols
    return rows, cols


def tile_windows_in_rect(
    window_ids: list[int],
    rect: tuple[int, int, int, int],
    *,
    front: bool = True,
) -> None:
    """Tile windows inside (left, top, right, bottom)."""
    if not window_ids:
        return
    left, top, right, bottom = rect
    width = max(320, right - left)
    height = max(240, bottom - top)
    rows, cols = _grid_shape(len(window_ids))
    cell_w, cell_h = width // cols, height // rows
    gap = 4
    placements = []
    for i, wid in enumerate(window_ids):
        row, col = i // cols, i % cols
        placements.append((wid, (
            left + col * cell_w + gap,
            top + row * cell_h + gap,
            left + (col + 1) * cell_w - gap,
            top + (row + 1) * cell_h - gap,
        )))
    terminal.place_windows(placements, front_first=front)


def gather_windows(window_ids: list[int]) -> None:
    """Legacy helper: tile across the full usable desktop."""
    left, top, right, bottom = _usable_desktop()
    tile_windows_in_rect(window_ids, (left, top, right, bottom), front=True)
