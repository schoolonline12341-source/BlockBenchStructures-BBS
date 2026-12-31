"""High-level composable building generators (Phase 3).

``barn``, ``lighthouse`` and ``market-stall`` are compositions of the shared
parts in :mod:`bedrock_forge.generators.parts` plus the low-level builders in
:mod:`bedrock_forge.build` — no hardcoded showcase special cases in the core
engine. All are deterministic for a fixed ``seed`` and parameter bounds, and
all pass the structural checks (zero floating clusters, door clearance).
"""

from __future__ import annotations

import random

from ..build import fill_box, hollow_box, set_cell
from ..model import VoxelGrid
from . import parts

STAIR = lambda d: {"minecraft:corner": "none", "upside_down_bit": 0, "weirdo_direction": d}  # noqa: E731
DOOR_S = {"minecraft:cardinal_direction": "south", "upper_block_bit": 0, "door_hinge_bit": 0, "open_bit": 0}
PANE = None  # plain glass has no connection states
FENCE = parts._fence()
LANTERN_HANG = {"hanging": 1}
LANTERN_SIT = {"hanging": 0}


def _pad_and_path(grid: VoxelGrid, rng: random.Random, width: int, depth: int, cx: int, hz0: int) -> None:
    parts.terrain_pad(grid, rng, width, depth)
    parts.gravel_path(grid, rng, cx, hz0)


