"""Versioned Bedrock block-state rotation/mirror tables (per ``--bedrock-version``).

Rotating a structure must rotate **directional block states**, not just voxel
positions. The value encodings below are grounded in primary-source mapping tables
(HiveGamesOSS/Chunker, MIT — ``BedrockStateTypes.java``; see
``docs/REFERENCES.md``):

- ``weirdo_direction`` (stairs): int, 0=EAST, 1=WEST, 2=SOUTH, 3=NORTH
- ``direction`` (doors/trapdoors int): 0=EAST, 1=SOUTH, 2=WEST, 3=NORTH
- ``facing_direction`` (6-way int, ladder/barrel/...): 0=DOWN, 1=UP, 2=NORTH,
  3=SOUTH, 4=WEST, 5=EAST
- ``minecraft:cardinal_direction``, ``torch_facing_direction``,
  ``minecraft:block_face``: literal strings (north/east/south/west, up/down/top)
- ``pillar_axis``: literal x/y/z
- ``vine_direction_bits``: bitmask, bit0=south, bit1=west, bit2=north, bit3=east
- ``minecraft:connection_<dir>`` (fences, panes, walls): per-direction byte flags
- ``minecraft:corner`` (stairs): left/right swap under mirror
- ``door_hinge_bit``: flips under mirror (handedness), unchanged by rotation

Rotation convention (matches :meth:`VoxelGrid.transformed`): ``rot90`` maps
``(x, y, z) -> (sz-1-z, y, x)`` with +x=east, +z=south, i.e. compass
**north -> east -> south -> west -> north**. ``rot270`` is the inverse,
``rot180`` = two ``rot90``. Mirrors: ``mirror_x`` flips east/west,
``mirror_z`` flips north/south.
"""

from __future__ import annotations

# Compass rotation maps for literal string directions.
_ROT90 = {"north": "east", "east": "south", "south": "west", "west": "north"}
_ROT180 = {"north": "south", "east": "west", "south": "north", "west": "east"}
_ROT270 = {"east": "north", "south": "east", "west": "south", "north": "west"}
_MIRROR_X = {"east": "west", "west": "east", "north": "north", "south": "south"}
_MIRROR_Z = {"north": "south", "south": "north", "east": "east", "west": "west"}
_STRING_MAPS = {
    "rot90": _ROT90, "rot180": _ROT180, "rot270": _ROT270,
    "mirror_x": _MIRROR_X, "mirror_z": _MIRROR_Z,
}

# Literal-string directional states (horizontal values rotate; up/down/top/
# unknown are invariant under horizontal rotation/mirror).
_STRING_DIRECTION_STATES = {
    "minecraft:cardinal_direction",
    "torch_facing_direction",
    "minecraft:block_face",
}

# int state -> per-value lookup tables, keyed by transform kind.
# Derived from the Chunker encodings documented in the module docstring.
_INT_TABLES: dict[str, dict[str, list[int]]] = {
    # weirdo_direction: 0=E,1=W,2=S,3=N
    "weirdo_direction": {
        "rot90": [2, 3, 1, 0],
        "rot180": [1, 0, 3, 2],
        "rot270": [3, 2, 0, 1],
        "mirror_x": [1, 0, 2, 3],
        "mirror_z": [0, 1, 3, 2],
    },
    # direction (door/trapdoor): 0=E,1=S,2=W,3=N
    "direction": {
        "rot90": [1, 2, 3, 0],
        "rot180": [2, 3, 0, 1],
        "rot270": [3, 0, 1, 2],
        "mirror_x": [2, 1, 0, 3],
        "mirror_z": [0, 3, 2, 1],
    },
    # facing_direction 6-way: 0=DOWN,1=UP,2=N,3=S,4=W,5=E
    "facing_direction": {
        "rot90": [0, 1, 5, 4, 2, 3],
        "rot180": [0, 1, 3, 2, 5, 4],
        "rot270": [0, 1, 4, 5, 3, 2],
        "mirror_x": [0, 1, 2, 3, 5, 4],
        "mirror_z": [0, 1, 3, 2, 4, 5],
    },
}

# pillar_axis: rot90/rot270 swap x and z (rotation about the Y axis).
_AXIS_MAPS = {
    "rot90": {"x": "z", "z": "x", "y": "y"},
    "rot270": {"x": "z", "z": "x", "y": "y"},
    "rot180": {"x": "x", "z": "z", "y": "y"},
    "mirror_x": {"x": "x", "z": "z", "y": "y"},
    "mirror_z": {"x": "x", "z": "z", "y": "y"},
}

