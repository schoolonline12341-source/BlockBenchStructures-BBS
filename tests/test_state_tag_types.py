"""P0.1 — golden tests: block-state NBT tag types are schema-correct.

Bedrock palette states are heterogeneously typed (byte/int/float/string per the
catalog). These tests assert tag types byte-for-byte on v1/v2/compressed export
and a hypothesis property over catalog-derived permutations.
"""

from __future__ import annotations

import json

import pytest
from hypothesis import given, settings, strategies as st

from bedrock_forge import mcstructure, nbt
from bedrock_forge.catalog import STATE_TYPE_TO_NBT_TAG, load_catalog
from bedrock_forge.model import PaletteEntry, VoxelGrid, entry_from_block


def _palette_entries(data: bytes) -> dict[str, dict[str, nbt.NbtTag]]:
    """Parse an exported .mcstructure and return block_palette entries by index."""
    root = nbt.compound_dict(nbt.loads(data, endian="<"))
    struct = root["structure"]
    if struct.type == nbt.TAG_BYTE_ARRAY:
        struct = nbt.loads(zlib_decompress(struct.value), endian="<")
    sd = nbt.compound_dict(struct)
    bp = nbt.get_compound(nbt.get_compound(nbt.get_compound(sd, "palette"), "default"), "block_palette")
    out = {}
    for k, v in bp.items():
        out[k] = v.value
    return out


def zlib_decompress(b: bytes) -> bytes:
    import zlib
    return zlib.decompress(bytes(b))


@pytest.mark.parametrize("fmt,comp", [(2, 0), (2, 1), (1, 0)])
def test_state_tag_types_golden(fmt: int, comp: int):
    g = VoxelGrid.new((3, 2, 2))
    g.set(0, 0, 0, "minecraft:oak_stairs",
          {"minecraft:corner": "inner_left", "upside_down_bit": 1, "weirdo_direction": 2})
    g.set(1, 0, 0, "minecraft:dark_oak_door",
          {"door_hinge_bit": 1, "minecraft:cardinal_direction": "south",
           "open_bit": 0, "upper_block_bit": 1})
    g.set(2, 0, 0, "minecraft:ladder", {"facing_direction": 3})
    g.set(0, 1, 0, "minecraft:oak_log", {"pillar_axis": "x"})
    g.set(1, 1, 0, "minecraft:torch", {"torch_facing_direction": "north"})
    g.set(2, 1, 0, "minecraft:vine", {"vine_direction_bits": 5})

    data = mcstructure.dumps(g, format_version=fmt, compression=comp)
    entries = _palette_entries(data)

    def find(name: str) -> dict[str, nbt.NbtTag]:
        for e in entries.values():
            if nbt.get_string(e, "name") == name:  # type: ignore[arg-type]
                return e  # type: ignore[return-value]
        raise AssertionError(f"{name} not in palette")

    st = find("minecraft:oak_stairs")["states"].value
    assert st["weirdo_direction"].type == nbt.TAG_INT and st["weirdo_direction"].value == 2
    assert st["upside_down_bit"].type == nbt.TAG_BYTE and st["upside_down_bit"].value == 1
    assert st["minecraft:corner"].type == nbt.TAG_STRING and st["minecraft:corner"].value == "inner_left"

    door = find("minecraft:dark_oak_door")["states"].value
    assert door["door_hinge_bit"].type == nbt.TAG_BYTE
    assert door["minecraft:cardinal_direction"].type == nbt.TAG_STRING
    assert door["upper_block_bit"].type == nbt.TAG_BYTE

    ladder = find("minecraft:ladder")["states"].value
    assert ladder["facing_direction"].type == nbt.TAG_INT and ladder["facing_direction"].value == 3

    log = find("minecraft:oak_log")["states"].value
    assert log["pillar_axis"].type == nbt.TAG_STRING and log["pillar_axis"].value == "x"

    torch = find("minecraft:torch")["states"].value
    assert torch["torch_facing_direction"].type == nbt.TAG_STRING

    vine = find("minecraft:vine")["states"].value
    assert vine["vine_direction_bits"].type == nbt.TAG_INT and vine["vine_direction_bits"].value == 5


def test_import_export_is_type_preserving():
    """A parsed entry re-exports with identical tag types (raw preservation)."""
    g = VoxelGrid.new((2, 1, 1))
    g.set(0, 0, 0, "minecraft:oak_stairs",
          {"minecraft:corner": "none", "upside_down_bit": 0, "weirdo_direction": 0})
    data1 = mcstructure.dumps(g, format_version=2)
    g2 = mcstructure.loads(data1)
    data2 = mcstructure.dumps(g2, format_version=2)
    e1 = _palette_entries(data1)["0"]["states"].value
    e2 = _palette_entries(data2)["0"]["states"].value
    for k in e1:
        assert e1[k].type == e2[k].type, k
        assert e1[k].value == e2[k].value, k


# --- hypothesis property over catalog-derived permutations -----------------

_CAT = load_catalog()
_BLOCK_NAMES = sorted(_CAT["blocks"].keys())


def _state_strategy(name: str):
    entry = _CAT["blocks"][name]
    states = entry.get("states", {})
    if not states:
        return st.fixed_dictionaries({})
    keys = sorted(states.keys())
    return st.fixed_dictionaries({
        k: st.sampled_from(states[k]["values"]) for k in keys
    })


@given(st.sampled_from(_BLOCK_NAMES), )
@settings(max_examples=120, deadline=None)
def test_catalog_permutation_roundtrip_preserves_types(name: str):
    # sample one permutation per block via the catalog domains
    entry = _CAT["blocks"][name]
    states_domains = entry.get("states", {})
    import random
    rng = random.Random(hash(name) & 0xFFFF)
    states = {k: rng.choice(v["values"]) for k, v in states_domains.items()}

    e = entry_from_block(name, states)
    # every state must resolve to the catalog's tag type
    for sname, sval in states.items():
        expected = STATE_TYPE_TO_NBT_TAG[states_domains[sname]["type"]]
        assert e.state_tag_type(sname) == expected, (name, sname)
    nbt_dict = e.to_nbt()
    states_tag = nbt_dict["states"].value
    for sname, sval in states.items():
        tag = states_tag[sname]
        assert tag.type == STATE_TYPE_TO_NBT_TAG[states_domains[sname]["type"]], (name, sname)
        assert tag.value == sval, (name, sname, tag.value, sval)
    # and parse back losslessly
    e2 = PaletteEntry.from_nbt(nbt_dict)
    assert e2.states == e.states
    assert e2.state_types == {k: states_tag[k].type for k in states_tag}
