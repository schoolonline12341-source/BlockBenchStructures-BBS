"""Editing primitives (the shared build grammar).

Every primitive is a pure function on :class:`VoxelGrid`, deterministic and
bounds-checked (out-of-bounds writes are ignored, never panic). The **one
executor** (`Session.apply_batch`) routes CLI, REPL, batch scripts and MCP
through these, so semantics cannot drift.
"""

from __future__ import annotations

import math
import random

from .build import block_from, fill_box, set_cell
from .model import PaletteEntry, VoxelGrid


def _entry(grid: VoxelGrid, block: str | PaletteEntry | None,
           states: dict[str, object] | None) -> int:
    if block is None:
        return -1
    e = block if isinstance(block, PaletteEntry) else block_from(block, states)
    return grid.palette_lookup(e)


def box(grid: VoxelGrid, mn: tuple[int, int, int], mx: tuple[int, int, int],
        block: str | None, states: dict | None = None) -> int:
    """Solid axis-aligned box, inclusive min / exclusive max."""
    return fill_box(grid, mn[0], mn[1], mn[2], mx[0], mx[1], mx[2], block, states)


def hollow_box(grid: VoxelGrid, mn, mx, block: str, states: dict | None = None) -> int:
    from .build import hollow_box as _hb
    return _hb(grid, mn[0], mn[1], mn[2], mx[0], mx[1], mx[2], block, states)


def line(grid: VoxelGrid, p0: tuple[int, int, int], p1: tuple[int, int, int],
         block: str | None, states: dict | None = None) -> int:
    """3D line (Bresenham-style sampling) between two points."""
    idx = _entry(grid, block, states)
    x0, y0, z0 = p0
    x1, y1, z1 = p1
    n = max(abs(x1 - x0), abs(y1 - y0), abs(z1 - z0), 1)
    for i in range(n + 1):
        t = i / n
        x, y, z = round(x0 + (x1 - x0) * t), round(y0 + (y1 - y0) * t), round(z0 + (z1 - z0) * t)
        if grid.in_bounds(x, y, z):
            grid.primary[grid.index(x, y, z)] = idx
    return idx


def plane(grid: VoxelGrid, mn, mx, axis: str, block: str | None,
          states: dict | None = None) -> int:
    """Filled plane perpendicular to ``axis`` ('x'/'y'/'z') within min/max."""
    idx = _entry(grid, block, states)
    a = {"x": 0, "y": 1, "z": 2}[axis]
    lo, hi = mn[a], mx[a]
    mid = lo  # plane at the min coordinate along the axis
    for x in range(max(0, mn[0]), min(grid.size[0], mx[0])):
        for y in range(max(0, mn[1]), min(grid.size[1], mx[1])):
            for z in range(max(0, mn[2]), min(grid.size[2], mx[2])):
                p = (x, y, z)
                if p[a] == mid and grid.in_bounds(x, y, z):
                    grid.primary[grid.index(x, y, z)] = idx
    return idx


def cylinder(grid: VoxelGrid, cx: int, cz: int, y0: int, y1: int, radius: float,
             block: str | None, states: dict | None = None, axis: str = "y") -> int:
    """Cylinder along ``axis`` centered at (cx, cz) (y-axis) or similar."""
    idx = _entry(grid, block, states)
    r2 = radius * radius
    if axis == "y":
        for x in range(max(0, int(cx - radius)), min(grid.size[0], int(cx + radius) + 1)):
            for z in range(max(0, int(cz - radius)), min(grid.size[2], int(cz + radius) + 1)):
                if (x - cx) ** 2 + (z - cz) ** 2 <= r2:
                    for y in range(max(0, y0), min(grid.size[1], y1)):
                        grid.primary[grid.index(x, y, z)] = idx
    elif axis == "x":
        for y in range(max(0, int(cx - radius)), min(grid.size[1], int(cx + radius) + 1)):
            for z in range(max(0, int(cz - radius)), min(grid.size[2], int(cz + radius) + 1)):
                if (y - cx) ** 2 + (z - cz) ** 2 <= r2:
                    for x in range(max(0, y0), min(grid.size[0], y1)):
                        grid.primary[grid.index(x, y, z)] = idx
    else:
        for x in range(max(0, int(cx - radius)), min(grid.size[0], int(cx + radius) + 1)):
            for y in range(max(0, int(cz - radius)), min(grid.size[1], int(cz + radius) + 1)):
                if (x - cx) ** 2 + (y - cz) ** 2 <= r2:
                    for z in range(max(0, y0), min(grid.size[0], y1)):
                        grid.primary[grid.index(x, y, z)] = idx
    return idx


