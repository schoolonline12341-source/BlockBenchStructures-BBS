"""Parameterized medieval timber-framed house generator.

This is a showcase generator built on :mod:`bedrock_forge.build` and
:class:`~bedrock_forge.model.VoxelGrid`. All block IDs and states are valid
Bedrock 1.26.70 permutations.

Architectural features:
- Deterministic from ``seed``
- Terrain pad (grass, dirt, stone, gravel path) at the base
- Multi-story stone foundation + timber-framed light walls + upper overhangs
- Intersecting gabled roofs (main wing + cross wing) with stair/slab trim
- Framed glass-pane windows with shutters and flower boxes
- 2-block-tall doorway with clear approach and interior
- Hanging lanterns, vines, chimney, and exterior garden props
- >= 25 distinct block types, zero floating clusters
"""

from __future__ import annotations

import random

from ..build import fill_box, set_cell
from ..model import VoxelGrid


def _stair(weirdo_direction: int, upside_down: int = 0) -> dict[str, object]:
    return {
        "minecraft:corner": "none",
        "upside_down_bit": upside_down,
        "weirdo_direction": weirdo_direction,
    }


def _log(axis: str = "y") -> dict[str, object]:
    return {"pillar_axis": axis}


def _pane() -> dict[str, object]:
    return {
        "minecraft:connection_east": 0,
        "minecraft:connection_north": 0,
        "minecraft:connection_south": 0,
        "minecraft:connection_west": 0,
    }


def _fence() -> dict[str, object]:
    return {
        "minecraft:connection_east": 0,
        "minecraft:connection_north": 0,
        "minecraft:connection_south": 0,
        "minecraft:connection_west": 0,
    }


