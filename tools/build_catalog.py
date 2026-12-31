#!/usr/bin/env python3
"""Build the committed Bedrock block/state catalog from PrismarineJS minecraft-data.

Primary data source: PrismarineJS/minecraft-data (Bedrock 1.26.70), which is
generated from real Bedrock Dedicated Server builds. See docs/REFERENCES.md.

Usage:
    python tools/build_catalog.py [--bedrock-version 1.26.70] [--out src/bedrock_forge/catalog.json]

Downloads blockStates.json + blocks.json via the GitHub API (raw) and writes a
compact derived catalog: for each block, the set of valid state names and the
valid values per state. The derived file is committed so a fresh clone builds
offline. No Mojang assets are vendored — only factual block/state identifiers
and value domains.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

REPO = "PrismarineJS/minecraft-data"


def fetch_raw(version: str, name: str) -> bytes:
    url = f"https://api.github.com/repos/{REPO}/contents/data/bedrock/{version}/{name}"
    req = urllib.request.Request(
        url, headers={"User-Agent": "bedrock-forge-catalog", "Accept": "application/vnd.github.raw"}
    )
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read()


def build(version: str) -> dict:
    states_raw = json.loads(fetch_raw(version, "blockStates.json"))
    blocks_raw = json.loads(fetch_raw(version, "blocks.json"))

    # Group permutations by block name
    by_block: dict[str, list[dict]] = {}
    for entry in states_raw:
        by_block.setdefault(entry["name"], []).append(entry)

    blocks: dict[str, dict] = {}
    for block in blocks_raw:
        name = block["name"]
        perms = by_block.get(name, [])
        # Collect state domains
        domains: dict[str, dict] = {}
        for perm in perms:
            for sname, sinfo in (perm.get("states") or {}).items():
                d = domains.setdefault(sname, {"type": sinfo["type"], "values": set()})
                # type should be consistent; keep first
                d["values"].add(sinfo["value"])
        # Default permutation: the one matching blocks.json defaultState if possible.
        # minecraft-data blocks.json defaultState is a global state id, not directly
        # mappable here; use the first permutation sorted deterministically.
        default_states: dict = {}
        if perms:
            # Prefer a permutation with minimal states (usually the default)
            perms_sorted = sorted(perms, key=lambda p: (len(p.get("states") or {}), json.dumps(p.get("states") or {}, sort_keys=True)))
            default_states = perms_sorted[0].get("states") or {}
        # Serialize domains with sorted values
        states_out: dict[str, dict] = {}
        for sname in sorted(domains):
            d = domains[sname]
            vals = sorted(d["values"], key=lambda v: (str(type(v)), str(v)))
            states_out[sname] = {"type": d["type"], "values": vals}
        blocks[f"minecraft:{name}"] = {
            "id": block.get("id"),
            "displayName": block.get("displayName", name),
            "states": states_out,
            "default": {k: v["value"] for k, v in sorted(default_states.items())},
            "permutations": len(perms),
        }

    return {
        "bedrock_version": version,
        "source": f"{REPO} data/bedrock/{version}/blockStates.json + blocks.json",
        "generated_by": "tools/build_catalog.py",
        "blocks": blocks,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bedrock-version", default="1.26.70")
    ap.add_argument("--out", default="src/bedrock_forge/catalog.json")
    args = ap.parse_args()
    catalog = build(args.bedrock_version)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(catalog, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {out} ({out.stat().st_size} bytes, {len(catalog['blocks'])} blocks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
