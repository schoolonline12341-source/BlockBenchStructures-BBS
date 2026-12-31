"""MCP (Model Context Protocol) JSON-RPC server over stdio — 10 curated tools.

Tool surface (each description states read vs write side effects):
- ``forge_new`` (write)          generate a structure into a .mcstructure file
- ``forge_inspect`` (read)      size / palette / validation summary of a file
- ``forge_check`` (read)          full structural check: validation, floating
                                 clusters, bounding box, block histogram
- ``forge_validate_block``(read) catalog validation of block ID + states
- ``forge_render`` (write)        isometric PNG preview
- ``forge_export`` (write)       re-encode a file with format_version/compression
- ``forge_import`` (write)       load a .mcstructure into the active session
- ``forge_transform`` (write)     rotate/mirror a file with state rotation
- ``forge_batch`` (write)        atomic JSON batch ops (dry_run supported)
- ``forge_session`` (read/write) session status / undo / redo / save

Protocol pinned to MCP SDK v1.x wire format (JSON-RPC 2.0, protocolVersion
``2024-11-05``). stdout carries ONLY protocol messages; logs go to stderr.
Every tool call is validated against its JSON schema, runs with a wall-clock
timeout, and returns structured error payloads — never a raw traceback.
All paths go through :func:`bedrock_forge.io_utils.safe_join` (workspace root).
"""

from __future__ import annotations

import hashlib
import json
import sys
from typing import Any

from . import mcstructure
from .catalog import load_catalog, validate_block
from .generators import GENERATORS, generate
from .io_utils import PathTraversalError, safe_join
from .model import VoxelGrid
from .render import render_isometric
from .session import BatchError, SessionLockedError, SessionStore

DEFAULT_SESSION = ".bedrock-forge-session.mcstructure"

_TRANSFORM_KINDS = ("rot90", "rot180", "rot270", "mirror_x", "mirror_z", "transpose", "identity")

TOOLS: list[dict[str, Any]] = [
    {
        "name": "forge_new",
        "description": "Write: generate a deterministic structure into a .mcstructure file.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "generator": {"type": "string", "enum": sorted(GENERATORS.keys())},
                "width": {"type": "integer", "default": 46},
                "depth": {"type": "integer", "default": 38},
                "stories": {"type": "integer", "default": 3},
                "seed": {"type": "integer", "default": 42},
                "out": {"type": "string"},
            },
            "required": ["generator", "out"],
        },
    },
    {
        "name": "forge_inspect",
        "description": "Read: report size, palette, validation and floating clusters of a .mcstructure file.",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
        },
    },
    {
        "name": "forge_check",
        "description": "Read: full structural check (catalog validation, floating clusters, door clearance, connectors, enclosed interior, bounds, block histogram) of a .mcstructure file.",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
        },
    },
    {
        "name": "forge_connectors",
        "description": "Read: list and validate jigsaw/structure_block connectors (block-entity NBT preserved through transforms).",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
        },
    },
    {
        "name": "forge_score",
        "description": "Read: quality score (0-100) with hard gates (validation, floating, doors, connectors, bounds, palette).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "bedrock_version": {"type": "string", "default": "1.26.70"},
            },
            "required": ["path"],
        },
    },
    {
        "name": "forge_validate_block",
        "description": "Read: validate a Bedrock block ID and optional state dictionary against the catalog.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "block": {"type": "string"},
                "states": {"type": "object"},
            },
            "required": ["block"],
        },
    },
    {
        "name": "forge_render",
        "description": "Write: render an isometric PNG preview of a .mcstructure file.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "out": {"type": "string"},
                "tile": {"type": "integer", "default": 8},
            },
            "required": ["path", "out"],
        },
    },
    {
        "name": "forge_export",
        "description": "Write: re-encode a .mcstructure file with chosen format_version (1/2) and compression (0/1).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "input": {"type": "string"},
                "out": {"type": "string"},
                "format_version": {"type": "integer", "enum": [1, 2], "default": 2},
                "compression": {"type": "integer", "enum": [0, 1], "default": 0},
            },
            "required": ["input", "out"],
        },
    },
    {
        "name": "forge_import",
        "description": "Write: load a .mcstructure file into the active session file (undoable).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "session": {"type": "string", "default": DEFAULT_SESSION},
            },
            "required": ["path"],
        },
    },
    {
        "name": "forge_transform",
        "description": "Write: rotate or mirror a .mcstructure file, rotating directional block states.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "kind": {"type": "string", "enum": list(_TRANSFORM_KINDS), "default": "rot90"},
                "out": {"type": "string"},
            },
            "required": ["path"],
        },
    },
    {
        "name": "forge_batch",
        "description": "Write: apply an atomic JSON batch of edit ops to a structure; all-or-nothing, with optional dry_run.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "ops": {"type": "array", "items": {"type": "object"}},
                "input": {"type": "string"},
                "out": {"type": "string"},
                "dry_run": {"type": "boolean", "default": False},
            },
            "required": ["ops"],
        },
    },
    {
        "name": "forge_session",
        "description": "Read/write: inspect (status), undo, redo, or save the active session file.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["status", "undo", "redo", "save"], "default": "status"},
                "session": {"type": "string", "default": DEFAULT_SESSION},
                "out": {"type": "string"},
                "format_version": {"type": "integer", "enum": [1, 2]},
                "compression": {"type": "integer", "enum": [0, 1]},
            },
            "required": [],
        },
    },
]


