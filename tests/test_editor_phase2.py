"""Phase 2 acceptance tests: advanced structural operations.

- pivot rotate/mirror preserve semantic structure (directional states,
  block-entity coords, connectors remapped)
- align/distribute are deterministic and bounded
- crop/pad/offset/trim-air never silently discard NBT (extra fields, bpd,
  entities, world origin)
- join merges another .mcstructure safely (path traversal rejected)
- all ops work through one-shot CLI, batch JSON, and MCP identically
- structural checks report newly introduced floating clusters
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from bedrock_forge import mcstructure, nbt
from bedrock_forge.cli import main
from bedrock_forge.mcp_server import handle_request
from bedrock_forge.model import VoxelGrid
from bedrock_forge.session import BatchError, Session

from harness import TestCLISubprocess


def _ops(sess: Session, ops: list[dict]) -> dict:
    return sess.apply_batch(ops)


@pytest.fixture
def sess() -> Session:
    s = Session(grid=VoxelGrid.new((16, 16, 16)))
    _ops(s, [{"op": "fill", "min": [2, 2, 2], "max": [6, 6, 6], "block": "minecraft:oak_stairs",
              "states": {"weirdo_direction": 0, "upside_down_bit": 0}}])
    return s


# ------------------------------------------------------------ region transforms

def test_rotate_region_states_and_pivot(sess: Session):
    # 4x4x4 region of stairs facing weirdo_direction=0 (south). rot90 -> 3 (west?) per table;
    # what matters: the state is rotated by exactly one quarter turn, and volume is preserved.
    before = sess.editor.selection.info(sess.grid)
    r = _ops(sess, [{"op": "rotate-region", "kind": "rot90", "min": [2, 2, 2], "max": [5, 5, 5]}])
    assert r["size"] == [16, 16, 16]
    filled = sum(1 for i, v in enumerate(sess.grid.primary) if v != -1)
    assert filled == 64
    # every remaining stair has a rotated direction
    dirs = {sess.grid.palette[v].states.get("weirdo_direction")
            for v in sess.grid.primary if v != -1}
    assert dirs == {2}, dirs  # rot90 maps weirdo_direction 0 -> 2 in the state table
    # four quarter turns return to the original layout
    for k in ("rot90", "rot90", "rot90"):
        _ops(sess, [{"op": "rotate-region", "kind": k, "min": [2, 2, 2], "max": [5, 5, 5]}])
    dirs = {sess.grid.palette[v].states.get("weirdo_direction")
            for v in sess.grid.primary if v != -1}
    assert dirs == {0}


def test_rotate_region_preserves_connector_data(sess: Session):
    _ops(sess, [{"op": "set", "x": 3, "y": 3, "z": 3, "block": "minecraft:jigsaw"}])
    i = sess.grid.index(3, 3, 3)
    sess.grid.block_position_data[i] = {
        "id": nbt.string("minecraft:jigsaw"),
        "name": nbt.string("test:pool"),
        "facing": nbt.string("north"),
    }
    _ops(sess, [{"op": "rotate-region", "kind": "rot90", "min": [2, 2, 2], "max": [5, 5, 5]}])
    # find the jigsaw cell after rotation
    loc = [c for c in range(len(sess.grid.primary))
           if sess.grid.primary[c] >= 0 and sess.grid.palette[sess.grid.primary[c]].name == "minecraft:jigsaw"]
    assert len(loc) == 1
    be = sess.grid.block_position_data[loc[0]]
    # north rotated 90 -> east
    assert nbt.get_string(be, "facing") == "east"


def test_mirror_region(sess: Session):
    _ops(sess, [{"op": "set", "x": 2, "y": 2, "z": 2, "block": "minecraft:glass"},
                {"op": "set", "x": 5, "y": 5, "z": 5, "block": "minecraft:gold_block"}])
    _ops(sess, [{"op": "mirror-region", "axis": "x", "min": [2, 2, 2], "max": [5, 5, 5]}])
    # mirrored about the discrete region-center pivot (3,3,3): glass (2,2,2)->(4,2,2),
    # gold (5,5,5)->(1,5,5); mirror is an involution
    assert sess.grid.get_block(4, 2, 2).name == "minecraft:glass"       # type: ignore[union-attr]
    assert sess.grid.get_block(1, 5, 5).name == "minecraft:gold_block"  # type: ignore[union-attr]
    assert sess.grid.get_block(5, 2, 2) is None
    # mirroring the same region again is an involution: glass returns to (2,2,2)
    _ops(sess, [{"op": "mirror-region", "axis": "x", "min": [2, 2, 2], "max": [5, 5, 5]}])
    assert sess.grid.get_block(2, 2, 2).name == "minecraft:glass"  # type: ignore[union-attr]


def test_region_transform_out_of_bounds_needs_resize(sess: Session):
    # rotating about an explicit far pivot pushes the region outside the grid
    with pytest.raises(BatchError) as ei:
        _ops(sess, [{"op": "rotate-region", "kind": "rot90", "min": [2, 2, 2], "max": [5, 5, 5],
                     "pivot": [10, 10, 10]}])
    assert ei.value.code == "out_of_bounds"
    r = _ops(sess, [{"op": "rotate-region", "kind": "rot90", "min": [2, 2, 2], "max": [5, 5, 5],
                     "pivot": [10, 10, 10], "resize": True}])
    assert r["size"][0] > 16


# ------------------------------------------------------------- align/distribute

def test_align_and_distribute(sess: Session):
    _ops(sess, [{"op": "select-box", "min": [2, 2, 2], "max": [3, 3, 3]},
                {"op": "clipboard-copy"}])
    # align max edge of clipboard on x to 15 -> origin x = 15 - (4-1) = 12
    r = _ops(sess, [{"op": "align", "axis": "x", "edge": "max", "to": 15}])
    assert sess.grid.get_block(15, 2, 2).name == "minecraft:oak_stairs"  # type: ignore[union-attr]
    # distribute 3 copies on z from 0 to 14 -> z = 0, 7, 14
    _ops(sess, [{"op": "distribute", "axis": "z", "count": 3, "from": 0, "to": 14}])
    for z in (0, 7, 14):
        assert sess.grid.get_block(2, 2, z) is not None
    assert sess.grid.get_block(2, 2, 9) is None  # no copy landed at z=9
    # bounds on count
    with pytest.raises(BatchError) as ei:
        _ops(sess, [{"op": "distribute", "axis": "z", "count": 65, "from": 0, "to": 14}])
    assert ei.value.code == "bad_field_type"


def test_snap_normalizes_and_clamps(sess: Session):
    r = _ops(sess, [{"op": "snap", "min": [20, -5, 3], "max": [2, 9, 1]}])
    assert r["selection"]["bounds"] == {"min": [2, 0, 1], "max": [15, 9, 3]}


# ------------------------------------------------- crop/pad/offset/trim/join

def test_crop_pad_offset_preserve_nbt(sess: Session):
    sess.grid.extra_root["future_field"] = nbt.integer(12345)
    sess.grid.entities.append({"Pos": nbt.list_(nbt.TAG_DOUBLE, [nbt.double(3.0)] * 3),
                               "id": nbt.string("minecraft:armor_stand")})
    _ops(sess, [{"op": "set", "x": 3, "y": 3, "z": 3, "block": "minecraft:jigsaw"}])
    i = sess.grid.index(3, 3, 3)
    sess.grid.block_position_data[i] = {"id": nbt.string("minecraft:jigsaw"), "name": nbt.string("p")}
    sess.grid.structure_world_origin = (100, 64, -20)

    r = _ops(sess, [{"op": "pad", "margin": [2, 1, 3]}])
    assert r["size"] == [20, 18, 22]
    assert sess.grid.structure_world_origin == (98, 63, -23)
    assert nbt.get_int(sess.grid.extra_root, "future_field") == 12345
    assert len(sess.grid.entities) == 1
    # content shifted by +margin
    assert sess.grid.get_block(4, 3, 5).name == "minecraft:oak_stairs"  # type: ignore[union-attr]

    r = _ops(sess, [{"op": "offset", "delta": [1, 0, 0]}])
    assert sess.grid.get_block(5, 3, 5) is not None
    assert sess.grid.structure_world_origin == (99, 63, -23)

    r = _ops(sess, [{"op": "crop", "min": [4, 2, 4], "max": [8, 6, 8]}])
    assert r["size"] == [5, 5, 5]
    assert sess.grid.structure_world_origin == (99 + 4, 63 + 2, -23 + 4)
    assert nbt.get_int(sess.grid.extra_root, "future_field") == 12345
    # bpd survived the crop (the jigsaw at old 3,3,3 -> padded 5,4,6 -> offset 6,4,6 -> cropped 2,2,2)
    assert any(sess.grid.palette[sess.grid.primary[k]].name == "minecraft:jigsaw"
               for k in sess.grid.block_position_data)
    # entity Pos remapped
    pos = nbt.get_list(sess.grid.entities[0], "Pos")
    assert pos is not None and [round(t.value, 3) for t in pos[1]] == [2.0, 2.0, 2.0]  # (3,3,3) -> pad (5,4,6) -> offset (6,4,6) -> crop-min (4,2,4) = (2,2,2)


def test_trim_air(sess: Session):
    r = _ops(sess, [{"op": "trim-air"}])
    assert r["size"] == [4, 4, 4]  # fill was min-inclusive/max-exclusive: 2..5
    with pytest.raises(BatchError) as ei:
        _ops(Session(grid=VoxelGrid.new((4, 4, 4))), [{"op": "trim-air"}])
    assert ei.value.code == "nothing_to_crop"


def test_offset_rejects_without_resize(sess: Session):
    _ops(sess, [{"op": "fill", "min": [14, 2, 2], "max": [16, 4, 4], "block": "minecraft:stone"}])
    with pytest.raises(BatchError) as ei:
        _ops(sess, [{"op": "offset", "delta": [1, 0, 0]}])
    assert ei.value.code == "out_of_bounds"
    r = _ops(sess, [{"op": "offset", "delta": [1, 0, 0], "resize": True}])
    assert r["size"] == [17, 16, 16]


def test_join_merges_file_and_blocks_traversal(sess: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    g2 = VoxelGrid.new((4, 4, 4))
    g2.fill("minecraft:gold_block", region=((0, 0, 0), (4, 4, 4)))
    mcstructure.dump(g2, "part.mcstructure")
    r = _ops(sess, [{"op": "join", "path": "part.mcstructure", "at": [8, 8, 8]}])
    assert sess.grid.get_block(9, 9, 9).name == "minecraft:gold_block"  # type: ignore[union-attr]
    assert sess.grid.get_block(2, 2, 2).name == "minecraft:oak_stairs"  # type: ignore[union-attr]
    with pytest.raises(BatchError) as ei:
        _ops(sess, [{"op": "join", "path": "../escape.mcstructure", "at": [0, 0, 0]}])
    assert ei.value.code == "path_traversal"


# ------------------------------------------------- checks see new floaters

def test_structural_check_reports_new_floating(sess: Session):
    from bedrock_forge import checks
    before = checks.check_structure(sess.grid)["floating_clusters"]
    _ops(sess, [{"op": "fill", "min": [8, 10, 8], "max": [10, 12, 10], "block": "minecraft:stone"}])
    after = checks.check_structure(sess.grid)["floating_clusters"]
    assert after > before


# --------------------------------------------------------- CLI + MCP parity

def test_cli_phase2_flow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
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
    run(["select", "box", "--min", "2", "2", "2", "--max", "5", "5", "5"])
    run(["copy"])
    d = run(["align", "--axis", "x", "--edge", "max", "--to", "23"])
    assert d["size"] == [24, 20, 10]
    d = run(["distribute", "--axis", "z", "--count", "2", "--from", "0", "--to", "6"])
    assert d["applied"] == 1
    d = run(["snap", "--min", "30", "0", "0", "--max", "2", "5", "5"])
    assert d["selection"]["bounds"] == {"min": [2, 0, 0], "max": [23, 5, 5]}
    d = run(["rotate-region", "--kind", "rot90", "--min", "2", "2", "2", "--max", "5", "5", "5"])
    assert d["size"] == [24, 20, 10]
    d = run(["pad", "--margin", "2"])
    assert d["size"] == [28, 24, 14]
    d = run(["trim-air"])
    assert d["size"][0] <= 28
    d = run(["crop", "--min", "0", "0", "0", "--max", "7", "7", "7"])
    assert d["size"] == [8, 8, 8]
    d = run(["offset", "--delta", "1", "0", "0", "--resize"])
    assert d["size"] == [9, 8, 8]
    # join via CLI
    run(["new", "timber-frame", "--width", "8", "--depth", "8", "--out", "part.mcstructure"])
    d = run(["join", "part.mcstructure", "--at", "20", "0", "0", "--resize"])
    assert d["size"][0] >= 28
    r = runner.invoke(main, ["join", "../escape.mcstructure", "--at", "0", "0", "0", "--json"])
    assert r.exit_code == 1 and json.loads(r.output)["error"]["code"] == "path_traversal"


def _mcp_call(name: str, args: dict) -> dict:
    r = handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                        "params": {"name": name, "arguments": args}})
    assert "result" in r, r
    return json.loads(r["result"]["content"][0]["text"])


def test_mcp_phase2_parity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    _mcp_call("forge_new", {"generator": "timber-frame", "width": 24, "depth": 20, "out": "s.mcstructure"})
    _mcp_call("forge_import", {"path": "s.mcstructure"})
    _mcp_call("forge_batch", {"ops": [{"op": "fill", "min": [2, 2, 2], "max": [6, 6, 6],
                                      "block": "minecraft:stone"}]})
    r = _mcp_call("forge_transform_region", {"kind": "rot90", "min": [2, 2, 2], "max": [5, 5, 5]})
    assert r["size"] == [24, 20, 10]
    filled = None
    _mcp_call("forge_select", {"shape": "box", "min": [2, 2, 2], "max": [3, 3, 3]})
    _mcp_call("forge_copy", {})
    r = _mcp_call("forge_align", {"axis": "x", "edge": "max", "to": 23})
    assert r["size"] == [24, 20, 10]
    r = _mcp_call("forge_distribute", {"axis": "z", "count": 2, "from": 0, "to": 6})
    assert r["applied"] == 1
    r = _mcp_call("forge_pad", {"margin": 2})
    assert r["size"] == [28, 24, 14]
    r = _mcp_call("forge_offset", {"delta": [1, 0, 0], "resize": True})
    assert r["size"][0] == 29
    r = _mcp_call("forge_trim_air", {})
    assert r["size"][0] <= 29
    # join through MCP with a real file
    _mcp_call("forge_new", {"generator": "timber-frame", "width": 8, "depth": 8, "out": "part.mcstructure"})
    r = _mcp_call("forge_join", {"path": "part.mcstructure", "at": [40, 0, 0], "resize": True})
    assert r["size"][0] >= 48
    r = handle_request({"jsonrpc": "2.0", "id": 9, "method": "tools/call",
                        "params": {"name": "forge_join", "arguments": {"path": "../x.mcstructure", "at": [0, 0, 0]}}})
    assert r["error"]["data"]["code"] == "path_traversal"


def test_cli_subprocess_phase2(tmp_path: Path):
    cli = TestCLISubprocess(tmp_path)
    assert json.loads(cli.run(["new", "timber-frame", "--width", "24", "--depth", "20", "--json"]).stdout)["ok"]
    assert json.loads(cli.run(["fill", "2", "2", "2", "6", "6", "6", "minecraft:stone", "--json"]).stdout)["ok"]
    r = cli.run(["select", "box", "--min", "2", "2", "2", "--max", "5", "5", "5", "--json"])
    assert json.loads(r.stdout)["data"]["selection"]["volume"] == 64
    assert json.loads(cli.run(["copy", "--json"]).stdout)["data"]["clipboard"]["cells"] == 64
    r = cli.run(["rotate-region", "--kind", "rot180", "--min", "2", "2", "2", "--max", "5", "5", "5", "--json"])
    assert json.loads(r.stdout)["ok"] is True
    r = cli.run(["trim-air", "--json"])
    size = json.loads(r.stdout)["data"]["size"]
    assert size != [24, 20, 10] and all(v > 0 for v in size)  # cropped to content
    r = cli.run(["inspect", "--json"])
    assert json.loads(r.stdout)["data"]["validation_errors"] == []
