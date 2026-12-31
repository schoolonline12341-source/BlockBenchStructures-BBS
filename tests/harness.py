"""Subprocess test harness for Bedrock Forge (CLI-Anything ``TestCLISubprocess``).

``_resolve_cli()`` locates the real CLI entry point: the installed
``cli-anything-bedrock-forge`` / ``bedrock-forge`` script when present, else
``[sys.executable, "-m", "bedrock_forge.cli"]`` with ``PYTHONPATH=src`` so
tests also run from a bare source checkout.

``TestCLISubprocess`` runs the CLI in a real subprocess with a real working
directory (``cwd``), so file E2E (generate -> edit -> export -> inspect ->
render) exercises the same code path an external agent would.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def _resolve_cli() -> list[str]:
    """Resolve the CLI command: installed entry point first, else python -m."""
    for name in ("cli-anything-bedrock-forge", "bedrock-forge", "forge"):
        exe = shutil.which(name)
        if exe:
            return [exe]
    env_pythonpath = str(REPO_ROOT / "src")
    return [sys.executable, "-m", "bedrock_forge.cli"]


def _cli_env() -> dict:
    env = dict(os.environ)
    src = str(REPO_ROOT / "src")
    env["PYTHONPATH"] = src + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    return env


class TestCLISubprocess:
    """Run the Bedrock Forge CLI in a subprocess and parse its JSON output."""

    __test__ = False  # helper class, not a pytest test case

    def __init__(self, cwd: Path):
        self.cwd = Path(cwd)
        self.cli = _resolve_cli()

    def run(self, args: list[str], timeout: float = 120.0) -> subprocess.CompletedProcess:
        return subprocess.run(
            self.cli + args,
            cwd=self.cwd,
            env=_cli_env(),
            capture_output=True,
            text=True,
            timeout=timeout,
        )

    def run_json(self, args: list[str], expect_ok: bool = True,
                 timeout: float = 120.0) -> dict:
        cp = self.run(args + ["--json"], timeout=timeout)
        assert cp.returncode == (0 if expect_ok else 1), (
            f"exit {cp.returncode}: stdout={cp.stdout!r} stderr={cp.stderr!r}"
        )
        line = cp.stdout.strip().splitlines()[-1]
        payload = json.loads(line)
        assert payload["ok"] is expect_ok, payload
        return payload

    def run_repl(self, lines: list[str], timeout: float = 120.0) -> subprocess.CompletedProcess:
        """Feed lines to the interactive REPL (bare invocation, stdin)."""
        cp = subprocess.run(
            self.cli,
            cwd=self.cwd,
            env=_cli_env(),
            input="\n".join(lines) + "\nquit\n",
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return cp