def generate_barn(width: int = 22, depth: int = 12, seed: int = 42, **_kw) -> VoxelGrid:
    """Gable-roofed barn: plank walls, ceiling slab, stepped stair roof, big door."""
    w, d = max(16, int(width)), max(12, int(depth))
    h = 17
    g = VoxelGrid.new((w, h, d), fill=-1)
    rng = random.Random(int(seed))
    cx = w // 2
    x0, x1 = 4, w - 5          # wall columns (inclusive)
    z0, z1 = 3, d - 4
    _pad_and_path(g, rng, w, d, cx, z0)
    # walls y=2..9 with floor (y=2) and top ring (y=9) — full slabs, all supported
    hollow_box(g, x0, 2, z0, x1 + 1, 10, z1 + 1, "minecraft:spruce_planks")
    # ceiling slab overlapping the top ring (y=9)
    fill_box(g, x0 - 1, 9, z0 - 1, x1 + 2, 10, z1 + 2, "minecraft:dark_oak_planks")
    # stepped stair roof on the slab
    fill_box(g, x0 - 1, 10, z0 - 1, x1 + 2, 16, z1 + 2, "minecraft:spruce_stairs", STAIR(2))
    # big double door on the front wall, facing south
    for dx in (-1, 0):
        set_cell(g, cx + dx, 3, z0, "minecraft:dark_oak_door", dict(DOOR_S))
        set_cell(g, cx + dx, 4, z0, "minecraft:dark_oak_door", {**DOOR_S, "upper_block_bit": 1})
    # windows on the long walls
    for z in (z0 + 2, z1 - 2):
        set_cell(g, x0, 6, z, "minecraft:glass", PANE)
        set_cell(g, x1, 6, z, "minecraft:glass", PANE)
    # loft posts on a 3-spaced grid + loft slab (posts carry it to the floor)
    for px in range(x0 + 1, x1, 2):
        for pz in range(z0 + 1, z1, 2):
            for y in range(3, 10):  # posts run all the way up into the ceiling slab
                set_cell(g, px, y, pz, "minecraft:oak_log", {"pillar_axis": "y"})
    fill_box(g, x0 + 1, 6, z0 + 1, x1, 7, z1, "minecraft:dark_oak_planks")
    # hay bales on the floor and on the loft
    for _ in range(4):
        set_cell(g, rng.randint(x0 + 2, x1 - 2), 3, rng.randint(z0 + 2, z1 - 2),
                 "minecraft:hay_block", {"pillar_axis": "y"})
    set_cell(g, cx, 7, (z0 + z1) // 2, "minecraft:hay_block", {"pillar_axis": "y"})
    # lantern on a barrel inside
    set_cell(g, cx, 3, (z0 + z1) // 2, "minecraft:barrel")
    set_cell(g, cx, 4, (z0 + z1) // 2, "minecraft:lantern", LANTERN_SIT)
    # yard fence + lantern post
    for x in range(1, w - 1, 3):
        set_cell(g, x, 2, 1, "minecraft:oak_fence", FENCE)
    set_cell(g, 2, 2, 2, "minecraft:oak_fence", FENCE)
    set_cell(g, 2, 3, 2, "minecraft:lantern", LANTERN_HANG)
    return g


def generate_lighthouse(width: int = 16, depth: int = 16, seed: int = 42, **_kw) -> VoxelGrid:
    """Square stone lighthouse tower with gallery, lamp room, conical stair roof."""
    w, d = max(12, int(width)), max(12, int(depth))
    h = 24
    g = VoxelGrid.new((w, h, d), fill=-1)
    rng = random.Random(int(seed))
    cx, cz = w // 2, d // 2
    x0, x1 = cx - 2, cx + 2
    z0, z1 = cz - 2, cz + 2
    _pad_and_path(g, rng, w, d, cx, z0)
    # hollow stone tower y=2..14 (floor y=2, top ring y=14)
    hollow_box(g, x0, 2, z0, x1 + 1, 15, z1 + 1, "minecraft:stone_bricks")
    # gallery slab overlapping the top ring
    fill_box(g, x0 - 1, 14, z0 - 1, x1 + 2, 15, z1 + 2, "minecraft:dark_oak_planks")
    # lamp room: glass walls y=15..16 on the gallery
    hollow_box(g, x0 - 1, 15, z0 - 1, x1 + 2, 17, z1 + 2, "minecraft:glass", PANE)
    # lamp on a support in the middle of the lamp room
    set_cell(g, cx, 15, cz, "minecraft:oak_fence", FENCE)
    set_cell(g, cx, 16, cz, "minecraft:lantern", LANTERN_SIT)
    # conical stair roof
    for i, half in enumerate(range(4, -1, -1)):
        y = 17 + i
        fill_box(g, cx - half, y, cz - half, cx + half + 1, y + 1, cz + half + 1,
                 "minecraft:spruce_stairs", STAIR(2))
    # door at the base facing south
    set_cell(g, cx, 3, z0, "minecraft:dark_oak_door", dict(DOOR_S))
    set_cell(g, cx, 4, z0, "minecraft:dark_oak_door", {**DOOR_S, "upper_block_bit": 1})
    # windows up the shaft
    for y in (6, 9, 12):
        set_cell(g, cx, y, z0, "minecraft:glass", PANE)
    # yard fence
    for x in range(1, w - 1, 2):
        set_cell(g, x, 2, 1, "minecraft:oak_fence", FENCE)
    return g


def generate_market_stall(width: int = 18, depth: int = 12, seed: int = 42, **_kw) -> VoxelGrid:
    """Open market stall: posts carrying a flat roof, counter, awning, goods."""
    w, d = max(14, int(width)), max(10, int(depth))
    h = 11
    g = VoxelGrid.new((w, h, d), fill=-1)
    rng = random.Random(int(seed))
    x0, x1 = 3, w - 4
    z0, z1 = 3, d - 4
    cx = w // 2
    _pad_and_path(g, rng, w, d, cx, z0)
    # full-height posts on a 2-spaced x grid at front/mid/back rows carry the roof
    post_xs = sorted(set(list(range(x0, x1, 2)) + [x1]))
    post_zs = sorted(set(list(range(z0, z1, 2)) + [z1]))
    for pz in post_zs:
        for x in post_xs:
            for y in range(2, 8):
                set_cell(g, x, y, pz, "minecraft:oak_log", {"pillar_axis": "y"})
    # beam layer directly under the roof slab (carried by the posts), then the slab
    fill_box(g, x0 - 1, 6, z0 - 1, x1 + 2, 7, z1 + 2, "minecraft:oak_log")
    fill_box(g, x0 - 1, 7, z0 - 1, x1 + 2, 8, z1 + 2, "minecraft:spruce_planks")
    # awning: stair slope one block in front of the front posts (y=6, z0-1)
    fill_box(g, x0 - 1, 6, z0 - 1, x1 + 2, 7, z0, "minecraft:spruce_stairs", STAIR(0))
    # counter on the ground (y=2) + goods on top
    fill_box(g, cx - 3, 2, z0 + 1, cx + 4, 3, z0 + 2, "minecraft:oak_planks")
    for _ in range(5):
        set_cell(g, rng.randint(cx - 3, cx + 3), 3, z0 + 1,
                 rng.choice(["minecraft:barrel", "minecraft:hay_block", "minecraft:chest"]))
    # crates + lantern inside
    set_cell(g, x0 + 1, 2, z1 - 1, "minecraft:barrel")
    set_cell(g, x0 + 1, 3, z1 - 1, "minecraft:lantern", LANTERN_SIT)
    set_cell(g, x1 - 1, 2, z1 - 1, "minecraft:chest")
    # sign lantern at the front
    set_cell(g, cx, 2, 1, "minecraft:oak_fence", FENCE)
    set_cell(g, cx, 3, 1, "minecraft:lantern", LANTERN_HANG)
    return g


__all__ = ["generate_barn", "generate_lighthouse", "generate_market_stall"]
