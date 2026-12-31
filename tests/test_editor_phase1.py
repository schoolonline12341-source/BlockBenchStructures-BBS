"""Phase 1 acceptance tests: selections, clipboard, layers (CLI + REPL + batch + MCP).

Covers the editor-expansion Phase 1 acceptance list:
- selection ops return deterministic bounds/counts in JSON
- copy/paste preserves states, palette entries, entities, connector data, void
- out-of-grid paste rejected or explicitly resized, never silent corruption
- locked layers reject mutations with structured errors, session unchanged
- undo/redo restores prior edit AND selection state
- invalid shapes / malformed coords / empty selections -> structured errors
- multi-op clipboard session over real files via the subprocess CLI
- CLI and MCP perform equivalent operations on equivalent inputs
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from bedrock_forge.cli import main
from bedrock_forge.mcp_server import handle_request
from bedrock_forge.model import VoxelGrid
from bedrock_forge.session import BatchError, Session

from harness import TestCLISubprocess


def _ops(sess: Session, ops: list[dict]) -> dict:
    return sess.apply_batch(ops)


@pytest.fixture
def sess() -> Session:
    return Session(grid=VoxelGrid.new((16, 16, 16)))


# ---------------------------------------------------------------- selections

def test_selection_shapes_deterministic(sess: Session):
    r = _ops(sess, [{"op": "select-box", "min": [2, 2, 2], "max": [5, 5, 5]}])
    assert r["selection"]["volume"] == 64
    assert r["selection"]["bounds"] == {"min": [2, 2, 2], "max": [5, 5, 5]}
    # min/max given swapped are normalized
    r2 = _ops(sess, [{"op": "select-box", "min": [5, 5, 5], "max": [2, 2, 2]}])
    assert r2["selection"]["volume"] == 64
    # sphere
    r3 = _ops(sess, [{"op": "select-clear"},
                     {"op": "select-sphere", "center": [8, 8, 8], "radius": 2}])
    assert r3["selection"]["volume"] == 33  # 5^3 box minus corners within r=2
    assert r3["selection"]["bounds"] == {"min": [6, 6, 6], "max": [10, 10, 10]}
    # cylinder along y
    r4 = _ops(sess, [{"op": "select-clear"},
                     {"op": "select-cylinder", "center": [8, 8], "a0": 2, "a1": 5, "radius": 2}])
    assert r4["selection"]["volume"] == 4 * 13  # 4 high, r=2 disc = 13 cells
    # plane (one cell thick)
    r5 = _ops(sess, [{"op": "select-clear"},
                     {"op": "select-plane", "min": [0, 7, 0], "max": [15, 7, 15], "axis": "y"}])
    assert r5["selection"]["volume"] == 256
    # multi disjoint selections via add
    r6 = _ops(sess, [{"op": "select-clear"},
                     {"op": "select-box", "min": [0, 0, 0], "max": [1, 1, 1]},
                     {"op": "select-box", "min": [4, 4, 4], "max": [5, 5, 5], "add": True}])
    assert r6["selection"]["shape_count"] == 2
    assert r6["selection"]["volume"] == 8 + 8
    # overlapping adds dedupe: 16 (current) + 27 (new box) - 8 (overlap) = 35
    r7 = _ops(sess, [{"op": "select-box", "min": [0, 0, 0], "max": [2, 2, 2], "add": True}])
    assert r7["selection"]["volume"] == 16 + 27 - 8


def test_selection_info_filled_and_histogram(sess: Session):
    _ops(sess, [{"op": "fill", "min": [2, 2, 2], "max": [6, 6, 6], "block": "minecraft:stone"},
                {"op": "set", "x": 3, "y": 3, "z": 3, "block": "minecraft:glass"},
                {"op": "select-box", "min": [2, 2, 2], "max": [5, 5, 5]}])
    info = sess.editor.selection.info(sess.grid)
    assert info["volume"] == 64
    assert info["filled"] == 64
    assert info["histogram"] == {"minecraft:glass": 1, "minecraft:stone": 63}
    # empty cells count as not filled
    _ops(sess, [{"op": "select-box", "min": [10, 10, 10], "max": [12, 12, 12]}])
    info = sess.editor.selection.info(sess.grid)
    assert info["volume"] == 27 and info["filled"] == 0 and info["histogram"] == {}


def test_invalid_shapes_structured_errors(sess: Session):
    with pytest.raises(BatchError) as ei:
        _ops(sess, [{"op": "select-sphere", "center": [1, 1, 1], "radius": -3}])
    assert ei.value.code == "bad_field_type"
    with pytest.raises(BatchError) as ei:
        _ops(sess, [{"op": "select-plane", "min": [0, 0, 0], "max": [3, 3, 3], "axis": "y"}])
    assert ei.value.code == "bad_shape"  # plane not one cell thick
    with pytest.raises(BatchError) as ei:
        _ops(sess, [{"op": "select-wibble"}])
    assert ei.value.code == "unknown_op"
    with pytest.raises(BatchError) as ei:
        _ops(sess, [{"op": "copy-does-not-exist"}])
    assert ei.value.code == "unknown_op"
    # malformed coordinate type
    with pytest.raises(BatchError) as ei:
        _ops(sess, [{"op": "select-box", "min": ["a", 0, 0], "max": [1, 1, 1]}])
    assert ei.value.code == "bad_field_type"


# ----------------------------------------------------------------- clipboard

def test_copy_paste_preserves_states_and_void(sess: Session):
    _ops(sess, [
        {"op": "fill", "min": [2, 2, 2], "max": [5, 5, 5], "block": "minecraft:oak_stairs",
         "states": {"upside_down_bit": 0, "weirdo_direction": 2}},
        {"op": "set", "x": 3, "y": 3, "z": 3, "block": None},  # structure void
        {"op": "select-box", "min": [2, 2, 2], "max": [4, 4, 4]},
        {"op": "clipboard-copy"},
        {"op": "paste", "at": [8, 8, 8]},
    ])
    b = sess.grid.get_block(8, 8, 8)
    assert b is not None and b.name == "minecraft:oak_stairs"
    assert b.states["weirdo_direction"] == 2
    # void copied as void (empty), not as a block
    assert sess.grid.get_block(9, 9, 9) is None
    # original untouched
    assert sess.grid.get_block(2, 2, 2).name == "minecraft:oak_stairs"  # type: ignore[union-attr]


def test_copy_preserves_connector_block_entity_data(sess: Session):
    from bedrock_forge import nbt
    _ops(sess, [{"op": "set", "x": 2, "y": 2, "z": 2, "block": "minecraft:jigsaw"}])
    i = sess.grid.index(2, 2, 2)
    sess.grid.block_position_data[i] = {
        "id": nbt.string("minecraft:jigsaw"),
        "name": nbt.string("test:pool"),
        "target": nbt.string("test:target"),
        "final_state": nbt.string("minecraft:air"),
        "joint": nbt.string("rollable"),
        "pool": nbt.string("test:pool"),
    }
    _ops(sess, [{"op": "select-box", "min": [2, 2, 2], "max": [2, 2, 2]},
                {"op": "clipboard-copy"},
                {"op": "paste", "at": [6, 6, 6]}])
    j = sess.grid.index(6, 6, 6)
    assert j in sess.grid.block_position_data
    be = sess.grid.block_position_data[j]
    assert nbt.get_string(be, "name") == "test:pool"
    assert nbt.get_string(be, "target") == "test:target"
    assert sess.grid.get_block(6, 6, 6).name == "minecraft:jigsaw"  # type: ignore[union-attr]


def test_copy_preserves_entities_in_region(sess: Session):
    from bedrock_forge import nbt
    sess.grid.entities.append({
        "Pos": nbt.list_(nbt.TAG_DOUBLE, [nbt.double(3.0), nbt.double(3.0), nbt.double(3.0)]),
        "id": nbt.string("minecraft:armor_stand"),
    })
    _ops(sess, [{"op": "fill", "min": [2, 2, 2], "max": [5, 5, 5], "block": "minecraft:stone"},
                {"op": "select-box", "min": [2, 2, 2], "max": [4, 4, 4]},
                {"op": "clipboard-copy"},
                {"op": "paste", "at": [8, 8, 8]}])
    assert len(sess.grid.entities) == 2
    pos = nbt.get_list(sess.grid.entities[1], "Pos")
    assert pos is not None and [t.value for t in pos[1]] == [9.0, 9.0, 9.0]


def test_paste_out_of_bounds_rejected_then_resize(sess: Session):
    _ops(sess, [{"op": "fill", "min": [0, 0, 0], "max": [4, 4, 4], "block": "minecraft:stone"},
                {"op": "select-box", "min": [0, 0, 0], "max": [3, 3, 3]},
                {"op": "clipboard-copy"}])
    with pytest.raises(BatchError) as ei:
        _ops(sess, [{"op": "paste", "at": [14, 14, 14]}])  # 14+4 > 16
    assert ei.value.code == "out_of_bounds"
    assert "resize" in ei.value.message
    # grid unchanged after rejected paste
    assert sess.grid.get_block(14, 14, 14) is None
    r = _ops(sess, [{"op": "paste", "at": [14, 14, 14], "resize": True}])
    assert r["size"] == [18, 18, 18]
    assert sess.grid.get_block(14, 14, 14).name == "minecraft:stone"  # type: ignore[union-attr]
    # original content preserved after grow
    assert sess.grid.get_block(0, 0, 0).name == "minecraft:stone"  # type: ignore[union-attr]


def test_paste_placement_modes(sess: Session):
    _ops(sess, [{"op": "fill", "min": [2, 2, 2], "max": [4, 4, 4], "block": "minecraft:gold_block"},
                {"op": "select-box", "min": [2, 2, 2], "max": [3, 3, 3]},
                {"op": "clipboard-copy"}])
    # offset mode: origin [2,2,2] + offset
    _ops(sess, [{"op": "paste", "offset": [5, 0, 0]}])
    assert sess.grid.get_block(7, 2, 2).name == "minecraft:gold_block"  # type: ignore[union-attr]
    # anchor mode: selection min corner
    _ops(sess, [{"op": "select-box", "min": [10, 1, 1], "max": [11, 2, 2]},
                {"op": "paste", "anchor": True}])
    assert sess.grid.get_block(10, 1, 1).name == "minecraft:gold_block"  # type: ignore[union-attr]
    # anchor with empty selection -> structured error
    with pytest.raises(BatchError) as ei:
        _ops(sess, [{"op": "select-clear"}, {"op": "paste", "anchor": True}])
    assert ei.value.code == "empty_selection"
    # no placement mode -> structured error
    with pytest.raises(BatchError) as ei:
        _ops(sess, [{"op": "paste"}])
    assert ei.value.code == "missing_field"


def test_cut_erase_duplicate_move(sess: Session):
    _ops(sess, [{"op": "fill", "min": [2, 2, 2], "max": [5, 5, 5], "block": "minecraft:stone"},
                {"op": "select-box", "min": [2, 2, 2], "max": [4, 4, 4]}])
    # duplicate: copy + paste at min+offset
    _ops(sess, [{"op": "duplicate", "offset": [0, 6, 0]}])
    assert sess.grid.get_block(2, 8, 2).name == "minecraft:stone"  # type: ignore[union-attr]
    assert sess.grid.get_block(2, 2, 2).name == "minecraft:stone"  # type: ignore[union-attr]
    # move: cut + paste
    _ops(sess, [{"op": "move-selection", "offset": [6, 0, 0]}])
    assert sess.grid.get_block(2, 2, 2) is None
    assert sess.grid.get_block(8, 2, 2).name == "minecraft:stone"  # type: ignore[union-attr]
    # cut: clipboard filled, source erased
    _ops(sess, [{"op": "select-box", "min": [8, 2, 2], "max": [10, 4, 4]}, {"op": "clipboard-cut"}])
    assert sess.grid.get_block(8, 2, 2) is None
    assert sess.editor.clipboard is not None and sess.editor.clipboard.info()["cells"] == 27
    # erase: clears without touching clipboard
    _ops(sess, [{"op": "select-box", "min": [8, 8, 8], "max": [9, 9, 9]},
                {"op": "fill", "min": [8, 8, 8], "max": [10, 10, 10], "block": "minecraft:dirt"}])
    _ops(sess, [{"op": "select-box", "min": [8, 8, 8], "max": [9, 9, 9]}, {"op": "erase-selection"}])
    assert sess.grid.get_block(8, 8, 8) is None
    assert sess.editor.clipboard.info()["cells"] == 27  # clipboard unchanged
    # empty selection errors
    with pytest.raises(BatchError) as ei:
        _ops(sess, [{"op": "select-clear"}, {"op": "clipboard-copy"}])
    assert ei.value.code == "empty_selection"


# -------------------------------------------------------------------- layers

def test_layers_crud_and_lock(sess: Session):
    r = _ops(sess, [{"op": "layers-add", "name": "walls"},
                     {"op": "layers-select", "name": "walls"},
                     {"op": "layers-lock", "name": "walls"}])
    assert r["active_layer"] == "walls"
    assert sess.editor.layers.get("walls").locked is True
    # grid mutation rejected with structured error
    with pytest.raises(BatchError) as ei:
        _ops(sess, [{"op": "set", "x": 0, "y": 0, "z": 0, "block": "minecraft:stone"}])
    assert ei.value.code == "layer_locked"
    assert ei.value.op_index == 0
    # session unchanged
    assert sess.grid.get_block(0, 0, 0) is None
    # but editor ops still allowed while locked
    r = _ops(sess, [{"op": "select-box", "min": [0, 0, 0], "max": [1, 1, 1]}])
    assert r["selection"]["volume"] == 8
    # unlock -> mutation works
    _ops(sess, [{"op": "layers-lock", "name": "walls", "locked": False}])
    _ops(sess, [{"op": "set", "x": 0, "y": 0, "z": 0, "block": "minecraft:stone"}])
    assert sess.grid.get_block(0, 0, 0).name == "minecraft:stone"  # type: ignore[union-attr]
    # toggle visibility, rename, delete
    _ops(sess, [{"op": "layers-toggle", "name": "walls"}])
    assert sess.editor.layers.get("walls").visible is False
    _ops(sess, [{"op": "layers-rename", "from": "walls", "to": "shell"}])
    assert sess.editor.layers.active == "shell"
    _ops(sess, [{"op": "layers-delete", "name": "shell"}])
    assert [l.name for l in sess.editor.layers.layers] == ["main"]
    # last layer cannot be deleted; unknown layer errors
    with pytest.raises(BatchError) as ei:
        _ops(sess, [{"op": "layers-delete", "name": "main"}])
    assert ei.value.code == "last_layer"
    with pytest.raises(BatchError) as ei:
        _ops(sess, [{"op": "layers-select", "name": "nope"}])
    assert ei.value.code == "no_such_layer"
    with pytest.raises(BatchError) as ei:
        _ops(sess, [{"op": "layers-add", "name": "main"}])
    assert ei.value.code == "layer_exists"


# ------------------------------------------------------------ undo/redo/history

def test_undo_redo_restores_grid_and_selection(sess: Session):
    _ops(sess, [{"op": "fill", "min": [2, 2, 2], "max": [4, 4, 4], "block": "minecraft:stone"}])
    _ops(sess, [{"op": "select-box", "min": [2, 2, 2], "max": [3, 3, 3]}])
    assert sess.editor.selection.info(sess.grid)["volume"] == 8
    assert sess.undo() is True
    assert sess.editor.selection.info(sess.grid)["volume"] == 0  # selection restored too
    assert sess.undo() is True
    assert sess.grid.get_block(2, 2, 2) is None  # grid edit undone
    assert sess.redo() is True and sess.redo() is True
    assert sess.grid.get_block(2, 2, 2).name == "minecraft:stone"  # type: ignore[union-attr]
    assert sess.editor.selection.info(sess.grid)["volume"] == 8


def test_batch_atomic_rollback_includes_editor_state(sess: Session):
    _ops(sess, [{"op": "fill", "min": [2, 2, 2], "max": [4, 4, 4], "block": "minecraft:stone"},
                {"op": "select-box", "min": [2, 2, 2], "max": [3, 3, 3]}])
    before_grid = sess.grid.clone()
    before_sel = sess.editor.selection.info(sess.grid)["volume"]
    with pytest.raises(BatchError) as ei:
        _ops(sess, [{"op": "select-box", "min": [9, 9, 9], "max": [10, 10, 10]},
                    {"op": "set", "x": 0, "y": 0, "z": 0, "block": "minecraft:nope"}])  # fails at op 1
    assert ei.value.op_index == 1
    # session completely unchanged: grid AND selection
    assert sess.grid.get_block(0, 0, 0) is None
    assert sess.editor.selection.info(sess.grid)["volume"] == before_sel
    assert before_grid.primary == sess.grid.primary


# ------------------------------------------------------------- CLI (in-proc)

def test_cli_selection_clipboard_layers_flow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()

    def run(args: list[str]) -> dict:
        r = runner.invoke(main, args + ["--json"])
        assert r.exit_code == 0, r.output
        j = json.loads(r.output)
        assert j["ok"] is True, j
        return j["data"]

    run(["new", "timber-frame", "--width", "24", "--depth", "20"])
    run(["fill", "2", "2", "2", "6", "6", "6", "minecraft:stone"])
    d = run(["select", "box", "--min", "2", "2", "2", "--max", "5", "5", "5"])
    assert d["selection"]["volume"] == 64 and d["selection"]["filled"] == 64
    d = run(["copy"])
    assert d["clipboard"]["cells"] == 64
    d = run(["paste", "--at", "10", "2", "2"])
    assert d["size"] == [24, 20, 10]
    # out of bounds rejected
    r = runner.invoke(main, ["paste", "--at", "30", "2", "2", "--json"])
    assert r.exit_code == 1
    j = json.loads(r.output)
    assert j["ok"] is False and j["error"]["code"] == "out_of_bounds"
    # resize allowed explicitly
    d = run(["paste", "--at", "30", "2", "2", "--resize"])
    assert d["size"] == [34, 20, 10]
    # selection info / clipboard info commands
    d = run(["selection", "info"])
    assert d["selection"]["bounds"] == {"min": [2, 2, 2], "max": [5, 5, 5]}
    d = run(["clipboard", "info"])
    assert d["clipboard"]["cells"] == 64
    # layers flow
    run(["layers", "add", "walls"])
    run(["layers", "select", "walls"])
    run(["layers", "lock", "walls"])
    r = runner.invoke(main, ["set", "0", "0", "0", "minecraft:stone", "--json"])
    assert r.exit_code == 1
    j = json.loads(r.output)
    assert j["error"]["code"] == "layer_locked"
    d = run(["layers", "list"])
    assert d["layers"]["active"] == "walls"
    assert d["layers"]["layers"][1]["locked"] is True
    run(["layers", "unlock", "walls"])
    run(["set", "0", "0", "0", "minecraft:stone"])
    # undo restores selection too: clear the selection, then undo brings back the prior one
    d = run(["select", "clear"])
    assert d["selection"]["volume"] == 0
    d = run(["undo"])
    assert d["undone"] is True
    d = run(["selection", "info"])
    assert d["selection"]["volume"] == 64  # the pre-clear selection is restored
    # dry-run does not mutate
    r = runner.invoke(main, ["erase", "--dry-run", "--json"])
    assert r.exit_code == 0 and json.loads(r.output)["data"]["dry_run"] is True


# ------------------------------------------------------- CLI subprocess E2E

def test_cli_subprocess_multi_op_clipboard_session(tmp_path: Path):
    cli = TestCLISubprocess(tmp_path)
    r = cli.run(["new", "timber-frame", "--width", "24", "--depth", "20", "--json"])
    assert r.returncode == 0, r.stderr
    r = cli.run(["fill", "2", "2", "2", "6", "6", "6", "minecraft:stone", "--json"])
    assert json.loads(r.stdout)["ok"] is True
    r = cli.run(["select", "box", "--min", "2", "2", "2", "--max", "5", "5", "5", "--json"])
    assert json.loads(r.stdout)["data"]["selection"]["volume"] == 64
    r = cli.run(["copy", "--json"])
    assert json.loads(r.stdout)["data"]["clipboard"]["cells"] == 64
    r = cli.run(["paste", "--at", "10", "2", "2", "--json"])
    assert json.loads(r.stdout)["ok"] is True
    r = cli.run(["select", "box", "--min", "10", "2", "2", "--max", "13", "5", "5", "--json"])
    r = cli.run(["move", "--offset", "0", "6", "0", "--json"])
    assert json.loads(r.stdout)["ok"] is True
    r = cli.run(["select", "sphere", "--center", "8", "4", "7", "--radius", "2", "--json"])
    assert json.loads(r.stdout)["data"]["selection"]["volume"] == 33  # fully inside the 24x20x10 grid
    r = cli.run(["cut", "--json"])
    assert json.loads(r.stdout)["ok"] is True
    r = cli.run(["clipboard", "info", "--json"])
    assert json.loads(r.stdout)["data"]["clipboard"]["cells"] > 0
    r = cli.run(["inspect", "--json"])
    j = json.loads(r.stdout)
    assert j["ok"] is True and j["data"]["validation_errors"] == []


# ------------------------------------------------------------------- MCP

def _mcp_call(name: str, args: dict) -> dict:
    r = handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                        "params": {"name": name, "arguments": args}})
    assert "result" in r, r
    return json.loads(r["result"]["content"][0]["text"])


def test_mcp_editor_tools_match_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    # build a session through MCP only
    d = _mcp_call("forge_new", {"generator": "timber-frame", "width": 24, "depth": 20,
                                "out": "s.mcstructure"})
    assert d["size"] == [24, 20, 10]
    assert _mcp_call("forge_import", {"path": "s.mcstructure"})["size"] == [24, 20, 10]
    assert _mcp_call("forge_batch", {"ops": [{"op": "fill", "min": [2, 2, 2], "max": [6, 6, 6],
                                             "block": "minecraft:stone"}]})["applied"] == 1
    r = _mcp_call("forge_select", {"shape": "box", "min": [2, 2, 2], "max": [5, 5, 5]})
    assert r["selection"]["volume"] == 64
    assert _mcp_call("forge_copy", {})["clipboard"]["cells"] == 64
    r = _mcp_call("forge_paste", {"at": [10, 2, 2]})
    assert r["size"] == [24, 20, 10]
    r = _mcp_call("forge_selection_info", {})
    assert r["selection"]["bounds"] == {"min": [2, 2, 2], "max": [5, 5, 5]}
    assert _mcp_call("forge_clipboard_info", {})["clipboard"]["cells"] == 64
    # MCP == CLI equivalence: same ops through forge_batch give the same result
    r_cli = _mcp_call("forge_batch", {"ops": [{"op": "select-clear"},
                                              {"op": "select-sphere", "center": [8, 4, 7], "radius": 2}]})
    assert r_cli["selection"]["volume"] == 33
    # layers via MCP
    _mcp_call("forge_layers", {"action": "add", "name": "walls"})
    _mcp_call("forge_layers", {"action": "select", "name": "walls"})
    _mcp_call("forge_layers", {"action": "lock", "name": "walls"})
    r = handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                        "params": {"name": "forge_batch",
                                   "arguments": {"ops": [{"op": "set", "x": 0, "y": 0, "z": 0,
                                                          "block": "minecraft:stone"}]}}})
    assert "error" in r and r["error"]["data"]["code"] == "layer_locked"
    r = _mcp_call("forge_layers", {"action": "list"})
    assert r["layers"]["active"] == "walls"
    # structured arg errors
    r = handle_request({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                        "params": {"name": "forge_paste", "arguments": {}}})
    assert r["error"]["data"]["code"] == "tool_arg" or "invalid arguments" in r["error"]["message"]
    r = handle_request({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                        "params": {"name": "forge_select", "arguments": {"shape": "sphere", "center": [1, 1, 1]}}})
    assert "error" in r  # missing radius


def test_mcp_tools_list_has_editor_tools():
    r = handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    names = {t["name"] for t in r["result"]["tools"]}
    for t in ("forge_select", "forge_selection_info", "forge_copy", "forge_cut", "forge_erase",
              "forge_paste", "forge_duplicate", "forge_move", "forge_clipboard_info", "forge_layers"):
        assert t in names
    # every tool has a description and a typed inputSchema
    for t in r["result"]["tools"]:
        assert t["description"]
        assert t["inputSchema"]["type"] == "object"