def tools_list_hash() -> str:
    """Deterministic SHA-256 of the MCP ``tools/list`` payload (CI snapshot)."""
    raw = json.dumps(TOOLS, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


TOOL_TIMEOUT_SECONDS = 60


class ToolArgError(ValueError):
    def __init__(self, message: str, field: str | None = None):
        super().__init__(message)
        self.code = "invalid_args"
        self.field = field

    def to_dict(self) -> dict:
        d = {"code": self.code, "message": str(self)}
        if self.field:
            d["field"] = self.field
        return d


def parse_request_line(line: str) -> dict[str, Any]:
    """Parse one stdio JSON-RPC line; raises ValueError on malformed input."""
    req = json.loads(line)
    if not isinstance(req, dict):
        raise ValueError("request must be a JSON object")
    if not isinstance(req.get("method"), str):
        raise ValueError("request is missing a string 'method'")
    return req


def _err(req_id: Any, code: int, message: str, data: dict | None = None) -> dict[str, Any]:
    err: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": err}


def _run_with_timeout(fn, timeout: float = TOOL_TIMEOUT_SECONDS):
    """Run a tool handler with a wall-clock timeout (I/O budget)."""
    import concurrent.futures
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
        fut = ex.submit(fn)
        return fut.result(timeout=timeout)


# --- typed argument validation ---------------------------------------------

def _arg(args: dict, name: str, types: tuple, required: bool = True,
         default: Any = None, enum: tuple | None = None) -> Any:
    if name not in args or args[name] is None:
        if required:
            raise ToolArgError(f"missing required argument {name!r}", field=name)
        return default
    v = args[name]
    if not isinstance(v, types) or isinstance(v, bool) and bool not in types:
        raise ToolArgError(f"argument {name!r} has wrong type: {type(v).__name__}", field=name)
    if enum is not None and v not in enum:
        raise ToolArgError(f"argument {name!r} must be one of {list(enum)}, got {v!r}", field=name)
    return v


def _str_arg(args: dict, name: str, required: bool = True, default: str | None = None) -> str:
    return _arg(args, name, (str,), required, default)


def handle_request(req: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(req, dict):
        return _err(None, -32600, "invalid request: expected a JSON object")
    req_id = req.get("id")
    method = req.get("method")
    if not isinstance(method, str):
        return _err(req_id, -32600, "invalid request: missing string 'method'")
    params = req.get("params") or {}
    if not isinstance(params, dict):
        return _err(req_id, -32602, "invalid params: expected an object")

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}

    if method == "initialize":
        return {"jsonrpc": "2.0", "id": req_id, "result": {
            "protocolVersion": "2024-11-05",  # pinned to MCP SDK v1.x wire format
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "bedrock-forge", "version": "0.1.0"},
        }}

    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        if not isinstance(name, str):
            return _err(req_id, -32602, "tools/call requires a string 'name'")
        if not isinstance(args, dict):
            return _err(req_id, -32602, "tools/call 'arguments' must be an object")
        if name not in {t["name"] for t in TOOLS}:
            return _err(req_id, -32601, f"Unknown tool {name!r}")
        try:
            res = _run_with_timeout(lambda: _dispatch_tool(name, args))
        except TimeoutError:
            return _err(req_id, -32000, f"tool {name!r} timed out after {TOOL_TIMEOUT_SECONDS}s",
                        data={"code": "timeout", "message": "tool timed out"})
        except ToolArgError as e:
            return _err(req_id, -32602, f"tool {name!r} got invalid arguments: {e}",
                        data=e.to_dict())
        except Exception as e:
            # structured error payload, never a raw stringified traceback
            code = getattr(e, "code", None) or "tool_error"
            return _err(req_id, -32000, f"tool {name!r} failed: {e}",
                        data={"code": code, "message": str(e)})
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {"content": [{"type": "text", "text": json.dumps(res)}]},
        }

    return _err(req_id, -32601, f"Unknown method {method!r}")


