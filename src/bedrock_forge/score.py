"""`forge score <build>` — quality gates with a numeric score (P2.5).

Hard gates (any failure → `pass: false`, exit code 1):

- catalog validation clean (against the selected --bedrock-version)
- zero floating clusters
- door/entry clearance clean
- jigsaw/structure_block connectors valid
- non-empty, within 512³ bounds, palette <= 1024 entries

Score (0–100) = weighted: validation 25, support/floating 25, doors 15,
connectors 10, enclosed interior ratio 15, size/palette hygiene 10.
"""

from __future__ import annotations

from . import checks
from .catalog import load_catalog
from .model import VoxelGrid


def score_build(grid: VoxelGrid, bedrock_version: str = "1.26.70") -> dict:
    cat = load_catalog(bedrock_version)
    rep = checks.check_structure(grid, cat)
    errs = len(rep["validation_errors"])
    floats = rep["floating_clusters"]
    doors = len(rep["door_clearance_problems"])
    conns = len(rep["connector_problems"])
    filled = rep["filled"]
    vol = rep["volume"]
    enclosed = rep["enclosed_interior"]["enclosed_cells"]
    pal = len(grid.palette)

    gates = {
        "catalog_validation": errs == 0,
        "no_floating_clusters": floats == 0,
        "door_clearance": doors == 0,
        "connectors_valid": conns == 0,
        "non_empty": filled > 0,
        "within_bounds": max(grid.size) <= 512,
        "palette_limit": pal <= 1024,
    }
    interior_ratio = (enclosed / filled) if filled else 0.0
    score = (
        25 * (1.0 if gates["catalog_validation"] else 0.0)
        + 25 * (1.0 if gates["no_floating_clusters"] else max(0.0, 1.0 - floats / 10))
        + 15 * (1.0 if gates["door_clearance"] else max(0.0, 1.0 - doors / 5))
        + 10 * (1.0 if gates["connectors_valid"] else 0.0)
        + 15 * min(1.0, interior_ratio * 4)   # some enclosed interior is good
        + 10 * (1.0 if gates["within_bounds"] and gates["palette_limit"] else 0.0)
    )
    passed = all(gates.values())
    return {
        "pass": passed,
        "score": round(score, 2),
        "bedrock_version": bedrock_version,
        "gates": gates,
        "metrics": {
            "size": list(grid.size),
            "filled": filled,
            "volume": vol,
            "palette": pal,
            "distinct_blocks": rep["distinct_blocks"],
            "validation_errors": errs,
            "floating_clusters": floats,
            "door_clearance_problems": doors,
            "connector_problems": conns,
            "enclosed_interior_cells": enclosed,
            "interior_ratio": round(interior_ratio, 4),
        },
    }


__all__ = ["score_build"]
