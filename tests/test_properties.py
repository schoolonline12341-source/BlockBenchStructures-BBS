"""Property-based tests (hypothesis): NBT round-trip, ZYX math, transform
invariants, .mcstructure byte round-trip — on random inputs, not examples."""

from __future__ import annotations

import hypothesis.strategies as st
from hypothesis import given, settings

from bedrock_forge import mcstructure, nbt
from bedrock_forge.model import VoxelGrid
from bedrock_forge.build import block_from, set_cell

# --- strategies -------------------------------------------------------------

def _nbt_values() -> st.SearchStrategy:
    return st.recursive(
        st.one_of(
            st.integers(-128, 127).map(lambda v: nbt.byte(v)),
            st.integers(-32768, 32767).map(lambda v: nbt.short(v)),
            st.integers(-2**31, 2**31 - 1).map(lambda v: nbt.integer(v)),
            st.integers(-2**63, 2**63 - 1).map(lambda v: nbt.long(v)),
            st.floats(min_value=-3.4028234663852886e38, max_value=3.4028234663852886e38, width=32).map(lambda v: nbt.float_(v)),
            st.floats(allow_nan=False, allow_infinity=False).map(lambda v: nbt.double(v)),
            st.binary(max_size=64).map(lambda v: nbt.byte_array(v)),
            st.text(max_size=40).map(lambda v: nbt.string(v)),
            st.lists(st.integers(-100, 100), max_size=8).map(lambda v: nbt.int_array(v)),
            st.lists(st.integers(-100, 100), max_size=8).map(lambda v: nbt.long_array(v)),
        ),
        lambda children: st.one_of(
            st.lists(children, max_size=4).map(lambda vs: nbt.list_(nbt.TAG_INT, [int(v.value) for v in vs if v.type == nbt.TAG_INT]) if all(v.type == nbt.TAG_INT for v in vs) and vs else nbt.list_(nbt.TAG_END, [])),
            st.dictionaries(st.text(min_size=1, max_size=12), children, max_size=6).map(
                lambda d: nbt.compound(d)),
        ),
        max_leaves=8,
    )


@given(_nbt_values())
@settings(max_examples=150)
def test_nbt_binary_roundtrip(tag: nbt.NbtTag):
    data = nbt.dumps(tag, endian="<", name="root")
    back = nbt.loads(data, endian="<")
    assert back.type == tag.type
    assert back.value == tag.value


@given(st.integers(1, 12), st.integers(1, 12), st.integers(1, 12))
@settings(max_examples=100)
def test_zyx_index_coords_inverse(sx: int, sy: int, sz: int):
    g = VoxelGrid.new((sx, sy, sz))
    for i in range(g.volume):
        x, y, z = g.coords(i)
        assert g.index(x, y, z) == i
        assert 0 <= x < sx and 0 <= y < sy and 0 <= z < sz


@given(st.integers(2, 14), st.integers(2, 14), st.integers(2, 14), st.integers(0, 2**31 - 1))
@settings(max_examples=60)
def test_transform_invariants(sx: int, sy: int, sz: int, seed: int):
    import random
    rng = random.Random(seed)
    g = VoxelGrid.new((sx, sy, sz))
    for _ in range(rng.randint(1, 30)):
        x, y, z = rng.randrange(sx), rng.randrange(sy), rng.randrange(sz)
        set_cell(g, x, y, z, block_from("minecraft:oak_stairs",
                                        {"weirdo_direction": rng.randint(0, 3),
                                         "upside_down_bit": rng.randint(0, 1)}))
    # 4x rot90 = identity (size and cells)
    a = g
    for _ in range(4):
        a = a.transformed("rot90")
    assert a.size == g.size and a.primary == g.primary and a.secondary == g.secondary
    # mirror_x twice = identity
    b = g.transformed("mirror_x").transformed("mirror_x")
    assert b.size == g.size and b.primary == g.primary
    # rot90 then rot270 = identity
    c = g.transformed("rot90").transformed("rot270")
    assert c.size == g.size and c.primary == g.primary
    # rot180 twice = identity
    d = g.transformed("rot180").transformed("rot180")
    assert d.size == g.size and d.primary == g.primary
    # palette size preserved under every transform
    for kind in ("rot90", "rot180", "rot270", "mirror_x", "mirror_z", "transpose"):
        t = g.transformed(kind)
        assert len(t.palette) == len(g.palette)


@given(st.integers(1, 10), st.integers(1, 10), st.integers(1, 10), st.integers(0, 2**31 - 1))
@settings(max_examples=60)
def test_mcstructure_byte_roundtrip(sx: int, sy: int, sz: int, seed: int):
    import random
    rng = random.Random(seed)
    g = VoxelGrid.new((sx, sy, sz))
    for _ in range(rng.randint(0, 20)):
        set_cell(g, rng.randrange(sx), rng.randrange(sy), rng.randrange(sz),
                 block_from(rng.choice(["minecraft:stone", "minecraft:oak_log",
                                        "minecraft:glass"]),
                            {"pillar_axis": "x"} if rng.random() < 0.3 else None))
    for fmt, comp in ((1, 0), (2, 0), (2, 1)):
        data = mcstructure.dumps(g, format_version=fmt, compression=comp)
        g2 = mcstructure.loads(data)
        assert g2.size == g.size
        assert g2.primary == g.primary
        assert [e.name for e in g2.palette] == [e.name for e in g.palette]
        # re-dump is stable (idempotent bytes)
        assert mcstructure.dumps(g2, fmt, comp) == data


@given(st.binary(min_size=0, max_size=64))
@settings(max_examples=80)
def test_nbt_malformed_never_panics(data: bytes):
    try:
        nbt.loads(data, endian="<")
    except nbt.NbtError:
        pass
    try:
        mcstructure.loads(data)
    except mcstructure.StructureError:
        pass
