"""Editor state: selections, clipboard, and named layers (Phase 1).

This module is the single implementation behind the CLI ``select`` / ``copy`` /
``paste`` / ``layers`` commands, the batch/recipe ops of the same names, and
the MCP ``forge_*`` editor tools — one engine, no divergent behavior.

Model
-----
- :class:`Selection` holds one or more *disjoint shapes* (box, sphere,
  cylinder, plane). Shapes are inclusive on both ends for boxes/planes and
  radius-based for spheres/cylinders; ``cells()`` always clamps to the grid
  and deduplicates overlaps.
- :class:`Clipboard` stores copied cells relative to an origin, preserving
  the full palette entry per cell (name + states + raw NBT), per-cell block
  position data (jigsaw / structure_block connectors), structure-void cells
  (``-1``), the secondary layer, and entities whose ``Pos`` falls inside the
  copied region. Everything serializes to JSON for the session sidecar.
- :class:`LayerStack` holds named editor layers with ``visible`` / ``locked``
  flags and an active layer. Grid-mutating operations are rejected with a
  structured ``layer_locked`` error while the active layer is locked.

Paste placement rules (documented contract):
- ``at``      — place the clipboard origin at an absolute coordinate.
- ``offset``  — place the origin at ``origin + offset``.
- ``anchor``  — place the origin at the current selection's min corner.
- Pasting outside the grid is rejected with ``out_of_bounds`` unless
  ``resize: true`` is given, in which case the grid is grown (never shrunk,
  max 512 per axis) and existing content is preserved.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Iterator

from . import nbt
from .model import PaletteEntry, VoxelGrid

MAX_GRID_AXIS = 512


class EditorError(Exception):
    """Structured editor error (mirrors BatchError's shape)."""

    def __init__(self, code: str, message: str, extra: dict | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.extra = extra or {}

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, **self.extra}


# ---------------------------------------------------------------------------
# JSON-safe NBT codec (for persisting clipboard block-entity data / entities)
# ---------------------------------------------------------------------------

def tag_to_json(tag: nbt.NbtTag) -> dict:
    t = tag.type
    v = tag.value
    if t == nbt.TAG_BYTE_ARRAY:
        return {"t": t, "v": list(v)}
    if t == nbt.TAG_INT_ARRAY:
        return {"t": t, "v": list(v)}
    if t == nbt.TAG_LONG_ARRAY:
        return {"t": t, "v": list(v)}
    if t == nbt.TAG_LIST:
        elem, values = nbt.list_values(tag)
        return {"t": t, "e": elem, "v": [tag_to_json(x) for x in values]}
    if t == nbt.TAG_COMPOUND:
        return {"t": t, "v": {k: tag_to_json(x) for k, x in v.items()}}
    return {"t": t, "v": v}


def json_to_tag(d: object) -> nbt.NbtTag:
    if not (isinstance(d, dict) and "t" in d and "v" in d):
        raise EditorError("bad_nbt", f"corrupt NBT json: {d!r}")
    t = d["t"]
    v = d["v"]
    if t == nbt.TAG_BYTE_ARRAY:
        return nbt.byte_array(bytes(v))
    if t == nbt.TAG_INT_ARRAY:
        return nbt.int_array(list(v))
    if t == nbt.TAG_LONG_ARRAY:
        return nbt.long_array(list(v))
    if t == nbt.TAG_LIST:
        return nbt.list_(d.get("e", nbt.TAG_END), [json_to_tag(x) for x in v])
    if t == nbt.TAG_COMPOUND:
        return nbt.compound({k: json_to_tag(x) for k, x in v.items()})
    if t == nbt.TAG_BYTE:
        return nbt.byte(v)
    if t == nbt.TAG_SHORT:
        return nbt.short(v)
    if t == nbt.TAG_INT:
        return nbt.integer(v)
    if t == nbt.TAG_LONG:
        return nbt.long(v)
    if t == nbt.TAG_FLOAT:
        return nbt.float_(v)
    if t == nbt.TAG_DOUBLE:
        return nbt.double(v)
    if t == nbt.TAG_STRING:
        return nbt.string(v)
    raise EditorError("bad_nbt", f"unknown NBT tag type {t!r}")


def entry_to_json(e: PaletteEntry) -> dict:
    return {
        "name": e.name,
        "states": {k: v for k, v in e.states.items()},
        "version": e.version,
        "raw": tag_to_json(nbt.NbtTag(nbt.TAG_COMPOUND, e.raw)) if e.raw is not None else None,
        "state_types": dict(e.state_types),
    }


def entry_from_json(d: object) -> PaletteEntry:
    if not (isinstance(d, dict) and isinstance(d.get("name"), str)):
        raise EditorError("bad_entry", f"corrupt palette entry json: {d!r}")
    raw = d.get("raw")
    return PaletteEntry(
        name=d["name"],
        states={k: v for k, v in (d.get("states") or {}).items()},
        version=int(d.get("version") or 18070340),
        raw=json_to_tag(raw).value if raw is not None else None,
        state_types={k: int(v) for k, v in (d.get("state_types") or {}).items()},
    )


# ---------------------------------------------------------------------------
# Shapes
# ---------------------------------------------------------------------------

def _is_int(v: object) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _vec3(v: object) -> bool:
    return isinstance(v, (list, tuple)) and len(v) == 3 and all(_is_int(c) for c in v)


def _norm_box(mn, mx) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
    if not _vec3(mn) or not _vec3(mx):
        raise EditorError("bad_coords", f"box min/max must be [x,y,z] ints, got {mn!r} / {mx!r}")
    lo = tuple(min(a, b) for a, b in zip(mn, mx))
    hi = tuple(max(a, b) for a, b in zip(mn, mx))
    return lo, hi  # type: ignore[return-value]


@dataclass
class Shape:
    """One selection shape. Box/plane ranges are inclusive on both ends."""

    kind: str  # box | sphere | cylinder | plane
    params: dict

    def cells(self, size: tuple[int, int, int]) -> Iterator[tuple[int, int, int]]:
        sx, sy, sz = size
        if self.kind == "box":
            lo, hi = tuple(self.params["min"]), tuple(self.params["max"])
            for x in range(max(0, lo[0]), min(sx, hi[0] + 1)):
                for y in range(max(0, lo[1]), min(sy, hi[1] + 1)):
                    for z in range(max(0, lo[2]), min(sz, hi[2] + 1)):
                        yield (x, y, z)
        elif self.kind == "sphere":
            cx, cy, cz = self.params["center"]
            r = float(self.params["radius"])
            hollow = bool(self.params.get("hollow", False))
            r2 = r * r
            inner = (r - 0.5) ** 2 if hollow else -1.0
            for x in range(max(0, int(math.floor(cx - r))), min(sx, int(math.ceil(cx + r)) + 1)):
                for y in range(max(0, int(math.floor(cy - r))), min(sy, int(math.ceil(cy + r)) + 1)):
                    for z in range(max(0, int(math.floor(cz - r))), min(sz, int(math.ceil(cz + r)) + 1)):
                        d2 = (x - cx) ** 2 + (y - cy) ** 2 + (z - cz) ** 2
                        if d2 <= r2 and d2 >= inner:
                            yield (x, y, z)
        elif self.kind == "cylinder":
            # center = the two cross-section coordinates; a0/a1 = extent
            # along the cylinder axis. For axis "y": center=[cx,cz], a0/a1=y range.
            axis = self.params.get("axis", "y")
            c0, c1 = self.params["center"]
            a0, a1 = self.params["a0"], self.params["a1"]
            r = float(self.params["radius"])
            r2 = r * r
            ai = {"x": 0, "y": 1, "z": 2}[axis]
            ci = [i for i in range(3) if i != ai]  # cross-section axes
            lo_a = max(0, min(a0, a1))
            hi_a = min(size[ai], max(a0, a1) + 1)
            lo0 = max(0, int(math.floor(c0 - r)))
            hi0 = min(size[ci[0]], int(math.ceil(c0 + r)) + 1)
            lo1 = max(0, int(math.floor(c1 - r)))
            hi1 = min(size[ci[1]], int(math.ceil(c1 + r)) + 1)
            for a in range(lo_a, hi_a):
                for u in range(lo0, hi0):
                    for v in range(lo1, hi1):
                        if (u - c0) ** 2 + (v - c1) ** 2 <= r2:
                            cell = [0, 0, 0]
                            cell[ai] = a
                            cell[ci[0]] = u
                            cell[ci[1]] = v
                            yield (cell[0], cell[1], cell[2])
        elif self.kind == "plane":
            lo, hi = tuple(self.params["min"]), tuple(self.params["max"])
            axis = self.params["axis"]
            ai = {"x": 0, "y": 1, "z": 2}[axis]
            if lo[ai] != hi[ai]:
                raise EditorError("bad_shape", f"plane must be one cell thick on axis {axis!r}")
            c = lo[ai]
            rng = [(max(0, lo[0]), min(sx, hi[0] + 1)),
                   (max(0, lo[1]), min(sy, hi[1] + 1)),
                   (max(0, lo[2]), min(sz, hi[2] + 1))]
            for x in range(*rng[0]):
                for y in range(*rng[1]):
                    for z in range(*rng[2]):
                        cell = [x, y, z]
                        if cell[ai] == c:
                            yield (x, y, z)
        else:
            raise EditorError("bad_shape", f"unknown shape kind {self.kind!r}")

    def bounds(self, size: tuple[int, int, int]) -> tuple[tuple[int, int, int], tuple[int, int, int]] | None:
        first = True
        lo = [0, 0, 0]
        hi = [0, 0, 0]
        for c in self.cells(size):
            if first:
                lo = list(c)
                hi = list(c)
                first = False
            else:
                for i in range(3):
                    lo[i] = min(lo[i], c[i])
                    hi[i] = max(hi[i], c[i])
        if first:
            return None
        return (tuple(lo), tuple(hi))  # type: ignore[return-value]

    def to_dict(self) -> dict:
        return {"kind": self.kind, **self.params}

    @classmethod
    def from_dict(cls, d: object) -> "Shape":
        if not (isinstance(d, dict) and isinstance(d.get("kind"), str)):
            raise EditorError("bad_shape", f"shape must be an object with 'kind', got {d!r}")
        kind = d["kind"]
        if kind == "box":
            lo, hi = _norm_box(d.get("min"), d.get("max"))
            return cls("box", {"min": list(lo), "max": list(hi)})
        if kind == "sphere":
            if not _vec3(d.get("center")) or not isinstance(d.get("radius"), (int, float)) \
                    or isinstance(d.get("radius"), bool) or d["radius"] <= 0:
                raise EditorError("bad_shape", "sphere needs center [x,y,z] and radius > 0")
            return cls("sphere", {"center": list(d["center"]), "radius": d["radius"],
                                  "hollow": bool(d.get("hollow", False))})
        if kind == "cylinder":
            c = d.get("center")
            if not (isinstance(c, (list, tuple)) and len(c) == 2 and all(_is_int(v) for v in c)) \
                    or not all(_is_int(d.get(k)) for k in ("a0", "a1")) \
                    or not isinstance(d.get("radius"), (int, float)) or isinstance(d.get("radius"), bool) \
                    or d["radius"] <= 0 or d.get("axis", "y") not in ("x", "y", "z"):
                raise EditorError("bad_shape",
                                  "cylinder needs center [c0,c1], a0, a1, radius > 0, axis x|y|z")
            return cls("cylinder", {"center": list(c), "a0": d["a0"], "a1": d["a1"],
                                    "radius": d["radius"], "axis": d.get("axis", "y")})
        if kind == "plane":
            if d.get("axis") not in ("x", "y", "z"):
                raise EditorError("bad_shape", "plane needs axis x|y|z")
            lo, hi = _norm_box(d.get("min"), d.get("max"))
            ai = {"x": 0, "y": 1, "z": 2}[d["axis"]]
            if lo[ai] != hi[ai]:
                raise EditorError("bad_shape", f"plane must be one cell thick on axis {d['axis']!r}")
            return cls("plane", {"min": list(lo), "max": list(hi), "axis": d["axis"]})
        raise EditorError("bad_shape", f"unknown shape kind {kind!r}")


# ---------------------------------------------------------------------------
# Selection
# ---------------------------------------------------------------------------

class Selection:
    """One or more shapes; ``cells`` is the deduplicated union, clamped to grid."""

    def __init__(self, shapes: list[Shape] | None = None):
        self.shapes: list[Shape] = shapes or []

    def add(self, shape: Shape, additive: bool = False) -> None:
        if not additive:
            self.shapes = []
        self.shapes.append(shape)

    def clear(self) -> None:
        self.shapes = []

    @property
    def is_empty(self) -> bool:
        return not self.shapes

    def cells(self, grid: VoxelGrid) -> list[tuple[int, int, int]]:
        seen: set[tuple[int, int, int]] = set()
        for s in self.shapes:
            for c in s.cells(grid.size):
                seen.add(c)
        return sorted(seen)

    def bounds(self, grid: VoxelGrid):
        cells = self.cells(grid)
        if not cells:
            return None
        lo = tuple(min(c[i] for c in cells) for i in range(3))
        hi = tuple(max(c[i] for c in cells) for i in range(3))
        return (lo, hi)  # type: ignore[return-value]

    def volume(self, grid: VoxelGrid) -> int:
        return len(self.cells(grid))

    def filled(self, grid: VoxelGrid) -> int:
        n = 0
        for x, y, z in self.cells(grid):
            idx = grid.primary[grid.index(x, y, z)]
            if idx >= 0 and grid.palette[idx].name != "minecraft:air":
                n += 1
        return n

    def histogram(self, grid: VoxelGrid) -> dict[str, int]:
        hist: dict[str, int] = {}
        for x, y, z in self.cells(grid):
            idx = grid.primary[grid.index(x, y, z)]
            if idx < 0:
                continue  # structure void = empty, not a block
            name = grid.palette[idx].name
            if name == "minecraft:air":
                continue
            hist[name] = hist.get(name, 0) + 1
        return dict(sorted(hist.items(), key=lambda kv: (-kv[1], kv[0])))

    def info(self, grid: VoxelGrid) -> dict:
        b = self.bounds(grid)
        return {
            "shape_count": len(self.shapes),
            "shapes": [s.to_dict() for s in self.shapes],
            "bounds": {"min": list(b[0]), "max": list(b[1])} if b else None,
            "volume": self.volume(grid),
            "filled": self.filled(grid),
            "histogram": self.histogram(grid),
        }

    def clone(self) -> "Selection":
        return Selection([Shape(s.kind, {k: (list(v) if isinstance(v, list) else
                                              ({kk: vv for kk, vv in v.items()} if isinstance(v, dict) else v))
                                          for k, v in s.params.items()}) for s in self.shapes])

    def to_dict(self) -> dict:
        return {"shapes": [s.to_dict() for s in self.shapes]}

    @classmethod
    def from_dict(cls, d: object) -> "Selection":
        if not isinstance(d, dict) or not isinstance(d.get("shapes"), list):
            raise EditorError("bad_selection", f"selection must be {{'shapes': [...]}} got {d!r}")
        return cls([Shape.from_dict(s) for s in d["shapes"]])


# ---------------------------------------------------------------------------
# Clipboard
# ---------------------------------------------------------------------------

@dataclass
class Clipboard:
    """Copied cells relative to ``origin``; preserves palette entries (states +
    raw NBT), structure-void (-1), the secondary layer, block-position data
    (connectors) and entities inside the region."""

    origin: tuple[int, int, int]
    size: tuple[int, int, int]
    cells: list[dict] = field(default_factory=list)   # {"d":[dx,dy,dz],"p":entry|null,"s":entry|null,"b":nbt|null}
    entities: list[dict] = field(default_factory=list)  # {"d":[dx,dy,dz],"nbt": entity compound json}

    @classmethod
    def capture(cls, grid: VoxelGrid, cells: list[tuple[int, int, int]]) -> "Clipboard":
        if not cells:
            raise EditorError("empty_selection", "cannot copy an empty selection")
        lo = tuple(min(c[i] for c in cells) for i in range(3))
        hi = tuple(max(c[i] for c in cells) for i in range(3))
        size = tuple(hi[i] - lo[i] + 1 for i in range(3))
        out = cls(origin=lo, size=size, cells=[], entities=[])
        want = {c: i for i, c in enumerate(cells)}
        for c, _ in sorted(want.items()):
            x, y, z = c
            i = grid.index(x, y, z)
            p = grid.primary[i]
            s = grid.secondary[i]
            out.cells.append({
                "d": [x - lo[0], y - lo[1], z - lo[2]],
                "p": entry_to_json(grid.palette[p]) if p >= 0 else None,
                "s": entry_to_json(grid.palette[s]) if s >= 0 else None,
                "b": tag_to_json(nbt.NbtTag(nbt.TAG_COMPOUND, grid.block_position_data[i]))
                      if i in grid.block_position_data else None,
            })
        # entities whose Pos falls inside the region (remapped relative to origin)
        for ent in grid.entities:
            got = nbt.get_list(ent, "Pos")
            if got is None or len(got[1]) < 3:
                continue
            try:
                ex, ey, ez = float(got[1][0].value), float(got[1][1].value), float(got[1][2].value)
            except (TypeError, ValueError):
                continue
            if lo[0] <= ex <= hi[0] + 1 and lo[1] <= ey <= hi[1] + 1 and lo[2] <= ez <= hi[2] + 1:
                out.entities.append({
                    "d": [ex - lo[0], ey - lo[1], ez - lo[2]],
                    "nbt": tag_to_json(nbt.NbtTag(nbt.TAG_COMPOUND, ent)),
                })
        return out

    @property
    def is_empty(self) -> bool:
        return not self.cells

    def info(self) -> dict:
        blocks: dict[str, int] = {}
        for c in self.cells:
            if c["p"] is not None:
                blocks[c["p"]["name"]] = blocks.get(c["p"]["name"], 0) + 1
        return {
            "empty": self.is_empty,
            "origin": list(self.origin),
            "size": list(self.size),
            "cells": len(self.cells),
            "entities": len(self.entities),
            "block_histogram": dict(sorted(blocks.items(), key=lambda kv: (-kv[1], kv[0]))),
        }

    def paste(self, grid: VoxelGrid, at: tuple[int, int, int], resize: bool = False) -> dict:
        """Write the clipboard at ``at`` (origin corner). Returns placement info.

        Out-of-bounds is rejected with EditorError('out_of_bounds') unless
        ``resize`` grows the grid (never above MAX_GRID_AXIS per axis).
        """
        if self.is_empty:
            raise EditorError("empty_clipboard", "clipboard is empty; copy something first")
        ax, ay, az = at
        need = (ax + self.size[0], ay + self.size[1], az + self.size[2])
        if any(at[i] + self.size[i] > grid.size[i] or at[i] < 0 for i in range(3)):
            if not resize:
                raise EditorError(
                    "out_of_bounds",
                    f"paste at {list(at)} with size {list(self.size)} exceeds grid {list(grid.size)}; "
                    "pass resize=true to grow the grid (max 512 per axis)",
                    extra={"at": list(at), "clip_size": list(self.size), "grid_size": list(grid.size)})
            new_size = tuple(max(grid.size[i], min(need[i], MAX_GRID_AXIS)) for i in range(3))
            if new_size != tuple(grid.size) and any(need[i] > MAX_GRID_AXIS for i in range(3)):
                raise EditorError("bad_size", f"paste would need {list(need)}, max axis {MAX_GRID_AXIS}")
            grid = grow_grid(grid, new_size)
        written = 0
        for c in self.cells:
            dx, dy, dz = c["d"]
            x, y, z = ax + dx, ay + dy, az + dz
            if not grid.in_bounds(x, y, z):
                raise EditorError("out_of_bounds", f"cell {(x, y, z)} out of bounds {grid.size}")
            i = grid.index(x, y, z)
            p = c["p"]
            grid.primary[i] = grid.palette_lookup(entry_from_json(p)) if p is not None else -1
            s = c["s"]
            grid.secondary[i] = grid.palette_lookup(entry_from_json(s)) if s is not None else -1
            if c["b"] is not None:
                grid.block_position_data[i] = json_to_tag(c["b"]).value
            elif i in grid.block_position_data:
                del grid.block_position_data[i]
            written += 1
        for ent in self.entities:
            dx, dy, dz = ent["d"]
            x, y, z = ax + dx, ay + dy, az + dz
            tag = json_to_tag(ent["nbt"])
            d = dict(tag.value)
            got = nbt.get_list(d, "Pos")
            if got is not None and len(got[1]) >= 3:
                d["Pos"] = nbt.list_(nbt.TAG_DOUBLE,
                                     [nbt.double(x), nbt.double(y), nbt.double(z)])
            grid.entities.append(d)
        return {"grid": grid, "at": list(at), "cells_written": written,
                "entities_written": len(self.entities), "size": list(grid.size)}

    def to_dict(self) -> dict:
        return {"origin": list(self.origin), "size": list(self.size),
                "cells": self.cells, "entities": self.entities}

    @classmethod
    def from_dict(cls, d: object) -> "Clipboard":
        if not (isinstance(d, dict) and _vec3(d.get("origin")) and _vec3(d.get("size"))
                and isinstance(d.get("cells"), list)):
            raise EditorError("bad_clipboard", f"corrupt clipboard json: {d!r}")
        return cls(origin=tuple(d["origin"]), size=tuple(d["size"]),  # type: ignore[arg-type]
                   cells=list(d["cells"]), entities=list(d.get("entities") or []))


def grow_grid(grid: VoxelGrid, new_size: tuple[int, int, int]) -> VoxelGrid:
    """Return a new grid of ``new_size`` (each axis >= old), content preserved."""
    nsz = tuple(max(grid.size[i], new_size[i]) for i in range(3))
    out = VoxelGrid.new(nsz, fill=-1)
    out.palette = [e.copy() for e in grid.palette]
    out._rebuild_index()
    out.format_version = grid.format_version
    out.compression = grid.compression
    out.structure_world_origin = grid.structure_world_origin
    out.extra_root = {k: nbt.deep_copy_tag(v) for k, v in grid.extra_root.items()}
    out.extra_structure = {k: nbt.deep_copy_tag(v) for k, v in grid.extra_structure.items()}
    for x in range(grid.size[0]):
        for y in range(grid.size[1]):
            for z in range(grid.size[2]):
                i = grid.index(x, y, z)
                j = out.index(x, y, z)
                out.primary[j] = grid.primary[i]
                out.secondary[j] = grid.secondary[i]
                if i in grid.block_position_data:
                    out.block_position_data[j] = grid.block_position_data[i]
    out.entities = [dict(e) for e in grid.entities]
    return out


# ---------------------------------------------------------------------------
# Layers
# ---------------------------------------------------------------------------

@dataclass
class Layer:
    name: str
    visible: bool = True
    locked: bool = False

    def to_dict(self) -> dict:
        return {"name": self.name, "visible": self.visible, "locked": self.locked}


class LayerStack:
    """Named editor layers. Exactly one is active; the last one cannot be
    deleted and a locked active layer rejects grid mutations."""

    def __init__(self, layers: list[Layer] | None = None, active: str = "main"):
        self.layers: list[Layer] = layers if layers else [Layer("main")]
        self.active = active if any(l.name == active for l in self.layers) else self.layers[0].name

    def get(self, name: str) -> Layer:
        for l in self.layers:
            if l.name == name:
                return l
        raise EditorError("no_such_layer", f"no layer named {name!r}; have {[l.name for l in self.layers]}")

    def add(self, name: str) -> Layer:
        if not name or not isinstance(name, str) or any(ch in name for ch in ":/\\\0"):
            raise EditorError("bad_layer_name", f"invalid layer name {name!r}")
        if any(l.name == name for l in self.layers):
            raise EditorError("layer_exists", f"layer {name!r} already exists")
        l = Layer(name)
        self.layers.append(l)
        return l

    def rename(self, old: str, new: str) -> None:
        l = self.get(old)
        if any(x.name == new for x in self.layers):
            raise EditorError("layer_exists", f"layer {new!r} already exists")
        if not new or any(ch in new for ch in ":/\\\0"):
            raise EditorError("bad_layer_name", f"invalid layer name {new!r}")
        l.name = new
        if self.active == old:
            self.active = new

    def select(self, name: str) -> None:
        self.get(name)
        self.active = name

    def toggle(self, name: str) -> Layer:
        l = self.get(name)
        l.visible = not l.visible
        return l

    def set_locked(self, name: str, locked: bool) -> Layer:
        l = self.get(name)
        l.locked = bool(locked)
        return l

    def delete(self, name: str) -> None:
        l = self.get(name)
        if len(self.layers) == 1:
            raise EditorError("last_layer", "cannot delete the last layer")
        self.layers.remove(l)
        if self.active == name:
            self.active = self.layers[0].name

    @property
    def active_layer(self) -> Layer:
        return self.get(self.active)

    def active_locked(self) -> bool:
        return self.active_layer.locked

    def info(self) -> dict:
        return {
            "active": self.active,
            "layers": [l.to_dict() for l in self.layers],
        }

    def clone(self) -> "LayerStack":
        return LayerStack([Layer(l.name, l.visible, l.locked) for l in self.layers], self.active)

    def to_dict(self) -> dict:
        return {"active": self.active, "layers": [l.to_dict() for l in self.layers]}

    @classmethod
    def from_dict(cls, d: object) -> "LayerStack":
        if not isinstance(d, dict) or not isinstance(d.get("layers"), list):
            raise EditorError("bad_layers", f"corrupt layers json: {d!r}")
        layers = []
        for l in d["layers"]:
            if not (isinstance(l, dict) and isinstance(l.get("name"), str)):
                raise EditorError("bad_layers", f"corrupt layer entry: {l!r}")
            layers.append(Layer(l["name"], bool(l.get("visible", True)), bool(l.get("locked", False))))
        return cls(layers, d.get("active") or (layers[0].name if layers else "main"))


# ---------------------------------------------------------------------------
# EditorState (persisted in the session sidecar next to undo/redo)
# ---------------------------------------------------------------------------

@dataclass
class EditorState:
    selection: Selection = field(default_factory=Selection)
    clipboard: Clipboard | None = None
    layers: LayerStack = field(default_factory=LayerStack)

    def clone(self) -> "EditorState":
        return EditorState(
            selection=self.selection.clone(),
            clipboard=Clipboard.from_dict(self.clipboard.to_dict()) if self.clipboard else None,
            layers=self.layers.clone(),
        )

    def to_dict(self) -> dict:
        return {
            "selection": self.selection.to_dict(),
            "clipboard": self.clipboard.to_dict() if self.clipboard else None,
            "layers": self.layers.to_dict(),
        }

    @classmethod
    def from_dict(cls, d: object) -> "EditorState":
        if d is None:
            return cls()
        if not isinstance(d, dict):
            raise EditorError("bad_editor", f"corrupt editor json: {d!r}")
        return cls(
            selection=Selection.from_dict(d.get("selection") or {"shapes": []}),
            clipboard=Clipboard.from_dict(d["clipboard"]) if d.get("clipboard") else None,
            layers=LayerStack.from_dict(d.get("layers") or {"active": "main", "layers": [{"name": "main"}]}),
        )


__all__ = [
    "EditorError", "Shape", "Selection", "Clipboard", "Layer", "LayerStack",
    "EditorState", "grow_grid", "tag_to_json", "json_to_tag",
    "entry_to_json", "entry_from_json", "MAX_GRID_AXIS",
]


# ---------------------------------------------------------------------------
# Phase 2: advanced structural operations
# ---------------------------------------------------------------------------

MAX_REGION_CELLS = 1_000_000
MAX_DISTRIBUTE = 64


def coord_map(size: tuple[int, int, int], kind: str):
    """Same mapping as :meth:`VoxelGrid._coord_map`, for arbitrary sizes."""
    sx, sy, sz = size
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
    if kind == "identity":
        return lambda x, y, z: (x, y, z)
    raise EditorError("bad_transform", f"unknown transform kind {kind!r}")


def _check_region(lo, hi, grid: VoxelGrid) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
    if not _vec3(lo) or not _vec3(hi):
        raise EditorError("bad_coords", f"region min/max must be [x,y,z] ints, got {lo!r}/{hi!r}")
    lo, hi = _norm_box(lo, hi)
    vol = (hi[0] - lo[0] + 1) * (hi[1] - lo[1] + 1) * (hi[2] - lo[2] + 1)
    if vol > MAX_REGION_CELLS:
        raise EditorError("region_too_large",
                          f"region {lo}..{hi} has {vol} cells > limit {MAX_REGION_CELLS}")
    return lo, hi


def extract_box(grid: VoxelGrid, lo, hi) -> tuple[VoxelGrid, tuple[int, int, int]]:
    """Extract an inclusive box as a standalone grid (entries/bpd/entities)."""
    lo, hi = _check_region(lo, hi, grid)
    size = tuple(hi[i] - lo[i] + 1 for i in range(3))
    sub = VoxelGrid.new(size)
    for x in range(size[0]):
        for y in range(size[1]):
            for z in range(size[2]):
                i = grid.index(lo[0] + x, lo[1] + y, lo[2] + z)
                j = sub.index(x, y, z)
                p, s = grid.primary[i], grid.secondary[i]
                sub.primary[j] = sub.palette_lookup(grid.palette[p].copy()) if p >= 0 else -1
                sub.secondary[j] = sub.palette_lookup(grid.palette[s].copy()) if s >= 0 else -1
                if i in grid.block_position_data:
                    sub.block_position_data[j] = {
                        k: nbt.deep_copy_tag(v) for k, v in grid.block_position_data[i].items()}
    for ent in grid.entities:
        got = nbt.get_list(ent, "Pos")
        if got is None or len(got[1]) < 3:
            continue
        ex, ey, ez = (float(t.value) for t in got[1][:3])
        if lo[0] <= ex < lo[0] + size[0] and lo[1] <= ey < lo[1] + size[1] and lo[2] <= ez < lo[2] + size[2]:
            ne = {k: nbt.deep_copy_tag(v) for k, v in ent.items()}
            ne["Pos"] = nbt.list_(nbt.TAG_DOUBLE, [nbt.double(ex - lo[0]), nbt.double(ey - lo[1]), nbt.double(ez - lo[2])])
            sub.entities.append(ne)
    return sub, lo


def blit(grid: VoxelGrid, sub: VoxelGrid, at, resize: bool = False) -> dict:
    """Write ``sub`` into ``grid`` at origin ``at`` (grow if resize)."""
    at = tuple(at)
    need = tuple(at[i] + sub.size[i] for i in range(3))
    if any(at[i] < 0 or need[i] > grid.size[i] for i in range(3)):
        if not resize:
            raise EditorError("out_of_bounds",
                              f"blit at {list(at)} size {list(sub.size)} exceeds grid {list(grid.size)}; "
                              "pass resize=true to grow (max 512/axis)")
        if any(need[i] > MAX_GRID_AXIS for i in range(3)):
            raise EditorError("bad_size", f"blit would need {list(need)}, max axis {MAX_GRID_AXIS}")
        grid = grow_grid(grid, tuple(max(grid.size[i], need[i]) for i in range(3)))
    for x, y, z, idx in sub.iter_cells("primary"):
        j = grid.index(at[0] + x, at[1] + y, at[2] + z)
        grid.primary[j] = grid.palette_lookup(sub.palette[idx].copy()) if idx >= 0 else -1
    for x, y, z, idx in sub.iter_cells("secondary"):
        j = grid.index(at[0] + x, at[1] + y, at[2] + z)
        grid.secondary[j] = grid.palette_lookup(sub.palette[idx].copy()) if idx >= 0 else -1
    for i, data in sub.block_position_data.items():
        x, y, z = sub.coords(i)
        grid.block_position_data[grid.index(at[0] + x, at[1] + y, at[2] + z)] = data
    for ent in sub.entities:
        ne = {k: nbt.deep_copy_tag(v) for k, v in ent.items()}
        got = nbt.get_list(ne, "Pos")
        if got is not None and len(got[1]) >= 3:
            ne["Pos"] = nbt.list_(nbt.TAG_DOUBLE, [
                nbt.double(float(t.value) + at[0]), nbt.double(float(t.value) + at[1]),
                nbt.double(float(t.value) + at[2])])
        grid.entities.append(ne)
    return {"grid": grid, "at": list(at), "size": list(grid.size)}


def erase_box(grid: VoxelGrid, lo, hi) -> int:
    lo, hi = _norm_box(lo, hi)
    n = 0
    for x in range(max(0, lo[0]), min(grid.size[0], hi[0] + 1)):
        for y in range(max(0, lo[1]), min(grid.size[1], hi[1] + 1)):
            for z in range(max(0, lo[2]), min(grid.size[2], hi[2] + 1)):
                i = grid.index(x, y, z)
                grid.primary[i] = -1
                grid.secondary[i] = -1
                grid.block_position_data.pop(i, None)
                n += 1
    return n


def transform_region(grid: VoxelGrid, lo, hi, kind: str, pivot=None, resize: bool = False) -> dict:
    """Rotate/mirror the inclusive box region about ``pivot`` (default: region
    center), replacing the original cells. Directional states, block-entity
    coords, connectors, and entities are remapped by ``VoxelGrid.transformed``.
    """
    lo, hi = _check_region(lo, hi, grid)
    size = tuple(hi[i] - lo[i] + 1 for i in range(3))
    if pivot is None:
        pivot = tuple(lo[i] + (hi[i] - lo[i]) // 2 for i in range(3))
    if not _vec3(pivot):
        raise EditorError("bad_coords", f"pivot must be [x,y,z] ints, got {pivot!r}")
    sub, origin = extract_box(grid, lo, hi)
    t = sub.transformed(kind)
    mapper = coord_map(size, kind)
    lp = tuple(pivot[i] - lo[i] for i in range(3))
    mp = mapper(*lp)
    dst = tuple(pivot[i] - mp[i] for i in range(3))
    erased = erase_box(grid, lo, hi)
    res = blit(grid, t, dst, resize=resize)
    res.update({"kind": kind, "pivot": list(pivot), "erased": erased,
                "region": {"min": list(lo), "max": list(hi)}})
    return res


def content_bounds(grid: VoxelGrid):
    filled = [i for i, v in enumerate(grid.primary) if v != -1
              and grid.palette[v].name != "minecraft:air"]
    if not filled:
        return None
    coords = [grid.coords(i) for i in filled]
    lo = tuple(min(c[i] for c in coords) for i in range(3))
    hi = tuple(max(c[i] for c in coords) for i in range(3))
    return lo, hi  # type: ignore[return-value]


def crop(grid: VoxelGrid, lo, hi) -> dict:
    """Crop the grid to the inclusive box [lo, hi]; world origin shifts so
    absolute positions are preserved. Unknown root fields are kept."""
    lo, hi = _check_region(lo, hi, grid)
    size = tuple(hi[i] - lo[i] + 1 for i in range(3))
    if max(size) > MAX_GRID_AXIS:
        raise EditorError("bad_size", f"crop size {list(size)} exceeds max axis {MAX_GRID_AXIS}")
    out = VoxelGrid.new(size)
    out.palette = [e.copy() for e in grid.palette]
    out._rebuild_index()
    out.format_version = grid.format_version
    out.compression = grid.compression
    out.extra_root = {k: nbt.deep_copy_tag(v) for k, v in grid.extra_root.items()}
    out.extra_structure = {k: nbt.deep_copy_tag(v) for k, v in grid.extra_structure.items()}
    ox, oy, oz = grid.structure_world_origin
    out.structure_world_origin = (ox + lo[0], oy + lo[1], oz + lo[2])
    for x in range(grid.size[0]):
        for y in range(grid.size[1]):
            for z in range(grid.size[2]):
                if lo[0] <= x <= hi[0] and lo[1] <= y <= hi[1] and lo[2] <= z <= hi[2]:
                    i = grid.index(x, y, z)
                    j = out.index(x - lo[0], y - lo[1], z - lo[2])
                    out.primary[j] = grid.primary[i]
                    out.secondary[j] = grid.secondary[i]
                    if i in grid.block_position_data:
                        out.block_position_data[j] = grid.block_position_data[i]
    for ent in grid.entities:
        ne = {k: nbt.deep_copy_tag(v) for k, v in ent.items()}
        got = nbt.get_list(ne, "Pos")
        if got is not None and len(got[1]) >= 3:
            vals = [float(t.value) for t in got[1][:3]]
            ne["Pos"] = nbt.list_(nbt.TAG_DOUBLE, [
                nbt.double(vals[0] - lo[0]), nbt.double(vals[1] - lo[1]), nbt.double(vals[2] - lo[2])])
        out.entities.append(ne)
    return {"grid": out, "cropped_to": {"min": list(lo), "max": list(hi)},
            "old_size": list(grid.size), "new_size": list(size)}


def pad(grid: VoxelGrid, margin) -> dict:
    """Grow the grid by ``margin`` (int or [mx,my,mz]) on every side; content
    shifts by +margin and world origin shifts by -margin."""
    if isinstance(margin, int) and not isinstance(margin, bool):
        if margin < 0 or margin > MAX_GRID_AXIS:
            raise EditorError("bad_size", f"margin must be 0..{MAX_GRID_AXIS}, got {margin}")
        m = (margin, margin, margin)
    elif _vec3(margin) and all(v >= 0 for v in margin):
        m = tuple(margin)
        if max(m) > MAX_GRID_AXIS:
            raise EditorError("bad_size", f"margin {list(m)} exceeds max {MAX_GRID_AXIS}")
    else:
        raise EditorError("bad_size", f"margin must be a non-negative int or [mx,my,mz], got {margin!r}")
    new_size = tuple(grid.size[i] + 2 * m[i] for i in range(3))
    if max(new_size) > MAX_GRID_AXIS:
        raise EditorError("bad_size", f"padded size {list(new_size)} exceeds max axis {MAX_GRID_AXIS}")
    out = VoxelGrid.new(new_size)
    out.palette = [e.copy() for e in grid.palette]
    out._rebuild_index()
    out.format_version = grid.format_version
    out.compression = grid.compression
    out.extra_root = {k: nbt.deep_copy_tag(v) for k, v in grid.extra_root.items()}
    out.extra_structure = {k: nbt.deep_copy_tag(v) for k, v in grid.extra_structure.items()}
    # shift content by +m
    for x in range(grid.size[0]):
        for y in range(grid.size[1]):
            for z in range(grid.size[2]):
                i = grid.index(x, y, z)
                j = out.index(x + m[0], y + m[1], z + m[2])
                out.primary[j] = grid.primary[i]
                out.secondary[j] = grid.secondary[i]
                if i in grid.block_position_data:
                    out.block_position_data[j] = grid.block_position_data[i]
    for ent in grid.entities:
        ne = {k: nbt.deep_copy_tag(v) for k, v in ent.items()}
        got = nbt.get_list(ne, "Pos")
        if got is not None and len(got[1]) >= 3:
            vals = [float(t.value) for t in got[1][:3]]
            ne["Pos"] = nbt.list_(nbt.TAG_DOUBLE, [
                nbt.double(vals[0] + m[0]), nbt.double(vals[1] + m[1]), nbt.double(vals[2] + m[2])])
        out.entities.append(ne)
    ox, oy, oz = grid.structure_world_origin
    out.structure_world_origin = (ox - m[0], oy - m[1], oz - m[2])
    return {"grid": out, "margin": list(m), "old_size": list(grid.size),
            "new_size": list(new_size)}


def offset(grid: VoxelGrid, delta, resize: bool = False) -> dict:
    """Shift all content by ``delta``; cells leaving the grid are an error
    unless ``resize`` grows the grid to fit."""
    if not _vec3(delta):
        raise EditorError("bad_coords", f"delta must be [dx,dy,dz] ints, got {delta!r}")
    d = tuple(delta)
    # Only *content* (filled cells, block-position data, entities) must stay in
    # bounds; empty edge cells may be clipped without data loss.
    cb = content_bounds(grid)
    has_bpd = bool(grid.block_position_data)
    if cb is not None or has_bpd or grid.entities:
        lo_c = cb[0] if cb else (0, 0, 0)
        hi_c = cb[1] if cb else tuple(s - 1 for s in grid.size)
        if has_bpd or grid.entities:
            for i in grid.block_position_data:
                x, y, z = grid.coords(i)
                lo_c = tuple(min(lo_c[k], c) for k, c in enumerate((x, y, z)))
                hi_c = tuple(max(hi_c[k], c) for k, c in enumerate((x, y, z)))
        for i in range(3):
            if not (0 <= lo_c[i] + d[i] and hi_c[i] + d[i] < grid.size[i]):
                if not resize:
                    raise EditorError("out_of_bounds",
                                      f"offset {list(d)} moves content outside grid {list(grid.size)}; "
                                      "pass resize=true to grow")
    lo = tuple(min(0, d[i]) for i in range(3))
    hi = tuple(grid.size[i] + max(0, d[i]) for i in range(3))
    new_size = tuple(hi[i] - lo[i] for i in range(3))
    if any(new_size[i] > MAX_GRID_AXIS for i in range(3)):
        raise EditorError("bad_size", f"offset would need size {list(new_size)}, max {MAX_GRID_AXIS}")
    out = VoxelGrid.new(tuple(max(grid.size[i], new_size[i]) for i in range(3)))
    out.palette = [e.copy() for e in grid.palette]
    out._rebuild_index()
    out.format_version = grid.format_version
    out.compression = grid.compression
    out.extra_root = {k: nbt.deep_copy_tag(v) for k, v in grid.extra_root.items()}
    out.extra_structure = {k: nbt.deep_copy_tag(v) for k, v in grid.extra_structure.items()}
    shift = tuple(-lo[i] + d[i] if d[i] >= 0 else -lo[i] for i in range(3))
    # dest = src + d + (-lo) keeps everything inside [0, new_size)
    off = tuple(d[i] - lo[i] for i in range(3))
    for x in range(grid.size[0]):
        for y in range(grid.size[1]):
            for z in range(grid.size[2]):
                i = grid.index(x, y, z)
                j = out.index(x + off[0], y + off[1], z + off[2])
                out.primary[j] = grid.primary[i]
                out.secondary[j] = grid.secondary[i]
                if i in grid.block_position_data:
                    out.block_position_data[j] = grid.block_position_data[i]
    for ent in grid.entities:
        ne = {k: nbt.deep_copy_tag(v) for k, v in ent.items()}
        got = nbt.get_list(ne, "Pos")
        if got is not None and len(got[1]) >= 3:
            vals = [float(t.value) for t in got[1][:3]]
            ne["Pos"] = nbt.list_(nbt.TAG_DOUBLE, [
                nbt.double(vals[0] + d[0]), nbt.double(vals[1] + d[1]), nbt.double(vals[2] + d[2])])
        out.entities.append(ne)
    ox, oy, oz = grid.structure_world_origin
    out.structure_world_origin = (ox + d[0], oy + d[1], oz + d[2])
    return {"grid": out, "delta": list(d), "old_size": list(grid.size), "new_size": list(out.size)}


def align_at(clip: "Clipboard", axis: str, edge: str, to: int, other_axes_from=None) -> tuple[int, int, int]:
    """Compute a paste origin so the clipboard's ``edge`` on ``axis`` lands on ``to``."""
    ai = {"x": 0, "y": 1, "z": 2}[axis]
    if edge == "min":
        at_axis = to
    elif edge == "max":
        at_axis = to - (clip.size[ai] - 1)
    elif edge == "center":
        at_axis = to - clip.size[ai] // 2
    else:
        raise EditorError("bad_param", f"edge must be min|max|center, got {edge!r}")
    at = list(other_axes_from) if other_axes_from is not None else list(clip.origin)
    at[ai] = at_axis
    return (at[0], at[1], at[2])


def distribute_positions(axis: str, count: int, frm: int, to: int) -> list[int]:
    if not 2 <= count <= MAX_DISTRIBUTE:
        raise EditorError("bad_param", f"distribute count must be 2..{MAX_DISTRIBUTE}, got {count}")
    if count == 1:
        return [frm]
    step = (to - frm) / (count - 1)
    return [round(frm + i * step) for i in range(count)]


__all__ += ["coord_map", "extract_box", "blit", "erase_box", "transform_region",
            "content_bounds", "crop", "pad", "offset", "align_at",
            "distribute_positions", "MAX_REGION_CELLS", "MAX_DISTRIBUTE"]
