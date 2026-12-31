"""Parameterized structure generators (P2.2).

All generators emit a :class:`~bedrock_forge.model.VoxelGrid` from high-level
parameters and a deterministic ``seed``. ``medieval-house`` is a composition of
:mod:`bedrock_forge.generators.parts`; the other 15 generators are small
compositions of the same parts.
"""

from __future__ import annotations

from typing import Callable

from ..model import VoxelGrid
from .medieval_house import generate_medieval_house
from .buildings import generate_barn, generate_lighthouse, generate_market_stall
from . import parts

GENERATORS: dict[str, Callable[..., VoxelGrid]] = {
    "medieval-house": generate_medieval_house,
    "foundation": parts.generate_foundation,
    "timber-frame": parts.generate_timber_frame,
    "wall-windowed": parts.generate_wall_windowed,
    "doorway": parts.generate_doorway,
    "gable-roof": parts.generate_gable_roof,
    "hip-roof": parts.generate_hip_roof,
    "dormer": parts.generate_dormer,
    "overhang": parts.generate_overhang,
    "balcony": parts.generate_balcony,
    "chimney": parts.generate_chimney,
    "window-box": parts.generate_window_box,
    "lantern": parts.generate_lantern,
    "fence-run": parts.generate_fence_run,
    "path": parts.generate_path,
    "terrain-pad": parts.generate_terrain_pad,
    "detail-pass": parts.generate_detail_pass,
    "barn": generate_barn,
    "lighthouse": generate_lighthouse,
    "market-stall": generate_market_stall,
    "stair-run": parts.generate_stair_run,
}

# Documented parameter bounds (docs/generators.md). Invalid values raise
# ValueError BEFORE the generator runs, so no file is ever written.
PARAM_BOUNDS = {
    "width": (8, 256),
    "depth": (8, 256),
    "stories": (1, 8),
}


def generate(kind: str, **kwargs: object) -> VoxelGrid:
    if kind not in GENERATORS:
        raise ValueError(f"Unknown generator {kind!r}. Available: {sorted(GENERATORS)}")
    for pname, (lo, hi) in PARAM_BOUNDS.items():
        if pname in kwargs:
            v = kwargs[pname]
            if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
                raise ValueError(
                    f"parameter {pname!r} must be an int in [{lo}, {hi}], got {v!r}")
    return GENERATORS[kind](**kwargs)


__all__ = ["GENERATORS", "generate", "generate_medieval_house"]
