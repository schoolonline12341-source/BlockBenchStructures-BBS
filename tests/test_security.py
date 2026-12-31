"""P0.4 — untrusted-input hardening: path traversal, malformed batch ops,
malformed JSON-RPC, non-UTF-8 NBT. All must produce structured errors, never a
panic, and never write outside the workspace."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from bedrock_forge import mcstructure, nbt
from bedrock_forge.cli import main
from bedrock_forge.io_utils import PathTraversalError, safe_join
from bedrock_forge.mcp_server import handle_request, parse_request_line
from bedrock_forge.model import VoxelGrid
from bedrock_forge.session import BatchError, Session, validate_op


def test_safe_join_rejects_traversal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "ok.mcstructure").write_bytes(b"x")
    assert safe_join("ok.mcstructure") == (tmp_path / "ok.mcstructure").resolve()
    with pytest.raises(PathTraversalError):
        safe_join("../escape.mcstructure")
    with pytest.raises(PathTraversalError):
        safe_join("sub/../../escape.mcstructure")
    with pytest.raises(PathTraversalError):
        safe_join("/etc/passwd")  # absolute path outside the workspace
    # symlink escape
    (tmp_path / "link").symlink_to("/etc")
    with pytest.raises(PathTraversalError):
        safe_join("link/passwd")


def test_cli_export_path_traversal_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    r = runner.invoke(main, ["new", "medieval-house", "--width", "24", "--depth", "22",
                             "--stories", "3", "--seed", "1", "--json"])
    assert r.exit_code == 0, r.output
    r2 = runner.invoke(main, ["export", "../evil.mcstructure", "--json"])
    assert r2.exit_code != 0
    j = json.loads(r2.output)
    assert j["ok"] is False
    assert not (tmp_path.parent / "evil.mcstructure").exists()
    r3 = runner.invoke(main, ["export", "/tmp/bedrock-forge-evil.mcstructure", "--json"])
    assert r3.exit_code != 0
    assert not Path("/tmp/bedrock-forge-evil.mcstructure").exists()


def test_batch_op_schema_errors_carry_index_field_and_shape():
    # malformed op at index 37
    ops = [{"op": "set", "x": i % 8, "y": 0, "z": i // 8, "block": "minecraft:stone"}
           for i in range(37)]
    ops.append({"op": "set", "x": "not-an-int", "y": 0, "z": 0, "block": "minecraft:stone"})
    with pytest.raises(BatchError) as ei:
        for i, op in enumerate(ops):
            validate_op(op, i)
    assert ei.value.op_index == 37
    assert ei.value.extra.get("field") == "x"

    with pytest.raises(BatchError) as ei2:
        validate_op({"op": "set", "x": 0, "y": 0, "z": 0, "block": "stone", "bogus": 1}, 3)
    assert ei2.value.op_index == 3 and ei2.value.extra.get("field") == "bogus"

    with pytest.raises(BatchError):
        validate_op({"op": "explode"}, 0)
    with pytest.raises(BatchError):
        validate_op(["not", "a", "dict"], 5)


def test_batch_rollback_on_late_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    sess = Session(grid=VoxelGrid.new((8, 8, 8)), path=Path("s.mcstructure"), auto_save=True)
    ops = [{"op": "set", "x": i, "y": 0, "z": 0, "block": "minecraft:stone"} for i in range(8)]
    ops.append({"op": "set", "x": 0, "y": 0, "z": 0, "block": "minecraft:not_a_block"})
    with pytest.raises(BatchError) as ei:
        sess.apply_batch(ops)
    assert ei.value.op_index == 8
    assert all(v == -1 for v in sess.grid.primary)  # rolled back


def test_rotate_mirror_batch_ops(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    sess = Session(grid=VoxelGrid.new((4, 3, 5)))
    sess.grid.set(0, 0, 0, "minecraft:oak_stairs",
                  {"minecraft:corner": "none", "upside_down_bit": 0, "weirdo_direction": 0})
    res = sess.apply_batch([{"op": "rotate", "kind": "rot90"}] * 4)
    assert res["applied"] == 4
    assert sess.grid.size == (4, 3, 5)
    e = sess.grid.get_block(0, 0, 0)
    assert e.states["weirdo_direction"] == 0  # 4x rot90 = identity
    res2 = sess.apply_batch([{"op": "mirror", "kind": "mirror_x"},
                             {"op": "mirror", "kind": "mirror_x"}])
    assert res2["applied"] == 2
    assert sess.grid.get_block(0, 0, 0).states["weirdo_direction"] == 0


def test_mcp_malformed_jsonrpc_line():
    with pytest.raises(ValueError):
        parse_request_line("{not json")
    with pytest.raises(ValueError):
        parse_request_line(json.dumps(["not", "an", "object"]))
    with pytest.raises(ValueError):
        parse_request_line(json.dumps({"id": 1}))  # no method


def test_mcp_structured_errors_not_stringified_tracebacks(tmp_path: Path):
    # unknown method
    r = handle_request({"jsonrpc": "2.0", "id": 1, "method": "nope"})
    assert r["error"]["code"] == -32601
    # unknown tool
    r = handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                        "params": {"name": "forge_nope", "arguments": {}}})
    assert r["error"]["code"] == -32601
    # tool failure -> structured data payload with code+message
    with pytest.MonkeyPatch.context() as mp:
        mp.chdir(tmp_path)
        r = handle_request({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                            "params": {"name": "forge_inspect",
                                       "arguments": {"path": "missing.mcstructure"}}})
        assert r["error"]["code"] == -32000
        assert r["error"]["data"]["code"] in ("tool_error",)
        assert "missing.mcstructure" in r["error"]["message"]
        # path traversal via MCP is rejected
        r = handle_request({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                            "params": {"name": "forge_inspect",
                                       "arguments": {"path": "../../etc/passwd"}}})
        assert r["error"]["code"] == -32000


def test_non_utf8_and_garbage_nbt_structured_errors():
    with pytest.raises(mcstructure.StructureError):
        mcstructure.loads(b"\x0a\x00\x00\xff\xffgarbage")
    # invalid UTF-8 inside a string tag
    bad = b"\x0a\x00\x00" + b"\x08\x03\x00abc\xff\xfe"
    with pytest.raises((nbt.NbtError, mcstructure.StructureError)):
        mcstructure.loads(bad)


def test_cli_rotate_mirror_commands(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    r = runner.invoke(main, ["new", "medieval-house", "--width", "24", "--depth", "22",
                             "--stories", "3", "--seed", "7", "--json"])
    assert r.exit_code == 0
    r = runner.invoke(main, ["rotate", "--kind", "rot90", "--out", "rot.mcstructure", "--json"])
    assert r.exit_code == 0, r.output
    j = json.loads(r.output)
    assert j["data"]["in_size"] == [24, 29, 22]
    assert j["data"]["out_size"] == [22, 29, 24]
    # 4x rot90 via CLI returns to the original size
    cur = "rot.mcstructure"
    for _ in range(3):
        r = runner.invoke(main, ["rotate", cur, "--kind", "rot90", "--out", cur, "--json"])
        assert r.exit_code == 0, r.output
    g = mcstructure.load("rot.mcstructure")
    assert g.size == (24, 29, 22)
    r = runner.invoke(main, ["mirror", "rot.mcstructure", "--axis", "z", "--out", "mir.mcstructure", "--json"])
    assert r.exit_code == 0, r.output
