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
- `forge new barn --width 22 --depth 12 --json` — 21 deterministic generators (barn, lighthouse, market-stall, stair-run, …); params bounds-checked (width/depth 8–256, stories 1–8).
- `forge recipe apply examples/lighthouse.json --out lighthouse.mcstructure --json` — apply a versioned JSON recipe.
- `forge check --json` / `forge explain --json` — full structural check; `explain` adds remediation suggestions (also MCP `forge_explain`).
- `forge import-schem in.schem --out out.mcstructure --json` — Sponge v2/v3 .schem import; `forge export-bbmodel --out model.json --json` — Blockbench export.
- `forge align/distribute/rotate-region/mirror-region/join/crop/trim-air/pad/offset … --json` — Phase 2 structural ops.
- `forge select/copy/paste/duplicate/move/cut/erase … --json` + `forge layers …` — Phase 1 editor ops (31 MCP tools total).
- Bare `forge` starts a REPL that runs the same command tree line by line.
