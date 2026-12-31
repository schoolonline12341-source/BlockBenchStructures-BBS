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


def handle_request(req: dict[str, Any]) -> dict[str, Any]:
    req_id = req.get("id")
    method = req.get("method")
    params = req.get("params") or {}

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}

    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        try:
            if name == "forge_new":
                grid = generate(
                    args["generator"],
                    width=args.get("width", 46),
                    depth=args.get("depth", 38),
                    stories=args.get("stories", 3),
                    seed=args.get("seed", 42),
                )
                mcstructure.dump(grid, args["out"])
                res = {"size": list(grid.size), "out": args["out"]}
            elif name == "forge_export":
                grid = mcstructure.load(args["input"])
                mcstructure.dump(
                    grid,
                    args["out"],
                    format_version=args.get("format_version", 2),
                    compression=args.get("compression", 0),
                )
                res = {"out": args["out"], "size": list(grid.size)}
            elif name == "forge_inspect":
                grid = mcstructure.load(args["path"])
                cat = load_catalog()
                res = {
                    "size": list(grid.size),
                    "palette_count": len(grid.palette),
                    "distinct_blocks": len(grid.distinct_blocks()),
                    "floating_clusters": len(grid.find_floating_clusters()),
                    "validation_errors": [e.to_dict() for e in grid.validate(cat)],
                }
            elif name == "forge_validate_block":
                cat = load_catalog()
                err = validate_block(cat, args["block"], args.get("states"))
                res = {"valid": err is None, "error": err.to_dict() if err else None}
            elif name == "forge_render":
                grid = mcstructure.load(args["path"])
                w, h = render_isometric(grid, args["out"], tile=args.get("tile", 8))
                res = {"out": args["out"], "width": w, "height": h}
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Unknown tool {name!r}"},
                }
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": json.dumps(res)}]},
            }
        except Exception as e:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32000, "message": str(e)},
            }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Unknown method {method!r}"},
    }


def serve_stdio() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        req = json.loads(line)
        resp = handle_request(req)
        sys.stdout.write(json.dumps(resp) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    serve_stdio()
