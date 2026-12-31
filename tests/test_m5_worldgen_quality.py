"""M5: P2.4 (multi-version catalogs, jigsaw/structure_block preservation, BP
scaffolding) + P2.5 (forge score gates, CLI-Hub release docs)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from bedrock_forge import connectors, mcstructure, nbt
from bedrock_forge.build import set_cell
from bedrock_forge.catalog import available_versions, load_catalog
from bedrock_forge.cli import main
from bedrock_forge.generators import generate
from bedrock_forge.model import VoxelGrid
from bedrock_forge.score import score_build

REPO = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------- P2.4 catalogs

def test_multiple_catalog_versions_shipped_and_selectable():
    vs = available_versions()
    assert "1.26.70" in vs and "1.20.0" in vs and "1.21.50" in vs
    for v in vs:
        cat = load_catalog(v)
        assert cat["bedrock_version"] == v
        assert len(cat["blocks"]) > 500
    # 1.26.70 keeps its richer set than 1.20.0
    assert len(load_catalog("1.26.70")["blocks"]) > len(load_catalog("1.20.0")["blocks"])


def test_unknown_version_structured_error():
    from bedrock_forge.catalog import CatalogError
    with pytest.raises(CatalogError) as ei:
        load_catalog("9.9.9")
    raised = ei.value
    assert raised.code == "unknown_bedrock_version"
    assert "1.26.70" in raised.valid_alternatives


def test_cli_bedrock_version_selection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    # a block that only exists in newer catalogs must fail under 1.20.0
    r = runner.invoke(main, ["--bedrock-version", "1.20.0", "validate-block",
                             "minecraft:pale_oak_log", "--json"])
    d = json.loads(r.output)
    assert d["ok"] is False and d["error"]["code"] == "unknown_block"
    r = runner.invoke(main, ["--bedrock-version", "1.26.70", "validate-block",
                             "minecraft:pale_oak_log", "--json"])
    assert json.loads(r.output)["ok"] is True
    r = runner.invoke(main, ["--bedrock-version", "9.9.9", "validate-block",
                             "minecraft:stone", "--json"])
    assert r.exit_code == 1
    assert json.loads(r.output)["error"]["code"] == "unknown_bedrock_version"


# ------------------------------------------------------- P2.4 connector NBT

def _grid_with_jigsaw() -> VoxelGrid:
    g = VoxelGrid.new((8, 8, 8))
    set_cell(g, 2, 2, 2, "minecraft:jigsaw")
    idx = g.index(2, 2, 2)
    g.block_position_data[idx] = nbt.compound({
        "block_entity_data": nbt.compound({
            "id": nbt.string("minecraft:jigsaw"),
            "name": nbt.string("mystructure:house_wall"),
            "target": nbt.string("mystructure:door"),
            "pool": nbt.string("mystructure:houses"),
            "final_state": nbt.string("minecraft:air"),
            "joint": nbt.string("aligned"),
            "facing": nbt.string("south"),
        }),
        "x": nbt.integer(2), "y": nbt.integer(2), "z": nbt.integer(2),
    }).value
    set_cell(g, 5, 2, 2, "minecraft:structure_block")
    idx2 = g.index(5, 2, 2)
    g.block_position_data[idx2] = nbt.compound({
        "block_entity_data": nbt.compound({
            "id": nbt.string("minecraft:structure_block"),
            "mode": nbt.string("SAVE"),
            "facing": nbt.string("north"),
        }),
        "x": nbt.integer(5), "y": nbt.integer(2), "z": nbt.integer(2),
    }).value
    return g


def test_connector_recognition_and_validation():
    g = _grid_with_jigsaw()
    conns = connectors.find_connectors(g)
    assert len(conns) == 2
    jig = next(c for c in conns if c["block"] == "minecraft:jigsaw")
    assert jig["at"] == [2, 2, 2] and jig["pool"] == "mystructure:houses"
    assert connectors.validate_connectors(g) == []
    # missing NBT and bad identifiers are caught
    g2 = VoxelGrid.new((4, 4, 4))
    set_cell(g2, 1, 1, 1, "minecraft:jigsaw")
    probs = connectors.validate_connectors(g2)
    assert probs and probs[0]["code"] == "missing_block_entity"
    g3 = _grid_with_jigsaw()
    be = nbt.get_compound(g3.block_position_data[g3.index(2, 2, 2)], "block_entity_data")
    be["pool"] = nbt.string("Not A Valid Id!!")
    probs = connectors.validate_connectors(g3)
    assert any(p["code"] == "bad_identifier" for p in probs)


def test_connector_nbt_preserved_through_transform_and_roundtrip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    g = _grid_with_jigsaw()
    r = g.transformed("rot90")
    conns = connectors.find_connectors(r)
    assert len(conns) == 2
    # rot90 (x,y,z)->(sz-1-z,y,x): (2,2,2) in 8^3 -> (5,2,2); (5,2,2) -> (5,2,5)
    jig = next(c for c in conns if c["block"] == "minecraft:jigsaw")
    assert jig["at"] == [5, 2, 2]
    assert jig["pool"] == "mystructure:houses"          # fields preserved
    assert jig["facing"] == "west"                        # south rotated by rot90 -> west
    sb = next(c for c in conns if c["block"] == "minecraft:structure_block")
    assert sb["at"] == [5, 2, 5] and sb["mode"] == "SAVE"
    # .mcstructure round-trip preserves block_position_data
    mcstructure.dump(r, "conn.mcstructure", format_version=2, compression=1)
    r2 = mcstructure.load("conn.mcstructure")
    conns2 = connectors.find_connectors(r2)
    assert conns2 == conns
    assert r2.primary == r.primary


def test_connectors_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    g = _grid_with_jigsaw()
    mcstructure.dump(g, "conn.mcstructure")
    runner = CliRunner()
    r = runner.invoke(main, ["connectors", "conn.mcstructure", "--json"])
    assert r.exit_code == 0, r.output
    d = json.loads(r.output)["data"]
    assert d["count"] == 2 and d["problems"] == []


# ------------------------------------------------------------- P2.4 BP scaffold

def test_scaffold_bp_namespace_rule(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    runner.invoke(main, ["new", "medieval-house", "--width", "24", "--depth", "22",
                         "--stories", "3", "--seed", "3", "--out", "house.mcstructure", "--json"])
    r = runner.invoke(main, ["scaffold-bp", "house.mcstructure", "--out", "BP",
                             "--namespace", "mystructure", "--json"])
    assert r.exit_code == 0, r.output
    d = json.loads(r.output)["data"]
    assert d["structure_id"] == "mystructure:house"
    assert (tmp_path / "BP" / "structures" / "mystructure" / "house.mcstructure").exists()
    # invalid namespace rejected
    r = runner.invoke(main, ["scaffold-bp", "house.mcstructure", "--out", "BP",
                             "--namespace", "Bad NS!", "--json"])
    assert r.exit_code == 1
    assert json.loads(r.output)["error"]["code"] == "scaffold_failed"


# ------------------------------------------------------------------ P2.5 score

def test_score_hard_gates_pass_on_medieval_house():
    g = generate("medieval-house")
    rep = score_build(g)
    assert rep["pass"] is True and rep["score"] >= 90
    assert all(rep["gates"].values())


def test_score_fails_on_floating_and_reports_gate():
    g = generate("medieval-house", width=24, depth=22, stories=3, seed=5)
    set_cell(g, 0, g.size[1] - 1, 0, "minecraft:stone")
    rep = score_build(g)
    assert rep["pass"] is False
    assert rep["gates"]["no_floating_clusters"] is False
    assert rep["metrics"]["floating_clusters"] >= 1


def test_score_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    runner.invoke(main, ["new", "medieval-house", "--width", "24", "--depth", "22",
                         "--stories", "3", "--seed", "3", "--out", "h.mcstructure", "--json"])
    r = runner.invoke(main, ["score", "h.mcstructure", "--json"])
    assert r.exit_code == 0, r.output
    d = json.loads(r.output)["data"]
    assert d["pass"] is True and 0 <= d["score"] <= 100
    # MCP forge_score agrees
    from bedrock_forge.mcp_server import TOOLS
    assert any(t["name"] == "forge_score" for t in TOOLS)
    assert any(t["name"] == "forge_connectors" for t in TOOLS)


# ------------------------------------------------------------- P2.5 release docs

def test_release_docs_and_artifacts_exist():
    for f in ("README.md", "docs/mcp-tools.md", "docs/batch-schema.md",
              "docs/recipe-format.md", "docs/block-catalog.md", "docs/generators.md",
              "docs/worldgen.md", "docs/quality-program.md", "results.tsv",
              "examples/medieval_house_iso.png", "examples/medieval_house.json",
              "examples/watchtower.json", "examples/cottage.json"):
        assert (REPO / f).exists(), f"missing {f}"
    readme = (REPO / "README.md").read_text()
    assert "Not an official Minecraft product" in readme  # unofficial disclaimer
    qp = (REPO / "docs/quality-program.md").read_text()
    assert "keep-or-revert" in qp and "results.tsv" in qp
    tsv = (REPO / "results.tsv").read_text().strip().splitlines()
    assert tsv[0].startswith("build\t") and len(tsv) >= 4  # header + >=3 builds
