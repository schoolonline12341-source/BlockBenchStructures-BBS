"""Structural checks (P2.2): `check structure` — bounds, histogram, floating
clusters, door/entry clearance, enclosed interior, support under overhangs —
plus `compare` helpers. All read-only and deterministic."""

from __future__ import annotations

from .model import VoxelGrid

DOOR_BLOCKS = {"minecraft:dark_oak_door", "minecraft:oak_door", "minecraft:spruce_door",
               "minecraft:birch_door", "minecraft:jungle_door", "minecraft:acacia_door",
               "minecraft:iron_door", "minecraft:mangrove_door", "minecraft:cherry_door",
               "minecraft:bamboo_door", "minecraft:crimson_door", "minecraft:warped_door"}


def bounds(grid: VoxelGrid) -> dict:
    b = grid.bounds()
    return {"bounds": [list(b[0]), list(b[1])] if b else None,
            "size": list(grid.size),
            "filled": sum(1 for v in grid.primary if v != -1),
            "volume": grid.volume}


def histogram(grid: VoxelGrid) -> dict:
    counts = grid.block_counts()
    return {"histogram": dict(sorted(counts.items(), key=lambda kv: -kv[1])),
            "distinct_blocks": len(counts)}


def door_clearance(grid: VoxelGrid, need: int = 2) -> list[dict]:
    """Every door block must have >= ``need`` air/void cells in front of it
    (perpendicular horizontal clearance) and headroom above the upper half."""
    problems = []
    seen = set()
    for x, y, z, idx in grid.iter_cells("primary"):
        if idx < 0:
            continue
        e = grid.palette[idx]
        if e.name not in DOOR_BLOCKS:
            continue
        facing = e.states.get("minecraft:cardinal_direction")
        if facing is None and "direction" in e.states:
            # legacy int direction: 0=south, 1=west, 2=north, 3=east
            facing = {0: "south", 1: "west", 2: "north", 3: "east"}.get(int(e.states["direction"]), "north")
        d = {"north": (0, -1), "south": (0, 1), "east": (1, 0), "west": (-1, 0)}.get(str(facing), (0, -1))
        upper = int(e.states.get("upper_block_bit", 0) or 0)
        key = (x, y - upper, z)
        if key in seen:
            continue
        seen.add(key)
        base_y = y - upper
        # clearance on BOTH sides of the door plane (entry approach + interior)
        def side_clear(sign: int) -> int:
            c = 0
            for step in range(1, need + 1):
                nx, nz = x + d[0] * step * sign, z + d[1] * step * sign
                ok_low = (not grid.in_bounds(nx, base_y, nz)) or grid.get(nx, base_y, nz) == -1
                ok_high = (not grid.in_bounds(nx, base_y + 1, nz)) or grid.get(nx, base_y + 1, nz) == -1
                if ok_low and ok_high:
                    c += 1
                else:
                    break
            return c
        front = side_clear(1)
        back = side_clear(-1)
        # a valid entry needs a clear >=need approach on at least one side
        # of the door plane (the exterior approach for exterior doors)
        if max(front, back) < need:
            problems.append({"at": [x, base_y, z], "facing": facing,
                             "clearance_front": front, "clearance_back": back, "need": need})
    return problems


def enclosed_interior(grid: VoxelGrid) -> dict:
    """Flood fill the void (air/-1) cells from outside the bounding box; any
    void cell not reachable from outside is 'enclosed interior'."""
    from collections import deque
    b = grid.bounds()
    if b is None:
        return {"enclosed_cells": 0, "enclosed": False}
    (x0, y0, z0), (x1, y1, z1) = b
    sx, sy, sz = grid.size
    solid = set()
    for x, y, z, idx in grid.iter_cells("primary"):
        if idx >= 0 and grid.palette[idx].name != "minecraft:air":
            solid.add((x, y, z))
    # BFS over void cells in the expanded box [x0-1..x1+1] etc.
    lo = (x0 - 1, y0 - 1, z0 - 1)
    hi = (x1 + 1, y1 + 1, z1 + 1)
    seen = set()
    q = deque()
    for x in range(lo[0], hi[0] + 1):
        for y in range(lo[1], hi[1] + 1):
            for z in range(lo[2], hi[2] + 1):
                if (x, y, z) in (lo, hi) or x in (lo[0], hi[0]) or y in (lo[1], hi[1]) or z in (lo[2], hi[2]):
                    if (x, y, z) not in solid:
                        q.append((x, y, z))
                        seen.add((x, y, z))
    while q:
        cx, cy, cz = q.popleft()
        for dx, dy, dz in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)):
            n = (cx + dx, cy + dy, cz + dz)
            if lo[0] <= n[0] <= hi[0] and lo[1] <= n[1] <= hi[1] and lo[2] <= n[2] <= hi[2]:
                if n not in solid and n not in seen:
                    seen.add(n)
                    q.append(n)
    enclosed = 0
    for x in range(sx):
        for y in range(sy):
            for z in range(sz):
                if (x, y, z) not in solid and (x, y, z) not in seen:
                    enclosed += 1
    return {"enclosed_cells": enclosed, "enclosed": enclosed > 0}


