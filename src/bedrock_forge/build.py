"""Reusable build helpers (boxes, prisms, walls, stairs) for generators.

These operate on a :class:`~bedrock_forge.model.VoxelGrid` and are the shared
vocabulary used by every generator. All helpers are deterministic and bounds
checked (out-of-bounds writes are ignored, never panic).
"""

from __future__ import annotations

from typing import Iterable, Iterator

from .model import PaletteEntry, VoxelGrid, entry_from_block


def block(name: str, **states: object) -> PaletteEntry:
    return entry_from_block(name, states)


def fill_box(
    grid: VoxelGrid,
    x0: int, y0: int, z0: int,
    x1: int, y1: int, z1: int,
    block: str | PaletteEntry | None,
    states: dict[str, object] | None = None,
    layer: str = "primary",
) -> int:
    """Fill an axis-aligned box, inclusive min / exclusive max."""
    if block is None:
        idx = -1
    else:
        entry = block if isinstance(block, PaletteEntry) else block_from(block, states)
        idx = grid.palette_lookup(entry)
    for x in range(max(0, x0), min(grid.size[0], x1)):
        for y in range(max(0, y0), min(grid.size[1], y1)):
            for z in range(max(0, z0), min(grid.size[2], z1)):
                if layer == "primary":
                    grid.primary[grid.index(x, y, z)] = idx
                else:
                    grid.secondary[grid.index(x, y, z)] = idx
    return idx


def block_from(name: str, states: dict[str, object] | None = None) -> PaletteEntry:
    """Build a palette entry with catalog-resolved state tag types."""
    return entry_from_block(name, states)


def set_cell(grid: VoxelGrid, x: int, y: int, z: int,
             block: str | PaletteEntry | None,
             states: dict[str, object] | None = None,
             layer: str = "primary") -> None:
    if not grid.in_bounds(x, y, z):
        return
    if block is None:
        idx = -1
    else:
        entry = block if isinstance(block, PaletteEntry) else block_from(block, states)
        idx = grid.palette_lookup(entry)
    i = grid.index(x, y, z)
    if layer == "primary":
        grid.primary[i] = idx
    else:
        grid.secondary[i] = idx


def hollow_box(
    grid: VoxelGrid,
    x0: int, y0: int, z0: int,
    x1: int, y1: int, z1: int,
    block: str | PaletteEntry,
    states: dict[str, object] | None = None,
) -> int:
    """Walls + floor + ceiling of a box (interior left as-is)."""
    entry = block if isinstance(block, PaletteEntry) else block_from(block, states)
    idx = grid.palette_lookup(entry)
    for x in range(max(0, x0), min(grid.size[0], x1)):
        for y in range(max(0, y0), min(grid.size[1], y1)):
            for z in range(max(0, z0), min(grid.size[2], z1)):
                on_shell = (
                    x in (x0, x1 - 1) or y in (y0, y1 - 1) or z in (z0, z1 - 1)
                )
                if on_shell:
                    grid.primary[grid.index(x, y, z)] = idx
    return idx


def column(grid: VoxelGrid, x: int, z: int, y0: int, y1: int,
           block: str | PaletteEntry, states: dict[str, object] | None = None) -> None:
    for y in range(y0, y1):
        set_cell(grid, x, y, z, block, states)


def line(
    grid: VoxelGrid,
    p0: tuple[int, int, int],
    p1: tuple[int, int, int],
    block: str | PaletteEntry,
    states: dict[str, object] | None = None,
) -> None:
    """Bresenham-ish line between two integer points."""
    x0, y0, z0 = p0
    x1, y1, z1 = p1
    dx, dy, dz = abs(x1 - x0), abs(y1 - y0), abs(z1 - z0)
    sx = 1 if x0 < x1 else -1
    sy = 1 if y0 < y1 else -1
    sz = 1 if z0 < z1 else -1
    x, y, z = x0, y0, z0
    if dx >= dy and dx >= dz:
        err1 = dy * 2 - dx
        err2 = dz * 2 - dx
        while x != x1:
            set_cell(grid, x, y, z, block, states)
            if err1 > 0:
                y += sy
                err1 -= dx * 2
            if err2 > 0:
                z += sz
                err2 -= dx * 2
            err1 += dy * 2
            err2 += dz * 2
            x += sx
    elif dy >= dx and dy >= dz:
        err1 = dx * 2 - dy
        err2 = dz * 2 - dy
        while y != y1:
            set_cell(grid, x, y, z, block, states)
            if err1 > 0:
                x += sx
                err1 -= dy * 2
            if err2 > 0:
                z += sz
                err2 -= dy * 2
            err1 += dx * 2
            err2 += dz * 2
            y += sy
    else:
        err1 = dy * 2 - dz
        err2 = dx * 2 - dz
        while z != z1:
            set_cell(grid, x, y, z, block, states)
            if err1 > 0:
                y += sy
                err1 -= dz * 2
            if err2 > 0:
                x += sx
                err2 -= dz * 2
            err1 += dy * 2
            err2 += dx * 2
            z += sz
    set_cell(grid, x1, y1, z1, block, states)


def prism(
    grid: VoxelGrid,
    x0: int, z0: int, x1: int, z1: int,
    y0: int, y1: int,
    block: str | PaletteEntry,
    states: dict[str, object] | None = None,
) -> None:
    fill_box(grid, x0, y0, z0, x1, y1, z1, block, states)


def replace_region(
    grid: VoxelGrid,
    x0: int, y0: int, z0: int,
    x1: int, y1: int, z1: int,
    old: str,
    new: str,
    new_states: dict[str, object] | None = None,
) -> int:
    """Replace all ``old`` blocks in a region with ``new``; return count."""
    count = 0
    for x in range(max(0, x0), min(grid.size[0], x1)):
        for y in range(max(0, y0), min(grid.size[1], y1)):
            for z in range(max(0, z0), min(grid.size[2], z1)):
                e = grid.get_block(x, y, z)
                if e is not None and e.name == old:
                    set_cell(grid, x, y, z, new, new_states)
                    count += 1
    return count


def iterate_region(
    x0: int, y0: int, z0: int, x1: int, y1: int, z1: int
) -> Iterator[tuple[int, int, int]]:
    for x in range(x0, x1):
        for y in range(y0, y1):
            for z in range(z0, z1):
                yield (x, y, z)


__all__ = [
    "block", "block_from", "fill_box", "set_cell", "hollow_box", "column",
    "line", "prism", "replace_region", "iterate_region",
]
