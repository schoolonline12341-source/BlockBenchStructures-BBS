"""CLI --json contract, REPL undo/redo, atomic batch, and MCP tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from bedrock_forge.cli import main
from bedrock_forge.mcp_server import handle_request, tools_list_hash
from bedrock_forge.model import VoxelGrid
from bedrock_forge.session import BatchError, Session


def test_cli_json_workflow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()

    r_ver = runner.invoke(main, ["version", "--json"])
    assert r_ver.exit_code == 0
    j_ver = json.loads(r_ver.output)
    assert j_ver["ok"] is True
    assert j_ver["data"]["bedrock_version"] == "1.26.70"

    r_new = runner.invoke(
        main,
        ["new", "medieval-house", "--width", "28", "--depth", "24", "--stories", "3", "--seed", "42", "--json"],
    )
    assert r_new.exit_code == 0, r_new.output
    j_new = json.loads(r_new.output)
    assert j_new["ok"] is True
    assert j_new["data"]["distinct_blocks"] >= 25

    r_exp = runner.invoke(main, ["export", "house.mcstructure", "--format-version", "2", "--json"])
    assert r_exp.exit_code == 0
    assert (tmp_path / "house.mcstructure").exists()

    r_ins = runner.invoke(main, ["inspect", "house.mcstructure", "--json"])
    assert r_ins.exit_code == 0
    j_ins = json.loads(r_ins.output)
    assert j_ins["data"]["floating_clusters"] == 0
    assert j_ins["data"]["validation_errors"] == []

    r_lay = runner.invoke(main, ["inspect", "house.mcstructure", "--layer", "1", "--json"])
    assert r_lay.exit_code == 0
    assert json.loads(r_lay.output)["data"]["layer"] == 1

    r_ren = runner.invoke(main, ["render", "house.mcstructure", "--out", "house.png", "--json"])
    assert r_ren.exit_code == 0
    assert (tmp_path / "house.png").exists()


def test_validate_block_structured_errors():
    runner = CliRunner()
    r_ok = runner.invoke(main, ["validate-block", "minecraft:oak_log", "--state", "pillar_axis=y", "--json"])
    assert r_ok.exit_code == 0
    assert json.loads(r_ok.output)["ok"] is True

    r_bad = runner.invoke(main, ["validate-block", "minecraft:not_a_real_block", "--json"])
    assert r_bad.exit_code != 0
    j_bad = json.loads(r_bad.output)
    assert j_bad["ok"] is False
    assert j_bad["error"]["code"] == "unknown_block"


def test_session_undo_redo_and_atomic_batch_50_ops(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    target = Path("sess.mcstructure")
    sess = Session(grid=VoxelGrid.new((10, 10, 10)), path=target, auto_save=True)

    ops = [{"op": "set", "x": i % 10, "y": 0, "z": i // 10, "block": "minecraft:stone"} for i in range(55)]
    dry = sess.apply_batch(ops, dry_run=True)
    assert dry["applied"] == 55
    assert sess.grid.get(0, 0, 0) == -1  # dry-run did not mutate

    res = sess.apply_batch(ops, dry_run=False)
    assert res["applied"] == 55
    assert sess.grid.get(0, 0, 0) >= 0
    assert target.exists()

    assert sess.undo() is True
    assert sess.grid.get(0, 0, 0) == -1
    assert sess.redo() is True
    assert sess.grid.get(0, 0, 0) >= 0

    # Rollback on failure
    bad_ops = ops[:10] + [{"op": "set", "x": 999, "y": 0, "z": 0, "block": "minecraft:stone"}]
    with pytest.raises(BatchError):
        sess.apply_batch(bad_ops, dry_run=False)


def test_mcp_tools_list_and_hash():
    resp = handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    tools = resp["result"]["tools"]
    assert len(tools) == 31  # M3: 8-12 curated; M5: +connectors/score; Ph1: +10 editor; Ph2: +8 structural; Ph5: +explain
    names = {t["name"] for t in tools}
    assert names == {"forge_new", "forge_inspect", "forge_check", "forge_validate_block",
                     "forge_render", "forge_export", "forge_import", "forge_transform",
                     "forge_batch", "forge_session", "forge_connectors", "forge_score",
                     "forge_select", "forge_selection_info", "forge_copy", "forge_cut",
                     "forge_erase", "forge_paste", "forge_duplicate", "forge_move",
                     "forge_clipboard_info", "forge_layers",
                     "forge_align", "forge_distribute", "forge_transform_region", "forge_join",
                     "forge_crop", "forge_trim_air", "forge_pad", "forge_offset",
                     "forge_explain"}
    # every tool description states its side effect (read vs write)
    for t in tools:
        assert t["description"].startswith(("Read", "Write")), t["name"]
        assert len(t["description"]) < 200
    assert len(tools_list_hash()) == 64
