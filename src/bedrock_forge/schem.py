"""Sponge schematic import (P2.2): Sponge v2/v3 `.schem` (big-endian Java NBT)
→ :class:`VoxelGrid` with a Java→Bedrock block/state mapping.

Lossy by nature (Java→Bedrock mapping); invalid Bedrock permutations are
dropped and counted, never fatal. Uses the big-endian reader in
:mod:`bedrock_forge.nbt` (``endian=">"``).
"""

from __future__ import annotations

from . import nbt
from .catalog import load_catalog, validate_block
from .model import VoxelGrid, entry_from_block

# Java "flattened" names match Bedrock for most blocks; notable renames here.
JAVA_TO_BEDROCK: dict[str, str] = {
    "minecraft:grass": "minecraft:grass_block",
    "minecraft:oak_wooden_slab": "minecraft:oak_slab",
    "minecraft:spruce_wooden_slab": "minecraft:spruce_slab",
    "minecraft:dark_oak_wooden_slab": "minecraft:dark_oak_slab",
    "minecraft:birch_wooden_slab": "minecraft:birch_slab",
    "minecraft:jungle_wooden_slab": "minecraft:jungle_slab",
    "minecraft:acacia_wooden_slab": "minecraft:acacia_slab",
    "minecraft:sign": "minecraft:standing_sign",
    "minecraft:oak_sign": "minecraft:oak_standing_sign",
}


class SchemError(ValueError):
    pass


def _parse_java_name(raw: str) -> tuple[str, dict[str, object]]:
    """Split 'minecraft:oak_stairs[facing=east,half=bottom]' into name+states."""
    if "[" in raw and raw.endswith("]"):
        name, props = raw.split("[", 1)
        states: dict[str, object] = {}
        for kv in props[:-1].split(","):
            if "=" in kv:
                k, v = kv.split("=", 1)
                if v in ("true", "false"):
                    states[k] = 1 if v == "true" else 0
                elif v.lstrip("-").isdigit():
                    states[k] = int(v)
                else:
                    states[k] = v
        return name, states
    return raw, {}


def _read_varint(buf: bytes, pos: int) -> tuple[int, int]:
    result = 0
    shift = 0
    while True:
        if pos >= len(buf):
            raise SchemError("truncated BlockData varint")
        b = buf[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if not (b & 0x80):
            return result, pos
        shift += 7
        if shift > 35:
            raise SchemError("varint too long")


def load_schem(data: bytes, bedrock_version: str = "1.26.70") -> tuple[VoxelGrid, dict]:
    """Parse Sponge v2/v3 .schem bytes. Returns (grid, stats)."""
    try:
        root = nbt.loads(data, endian=">")
    except nbt.NbtError as e:
        raise SchemError(f"invalid .schem NBT: {e}") from e
    if root.type != nbt.TAG_COMPOUND:
        raise SchemError("root is not a compound")
    r = root.value
    version = nbt.get_int(r, "Version", 1) or 1
    if version not in (2, 3):
        raise SchemError(f"unsupported Sponge schema version {version} (need 2 or 3)")

    pal = nbt.get_compound(r, "Palette")
    if not pal:
        raise SchemError("missing Palette")
    id_to_java: dict[int, str] = {}
    for name, tag in pal.items():
        id_to_java[int(tag.value)] = name

    data_tag = r.get("BlockData")
    if data_tag is None or data_tag.type != nbt.TAG_BYTE_ARRAY:
        raise SchemError("missing BlockData byte array")
    block_data = bytes(data_tag.value)

    w = nbt.get_int(r, "Width", 0) or 0
    h = nbt.get_int(r, "Height", 0) or 0
    l = nbt.get_int(r, "Length", 0) or 0
    if not (0 < w <= 512 and 0 < h <= 512 and 0 < l <= 512):
        raise SchemError(f"bad dimensions {w}x{h}x{l}")
    volume = w * h * l

    def cell_index(x: int, y: int, z: int) -> int:  # Sponge YZX order
        return (y * l + z) * w + x

    catalog = load_catalog(bedrock_version)
    out = VoxelGrid.new((w, h, l))
    java_to_entry: dict[str, int] = {}
    pos = 0
    dropped = 0
    mapped = 0
    for y in range(h):          # Sponge BlockData order is Y, then Z, then X
        for z in range(l):
            for x in range(w):
                block_id, pos = _read_varint(block_data, pos)
                raw = id_to_java.get(block_id)
                if raw is None:
                    dropped += 1
                    continue
                java_name, java_states = _parse_java_name(raw)
                if java_name in ("minecraft:air", "minecraft:cave_air", "minecraft:void_air"):
                    continue  # empty cell
                bedrock_name = JAVA_TO_BEDROCK.get(java_name, java_name)
                key = raw
                if key not in java_to_entry:
                    # translate a few Java-only state names
                    states = {k: v for k, v in java_states.items() if k != "waterlogged"}
                    err = validate_block(catalog, bedrock_name, states or None)
                    if err is not None:
                        java_to_entry[key] = -2  # dropped marker
                    else:
                        entry = entry_from_block(bedrock_name, states or None)
                        java_to_entry[key] = out.palette_lookup(entry)
                idx = java_to_entry[key]
                if idx == -2:
                    dropped += 1
                    continue
                out.primary[out.index(x, y, z)] = idx
                mapped += 1
    stats = {"version": version, "size": [w, h, l], "mapped": mapped,
             "dropped": dropped, "palette": len(out.palette)}
    return out, stats


__all__ = ["load_schem", "SchemError", "JAVA_TO_BEDROCK"]