def generate_medieval_house(
    width: int = 46,
    depth: int = 38,
    stories: int = 3,
    seed: int = 42,
) -> VoxelGrid:
    """Generate a medieval timber-framed house."""
    width = max(24, int(width))
    depth = max(22, int(depth))
    stories = max(3, int(stories))
    rng = random.Random(int(seed))

    story_h = 5
    base_y = 2
    roof_h = 8
    height = base_y + stories * story_h + roof_h + 4

    grid = VoxelGrid.new((width, height, depth), fill=-1)

    # --- 1. Terrain pad (y=0..1) ---
    fill_box(grid, 0, 0, 0, width, 1, depth, "minecraft:stone")
    fill_box(grid, 0, 1, 0, width, 2, depth, "minecraft:grass_block")
    # Subtle dirt/mossy patches
    for _ in range((width * depth) // 25):
        px = rng.randint(1, width - 2)
        pz = rng.randint(1, depth - 2)
        set_cell(grid, px, 1, pz, rng.choice(["minecraft:dirt", "minecraft:moss_block"]))

    # House footprint (centered with yard margin)
    hx0 = 6
    hx1 = width - 6
    hz0 = 7
    hz1 = depth - 7
    cx = (hx0 + hx1) // 2
    cz = (hz0 + hz1) // 2

    # Gravel path from front edge (z=0) to front door (z=hz0)
    for z in range(0, hz0):
        for dx in (-1, 0, 1):
            blk = "minecraft:gravel" if rng.random() > 0.25 else "minecraft:cobblestone"
            set_cell(grid, cx + dx, 1, z, blk)

    # --- 2. Solid stone foundation (y=base_y..found_top-1) ---
    # Solid fill (not a hollow shell) so floor decks have support directly
    # below — required by the strict support rule in CONSTRAINTS.md.
    found_top = base_y + 2
    for x in range(hx0, hx1):
        for z in range(hz0, hz1):
            on_edge = x in (hx0, hx1 - 1) or z in (hz0, hz1 - 1)
            for y in range(base_y, found_top):
                if on_edge:
                    blk = rng.choice([
                        "minecraft:cobblestone",
                        "minecraft:stone_bricks",
                        "minecraft:mossy_stone_bricks",
                        "minecraft:cobbled_deepslate",
                    ])
                else:
                    blk = "minecraft:polished_andesite"
                set_cell(grid, x, y, z, blk)

    # --- 3. Stories (timber frame + light walls + overhangs) ---
    for s in range(stories):
        y0 = found_top + s * story_h
        y1 = y0 + story_h
        overhang = 1 if s >= 1 else 0
        sx0 = hx0 - overhang
        sx1 = hx1 + overhang
        sz0 = hz0 - overhang
        sz1 = hz1 + overhang

        # Floor / ceiling deck
        fill_box(grid, sx0, y0, sz0, sx1, y0 + 1, sz1, "minecraft:spruce_planks")
        # Clear interior air
        fill_box(grid, sx0 + 1, y0 + 1, sz0 + 1, sx1 - 1, y1, sz1 - 1, None)

        # Walls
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
                        wall_blk = "minecraft:white_terracotta" if rng.random() > 0.12 else "minecraft:calcite"
                        set_cell(grid, x, y, z, wall_blk)

        # Framed windows + flower boxes on each story
        win_y = y0 + 2
        for x in range(sx0 + 3, sx1 - 3, 5):
            for wz, out_dz in ((sz0, -1), (sz1 - 1, 1)):
                if s == 0 and wz == sz0 and abs(x - cx) <= 2:
                    continue  # keep front door clear
                set_cell(grid, x, win_y, wz, "minecraft:glass_pane", _pane())
                set_cell(grid, x, win_y + 1, wz, "minecraft:glass_pane", _pane())
                # Flower box below window
                set_cell(grid, x, win_y - 1, wz + out_dz, "minecraft:flower_pot", {"update_bit": 0})
                set_cell(grid, x, win_y, wz + out_dz, rng.choice([
                    "minecraft:poppy", "minecraft:oxeye_daisy", "minecraft:cornflower", "minecraft:dandelion"
                ]))
                # Shutters
                set_cell(grid, x - 1, win_y, wz + out_dz, "minecraft:dark_oak_trapdoor",
                         {"direction": 0, "open_bit": 1, "upside_down_bit": 0})
                set_cell(grid, x + 1, win_y, wz + out_dz, "minecraft:dark_oak_trapdoor",
                         {"direction": 1, "open_bit": 1, "upside_down_bit": 0})

    # --- 4. Front doorway (2-block clearance) ---
    door_y = found_top + 1
    set_cell(grid, cx, door_y, hz0, "minecraft:dark_oak_door", {
        "door_hinge_bit": 0,
        "minecraft:cardinal_direction": "south",
        "open_bit": 0,
        "upper_block_bit": 0,
    })
    set_cell(grid, cx, door_y + 1, hz0, "minecraft:dark_oak_door", {
        "door_hinge_bit": 0,
        "minecraft:cardinal_direction": "south",
        "open_bit": 0,
        "upper_block_bit": 1,
    })
    # Ensure 2-block clearance in front and behind door
    set_cell(grid, cx, door_y, hz0 - 1, None)
    set_cell(grid, cx, door_y + 1, hz0 - 1, None)
    set_cell(grid, cx, door_y, hz0 + 1, None)
    set_cell(grid, cx, door_y + 1, hz0 + 1, None)
    # Porch lantern
    set_cell(grid, cx - 1, door_y + 2, hz0 - 1, "minecraft:dark_oak_fence", _fence())
    set_cell(grid, cx - 1, door_y + 1, hz0 - 1, "minecraft:lantern", {"hanging": 1})

    # Interior ladder (placed before the timber-post grid, at an off-grid
    # z so it never replaces a support post: posts are at hz0+2 + 3k)
    for y in range(found_top + 1, found_top + stories * story_h):
        set_cell(grid, hx0 + 2, y, hz0 + 3, "minecraft:ladder", {"facing_direction": 3})

    # --- 5. Intersecting Gabled Roofs (main wing X + cross wing Z) ---
    roof_y0 = found_top + stories * story_h
    rx0 = hx0 - 2
    rx1 = hx1 + 2
    rz0 = hz0 - 2
    rz1 = hz1 + 2
    span_z = (rz1 - rz0) // 2
    # Soffit / top-story ceiling deck at roof_y0-1 across the whole roof
    # footprint: every base roof cell has support directly below.
    fill_box(grid, rx0, roof_y0 - 1, rz0, rx1, roof_y0, rz1, "minecraft:spruce_planks")
    # Timber posts (spacing 3) from the foundation to the soffit so every deck
    # and soffit voxel is within the bounded overhang of a grounded column —
    # required by the support rule in CONSTRAINTS.md.
    for px in range(hx0 + 2, hx1 - 1, 3):
        for pz in range(hz0 + 2, hz1 - 1, 3):
            for py in range(found_top, roof_y0):
                cur = grid.get_block(px, py, pz)
                if cur is not None and cur.name == "minecraft:ladder":
                    continue  # never punch through the ladder column
                set_cell(grid, px, py, pz, "minecraft:dark_oak_log", _log("y"))
    # Main gable: SOLID triangular prism (planks) with stair trim on the slopes,
    # so every roof voxel has a supported voxel directly below.
    for step in range(span_z + 1):
        y = roof_y0 + step
        if y >= height - 1:
            break
        z_south = rz0 + step
        z_north = rz1 - 1 - step
        if z_south > z_north:
            break
        fill_box(grid, rx0, roof_y0, z_south, rx1, y + 1, z_north + 1,
                 "minecraft:dark_oak_planks")
        for x in range(rx0, rx1):
            set_cell(grid, x, y, z_south, "minecraft:spruce_stairs", _stair(2))
            set_cell(grid, x, y, z_north, "minecraft:spruce_stairs", _stair(3))

    # Cross-gable wing (centered on cx, running along Z); z clamped to the main
    # roof footprint so its base rests on the soffit deck.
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
        # solid cross-gable slice + stair trim on both x edges
        fill_box(grid, x_west, roof_y0, rz0, x_east + 1, y + 1, rz1,
                 "minecraft:dark_oak_planks")
        for z in range(rz0, rz1):
            set_cell(grid, x_west, y, z, "minecraft:dark_oak_stairs", _stair(0))
            set_cell(grid, x_east, y, z, "minecraft:dark_oak_stairs", _stair(1))

    # --- 6. Chimney (brick_block + campfire) ---
    chim_x = hx1 - 3
    chim_z = hz1 - 3
    chim_top = min(height - 2, roof_y0 + span_z + 2)
    for y in range(base_y, chim_top):
        set_cell(grid, chim_x, y, chim_z, "minecraft:brick_block")
    set_cell(grid, chim_x, chim_top, chim_z,
             "minecraft:campfire", {"extinguished": 0, "minecraft:cardinal_direction": "north"})

    # --- 7. Interior props & vertical access ---
    set_cell(grid, hx0 + 3, found_top + 1, hz1 - 2, "minecraft:chest",
             {"minecraft:cardinal_direction": "north"})
    set_cell(grid, hx0 + 4, found_top + 1, hz1 - 2, "minecraft:barrel",
             {"facing_direction": 1, "open_bit": 0})
    set_cell(grid, hx0 + 2, found_top + 1, hz0 + 2, "minecraft:torch",
             {"torch_facing_direction": "top"})

    # --- 8. Vines, hanging lanterns, and yard props ---
    for _ in range(18):
        vx = rng.choice([hx0 - 1, hx1])
        vz = rng.randint(hz0, hz1 - 1)
        vy_top = found_top + story_h
        for vy in range(base_y + 1, vy_top):
            if grid.get(vx, vy, vz) == -1:
                set_cell(grid, vx, vy, vz, "minecraft:vine", {"vine_direction_bits": 1})

    # Yard fence + hay + bushes + trees
    for x in range(2, hx0 - 1):
        set_cell(grid, x, 2, 2, "minecraft:oak_fence", _fence())
    set_cell(grid, 3, 2, 4, "minecraft:hay_block", {"pillar_axis": "y"})
    set_cell(grid, 4, 2, 4, "minecraft:sweet_berry_bush", {"growth": 3})
    set_cell(grid, width - 4, 2, 4, "minecraft:fern")
    set_cell(grid, width - 3, 2, 3, "minecraft:iron_chain", {"pillar_axis": "y"})
    set_cell(grid, width - 3, 3, 3, "minecraft:lantern", {"hanging": 0})

    # Small spruce tree in yard corner (leaves stacked so every leaf has support
    # directly below — foliage corners would otherwise be "floating")
    tx, tz = width - 4, depth - 4
    for y in range(2, 6):
        set_cell(grid, tx, y, tz, "minecraft:spruce_log", _log("y"))
    for ly in (4, 5):
        for dx in (-1, 0, 1):
            for dz in (-1, 0, 1):
                set_cell(grid, tx + dx, ly, tz + dz, "minecraft:spruce_leaves",
                         {"persistent_bit": 1, "update_bit": 0})
    set_cell(grid, tx, 6, tz, "minecraft:spruce_leaves", {"persistent_bit": 1, "update_bit": 0})

    return grid


__all__ = ["generate_medieval_house"]
