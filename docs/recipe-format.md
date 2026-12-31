# Recipe format (declarative builds)

A recipe is a JSON document describing a structure as a composition of
generators and batch ops. `recipe apply recipe.json` builds it deterministically
from `seed`; `recipe export` writes the resulting `.mcstructure`;
`recipe from-build` records the current session as a recipe.

```json
{
  "name": "medieval-house",
  "version": 1,
  "bedrock_version": "1.26.70",
  "seed": 42,
  "steps": [
    {"generator": "medieval-house", "width": 46, "depth": 38, "stories": 3},
    {"op": "set", "x": 5, "y": 2, "z": 6, "block": "minecraft:lantern", "states": {"hanging": true}},
    {"op": "fill", "min": [0, 0, 0], "max": [45, 0, 37], "block": "minecraft:grass_block"},
    {"op": "rotate", "kind": "rot90"}
  ],
  "export": {"path": "house.mcstructure", "format_version": 2, "compression": 1}
}
```

## Fields

- `name` (string, required), `version` (int, default 1), `bedrock_version`
  (string, default `1.26.70`), `seed` (int, default 42) — the seed makes every
  step deterministic.
- `steps` (array, required): each step is either a generator invocation
  (`{"generator": ..., ...generator args...}`) or a batch op (see
  `docs/batch-schema.md`). Steps run in order through the same single executor
  as the CLI/REPL/MCP; the whole recipe is atomic (any failure → nothing is
  written).
- `export` (optional): `{"path", "format_version" (1|2, default 2),
  "compression" (0|1, default 1)}` — where `recipe apply` writes the result.

## Curated examples

`examples/medieval_house.json`, `examples/watchtower.json`,
`examples/cottage.json` (shipped with the repo).

## Validation

Recipes are schema-validated (unknown fields rejected) before any step runs;
a failing step reports `step_index` and the underlying structured error.
