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


_OP_SCHEMA: dict[str, dict] = {
    "set": {
        "required": {"x": _is_int, "y": _is_int, "z": _is_int},
        "optional": {"block": lambda v: v is None or isinstance(v, str),
                     "states": lambda v: isinstance(v, dict),
                     "layer": lambda v: v in ("primary", "secondary")},
    },
    "fill": {
        "required": {"min": _is_vec3, "max": _is_vec3},
        "optional": {"block": lambda v: v is None or isinstance(v, str),
                     "states": lambda v: isinstance(v, dict)},
    },
    "replace": {
        "required": {"min": _is_vec3, "max": _is_vec3,
                     "old": lambda v: isinstance(v, str),
                     "new": lambda v: isinstance(v, str)},
        "optional": {"states": lambda v: isinstance(v, dict)},
    },
    "rotate": {
        "required": {},
        "optional": {"kind": lambda v: v in _TRANSFORM_KINDS},
    },
    "mirror": {
        "required": {},
        "optional": {"kind": lambda v: v in ("mirror_x", "mirror_z")},
    },
}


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
        # Phase 1: validate every op against the typed schema (no mutation).
        kinds = [validate_op(op, idx) for idx, op in enumerate(ops)]

        catalog = load_catalog(self.bedrock_version)
        work = self.grid.clone()
        applied = 0

        # Phase 2: execute on the clone; any failure rolls back (work is discarded).
        try:
            for idx, op in enumerate(ops):
                kind = kinds[idx]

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
                    set_cell(work, x, y, z, blk, states, layer=op.get("layer", "primary"))
                    applied += 1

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
                    replace_region(work, x0, y0, z0, x1, y1, z1, old, new, states)
                    applied += 1

                elif kind in ("rotate", "mirror"):
                    default = "rot90" if kind == "rotate" else "mirror_x"
                    tkind = op.get("kind") or default
                    work = work.transformed(tkind)
                    applied += 1
        except BatchError:
            raise
        except (KeyError, ValueError, IndexError, TypeError) as e:
            raise BatchError("op_failed", f"op failed: {e}", op_index=idx) from e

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
    side = {
        "bedrock_version": sess.bedrock_version,
        "undo": [base64.b64encode(mcstructure.dumps(g, 2, 0)).decode("ascii")
                 for g in sess.undo_stack],
        "redo": [base64.b64encode(mcstructure.dumps(g, 2, 0)).decode("ascii")
                 for g in sess.redo_stack],
        "max_undo": sess.max_undo,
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
            sess.undo_stack = [mcstructure.loads(base64.b64decode(x)) for x in meta.get("undo", [])]
            sess.redo_stack = [mcstructure.loads(base64.b64decode(x)) for x in meta.get("redo", [])]
            sess.max_undo = int(meta.get("max_undo", 50))
        except Exception:
            sess.undo_stack = []
            sess.redo_stack = []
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

    def __exit__(self, exc_type, exc, tb) -> None:
        try:
            if exc_type is None and self.sess is not None:
                now = mcstructure.dumps(self.sess.grid, 2, 0)
                if self._dirty or now != self._orig:
                    save_session_state(self.sess, self.path)
        finally:
            if self._lock is not None:
                self._lock.release()



__all__ = ["Session", "BatchError", "validate_op", "SessionLock", "SessionLockedError", "SessionStore", "load_session_state", "save_session_state"]
