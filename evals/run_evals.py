#!/usr/bin/env python3
"""Run the deterministic agent-style eval tasks against a real MCP stdio server.

Spawns ``python -m bedrock_forge.mcp_server`` in a temp workspace, performs
initialize + tools/list, then executes every task's tool calls in order and
checks the expect predicates. Writes ``evals/results.json`` and exits non-zero
on any failure — this gates CLI/MCP surface changes in CI.

Usage: python3 evals/run_evals.py [--keep]
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
TASKS = json.loads((Path(__file__).parent / "tasks.json").read_text())


def _send(proc: subprocess.Popen, req: dict) -> dict:
    assert proc.stdin and proc.stdout
    proc.stdin.write(json.dumps(req) + "\n")
    proc.stdin.flush()
    line = proc.stdout.readline()
    if not line:
        raise RuntimeError("MCP server died: " + (proc.stderr.read() if proc.stderr else ""))
    return json.loads(line)


def _check(expect: dict, resp: dict, workdir: Path) -> list[str]:
    errors = []
    if "rpc_error" in expect:
        if resp.get("error", {}).get("code") != expect["rpc_error"]:
            errors.append(f"expected rpc_error {expect['rpc_error']}, got {resp}")
        if "data_code" in expect:
            dc = resp.get("error", {}).get("data", {}).get("code")
            if dc != expect["data_code"]:
                errors.append(f"expected data code {expect['data_code']}, got {dc}")
    else:
        if "error" in resp:
            # structured tool error: check the app code in error.data.code
            err = resp["error"]
            want_code = expect.get("error_code")
            got = err.get("data", {}).get("code") if isinstance(err.get("data"), dict) else err.get("code")
            if want_code is not None and got == want_code:
                return errors  # expected structured error, matched
            errors.append(f"unexpected error: {err}")
            return errors
        result = json.loads(resp["result"]["content"][0]["text"])
        for key, want in expect.items():
            if key == "file_exists":
                if not (workdir / want).exists():
                    errors.append(f"expected file {want} to exist")
            elif key == "file_absent":
                if (workdir / want).exists():
                    errors.append(f"expected file {want} to NOT exist")
            elif key.endswith("_gt"):
                k = key[:-3]
                if not (result.get(k, 0) > want):
                    errors.append(f"{k}={result.get(k)} not > {want}")
            elif key.endswith("_gte"):
                k = key[:-4]
                if not (result.get(k, 0) >= want):
                    errors.append(f"{k}={result.get(k)} not >= {want}")
            elif key == "swapped":
                if result["out_size"] != [result["in_size"][2], result["in_size"][1], result["in_size"][0]]:
                    errors.append(f"sizes not swapped: {result}")
            elif key == "has_bounding_box":
                if result.get("bounding_box") is None:
                    errors.append("bounding_box missing")
            elif key == "error_code":
                err = result.get("error", {})
                # MCP tool errors carry the app code in error.data.code
                got = err.get("data", {}).get("code") if isinstance(err.get("data"), dict) else err.get("code")
                if got != want:
                    errors.append(f"error code {err} (data.code={got}) != {want}")
            elif "." in key:
                node = result
                for part in key.split("."):
                    node = node.get(part) if isinstance(node, dict) else None
                if node != want:
                    errors.append(f"{key}: got {node!r}, want {want!r}")
            else:
                if result.get(key) != want:
                    errors.append(f"{key}: got {result.get(key)!r}, want {want!r}")
    return errors


def main() -> int:
    workdir = Path(tempfile.mkdtemp(prefix="bf-evals-"))
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    proc = subprocess.Popen(
        [sys.executable, "-m", "bedrock_forge.mcp_server"],
        cwd=workdir, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True,
    )
    results = []
    failures = 0
    try:
        init = _send(proc, {"jsonrpc": "2.0", "id": 0, "method": "initialize",
                            "params": {"protocolVersion": "2024-11-05",
                                       "capabilities": {}, "clientInfo": {"name": "eval", "version": "0"}}})
        assert "result" in init, init
        tools = _send(proc, {"jsonrpc": "2.0", "id": 0, "method": "tools/list"})
        tool_names = {t["name"] for t in tools["result"]["tools"]}
        assert len(tool_names) == 31, tool_names  # M5: 12; Phase 1: +10 editor; Phase 2: +8 structural; Phase 5: +forge_explain

        rid = 1
        for task in TASKS["tasks"]:
            task_errors: list[str] = []
            for call in task["calls"]:
                resp = _send(proc, {"jsonrpc": "2.0", "id": rid, "method": "tools/call",
                                    "params": {"name": call["tool"], "arguments": call["args"]}})
                rid += 1
                task_errors += [f"[{call['tool']}] {e}" for e in _check(call.get("expect", {}), resp, workdir)]
            ok = not task_errors
            failures += 0 if ok else 1
            results.append({"id": task["id"], "ok": ok, "errors": task_errors})
            print(f"{'PASS' if ok else 'FAIL'}  {task['id']}" + ("" if ok else "\n      " + "\n      ".join(task_errors)))
    finally:
        proc.stdin.close()  # type: ignore[union-attr]
        proc.wait(timeout=30)
    out = Path(__file__).parent / "results.json"
    # Committed artifact must be reproducible: the random temp workdir is
    # intentionally excluded from the tracked results file.
    out.write_text(json.dumps({"results": results,
                               "failures": failures}, indent=2))
    print(f"\n{len(results) - failures}/{len(results)} eval tasks passed; results -> {out}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
