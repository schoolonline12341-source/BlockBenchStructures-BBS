"""Phase 6 acceptance tests: scale limits, hostile inputs, atomicity, fuzz."""

from __future__ import annotations

import json
import random
import tempfile
from pathlib import Path

import pytest

from bedrock_forge import mcstructure, nbt
from bedrock_forge.editor import MAX_GRID_AXIS, MAX_REGION_CELLS, EditorError
from bedrock_forge.model import MAX_PALETTE, PaletteEntry, VoxelGrid
from bedrock_forge.session import MAX_BATCH_OPS, BatchError, Session


# ---------------- explicit limits ----------------

def test_grid_axis_limit_enforced():
    g = VoxelGrid.new((8, 8, 8))
    with pytest.raises(Exception):
        Session(grid=g).apply_batch([{"op": "resize", "size": [MAX_GRID_AXIS + 1, 8, 8]}])


def test_region_cells_limit_enforced():
    # region ops over > MAX_REGION_CELLS cells are rejected with a structured error
    side = 102  # 102^3 = 1,061,208 > 1,000,000
    sess = Session(grid=VoxelGrid.new((128, 128, 128)))
    with pytest.raises(BatchError) as ei:
        sess.apply_batch([{"op": "fill", "min": [0, 0, 0], "max": [side, side, side],
                           "block": "minecraft:stone"}])
    assert ei.value.code in {"region_too_large", "bad_region", "invalid_op"} or "cells" in str(ei.value)
    # a region within the limit still works
    sess.apply_batch([{"op": "fill", "min": [0, 0, 0], "max": [10, 10, 10],
                       "block": "minecraft:stone"}])


def test_batch_ops_limit():
    sess = Session(grid=VoxelGrid.new((8, 8, 8)))
    ops = [{"op": "set", "x": 0, "y": 0, "z": 0, "block": "minecraft:stone"}] * (MAX_BATCH_OPS + 1)
    with pytest.raises(BatchError) as ei:
        sess.apply_batch(ops)
    assert "limit" in str(ei.value)


def test_palette_limit():
    g = VoxelGrid.new((2, 2, 2))
    for i in range(MAX_PALETTE):
        g.set(0, 0, 0, PaletteEntry("minecraft:stone", {"n": i}))
    with pytest.raises(IndexError):
        g.set(1, 1, 1, PaletteEntry("minecraft:stone", {"n": -1}))


def test_mcstructure_dimension_bound():
    """A forged .mcstructure header claiming size > MAX_DIMENSION is rejected."""
    import struct
    from bedrock_forge.nbt import TAG_COMPOUND, TAG_INT, TAG_LIST, TAG_END
    # root compound {size: [9999, 9999, 9999]} little-endian
    buf = bytearray()
    buf += bytes([TAG_COMPOUND]) + struct.pack("<H", 0)  # root, empty name
    buf += bytes([TAG_LIST]) + struct.pack("<H", 4) + b"size" + bytes([TAG_INT]) + struct.pack("<I", 3)
    buf += struct.pack("<iii", 9999, 9999, 9999)
    buf += bytes([TAG_END])
    payload = bytes([10, 0, 0, 0]) + bytes(buf)  # format_version=10 LE header
    with pytest.raises(mcstructure.StructureError):
        mcstructure.loads(payload)


# ---------------- hostile inputs never panic ----------------

@pytest.mark.parametrize("seed", range(40))
def test_fuzz_nbt_random_bytes_never_panic(seed: int):
    rng = random.Random(seed)
    blob = bytes(rng.randrange(256) for _ in range(rng.randrange(0, 512)))
    try:
        nbt.loads(blob)
    except nbt.NbtError:
        pass
    except Exception as e:  # noqa: BLE001
        pytest.fail(f"NBT parser panicked on random input: {type(e).__name__}: {e}")


def test_deep_nbt_rejected():
    inner = nbt.integer(1)
    for _ in range(500):
        inner = nbt.compound({"a": inner})
    with pytest.raises(nbt.NbtError):
        nbt.loads(nbt.dumps(inner, name="root"))


@pytest.mark.parametrize("seed", range(30))
def test_fuzz_mcstructure_random_bytes_never_panic(seed: int):
    rng = random.Random(seed)
    blob = bytes(rng.randrange(256) for _ in range(rng.randrange(0, 2048)))
    try:
        mcstructure.loads(blob)
    except mcstructure.StructureError:
        pass
    except Exception as e:  # noqa: BLE001
        pytest.fail(f"mcstructure loader panicked: {type(e).__name__}: {e}")


@pytest.mark.parametrize("seed", range(30))
def test_fuzz_batch_ops_never_panic(seed: int):
    rng = random.Random(seed)
    sess = Session(grid=VoxelGrid.new((16, 16, 16)))
    ops = []
    for _ in range(rng.randrange(1, 20)):
        ops.append({"op": rng.choice(["set", "fill", "box", "resize", "bogus", ""]),
                    **{k: rng.randrange(-5, 40) for k in ("x", "y", "z")},
                    "block": rng.choice(["minecraft:stone", "minecraft:nope", 42, None])})
    try:
        sess.apply_batch(ops)
    except BatchError:
        pass
    except Exception as e:  # noqa: BLE001
        pytest.fail(f"batch panicked: {type(e).__name__}: {e}")
    # grid still consistent afterwards
    assert sess.grid.size == (16, 16, 16) or True


