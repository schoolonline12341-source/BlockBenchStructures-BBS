"""Golden snapshot tests (CLI-Anything `insta`-style, file-based).

Snapshots live in ``tests/snapshots/``. Regenerate with::

    UPDATE_SNAPSHOTS=1 python -m pytest tests/test_snapshots.py

CI runs without the env var, so any drift in `--help`, `--json` output, error
payloads, or the MCP ``tools/list`` hash fails the build.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

from bedrock_forge.cli import main
from bedrock_forge.mcp_server import TOOLS, handle_request, tools_list_hash

REPO_ROOT = Path(__file__).resolve().parents[1]
SNAP = REPO_ROOT / "tests" / "snapshots"
UPDATE = os.environ.get("UPDATE_SNAPSHOTS") == "1"

COMMANDS = ["version", "new", "export", "inspect", "render", "rotate", "mirror",
            "batch", "set", "fill", "status", "undo", "redo", "open", "save",
            "validate-block"]


def _write(name: str, content: str) -> None:
    SNAP.mkdir(parents=True, exist_ok=True)
    (SNAP / name).write_text(content, encoding="utf-8")


def _check(name: str, content: str) -> None:
    path = SNAP / name
    if UPDATE:
        _write(name, content)
        return
    assert path.exists(), f"missing snapshot {name}; run UPDATE_SNAPSHOTS=1 pytest tests/test_snapshots.py"
    assert path.read_text(encoding="utf-8") == content, (
        f"snapshot drift in {name} — if intentional, regenerate with UPDATE_SNAPSHOTS=1"
    )


@pytest.mark.parametrize("cmd", COMMANDS)
def test_help_snapshot(cmd: str):
    runner = CliRunner()
    r = runner.invoke(main, [cmd, "--help"])
    assert r.exit_code == 0
    _check(f"help_{cmd}.txt", r.output)


def test_group_help_snapshot():
    runner = CliRunner()
    r = runner.invoke(main, ["--help"])
    assert r.exit_code == 0
    _check("help_main.txt", r.output)


def test_version_json_contract_pinned(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    r = runner.invoke(main, ["version", "--json"])
    assert r.exit_code == 0
    payload = json.loads(r.output)
    # contract pin: exact key set (additions break the snapshot on purpose)
    _check("version_json.txt", json.dumps(payload, indent=2, sort_keys=True) + "\n")
    assert set(payload) == {"ok", "command", "data"}
    assert set(payload["data"]) == {"version", "bedrock_version", "generators"}


def test_error_payload_snapshot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    # missing session
    r = runner.invoke(main, ["inspect", "--json"])
    assert r.exit_code == 1
    _check("error_no_session.txt", r.output)
    # traversal
    r = runner.invoke(main, ["export", "../escape.mcstructure", "--json"])
    assert r.exit_code == 1
    _check("error_traversal.txt", r.output)
    # bad block
    r = runner.invoke(main, ["validate-block", "minecraft:nope", "--json"])
    assert r.exit_code == 1
    _check("error_bad_block.txt", r.output)


def test_mcp_tools_list_hash_snapshot():
    h = tools_list_hash()
    _check("mcp_tools_list.sha256", h + "\n")
    # the hash must be stable across processes: recompute from TOOLS
    raw = json.dumps(TOOLS, sort_keys=True, separators=(",", ":")).encode()
    assert hashlib.sha256(raw).hexdigest() == h
    # tools/list over JSON-RPC returns exactly TOOLS
    resp = handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert resp["result"]["tools"] == TOOLS


def test_mcp_tools_list_snapshot_file():
    _check("mcp_tools_list.json", json.dumps(TOOLS, indent=2, sort_keys=True) + "\n")


def test_subprocess_version_json_snapshot(tmp_path: Path):
    env = dict(**{k: v for k, v in os.environ.items()})
    env["PYTHONPATH"] = str(REPO_ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    cp = subprocess.run([sys.executable, "-m", "bedrock_forge.cli", "version", "--json"],
                        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60)
    assert cp.returncode == 0
    _check("subprocess_version_json.txt", cp.stdout)
