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
}


def generate(kind: str, **kwargs: object) -> VoxelGrid:
    if kind not in GENERATORS:
        raise ValueError(f"Unknown generator {kind!r}. Available: {sorted(GENERATORS)}")
    return GENERATORS[kind](**kwargs)


__all__ = ["GENERATORS", "generate", "generate_medieval_house"]