def sphere(grid: VoxelGrid, center: tuple[int, int, int], radius: float,
           block: str | None, states: dict | None = None, hollow: bool = False) -> int:
    idx = _entry(grid, block, states)
    cx, cy, cz = center
    r2 = radius * radius
    inner = (radius - 1) ** 2 if hollow else -1.0
    for x in range(max(0, int(cx - radius)), min(grid.size[0], int(cx + radius) + 1)):
        for y in range(max(0, int(cy - radius)), min(grid.size[1], int(cy + radius) + 1)):
            for z in range(max(0, int(cz - radius)), min(grid.size[2], int(cz + radius) + 1)):
                d2 = (x - cx) ** 2 + (y - cy) ** 2 + (z - cz) ** 2
                if d2 <= r2 and d2 >= inner:
                    grid.primary[grid.index(x, y, z)] = idx
    return idx


def stairs(grid: VoxelGrid, mn, mx, block: str, facing: int = 0,
           upside_down: bool = False, states: dict | None = None) -> int:
    """Stair run filling the box: step height grows along +x (or +z if depth>width).

    ``facing`` is weirdo_direction 0=E,1=W,2=S,3=N (the way the stair ascends).
    """
    base = dict(states or {})
    base["weirdo_direction"] = facing
    base["upside_down_bit"] = 1 if upside_down else 0
    idx = _entry(grid, block, base)
    x0, y0, z0 = mn
    x1, y1, z1 = mx
    run_x = x1 - x0
    run_z = z1 - z0
    horizontal = run_x if run_x >= run_z else run_z
    steps = max(1, horizontal)
    for x in range(max(0, x0), min(grid.size[0], x1)):
        for z in range(max(0, z0), min(grid.size[2], z1)):
            along = (x - x0) if run_x >= run_z else (z - z0)
            h = min(y1 - y0, 1 + (along * (y1 - y0)) // steps)
            for y in range(max(0, y0), min(grid.size[1], y0 + h)):
                grid.primary[grid.index(x, y, z)] = idx
    return idx


def slab(grid: VoxelGrid, mn, mx, block: str, upper: bool = False,
         states: dict | None = None) -> int:
    """Single-block-thick slab layer at the bottom (or top) of the region."""
    base = dict(states or {})
    base["minecraft:vertical_half"] = "top" if upper else "bottom"
    y = (mx[1] - 1) if upper else mn[1]
    idx = _entry(grid, block, base)
    for x in range(max(0, mn[0]), min(grid.size[0], mx[0])):
        for z in range(max(0, mn[2]), min(grid.size[2], mx[2])):
            if grid.in_bounds(x, y, z):
                grid.primary[grid.index(x, y, z)] = idx
    return idx


def wall(grid: VoxelGrid, p0: tuple[int, int, int], p1: tuple[int, int, int],
         height: int, block: str, states: dict | None = None) -> int:
    """Vertical wall along the line p0->p1, ``height`` blocks tall from min y."""
    idx = _entry(grid, block, states)
    x0, y0, z0 = p0
    x1, _, z1 = p1
    n = max(abs(x1 - x0), abs(z1 - z0), 1)
    for i in range(n + 1):
        t = i / n
        x, z = round(x0 + (x1 - x0) * t), round(z0 + (z1 - z0) * t)
        for dy in range(max(0, height)):
            y = y0 + dy
            if grid.in_bounds(x, y, z):
                grid.primary[grid.index(x, y, z)] = idx
    return idx


def rotated_box(grid: VoxelGrid, center: tuple[int, int, int], size: tuple[int, int, int],
                quarter_turns: int, block: str, states: dict | None = None) -> int:
    """Axis-aligned box rotated about the Y axis through ``center`` by
    ``quarter_turns`` * 90° (the only rotations that keep a voxel box exact)."""
    q = quarter_turns % 4
    sx, sy, sz = size
    if q % 2 == 1:
        sx, sz = sz, sx
    hx, hz = sx // 2, sz // 2
    mn = (center[0] - hx, center[1] - sy // 2, center[2] - hz)
    mx = (mn[0] + sx, mn[1] + sy, mn[2] + sz)
    return box(grid, mn, mx, block, states)


def extrude(grid: VoxelGrid, profile: list[list[int]], y0: int, y1: int,
            block: str, states: dict | None = None) -> int:
    """Extrude a 2D profile (list of [x, z] cells) from y0 (inclusive) to y1 (exclusive)."""
    idx = _entry(grid, block, states)
    for x, z in profile:
        for y in range(max(0, y0), min(grid.size[1], y1)):
            if grid.in_bounds(x, y, z):
                grid.primary[grid.index(x, y, z)] = idx
    return idx


def copy_region(grid: VoxelGrid, src_min, src_max, dst_min) -> int:
    """Copy a region to a new location inside the same grid (paste)."""
    moved = 0
    dx, dy, dz = dst_min[0] - src_min[0], dst_min[1] - src_min[1], dst_min[2] - src_min[2]
    for x in range(max(0, src_min[0]), min(grid.size[0], src_max[0])):
        for y in range(max(0, src_min[1]), min(grid.size[1], src_max[1])):
            for z in range(max(0, src_min[2]), min(grid.size[2], src_max[2])):
                nx, ny, nz = x + dx, y + dy, z + dz
                if grid.in_bounds(nx, ny, nz):
                    i, j = grid.index(x, y, z), grid.index(nx, ny, nz)
                    grid.primary[j] = grid.primary[i]
                    grid.secondary[j] = grid.secondary[i]
                    moved += 1
    return moved


def array_repeat(grid: VoxelGrid, src_min, src_max, offset: tuple[int, int, int],
                 count: int) -> int:
    """Repeat a region ``count`` times along ``offset`` (array/repeat)."""
    total = 0
    for k in range(count):
        dst = (src_min[0] + offset[0] * k, src_min[1] + offset[1] * k, src_min[2] + offset[2] * k)
        total += copy_region(grid, src_min, src_max, dst)
    return total


def _value_noise(seed: int, x: int, y: int, z: int) -> float:
    """Deterministic smooth-ish value noise in [0, 1)."""
    rng = random.Random(f"{seed}:{x}:{y}:{z}")
    return rng.random()


def noise_terrain(grid: VoxelGrid, mn, mx, block: str, seed: int = 0,
                  threshold: float = 0.5, base: str | None = None,
                  states: dict | None = None) -> int:
    """Fill the region with ``block`` where value noise exceeds ``threshold``;
    cells below threshold get ``base`` (or void when None)."""
    placed = 0
    for x in range(max(0, mn[0]), min(grid.size[0], mx[0])):
        for y in range(max(0, mn[1]), min(grid.size[1], mx[1])):
            for z in range(max(0, mn[2]), min(grid.size[2], mx[2])):
                v = (_value_noise(seed, x, y, z) + _value_noise(seed, x // 4, y // 4, z // 4)) / 2
                if v >= threshold:
                    set_cell(grid, x, y, z, block, states)
                    placed += 1
                elif base is not None:
                    set_cell(grid, x, y, z, base, states)
    return placed


# ---------------------------------------------------------------------------
# Mask filtering (block type / region / height / noise) on set/replace/fill/copy
# ---------------------------------------------------------------------------

def mask_matches(grid: VoxelGrid, x: int, y: int, z: int, mask: dict | None) -> bool:
    """Return True if cell (x,y,z) passes the mask (None/empty mask = all pass)."""
    if not mask:
        return True
    if "block" in mask:
        e = grid.get_block(x, y, z)
        if e is None or e.name != mask["block"]:
            return False
    if "region" in mask:
        r = mask["region"]
        mn, mx = r["min"], r["max"]
        if not (mn[0] <= x < mx[0] and mn[1] <= y < mx[1] and mn[2] <= z < mx[2]):
            return False
    if "height" in mask:
        h = mask["height"]
        if not (h[0] <= y <= h[1]):
            return False
    if "noise" in mask:
        n = mask["noise"]
        v = (_value_noise(int(n.get("seed", 0)), x, y, z) + _value_noise(int(n.get("seed", 0)), x // 4, y // 4, z // 4)) / 2
        if v < float(n.get("threshold", 0.5)):
            return False
    return True


def masked_fill(grid: VoxelGrid, mn, mx, block, states, mask: dict | None) -> int:
    """fill_box but only on cells passing the mask."""
    placed = 0
    idx = _entry(grid, block, states)
    for x in range(max(0, mn[0]), min(grid.size[0], mx[0])):
        for y in range(max(0, mn[1]), min(grid.size[1], mx[1])):
            for z in range(max(0, mn[2]), min(grid.size[2], mx[2])):
                if mask_matches(grid, x, y, z, mask):
                    grid.primary[grid.index(x, y, z)] = idx
                    placed += 1
    return placed


def masked_replace(grid: VoxelGrid, mn, mx, old: str, new: str, states, mask) -> int:
    from .build import replace_region
    if not mask:
        return replace_region(grid, mn[0], mn[1], mn[2], mx[0], mx[1], mx[2], old, new, states)
    changed = 0
    new_idx = _entry(grid, new, states)
    for x in range(max(0, mn[0]), min(grid.size[0], mx[0])):
        for y in range(max(0, mn[1]), min(grid.size[1], mx[1])):
            for z in range(max(0, mn[2]), min(grid.size[2], mx[2])):
                e = grid.get_block(x, y, z)
                if e is not None and e.name == old and mask_matches(grid, x, y, z, mask):
                    grid.primary[grid.index(x, y, z)] = new_idx
                    changed += 1
    return changed


def masked_set(grid: VoxelGrid, x, y, z, block, states, mask) -> bool:
    if not grid.in_bounds(x, y, z):
        return False
    if not mask_matches(grid, x, y, z, mask):
        return False
    set_cell(grid, x, y, z, block, states)
    return True


__all__ = [
    "box", "hollow_box", "line", "plane", "cylinder", "sphere", "stairs", "slab",
    "wall", "rotated_box", "extrude", "copy_region", "array_repeat", "noise_terrain",
    "mask_matches", "masked_fill", "masked_replace", "masked_set",
]
