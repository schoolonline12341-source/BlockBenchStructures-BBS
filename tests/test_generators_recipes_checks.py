"""M4b (P2.2): all 17 generators, recipes, structural checks, .schem import,
.bbmodel export — through the CLI where user-facing."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from bedrock_forge import checks, mcstructure, recipe as recipe_mod, schem, bbmodel
from bedrock_forge.catalog import load_catalog
from bedrock_forge.cli import main
from bedrock_forge.generators import GENERATORS, generate

CAT = load_catalog()


@pytest.mark.parametrize("name", sorted(GENERATORS))
def test_every_generator_valid_and_supported(name: str):
    g = generate(name)
    g2 = generate(name)
    assert g.primary == g2.primary, f"{name} not deterministic"
    assert g.validate(CAT) == [], f"{name} has catalog errors"
    assert g.find_floating_clusters() == [], f"{name} has floating clusters"


def test_medieval_house_is_composition_not_special_case():
    from bedrock_forge.generators import parts
    import inspect
    src = inspect.getsource(__import__("bedrock_forge.generators.medieval_house", fromlist=["x"]))
    assert "parts." in src, "medieval-house must compose parts.*"
    g = generate("medieval-house")
    assert g.size == (46, 29, 38) and len(g.distinct_blocks()) >= 25


def _stage_examples(tmp_path: Path) -> Path:
    import shutil
    ex_dir = tmp_path / "examples"
    shutil.copytree(Path(__file__).resolve().parents[1] / "examples", ex_dir)
    return ex_dir


def test_recipes_examples_build_clean(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    ex_dir = _stage_examples(tmp_path)
    for ex in ("medieval_house", "watchtower", "cottage"):
        src = ex_dir / f"{ex}.json"
        doc = recipe_mod.load_recipe(src)
        g, summary = recipe_mod.apply_recipe(doc)
        assert summary["name"] == doc["name"]
        rep = checks.check_structure(g)
        assert rep["ok"], (ex, rep["validation_errors"][:3], rep["floating_clusters"])
        # dry-run writes nothing
        g2, s2 = recipe_mod.run_recipe_file(src, dry_run=True)
        assert s2["dry_run"] is True and not (tmp_path / doc["export"]["path"]).exists()


def test_recipe_apply_via_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    src = _stage_examples(tmp_path) / "cottage.json"
    runner = CliRunner()
    r = runner.invoke(main, ["recipe", "apply", str(src), "--out", "cottage.mcstructure", "--json"])
    assert r.exit_code == 0, r.output
    d = json.loads(r.output)["data"]
    assert d["name"] == "cottage" and d["exported"] == "cottage.mcstructure"
    assert (tmp_path / "cottage.mcstructure").exists()
    r = runner.invoke(main, ["check", "cottage.mcstructure", "--json"])
    assert r.exit_code == 0
    assert json.loads(r.output)["data"]["ok"] is True
    # recipe export round-trips the doc; from-build records the session
    r = runner.invoke(main, ["recipe", "export", str(src), "--json"])
    assert json.loads(r.output)["data"]["recipe"]["name"] == "cottage"


def test_check_command_and_helpers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    runner.invoke(main, ["new", "medieval-house", "--width", "28", "--depth", "24",
                         "--stories", "3", "--seed", "5", "--json"])
    r = runner.invoke(main, ["check", "--json"])
    assert r.exit_code == 0, r.output
    d = json.loads(r.output)["data"]
    assert d["ok"] is True and d["floating_clusters"] == 0
    assert "histogram" in d and "bounds" in d and "enclosed_interior" in d
    # a floating block fails the check
    runner.invoke(main, ["set", "0", "28", "0", "minecraft:stone", "--json"])
    r = runner.invoke(main, ["check", "--json"])
    assert r.exit_code == 1
    d = json.loads(r.output)["data"]
    assert d["ok"] is False and d["floating_clusters"] >= 1


def test_check_door_clearance_detects_blocked_entry():
    from bedrock_forge.model import VoxelGrid
    from bedrock_forge.build import set_cell
    g = VoxelGrid.new((9, 6, 9))
    for x in range(2, 7):
        for y in range(1, 5):
            set_cell(g, x, y, 4, "minecraft:stone_bricks")
    # door facing south at (4,2,4); block the approach at (4,2,5) and (4,2,6)
    set_cell(g, 4, 2, 4, "minecraft:oak_door",
             {"minecraft:cardinal_direction": "south", "upper_block_bit": 0,
              "door_hinge_bit": 0, "open_bit": 0})
    set_cell(g, 4, 3, 4, "minecraft:oak_door",
             {"minecraft:cardinal_direction": "south", "upper_block_bit": 1,
              "door_hinge_bit": 0, "open_bit": 0})
    # block the approach on BOTH sides of the door plane
    set_cell(g, 4, 2, 5, "minecraft:stone")
    set_cell(g, 4, 2, 6, "minecraft:stone")
    set_cell(g, 4, 2, 3, "minecraft:stone")
    set_cell(g, 4, 2, 2, "minecraft:stone")
    probs = checks.door_clearance(g, need=2)
    assert probs and probs[0]["at"] == [4, 2, 4]
    # clearing either side's approach is enough
    set_cell(g, 4, 2, 5, None)
    set_cell(g, 4, 2, 6, None)
    assert checks.door_clearance(g, need=2) == []


def test_schem_import_v3(tmp_path: Path):
    # hand-build a tiny Sponge v3 .schem (big-endian): 3x2x1, stone + dirt
    from bedrock_forge import nbt
    w, h, l = 3, 2, 1
    palette = {"minecraft:air": 0, "minecraft:stone": 1, "minecraft:dirt": 2}
    ids = [1, 1, 1, 2, 2, 0]  # YZX: (y*l+z)*w+x
    buf = bytearray()
    for v in ids:
        buf += bytes([v])  # all < 128: single-byte varints
    root = nbt.compound({
        "Version": nbt.integer(3),
        "Width": nbt.short(w), "Height": nbt.short(h), "Length": nbt.short(l),
        "Palette": nbt.compound({k: nbt.integer(v) for k, v in palette.items()}),
        "BlockData": nbt.byte_array(bytes(buf)),
    })
    data = nbt.dumps(root, endian=">", name="Schematic")
    grid, stats = schem.load_schem(data)
    assert stats["version"] == 3 and stats["size"] == [w, h, l]
    assert grid.get_block(0, 0, 0).name == "minecraft:stone"
    assert grid.get_block(0, 1, 0).name == "minecraft:dirt"
    assert grid.get_block(2, 1, 0) is None
    assert stats["dropped"] == 0
    # bad input -> structured error
    with pytest.raises(schem.SchemError):
        schem.load_schem(b"garbage")


def test_import_schem_cli_and_bbmodel_export(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    from bedrock_forge import nbt
    palette = {"minecraft:air": 0, "minecraft:stone": 1}
    buf = bytes([1, 1, 0])
    root = nbt.compound({
        "Version": nbt.integer(2),
        "Width": nbt.short(3), "Height": nbt.short(1), "Length": nbt.short(1),
        "Palette": nbt.compound({k: nbt.integer(v) for k, v in palette.items()}),
        "BlockData": nbt.byte_array(buf),
    })
    (tmp_path / "in.schem").write_bytes(nbt.dumps(root, endian=">", name="Schematic"))
    runner = CliRunner()
    r = runner.invoke(main, ["import-schem", "in.schem", "--out", "out.mcstructure", "--json"])
    assert r.exit_code == 0, r.output
    assert json.loads(r.output)["data"]["mapped"] == 2
    g = mcstructure.load("out.mcstructure")
    assert g.size == (3, 1, 1)
    # bbmodel export
    r = runner.invoke(main, ["export-bbmodel", "out.mcstructure", "--out", "model.json", "--json"])
    assert r.exit_code == 0, r.output
    doc = json.loads((tmp_path / "model.json").read_text())
    assert doc["format_version"] == "1.16.0"
    assert any(b["name"] == "minecraft:stone" for b in doc["blocks"])
    assert doc["blocks"][0]["geometry"]["minecraft:geometry"][0]["bones"][0]["cubes"]


def test_inspect_layer_has_legend_and_connectors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    runner.invoke(main, ["new", "medieval-house", "--width", "24", "--depth", "22",
                         "--stories", "3", "--seed", "3", "--json"])
    r = runner.invoke(main, ["inspect", "--layer", "1", "--json"])
    assert r.exit_code == 0
    d = json.loads(r.output)["data"]
    assert d["ascii"] and d["legend"] and d["bounding_box"]
    assert "floating_clusters" in d and "validation_errors" in d and "connectors" in d
    # text mode prints legend too
    r = runner.invoke(main, ["inspect", "--layer", "1"])
    assert "legend:" in r.output


def test_compare_helper():
    from bedrock_forge.generators import generate
    from bedrock_forge.build import set_cell
    a = generate("medieval-house", width=24, depth=22, stories=3, seed=1)
    b = a.transformed("rot90")
    c = checks.compare(a, b)
    assert c["size_a"] != c["size_b"] and c["material_diffs"] == {}
    d = checks.compare(a, a)
    assert d["same_silhouette"] is True and d["material_diffs"] == {}
    a2 = a.transformed("identity") if hasattr(a, "transformed") else a
    set_cell(a2, 0, a.size[1] - 1, 0, "minecraft:stone")
    e = checks.compare(a, a2)
    assert e["same_silhouette"] is False and "minecraft:stone" in e["material_diffs"]
