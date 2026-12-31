"""Composable building parts (P2.2).

Every generator in :mod:`bedrock_forge.generators` is a **composition** of these
parts — `medieval-house` included; no generator is a hardcoded special case.
Each part is deterministic given the shared ``rng`` and bounds-checked.
"""

from __future__ import annotations

import random

from ..build import fill_box, set_cell
from ..model import VoxelGrid


def _stair(weirdo_direction: int, upside_down: int = 0) -> dict[str, object]:
    return {"minecraft:corner": "none", "upside_down_bit": upside_down,
            "weirdo_direction": weirdo_direction}


def _log(axis: str = "y") -> dict[str, object]:
    return {"pillar_axis": axis}


def _pane() -> dict[str, object]:
    return {"minecraft:connection_east": 0, "minecraft:connection_north": 0,
            "minecraft:connection_south": 0, "minecraft:connection_west": 0}


def _fence() -> dict[str, object]:
    return _pane()


# ---------------------------------------------------------------------------
# Parts (verbatim-extracted from the showcase house, then reused everywhere)
# ---------------------------------------------------------------------------

def terrain_pad(grid: VoxelGrid, rng: random.Random, width: int, depth: int) -> None:
    """Stone base + grass layer + dirt/moss patches (y=0..1)."""
    fill_box(grid, 0, 0, 0, width, 1, depth, "minecraft:stone")
    fill_box(grid, 0, 1, 0, width, 2, depth, "minecraft:grass_block")
    for _ in range((width * depth) // 25):
        px = rng.randint(1, width - 2)
        pz = rng.randint(1, depth - 2)
        set_cell(grid, px, 1, pz, rng.choice(["minecraft:dirt", "minecraft:moss_block"]))


def gravel_path(grid: VoxelGrid, rng: random.Random, cx: int, hz0: int) -> None:
    """3-wide gravel path from the front edge to the front wall."""
    for z in range(0, hz0):
        for dx in (-1, 0, 1):
            blk = "minecraft:gravel" if rng.random() > 0.25 else "minecraft:cobblestone"
            set_cell(grid, cx + dx, 1, z, blk)


def foundation(grid: VoxelGrid, rng: random.Random, hx0: int, hz0: int, hx1: int, hz1: int,
               base_y: int, found_top: int) -> None:
    """Solid stone foundation (edge ring in varied stone, interior andesite)."""
    for x in range(hx0, hx1):
        for z in range(hz0, hz1):
            on_edge = x in (hx0, hx1 - 1) or z in (hz0, hz1 - 1)
            for y in range(base_y, found_top):
                if on_edge:
                    blk = rng.choice([
                        "minecraft:cobblestone", "minecraft:stone_bricks",
                        "minecraft:mossy_stone_bricks", "minecraft:cobbled_deepslate",
                    ])
                else:
                    blk = "minecraft:polished_andesite"
                set_cell(grid, x, y, z, blk)


WALL_STYLES = {
    "timberframe": ("minecraft:white_terracotta", "minecraft:calcite"),
    "stone": ("minecraft:stone_bricks", "minecraft:mossy_stone_bricks"),
    "plaster": ("minecraft:white_concrete_powder", "minecraft:light_gray_concrete_powder"),
}


def story_frame(grid: VoxelGrid, rng: random.Random, story: int,
                hx0: int, hz0: int, hx1: int, hz1: int,
                found_top: int, story_h: int, cx: int,
                style: str = "timberframe") -> None:
    """One timber-framed story: deck, walls with posts/beams, windows + boxes."""
    wall_a, wall_b = WALL_STYLES.get(style, WALL_STYLES["timberframe"])
    y0 = found_top + story * story_h
    y1 = y0 + story_h
    overhang = 1 if story >= 1 else 0
    sx0, sx1 = hx0 - overhang, hx1 + overhang
    sz0, sz1 = hz0 - overhang, hz1 + overhang
    fill_box(grid, sx0, y0, sz0, sx1, y0 + 1, sz1, "minecraft:spruce_planks")
    fill_box(grid, sx0 + 1, y0 + 1, sz0 + 1, sx1 - 1, y1, sz1 - 1, None)
    for x in range(sx0, sx1):
        for z in range(sz0, sz1):
            on_x = x in (sx0, sx1 - 1)
            on_z = z in (sz0, sz1 - 1)
            if not (on_x or on_z):
                continue
            is_corner = on_x and on_z
            is_post = (x - sx0) % 5 == 0 or (z - sz0) % 5 == 0
            for y in range(y0 + 1, y1):
                is_beam = y == y1 - 1
                if is_corner or (is_post and (on_x or on_z)):
                    set_cell(grid, x, y, z, "minecraft:dark_oak_log", _log("y"))
                elif is_beam:
                    axis = "x" if on_z else "z"
                    set_cell(grid, x, y, z, "minecraft:dark_oak_log", _log(axis))
                else:
                    wall_blk = wall_a if rng.random() > 0.12 else wall_b
                    set_cell(grid, x, y, z, wall_blk)
    win_y = y0 + 2
    for x in range(sx0 + 3, sx1 - 3, 5):
        for wz, out_dz in ((sz0, -1), (sz1 - 1, 1)):
            if story == 0 and wz == sz0 and abs(x - cx) <= 2:
                continue  # keep front door clear
            set_cell(grid, x, win_y, wz, "minecraft:glass_pane", _pane())
            set_cell(grid, x, win_y + 1, wz, "minecraft:glass_pane", _pane())
            set_cell(grid, x, win_y - 1, wz + out_dz, "minecraft:flower_pot", {"update_bit": 0})
            set_cell(grid, x, win_y, wz + out_dz, rng.choice([
                "minecraft:poppy", "minecraft:oxeye_daisy", "minecraft:cornflower", "minecraft:dandelion"]))
            set_cell(grid, x - 1, win_y, wz + out_dz, "minecraft:dark_oak_trapdoor",
                     {"direction": 0, "open_bit": 1, "upside_down_bit": 0})
            set_cell(grid, x + 1, win_y, wz + out_dz, "minecraft:dark_oak_trapdoor",
                     {"direction": 1, "open_bit": 1, "upside_down_bit": 0})


def doorway(grid: VoxelGrid, cx: int, hz0: int, door_y: int) -> None:
    """2-block-tall door with 2-block clearance front and back + porch lantern."""
    set_cell(grid, cx, door_y, hz0, "minecraft:dark_oak_door", {
        "door_hinge_bit": 0, "minecraft:cardinal_direction": "south",
        "open_bit": 0, "upper_block_bit": 0})
    set_cell(grid, cx, door_y + 1, hz0, "minecraft:dark_oak_door", {
        "door_hinge_bit": 0, "minecraft:cardinal_direction": "south",
        "open_bit": 0, "upper_block_bit": 1})
    set_cell(grid, cx, door_y, hz0 - 1, None)
    set_cell(grid, cx, door_y + 1, hz0 - 1, None)
    set_cell(grid, cx, door_y, hz0 + 1, None)
    set_cell(grid, cx, door_y + 1, hz0 + 1, None)
    set_cell(grid, cx - 1, door_y + 2, hz0 - 1, "minecraft:dark_oak_fence", _fence())
    set_cell(grid, cx - 1, door_y + 1, hz0 - 1, "minecraft:lantern", {"hanging": 1})


def ladder(grid: VoxelGrid, hx0: int, hz0: int, found_top: int, stories: int, story_h: int) -> None:
    for y in range(found_top + 1, found_top + stories * story_h):
        set_cell(grid, hx0 + 2, y, hz0 + 3, "minecraft:ladder", {"facing_direction": 3})


def gable_roof(grid: VoxelGrid, hx0: int, hz0: int, hx1: int, hz1: int,
               found_top: int, stories: int, story_h: int, height: int, cx: int) -> None:
    """Intersecting gabled roofs: soffit deck, support posts, main + cross gable."""
    roof_y0 = found_top + stories * story_h
    rx0, rx1 = hx0 - 2, hx1 + 2
    rz0, rz1 = hz0 - 2, hz1 + 2
    span_z = (rz1 - rz0) // 2
    fill_box(grid, rx0, roof_y0 - 1, rz0, rx1, roof_y0, rz1, "minecraft:spruce_planks")
    for px in range(hx0 + 2, hx1 - 1, 3):
        for pz in range(hz0 + 2, hz1 - 1, 3):
            for py in range(found_top, roof_y0):
                cur = grid.get_block(px, py, pz)
                if cur is not None and cur.name == "minecraft:ladder":
                    continue
                set_cell(grid, px, py, pz, "minecraft:dark_oak_log", _log("y"))
    for step in range(span_z + 1):
        y = roof_y0 + step
        if y >= height - 1:
            break
        z_south = rz0 + step
        z_north = rz1 - 1 - step
        if z_south > z_north:
            break
        fill_box(grid, rx0, roof_y0, z_south, rx1, y + 1, z_north + 1, "minecraft:dark_oak_planks")
        for x in range(rx0, rx1):
            set_cell(grid, x, y, z_south, "minecraft:spruce_stairs", _stair(2))
            set_cell(grid, x, y, z_north, "minecraft:spruce_stairs", _stair(3))
    gx0 = max(rx0 + 2, cx - 6)
    gx1 = min(rx1 - 2, cx + 6)
    g_span = (gx1 - gx0) // 2
    for step in range(g_span + 1):
        y = roof_y0 + step
        if y >= height - 1:
            break
        x_west = gx0 + step
        x_east = gx1 - 1 - step
        if x_west > x_east:
            break
        fill_box(grid, x_west, roof_y0, rz0, x_east + 1, y + 1, rz1, "minecraft:dark_oak_planks")
        for z in range(rz0, rz1):
            set_cell(grid, x_west, y, z, "minecraft:dark_oak_stairs", _stair(0))
            set_cell(grid, x_east, y, z, "minecraft:dark_oak_stairs", _stair(1))


def chimney(grid: VoxelGrid, hx1: int, hz1: int, base_y: int, height: int,
            roof_y0: int, span_z: int) -> None:
    chim_x, chim_z = hx1 - 3, hz1 - 3
    chim_top = min(height - 2, roof_y0 + span_z + 2)
    for y in range(base_y, chim_top):
        set_cell(grid, chim_x, y, chim_z, "minecraft:brick_block")
    set_cell(grid, chim_x, chim_top, chim_z, "minecraft:campfire",
             {"extinguished": 0, "minecraft:cardinal_direction": "north"})


def interior_props(grid: VoxelGrid, hx0: int, hz0: int, hz1: int, found_top: int) -> None:
    set_cell(grid, hx0 + 3, found_top + 1, hz1 - 2, "minecraft:chest",
             {"minecraft:cardinal_direction": "north"})
    set_cell(grid, hx0 + 4, found_top + 1, hz1 - 2, "minecraft:barrel",
             {"facing_direction": 1, "open_bit": 0})
    set_cell(grid, hx0 + 2, found_top + 1, hz0 + 2, "minecraft:torch",
             {"torch_facing_direction": "top"})


def yard_props(grid: VoxelGrid, rng: random.Random, width: int, depth: int,
               hx0: int, hz0: int, hx1: int, hz1: int, base_y: int, found_top: int,
               story_h: int) -> None:
    for _ in range(18):
        vx = rng.choice([hx0 - 1, hx1])
        vz = rng.randint(hz0, hz1 - 1)
        vy_top = found_top + story_h
        for vy in range(base_y + 1, vy_top):
            if grid.get(vx, vy, vz) == -1:
                set_cell(grid, vx, vy, vz, "minecraft:vine", {"vine_direction_bits": 1})
    for x in range(2, hx0 - 1):
        set_cell(grid, x, 2, 2, "minecraft:oak_fence", _fence())
    set_cell(grid, 3, 2, 4, "minecraft:hay_block", {"pillar_axis": "y"})
    set_cell(grid, 4, 2, 4, "minecraft:sweet_berry_bush", {"growth": 3})
    set_cell(grid, width - 4, 2, 4, "minecraft:fern")
    set_cell(grid, width - 3, 2, 3, "minecraft:iron_chain", {"pillar_axis": "y"})
    set_cell(grid, width - 3, 3, 3, "minecraft:lantern", {"hanging": 0})
    tx, tz = width - 4, depth - 4
    for y in range(2, 6):
        set_cell(grid, tx, y, tz, "minecraft:spruce_log", _log("y"))
    for ly in (4, 5):
        for dx in (-1, 0, 1):
            for dz in (-1, 0, 1):
                set_cell(grid, tx + dx, ly, tz + dz, "minecraft:spruce_leaves",
                         {"persistent_bit": 1, "update_bit": 0})
    set_cell(grid, tx, 6, tz, "minecraft:spruce_leaves", {"persistent_bit": 1, "update_bit": 0})


# ---------------------------------------------------------------------------
# Standalone parameterized generators (each composes the parts above)
# ---------------------------------------------------------------------------

def _demo_grid(width: int, depth: int, height: int, seed: int) -> tuple[VoxelGrid, random.Random]:
    return VoxelGrid.new((width, height, depth), fill=-1), random.Random(seed)


def generate_foundation(width: int = 20, depth: int = 16, seed: int = 42, **_kw) -> VoxelGrid:
    g, rng = _demo_grid(width, 6, depth, seed)
    terrain_pad(g, rng, width, depth)
    foundation(g, rng, 3, 3, width - 3, depth - 3, 2, 5)
    return g


def generate_timber_frame(width: int = 20, depth: int = 16, seed: int = 42, **_kw) -> VoxelGrid:
    g, rng = _demo_grid(width, 10, depth, seed)
    terrain_pad(g, rng, width, depth)
    foundation(g, rng, 4, 4, width - 4, depth - 4, 2, 3)
    story_frame(g, rng, 0, 4, 4, width - 4, depth - 4, 3, 6, width // 2)
    return g


def generate_wall_windowed(width: int = 24, depth: int = 8, seed: int = 42, **_kw) -> VoxelGrid:
    g, rng = _demo_grid(width, 9, depth, seed)
    terrain_pad(g, rng, width, depth)
    x0, x1, z = 3, width - 3, depth // 2
    for x in range(x0, x1):
        for y in range(2, 7):
            win = (x % 6 == 3) and 3 <= y <= 4
            set_cell(g, x, y, z, None if win else
                     ("minecraft:dark_oak_log" if (x % 6 == 0 or y == 6) else "minecraft:white_terracotta"))
    for x in range(x0 + 3, x1 - 2, 6):
        for y in (3, 4):
            set_cell(g, x, y, z, "minecraft:glass_pane", _pane())
        set_cell(g, x, 2, z, "minecraft:flower_pot", {"update_bit": 0})
    return g


def generate_doorway(width: int = 12, depth: int = 10, seed: int = 42, **_kw) -> VoxelGrid:
    g, rng = _demo_grid(width, 8, depth, seed)
    terrain_pad(g, rng, width, depth)
    z = depth // 2
    for x in range(3, width - 3):
        for y in range(2, 7):
            opening = (x == width // 2) and y in (3, 4)
            set_cell(g, x, y, z, None if opening else "minecraft:stone_bricks")
    doorway(g, width // 2, z, 3)
    return g


def generate_gable_roof(width: int = 22, depth: int = 14, seed: int = 42, **_kw) -> VoxelGrid:
    g, rng = _demo_grid(width, 16, depth, seed)
    terrain_pad(g, rng, width, depth)
    # foundation spans the whole roof footprint so the eave/soffit never cantilevers
    foundation(g, rng, 2, 1, width - 2, depth - 1, 2, 6)
    gable_roof(g, 4, 3, width - 4, depth - 3, 6, 1, 1, 16, width // 2)
    return g


def generate_hip_roof(width: int = 20, depth: int = 20, seed: int = 42, **_kw) -> VoxelGrid:
    g, rng = _demo_grid(width, 14, depth, seed)
    terrain_pad(g, rng, width, depth)
    x0, z0, x1, z1 = 4, 4, width - 4, depth - 4
    fill_box(g, x0, 2, z0, x1, 5, z1, "minecraft:stone_bricks")
    span = min(x1 - x0, z1 - z0) // 2
    for step in range(span + 1):
        y = 5 + step
        if y >= g.size[1] - 1:
            break
        fill_box(g, x0 + step, y, z0 + step, x1 - step, y + 1, z1 - step, "minecraft:dark_oak_planks")
    return g


def generate_dormer(width: int = 22, depth: int = 14, seed: int = 42, **_kw) -> VoxelGrid:
    g, rng = _demo_grid(width, 14, depth, seed)
    terrain_pad(g, rng, width, depth)
    x0, z0, x1, z1 = 4, 3, width - 4, depth - 3
    fill_box(g, x0, 2, z0, x1, 5, z1, "minecraft:white_terracotta")
    span = (z1 - z0) // 2
    for step in range(span + 1):
        y = 5 + step
        if y >= g.size[1] - 1:
            break
        fill_box(g, x0, y, z0 + step, x1, y + 1, z1 - step, "minecraft:dark_oak_planks")
    # dormer box on the front slope with a window
    dx = width // 2
    fill_box(g, dx - 1, 6, z0 + 1, dx + 2, 8, z0 + 2, "minecraft:spruce_planks")
    set_cell(g, dx, 6, z0 + 1, "minecraft:glass_pane", _pane())
    return g


def generate_overhang(width: int = 18, depth: int = 14, seed: int = 42, **_kw) -> VoxelGrid:
    g, rng = _demo_grid(width, 12, depth, seed)
    terrain_pad(g, rng, width, depth)
    fill_box(g, 4, 2, 4, width - 4, 5, depth - 4, "minecraft:spruce_planks")
    for x in range(3, width - 3):
        for z in (3, depth - 4):
            set_cell(g, x, 5, z, "minecraft:spruce_planks")  # eave ring, 1 beyond wall
    for x in (3, width - 4):
        for z in range(3, depth - 3):
            set_cell(g, x, 5, z, "minecraft:spruce_planks")
    # beams directly under the eave + corner posts (zero-floating hard gate)
    for x in range(3, width - 3):
        for z in (3, depth - 4):
            set_cell(g, x, 4, z, "minecraft:dark_oak_log", _log("x"))
    for x in (3, width - 4):
        for z in range(3, depth - 3):
            set_cell(g, x, 4, z, "minecraft:dark_oak_log", _log("z"))
    for ex, ez in ((3, 3), (width - 4, 3), (3, depth - 4), (width - 4, depth - 4)):
        for y in range(2, 5):
            set_cell(g, ex, y, ez, "minecraft:dark_oak_log", _log("y"))
    return g


def generate_balcony(width: int = 16, depth: int = 12, seed: int = 42, **_kw) -> VoxelGrid:
    g, rng = _demo_grid(width, 10, depth, seed)
    terrain_pad(g, rng, width, depth)
    fill_box(g, 3, 2, 3, width - 3, 8, depth - 3, "minecraft:white_terracotta")
    # balcony slab projecting from the front wall with fence railing
    fill_box(g, 5, 6, 1, 11, 7, 3, "minecraft:spruce_planks")
    for x in range(5, 11):
        set_cell(g, x, 7, 1, "minecraft:spruce_fence", _fence())
    return g


def generate_chimney(width: int = 14, depth: int = 14, seed: int = 42, **_kw) -> VoxelGrid:
    g, rng = _demo_grid(width, 12, depth, seed)
    terrain_pad(g, rng, width, depth)
    fill_box(g, 3, 2, 3, width - 3, 6, depth - 3, "minecraft:stone_bricks")
    chimney(g, width - 4, depth - 4, 2, g.size[1], 6, 2)
    return g


def generate_window_box(width: int = 14, depth: int = 10, seed: int = 42, **_kw) -> VoxelGrid:
    g, rng = _demo_grid(width, 9, depth, seed)
    terrain_pad(g, rng, width, depth)
    z = depth // 2
    for x in range(3, width - 3):
        for y in range(2, 7):
            set_cell(g, x, y, z, "minecraft:stone_bricks" if y != 4 or x % 5 != 2 else None)
    for x in range(3, width - 3, 5):
        set_cell(g, x, 4, z, "minecraft:glass_pane", _pane())
        set_cell(g, x, 3, z + 1, "minecraft:flower_pot", {"update_bit": 0})
        set_cell(g, x, 4, z + 1, rng.choice(["minecraft:poppy", "minecraft:dandelion"]))
    return g


def generate_lantern(width: int = 10, depth: int = 10, seed: int = 42, **_kw) -> VoxelGrid:
    g, rng = _demo_grid(width, 8, depth, seed)
    terrain_pad(g, rng, width, depth)
    fill_box(g, 4, 2, 4, 6, 6, 6, "minecraft:dark_oak_log", _log("y"))
    set_cell(g, 5, 5, 3, "minecraft:iron_chain", {"pillar_axis": "y"})
    set_cell(g, 5, 4, 3, "minecraft:lantern", {"hanging": 1})
    return g


def generate_fence_run(width: int = 24, depth: int = 8, seed: int = 42, **_kw) -> VoxelGrid:
    g, rng = _demo_grid(width, 5, depth, seed)
    terrain_pad(g, rng, width, depth)
    for x in range(2, width - 2):
        set_cell(g, x, 2, 3, "minecraft:oak_fence", _fence())
        if x % 4 == 2:
            set_cell(g, x, 3, 3, "minecraft:oak_fence", _fence())
    return g


def generate_path(width: int = 24, depth: int = 18, seed: int = 42, **_kw) -> VoxelGrid:
    g, rng = _demo_grid(width, 4, depth, seed)
    terrain_pad(g, rng, width, depth)
    gravel_path(g, rng, width // 2, depth)
    return g


def generate_terrain_pad(width: int = 20, depth: int = 20, seed: int = 42, **_kw) -> VoxelGrid:
    g, rng = _demo_grid(width, 3, depth, seed)
    terrain_pad(g, rng, width, depth)
    return g


def generate_detail_pass(width: int = 16, depth: int = 16, seed: int = 42, **_kw) -> VoxelGrid:
    g, rng = _demo_grid(width, 6, depth, seed)
    terrain_pad(g, rng, width, depth)
    props = ["minecraft:flower_pot", "minecraft:hay_block", "minecraft:barrel",
             "minecraft:sweet_berry_bush", "minecraft:fern", "minecraft:lantern"]
    for _ in range(width * depth // 12):
        x, z = rng.randint(1, width - 2), rng.randint(1, depth - 2)
        set_cell(g, x, 2, z, rng.choice(props))
    return g


__all__ = [n for n in dir() if n.startswith("generate_") or n in (
    "terrain_pad", "gravel_path", "foundation", "story_frame", "doorway",
    "ladder", "gable_roof", "chimney", "interior_props", "yard_props")]


def generate_stair_run(width: int = 12, depth: int = 8, seed: int = 42, **_kw) -> VoxelGrid:
    """Parameterized stair run: a straight flight climbing +y along +x with a
    landing — demonstrates the stair part with bounds-checked parameters."""
    w, d = max(8, int(width)), max(6, int(depth))
    rise = min(6, d - 2)
    g, rng = _demo_grid(w, rise + 3, d, seed)
    terrain_pad(g, rng, w, d)
    for i in range(min(w - 2, rise)):
        # solid support under each step (no floating treads)
        set_cell(g, 2 + i, 1 + i, 2, "minecraft:cobblestone")
        set_cell(g, 2 + i, 1 + i, 3, "minecraft:cobblestone")
        set_cell(g, 2 + i, 2 + i, 2, "minecraft:spruce_stairs", _stair(3))
        set_cell(g, 2 + i, 2 + i, 3, "minecraft:spruce_stairs", _stair(3))
    # landing on a solid base
    fill_box(g, 2 + rise, 2, 2, w - 1, 2 + rise, d - 1, "minecraft:cobblestone")
    fill_box(g, 2 + rise, 2 + rise, 2, w - 1, 3 + rise, d - 1, "minecraft:spruce_planks")
    # railing posts on the ground (y=2 sits on the grass pad)
    for x in range(2, w - 1, 2):
        set_cell(g, x, 2, 1, "minecraft:oak_fence", _fence())
    return g
