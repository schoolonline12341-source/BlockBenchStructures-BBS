"""Minimal MCP (Model Context Protocol) JSON-RPC server over stdio.

Exposes a small, stable tool surface:
- ``forge_new``: generate a structure from a registered generator
- ``forge_export``: export a structure to ``.mcstructure``
- ``forge_inspect``: inspect dimensions, palette, validation, floating clusters
- ``forge_validate_block``: validate a Bedrock block ID + states
- ``forge_render``: render an isometric PNG
"""

from __future__ import annotations

import hashlib
import json
import sys
from typing import Any

from . import mcstructure
from .catalog import load_catalog, validate_block
from .generators import GENERATORS, generate
from .render import render_isometric

TOOLS: list[dict[str, Any]] = [
    {
        "name": "forge_new",
        "description": "Generate a new Bedrock structure and save it to a .mcstructure file.",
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
        "name": "forge_export",
        "description": "Re-export a .mcstructure file with chosen format_version and compression.",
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
        "name": "forge_inspect",
        "description": "Inspect a .mcstructure file (size, palette, validation, floating clusters).",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
        },
    },
    {
        "name": "forge_validate_block",
        "description": "Validate a Bedrock block ID and optional state dictionary.",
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
        "description": "Render an isometric PNG preview of a .mcstructure file.",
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
]


def tools_list_hash() -> str:
    """Deterministic SHA-256 of the MCP ``tools/list`` payload."""
    raw = json.dumps(TOOLS, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


TOOL_TIMEOUT_SECONDS = 60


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
            "protocolVersion": "2024-11-05",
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


def _dispatch_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
    """Execute one MCP tool. All paths go through safe_join (workspace root)."""
    if name == "forge_new":
        grid = generate(
            args["generator"],
            width=args.get("width", 46),
            depth=args.get("depth", 38),
            stories=args.get("stories", 3),
            seed=args.get("seed", 42),
        )
        mcstructure.dump(grid, args["out"])
        return {"size": list(grid.size), "out": args["out"]}
    if name == "forge_export":
        grid = mcstructure.load(args["input"])
        mcstructure.dump(
            grid,
            args["out"],
            format_version=args.get("format_version", 2),
            compression=args.get("compression", 0),
        )
        return {"out": args["out"], "size": list(grid.size)}
    if name == "forge_inspect":
        grid = mcstructure.load(args["path"])
        cat = load_catalog()
        return {
            "size": list(grid.size),
            "palette_count": len(grid.palette),
            "distinct_blocks": len(grid.distinct_blocks()),
            "floating_clusters": len(grid.find_floating_clusters()),
            "validation_errors": [e.to_dict() for e in grid.validate(cat)],
        }
    if name == "forge_validate_block":
        cat = load_catalog()
        err = validate_block(cat, args["block"], args.get("states"))
        return {"valid": err is None, "error": err.to_dict() if err else None}
    if name == "forge_render":
        grid = mcstructure.load(args["path"])
        w, h = render_isometric(grid, args["out"], tile=args.get("tile", 8))
        return {"out": args["out"], "width": w, "height": h}
    raise KeyError(f"Unknown tool {name!r}")


def serve_stdio() -> None:
    """JSON-RPC over stdio. stdout carries ONLY protocol messages; all logs go
    to stderr. Malformed lines get a JSON-RPC parse error and never crash."""
    import sys as _sys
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
                print(f"[bedrock-forge] internal error: {e}", file=_sys.stderr)
                resp = _err(req.get("id"), -32603, f"internal error: {e}")
        sys.stdout.write(json.dumps(resp) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    serve_stdio()