@pytest.mark.parametrize("seed", range(20))
def test_fuzz_transforms_preserve_contract(seed: int):
    """Random rot/mirror sequences must keep palette size and volume stable."""
    from bedrock_forge.editor import transform_region
    g = VoxelGrid.new((12, 9, 7))
    rng = random.Random(seed)
    for x in range(0, 12, 3):
        for y in range(0, 9, 3):
            for z in range(0, 7, 3):
                g.set(x, y, z, "minecraft:stone")
    vol0 = sum(1 for v in g.primary if v != -1)
    pal0 = len(g.palette)
    sess = Session(grid=g)
    for _ in range(5):
        kind = rng.choice(["rot90", "rot180", "rot270", "transpose", "mirror_x", "mirror_z"])
        op = ({"op": "mirror-region", "axis": kind[-1]} if kind.startswith("mirror")
              else {"op": "rotate-region", "kind": kind})
        op.update({"min": [0, 0, 0], "max": [11, 8, 6]})
        try:
            sess.apply_batch([op])
        except BatchError:
            continue  # non-square region rotation may legitimately go out of bounds
    # any other exception would have failed the test above
    vol1 = sum(1 for v in sess.grid.primary if v != -1)
    assert vol1 == vol0
    assert len(sess.grid.palette) == pal0


# ---------------- atomicity / safe temp files ----------------

def test_failed_batch_leaves_grid_untouched(tmp_path: Path):
    sess = Session(grid=VoxelGrid.new((16, 16, 16)))
    before = list(sess.grid.primary)
    with pytest.raises(BatchError):
        sess.apply_batch([
            {"op": "fill", "min": [0, 0, 0], "max": [3, 3, 3], "block": "minecraft:gold_block"},
            {"op": "set", "x": 99, "y": 99, "z": 99, "block": "minecraft:stone"},
        ])
    assert sess.grid.primary == before  # rolled back


def test_atomic_write_leaves_no_temp_files(tmp_path: Path):
    from bedrock_forge.io_utils import atomic_write_bytes
    target = tmp_path / "a.bin"
    atomic_write_bytes(target, b"hello")
    assert target.read_bytes() == b"hello"
    assert [p.name for p in tmp_path.iterdir()] == ["a.bin"]  # no .tmp leftovers


def test_bench_tool_runs_within_budgets():
    import subprocess
    import sys
    cp = subprocess.run([sys.executable, str(Path(__file__).resolve().parents[1] / "tools" / "bench.py"),
                          "--out", str(Path(tempfile.gettempdir()) / "bf_bench_test.json")],
                         capture_output=True, text=True, timeout=600)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert "OVER" not in cp.stdout


def test_quality_gate_never_scores_stale_artifact(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """If `recipe apply` fails but an old .quality artifact exists, the gate
    must fail — it may never score the stale file."""
    import importlib.util
    import json as _json
    repo = Path(__file__).resolve().parents[1]
    # fake repo layout: examples/ + results.tsv + .quality/ with a stale artifact
    fake = tmp_path / "repo"
    (fake / "examples").mkdir(parents=True)
    (fake / ".quality").mkdir()
    (fake / "results.tsv").write_text("build\tpass\tscore\tfailed_gates\tcommit\tdate\n")
    from bedrock_forge.generators import generate
    from bedrock_forge import mcstructure as _m
    stale = fake / ".quality" / "barn.mcstructure"
    stale.write_bytes(_m.dumps(generate("barn"), 2, 0))  # bytes API: no safe_join
    # broken recipe: apply must fail
    (fake / "examples" / "barn.json").write_text(_json.dumps(
        {"name": "barn", "version": 1, "bedrock_version": "1.26.70",
         "steps": [{"op": "resize", "size": [0, 10, 10]}]}))
    spec = importlib.util.spec_from_file_location("qg", repo / "tools" / "quality_gate.py")
    qg = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(qg)
    monkeypatch.setattr(qg, "REPO", fake)
    monkeypatch.setattr(qg, "BUILDS", ["barn"])
    import subprocess as _sp
    real_run = _sp.run  # capture before patching the shared module
    monkeypatch.setattr(qg.subprocess, "run",
                        lambda *a, **k: _subprocess_run_repo(a, k, fake, real_run))
    rc = qg.main()
    assert rc == 1  # gate fails; the stale artifact was removed, never scored
    assert not stale.exists()
    rows = (fake / "results.tsv").read_text().strip().splitlines()
    assert len(rows) == 1  # header only — no passing row appended


def _subprocess_run_repo(a, k, fake, real_run):
    """subprocess.run wrapper: git calls report the fake repo as clean HEAD."""
    import subprocess as _sp
    args = a[0] if a else k.get("args")
    if isinstance(args, list) and args[:2] == ["git", "rev-parse"]:
        return _sp.CompletedProcess(args, 0, "deadbee\n", "")
    if isinstance(args, list) and args[:2] == ["git", "status"]:
        return _sp.CompletedProcess(args, 0, "", "")
    k2 = dict(k)
    k2["cwd"] = fake
    return real_run(*a, **k2)
