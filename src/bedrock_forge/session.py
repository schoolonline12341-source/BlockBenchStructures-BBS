"""Editing session: undo/redo, auto-save, and atomic batch operations.

Every mutation pushes a snapshot onto ``undo_stack`` and clears ``redo_stack``.
``batch`` applies a list of operations atomically against a clone: if any op
fails (e.g. out of bounds or invalid block), the session is rolled back
unchanged; ``dry_run=True`` validates and previews without mutating.
"""

from __future__ import annotations

import base64
import json
import os
from dataclasses import dataclass, field
from itertools import zip_longest
from pathlib import Path
from typing import Any

from . import mcstructure, primitives
from .build import fill_box, replace_region, set_cell
from .catalog import CatalogError, load_catalog, validate_block
from . import editor as editor_mod
from .editor import (
    Clipboard,
    EditorError,
    EditorState,
    Selection,
    Shape,
    grow_grid,
)
from .io_utils import PathTraversalError, atomic_write_bytes, safe_join
from .model import VoxelGrid


class BatchError(ValueError):
    """Raised when a batch operation fails; carries structured details."""

    def __init__(self, code: str, message: str, op_index: int | None = None,
                 extra: dict | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.op_index = op_index
        self.extra = extra or {}

    def to_dict(self) -> dict:
        return {
            "code": self.code,
            "message": self.message,
            "op_index": self.op_index,
            **self.extra,
        }


# --- typed batch-op schema -------------------------------------------------
# Every batch operation is validated against this schema BEFORE execution:
# op name, required/optional fields with expected types, no unknown fields.
# On violation a BatchError is raised with the operation index, the field
# name and the expected shape.

_TRANSFORM_KINDS = {"rot90", "rot180", "rot270", "mirror_x", "mirror_z", "transpose", "identity"}


def _is_int(v: object) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_vec3(v: object) -> bool:
    return isinstance(v, list) and len(v) == 3 and all(_is_int(c) for c in v)


def _is_mask(v: object) -> bool:
    if not isinstance(v, dict):
        return False
    allowed = {"block", "region", "height", "noise"}
    if not set(v) <= allowed:
        return False
    if "block" in v and not isinstance(v["block"], str):
        return False
    if "region" in v:
        r = v["region"]
        if not (isinstance(r, dict) and _is_vec3(r.get("min")) and _is_vec3(r.get("max"))):
            return False
    if "height" in v:
        h = v["height"]
        if not (isinstance(h, list) and len(h) == 2 and all(_is_int(c) for c in h)):
            return False
    if "noise" in v:
        n = v["noise"]
        if not isinstance(n, dict) or not set(n) <= {"seed", "threshold"}:
            return False
    return True


_OP_SCHEMA: dict[str, dict] = {
    "set": {
        "required": {"x": _is_int, "y": _is_int, "z": _is_int},
        "optional": {"block": lambda v: v is None or isinstance(v, str),
                     "states": lambda v: isinstance(v, dict),
                     "layer": lambda v: v in ("primary", "secondary"),
                     "mask": _is_mask},
    },
    "fill": {
        "required": {"min": _is_vec3, "max": _is_vec3},
        "optional": {"block": lambda v: v is None or isinstance(v, str),
                     "states": lambda v: isinstance(v, dict), "mask": _is_mask},
    },
    "replace": {
        "required": {"min": _is_vec3, "max": _is_vec3,
                     "old": lambda v: isinstance(v, str),
                     "new": lambda v: isinstance(v, str)},
        "optional": {"states": lambda v: isinstance(v, dict), "mask": _is_mask},
    },
    "rotate": {
        "required": {},
        "optional": {"kind": lambda v: v in _TRANSFORM_KINDS},
    },
    "mirror": {
        "required": {},
        "optional": {"kind": lambda v: v in ("mirror_x", "mirror_z")},
    },
    # --- primitives (P2.1): all routed through bedrock_forge.primitives ---
    "box": {"required": {"min": _is_vec3, "max": _is_vec3},
            "optional": {"block": lambda v: v is None or isinstance(v, str),
                         "states": lambda v: isinstance(v, dict), "mask": _is_mask}},
    "hollow-box": {"required": {"min": _is_vec3, "max": _is_vec3, "block": lambda v: isinstance(v, str)},
                   "optional": {"states": lambda v: isinstance(v, dict), "mask": _is_mask}},
    "line": {"required": {"p0": _is_vec3, "p1": _is_vec3},
             "optional": {"block": lambda v: v is None or isinstance(v, str),
                          "states": lambda v: isinstance(v, dict), "mask": _is_mask}},
    "plane": {"required": {"min": _is_vec3, "max": _is_vec3, "axis": lambda v: v in ("x", "y", "z")},
              "optional": {"block": lambda v: v is None or isinstance(v, str),
                           "states": lambda v: isinstance(v, dict), "mask": _is_mask}},
    "cylinder": {"required": {"center": lambda v: isinstance(v, list) and len(v) == 2 and all(_is_int(c) for c in v),
                               "y0": _is_int, "y1": _is_int, "radius": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0},
                 "optional": {"block": lambda v: v is None or isinstance(v, str),
                              "states": lambda v: isinstance(v, dict), "axis": lambda v: v in ("x", "y", "z"),
                              "mask": _is_mask}},
    "sphere": {"required": {"center": _is_vec3, "radius": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0},
               "optional": {"block": lambda v: v is None or isinstance(v, str),
                            "states": lambda v: isinstance(v, dict), "hollow": lambda v: isinstance(v, bool),
                            "mask": _is_mask}},
    "stairs": {"required": {"min": _is_vec3, "max": _is_vec3, "block": lambda v: isinstance(v, str)},
               "optional": {"facing": _is_int, "upside_down": lambda v: isinstance(v, bool),
                            "states": lambda v: isinstance(v, dict), "mask": _is_mask}},
    "slab": {"required": {"min": _is_vec3, "max": _is_vec3, "block": lambda v: isinstance(v, str)},
             "optional": {"upper": lambda v: isinstance(v, bool),
                          "states": lambda v: isinstance(v, dict), "mask": _is_mask}},
    "wall": {"required": {"p0": _is_vec3, "p1": _is_vec3, "height": _is_int, "block": lambda v: isinstance(v, str)},
             "optional": {"states": lambda v: isinstance(v, dict), "mask": _is_mask}},
    "rotated-box": {"required": {"center": _is_vec3, "size": _is_vec3, "quarter_turns": _is_int, "block": lambda v: isinstance(v, str)},
                    "optional": {"states": lambda v: isinstance(v, dict), "mask": _is_mask}},
    "extrude": {"required": {"profile": lambda v: isinstance(v, list) and all(isinstance(c, list) and len(c) == 2 for c in v),
                            "y0": _is_int, "y1": _is_int, "block": lambda v: isinstance(v, str)},
                "optional": {"states": lambda v: isinstance(v, dict), "mask": _is_mask}},
    "copy": {"required": {"src_min": _is_vec3, "src_max": _is_vec3, "dst_min": _is_vec3},
             "optional": {"mask": _is_mask}},
    "array": {"required": {"src_min": _is_vec3, "src_max": _is_vec3, "offset": _is_vec3, "count": lambda v: _is_int(v) and v >= 1},
              "optional": {"mask": _is_mask}},
    "noise": {"required": {"min": _is_vec3, "max": _is_vec3, "block": lambda v: isinstance(v, str)},
              "optional": {"seed": _is_int, "threshold": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
                           "base": lambda v: v is None or isinstance(v, str),
                           "states": lambda v: isinstance(v, dict), "mask": _is_mask}},
    "clear": {"required": {"min": _is_vec3, "max": _is_vec3},
              "optional": {"mask": _is_mask, "layer": lambda v: v in ("primary", "secondary")}},
    "set-batch": {"required": {"cells": lambda v: isinstance(v, list) and all(isinstance(c, list) and len(c) >= 4 for c in v)},
                  "optional": {"mask": _is_mask}},
    "resize": {"required": {"size": _is_vec3},
               "optional": {"fill": lambda v: _is_int(v)}},
    # --- Phase 1 editor ops: selections, clipboard, layers -----------------
    # These do not touch the grid palette/cells except where noted; grid-mutating
    # ops are rejected with layer_locked while the active layer is locked.
    "select-box": {"required": {"min": _is_vec3, "max": _is_vec3},
                   "optional": {"add": lambda v: isinstance(v, bool)}},
    "select-sphere": {"required": {"center": _is_vec3,
                                   "radius": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0},
                      "optional": {"hollow": lambda v: isinstance(v, bool),
                                   "add": lambda v: isinstance(v, bool)}},
    "select-cylinder": {"required": {"center": lambda v: isinstance(v, list) and len(v) == 2 and all(_is_int(c) for c in v),
                                    "a0": _is_int, "a1": _is_int,
                                    "radius": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0},
                        "optional": {"axis": lambda v: v in ("x", "y", "z"),
                                     "add": lambda v: isinstance(v, bool)}},
    "select-plane": {"required": {"min": _is_vec3, "max": _is_vec3, "axis": lambda v: v in ("x", "y", "z")},
                     "optional": {"add": lambda v: isinstance(v, bool)}},
    "select-clear": {"required": {}, "optional": {}},
    "clipboard-copy": {"required": {},
                       "optional": {"min": _is_vec3, "max": _is_vec3}},
    "clipboard-cut": {"required": {}, "optional": {"min": _is_vec3, "max": _is_vec3}},
    "erase-selection": {"required": {}, "optional": {}},
    "paste": {"required": {},
              "optional": {"at": _is_vec3, "offset": _is_vec3, "anchor": lambda v: isinstance(v, bool),
                           "resize": lambda v: isinstance(v, bool)}},
    "duplicate": {"required": {"offset": _is_vec3}, "optional": {}},
    "move-selection": {"required": {},
                       "optional": {"at": _is_vec3, "offset": _is_vec3}},
    "layers-add": {"required": {"name": lambda v: isinstance(v, str)}, "optional": {}},
    "layers-rename": {"required": {"from": lambda v: isinstance(v, str), "to": lambda v: isinstance(v, str)},
                      "optional": {}},
    "layers-select": {"required": {"name": lambda v: isinstance(v, str)}, "optional": {}},
    "layers-toggle": {"required": {"name": lambda v: isinstance(v, str)}, "optional": {}},
    "layers-lock": {"required": {"name": lambda v: isinstance(v, str)},
                    "optional": {"locked": lambda v: isinstance(v, bool)}},
    "layers-delete": {"required": {"name": lambda v: isinstance(v, str)}, "optional": {}},
    # --- Phase 2 structural ops ---------------------------------------------
    "snap": {"required": {"min": _is_vec3, "max": _is_vec3}, "optional": {}},
    "align": {"required": {"axis": lambda v: v in ("x", "y", "z"),
                           "edge": lambda v: v in ("min", "max", "center"),
                           "to": _is_int},
              "optional": {"resize": lambda v: isinstance(v, bool)}},
    "distribute": {"required": {"axis": lambda v: v in ("x", "y", "z"),
                                "count": lambda v: _is_int(v) and 2 <= v <= 64,
                                "from": _is_int, "to": _is_int},
                   "optional": {"resize": lambda v: isinstance(v, bool)}},
    "rotate-region": {"required": {"kind": lambda v: v in _TRANSFORM_KINDS,
                                   "min": _is_vec3, "max": _is_vec3},
                      "optional": {"pivot": _is_vec3, "resize": lambda v: isinstance(v, bool)}},
    "mirror-region": {"required": {"axis": lambda v: v in ("x", "z"),
                                   "min": _is_vec3, "max": _is_vec3},
                      "optional": {"pivot": _is_vec3, "resize": lambda v: isinstance(v, bool)}},
    "join": {"required": {"path": lambda v: isinstance(v, str), "at": _is_vec3},
             "optional": {"resize": lambda v: isinstance(v, bool)}},
    "crop": {"required": {}, "optional": {"min": _is_vec3, "max": _is_vec3}},
    "pad": {"required": {"margin": lambda v: (_is_int(v) and v >= 0) or
                                           (_is_vec3(v) and all(c >= 0 for c in v))},
            "optional": {}},
    "offset": {"required": {"delta": _is_vec3},
               "optional": {"resize": lambda v: isinstance(v, bool)}},
    "trim-air": {"required": {}, "optional": {}},
}

MAX_BATCH_OPS = 10_000

# Ops that mutate grid cells (rejected with layer_locked when the active
# layer is locked). Everything else in _OP_SCHEMA except the editor ops below.
_EDITOR_ONLY_OPS = {
    "select-box", "select-sphere", "select-cylinder", "select-plane", "select-clear",
    "clipboard-copy", "layers-add", "layers-rename", "layers-select",
    "layers-toggle", "layers-lock", "layers-delete", "snap",
}
_GRID_MUTATING_EDITOR_OPS = {"clipboard-cut", "erase-selection", "paste", "duplicate", "move-selection"}


def validate_op(op: object, op_index: int) -> str:
    """Validate one batch op against the typed schema; return its op name.

    Raises :class:`BatchError` with op_index, field name and expected shape.
    """
    if not isinstance(op, dict):
        raise BatchError("invalid_op", f"operation must be a JSON object, got {type(op).__name__}",
                         op_index=op_index, extra={"field": None, "expected": "object"})
    kind = op.get("op")
    if not isinstance(kind, str) or kind not in _OP_SCHEMA:
        raise BatchError("unknown_op", f"unknown op {kind!r}; expected one of {sorted(_OP_SCHEMA)}",
                         op_index=op_index, extra={"field": "op", "expected": sorted(_OP_SCHEMA)})
    schema = _OP_SCHEMA[kind]
    for fname, check in schema["required"].items():
        if fname not in op:
            raise BatchError("missing_field", f"op {kind!r} is missing required field {fname!r}",
                             op_index=op_index, extra={"field": fname, "expected": "present"})
        if not check(op[fname]):
            raise BatchError("bad_field_type",
                             f"op {kind!r} field {fname!r} has wrong type: {op[fname]!r}",
                             op_index=op_index, extra={"field": fname, "expected": "see docs/batch-schema.md"})
    for fname, check in schema["optional"].items():
        if fname in op and not check(op[fname]):
            raise BatchError("bad_field_type",
                             f"op {kind!r} field {fname!r} has wrong value: {op[fname]!r}",
                             op_index=op_index, extra={"field": fname, "expected": "see docs/batch-schema.md"})
    unknown = set(op) - set(schema["required"]) - set(schema["optional"]) - {"op"}
    if unknown:
        raise BatchError("unknown_field",
                         f"op {kind!r} has unknown fields: {sorted(unknown)}",
                         op_index=op_index, extra={"field": sorted(unknown)[0], "expected": "known field"})
    return kind


@dataclass
class Session:
    grid: VoxelGrid
    path: Path | None = None
    bedrock_version: str = "1.26.70"
    undo_stack: list[VoxelGrid] = field(default_factory=list)
    redo_stack: list[VoxelGrid] = field(default_factory=list)
    max_undo: int = 50
    auto_save: bool = False
    # Phase 1: editor state (selection/clipboard/layers) participates in history
    editor: EditorState = field(default_factory=EditorState)
    editor_undo: list[EditorState] = field(default_factory=list)
    editor_redo: list[EditorState] = field(default_factory=list)

    def snapshot(self) -> None:
        self.undo_stack.append(self.grid.clone())
        self.editor_undo.append(self.editor.clone())
        if len(self.undo_stack) > self.max_undo:
            self.undo_stack.pop(0)
            self.editor_undo.pop(0)
        self.redo_stack.clear()
        self.editor_redo.clear()

    def _maybe_autosave(self) -> None:
        if self.auto_save and self.path is not None:
            data = mcstructure.dumps(self.grid, format_version=self.grid.format_version,
                                     compression=self.grid.compression)
            atomic_write_bytes(safe_join(self.path), data)

    def undo(self) -> bool:
        if not self.undo_stack:
            return False
        self.redo_stack.append(self.grid.clone())
        self.editor_redo.append(self.editor.clone())
        self.grid = self.undo_stack.pop()
        self.editor = self.editor_undo.pop() if self.editor_undo else EditorState()
        self._maybe_autosave()
        return True

    def redo(self) -> bool:
        if not self.redo_stack:
            return False
        self.undo_stack.append(self.grid.clone())
        self.editor_undo.append(self.editor.clone())
        self.grid = self.redo_stack.pop()
        self.editor = self.editor_redo.pop() if self.editor_redo else EditorState()
        self._maybe_autosave()
        return True

    def apply_batch(self, ops: list[dict[str, Any]], dry_run: bool = False) -> dict[str, Any]:
        """Apply a list of ops atomically (clone + rollback on any error).

        Supported ops (validated against the typed schema first):
        - ``{"op": "set", "x": int, "y": int, "z": int, "block": str|None, "states"?, "layer"?}``
        - ``{"op": "fill", "min": [x,y,z], "max": [x,y,z], "block": str|None, "states"?}``
        - ``{"op": "replace", "min": [x,y,z], "max": [x,y,z], "old": str, "new": str, "states"?}``
        - ``{"op": "rotate", "kind": "rot90"|"rot180"|"rot270"|"transpose"?}``
        - ``{"op": "mirror", "kind": "mirror_x"|"mirror_z"?}``
        """
        if not isinstance(ops, list):
            raise BatchError("invalid_ops", "Batch must be a JSON array of operations.")
        if len(ops) > MAX_BATCH_OPS:
            raise BatchError("batch_too_large",
                             f"batch has {len(ops)} ops > limit {MAX_BATCH_OPS}")
        from .editor import MAX_REGION_CELLS as _MRC

        def _region_guard_idx(op: dict, idx: int, limit: int) -> None:
            """Region-shaped ops may not address more than MAX_REGION_CELLS cells."""
            mn, mx = op.get("min"), op.get("max")
            if mn is None or mx is None:
                return
            try:
                vol = 1
                for a, b in zip(mn, mx):
                    vol *= abs(int(b) - int(a)) + 1
            except (TypeError, ValueError):
                return
            if vol > limit:
                raise BatchError("region_too_large",
                                 f"op {op.get('op')!r} region {mn}..{mx} has {vol} cells > limit {limit}",
                                 op_index=idx)
        # Phase 1: validate every op against the typed schema (no mutation).
        kinds = [validate_op(op, idx) for idx, op in enumerate(ops)]
        for idx, op in enumerate(ops):
            if isinstance(op, dict) and "min" in op and "max" in op:
                _region_guard_idx(op, idx, _MRC)

        catalog = load_catalog(self.bedrock_version)
        work = self.grid.clone()
        editor_work = self.editor.clone()
        applied = 0

        # Phase 2: execute on the clone; any failure rolls back (work is discarded).
        try:
            for idx, op in enumerate(ops):
                kind = kinds[idx]

                # Layer lock: grid-mutating ops are rejected while the active
                # layer is locked (structured error, session unchanged).
                if kind not in _EDITOR_ONLY_OPS and editor_work.layers.active_locked():
                    raise BatchError(
                        "layer_locked",
                        f"active layer {editor_work.layers.active!r} is locked; "
                        "unlock it (layers-lock) or switch layers (layers-select) before mutating",
                        op_index=idx, extra={"layer": editor_work.layers.active})

                if kind == "set":
                    x, y, z = op["x"], op["y"], op["z"]
                    if not work.in_bounds(x, y, z):
                        raise BatchError("out_of_bounds", f"({x},{y},{z}) out of bounds {work.size}",
                                         op_index=idx)
                    blk = op.get("block")
                    states = op.get("states") or {}
                    if blk is not None:
                        err = validate_block(catalog, blk, states)
                        if err is not None:
                            raise BatchError(err.code, err.message, op_index=idx,
                                             extra=err.to_dict())
                    mask = op.get("mask")
                    if primitives.masked_set(work, x, y, z, blk, states, mask):
                        applied += 1
                    else:
                        applied += 1  # masked-out cell: validated, not written

                elif kind == "fill":
                    x0, y0, z0 = op["min"]
                    x1, y1, z1 = op["max"]
                    blk = op.get("block")
                    states = op.get("states") or {}
                    if blk is not None:
                        err = validate_block(catalog, blk, states)
                        if err is not None:
                            raise BatchError(err.code, err.message, op_index=idx,
                                             extra=err.to_dict())
                    mask = op.get("mask")
                    if mask:
                        primitives.masked_fill(work, (x0, y0, z0), (x1, y1, z1), blk, states, mask)
                    else:
                        fill_box(work, x0, y0, z0, x1, y1, z1, blk, states)
                    applied += 1

                elif kind == "replace":
                    x0, y0, z0 = op["min"]
                    x1, y1, z1 = op["max"]
                    old = op["old"]
                    new = op["new"]
                    states = op.get("states") or {}
                    err = validate_block(catalog, new, states)
                    if err is not None:
                        raise BatchError(err.code, err.message, op_index=idx, extra=err.to_dict())
                    primitives.masked_replace(work, (x0, y0, z0), (x1, y1, z1), old, new, states, op.get("mask"))
                    applied += 1

                elif kind in ("rotate", "mirror"):
                    default = "rot90" if kind == "rotate" else "mirror_x"
                    tkind = op.get("kind") or default
                    work = work.transformed(tkind)
                    applied += 1

                elif kind == "box":
                    blk = op.get("block"); states = op.get("states") or {}
                    if blk is not None:
                        err = validate_block(catalog, blk, states)
                        if err is not None:
                            raise BatchError(err.code, err.message, op_index=idx, extra=err.to_dict())
                    mn, mx = op["min"], op["max"]
                    mask = op.get("mask")
                    if mask:
                        primitives.masked_fill(work, tuple(mn), tuple(mx), blk, states, mask)
                    else:
                        primitives.box(work, tuple(mn), tuple(mx), blk, states)
                    applied += 1

                elif kind == "hollow-box":
                    err = validate_block(catalog, op["block"], op.get("states") or {})
                    if err is not None:
                        raise BatchError(err.code, err.message, op_index=idx, extra=err.to_dict())
                    primitives.hollow_box(work, tuple(op["min"]), tuple(op["max"]), op["block"], op.get("states"))
                    applied += 1

                elif kind == "line":
                    primitives.line(work, tuple(op["p0"]), tuple(op["p1"]), op.get("block"), op.get("states"))
                    applied += 1

                elif kind == "plane":
                    primitives.plane(work, tuple(op["min"]), tuple(op["max"]), op["axis"], op.get("block"), op.get("states"))
                    applied += 1

                elif kind == "cylinder":
                    primitives.cylinder(work, op["center"][0], op["center"][1], op["y0"], op["y1"],
                                        float(op["radius"]), op.get("block"), op.get("states"), op.get("axis", "y"))
                    applied += 1

                elif kind == "sphere":
                    primitives.sphere(work, tuple(op["center"]), float(op["radius"]), op.get("block"),
                                      op.get("states"), bool(op.get("hollow", False)))
                    applied += 1

                elif kind == "stairs":
                    primitives.stairs(work, tuple(op["min"]), tuple(op["max"]), op["block"],
                                      int(op.get("facing", 0)), bool(op.get("upside_down", False)), op.get("states"))
                    applied += 1

                elif kind == "slab":
                    primitives.slab(work, tuple(op["min"]), tuple(op["max"]), op["block"],
                                    bool(op.get("upper", False)), op.get("states"))
                    applied += 1

                elif kind == "wall":
                    primitives.wall(work, tuple(op["p0"]), tuple(op["p1"]), op["height"], op["block"], op.get("states"))
                    applied += 1

                elif kind == "rotated-box":
                    primitives.rotated_box(work, tuple(op["center"]), tuple(op["size"]), op["quarter_turns"], op["block"], op.get("states"))
                    applied += 1

                elif kind == "extrude":
                    primitives.extrude(work, [tuple(c) for c in op["profile"]], op["y0"], op["y1"], op["block"], op.get("states"))
                    applied += 1

                elif kind == "copy":
                    primitives.copy_region(work, tuple(op["src_min"]), tuple(op["src_max"]), tuple(op["dst_min"]))
                    applied += 1

                elif kind == "array":
                    primitives.array_repeat(work, tuple(op["src_min"]), tuple(op["src_max"]),
                                            tuple(op["offset"]), op["count"])
                    applied += 1

                elif kind == "noise":
                    primitives.noise_terrain(work, tuple(op["min"]), tuple(op["max"]), op["block"],
                                             int(op.get("seed", 0)), float(op.get("threshold", 0.5)),
                                             op.get("base"), op.get("states"))
                    applied += 1

                elif kind == "clear":
                    mn, mx = op["min"], op["max"]
                    layer = op.get("layer", "primary")
                    mask = op.get("mask")
                    for x in range(max(0, mn[0]), min(work.size[0], mx[0])):
                        for y in range(max(0, mn[1]), min(work.size[1], mx[1])):
                            for z in range(max(0, mn[2]), min(work.size[2], mx[2])):
                                if primitives.mask_matches(work, x, y, z, mask):
                                    i = work.index(x, y, z)
                                    if layer == "primary":
                                        work.primary[i] = -1
                                    else:
                                        work.secondary[i] = -1
                    applied += 1

                elif kind == "resize":
                    nsz = tuple(op["size"])
                    if any(v <= 0 for v in nsz) or max(nsz) > 512:
                        raise BatchError("bad_size", f"resize size must be 1..512 per axis, got {nsz}", op_index=idx)
                    if nsz != tuple(work.size):
                        work = VoxelGrid.new(nsz, fill=op.get("fill", -1))
                        # NOTE: resize replaces the grid (documented); recipes use it first
                    applied += 1

                elif kind == "set-batch":
                    for c in op["cells"]:
                        x, y, z, blk = c[0], c[1], c[2], c[3]
                        states = c[4] if len(c) > 4 and isinstance(c[4], dict) else {}
                        if not work.in_bounds(x, y, z):
                            raise BatchError("out_of_bounds", f"({x},{y},{z}) out of bounds {work.size}", op_index=idx)
                        if blk is not None:
                            err = validate_block(catalog, blk, states)
                            if err is not None:
                                raise BatchError(err.code, err.message, op_index=idx, extra=err.to_dict())
                        if primitives.mask_matches(work, x, y, z, op.get("mask")):
                            set_cell(work, x, y, z, blk, states)
                    applied += 1

                # --- Phase 1 editor ops -------------------------------------
                elif kind == "select-box":
                    shape = Shape.from_dict({"kind": "box", "min": op["min"], "max": op["max"]})
                    editor_work.selection.add(shape, bool(op.get("add", False)))
                    applied += 1

                elif kind == "select-sphere":
                    shape = Shape.from_dict({"kind": "sphere", "center": op["center"],
                                            "radius": op["radius"], "hollow": bool(op.get("hollow", False))})
                    editor_work.selection.add(shape, bool(op.get("add", False)))
                    applied += 1

                elif kind == "select-cylinder":
                    shape = Shape.from_dict({"kind": "cylinder", "center": op["center"],
                                            "a0": op["a0"], "a1": op["a1"], "radius": op["radius"],
                                            "axis": op.get("axis", "y")})
                    editor_work.selection.add(shape, bool(op.get("add", False)))
                    applied += 1

                elif kind == "select-plane":
                    shape = Shape.from_dict({"kind": "plane", "min": op["min"], "max": op["max"],
                                            "axis": op["axis"]})
                    editor_work.selection.add(shape, bool(op.get("add", False)))
                    applied += 1

                elif kind == "select-clear":
                    editor_work.selection.clear()
                    applied += 1

                elif kind in ("clipboard-copy", "clipboard-cut"):
                    if "min" in op and "max" in op:
                        lo, hi = (lambda a, b: (tuple(min(x, y) for x, y in zip(a, b)),
                                                tuple(max(x, y) for x, y in zip(a, b))))(op["min"], op["max"])
                        cells = [(x, y, z)
                                 for x in range(max(0, lo[0]), min(work.size[0], hi[0] + 1))
                                 for y in range(max(0, lo[1]), min(work.size[1], hi[1] + 1))
                                 for z in range(max(0, lo[2]), min(work.size[2], hi[2] + 1))]
                    else:
                        cells = editor_work.selection.cells(work)
                    if not cells:
                        raise BatchError("empty_selection",
                                         "nothing selected; use select-box/sphere/cylinder/plane or min/max",
                                         op_index=idx)
                    editor_work.clipboard = Clipboard.capture(work, cells)
                    if kind == "clipboard-cut":
                        _erase_cells(work, cells)
                    applied += 1

                elif kind == "erase-selection":
                    cells = editor_work.selection.cells(work)
                    if not cells:
                        raise BatchError("empty_selection", "nothing selected to erase", op_index=idx)
                    _erase_cells(work, cells)
                    applied += 1

                elif kind == "paste":
                    if editor_work.clipboard is None or editor_work.clipboard.is_empty:
                        raise BatchError("empty_clipboard", "clipboard is empty; copy something first",
                                         op_index=idx)
                    at = _paste_placement(op, editor_work, work, idx)
                    res = editor_work.clipboard.paste(work, tuple(at),
                                                     resize=bool(op.get("resize", False)))
                    work = res.pop("grid")
                    applied += 1

                elif kind == "duplicate":
                    cells = editor_work.selection.cells(work)
                    if not cells:
                        raise BatchError("empty_selection", "nothing selected to duplicate", op_index=idx)
                    editor_work.clipboard = Clipboard.capture(work, cells)
                    b = editor_work.selection.bounds(work)
                    at = (b[0][0] + op["offset"][0], b[0][1] + op["offset"][1], b[0][2] + op["offset"][2])
                    res = editor_work.clipboard.paste(work, at, resize=False)
                    work = res.pop("grid")
                    applied += 1

                elif kind == "move-selection":
                    cells = editor_work.selection.cells(work)
                    if not cells:
                        raise BatchError("empty_selection", "nothing selected to move", op_index=idx)
                    editor_work.clipboard = Clipboard.capture(work, cells)
                    _erase_cells(work, cells)
                    b = editor_work.selection.bounds(work)
                    if "at" in op:
                        at = tuple(op["at"])
                    elif "offset" in op:
                        at = (b[0][0] + op["offset"][0], b[0][1] + op["offset"][1], b[0][2] + op["offset"][2])
                    else:
                        raise BatchError("missing_field",
                                         "move-selection needs one of 'at' or 'offset'", op_index=idx,
                                         extra={"field": "at/offset", "expected": "present"})
                    res = editor_work.clipboard.paste(work, at, resize=False)
                    work = res.pop("grid")
                    applied += 1

                elif kind == "layers-add":
                    editor_work.layers.add(op["name"])
                    applied += 1
                elif kind == "layers-rename":
                    editor_work.layers.rename(op["from"], op["to"])
                    applied += 1
                elif kind == "layers-select":
                    editor_work.layers.select(op["name"])
                    applied += 1
                elif kind == "layers-toggle":
                    editor_work.layers.toggle(op["name"])
                    applied += 1
                elif kind == "layers-lock":
                    editor_work.layers.set_locked(op["name"], bool(op.get("locked", True)))
                    applied += 1
                elif kind == "layers-delete":
                    editor_work.layers.delete(op["name"])
                    applied += 1

                # --- Phase 2 structural ops ------------------------------------
                elif kind == "snap":
                    lo, hi = op["min"], op["max"]
                    nlo = tuple(max(0, min(lo[i], hi[i])) for i in range(3))
                    nhi = tuple(min(work.size[i] - 1, max(lo[i], hi[i])) for i in range(3))
                    editor_work.selection = Selection([Shape.from_dict(
                        {"kind": "box", "min": list(nlo), "max": list(nhi)})])
                    applied += 1

                elif kind == "align":
                    if editor_work.clipboard is None or editor_work.clipboard.is_empty:
                        raise BatchError("empty_clipboard", "clipboard is empty; copy first",
                                         op_index=idx)
                    b = editor_work.selection.bounds(work)
                    other = b[0] if b is not None else editor_work.clipboard.origin
                    at = editor_mod.align_at(editor_work.clipboard, op["axis"], op["edge"],
                                             op["to"], other_axes_from=other)
                    res = editor_work.clipboard.paste(work, at, resize=bool(op.get("resize", False)))
                    work = res.pop("grid")
                    applied += 1

                elif kind == "distribute":
                    if editor_work.clipboard is None or editor_work.clipboard.is_empty:
                        raise BatchError("empty_clipboard", "clipboard is empty; copy first",
                                         op_index=idx)
                    cb = editor_work.clipboard
                    b = editor_work.selection.bounds(work)
                    other = b[0] if b is not None else cb.origin
                    ai = {"x": 0, "y": 1, "z": 2}[op["axis"]]
                    positions = editor_mod.distribute_positions(op["axis"], op["count"],
                                                                op["from"], op["to"])
                    for pos in positions:
                        at = list(other)
                        at[ai] = pos
                        res = cb.paste(work, tuple(at), resize=bool(op.get("resize", False)))
                        work = res.pop("grid")
                    applied += 1

                elif kind in ("rotate-region", "mirror-region"):
                    if kind == "rotate-region":
                        tkind = op["kind"]
                    else:
                        tkind = "mirror_x" if op["axis"] == "x" else "mirror_z"
                    res = editor_mod.transform_region(work, op["min"], op["max"], tkind,
                                                     pivot=op.get("pivot"),
                                                     resize=bool(op.get("resize", False)))
                    work = res.pop("grid")
                    applied += 1

                elif kind == "join":
                    other_grid = mcstructure.load(str(safe_join(op["path"])))
                    res = editor_mod.blit(work, other_grid, op["at"],
                                          resize=bool(op.get("resize", False)))
                    work = res.pop("grid")
                    applied += 1

                elif kind in ("crop", "trim-air"):
                    if "min" in op and "max" in op:
                        lo, hi = op["min"], op["max"]
                    else:
                        b = editor_mod.content_bounds(work)
                        if b is None:
                            raise BatchError("nothing_to_crop", "grid has no filled cells",
                                             op_index=idx)
                        lo, hi = b
                    res = editor_mod.crop(work, lo, hi)
                    work = res.pop("grid")
                    applied += 1

                elif kind == "pad":
                    res = editor_mod.pad(work, op["margin"])
                    work = res.pop("grid")
                    applied += 1

                elif kind == "offset":
                    res = editor_mod.offset(work, op["delta"], resize=bool(op.get("resize", False)))
                    work = res.pop("grid")
                    applied += 1
        except BatchError:
            raise
        except PathTraversalError as e:
            raise BatchError("path_traversal", str(e), op_index=idx) from e
        except EditorError as e:
            raise BatchError(e.code, e.message, op_index=idx, extra=e.extra) from e
        except (KeyError, ValueError, IndexError, TypeError) as e:
            raise BatchError("op_failed", f"op failed: {e}", op_index=idx) from e

        if not dry_run:
            self.snapshot()
            self.grid = work
            self.editor = editor_work
            self._maybe_autosave()

        return {
            "applied": applied,
            "dry_run": dry_run,
            "size": list(work.size),
            "palette_count": len(work.palette),
            "active_layer": editor_work.layers.active,
            "selection": editor_work.selection.info(work),
            "clipboard": editor_work.clipboard.info() if editor_work.clipboard else None,
        }


def _erase_cells(grid: VoxelGrid, cells: list[tuple[int, int, int]]) -> int:
    """Erase cells on both layers and drop their block-position data."""
    n = 0
    for x, y, z in cells:
        if not grid.in_bounds(x, y, z):
            continue
        i = grid.index(x, y, z)
        grid.primary[i] = -1
        grid.secondary[i] = -1
        grid.block_position_data.pop(i, None)
        n += 1
    return n


def _paste_placement(op: dict, editor: EditorState, grid: VoxelGrid, idx: int) -> tuple[int, int, int]:
    """Resolve paste placement: at | offset | anchor (selection min corner)."""
    if "at" in op:
        return tuple(op["at"])  # type: ignore[return-value]
    if "offset" in op:
        cb = editor.clipboard
        assert cb is not None
        return (cb.origin[0] + op["offset"][0], cb.origin[1] + op["offset"][1],
                cb.origin[2] + op["offset"][2])
    if op.get("anchor"):
        b = editor.selection.bounds(grid)
        if b is None:
            raise BatchError("empty_selection", "anchor paste needs a non-empty selection", op_index=idx)
        return b[0]
    raise BatchError("missing_field", "paste needs one of 'at', 'offset' or 'anchor'",
                     op_index=idx, extra={"field": "at/offset/anchor", "expected": "present"})


# ---------------------------------------------------------------------------
# Exclusive file locking + persisted undo/redo (CLI-Anything session store)
# ---------------------------------------------------------------------------

class SessionLockedError(RuntimeError):
    """Raised when the session file is locked by another process."""

    def __init__(self, path: Path):
        super().__init__(f"session file {path} is locked by another process")
        self.code = "session_locked"
        self.path = path

    def to_dict(self) -> dict:
        return {"code": self.code, "message": str(self), "path": str(self.path)}


class SessionLock:
    """Exclusive, non-blocking advisory lock on ``<path>.lock``.

    POSIX uses fcntl.flock; Windows falls back to msvcrt.locking. A second
    process trying to open the same session file gets :class:`SessionLockedError`
    immediately instead of corrupting state.
    """

    def __init__(self, path: str | os.PathLike):
        self.lock_path = Path(str(path) + ".lock")
        self._fh = None

    def acquire(self) -> None:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(self.lock_path, "a+b")
        try:
            if os.name == "nt":
                import msvcrt
                fh.seek(0)
                try:
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                except OSError:
                    fh.close()
                    raise SessionLockedError(Path(self.lock_path))
            else:
                import fcntl
                try:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError:
                    fh.close()
                    raise SessionLockedError(Path(self.lock_path))
            self._fh = fh
        except BaseException:
            raise

    def release(self) -> None:
        if self._fh is not None:
            try:
                if os.name == "nt":
                    import msvcrt
                    self._fh.seek(0)
                    try:
                        msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
                    except OSError:
                        pass
                else:
                    import fcntl
                    fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
            finally:
                self._fh.close()
                self._fh = None

    def __enter__(self) -> "SessionLock":
        self.acquire()
        return self

    def __exit__(self, *exc) -> None:
        self.release()


def _sidecar_path(path: Path) -> Path:
    return Path(str(path) + ".session.json")


def save_session_state(sess: Session, path: str | os.PathLike) -> None:
    """Persist grid + undo/redo stacks atomically under the session lock."""
    from .io_utils import atomic_write_bytes as _awb, atomic_write_text as _awt, safe_join
    p = safe_join(path)
    data = mcstructure.dumps(sess.grid, format_version=sess.grid.format_version,
                             compression=sess.grid.compression)
    _awb(p, data)
    def _entry(g: VoxelGrid, e: EditorState) -> dict:
        return {
            "grid": base64.b64encode(mcstructure.dumps(g, 2, 0)).decode("ascii"),
            "editor": e.to_dict(),
        }

    undo_entries = [_entry(g, e) for g, e in zip_longest(sess.undo_stack, sess.editor_undo)]
    redo_entries = [_entry(g, e) for g, e in zip_longest(sess.redo_stack, sess.editor_redo)]
    side = {
        "v": 2,
        "bedrock_version": sess.bedrock_version,
        "undo": undo_entries,
        "redo": redo_entries,
        "max_undo": sess.max_undo,
        "editor": sess.editor.to_dict(),
    }
    _awt(_sidecar_path(p), json.dumps(side))


def load_session_state(path: str | os.PathLike, bedrock_version: str = "1.26.70") -> Session:
    """Load a session file (+ sidecar undo/redo) into a Session."""
    from .io_utils import safe_join
    p = safe_join(path)
    if not p.exists():
        raise FileNotFoundError(f"No session at {p}. Run 'new' or 'open' first.")
    grid = mcstructure.loads(p.read_bytes())
    sess = Session(grid=grid, path=p, bedrock_version=bedrock_version)
    side = _sidecar_path(p)
    if side.exists():
        try:
            meta = json.loads(side.read_text(encoding="utf-8"))
            undo, undo_ed = [], []
            for x in meta.get("undo", []):
                # v2 entries are {"grid": b64, "editor": {...}}; legacy entries are plain b64 strings
                if isinstance(x, dict):
                    undo.append(mcstructure.loads(base64.b64decode(x["grid"])))
                    undo_ed.append(EditorState.from_dict(x.get("editor")))
                else:
                    undo.append(mcstructure.loads(base64.b64decode(x)))
                    undo_ed.append(EditorState())
            redo, redo_ed = [], []
            for x in meta.get("redo", []):
                if isinstance(x, dict):
                    redo.append(mcstructure.loads(base64.b64decode(x["grid"])))
                    redo_ed.append(EditorState.from_dict(x.get("editor")))
                else:
                    redo.append(mcstructure.loads(base64.b64decode(x)))
                    redo_ed.append(EditorState())
            sess.undo_stack = undo
            sess.editor_undo = undo_ed
            sess.redo_stack = redo
            sess.editor_redo = redo_ed
            sess.max_undo = int(meta.get("max_undo", 50))
            if meta.get("editor") is not None:
                sess.editor = EditorState.from_dict(meta["editor"])
        except Exception:
            sess.undo_stack = []
            sess.redo_stack = []
            sess.editor_undo = []
            sess.editor_redo = []
    return sess


class SessionStore:
    """Context manager: exclusive lock + load + (dirty -> save) on exit.

    Usage::

        with SessionStore(path, bedrock_version=bv) as sess:
            sess.apply_batch(ops)          # auto-saves on exit when dirty
    """

    def __init__(self, path: str | os.PathLike, bedrock_version: str = "1.26.70",
                 create_empty: bool = False):
        self.path = Path(path)
        self.bedrock_version = bedrock_version
        self.create_empty = create_empty
        self._lock: SessionLock | None = None
        self.sess: Session | None = None
        self._dirty = False

    def __enter__(self) -> Session:
        self._lock = SessionLock(self.path)
        self._lock.acquire()
        if self.path.exists():
            self.sess = load_session_state(self.path, self.bedrock_version)
        elif self.create_empty:
            self.sess = Session(grid=VoxelGrid.new((16, 16, 16)), path=self.path,
                                bedrock_version=self.bedrock_version)
        else:
            self._lock.release()
            raise FileNotFoundError(f"No session at {self.path}. Run 'new' or 'open' first.")
        self.sess.path = self.path
        self._orig_snapshot()
        return self.sess

    def _orig_snapshot(self) -> None:
        self._orig = mcstructure.dumps(self.sess.grid, 2, 0)
        self._orig_editor = json.dumps(self.sess.editor.to_dict(), sort_keys=True)

    def __exit__(self, exc_type, exc, tb) -> None:
        try:
            if exc_type is None and self.sess is not None:
                now = mcstructure.dumps(self.sess.grid, 2, 0)
                now_editor = json.dumps(self.sess.editor.to_dict(), sort_keys=True)
                if self._dirty or now != self._orig or now_editor != self._orig_editor:
                    save_session_state(self.sess, self.path)
        finally:
            if self._lock is not None:
                self._lock.release()



__all__ = ["Session", "BatchError", "validate_op", "SessionLock", "SessionLockedError", "SessionStore", "load_session_state", "save_session_state"]