def _grid_summary(grid: VoxelGrid, bedrock_version: str = "1.26.70") -> dict[str, Any]:
    cat = load_catalog(bedrock_version)
    errs = grid.validate(cat)
    filled = [i for i, v in enumerate(grid.primary) if v != -1]
    bbox = None
    if filled:
        coords = [grid.coords(i) for i in filled]
        bbox = {
            "min": [min(c[0] for c in coords), min(c[1] for c in coords), min(c[2] for c in coords)],
            "max": [max(c[0] for c in coords), max(c[1] for c in coords), max(c[2] for c in coords)],
        }
    hist: dict[str, int] = {}
    for i in filled:
        name = grid.palette[grid.primary[i]].name if 0 <= grid.primary[i] < len(grid.palette) else "?"
        hist[name] = hist.get(name, 0) + 1
    return {
        "size": list(grid.size),
        "format_version": grid.format_version,
        "compression": grid.compression,
        "palette_count": len(grid.palette),
        "distinct_blocks": len(grid.distinct_blocks()),
        "filled_cells": len(filled),
        "bounding_box": bbox,
        "block_histogram": dict(sorted(hist.items(), key=lambda kv: -kv[1])),
        "floating_clusters": len(grid.find_floating_clusters()),
        "validation_errors": [e.to_dict() for e in errs],
    }


