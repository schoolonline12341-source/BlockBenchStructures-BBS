"""Phase 4+5 acceptance tests: format interoperability, path safety, offline
verify, explain/remediation, and versioned-schema edge cases."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from bedrock_forge import mcstructure, recipe as recipe_mod
from bedrock_forge.catalog import load_catalog
from bedrock_forge.cli import main
from bedrock_forge.generators import generate
from bedrock_forge.score import score_build
from bedrock_forge import checks

REPO = Path(__file__).resolve().parents[1]
CATALOG = load_catalog()


# ---------------- Phase 4: formats, paths, offline verify ----------------

def test_mcstructure_both_formats_and_compressions_roundtrip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    g = generate("barn")
    monkeypatch.chdir(tmp_path)  # io_utils resolves against cwd as workspace root
    combos = [(1, 0), (2, 0), (2, 1)]  # v8 uncompressed; v10 uncompressed + zlib
    for fmt, comp in combos:
        p = tmp_path / f"b_{fmt}_{comp}.mcstructure"
        mcstructure.dump(g, p.name, format_version=fmt, compression=comp)
        g2 = mcstructure.load(p.name)
        assert mcstructure.dumps(g, fmt, comp) == mcstructure.dumps(g2, fmt, comp)
    with pytest.raises(mcstructure.StructureError):
        mcstructure.dump(g, "bad.mcstructure", format_version=1, compression=1)


def test_import_schem_v2_and_v3(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Sponge v2 and v3 schematics import via CLI; garbage is a structured error."""
    from bedrock_forge import nbt, schem
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    for version in (2, 3):
        palette = {"minecraft:air": 0, "minecraft:stone": 1, "minecraft:dirt": 2}
        ids = [1, 1, 1, 2, 2, 0]
        root = nbt.compound({
            "Version": nbt.integer(version),
            "Width": nbt.short(3), "Height": nbt.short(2), "Length": nbt.short(1),
            "Palette": nbt.compound({k: nbt.integer(v) for k, v in palette.items()}),
            "BlockData": nbt.byte_array(bytes(ids)),
        })
        (tmp_path / f"v{version}.schem").write_bytes(nbt.dumps(root, endian=">", name="Schematic"))
        r = runner.invoke(main, ["import-schem", f"v{version}.schem", "--out", f"v{version}.mcstructure", "--json"])
        assert r.exit_code == 0, r.output
        g = mcstructure.load(tmp_path / f"v{version}.mcstructure")
        assert g.size == (3, 2, 1)
        assert g.get_block(0, 0, 0).name == "minecraft:stone"
    (tmp_path / "bad.schem").write_bytes(b"not a schem")
    r = runner.invoke(main, ["import-schem", "bad.schem", "--out", "bad.mcstructure", "--json"])
    assert r.exit_code == 1
    assert json.loads(r.output)["ok"] is False


def test_bbmodel_export_import_roundtrip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    r = runner.invoke(main, ["new", "lighthouse", "--out", "lighthouse.mcstructure", "--json"])
    assert r.exit_code == 0, r.output
    r = runner.invoke(main, ["export-bbmodel", "lighthouse.mcstructure", "--out", "l.bbmodel", "--json"])
    assert r.exit_code == 0, r.output
    doc = json.loads((tmp_path / "l.bbmodel").read_text())
    assert doc["format_version"] == "1.16.0"
    names = {b["name"] for b in doc["blocks"]}
    assert len(names) >= 8  # lighthouse palette exported


