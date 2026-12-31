"""Core voxel model: palette, ZYX layers, block-entity data, transforms.

Design (see docs/DESIGN.md):
- Coordinates are ``(x, y, z)`` with ``y`` up. Index order is **ZYX**:
  ``index = (x * size_y + y) * size_z + z`` (Z fastest, then Y, then X).
- Two integer layers share one palette: primary (blocks) and secondary
  (waterlogging / overlay). ``-1`` means **structure void**.
- Palette entries dedupe identical ``(name, states)`` permutations.
- Unknown NBT fields (extra palette keys, ``block_position_data``,
  ``entities``, ``structure_world_origin``) are preserved on round-trip.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Iterator

from . import nbt
from .catalog import (
    CatalogError,
    get_block,
    load_catalog,
    normalize_block_name,
    state_nbt_type,
    validate_block,
)
from .state_rotation import transform_states

# Current Bedrock block-state version (1.26.x). See docs/REFERENCES.md.
CURRENT_BLOCK_VERSION = 18168865

# Blocks that may legitimately hang from a wall/ceiling without a block
# directly below (used by VoxelGrid.find_floating_clusters, rule 3).
# Matched exactly or by suffix (e.g. any "*_trapdoor").
HANGING_DECORATIONS: frozenset[str] = frozenset({
    "minecraft:vine",
    "minecraft:lantern",
    "minecraft:soul_lantern",
    "minecraft:torch",
    "minecraft:soul_torch",
    "minecraft:flower_pot",
    "minecraft:iron_chain",
    "minecraft:ladder",
    "minecraft:bell",
    "minecraft:painting",
})


# Maximum horizontal overhang (in voxels) allowed from a supported column
# before a voxel counts as floating. See CONSTRAINTS.md and
# VoxelGrid.find_floating_clusters.
MAX_OVERHANG = 2
MAX_PALETTE = 8192  # defensive bound; catalog holds 1507 blocks x states


def _is_hanging(name: str) -> bool:
    # Wall/ceiling-attached decorations: vines, lanterns, torches, flower
    # pots, chains, ladders, bells, paintings, trapdoors, signs, banners.
    # (Doors and carpets are deliberately NOT exempt: vanilla requires a solid
    # block below them.)
    return (
        name in HANGING_DECORATIONS
        or name.endswith("_trapdoor")
        or name.endswith("_sign")
        or name.endswith("_banner")
    )


def _heuristic_tag_type(value: object) -> int:
    """Fallback NBT tag type from the Python value (never from catalog)."""
    if isinstance(value, bool):
        return nbt.TAG_BYTE
    if isinstance(value, float):
        return nbt.TAG_FLOAT
    if isinstance(value, int):
        return nbt.TAG_INT
    if isinstance(value, str):
        return nbt.TAG_STRING
    raise ValueError(f"unsupported state value type: {type(value)!r}")


def _state_tag(state_type: int, value: object) -> nbt.NbtTag:
    """Build a state tag with an explicit NBT tag type (see docs/block-states.md)."""
    if state_type == nbt.TAG_BYTE:
        return nbt.byte(int(value))
    if state_type == nbt.TAG_SHORT:
        return nbt.short(int(value))
    if state_type == nbt.TAG_INT:
        return nbt.integer(int(value))
    if state_type == nbt.TAG_LONG:
        return nbt.long(int(value))
    if state_type == nbt.TAG_FLOAT:
        return nbt.float_(float(value))
    if state_type == nbt.TAG_DOUBLE:
        return nbt.double(float(value))
    if state_type == nbt.TAG_STRING:
        return nbt.string(str(value))
    raise ValueError(f"unsupported state tag type {state_type}")


@dataclass
class PaletteEntry:
    """One deduped block permutation."""

    name: str
    states: dict[str, object] = field(default_factory=dict)
    version: int = CURRENT_BLOCK_VERSION
    raw: dict[str, nbt.NbtTag] | None = None
    # NBT tag type per state name (see docs/block-states.md); filled from the
    # parsed original palette entry and from the committed catalog.
    state_types: dict[str, int] = field(default_factory=dict)

    def key(self) -> tuple:
        return (self.name, tuple(sorted((k, repr(v)) for k, v in self.states.items())))

    def state_tag_type(self, sname: str) -> int:
        """Resolve the NBT tag type for a state: parsed type, then catalog, then heuristic."""
        t = self.state_types.get(sname)
        if t is not None:
            return t
        try:
            cat = load_catalog()
            t = state_nbt_type(cat, self.name, sname)
        except Exception:
            t = None
        if t is not None:
            return t
        return _heuristic_tag_type(self.states[sname])

    def to_nbt(self) -> dict[str, nbt.NbtTag]:
        """Serialize to the palette compound (lossless with ``raw``).

        Without ``raw``, every state is written with its schema tag type
        (byte/int/float/string per the catalog — never coerced by Python type
        alone). See docs/block-states.md.
        """
        if self.raw is not None:
            return nbt.deep_copy_tag(nbt.NbtTag(nbt.TAG_COMPOUND, self.raw)).value  # type: ignore[return-value]
        out: dict[str, nbt.NbtTag] = {}
        out["name"] = nbt.string(self.name)
        state_tags: dict[str, nbt.NbtTag] = {}
        for sname, sval in self.states.items():
            state_tags[sname] = _state_tag(self.state_tag_type(sname), sval)
        out["states"] = nbt.compound(state_tags)
        out["version"] = nbt.integer(self.version)
        return out

    @classmethod
    def from_nbt(cls, compound: dict[str, nbt.NbtTag]) -> "PaletteEntry":
        raw = {k: nbt.deep_copy_tag(v) for k, v in compound.items()}
        name = ""
        if "name" in compound and compound["name"].type == nbt.TAG_STRING:
            name = str(compound["name"].value)
        states: dict[str, object] = {}
        state_types: dict[str, int] = {}
        if "states" in compound and compound["states"].type == nbt.TAG_COMPOUND:
            for k, tag in compound["states"].value.items():
                states[k] = tag.value
                state_types[k] = tag.type
        version = CURRENT_BLOCK_VERSION
        if "version" in compound and compound["version"].type in (
            nbt.TAG_INT, nbt.TAG_BYTE, nbt.TAG_SHORT, nbt.TAG_LONG
        ):
            version = int(compound["version"].value)
        return cls(name=name, states=states, version=version, raw=raw,
                   state_types=state_types)

    def copy(self) -> "PaletteEntry":
        return PaletteEntry(
            name=self.name,
            states=dict(self.states),
            version=self.version,
            raw={k: nbt.deep_copy_tag(v) for k, v in self.raw.items()} if self.raw is not None else None,
            state_types=dict(self.state_types),
        )


def entry_from_block(name: str, states: dict[str, object] | None = None) -> PaletteEntry:
    """Build a palette entry, resolving state NBT tag types from the catalog."""
    entry = PaletteEntry(name=normalize_block_name(name), states=dict(states or {}))
    try:
        cat = load_catalog()
        block = get_block(cat, entry.name)
        if block is not None:
            for sname in entry.states:
                t = state_nbt_type(cat, entry.name, sname)
                if t is not None:
                    entry.state_types[sname] = t
    except Exception:
        pass
    return entry


@dataclass
class VoxelGrid:
    """A Bedrock structure grid with two shared-palette layers."""

    size: tuple[int, int, int]
    primary: list[int] = field(default_factory=list)
    secondary: list[int] = field(default_factory=list)
    palette: list[PaletteEntry] = field(default_factory=list)
    block_position_data: dict[int, dict[str, nbt.NbtTag]] = field(default_factory=dict)
    entities: list[dict[str, nbt.NbtTag]] = field(default_factory=list)
    structure_world_origin: tuple[int, int, int] = (0, 0, 0)
    format_version: int = 2
    compression: int = 0
    # Unknown fields preserved on round-trip (lossless guarantee).
    extra_root: dict[str, nbt.NbtTag] = field(default_factory=dict)
    extra_structure: dict[str, nbt.NbtTag] = field(default_factory=dict)
    # reverse lookup cache is derived, never stored
    _palette_index: dict[tuple, int] = field(default_factory=dict, repr=False, compare=False)

    # -- construction -----------------------------------------------------
    @classmethod
    def new(cls, size: tuple[int, int, int], fill: int = -1) -> "VoxelGrid":
        sx, sy, sz = size
        n = sx * sy * sz
        return cls(
            size=(sx, sy, sz),
            primary=[fill] * n,
            secondary=[-1] * n,
        )

    # -- indexing ---------------------------------------------------------
    @property
    def volume(self) -> int:
        return self.size[0] * self.size[1] * self.size[2]

    def index(self, x: int, y: int, z: int) -> int:
        """ZYX flat index: ``(x * size_y + y) * size_z + z``."""
        sx, sy, sz = self.size
        return (x * sy + y) * sz + z

    def coords(self, index: int) -> tuple[int, int, int]:
        sx, sy, sz = self.size
        x = index // (sy * sz)
        rem = index % (sy * sz)
        y = rem // sz
        z = rem % sz
        return (x, y, z)

    def in_bounds(self, x: int, y: int, z: int) -> bool:
        sx, sy, sz = self.size
        return 0 <= x < sx and 0 <= y < sy and 0 <= z < sz

    # -- palette ----------------------------------------------------------
    def _rebuild_index(self) -> None:
        self._palette_index = {}
        for i, e in enumerate(self.palette):
            self._palette_index[e.key()] = i

    def palette_lookup(self, entry: PaletteEntry) -> int:
        if not self._palette_index:
            self._rebuild_index()
        key = entry.key()
        idx = self._palette_index.get(key)
        if idx is None:
            if len(self.palette) >= MAX_PALETTE:
                raise IndexError(f"palette full ({MAX_PALETTE} entries)")
            idx = len(self.palette)
            self.palette.append(entry)
            self._palette_index[key] = idx
        return idx

    def palette_entry(self, idx: int) -> PaletteEntry:
        if idx < 0 or idx >= len(self.palette):
            raise IndexError(f"palette index {idx} out of range ({len(self.palette)} entries)")
        return self.palette[idx]

    # -- get/set ----------------------------------------------------------
    def get(self, x: int, y: int, z: int, layer: str = "primary") -> int:
        if not self.in_bounds(x, y, z):
            raise IndexError(f"coordinate {(x, y, z)} out of bounds {self.size}")
        i = self.index(x, y, z)
        arr = self.primary if layer == "primary" else self.secondary
        return arr[i]

    def get_block(self, x: int, y: int, z: int, layer: str = "primary") -> PaletteEntry | None:
        idx = self.get(x, y, z, layer)
        if idx < 0:
            return None
        return self.palette_entry(idx)

    def set(
        self,
        x: int, y: int, z: int,
        block: str | PaletteEntry | None,
        states: dict[str, object] | None = None,
        layer: str = "primary",
    ) -> int:
        """Set a cell. ``block=None`` writes structure void (``-1``)."""
        if not self.in_bounds(x, y, z):
            raise IndexError(f"coordinate {(x, y, z)} out of bounds {self.size}")
        i = self.index(x, y, z)
        arr = self.primary if layer == "primary" else self.secondary
        if block is None:
            arr[i] = -1
            return -1
        entry = block if isinstance(block, PaletteEntry) else entry_from_block(block, states)
        idx = self.palette_lookup(entry)
        arr[i] = idx
        return idx

    def fill(self, block: str, states: dict[str, object] | None = None,
             region: tuple[tuple[int, int, int], tuple[int, int, int]] | None = None) -> int:
        """Fill a region (inclusive min, exclusive max). Returns palette index."""
        entry = entry_from_block(block, states)
        idx = self.palette_lookup(entry)
        (x0, y0, z0), (x1, y1, z1) = region or ((0, 0, 0), self.size)
        for x in range(x0, x1):
            for y in range(y0, y1):
                for z in range(z0, z1):
                    if self.in_bounds(x, y, z):
                        self.primary[self.index(x, y, z)] = idx
        return idx

    # -- iteration --------------------------------------------------------
    def iter_cells(self, layer: str = "primary") -> Iterator[tuple[int, int, int, int]]:
        """Yield ``(x, y, z, palette_index)`` in ZYX order."""
        arr = self.primary if layer == "primary" else self.secondary
        for i, idx in enumerate(arr):
            yield (*self.coords(i), idx)

    # -- validation -------------------------------------------------------
    def validate(self, catalog: dict | None = None) -> list[CatalogError]:
        """Validate palette entries against the catalog (if given) and layer bounds."""
        errors: list[CatalogError] = []
        if catalog is not None:
            for i, e in enumerate(self.palette):
                err = validate_block(catalog, e.name, e.states)
                if err is not None:
                    errors.append(err)
        for layer_name, arr in (("primary", self.primary), ("secondary", self.secondary)):
            if len(arr) != self.volume:
                errors.append(CatalogError(
                    code="layer_size_mismatch",
                    message=f"{layer_name} layer has {len(arr)} cells, expected {self.volume}",
                ))
            bad = [v for v in arr if v != -1 and (v < 0 or v >= len(self.palette))]
            if bad:
                errors.append(CatalogError(
                    code="invalid_palette_index",
                    message=f"{layer_name} layer has {len(bad)} out-of-range palette indices",
                ))
        return errors

    # -- transforms (rotation / mirror invariants) ------------------------
    def _coord_map(self, kind: str):
        """Return ``map_coord(x, y, z) -> (nx, ny, nz)`` for ``kind``."""
        sx, sy, sz = self.size
        if kind == "rot90":
            return lambda x, y, z: (sz - 1 - z, y, x)
        if kind == "rot180":
            return lambda x, y, z: (sx - 1 - x, y, sz - 1 - z)
        if kind == "rot270":
            return lambda x, y, z: (z, y, sx - 1 - x)
        if kind == "mirror_x":
            return lambda x, y, z: (sx - 1 - x, y, z)
        if kind == "mirror_z":
            return lambda x, y, z: (x, y, sz - 1 - z)
        if kind == "transpose":
            return lambda x, y, z: (z, y, x)
        return lambda x, y, z: (x, y, z)

    def _transformed_palette_entry(self, e: PaletteEntry, kind: str) -> PaletteEntry:
        """Rotate directional states; preserve unknown raw fields."""
        new_states = transform_states(e.states, kind)
        if e.raw is not None:
            raw = {k: nbt.deep_copy_tag(v) for k, v in e.raw.items()}
            if "states" in raw and raw["states"].type == nbt.TAG_COMPOUND:
                tags: dict[str, nbt.NbtTag] = {}
                for sname, sval in new_states.items():
                    t = e.state_types.get(sname) or e.state_tag_type(sname)
                    tags[sname] = _state_tag(t, sval)
                raw["states"] = nbt.compound(tags)
            return PaletteEntry(e.name, new_states, e.version, raw, dict(e.state_types))
        return PaletteEntry(e.name, new_states, e.version, None, dict(e.state_types))

    def transformed(self, kind: str) -> "VoxelGrid":
        """Return a new grid rotated/mirrored. ``kind`` in
        {identity, rot90, rot180, rot270, mirror_x, mirror_z, transpose}.

        Semantically faithful: voxels are repositioned, directional block
        states are rotated via the versioned table in
        :mod:`bedrock_forge.state_rotation`, ``block_position_data`` keys are
        remapped to the new ZYX indices (with block-entity ``x``/``y``/``z``
        transformed), entity ``Pos`` coordinates are transformed, and unknown
        palette fields (``raw``) survive the palette rebuild.
        """
        if kind == "identity":
            return self.clone()
        # Rust core fast path (semantically identical — see tests/test_rust_core.py)
        try:
            from . import rust_core
            if rust_core.available():
                out_r = rust_core.default_core().transform(self, kind)
                # rotate connector directional fields (jigsaw/structure_block NBT)
                from .connectors import rotate_connector_data, CONNECTOR_BLOCKS
                for idx, data in out_r.block_position_data.items():
                    e0 = out_r.palette[out_r.primary[idx]] if out_r.primary[idx] >= 0 else None
                    if e0 is not None and e0.name in CONNECTOR_BLOCKS:
                        rotate_connector_data(data, kind)
                return out_r
        except Exception:
            pass  # fall back to the pure-Python implementation below
        sx, sy, sz = self.size
        if kind in ("rot90", "rot270", "transpose"):
            new_size = (sz, sy, sx)
        else:
            new_size = (sx, sy, sz)
        out = VoxelGrid.new(new_size)
        map_coord = self._coord_map(kind)
        out.palette = [self._transformed_palette_entry(e, kind) for e in self.palette]

        # block_position_data: remap stringified flat indices + entity coords
        for old_idx, data in self.block_position_data.items():
            ox, oy, oz = self.coords(old_idx)
            nx, ny, nz = map_coord(ox, oy, oz)
            new_data = {k: nbt.deep_copy_tag(v) for k, v in data.items()}
            from .connectors import rotate_connector_data, CONNECTOR_BLOCKS
            e0 = self.palette[self.primary[old_idx]] if self.primary[old_idx] >= 0 else None
            if e0 is not None and e0.name in CONNECTOR_BLOCKS:
                rotate_connector_data(new_data, kind)
            # block-entity coordinates live inside the nested block_entity_data
            # compound (or at the top level for some writers) — transform both
            be = nbt.get_compound(new_data, "block_entity_data")
            target = be if be is not None and all(k in be for k in ("x", "y", "z")) else (
                new_data if all(k in new_data for k in ("x", "y", "z")) else None
            )
            if target is not None:
                ex = nbt.get_int(target, "x", 0) or 0
                ey = nbt.get_int(target, "y", 0) or 0
                ez = nbt.get_int(target, "z", 0) or 0
                mx, my, mz = map_coord(ex, ey, ez)
                target["x"] = nbt.integer(mx)
                target["y"] = nbt.integer(my)
                target["z"] = nbt.integer(mz)
            out.block_position_data[out.index(nx, ny, nz)] = new_data

        # entities: transform Pos (List<Double> [x, y, z])
        for e in self.entities:
            ne = {k: nbt.deep_copy_tag(v) for k, v in e.items()}
            pos = nbt.get_list(ne, "Pos")
            if pos is not None and pos[0] == nbt.TAG_DOUBLE and len(pos[1]) >= 3:
                px, py, pz = (float(v) for v in pos[1][:3])
                mx, my, mz = map_coord(int(px), int(py), int(pz))
                ne["Pos"] = nbt.list_(nbt.TAG_DOUBLE, [mx + (px - int(px)), my + (py - int(py)), mz + (pz - int(pz))])
            out.entities.append(ne)

        out.structure_world_origin = self.structure_world_origin
        out.format_version = self.format_version
        out.compression = self.compression
        out.extra_root = {k: nbt.deep_copy_tag(v) for k, v in self.extra_root.items()}
        out.extra_structure = {k: nbt.deep_copy_tag(v) for k, v in self.extra_structure.items()}

        for x, y, z, idx in self.iter_cells("primary"):
            nx, ny, nz = map_coord(x, y, z)
            out.primary[out.index(nx, ny, nz)] = idx
        for x, y, z, idx in self.iter_cells("secondary"):
            nx, ny, nz = map_coord(x, y, z)
            out.secondary[out.index(nx, ny, nz)] = idx
        out._rebuild_index()
        return out

    def clone(self) -> "VoxelGrid":
        out = VoxelGrid(
            size=self.size,
            primary=list(self.primary),
            secondary=list(self.secondary),
            palette=[e.copy() for e in self.palette],
            block_position_data={
                k: {kk: nbt.deep_copy_tag(vv) for kk, vv in v.items()}
                for k, v in self.block_position_data.items()
            },
            entities=[{k: nbt.deep_copy_tag(v) for k, v in e.items()} for e in self.entities],
            structure_world_origin=self.structure_world_origin,
            format_version=self.format_version,
            compression=self.compression,
            extra_root={k: nbt.deep_copy_tag(v) for k, v in self.extra_root.items()},
            extra_structure={k: nbt.deep_copy_tag(v) for k, v in self.extra_structure.items()},
        )
        out._rebuild_index()
        return out

    # -- analysis ---------------------------------------------------------
    def distinct_blocks(self) -> list[str]:
        seen: dict[str, int] = {}
        for i in self.primary:
            if i < 0:
                continue
            name = self.palette[i].name
            seen[name] = seen.get(name, 0) + 1
        return sorted(seen.keys())

    def block_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for i in self.primary:
            if i < 0:
                continue
            name = self.palette[i].name
            counts[name] = counts.get(name, 0) + 1
        return counts

    def find_floating_clusters(self, min_size: int = 1,
                               max_overhang: int = MAX_OVERHANG
                               ) -> list[list[tuple[int, int, int]]]:
        """Find clusters of solid voxels with no structural support.

        Support rule (documented in CONSTRAINTS.md): a solid (non-void,
        non-air) voxel is *supported* iff it is reachable from the ground
        plane through solid voxels where

        1. moving **up** (stacking on a supported voxel) is always allowed
           and resets the overhang budget — a column reaching ``y = 0`` is
           supported;
        2. moving **horizontally** (same ``y``) is allowed only within a
           bounded overhang distance ``max_overhang`` (default
           :data:`MAX_OVERHANG`) from a supported voxel — this permits
           eaves, brackets and floor rims, but not long cantilevers;
        3. **hanging decorations** (:data:`HANGING_DECORATIONS`: vines,
           lanterns, torches, flower pots, trapdoors, …) are supported when
           attached to any supported 6-connected neighbor and do not extend
           the overhang budget.

        Everything else is *floating*; floating cells are grouped into
        6-connected clusters, sorted by size descending.
        """
        from collections import deque

        solid: dict[tuple[int, int, int], str] = {}
        for x, y, z, idx in self.iter_cells("primary"):
            if idx >= 0:
                name = self.palette[idx].name
                if name != "minecraft:air":
                    solid[(x, y, z)] = name

        # dist[c] = overhang distance of c; presence in dist == supported
        dist: dict[tuple[int, int, int], int] = {}
        q: deque[tuple[int, int, int]] = deque()
        for cell in solid:
            if cell[1] == 0:
                dist[cell] = 0
                q.append(cell)
        while q:
            x, y, z = q.popleft()
            d = dist[(x, y, z)]
            # (neighbor, new_dist_if_not_hanging); None => only hanging attach
            candidates = (
                ((x, y + 1, z), 0),          # stacked directly on supported
                ((x + 1, y, z), d + 1),      # horizontal, consumes overhang budget
                ((x - 1, y, z), d + 1),
                ((x, y, z + 1), d + 1),
                ((x, y, z - 1), d + 1),
                ((x, y - 1, z), None),       # below: support never flows downward
            )
            for n, nd in candidates:
                if n not in solid:
                    continue
                if _is_hanging(solid[n]):
                    if n not in dist:  # supported; extends no overhang budget
                        dist[n] = max_overhang + 1
                        q.append(n)
                    continue
                if nd is None:
                    continue
                if nd == 0 or d < max_overhang:
                    if n not in dist or nd < dist[n]:
                        dist[n] = nd
                        q.append(n)

        floating = set(solid) - set(dist)
        if not floating:
            return []
        clusters: list[list[tuple[int, int, int]]] = []
        seen: set[tuple[int, int, int]] = set()
        for cell in sorted(floating):
            if cell in seen:
                continue
            comp: list[tuple[int, int, int]] = []
            stack = [cell]
            seen.add(cell)
            while stack:
                c = stack.pop()
                comp.append(c)
                x, y, z = c
                for dx, dy, dz in ((1,0,0),(-1,0,0),(0,1,0),(0,-1,0),(0,0,1),(0,0,-1)):
                    n = (x+dx, y+dy, z+dz)
                    if n in floating and n not in seen:
                        seen.add(n)
                        stack.append(n)
            comp.sort()
            if len(comp) >= min_size:
                clusters.append(comp)
        clusters.sort(key=len, reverse=True)
        return clusters

    def bounds(self) -> tuple[tuple[int, int, int], tuple[int, int, int]] | None:
        """Bounding box of non-void cells, or None if empty."""
        minx = miny = minz = 1 << 30
        maxx = maxy = maxz = -(1 << 30)
        found = False
        for x, y, z, idx in self.iter_cells("primary"):
            if idx < 0:
                continue
            found = True
            minx, maxx = min(minx, x), max(maxx, x)
            miny, maxy = min(miny, y), max(maxy, y)
            minz, maxz = min(minz, z), max(maxz, z)
        if not found:
            return None
        return ((minx, miny, minz), (maxx, maxy, maxz))


__all__ = [
    "CURRENT_BLOCK_VERSION",
    "PaletteEntry",
    "VoxelGrid",
    "entry_from_block",
]
