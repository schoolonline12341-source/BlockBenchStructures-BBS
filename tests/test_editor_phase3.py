"""Phase 3 acceptance tests: parameterized generators and curated examples.

- same generator + params + catalog version + seed -> identical output
- invalid parameters -> structured error before any file is written
- generated builds pass format/palette/bounds/structural checks
- examples are parameterized recipes, not core special cases
- recipe export/import round-trips preserve operations and metadata
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from bedrock_forge import mcstructure, recipe as recipe_mod
from bedrock_forge.cli import main
from bedrock_forge.generators import GENERATORS, generate
from bedrock_forge.score import score_build

REPO = Path(__file__).resolve().parents[1]
NEW_EXAMPLES = ["barn", "lighthouse", "market_stall"]
NEW_GENERATORS = ["barn", "lighthouse", "market-stall", "stair-run"]


def test_new_generators_registered():
    for g in NEW_GENERATORS:
        assert g in GENERATORS


@pytest.mark.parametrize("name", NEW_GENERATORS)
def test_new_generators_deterministic_and_pass_checks(name: str):
    g1 = generate(name, seed=99)
    g2 = generate(name, seed=99)
    assert mcstructure.dumps(g1, 2, 0) == mcstructure.dumps(g2, 0 + 2, 0)
    g3 = generate(name, seed=100)
    assert mcstructure.dumps(g1, 2, 0) != mcstructure.dumps(g3, 2, 0)  # seed matters
    r = score_build(g1)
    assert r["pass"] is True, r["metrics"]
    assert r["metrics"]["floating_clusters"] == 0
    assert r["metrics"]["validation_errors"] == 0


@pytest.mark.parametrize("bad", [{"width": 4}, {"width": 999}, {"depth": 0},
                                 {"stories": 0}, {"stories": 99}, {"width": "big"}])
def test_invalid_params_structured_error_no_write(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad: dict):
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    args = ["new", "barn", "--json", "--out", "never.mcstructure"]
    for k, v in bad.items():
        args += [f"--{k}", str(v)]
    r = runner.invoke(main, args)
    assert r.exit_code != 0
    if isinstance(list(bad.values())[0], int):
        j = json.loads(r.output)
        assert j["ok"] is False
        assert "must be an int in" in j["error"]["message"]
    assert not (tmp_path / "never.mcstructure").exists()  # nothing written


def test_unknown_generator_and_style_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    r = runner.invoke(main, ["new", "castle", "--json"])  # click.Choice rejects unknown
    assert r.exit_code != 0
    r = runner.invoke(main, ["new", "medieval-house", "--style", "gold", "--json"])
    assert r.exit_code != 0
    assert json.loads(r.output)["ok"] is False


@pytest.mark.parametrize("name", NEW_EXAMPLES)
def test_curated_examples_pass_quality_gates(name: str):
    path = REPO / "examples" / f"{name}.json"
    assert path.exists()
    doc = json.loads(path.read_text())
    assert doc["version"] == 1 and doc["bedrock_version"] and "steps" in doc
    grid, summary = recipe_mod.run_recipe_file(str(path))
    r = score_build(grid)
    assert r["pass"] is True, (name, r["metrics"])
    assert (REPO / "examples" / f"{name}_iso.png").exists()


def test_examples_deterministic_bytes():
    for name in NEW_EXAMPLES:
        g1, _ = recipe_mod.run_recipe_file(str(REPO / "examples" / f"{name}.json"))
        g2, _ = recipe_mod.run_recipe_file(str(REPO / "examples" / f"{name}.json"))
        assert mcstructure.dumps(g1, 2, 0) == mcstructure.dumps(g2, 2, 0)


def test_recipe_export_roundtrip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    r = runner.invoke(main, ["new", "barn", "--json"])
    assert r.exit_code == 0
    # export the session as a recipe (from-build), then re-apply it
    r = runner.invoke(main, ["recipe", "from-build", "--out", "re.json", "--json"])
    assert r.exit_code == 0, r.output
    doc = json.loads(r.output)["data"]["recipe"]
    assert doc["name"] and doc["steps"]
    r = runner.invoke(main, ["recipe", "apply", "re.json", "--out", "re.mcstructure", "--json"])
    assert r.exit_code == 0, r.output
    # round-tripped build passes the gates too
    grid = mcstructure.load("re.mcstructure")
    assert score_build(grid)["pass"] is True
    # recipe export (load + re-emit) preserves ops and metadata
    r = runner.invoke(main, ["recipe", "export", "re.json", "--json"])
    assert r.exit_code == 0
    doc2 = json.loads(r.output)["data"]["recipe"]
    assert doc2["steps"] == doc["steps"]
    assert doc2.get("bedrock_version") == doc.get("bedrock_version")


def test_invalid_recipe_params_rejected_before_write(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    bad = {"name": "bad", "version": 1, "bedrock_version": "1.26.70",
           "steps": [{"op": "resize", "size": [0, 10, 10]}]}
    (tmp_path / "bad.json").write_text(json.dumps(bad))
    runner = CliRunner()
    r = runner.invoke(main, ["recipe", "apply", "bad.json", "--out", "out.mcstructure", "--json"])
    assert r.exit_code != 0
    j = json.loads(r.output)
    assert j["ok"] is False and j["error"]["code"]
    assert not (tmp_path / "out.mcstructure").exists()
