"""Bedrock geometry JSON / Blockbench-style export (P2.2).

`export_bbmodel` writes a JSON document describing the structure's bounding
box, palette and a per-block unit-cube geometry in the Bedrock geometry format
(`minecraft:geometry` 1.16.0), suitable as a starting point for
Blockbench `.bbmodel` authoring. Export-only; no Mojang assets are vendored.
"""

from __future__ import annotations

import json
from typing import Any

from .model import VoxelGrid


def export_bbmodel(grid: VoxelGrid) -> dict[str, Any]:
    """Return the bbmodel-style JSON document for ``grid``."""
    b = grid.bounds()
    blocks = []
    for i, e in enumerate(grid.palette):
        blocks.append({
            "name": e.name,
            "states": {k: v for k, v in e.states.items()},
            "geometry": {
                "format_version": "1.16.0",
                "minecraft:geometry": [{
                    "description": {"identifier": f"geometry.bedrock_forge.{i}",
                                    "texture_width": 16, "texture_height": 16},
                    "bones": [{
                        "name": "block",
                        "pivot": [0, 0, 0],
                        "cubes": [{"origin": [0, 0, 0], "size": [16, 16, 16],
                                    "uv": [0, 0]}],
                    }],
                }],
            },
        })
    doc = {
        "format": "bedrock-forge-bbmodel",
        "format_version": "1.16.0",
        "name": "bedrock-forge export",
        "size": list(grid.size),
        "bounds": [list(b[0]), list(b[1])] if b else None,
        "palette_count": len(grid.palette),
        "blocks": blocks,
        "note": "Unit-cube placeholder geometry per palette entry; replace with "
                "real models in Blockbench. Export-only, no Mojang assets.",
    }
    return doc


def dump_bbmodel(grid: VoxelGrid, path: str) -> int:
    from .io_utils import atomic_write_text, safe_join
    p = safe_join(path)
    text = json.dumps(export_bbmodel(grid), indent=2)
    atomic_write_text(p, text)
    return len(text)


__all__ = ["export_bbmodel", "dump_bbmodel"]
