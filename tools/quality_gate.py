#!/usr/bin/env python3
"""Run `forge score` over the curated example builds and append results.tsv.

Bounded keep-or-revert loop driver (docs/quality-program.md): evaluates every
example recipe, requires all hard gates to pass, and appends one TSV row per
build. Exit code 1 if any build fails a gate.
"""

from __future__ import annotations

import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
BUILDS = ["medieval_house", "watchtower", "cottage", "barn", "lighthouse", "market_stall"]


def main() -> int:
    import json
    tsv = REPO / "results.tsv"
    header = "build\tpass\tscore\tfailed_gates\tcommit\tdate\n"
    if not tsv.exists():
        tsv.write_text(header, encoding="utf-8")
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"],
                            capture_output=True, text=True, cwd=REPO).stdout.strip() or "unknown"
    # Provenance guard: rows are stamped with HEAD, so the tree must be clean —
    # otherwise the stamp could reference a commit that lacks the examples.
    dirty = subprocess.run(["git", "status", "--porcelain"],
                           capture_output=True, text=True, cwd=REPO).stdout.strip()
    if dirty:
        print("ERROR: working tree is dirty; commit first so results.tsv rows are "
              f"stamped with a commit that actually contains the files:\n{dirty}")
        return 2
    today = datetime.now(timezone.utc).date().isoformat()
    rc = 0
    for b in BUILDS:
        recipe = REPO / "examples" / f"{b}.json"
        out = REPO / ".quality" / f"{b}.mcstructure"
        out.parent.mkdir(exist_ok=True)
        # Never score a stale artifact: remove any previous output first.
        if out.exists():
            out.unlink()
        env_path = str(REPO / "src")
        import os
        env = dict(os.environ, PYTHONPATH=env_path + os.pathsep + os.environ.get("PYTHONPATH", ""))
        cli = [sys.executable, "-m", "bedrock_forge.cli", "recipe", "apply", str(recipe),
               "--out", str(out), "--json"]
        r = subprocess.run(cli, capture_output=True, text=True, cwd=REPO, env=env, timeout=300)
        if r.returncode != 0 or not out.exists():
            print(f"FAIL {b}: recipe apply failed (rc={r.returncode}): {r.stdout}{r.stderr}")
            rc = 1
            continue
        s = subprocess.run([sys.executable, "-m", "bedrock_forge.cli", "score", str(out), "--json"],
                           capture_output=True, text=True, cwd=REPO, env=env, timeout=300)
        if s.returncode != 0:
            print(f"FAIL {b}: score command rc={s.returncode}: {s.stdout}{s.stderr}")
            rc = 1
            continue
        try:
            d = json.loads(s.stdout)["data"]
        except Exception:
            print(f"FAIL {b}: score command error: {s.stdout}{s.stderr}")
            rc = 1
            continue
        failed = ",".join(k for k, v in d["gates"].items() if not v) or "-"
        row = f"{b}\t{str(d['pass']).lower()}\t{d['score']}\t{failed}\t{commit}\t{today}\n"
        with tsv.open("a", encoding="utf-8") as f:
            f.write(row)
        print(f"{'PASS' if d['pass'] else 'FAIL'} {b}: score={d['score']} failed={failed}")
        if not d["pass"]:
            rc = 1
    print(f"results -> {tsv}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
