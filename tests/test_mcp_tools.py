"""MCP tool surface tests: all 10 tools driven through handle_request /
_dispatch_tool, with typed-arg validation and structured error recovery."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from bedrock_forge import mcstructure
from bedrock_forge.generators.medieval_house import generate_medieval_house
from bedrock_forge.mcp_server import TOOLS, _dispatch_tool, handle_request, tools_list_hash


def _call(name: str, args: dict, req_id: int = 1) -> dict:
    return handle_request({"jsonrpc": "2.0", "id": req_id,
                           "method": "tools/call",
                           "params": {"name": name, "arguments": args}})


def _result(resp: dict) -> dict:
    assert "result" in resp, resp
    return json.loads(resp["result"]["content"][0]["text"])


@pytest.fixture()
def house_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    g = generate_medieval_house(width=24, depth=22, stories=3, seed=42)
    mcstructure.dump(g, "house.mcstructure", format_version=2, compression=0)
    return tmp_path / "house.mcstructure"


def test_tools_list_shape():
    resp = handle_request({"jsonrpc": "2.0", "id": 0, "method": "tools/list"})
    tools = resp["result"]["tools"]
    assert tools == TOOLS
    assert len(tools) == 31  # M5: 12; Phase 1: +10 editor; Phase 2: +8 structural; Phase 5: +forge_explain
    for t in tools:
        schema = t["inputSchema"]
        assert schema["type"] == "object"
        assert "properties" in schema and "required" in schema


def test_initialize_pinned_protocol():
    resp = handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    assert resp["result"]["protocolVersion"] == "2024-11-05"
    assert resp["result"]["serverInfo"]["name"] == "bedrock-forge"


def test_new_inspect_check_render_export(house_file: Path):
    r = _call("forge_new", {"generator": "medieval-house", "width": 24, "depth": 22,
                            "stories": 3, "seed": 7, "out": "gen.mcstructure"})
    d = _result(r)
    assert d["size"][0] == 24 and (house_file.parent / "gen.mcstructure").exists()

    d = _result(_call("forge_inspect", {"path": "gen.mcstructure"}))
    assert d["palette_count"] > 0 and d["validation_errors"] == []

    d = _result(_call("forge_check", {"path": "gen.mcstructure"}))
    assert d["ok"] is True and d["floating_clusters"] == 0
    assert d["bounding_box"] is not None and "minecraft:" in json.dumps(d["block_histogram"])

    d = _result(_call("forge_render", {"path": "gen.mcstructure", "out": "g.png", "tile": 8}))
    assert d["width"] > 0 and (house_file.parent / "g.png").exists()

    d = _result(_call("forge_export", {"input": "gen.mcstructure", "out": "v1.mcstructure",
                                        "format_version": 1, "compression": 0}))
    assert d["format_version"] == 1
    g = mcstructure.load(str(house_file.parent / "v1.mcstructure"))
    assert g.format_version == 1

    d = _result(_call("forge_export", {"input": "gen.mcstructure", "out": "c.mcstructure",
                                        "format_version": 2, "compression": 1}))
    g = mcstructure.load(str(house_file.parent / "c.mcstructure"))
    assert g.compression == 1


def test_validate_block_tool():
    d = _result(_call("forge_validate_block", {"block": "minecraft:oak_log",
                                               "states": {"pillar_axis": "x"}}))
    assert d["valid"] is True
    d = _result(_call("forge_validate_block", {"block": "minecraft:nope"}))
    assert d["valid"] is False and d["error"]["code"] == "unknown_block"


def test_transform_tool(house_file: Path):
    d = _result(_call("forge_transform", {"path": "house.mcstructure", "kind": "rot90",
                                        "out": "rot.mcstructure"}))
    assert d["out_size"] == [d["in_size"][2], d["in_size"][1], d["in_size"][0]]
    g = mcstructure.load(str(house_file.parent / "rot.mcstructure"))
    assert g.size == tuple(d["out_size"])
    # invalid kind -> structured error
    resp = _call("forge_transform", {"path": "house.mcstructure", "kind": "rot45"})
    assert resp["error"]["data"]["code"] == "invalid_args"


def test_import_session_batch(house_file: Path):
    d = _result(_call("forge_import", {"path": "house.mcstructure", "session": "s.mcstructure"}))
    assert d["size"][0] == 24
    d = _result(_call("forge_session", {"action": "status", "session": "s.mcstructure"}))
    assert d["exists"] is True and d["undo_depth"] == 1

    ops = [{"op": "set", "x": 0, "y": 0, "z": 0, "block": "minecraft:gold_block"}]
    d = _result(_call("forge_batch", {"ops": ops, "input": "house.mcstructure",
                                       "out": "edited.mcstructure"}))
    assert d["applied"] == 1
    # dry run does not write
    d = _result(_call("forge_batch", {"ops": ops, "input": "house.mcstructure",
                                       "out": "dry.mcstructure", "dry_run": True}))
    assert d["dry_run"] is True and not (house_file.parent / "dry.mcstructure").exists()
    # rollback: bad op leaves output absent
    resp = _call("forge_batch", {"ops": [{"op": "set", "x": 9999, "y": 0, "z": 0,
                                         "block": "minecraft:stone"}],
                                 "input": "house.mcstructure", "out": "bad.mcstructure"})
    assert resp["error"]["data"]["code"] == "out_of_bounds"
    assert not (house_file.parent / "bad.mcstructure").exists()

    d = _result(_call("forge_session", {"action": "undo", "session": "s.mcstructure"}))
    assert d["undone"] is True
    d = _result(_call("forge_session", {"action": "redo", "session": "s.mcstructure"}))
    assert d["redone"] is True
    d = _result(_call("forge_session", {"action": "save", "session": "s.mcstructure",
                                         "out": "saved.mcstructure", "compression": 1}))
    assert (house_file.parent / "saved.mcstructure").exists()


def test_unknown_tool_and_bad_args_structured():
    resp = _call("forge_nope", {})
    assert resp["error"]["code"] == -32601
    resp = _call("forge_new", {"generator": "medieval-house"})  # missing out
    assert resp["error"]["code"] == -32602
    assert resp["error"]["data"]["code"] == "invalid_args"
    resp = _call("forge_new", {"generator": 42, "out": "x.mcstructure"})
    assert resp["error"]["data"]["code"] == "invalid_args"
    # malformed line never crashes the server
    resp = handle_request({"jsonrpc": "2.0", "id": 2, "method": 42})
    assert resp["error"]["code"] == -32600


def test_dispatch_tool_direct(house_file: Path):
    d = _dispatch_tool("forge_check", {"path": "house.mcstructure"})
    assert d["ok"] is True
    with pytest.raises(Exception):
        _dispatch_tool("forge_check", {"path": "../escape.mcstructure"})


def test_tools_hash_stable():
    assert tools_list_hash() == tools_list_hash()
    assert len(tools_list_hash()) == 64
