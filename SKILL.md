---
name: bedrock-forge
description: Create, edit, validate, inspect, and render Minecraft Bedrock .mcstructure files headlessly via CLI, REPL, or MCP.
---

# Bedrock Forge Skill

Use `cli-anything-bedrock-forge` (or `forge`) with `--json` for structured agent output:

- `forge version --json` — check tool and Bedrock catalog version (`1.26.70`).
- `forge new medieval-house --width 46 --depth 38 --stories 3 --seed 42 --json` — generate a structure.
- `forge export out.mcstructure --format-version 2 --json` — export `.mcstructure` (v1/v2, optional `--compression 1`).
- `forge inspect out.mcstructure --json` — validate against the Bedrock catalog and check floating clusters.
- `forge inspect out.mcstructure --layer 2` — print an ASCII horizontal slice.
- `forge render out.mcstructure --out preview.png --json` — render a headless isometric PNG.
- `forge validate-block minecraft:oak_log --state pillar_axis=y --json` — validate a block ID and states.
- `forge batch ops.json --dry-run --json` — simulate atomic batch edits before applying.
