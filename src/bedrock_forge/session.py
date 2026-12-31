"""Editing session: undo/redo, auto-save, and atomic batch operations.

Every mutation pushes a snapshot onto ``undo_stack`` and clears ``redo_stack``.
``batch`` applies a list of operations atomically against a clone: if any op
fails (e.g. out of bounds or invalid block), the session is rolled back
unchanged; ``dry_run=True`` validates and previews without mutating.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import mcstructure
from .build import fill_box, replace_region, set_cell
from .catalog import CatalogError, load_catalog, validate_block
from .io_utils import atomic_write_bytes, safe_join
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


@dataclass
class Session:
    grid: VoxelGrid
    path: Path | None = None
    bedrock_version: str = "1.26.70"
    undo_stack: list[VoxelGrid] = field(default_factory=list)
    redo_stack: list[VoxelGrid] = field(default_factory=list)
    max_undo: int = 50
    auto_save: bool = False

    def snapshot(self) -> None:
        self.undo_stack.append(self.grid.clone())
        if len(self.undo_stack) > self.max_undo:
            self.undo_stack.pop(0)
        self.redo_stack.clear()

    def _maybe_autosave(self) -> None:
        if self.auto_save and self.path is not None:
            data = mcstructure.dumps(self.grid, format_version=self.grid.format_version,
                                     compression=self.grid.compression)
            atomic_write_bytes(safe_join(self.path), data)

    def undo(self) -> bool:
        if not self.undo_stack:
            return False
        self.redo_stack.append(self.grid.clone())
        self.grid = self.undo_stack.pop()
        self._maybe_autosave()
        return True

    def redo(self) -> bool:
        if not self.redo_stack:
            return False
        self.undo_stack.append(self.grid.clone())
        self.grid = self.redo_stack.pop()
        self._maybe_autosave()
        return True

    def apply_batch(self, ops: list[dict[str, Any]], dry_run: bool = False) -> dict[str, Any]:
        """Apply a list of ops atomically.

        Supported ops:
        - ``{"op": "set", "x": int, "y": int, "z": int, "block": str|None, "states": dict?}``
        - ``{"op": "fill", "min": [x0,y0,z0], "max": [x1,y1,z1], "block": str|None, "states": dict?}``
        - ``{"op": "replace", "min": [x0,y0,z0], "max": [x1,y1,z1], "old": str, "new": str, "states": dict?}``
        """
        catalog = load_catalog(self.bedrock_version)
        work = self.grid.clone()
        applied = 0

        for idx, op in enumerate(ops):
            kind = op.get("op")
            if kind not in ("set", "fill", "replace"):
                raise BatchError("unknown_op", f"Unknown op {kind!r}", op_index=idx)

            if kind == "set":
                x, y, z = int(op["x"]), int(op["y"]), int(op["z"])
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
                set_cell(work, x, y, z, blk, states)
                applied += 1

            elif kind == "fill":
                x0, y0, z0 = (int(v) for v in op["min"])
                x1, y1, z1 = (int(v) for v in op["max"])
                blk = op.get("block")
                states = op.get("states") or {}
                if blk is not None:
                    err = validate_block(catalog, blk, states)
                    if err is not None:
                        raise BatchError(err.code, err.message, op_index=idx,
                                         extra=err.to_dict())
                fill_box(work, x0, y0, z0, x1, y1, z1, blk, states)
                applied += 1

            elif kind == "replace":
                x0, y0, z0 = (int(v) for v in op["min"])
                x1, y1, z1 = (int(v) for v in op["max"])
                old = str(op["old"])
                new = str(op["new"])
                states = op.get("states") or {}
                err = validate_block(catalog, new, states)
                if err is not None:
                    raise BatchError(err.code, err.message, op_index=idx, extra=err.to_dict())
                replace_region(work, x0, y0, z0, x1, y1, z1, old, new, states)
                applied += 1

        if not dry_run:
            self.snapshot()
            self.grid = work
            self._maybe_autosave()

        return {
            "applied": applied,
            "dry_run": dry_run,
            "size": list(work.size),
            "palette_count": len(work.palette),
        }


__all__ = ["Session", "BatchError"]
