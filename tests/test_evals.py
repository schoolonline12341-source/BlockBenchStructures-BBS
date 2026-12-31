"""Pytest gate for the evals: runs evals/run_evals.py as a subprocess."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_evals_all_pass():
    cp = subprocess.run([sys.executable, str(REPO_ROOT / "evals" / "run_evals.py")],
                        capture_output=True, text=True, timeout=600, cwd=REPO_ROOT)
    assert cp.returncode == 0, cp.stdout + cp.stderr
    assert re.search(r"\d+/\d+ eval tasks passed", cp.stdout), cp.stdout
