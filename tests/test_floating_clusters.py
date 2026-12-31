"""P0.3 — support rule semantics for find_floating_clusters.

Rule (CONSTRAINTS.md): supported = reachable from y=0 through solid voxels
where stacking up is free, horizontal moves consume a bounded overhang budget
(MAX_OVERHANG=2), and hanging decorations attach to any supported neighbor.
"""

from __future__ import annotations

from bedrock_forge.model import MAX_OVERHANG, VoxelGrid


def test_ground_and_columns_supported():
    g = VoxelGrid.new((6, 6, 6))
    for z in range(6):
        g.set(2, 0, z, "minecraft:stone")
    g.set(2, 1, 2, "minecraft:stone")
    g.set(2, 5, 2, "minecraft:stone")  # not connected below -> floats
    clusters = g.find_floating_clusters()
    assert len(clusters) == 1 and clusters[0] == [(2, 5, 2)]


def test_a_sideways_cantilever_beyond_overhang_budget_floats():
    # tall grounded wall at x=0; cantilever arm sticking out at height 4
    g = VoxelGrid.new((8, 8, 3))
    for y in range(8):
        g.set(0, y, 1, "minecraft:stone")
    for x in range(1, 1 + MAX_OVERHANG + 3):  # arm of length MAX+3
        g.set(x, 4, 1, "minecraft:oak_planks")
    clusters = g.find_floating_clusters()
    floating = {c for cl in clusters for c in cl}
    # cells within the overhang budget are supported, the tip is not
    assert (1, 4, 1) not in floating
    assert (MAX_OVERHANG, 4, 1) not in floating
    assert (MAX_OVERHANG + 1, 4, 1) in floating
    assert (MAX_OVERHANG + 2, 4, 1) in floating


def test_b_overhang_on_pillars_supported_but_not_beyond():
    g = VoxelGrid.new((10, 4, 3))
    # two pillars
    for y in range(3):
        g.set(2, y, 1, "minecraft:oak_log", {"pillar_axis": "y"})
        g.set(6, y, 1, "minecraft:oak_log", {"pillar_axis": "y"})
    # slab resting exactly on the pillars (overhang on pillars/brackets)
    for x in range(2, 7):
        g.set(x, 3, 1, "minecraft:oak_planks")
    assert g.find_floating_clusters() == []
    # extend the slab past the last pillar: within MAX_OVERHANG still supported,
    # beyond it the unsupported overhang floats
    for x in range(7, 10):
        g.set(x, 3, 1, "minecraft:oak_planks")
    clusters = g.find_floating_clusters()
    floating = {c for cl in clusters for c in cl}
    assert (MAX_OVERHANG - 1 + 7 - 1, 3, 1) not in floating  # x=8, dist 2
    assert (9, 3, 1) in floating  # dist 3 > MAX_OVERHANG


def test_c_disconnected_island_floats():
    g = VoxelGrid.new((8, 8, 8))
    g.set(0, 0, 0, "minecraft:stone")
    for x in range(3, 6):
        for y in range(4, 6):
            for z in range(3, 6):
                g.set(x, y, z, "minecraft:stone")
    clusters = g.find_floating_clusters()
    assert len(clusters) == 1 and len(clusters[0]) == 18


def test_hanging_decorations_exempt_only_when_attached():
    g = VoxelGrid.new((6, 6, 6))
    g.set(0, 0, 0, "minecraft:stone")
    g.set(0, 1, 0, "minecraft:stone")
    g.set(1, 1, 0, "minecraft:vine", {"vine_direction_bits": 2})  # attached to wall
    assert g.find_floating_clusters() == []
    # a lone vine in mid-air is floating
    g.set(4, 4, 4, "minecraft:vine", {"vine_direction_bits": 2})
    clusters = g.find_floating_clusters()
    assert clusters == [[(4, 4, 4)]]


def test_medieval_house_gate_zero_floating():
    from bedrock_forge.generators import generate
    for w, d, s, seed in [(46, 38, 3, 42), (28, 24, 3, 42), (60, 50, 4, 7), (24, 22, 3, 1)]:
        g = generate("medieval-house", width=w, depth=d, stories=s, seed=seed)
        assert g.find_floating_clusters() == [], (w, d, s, seed)
        assert len(g.distinct_blocks()) >= 25
