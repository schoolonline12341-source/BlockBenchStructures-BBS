"""``.mcstructure`` reader/writer (Bedrock structure format, v1 and v2).

Primary spec: https://wiki.bedrock.dev/nbt/mcstructure

Layout (Bedrock little-endian NBT, no 8-byte header):
    root (Compound)
      format_version   Int   1 or 2
      size             List<Int>  [x, y, z]
      structure        Compound   (v1/v2 plain)
                     | ByteArray  (v2 compression=1: zlib of the structure
                                  compound serialized as NBT)
      structure_world_origin  List<Int>  [x, y, z]
      compression      Int   optional, v2 only; 1 = zlib the ``structure`` compound
      <unknown fields preserved>

    structure (Compound)
      block_indices    [ layer0, layer1 ]   ZYX order, -1 = structure void
                                 v1: List<Int> x2
                                 v2: IntArray primary, IntArray secondary
                                     (secondary omitted when empty)
      entities         List<Compound>       (usually empty)
      palette          Compound
        default        Compound
          block_palette Compound            key -> {name, states, version}
      block_position_data Compound          str(flat_index) -> Compound
      <unknown fields preserved>

Lossless guarantees:
- unknown root/structure/palette fields survive a read-modify-write
- ``structure_world_origin`` preserved
- palette entry raw compounds preserved verbatim
- ``block_position_data`` and ``entities`` preserved
"""

from __future__ import annotations

import zlib
from typing import Any

from . import nbt
from .model import CURRENT_BLOCK_VERSION, PaletteEntry, VoxelGrid

MAX_DIMENSION = 512  # defensive bound for hostile input; not a Bedrock save limit


class StructureError(ValueError):
    """Raised on malformed ``.mcstructure`` input or invalid write options."""


def _require(cond: bool, msg: str) -> None:
    if not cond:
        raise StructureError(msg)


def _int_list_tag(values: list[int]) -> nbt.NbtTag:
    return nbt.list_(nbt.TAG_INT, values)


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------

def _decode_block_indices(payload: object, expected: int, where: str) -> list[int]:
    """Decode one layer payload (raw NBT value) into a list of ints."""
    if isinstance(payload, nbt.NbtTag):
        if payload.type == nbt.TAG_LIST:
            elem, values = payload.value
            _require(elem == nbt.TAG_INT,
                     f"{where}: expected List<Int>, got List<{nbt.TAG_NAMES.get(elem, elem)}>")
            out = [int(v) for v in values]
        elif payload.type == nbt.TAG_INT_ARRAY:
            out = [int(v) for v in payload.value]
        else:
            raise StructureError(
                f"{where}: expected List<Int> or IntArray, got "
                f"{nbt.TAG_NAMES.get(payload.type, payload.type)}"
            )
    elif isinstance(payload, tuple) and len(payload) == 2:
        # raw List payload: (elem_type, values)
        elem, values = payload
        _require(elem == nbt.TAG_INT,
                 f"{where}: expected List<Int>, got List<{nbt.TAG_NAMES.get(elem, elem)}>")
        out = [int(v) for v in values]
    elif isinstance(payload, list):
        # raw IntArray payload
        out = [int(v) for v in payload]
    else:
        raise StructureError(f"{where}: unexpected block-index payload {type(payload)!r}")
    _require(len(out) == expected, f"{where}: {len(out)} cells, expected {expected}")
    return out


def _palette_order(block_palette: dict[str, nbt.NbtTag]) -> list[str]:
    """Return palette keys in index order.

    Bedrock writes keys ``"0".."n-1"``. We resolve numerically when the key set
    is exactly the canonical integer set; otherwise we fall back to file order.
    """
    keys = list(block_palette.keys())
    numeric = []
    ok = True
    for k in keys:
        try:
            numeric.append(int(k))
        except (TypeError, ValueError):
            ok = False
            break
    if ok and sorted(numeric) == list(range(len(keys))):
        return [k for _, k in sorted(zip(numeric, keys))]
    return keys