def test_path_traversal_rejected_everywhere(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "secret.mcstructure").write_bytes(b"x")
    runner = CliRunner()
    for args in (["open", "../secret.mcstructure"], ["check", "../../etc/passwd"],
                 ["export", "../evil.mcstructure"],
                 ["recipe", "apply", "../secret.json"],
                 ["import-schem", "../secret.schem", "--out", "x.mcstructure"],
                 ["export-bbmodel", "../secret.mcstructure", "--out", "x.json"],
                 ["inspect", "../secret.mcstructure"], ["explain", "../secret.mcstructure"]):
        r = runner.invoke(main, args + ["--json"])
        assert r.exit_code != 0, args
        assert "Traceback" not in r.output
        if r.output.strip().startswith("{"):
            j = json.loads(r.output)
            assert j["ok"] is False
            assert j["error"]["code"] in {"path_traversal", "not_found", "invalid_format",
                                          "structure_error", "open_failed", "recipe_failed",
                                          "check_failed", "explain_failed", "bbmodel_failed",
                                          "import_failed", "export_failed", "inspect_failed"}, (args, j)
    assert not (tmp_path.parent / "evil.mcstructure").exists()


def test_untrusted_input_never_panics(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    bad_files = {
        "trunc.mcstructure": b"\x0a\x00\x00\x00\x08\x00\x00\x00TAG",
        "garbage.mcstructure": b"\xff" * 4096,
        "empty.mcstructure": b"",
        "huge.mcstructure": b"\x0a\x00\x00\x00" + b"\x08\x00\x00\x00" + b"A" * 64,
    }
    for name, data in bad_files.items():
        (tmp_path / name).write_bytes(data)
        for cmd in (["check", name], ["open", name], ["inspect", name], ["explain", name]):
            r = runner.invoke(main, cmd + ["--json"])
            assert r.exit_code in (0, 1), (cmd, name, r.exit_code, r.output)
            assert "Traceback" not in r.output, (cmd, name, r.output)
            if r.exit_code != 0:
                json.loads(r.output)  # structured error, not a crash
    # malformed recipe
    (tmp_path / "bad.json").write_text("{not json")
    r = runner.invoke(main, ["recipe", "apply", "bad.json", "--json"])
    assert r.exit_code != 0 and "Traceback" not in r.output


def test_offline_verify_no_network(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """All CLI paths must work with networking disabled (socket blocked)."""
    import socket
    monkeypatch.chdir(tmp_path)

    class _NoNet:
        def __init__(self, *a, **k):
            raise AssertionError("network access attempted")

    monkeypatch.setattr(socket, "create_connection", _NoNet)
    monkeypatch.setattr(socket, "socket", _NoNet)
    runner = CliRunner()
    (tmp_path / "barn.json").write_text((REPO / "examples" / "barn.json").read_text())
    steps = [
        ["new", "market-stall", "--json"],
        ["explain", "--json"],
        ["score", "--json"],
        ["export-bbmodel", "--out", "m.json", "--json"],
        ["export", "m.mcstructure", "--json"],
        ["render", "--out", "m.png", "--json"],
        ["recipe", "apply", "barn.json", "--out", "b.mcstructure", "--json"],
        ["validate-block", "minecraft:stone", "--json"],
        ["version", "--json"],
    ]
    for args in steps:
        r = runner.invoke(main, args)
        assert r.exit_code == 0, (args, r.output)


# ---------------- Phase 5: explain / remediation / versioned schema ----------------

def test_explain_ok_and_remediation():
    g = generate("lighthouse")
    rep = checks.check_structure(g)
    assert rep["ok"] is True
    rem = rep["remediation"]
    assert rem and rem[0]["problem"] == "none"


def test_explain_flags_and_remediates_failures(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    r = runner.invoke(main, ["new", "barn", "--out", "barn.mcstructure", "--json"])
    assert r.exit_code == 0, r.output
    # inject a floating block via batch
    ops = tmp_path / "ops.json"
    ops.write_text(json.dumps([
        {"op": "set", "x": 0, "y": 9, "z": 0, "block": "minecraft:gold_block"},
    ]))
    r = runner.invoke(main, ["batch", str(ops), "--json"])
    assert r.exit_code == 0, r.output
    # inject a bad-state cell directly (batch/recipe validate states, so write
    # through the model to simulate an untrusted file arriving on disk)
    from bedrock_forge.model import PaletteEntry
    g = mcstructure.load("barn.mcstructure")
    g.palette.append(PaletteEntry("minecraft:stone", {"bogus_state": 1}))
    g.set(1, 9, 1, g.palette[-1])
    mcstructure.dump(g, "barn.mcstructure")
    r = runner.invoke(main, ["explain", "barn.mcstructure", "--json"])
    assert r.exit_code == 0, r.output
    j = json.loads(r.output)
    probs = {x["problem"] for x in j["data"]["remediation"]}
    assert "floating_clusters" in probs
    assert "invalid_block_state" in probs
    assert all("remediation" in x for x in j["data"]["remediation"])


def test_versioned_schema_accepts_current_and_rejects_future(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    doc = json.loads((REPO / "examples" / "barn.json").read_text())
    (tmp_path / "cur.json").write_text(json.dumps({**doc, "version": 1}))
    doc["version"] = 999
    (tmp_path / "future.json").write_text(json.dumps(doc))
    runner = CliRunner()
    r = runner.invoke(main, ["recipe", "apply", "future.json", "--out", "x.mcstructure", "--json"])
    assert r.exit_code != 0, r.output  # unsupported schema version rejected
    if r.output.strip():
        j = json.loads(r.output)
        assert j["ok"] is False and "version" in j["error"]["message"].lower()
    assert not (tmp_path / "x.mcstructure").exists()
    # current version accepted
    r = runner.invoke(main, ["recipe", "apply", "cur.json", "--out", "ok.mcstructure", "--json"])
    assert r.exit_code == 0, r.output


def test_empty_and_degenerate_builds_structured():
    from bedrock_forge.model import VoxelGrid
    g = VoxelGrid.new((4, 4, 4))  # all air
    rep = checks.check_structure(g)
    # empty build explicitly flagged in remediation (read-only check stays ok)
    assert any(x["problem"] == "empty_build" for x in rep["remediation"])
    g1 = VoxelGrid.new((1, 1, 1))
    g1.set(0, 0, 0, "minecraft:stone")
    rep1 = checks.check_structure(g1)
    assert isinstance(rep1["ok"], bool)  # no crash on 1x1x1
    # thin sliver
    gs = VoxelGrid.new((1, 8, 1))
    for y in range(8):
        gs.set(0, y, 0, "minecraft:stone")
    assert checks.check_structure(gs)["ok"] is True


def test_mcp_forge_explain_tool_present_and_works(tmp_path: Path):
    import subprocess, sys, os, tempfile
    wd = Path(tempfile.mkdtemp())
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO / "src") + os.pathsep + env.get("PYTHONPATH", "")
    proc = subprocess.Popen([sys.executable, "-m", "bedrock_forge.mcp_server"],
                            cwd=wd, env=env, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, text=True)
    def send(obj):
        proc.stdin.write(json.dumps(obj) + "\n"); proc.stdin.flush()
        return json.loads(proc.stdout.readline())
    try:
        send({"jsonrpc": "2.0", "id": 0, "method": "initialize",
              "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                         "clientInfo": {"name": "t", "version": "0"}}})
        tools = send({"jsonrpc": "2.0", "id": 0, "method": "tools/list"})
        names = {t["name"] for t in tools["result"]["tools"]}
        assert "forge_explain" in names and len(names) == 31
        send({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
              "params": {"name": "forge_new",
                         "arguments": {"generator": "barn", "out": "b.mcstructure"}}})
        r = send({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                  "params": {"name": "forge_explain", "arguments": {"path": str(wd / "b.mcstructure")}}})
        data = json.loads(r["result"]["content"][0]["text"])
        assert data["ok"] is True and data["remediation"][0]["problem"] == "none"
    finally:
        proc.stdin.close(); proc.wait(timeout=30)