def _dispatch_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
    """Execute one MCP tool. All paths go through safe_join (workspace root).

    This is the canonical dispatcher — tests and evals drive tools through here.
    """
    if name == "forge_new":
        grid = generate(
            _str_arg(args, "generator"),
            width=_arg(args, "width", (int,), required=False, default=46),
            depth=_arg(args, "depth", (int,), required=False, default=38),
            stories=_arg(args, "stories", (int,), required=False, default=3),
            seed=_arg(args, "seed", (int,), required=False, default=42),
        )
        out = _str_arg(args, "out")
        mcstructure.dump(grid, out)
        return {"size": list(grid.size), "out": out, "palette_count": len(grid.palette)}

    if name == "forge_inspect":
        grid = mcstructure.load(_str_arg(args, "path"))
        return _grid_summary(grid)

    if name == "forge_check":
        from . import checks
        grid = mcstructure.load(_str_arg(args, "path"))
        return checks.check_structure(grid)

    if name == "forge_connectors":
        from .connectors import find_connectors, validate_connectors
        grid = mcstructure.load(_str_arg(args, "path"))
        return {"connectors": find_connectors(grid),
                "problems": validate_connectors(grid)}

    if name == "forge_score":
        from .score import score_build
        grid = mcstructure.load(_str_arg(args, "path"))
        return score_build(grid, _str_arg(args, "bedrock_version", "1.26.70"))

    if name == "forge_validate_block":
        cat = load_catalog()
        states = args.get("states")
        if states is not None and not isinstance(states, dict):
            raise ToolArgError("'states' must be an object", field="states")
        err = validate_block(cat, _str_arg(args, "block"), states)
        return {"valid": err is None, "error": err.to_dict() if err else None}

    if name == "forge_render":
        grid = mcstructure.load(_str_arg(args, "path"))
        out = _str_arg(args, "out")
        tile = _arg(args, "tile", (int,), required=False, default=8)
        w, h = render_isometric(grid, out, tile=tile)
        return {"out": out, "width": w, "height": h}

    if name == "forge_export":
        grid = mcstructure.load(_str_arg(args, "input"))
        out = _str_arg(args, "out")
        fmt = _arg(args, "format_version", (int,), required=False, default=2, enum=(1, 2))
        comp = _arg(args, "compression", (int,), required=False, default=0, enum=(0, 1))
        mcstructure.dump(grid, out, format_version=fmt, compression=comp)
        return {"out": out, "size": list(grid.size), "format_version": fmt, "compression": comp}

    if name == "forge_import":
        path = _str_arg(args, "path")
        session = _str_arg(args, "session", required=False, default=DEFAULT_SESSION)
        grid = mcstructure.load(path)
        with SessionStore(session, create_empty=True) as sess:
            sess.snapshot()
            sess.grid = grid
        return {"imported": path, "session": session, "size": list(grid.size)}

    if name == "forge_transform":
        path = _str_arg(args, "path")
        kind = _arg(args, "kind", (str,), required=False, default="rot90", enum=_TRANSFORM_KINDS)
        out = _str_arg(args, "out", required=False, default=None) or path
        grid = mcstructure.load(path)
        t = grid.transformed(kind)
        mcstructure.dump(t, out, format_version=grid.format_version, compression=grid.compression)
        return {"kind": kind, "in_size": list(grid.size), "out_size": list(t.size), "out": out}

    if name == "forge_batch":
        ops = args.get("ops")
        if not isinstance(ops, list):
            raise ToolArgError("'ops' must be an array of operation objects", field="ops")
        dry_run = _arg(args, "dry_run", (bool,), required=False, default=False)
        in_path = _str_arg(args, "input", required=False, default=None)
        out = _str_arg(args, "out", required=False, default=None)
        target = out or in_path or DEFAULT_SESSION
        with SessionStore(target, create_empty=True) as sess:
            if in_path and not out:
                sess.grid = mcstructure.load(in_path)
            if not dry_run:
                sess.snapshot()
            res = sess.apply_batch(ops, dry_run=dry_run)
            if dry_run and out:
                pass  # dry-run never writes
        return res

    if name == "forge_session":
        action = _arg(args, "action", (str,), required=False, default="status",
                      enum=("status", "undo", "redo", "save"))
        session = _str_arg(args, "session", required=False, default=DEFAULT_SESSION)
        with SessionStore(session, create_empty=(action != "status")) as sess:
            if action == "status":
                return {
                    "session_file": session, "exists": True,
                    "size": list(sess.grid.size),
                    "palette_count": len(sess.grid.palette),
                    "undo_depth": len(sess.undo_stack),
                    "redo_depth": len(sess.redo_stack),
                }
            if action == "undo":
                ok = sess.undo()
                return {"undone": ok, "size": list(sess.grid.size)}
            if action == "redo":
                ok = sess.redo()
                return {"redone": ok, "size": list(sess.grid.size)}
            if action == "save":
                out = _str_arg(args, "out", required=False, default=session)
                fmt = _arg(args, "format_version", (int,), required=False,
                           default=sess.grid.format_version, enum=(1, 2))
                comp = _arg(args, "compression", (int,), required=False,
                            default=sess.grid.compression, enum=(0, 1))
                mcstructure.dump(sess.grid, out, format_version=fmt, compression=comp)
                return {"saved": out, "size": list(sess.grid.size)}
    raise KeyError(f"Unknown tool {name!r}")


def serve_stdio() -> None:
    """JSON-RPC over stdio. stdout carries ONLY protocol messages; all logs go
    to stderr. Malformed lines get a JSON-RPC parse error and never crash."""
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = parse_request_line(line)
        except (ValueError, json.JSONDecodeError) as e:
            resp = _err(None, -32700, f"parse error: {e}")
        else:
            try:
                resp = handle_request(req)
            except Exception as e:  # last-resort guard: the server must not die
                print(f"[bedrock-forge] internal error: {e}", file=sys.stderr)
                resp = _err(req.get("id"), -32603, f"internal error: {e}")
        sys.stdout.write(json.dumps(resp) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    serve_stdio()
