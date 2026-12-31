"""P0.2 — semantic transform fidelity.

Four 90° rotations = identity, two mirrors = identity, one rotation produces
the *expected* directional state values, and block_position_data / entities
land at the remapped ZYX indices. Uses directional blocks so the old
position-only implementation fails.
"""

from __future__ import annotations

import pytest

from bedrock_forge import mcstructure, nbt
from bedrock_forge.model import VoxelGrid
from bedrock_forge.state_rotation import transform_states


def _directional_grid() -> VoxelGrid:
    g = VoxelGrid.new((4, 3, 5))
    # stair facing EAST (weirdo_direction=0) at a known corner
    g.set(0, 0, 0, "minecraft:oak_stairs",
          {"minecraft:corner": "none", "upside_down_bit": 0, "weirdo_direction": 0})
    # door facing SOUTH (cardinal) at the opposite corner
    g.set(3, 1, 4, "minecraft:dark_oak_door",
          {"door_hinge_bit": 0, "minecraft:cardinal_direction": "south",
           "open_bit": 0, "upper_block_bit": 0})
    # log along x at top
    g.set(1, 2, 2, "minecraft:oak_log", {"pillar_axis": "x"})
    # ladder facing SOUTH (facing_direction=3)
    g.set(2, 0, 1, "minecraft:ladder", {"facing_direction": 3})
    return g


def test_four_rot90_is_identity_semantic():
    g = _directional_grid()
    r = g.transformed("rot90").transformed("rot90").transformed("rot90").transformed("rot90")
    assert r.size == g.size
    assert r.primary == g.primary
    for i, e in enumerate(g.palette):
        assert r.palette[i].name == e.name
        assert r.palette[i].states == e.states, (e.name, r.palette[i].states, e.states)


def test_two_mirrors_is_identity_semantic():
    g = _directional_grid()
    for kind in ("mirror_x", "mirror_z"):
        m = g.transformed(kind).transformed(kind)
        assert m.size == g.size
        assert m.primary == g.primary
        for i, e in enumerate(g.palette):
            assert m.palette[i].states == e.states


def test_rot90_expected_state_values():
    # rot90: compass north -> east -> south -> west
    assert transform_states({"weirdo_direction": 3}, "rot90")["weirdo_direction"] == 0  # N -> E
    assert transform_states({"weirdo_direction": 0}, "rot90")["weirdo_direction"] == 2  # E -> S
    assert transform_states({"minecraft:cardinal_direction": "north"}, "rot90")["minecraft:cardinal_direction"] == "east"
    assert transform_states({"minecraft:cardinal_direction": "south"}, "rot90")["minecraft:cardinal_direction"] == "west"
    assert transform_states({"pillar_axis": "x"}, "rot90")["pillar_axis"] == "z"
    assert transform_states({"pillar_axis": "y"}, "rot90")["pillar_axis"] == "y"
    assert transform_states({"facing_direction": 2}, "rot90")["facing_direction"] == 5  # N -> E
    assert transform_states({"facing_direction": 0}, "rot90")["facing_direction"] == 0  # DOWN invariant
    # vine bits: bit0=south, bit1=west, bit2=north, bit3=east; rot90 S->W
    assert transform_states({"vine_direction_bits": 1}, "rot90")["vine_direction_bits"] == 2
    assert transform_states({"vine_direction_bits": 8}, "rot90")["vine_direction_bits"] == 1  # E -> S
    # fence/panes connection keys rotate
    s = transform_states({"minecraft:connection_north": 1, "minecraft:connection_east": 0}, "rot90")
    assert s == {"minecraft:connection_east": 1, "minecraft:connection_south": 0}


