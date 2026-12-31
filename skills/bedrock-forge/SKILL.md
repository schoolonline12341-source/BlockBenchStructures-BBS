---
name: bedrock-forge
description: Create, edit, validate, inspect, and render Minecraft Bedrock .mcstructure files headlessly via CLI, REPL, or MCP.
---

# Bedrock Forge Skill

Use `cli-anything-bedrock-forge` (or `bedrock-forge` / `forge`) with `--json` on
every command for structured agent output:

- `forge version --json` — check tool and Bedrock catalog version (`1.26.70`).
- `forge new medieval-house --width 46 --depth 38 --stories 3 --seed 42 --json` — generate a structure into the active session.
- `forge set 3 2 4 minecraft:oak_log pillar_axis=y --json` — set one cell (atomic, undoable).
- `forge fill 0 0 0 5 0 5 minecraft:stone --json` — fill a box.
- `forge batch ops.json --dry-run --json` — simulate an atomic batch before applying; any failing op rolls the whole batch back.
- `forge undo --json` / `forge redo --json` / `forge status --json` — session history.
- `forge export out.mcstructure --format-version 2 --compression 1 --json` — export `.mcstructure` (v1/v2).
- `forge inspect out.mcstructure --json` — validate against the Bedrock catalog and check floating clusters.
- `forge inspect out.mcstructure --layer 2` — print an ASCII horizontal slice.
- `forge render out.mcstructure --out preview.png --json` — render a headless isometric PNG.
- `forge rotate --kind rot90 --json` / `forge mirror --axis z --json` — transform with directional-state rotation.
- `forge validate-block minecraft:oak_log --state pillar_axis=y --json` — validate a block ID and states.
- Bare `forge` starts a REPL that runs the same command tree line by line.
