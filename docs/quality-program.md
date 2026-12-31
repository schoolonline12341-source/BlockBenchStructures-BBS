# Quality program: `forge score` and the bounded keep-or-revert loop (P2.5)

## Hard gates

`bedrock-forge score <build> [--json]` (MCP: `forge_score`) computes a 0–100
score and a set of **hard gates**. Any failed gate → `pass: false` and exit
code 1:

| gate | rule |
|---|---|
| `catalog_validation` | zero invalid block/state permutations vs the selected `--bedrock-version` catalog |
| `no_floating_clusters` | flood-fill floating clusters == 0 |
| `door_clearance` | every door has ≥2 clear blocks on an approach side |
| `connectors_valid` | every jigsaw/structure_block has valid NBT |
| `non_empty` | at least one block |
| `within_bounds` | each axis ≤ 512 |
| `palette_limit` | palette ≤ 1024 entries |

Score weights: validation 25, support/floating 25, doors 15, connectors 10,
enclosed-interior ratio 15, size/palette hygiene 10.

## Bounded keep-or-revert loop

1. Run `python tools/quality_gate.py` (or `bedrock-forge score` per build) over
   the curated builds in `examples/`.
2. Append the result row to `results.tsv` (build, pass, score, failed gates,
   commit, date).
3. **Keep-or-revert rule**: a change is kept only if every build's `pass` stays
   true and no score regresses by more than 2 points; otherwise revert the
   change and record the revert in `results.tsv`. The loop is bounded: at most
   10 consecutive candidate changes are evaluated per milestone, and the run
   stops early once all gates pass with score ≥ 90 on all builds.

## Release / CLI-Hub publish

The harness publishes to CLI-Hub (HKUDS/CLI-Anything `registry.json`) via the
ready-made entry in `cli-hub/registry-entry.json` — see `cli-hub/PUBLISH.md`
for the exact PR contents and the post-merge verification (`cli-hub install
bedrock-forge`).