def test_rot90_moves_voxels_and_states_together():
    g = _directional_grid()
    r = g.transformed("rot90")
    # (0,0,0) -> (sz-1-0, 0, 0) = (4, 0, 0)
    e = r.get_block(4, 0, 0)
    assert e is not None and e.name == "minecraft:oak_stairs"
    assert e.states["weirdo_direction"] == 2  # was EAST(0), rot90 -> SOUTH(2)
    # door at (3,1,4) -> (sz-1-4, 1, 3) = (0, 1, 3), facing south -> west
    d = r.get_block(0, 1, 3)
    assert d is not None and d.name == "minecraft:dark_oak_door"
    assert d.states["minecraft:cardinal_direction"] == "west"
    # log (1,2,2) -> (2,2,1), axis x -> z
    l = r.get_block(2, 2, 1)
    assert l is not None and l.states["pillar_axis"] == "z"


def test_mirror_flips_hinge_and_corner():
    assert transform_states({"door_hinge_bit": 0}, "mirror_x")["door_hinge_bit"] == 1
    assert transform_states({"door_hinge_bit": 0}, "rot90")["door_hinge_bit"] == 0
    assert transform_states({"minecraft:corner": "inner_left"}, "mirror_z")["minecraft:corner"] == "inner_right"
    assert transform_states({"minecraft:connection_east": 1}, "mirror_x") == {"minecraft:connection_west": 1}
    assert transform_states({"minecraft:cardinal_direction": "east"}, "mirror_x")["minecraft:cardinal_direction"] == "west"


def test_block_position_data_and_entities_remapped():
    g = VoxelGrid.new((4, 3, 5))
    g.set(0, 0, 0, "minecraft:chest", {"minecraft:cardinal_direction": "north"})
    idx = g.index(0, 0, 0)
    g.block_position_data[idx] = {
        "block_entity_data": nbt.compound({
            "id": nbt.string("Chest"),
            "x": nbt.integer(0), "y": nbt.integer(0), "z": nbt.integer(0),
        })
    }
    g.entities.append({"Pos": nbt.list_(nbt.TAG_DOUBLE, [0.5, 0.5, 0.5]), "id": nbt.string("minecraft:armor_stand")})

    r = g.transformed("rot90")  # (0,0,0) -> (4,0,0)
    new_idx = r.index(4, 0, 0)
    assert new_idx in r.block_position_data
    be = nbt.get_compound(r.block_position_data[new_idx], "block_entity_data")
    assert nbt.get_int(be, "x") == 4 and nbt.get_int(be, "y") == 0 and nbt.get_int(be, "z") == 0
    assert nbt.get_string(be, "id") == "Chest"
    assert len(r.entities) == 1
    pos = nbt.get_list(r.entities[0], "Pos")[1]
    assert pos == [4.5, 0.5, 0.5]


def test_palette_raw_preserved_through_transform():
    g = VoxelGrid.new((2, 1, 1))
    g.set(0, 0, 0, "minecraft:chest", {"minecraft:cardinal_direction": "north"})
    # simulate an unknown palette field from a foreign file
    g.palette[0].raw = {
        "name": nbt.string("minecraft:chest"),
        "states": nbt.compound({"minecraft:cardinal_direction": nbt.string("north")}),
        "version": nbt.integer(18168865),
        "custom_future_field": nbt.string("keep"),
    }
    r = g.transformed("rot90")
    assert r.palette[0].raw is not None
    assert nbt.get_string(r.palette[0].raw, "custom_future_field") == "keep"
    # and the chest facing rotated north -> east
    assert r.palette[0].states["minecraft:cardinal_direction"] == "east"


def test_transformed_structure_roundtrips_through_file(tmp_path):
    g = _directional_grid()
    g.block_position_data[g.index(0, 0, 0)] = {
        "block_entity_data": nbt.compound({"id": nbt.string("Chest"),
                                           "x": nbt.integer(0), "y": nbt.integer(0), "z": nbt.integer(0)})
    }
    data = mcstructure.dumps(g.transformed("rot270"), format_version=2, compression=1)
    g2 = mcstructure.loads(data)
    r3 = g.transformed("rot90").transformed("rot90").transformed("rot90")  # == rot270
    assert mcstructure.dumps(g2) == mcstructure.dumps(r3)
