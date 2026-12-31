"""Jigsaw / structure_block connector recognition, validation and transform
preservation (P2.4).

Bedrock stores these as ordinary blocks plus block-entity NBT in
``block_position_data`` (keyed by flat cell index). This module recognizes
them, validates their identifiers, and rotates their directional fields
(``facing``, ``rotation``, int ``direction``) through transforms so connectors
survive `rot90`/`mirror` and `.mcstructure` round-trips intact.
"""

from __future__ import annotations

import re

from . import nbt
from .model import VoxelGrid

CONNECTOR_BLOCKS = {"minecraft:jigsaw", "minecraft:structure_block"}

_IDENT_RE = re.compile(r"^[a-z0-9_.-]+:[a-z0-9_./-]+$")

_ROT90 = {"north": "east", "east": "south", "south": "west", "west": "north"}
_ROT180 = {"north": "south", "east": "west", "south": "north", "west": "east"}
_ROT270 = {"east": "north", "south": "east", "west": "south", "north": "west"}
_MIRROR_X = {"east": "west", "west": "east", "north": "north", "south": "south"}
_MIRROR_Z = {"north": "south", "south": "north", "east": "east", "west": "west"}
_INT_ROT90 = {0: 3, 1: 0, 2: 1, 3: 2}       # bedrock int direction 0=S? mapped via cardinal below
_CARDINAL_INT = {"south": 0, "west": 1, "north": 2, "east": 3}
_CARDINAL_STR = {v: k for k, v in _CARDINAL_INT.items()}


def _be(data: dict[str, nbt.NbtTag]) -> dict[str, nbt.NbtTag]:
    be = nbt.get_compound(data, "block_entity_data")
    return be if be is not None else data


def find_connectors(grid: VoxelGrid) -> list[dict]:
    """All jigsaw/structure_block connectors: position, block, and fields."""
    out: list[dict] = []
    for idx in sorted(grid.block_position_data):
        e = grid.palette[grid.primary[idx]] if grid.primary[idx] >= 0 else None
        if e is None or e.name not in CONNECTOR_BLOCKS:
            # a connector block without NBT is still a connector (invalid)
            continue
        x, y, z = grid.coords(idx)
        be = _be(grid.block_position_data[idx])
        rec = {"at": [x, y, z], "block": e.name, "id": nbt.get_string(be, "id", "") or None}
        for key in ("name", "target", "pool", "final_state", "joint", "mode",
                    "facing", "rotation", "direction", "data", "metadata",
                    "sizeX", "sizeY", "sizeZ", "posX", "posY", "posZ"):
            v = be.get(key)
            if v is not None:
                rec[key] = v.value if hasattr(v, "value") else v
        out.append(rec)
    # connector blocks lacking NBT are reported as invalid markers
    for x, y, z, idx in grid.iter_cells("primary"):
        if idx < 0:
            continue
        e = grid.palette[idx]
        if e.name in CONNECTOR_BLOCKS and grid.index(x, y, z) not in grid.block_position_data:
            out.append({"at": [x, y, z], "block": e.name, "missing_nbt": True})
    return sorted(out, key=lambda r: r["at"])


def validate_connectors(grid: VoxelGrid) -> list[dict]:
    """Structural problems: missing NBT, malformed identifiers, bad modes."""
    problems: list[dict] = []
    for rec in find_connectors(grid):
        at = rec["at"]
        if rec.get("missing_nbt"):
            problems.append({"at": at, "code": "missing_block_entity",
                             "message": f"{rec['block']} at {at} has no block-entity NBT"})
            continue
        if rec["block"] == "minecraft:jigsaw":
            for key in ("name", "target", "pool"):
                v = rec.get(key)
                if v is not None and not _IDENT_RE.match(str(v)):
                    problems.append({"at": at, "code": "bad_identifier",
                                     "message": f"jigsaw {key}={v!r} is not a valid namespaced id"})
        elif rec["block"] == "minecraft:structure_block":
            mode = rec.get("mode")
            if mode is not None and str(mode) not in ("SAVE", "LOAD", "CORNER", "DETECT", "INVALID"):
                problems.append({"at": at, "code": "bad_mode",
                                 "message": f"structure_block mode={mode!r}"})
    return problems


def rotate_connector_data(data: dict[str, nbt.NbtTag], kind: str) -> None:
    """Rotate directional fields of a connector's block-entity NBT in place."""
    if kind not in ("rot90", "rot180", "rot270", "mirror_x", "mirror_z"):
        return
    table = {"rot90": _ROT90, "rot180": _ROT180, "rot270": _ROT270,
             "mirror_x": _MIRROR_X, "mirror_z": _MIRROR_Z}[kind]
    be = _be(data)
    for key in ("facing", "rotation", "direction"):
        v = be.get(key)
        if v is None:
            continue
        if v.type == nbt.TAG_STRING:
            cur = str(v.value)
            if cur in table:
                be[key] = nbt.string(table[cur])
        elif v.type in (nbt.TAG_BYTE, nbt.TAG_SHORT, nbt.TAG_INT, nbt.TAG_LONG):
            cur = int(v.value)
            cardinal = _CARDINAL_STR.get(cur)
            if cardinal is not None and cardinal in table:
                be[key] = nbt.integer(_CARDINAL_INT[table[cardinal]])


__all__ = ["CONNECTOR_BLOCKS", "find_connectors", "validate_connectors",
           "rotate_connector_data"]
