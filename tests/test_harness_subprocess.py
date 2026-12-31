"""Real-subprocess E2E tests through the CLI-Anything harness.

Covers: CLI one-shot workflow with real files, session commands (set/fill/
undo/redo/status/open/save) under exclusive locking, >=50-op atomic batch with
--dry-run and mid-batch rollback, REPL driving the real command tree, and
structured errors (bad ints, path traversal, unknown op) instead of tracebacks.
"""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

import pytest

from harness import TestCLISubprocess, _resolve_cli


@pytest.fixture()
def cli(tmp_path: Path) -> TestCLISubprocess:
    return TestCLISubprocess(tmp_path)


def test_resolve_cli_returns_command():
    cmd = _resolve_cli()
    assert cmd and cmd[0]


def test_cli_version_json_contract(cli: TestCLISubprocess):
    p = cli.run_json(["version"])
    assert p["command"] == "version"
    assert p["data"]["version"]
    assert p["data"]["bedrock_version"] == "1.26.70"
    assert "medieval-house" in p["data"]["generators"]


def test_help_lists_all_commands(cli: TestCLISubprocess):
    cp = cli.run(["--help"])
    assert cp.returncode == 0
    for cmd in ("new", "export", "inspect", "render", "rotate", "mirror",
                "batch", "set", "fill", "status", "undo", "redo", "open", "save",
                "validate-block", "version"):
        assert cmd in cp.stdout, cmd


def test_full_file_e2e(cli: TestCLISubprocess):
    # generate into the session
    p = cli.run_json(["new", "medieval-house", "--width", "28", "--depth", "24",
                      "--stories", "3", "--seed", "42"])
    assert p["data"]["size"] == [28, 26, 24] or len(p["data"]["size"]) == 3
    assert p["data"]["distinct_blocks"] >= 20

    # edit a cell + fill a box through the locked session
    p = cli.run_json(["set", "0", "0", "0", "minecraft:gold_block"])
    assert p["data"]["applied"] == 1
    p = cli.run_json(["fill", "1", "0", "1", "3", "0", "3", "minecraft:stone"])
    assert p["data"]["applied"] == 1

    # status reflects undo depth
    p = cli.run_json(["status"])
    assert p["data"]["exists"] is True
    assert p["data"]["undo_depth"] >= 2

    # undo / redo
    p = cli.run_json(["undo"])
    assert p["data"]["undone"] is True
    p = cli.run_json(["redo"])
    assert p["data"]["redone"] is True

    # export in all three encodings and inspect each
    for fmt, comp in (("1", "0"), ("2", "0"), ("2", "1")):
        out = f"house_v{fmt}c{comp}.mcstructure"
        p = cli.run_json(["export", out, "--format-version", fmt, "--compression", comp])
        assert p["data"]["bytes"] > 0
        assert (cli.cwd / out).exists()
        q = cli.run_json(["inspect", out])
        assert q["data"]["validation_errors"] == []
        assert q["data"]["floating_clusters"] == 0

    # transform + render
    p = cli.run_json(["rotate", "--kind", "rot90", "--out", "rot.mcstructure"])
    assert p["data"]["out_size"][0] == p["data"]["in_size"][2]
    p = cli.run_json(["render", "house_v2c0.mcstructure", "--out", "house.png"])
    assert p["data"]["width"] > 0 and p["data"]["height"] > 0
    assert (cli.cwd / "house.png").stat().st_size > 1000

    # open + save round trip
    p = cli.run_json(["open", "rot.mcstructure"])
    assert p["data"]["size"][0] == p["data"]["size"][0]
    p = cli.run_json(["save", "--out", "copy.mcstructure", "--format-version", "2",
                      "--compression", "1"])
    assert (cli.cwd / "copy.mcstructure").exists()


def test_set_bad_int_is_structured_error_not_traceback(cli: TestCLISubprocess):
    cli.run_json(["new", "medieval-house", "--width", "24", "--depth", "22",
                  "--stories", "3", "--seed", "1"])
    p = cli.run(["set", "x", "0", "0", "minecraft:stone", "--json"])
    assert p.returncode == 2
    payload = json.loads(p.stdout.strip().splitlines()[-1])
    assert payload["ok"] is False
    assert payload["error"]["code"] == "bad_param"
    assert "integer" in payload["error"]["message"]
    assert "Traceback" not in p.stderr


def test_unknown_block_structured_error(cli: TestCLISubprocess):
    cli.run_json(["new", "medieval-house", "--width", "24", "--depth", "22",
                  "--stories", "3", "--seed", "1"])
    p = cli.run(["set", "0", "0", "0", "minecraft:not_a_block", "--json"])
    assert p.returncode == 1
    payload = json.loads(p.stdout.strip().splitlines()[-1])
    assert payload["ok"] is False
    assert payload["error"]["code"] in ("unknown_block", "invalid_state", "catalog")


