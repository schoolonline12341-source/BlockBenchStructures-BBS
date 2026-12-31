"""Parameterized structure generators.

Generators emit a :class:`~bedrock_forge.model.VoxelGrid` from high-level
parameters and a deterministic ``seed``. The core engine is general-purpose;
each generator is registered in :data:`GENERATORS`.
"""

from __future__ import annotations

from typing import Callable

from ..model import VoxelGrid
from .medieval_house import generate_medieval_house

GENERATORS: dict[str, Callable[..., VoxelGrid]] = {
    "medieval-house": generate_medieval_house,
}


def generate(kind: str, **kwargs: object) -> VoxelGrid:
    if kind not in GENERATORS:
        raise ValueError(f"Unknown generator {kind!r}. Available: {sorted(GENERATORS)}")
    return GENERATORS[kind](**kwargs)


__all__ = ["GENERATORS", "generate", "generate_medieval_house"]
