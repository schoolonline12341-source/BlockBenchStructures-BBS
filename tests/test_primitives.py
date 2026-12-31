"""P2.1 editing-grammar tests: every primitive op through the one executor
(Session.apply_batch), mask filtering, CLI wrappers, and invariants."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest
from click.testing import CliRunner

from bedrock_forge.cli import main
from bedrock_forge.model import VoxelGrid
from bedrock_forge.session import BatchError, Session


def _sess(size=(16, 16, 16)) -> Session:
    return Session(grid=VoxelGrid.new(size))


def _filled(g: VoxelGrid) -> int:
    return sum(1 for v in g.primary if v != -1)


def test_box_and_hollow_box():
    s = _sess()
    r = s.apply_batch([{"op": "box", "min": [0, 0, 0], "max": [4, 4, 4], "block": "minecraft:stone"}])
    assert r["applied"] == 1 and _filled(s.grid) == 64
    s2 = _sess()
    s2.apply_batch([{"op": "hollow-box", "min": [0, 0, 0], "max": [4, 4, 4], "block": "minecraft:stone"}])
    # shell of 4^3 = 64 - 2^3 interior = 56
    assert _filled(s2.grid) == 56


def test_line_plane_wall():
    s = _sess()
    s.apply_batch([{"op": "line", "p0": [0, 0, 0], "p1": [5, 0, 0], "block": "minecraft:stone"}])
    assert _filled(s.grid) == 6
    s.apply_batch([{"op": "plane", "min": [0, 0, 0], "max": [4, 4, 4], "axis": "y", "block": "minecraft:glass"}])
    assert s.grid.get_block(2, 0, 2).name == "minecraft:glass"
    s2 = _sess()
    s2.apply_batch([{"op": "wall", "p0": [0, 0, 0], "p1": [3, 0, 0], "height": 3, "block": "minecraft:bricks"}])
    assert _filled(s2.grid) == 4 * 3


def test_cylinder_sphere_volume_bounds():
    s = _sess((32, 16, 32))
    s.apply_batch([{"op": "cylinder", "center": [16, 16], "y0": 0, "y1": 4, "radius": 5,
                    "block": "minecraft:stone"}])
    filled = _filled(s.grid)
    expect = math.ceil(math.pi * 25) * 4
    assert abs(filled - expect) <= 2 * 4  # rasterization tolerance
    s2 = _sess((16, 16, 16))
    s2.apply_batch([{"op": "sphere", "center": [8, 8, 8], "radius": 4, "block": "minecraft:glass"}])
    filled = _filled(s2.grid)
    vol = 4 / 3 * math.pi * 64
    assert filled < vol * 1.2 and filled > vol * 0.8
    # hollow sphere has fewer cells than solid
    s3 = _sess((16, 16, 16))
    s3.apply_batch([{"op": "sphere", "center": [8, 8, 8], "radius": 4, "hollow": True,
                    "block": "minecraft:glass"}])
    assert _filled(s3.grid) < filled


def test_stairs_slab_rotated_box_extrude():
    s = _sess()
    s.apply_batch([{"op": "stairs", "min": [0, 0, 0], "max": [4, 4, 1], "block": "minecraft:oak_stairs",
                    "facing": 0}])
    # ascending along x: heights 1,2,3,4 -> 10 cells
    assert _filled(s.grid) == 10
    s2 = _sess()
    s2.apply_batch([{"op": "slab", "min": [0, 0, 0], "max": [4, 4, 4], "block": "minecraft:stone_slab"}])
    assert _filled(s2.grid) == 16
    s2.apply_batch([{"op": "slab", "min": [0, 4, 0], "max": [4, 8, 4], "block": "minecraft:stone_slab", "upper": True}])
    assert s2.grid.get_block(0, 7, 0).states.get("minecraft:vertical_half") == "top"
    s3 = _sess()
    s3.apply_batch([{"op": "rotated-box", "center": [8, 8, 8], "size": [4, 2, 6], "quarter_turns": 1,
                    "block": "minecraft:stone"}])
    assert _filled(s3.grid) == 4 * 2 * 6
    s4 = _sess()
    profile = [[x, z] for x in range(3) for z in range(2)]
    s4.apply_batch([{"op": "extrude", "profile": profile, "y0": 0, "y1": 3, "block": "minecraft:stone"}])
    assert _filled(s4.grid) == 6 * 3


def test_copy_array_noise_clear():
    s = _sess((32, 8, 8))
    s.apply_batch([{"op": "box", "min": [0, 0, 0], "max": [2, 2, 2], "block": "minecraft:gold_block"}])
    s.apply_batch([{"op": "copy", "src_min": [0, 0, 0], "src_max": [2, 2, 2], "dst_min": [4, 0, 0]}])
    assert s.grid.get_block(4, 0, 0).name == "minecraft:gold_block"
    s.apply_batch([{"op": "array", "src_min": [0, 0, 0], "src_max": [2, 2, 2],
                    "offset": [4, 0, 0], "count": 3}])
    assert s.grid.get_block(8, 1, 1).name == "minecraft:gold_block"
    s2 = _sess()
    r = s2.apply_batch([{"op": "noise", "min": [0, 0, 0], "max": [8, 2, 8], "block": "minecraft:dirt",
                        "seed": 7, "threshold": 0.5}])
    assert _filled(s2.grid) > 0
    # deterministic: same seed -> same result
    s3 = _sess()
    s3.apply_batch([{"op": "noise", "min": [0, 0, 0], "max": [8, 2, 8], "block": "minecraft:dirt",
                     "seed": 7, "threshold": 0.5}])
    assert s2.grid.primary == s3.grid.primary
    s2.apply_batch([{"op": "clear", "min": [0, 0, 0], "max": [16, 16, 16]}])
    assert _filled(s2.grid) == 0


def test_set_batch_and_validation_rollback():
    s = _sess((8, 8, 8))
    ops = [{"op": "set-batch", "cells": [[0, 0, 0, "minecraft:stone"],
                                         [1, 0, 0, "minecraft:gold_block"]]},
           {"op": "set", "x": 2, "y": 0, "z": 0, "block": "minecraft:not_a_block"}]
    with pytest.raises(BatchError) as ei:
        s.apply_batch(ops)
    assert ei.value.code == "unknown_block" and ei.value.op_index == 1
    assert _filled(s.grid) == 0  # rolled back


def test_mask_filtering():
    s = _sess((16, 8, 16))
    s.apply_batch([{"op": "box", "min": [0, 0, 0], "max": [8, 4, 8], "block": "minecraft:stone"}])
    before = _filled(s.grid)
    # mask: only cells with x >= 4 get replaced
    s.apply_batch([{"op": "replace", "min": [0, 0, 0], "max": [8, 4, 8],
                    "old": "minecraft:stone", "new": "minecraft:gold_block",
                    "mask": {"region": {"min": [4, 0, 0], "max": [8, 4, 8]}}}])
    assert s.grid.get_block(0, 0, 0).name == "minecraft:stone"
    assert s.grid.get_block(5, 0, 0).name == "minecraft:gold_block"
    # height mask on fill
    s2 = _sess((8, 8, 8))
    s2.apply_batch([{"op": "fill", "min": [0, 0, 0], "max": [8, 8, 8], "block": "minecraft:glass",
                     "mask": {"height": [0, 1]}}])
    assert _filled(s2.grid) == 8 * 2 * 8
    # noise mask is deterministic
    s3 = _sess((8, 2, 8))
    s3.apply_batch([{"op": "box", "min": [0, 0, 0], "max": [8, 2, 8], "block": "minecraft:stone",
                     "mask": {"noise": {"seed": 3, "threshold": 0.5}}}])
    n = _filled(s3.grid)
    s4 = _sess((8, 2, 8))
    s4.apply_batch([{"op": "box", "min": [0, 0, 0], "max": [8, 2, 8], "block": "minecraft:stone",
                     "mask": {"noise": {"seed": 3, "threshold": 0.5}}}])
    assert n == _filled(s4.grid) and 0 < n < 8 * 2 * 8


def test_schema_rejects_unknown_fields_and_ops():
    from bedrock_forge.session import validate_op
    with pytest.raises(BatchError):
        validate_op({"op": "box", "min": [0, 0, 0], "max": [1, 1, 1], "block": "minecraft:stone", "bogus": 1}, 0)
    with pytest.raises(BatchError):
        validate_op({"op": "teleport", "x": 0}, 0)
    with pytest.raises(BatchError):
        validate_op({"op": "box", "min": [0, 0], "max": [1, 1, 1], "block": "minecraft:stone"}, 0)


def test_cli_primitive_commands(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    assert runner.invoke(main, ["new", "medieval-house", "--width", "24", "--depth", "22",
                                "--stories", "3", "--seed", "2", "--json"]).exit_code == 0
    r = runner.invoke(main, ["box", "--min", "0", "0", "0", "--max", "4", "1", "4",
                             "minecraft:stone", "--json"])
    assert r.exit_code == 0, r.output
    assert json.loads(r.output)["data"]["applied"] == 1
    r = runner.invoke(main, ["sphere", "--center", "8", "8", "8", "--radius", "3",
                             "minecraft:glass", "--json"])
    assert r.exit_code == 0
    r = runner.invoke(main, ["stats", "--json"])
    d = json.loads(r.output)["data"]
    assert d["filled"] > 0 and d["bounds"] and d["histogram"]
    r = runner.invoke(main, ["palette", "--json"])
    assert len(json.loads(r.output)["data"]["palette"]) >= 40
    r = runner.invoke(main, ["history", "--json"])
    assert json.loads(r.output)["data"]["undo_depth"] >= 1
    r = runner.invoke(main, ["snapshot", "--json"])
    assert r.exit_code == 0
    r = runner.invoke(main, ["box", "--min", "0", "0", "0", "--max", "2", "1", "2",
                             "minecraft:stone", "--dry-run", "--json"])
    assert json.loads(r.output)["data"]["dry_run"] is True
    # dry-run wrote nothing new: undo once restores pre-box state
    r = runner.invoke(main, ["undo", "--json"])
    assert json.loads(r.output)["data"]["undone"] is True
    # diff two exports
    assert runner.invoke(main, ["export", "a.mcstructure", "--json"]).exit_code == 0
    assert runner.invoke(main, ["rotate", "--kind", "rot90", "--out", "b.mcstructure", "--json"]).exit_code == 0
    r = runner.invoke(main, ["diff", "a.mcstructure", "b.mcstructure", "--json"])
    assert r.exit_code == 0
    d = json.loads(r.output)["data"]
    assert d["same_size"] is False and d["size_a"] != d["size_b"]


def test_cli_50op_atomic_script_with_primitives(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    runner.invoke(main, ["new", "medieval-house", "--width", "24", "--depth", "22",
                         "--stories", "3", "--seed", "2", "--json"])
    ops = []
    for i in range(25):
        ops.append({"op": "box", "min": [i % 24, 0, i % 22], "max": [i % 24 + 1, 1, i % 22 + 1],
                    "block": "minecraft:stone"})
        ops.append({"op": "set", "x": i % 24, "y": 1, "z": i % 22, "block": "minecraft:glass"})
    (tmp_path / "ops.json").write_text(json.dumps(ops))
    r = runner.invoke(main, ["batch", "ops.json", "--json"])
    assert r.exit_code == 0 and json.loads(r.output)["data"]["applied"] == 50
    # rollback variant
    ops.append({"op": "set", "x": 999, "y": 0, "z": 0, "block": "minecraft:stone"})  # out_of_bounds -> rollback
    (tmp_path / "ops_bad.json").write_text(json.dumps(ops))
    r = runner.invoke(main, ["batch", "ops_bad.json", "--json"])
    assert r.exit_code == 1
    assert json.loads(r.output)["error"]["op_index"] == 50