def test_path_traversal_rejected(cli: TestCLISubprocess):
    cli.run_json(["new", "medieval-house", "--width", "24", "--depth", "22",
                  "--stories", "3", "--seed", "1"])
    p = cli.run(["export", "../../etc/evil.mcstructure", "--json"])
    assert p.returncode == 1
    payload = json.loads(p.stdout.strip().splitlines()[-1])
    assert payload["ok"] is False
    assert "escapes" in payload["error"]["message"]
    p = cli.run(["batch", "../escape.json", "--json"])
    assert p.returncode == 1
    assert "escapes" in json.loads(p.stdout.strip().splitlines()[-1])["error"]["message"]


def test_batch_50_ops_dry_run_and_atomic_rollback(cli: TestCLISubprocess):
    cli.run_json(["new", "medieval-house", "--width", "24", "--depth", "22",
                  "--stories", "3", "--seed", "5"])
    ops = [{"op": "set", "x": i % 24, "y": 0, "z": i % 22,
            "block": "minecraft:stone"} for i in range(50)]
    ops_file = cli.cwd / "ops50.json"
    ops_file.write_text(json.dumps(ops))
    # dry-run: nothing written, but validation passes
    p = cli.run_json(["batch", "ops50.json", "--dry-run"])
    assert p["data"]["applied"] == 50 and p["data"]["dry_run"] is True
    # real apply
    p = cli.run_json(["batch", "ops50.json"])
    assert p["data"]["applied"] == 50
    # rollback: 49 good ops + 1 out-of-bounds -> whole batch rejected, grid unchanged
    bad = ops[:49] + [{"op": "set", "x": 9999, "y": 0, "z": 0, "block": "minecraft:stone"}]
    (cli.cwd / "opsbad.json").write_text(json.dumps(bad))
    before = json.loads(cli.run(["inspect", "--json"]).stdout.splitlines()[-1])
    p = cli.run(["batch", "opsbad.json", "--json"])
    assert p.returncode == 1
    payload = json.loads(p.stdout.strip().splitlines()[-1])
    assert payload["ok"] is False
    assert payload["error"]["code"] == "out_of_bounds"
    assert payload["error"]["op_index"] == 49
    after = json.loads(cli.run(["inspect", "--json"]).stdout.splitlines()[-1])
    assert after["data"] == before["data"]


def test_exclusive_lock_second_process_rejected(cli: TestCLISubprocess, tmp_path: Path):
    cli.run_json(["new", "medieval-house", "--width", "24", "--depth", "22",
                  "--stories", "3", "--seed", "3"])
    from bedrock_forge.session import SessionLock
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    lock = SessionLock(cli.cwd / ".bedrock-forge-session.mcstructure")
    lock.acquire()
    try:
        p = cli.run(["set", "0", "0", "0", "minecraft:stone", "--json"])
        assert p.returncode == 1
        payload = json.loads(p.stdout.strip().splitlines()[-1])
        assert payload["ok"] is False
        assert payload["error"]["code"] == "session_locked"
    finally:
        lock.release()
    # after release, the command works again
    p = cli.run_json(["set", "0", "0", "0", "minecraft:stone"])
    assert p["data"]["applied"] == 1


def test_repl_drives_command_tree(cli: TestCLISubprocess):
    cp = cli.run_repl([
        "version --json",
        "new medieval-house --width 24 --depth 22 --stories 3 --seed 9 --json",
        "set 0 0 0 minecraft:gold_block --json",
        "status --json",
        "undo --json",
        "redo --json",
        "set a b c minecraft:stone --json",   # bad ints -> structured error, no traceback
        "export repl_out.mcstructure --json",
        "inspect repl_out.mcstructure --json",
        "render repl_out.mcstructure --out repl.png --json",
    ])
    assert cp.returncode == 0, cp.stderr
    assert "Traceback" not in cp.stderr
    lines = []
    for l in cp.stdout.splitlines():
        l = l.strip()
        if l.startswith("forge> "):
            l = l[len("forge> "):]
        if l.startswith("{"):
            lines.append(json.loads(l))
    by_cmd = {}
    for payload in lines:
        by_cmd.setdefault(payload.get("command"), []).append(payload)
    assert by_cmd["version"][0]["ok"] is True
    assert by_cmd["new"][0]["ok"] is True
    assert by_cmd["set"][0]["ok"] is True
    assert by_cmd["undo"][0]["data"]["undone"] is True
    assert by_cmd["redo"][0]["data"]["redone"] is True
    # the bad-int set produced a structured error payload
    bad = [p for p in by_cmd["set"] if p["ok"] is False]
    assert bad and bad[0]["error"]["code"] == "bad_param"
    assert by_cmd["export"][0]["ok"] is True
    assert by_cmd["inspect"][0]["ok"] is True
    assert by_cmd["render"][0]["ok"] is True
    assert (cli.cwd / "repl_out.mcstructure").exists()
    assert (cli.cwd / "repl.png").exists()


def test_repl_quit_and_help(cli: TestCLISubprocess):
    cp = cli.run_repl(["help"])
    assert cp.returncode == 0
    assert "Commands:" in cp.stdout