def loads(data: bytes) -> VoxelGrid:
    """Parse a ``.mcstructure`` byte string into a :class:`VoxelGrid`.

    Accepts v1 and v2, uncompressed and v2 ``compression=1``.
    Raises :class:`StructureError` on malformed input.

    Uses the Rust core (``crates/forge-core``) when its binary is available;
    otherwise falls back to the pure-Python codec below (identical bytes).
    """
    from . import rust_core
    if rust_core.available():
        try:
            return rust_core.default_core().loads(data)
        except rust_core.RustCoreError as e:
            raise StructureError(str(e)) from e
    try:
        root_tag = nbt.loads(data, endian="<")
    except nbt.NbtError as e:
        raise StructureError(f"invalid NBT: {e}") from e
    root = nbt.compound_dict(root_tag)

    fmt = nbt.get_int(root, "format_version")
    _require(fmt in (1, 2), f"unsupported format_version {fmt!r} (expected 1 or 2)")

    size = nbt.get_int_list(root, "size")
    _require(size is not None and len(size) == 3, "root must have size = List<Int> of length 3")
    sx, sy, sz = (int(v) for v in size)
    _require(sx > 0 and sy > 0 and sz > 0, f"invalid size {size!r}")
    _require(sx <= MAX_DIMENSION and sy <= MAX_DIMENSION and sz <= MAX_DIMENSION,
             f"size {size!r} exceeds defensive bound {MAX_DIMENSION}")
    volume = sx * sy * sz
    _require(volume <= 200_000_000, f"structure too large: {volume} cells")

    compression = nbt.get_int(root, "compression", 0) or 0
    _require(compression in (0, 1), f"unsupported compression {compression!r}")

    origin = nbt.get_int_list(root, "structure_world_origin") or [0, 0, 0]
    if len(origin) != 3:
        origin = [0, 0, 0]

    struct_tag = root.get("structure")
    _require(struct_tag is not None, "root is missing required 'structure' tag")
    if compression == 1:
        _require(struct_tag.type == nbt.TAG_BYTE_ARRAY,
                 "compression=1 requires 'structure' to be a ByteArray")
        try:
            raw = zlib.decompress(bytes(struct_tag.value))
        except zlib.error as e:
            raise StructureError(f"cannot decompress structure: {e}") from e
        try:
            inner = nbt.loads(raw, endian="<")
        except nbt.NbtError as e:
            raise StructureError(f"invalid compressed structure NBT: {e}") from e
        structure = nbt.compound_dict(inner)
    else:
        _require(struct_tag.type == nbt.TAG_COMPOUND,
                 "uncompressed 'structure' must be a Compound")
        structure = struct_tag.value  # type: ignore[assignment]

    grid = VoxelGrid(
        size=(sx, sy, sz),
        format_version=fmt,
        compression=compression,
        structure_world_origin=(int(origin[0]), int(origin[1]), int(origin[2])),
    )

    # --- block_indices ---
    bi = structure.get("block_indices")
    _require(bi is not None, "structure is missing 'block_indices'")
    _require(bi.type == nbt.TAG_LIST, "block_indices must be a List")
    elem, layers = bi.value
    _require(elem == nbt.TAG_LIST or elem == nbt.TAG_INT_ARRAY,
             f"block_indices elements must be List/IntArray, got {nbt.TAG_NAMES.get(elem, elem)}")
    _require(len(layers) >= 1, "block_indices must have at least one layer")

    grid.primary = _decode_block_indices(layers[0], volume, "block_indices[0]")
    if len(layers) >= 2:
        grid.secondary = _decode_block_indices(layers[1], volume, "block_indices[1]")
    else:
        grid.secondary = [-1] * volume

    # --- palette ---
    palette = nbt.get_compound(structure, "palette")
    default = nbt.get_compound(palette, "default") if palette else None
    block_palette = nbt.get_compound(default, "block_palette") if default else None
    _require(block_palette is not None, "structure.palette.default.block_palette is required")
    order = _palette_order(block_palette)
    for key in order:
        entry_tag = block_palette[key]
        _require(entry_tag.type == nbt.TAG_COMPOUND,
                 f"palette entry {key!r} must be a Compound")
        grid.palette.append(PaletteEntry.from_nbt(entry_tag.value))  # type: ignore[arg-type]
    grid._rebuild_index()

    # --- block_position_data ---
    bpd = nbt.get_compound(structure, "block_position_data")
    if bpd:
        for key, val in bpd.items():
            _require(val.type == nbt.TAG_COMPOUND,
                     f"block_position_data[{key!r}] must be a Compound")
            try:
                idx = int(key)
            except ValueError:
                continue
            grid.block_position_data[idx] = {k: nbt.deep_copy_tag(v) for k, v in val.value.items()}

    # --- entities ---
    ent = nbt.get_list(structure, "entities")
    if ent:
        elem_type, values = ent
        for v in values:
            if isinstance(v, dict):
                grid.entities.append({k: nbt.deep_copy_tag(t) for k, t in v.items()})
            elif isinstance(v, nbt.NbtTag) and v.type == nbt.TAG_COMPOUND:
                grid.entities.append({k: nbt.deep_copy_tag(t) for k, t in v.value.items()})

    # --- preserve unknown fields ---
    known_root = {"format_version", "size", "structure", "structure_world_origin", "compression"}
    for k, v in root.items():
        if k not in known_root:
            grid.extra_root[k] = nbt.deep_copy_tag(v)
    known_struct = {"block_indices", "palette", "block_position_data", "entities"}
    for k, v in structure.items():
        if k not in known_struct:
            grid.extra_structure[k] = nbt.deep_copy_tag(v)

    return grid


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------