# minecraft:connection_<dir> keys rotate with the block.
_CONNECTION_KEY_MAPS = {
    "rot90": {"north": "east", "east": "south", "south": "west", "west": "north"},
    "rot180": _ROT180,
    "rot270": _ROT270,
    "mirror_x": {"east": "west", "west": "east", "north": "north", "south": "south"},
    "mirror_z": {"north": "south", "south": "north", "east": "east", "west": "west"},
}

# Stair corner: left/right flip under mirror.
_CORNER_MIRROR = {
    "inner_left": "inner_right", "inner_right": "inner_left",
    "outer_left": "outer_right", "outer_right": "outer_left",
    "none": "none",
}

_KINDS = {"rot90", "rot180", "rot270", "mirror_x", "mirror_z", "transpose", "identity"}


def _transform_vine_bits(value: int, kind: str) -> int:
    b = int(value) & 0xF
    if kind == "rot90":       # S->W->N->E->S : shift bits left, wrap bit3->bit0
        return ((b << 1) & 0xF) | ((b >> 3) & 1)
    if kind == "rot270":      # inverse
        return (b >> 1) | ((b & 1) << 3)
    if kind == "rot180":
        return ((b & 0b0101) << 1) | ((b & 0b1010) >> 1)
    if kind == "mirror_x":    # east(bit3) <-> west(bit1)
        return (b & 0b0101) | (((b >> 1) & 1) << 3) | (((b >> 3) & 1) << 1)
    if kind == "mirror_z":    # north(bit2) <-> south(bit0)
        return (b & 0b1010) | (((b >> 2) & 1) << 0) | ((b & 1) << 2)
    return b


def transform_states(states: dict[str, object], kind: str,
                    bedrock_version: str = "1.26.70") -> dict[str, object]:
    """Return ``states`` rotated/mirrored for transform ``kind``.

    Unknown states are passed through unchanged (lossless). The table is
    versioned by ``bedrock_version``; only ``1.26.70`` is shipped today.
    """
    if kind not in _KINDS:
        raise ValueError(f"unknown transform kind {kind!r}")
    if kind in ("identity", "transpose"):
        # transpose swaps x/z axes like rot90 for axis purposes; directional
        # semantics of a pure transpose are not well-defined for blocks, so we
        # only remap the axis and connection keys.
        pass
    out: dict[str, object] = {}
    for sname, sval in states.items():
        if sname in _INT_TABLES and isinstance(sval, int) and not isinstance(sval, bool):
            table = _INT_TABLES[sname].get(kind if kind != "transpose" else "rot90")
            if table and 0 <= sval < len(table):
                out[sname] = table[sval]
                continue
            out[sname] = sval
        elif sname in _STRING_DIRECTION_STATES and isinstance(sval, str):
            m = _STRING_MAPS.get(kind, _STRING_MAPS["rot180"] if kind == "transpose" else {})
            out[sname] = m.get(sval, sval)
        elif sname == "pillar_axis" and isinstance(sval, str):
            out[sname] = _AXIS_MAPS.get(kind, _AXIS_MAPS["rot180"]).get(sval, sval)
        elif sname == "vine_direction_bits" and isinstance(sval, int) and not isinstance(sval, bool):
            out[sname] = _transform_vine_bits(sval, kind if kind != "transpose" else "rot90")
        elif sname.startswith("minecraft:connection_") and isinstance(sval, int):
            d = sname.rsplit("_", 1)[-1]
            m = _CONNECTION_KEY_MAPS.get(kind, _CONNECTION_KEY_MAPS["rot180"])
            out[f"minecraft:connection_{m.get(d, d)}"] = sval
        elif sname == "minecraft:corner" and isinstance(sval, str):
            if kind in ("mirror_x", "mirror_z", "transpose"):
                out[sname] = _CORNER_MIRROR.get(sval, sval)
            else:
                out[sname] = sval
        elif sname == "door_hinge_bit" and isinstance(sval, int) and not isinstance(sval, bool):
            if kind in ("mirror_x", "mirror_z", "transpose"):
                out[sname] = 1 - sval
            else:
                out[sname] = sval
        else:
            out[sname] = sval
    return out


__all__ = ["transform_states"]
