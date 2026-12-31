"""Medieval timber-framed house — a composition of generator parts.

Not a hardcoded special case: every section delegates to
:mod:`bedrock_forge.generators.parts`, and the same parts build the 15 other
registered generators. Deterministic from ``seed``; valid Bedrock 1.26.70
permutations; >= 25 distinct blocks; zero floating clusters.
"""

from __future__ import annotations

import random

from ..model import VoxelGrid
from . import parts


def generate_medieval_house(
    width: int = 46,
    depth: int = 38,
    stories: int = 3,
    seed: int = 42,
    style: str = "timberframe",
) -> VoxelGrid:
    """Generate a medieval house (composition of parts).

    ``style`` selects the wall infill: ``timberframe`` (default), ``stone``
    or ``plaster`` — see :data:`parts.WALL_STYLES`.
    """
    if style not in parts.WALL_STYLES:
        raise ValueError(f"unknown style {style!r}; choose from {sorted(parts.WALL_STYLES)}")
    width = max(24, int(width))
    depth = max(22, int(depth))
    stories = max(3, int(stories))
    rng = random.Random(int(seed))

    story_h = 5
    base_y = 2
    roof_h = 8
    height = base_y + stories * story_h + roof_h + 4

    grid = VoxelGrid.new((width, height, depth), fill=-1)

    hx0, hx1 = 6, width - 6
    hz0, hz1 = 7, depth - 7
    cx = (hx0 + hx1) // 2
    found_top = base_y + 2

    parts.terrain_pad(grid, rng, width, depth)
    parts.gravel_path(grid, rng, cx, hz0)
    parts.foundation(grid, rng, hx0, hz0, hx1, hz1, base_y, found_top)
    for s in range(stories):
        parts.story_frame(grid, rng, s, hx0, hz0, hx1, hz1, found_top, story_h, cx, style)
    door_y = found_top + 1
    parts.doorway(grid, cx, hz0, door_y)
    parts.ladder(grid, hx0, hz0, found_top, stories, story_h)
    parts.gable_roof(grid, hx0, hz0, hx1, hz1, found_top, stories, story_h, height, cx)
    roof_y0 = found_top + stories * story_h
    parts.chimney(grid, hx1, hz1, base_y, height, roof_y0, (hz1 + 2 - (hz0 - 2)) // 2)
    parts.interior_props(grid, hx0, hz0, hz1, found_top)
    parts.yard_props(grid, rng, width, depth, hx0, hz0, hx1, hz1, base_y, found_top, story_h)

    return grid


__all__ = ["generate_medieval_house"]
