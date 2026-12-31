# Generators, recipes, checks, and format interop (P2.2)

## Generators

17 deterministic (`--seed`) generators, all registered in
`bedrock_forge.generators.GENERATORS` and all passing catalog validation with
zero floating clusters:

`medieval-house` (a composition of the parts below — never a hardcoded
special case; `--style timberframe|stone|plaster` selects the wall infill),
plus the standalone parts/generators `foundation`, `timber-frame`,
`wall-windowed`, `doorway`, `gable-roof`, `hip-roof`, `dormer`, `overhang`,
`balcony`, `chimney`, `window-box`, `lantern`, `fence-run`, `path`,
`terrain-pad`, `detail-pass`.

```bash
bedrock-forge new medieval-house --width 46 --depth 38 --stories 3 --seed 42 --style timberframe
bedrock-forge new gable-roof --width 22 --depth 14 --seed 7
```

Shared parts live in `bedrock_forge/generators/parts.py`.

## Recipes

`recipe apply R.json [--out S.mcstructure] [--dry-run]`, `recipe export R.json`,
`recipe from-build [session] --out R.json`. Format: `docs/recipe-format.md`;
curated examples: `examples/medieval_house.json`, `examples/watchtower.json`,
`examples/cottage.json`. Every step runs through the same single batch
executor as the CLI/REPL/MCP, so semantics cannot drift.

## Structural checks

`bedrock-forge check [PATH] [--json]` reports bounds, block histogram,
floating clusters (flood fill), door/entry clearance (>= 2 clear blocks on an
approach side of every door plane), and enclosed-interior flood fill; exit
code is non-zero when `ok` is false. `checks.compare(a, b)` gives block counts,
per-layer silhouette and material diffs. `forge_check` (MCP) returns the same
report.

## Format interop

- `bedrock-forge import-schem IN.schem --out OUT.mcstructure` — Sponge v2/v3
  (big-endian Java NBT) with a Java→Bedrock name/state mapping; unknown or
  invalid Bedrock permutations are dropped and counted, never fatal.
- `bedrock-forge export-bbmodel [PATH] --out model.json` — Bedrock geometry
  1.16.0-style JSON (unit-cube placeholder per palette entry) suitable as a
  Blockbench `.bbmodel` starting point. Export-only; no Mojang assets.

## Inspect for text-only agents

`bedrock-forge inspect [--layer Y] [--json]` prints the ASCII layer, palette
legend, bounding box, floating-cluster count, validation errors, and
jigsaw/structure_block connector positions/directions (block-entity NBT is
preserved through transforms).

## Phase 3 additions (2026-12-31)

- 4 new composable generators: `barn`, `lighthouse`, `market-stall`
  (`generators/buildings.py`, compositions of shared parts + build ops) and
  `stair-run` (parameterized stair flight). All deterministic per `seed`,
  bounds-checked, and pass the structural gates (0 floating clusters, door
  clearance clean).
- Parameter bounds enforced in `generate()` **before** any file is
  written: `width`/`depth` in [8, 256], `stories` in [1, 8]; violations raise
  a structured error (`new --json` -> `{"ok": false, "error": ...}`, exit 1,
  nothing written).
- 3 new curated machine-readable example recipes beyond the showcase:
  `examples/barn.json` (93.64), `examples/lighthouse.json` (100.0),
  `examples/market_stall.json` (100.0), each with a rendered
  `examples/<name>_iso.png` and a `results.tsv` row from
  `tools/quality_gate.py` (BUILDS now covers all six examples).