def _structure_compound(grid: VoxelGrid, fmt: int, include_secondary: bool) -> dict[str, nbt.NbtTag]:
    structure: dict[str, nbt.NbtTag] = {}

    if fmt == 1:
        # raw List<Int> payloads: (elem_type, values)
        layer_payloads: list = [(nbt.TAG_INT, list(grid.primary))]
        if include_secondary or any(v != -1 for v in grid.secondary):
            layer_payloads.append((nbt.TAG_INT, list(grid.secondary)))
        else:
            layer_payloads.append((nbt.TAG_INT, [-1] * grid.volume))
        structure["block_indices"] = nbt.NbtTag(nbt.TAG_LIST, (nbt.TAG_LIST, layer_payloads))
    else:
        # raw IntArray payloads: list[int]
        layer_payloads = [list(grid.primary)]
        if include_secondary or any(v != -1 for v in grid.secondary):
            layer_payloads.append(list(grid.secondary))
        structure["block_indices"] = nbt.NbtTag(nbt.TAG_LIST, (nbt.TAG_INT_ARRAY, layer_payloads))

    # entities
    ent_values = []
    for e in grid.entities:
        ent_values.append({k: nbt.deep_copy_tag(v) for k, v in e.items()})
    structure["entities"] = nbt.list_(nbt.TAG_COMPOUND, ent_values)

    # palette
    block_palette: dict[str, nbt.NbtTag] = {}
    for i, entry in enumerate(grid.palette):
        block_palette[str(i)] = nbt.compound(entry.to_nbt())
    structure["palette"] = nbt.compound({
        "default": nbt.compound({"block_palette": nbt.compound(block_palette)})
    })

    # block_position_data
    if grid.block_position_data:
        bpd: dict[str, nbt.NbtTag] = {}
        for idx, data in grid.block_position_data.items():
            bpd[str(idx)] = nbt.compound({k: nbt.deep_copy_tag(v) for k, v in data.items()})
        structure["block_position_data"] = nbt.compound(bpd)

    # unknown structure fields
    for k, v in grid.extra_structure.items():
        structure.setdefault(k, nbt.deep_copy_tag(v))
    return structure


def dumps(grid: VoxelGrid, format_version: int = 2, compression: int = 0,
          include_secondary: bool = True) -> bytes:
    """Serialize a grid to ``.mcstructure`` bytes.

    ``format_version``: 1 or 2 (2 recommended; 1 for older clients).
    ``compression``: 0 (plain) or 1 (v2 zlib the ``structure`` compound).

    Uses the Rust core when available (byte-identical to the Python codec);
    otherwise the pure-Python writer below runs.
    """
    from . import rust_core
    if rust_core.available():
        try:
            return rust_core.default_core().dumps_opts(grid, format_version, compression, include_secondary)
        except rust_core.RustCoreError:
            pass  # fall through to the Python writer
    _require(format_version in (1, 2), f"unsupported format_version {format_version}")
    _require(compression in (0, 1), f"unsupported compression {compression}")
    _require(not (format_version == 1 and compression == 1),
             "compression=1 requires format_version=2")

    structure = _structure_compound(grid, format_version, include_secondary)

    root: dict[str, nbt.NbtTag] = {}
    root["format_version"] = nbt.integer(format_version)
    root["size"] = _int_list_tag([grid.size[0], grid.size[1], grid.size[2]])
    root["structure_world_origin"] = _int_list_tag(list(grid.structure_world_origin))
    for k, v in grid.extra_root.items():
        root.setdefault(k, nbt.deep_copy_tag(v))

    if compression == 1:
        root["compression"] = nbt.integer(1)
        inner = nbt.dumps(nbt.compound(structure), endian="<", name="")
        root["structure"] = nbt.byte_array(zlib.compress(inner, 6))
    else:
        root["structure"] = nbt.compound(structure)

    return nbt.dumps(nbt.compound(root), endian="<", name="")


def dump(grid: VoxelGrid, path: str, format_version: int = 2, compression: int = 0,
         include_secondary: bool = True) -> None:
    """Atomic write of ``.mcstructure`` to ``path`` (path-traversal safe)."""
    from .io_utils import atomic_write_bytes, safe_join

    data = dumps(grid, format_version=format_version, compression=compression,
                 include_secondary=include_secondary)
    atomic_write_bytes(safe_join(path), data)


def load(path: str) -> VoxelGrid:
    """Read ``.mcstructure`` from ``path`` (path-traversal safe)."""
    from .io_utils import safe_join

    with open(safe_join(path), "rb") as f:
        return loads(f.read())


__all__ = ["StructureError", "loads", "dumps", "load", "dump", "MAX_DIMENSION"]
