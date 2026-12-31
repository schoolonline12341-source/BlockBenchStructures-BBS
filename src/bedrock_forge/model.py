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
from .catalog import CatalogError, get_block, normalize_block_name, validate_block

# Current Bedrock block-state version (1.26.x). See docs/REFERENCES.md.
CURRENT_BLOCK_VERSION = 18168865


@dataclass
class PaletteEntry:
    """One deduped block permutation."""

    name: str
    states: dict[str, object] = field(default_factory=dict)
    version: int = CURRENT_BLOCK_VERSION
    raw: dict[str, nbt.NbtTag] | None = None

    def key(self) -> tuple:
        return (self.name, tuple(sorted((k, repr(v)) for k, v in self.states.items())))

    def to_nbt(self) -> dict[str, nbt.NbtTag]:
        """Serialize to the palette compound (lossless with ``raw``)."""
        if self.raw is not None:
            return nbt.deep_copy_tag(nbt.NbtTag(nbt.TAG_COMPOUND, self.raw)).value  # type: ignore[return-value]
        out: dict[str, nbt.NbtTag] = {}
        out["name"] = nbt.string(self.name)
        state_tags: dict[str, nbt.NbtTag] = {}
        for sname, sval in self.states.items():
            if isinstance(sval, bool):
                state_tags[sname] = nbt.byte(1 if sval else 0)
            elif isinstance(sval, int):
                # Bedrock uses Byte for 0/1 flags, Int otherwise. Heuristic:
                # values -128..127 are written as Byte when the catalog says
                # byte; we use Int for general ints to be safe, Byte for 0/1
                # only when explicitly a bool. See docs/block-states.md.
                state_tags[sname] = nbt.integer(sval)
            elif isinstance(sval, str):
                state_tags[sname] = nbt.string(sval)
            else:
                raise ValueError(f"unsupported state value type: {type(sval)!r}")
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
        if "states" in compound and compound["states"].type == nbt.TAG_COMPOUND:
            for k, tag in compound["states"].value.items():
                states[k] = tag.value
        version = CURRENT_BLOCK_VERSION
        if "version" in compound and compound["version"].type in (
            nbt.TAG_INT, nbt.TAG_BYTE, nbt.TAG_SHORT, nbt.TAG_LONG
        ):
            version = int(compound["version"].value)
        return cls(name=name, states=states, version=version, raw=raw)


def entry_from_block(name: str, states: dict[str, object] | None = None) -> PaletteEntry:
    return PaletteEntry(name=normalize_block_name(name), states=dict(states or {}))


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
    def transformed(self, kind: str) -> "VoxelGrid":
        """Return a new grid rotated/mirrored. ``kind`` in
        {identity, rot90, rot180, rot270, mirror_x, mirror_z, transpose}.
        """
        sx, sy, sz = self.size
        if kind == "identity":
            return self.clone()
        if kind in ("rot90", "rot270", "transpose"):
            new_size = (sz, sy, sx)
        else:
            new_size = (sx, sy, sz)
        out = VoxelGrid.new(new_size)
        out.palette = [PaletteEntry(e.name, dict(e.states), e.version, None) for e in self.palette]
        out.block_position_data = {
            k: {kk: nbt.deep_copy_tag(vv) for kk, vv in v.items()}
            for k, v in self.block_position_data.items()
        }
        out.entities = [{k: nbt.deep_copy_tag(v) for k, v in e.items()} for e in self.entities]
        out.structure_world_origin = self.structure_world_origin
        out.format_version = self.format_version
        out.compression = self.compression
        out.extra_root = {k: nbt.deep_copy_tag(v) for k, v in self.extra_root.items()}
        out.extra_structure = {k: nbt.deep_copy_tag(v) for k, v in self.extra_structure.items()}

        def map_coord(x: int, y: int, z: int) -> tuple[int, int, int]:
            if kind == "rot90":
                return (sz - 1 - z, y, x)
            if kind == "rot180":
                return (sx - 1 - x, y, sz - 1 - z)
            if kind == "rot270":
                return (z, y, sx - 1 - x)
            if kind == "mirror_x":
                return (sx - 1 - x, y, z)
            if kind == "mirror_z":
                return (x, y, sz - 1 - z)
            if kind == "transpose":
                return (z, y, x)
            return (x, y, z)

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
            palette=[PaletteEntry(e.name, dict(e.states), e.version, None) for e in self.palette],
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

    def find_floating_clusters(self, min_size: int = 1) -> list[list[tuple[int, int, int]]]:
        """Find clusters of non-void blocks with no support (no neighbor below).

        A cluster is a 6-connected component of cells that are non-void and
        have no cell below them (y-1) that is non-void, and are not touching
        the ground plane y=0. Returns clusters sorted by size descending.
        """
        sx, sy, sz = self.size
        solid = set()
        for x, y, z, idx in self.iter_cells("primary"):
            if idx >= 0:
                solid.add((x, y, z))
        # supported = has a path down to y=0 through solid neighbors
        supported: set[tuple[int, int, int]] = set()
        # BFS from ground-touching cells
        from collections import deque

        q: deque[tuple[int, int, int]] = deque()
        for (x, y, z) in solid:
            if y == 0:
                supported.add((x, y, z))
                q.append((x, y, z))
        while q:
            x, y, z = q.popleft()
            for dx, dy, dz in ((1,0,0),(-1,0,0),(0,1,0),(0,-1,0),(0,0,1),(0,0,-1)):
                nx, ny, nz = x+dx, y+dy, z+dz
                if (nx, ny, nz) in solid and (nx, ny, nz) not in supported:
                    supported.add((nx, ny, nz))
                    q.append((nx, ny, nz))
        floating = solid - supported
        if not floating:
            return []
        # cluster floating cells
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
