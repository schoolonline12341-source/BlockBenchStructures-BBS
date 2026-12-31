"""Tests for little-endian NBT, .mcstructure codec, ZYX math, and transforms."""

from __future__ import annotations

import pytest

from bedrock_forge import mcstructure, nbt
from bedrock_forge.model import VoxelGrid


def test_zyx_index_math():
    g = VoxelGrid.new((2, 3, 4))
    # Z fastest, then Y, then X
    assert g.index(0, 0, 0) == 0
    assert g.index(0, 0, 1) == 1
    assert g.index(0, 1, 0) == 4
    assert g.index(1, 0, 0) == 12
    for x in range(2):
        for y in range(3):
            for z in range(4):
                assert g.coords(g.index(x, y, z)) == (x, y, z)


@pytest.mark.parametrize("fmt,comp", [(2, 0), (2, 1), (1, 0)])
def test_mcstructure_roundtrip_formats(fmt: int, comp: int):
    g = VoxelGrid.new((4, 3, 2))
    g.set(0, 0, 0, "minecraft:stone")
    g.set(1, 0, 0, "minecraft:oak_log", {"pillar_axis": "y"})
    g.set(
        2, 1, 1,
        "minecraft:oak_stairs",
        {"minecraft:corner": "none", "upside_down_bit": 0, "weirdo_direction": 2},
    )
    data = mcstructure.dumps(g, format_version=fmt, compression=comp)
    g2 = mcstructure.loads(data)
    assert g2.size == g.size
    assert g2.primary == g.primary
    assert g2.secondary == g.secondary
    assert [e.name for e in g2.palette] == [e.name for e in g.palette]


def test_void_and_unknown_nbt_preservation():
    g = VoxelGrid.new((3, 2, 2))
    g.set(0, 0, 0, "minecraft:air")
    g.extra_root["future_field"] = nbt.integer(12345)
    g.extra_structure["future_struct"] = nbt.string("keep-me")
    g.block_position_data[0] = {"block_entity_data": nbt.compound({"id": nbt.string("Chest")})}
    g.structure_world_origin = (10, 64, -20)

    data = mcstructure.dumps(g, format_version=2, compression=1)
    g2 = mcstructure.loads(data)
    assert sum(1 for v in g2.primary if v == -1) == g2.volume - 1
    assert nbt.get_int(g2.extra_root, "future_field") == 12345
    assert nbt.get_string(g2.extra_structure, "future_struct") == "keep-me"
    assert g2.structure_world_origin == (10, 64, -20)
    assert nbt.get_string(nbt.get_compound(g2.block_position_data[0], "block_entity_data"), "id") == "Chest"


def test_rotation_and_mirror_invariants():
    g = VoxelGrid.new((4, 3, 5))
    g.set(0, 0, 0, "minecraft:stone")
    g.set(3, 2, 4, "minecraft:oak_planks")

    r4 = g.transformed("rot90").transformed("rot90").transformed("rot90").transformed("rot90")
    assert r4.size == g.size
    assert r4.primary == g.primary

    mx2 = g.transformed("mirror_x").transformed("mirror_x")
    assert mx2.primary == g.primary

    mz2 = g.transformed("mirror_z").transformed("mirror_z")
    assert mz2.primary == g.primary


@pytest.mark.parametrize("bad", [b"", b"\x0a\x00\x00", b"\xff\x00\x00\x00", b"not-nbt-at-all"])
def test_malformed_nbt_raises_structured_error(bad: bytes):
    with pytest.raises((nbt.NbtError, mcstructure.StructureError)):
        mcstructure.loads(bad)