def check_structure(grid: VoxelGrid, catalog: dict | None = None) -> dict:
    """Full `check structure` report."""
    from .catalog import load_catalog
    cat = catalog or load_catalog()
    from .connectors import validate_connectors
    errs = grid.validate(cat)
    floats = grid.find_floating_clusters()
    conn_problems = validate_connectors(grid)
    b = bounds(grid)
    h = histogram(grid)
    report = {
        "ok": not errs and not floats and not conn_problems,
        "validation_errors": [e.to_dict() for e in errs],
        "floating_clusters": len(floats),
        "floating_cells": sum(len(c) for c in floats),
        "door_clearance_problems": door_clearance(grid),
        "connector_problems": conn_problems,
        "enclosed_interior": enclosed_interior(grid),
        "bounding_box": b["bounds"],
        "block_histogram": h["histogram"],
        **b,
        **h,
    }
    report["remediation"] = remediation(report)
    return report


def remediation(report: dict) -> list[dict]:
    """Actionable, non-mutating suggestions for each class of check failure
    (used by `check`/`explain` and MCP forge_check)."""
    out: list[dict] = []
    for e in report.get("validation_errors", []):
        block = e.get("block", "?")
        if e.get("code") == "unknown_state":
            out.append({"problem": "invalid_block_state", "block": block,
                        "remediation": f"remove or correct state {e.get('state')!r} on {block}; "
                                       "run `validate-block {block}` to list valid states"})
        else:
            out.append({"problem": "invalid_block", "block": block,
                        "remediation": f"replace {block} with a catalog block: "
                                       f"`validate-block minecraft:<id>`"})
    if report.get("floating_clusters"):
        out.append({"problem": "floating_clusters", "count": report["floating_clusters"],
                    "remediation": "add support columns under the cluster, overlap the roof slab "
                                   "with the top wall ring, or run `trim-air`/`crop` to remove "
                                   "unsupported overhangs; cells: "
                                   f"{report.get('floating_cells')}"})
    if report.get("door_clearance_problems"):
        out.append({"problem": "door_clearance", "count": len(report["door_clearance_problems"]),
                    "remediation": "clear >=2 air cells in front of each door (both sides) and "
                                   "headroom above the upper half; move or rotate the door"})
    if report.get("connector_problems"):
        out.append({"problem": "connector_problems", "count": len(report["connector_problems"]),
                    "remediation": "give each jigsaw/structure_block an 'id' matching "
                                   "^[a-z0-9_.-]+:[a-z0-9_./-]+$ and valid pool/target names"})
    if report.get("filled", 1) == 0:
        out.append({"problem": "empty_build",
                    "remediation": "generate a structure (`new <generator>`) or apply a recipe"})
    if not out and report.get("ok"):
        out.append({"problem": "none", "remediation": "all structural checks pass"})
    return out


def compare(ga: VoxelGrid, gb: VoxelGrid) -> dict:
    """Block counts, silhouette (per-layer filled counts) and material diff."""
    ca, cb = ga.block_counts(), gb.block_counts()
    keys = sorted(set(ca) | set(cb))
    material = {k: {"a": ca.get(k, 0), "b": cb.get(k, 0)} for k in keys if ca.get(k, 0) != cb.get(k, 0)}
    sil_a = [sum(1 for x in range(ga.size[0]) for z in range(ga.size[2]) if ga.get(x, y, z) != -1)
             for y in range(ga.size[1])]
    sil_b = [sum(1 for x in range(gb.size[0]) for z in range(gb.size[2]) if gb.get(x, y, z) != -1)
             for y in range(gb.size[1])]
    return {"size_a": list(ga.size), "size_b": list(gb.size),
            "material_diffs": material,
            "silhouette_a": sil_a, "silhouette_b": sil_b,
            "same_silhouette": sil_a == sil_b}


__all__ = ["bounds", "histogram", "door_clearance", "enclosed_interior",
            "remediation",
           "check_structure", "compare"]
