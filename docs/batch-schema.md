# Batch operation schema

`forge batch ops.json` (CLI), the REPL, and the MCP `forge_batch` tool all share
**one executor** (`bedrock_forge.session.Session.apply_batch`), so semantics
cannot drift. A batch file is a JSON array of operation objects. Every op is
validated against the typed schema **before** any mutation; execution runs on a
clone, and any failure rolls the whole batch back unchanged (`op_index` in the
error tells you which op failed). `--dry-run` / `dry_run: true` validates and
reports without writing.

Common fields: `op` (string, required). Unknown fields are rejected
(`unknown_field`). Unknown ops are rejected (`unknown_op`).

## Ops

### `set` — set one cell
```json
{"op": "set", "x": 3, "y": 2, "z": 4, "block": "minecraft:oak_log",
 "states": {"pillar_axis": "y"}, "layer": "primary"}
```
- `x`, `y`, `z`: int, required, must be in bounds (`out_of_bounds` otherwise)
- `block`: string block ID or `null` for structure void, optional (validated
  against the catalog when present)
- `states`: object of state key → value, optional
- `layer`: `"primary"` (default) or `"secondary"`

### `fill` — fill an axis-aligned box
```json
{"op": "fill", "min": [0, 0, 0], "max": [5, 0, 5], "block": "minecraft:stone", "states": {}}
```
- `min`, `max`: `[x, y, z]` int triples, required (inclusive, order-normalized)
- `block`, `states` as in `set`

### `replace` — replace one block ID with another inside a region
```json
{"op": "replace", "min": [0, 0, 0], "max": [9, 9, 9], "old": "minecraft:dirt", "new": "minecraft:stone", "states": {}}
```

### `rotate` — rotate the whole structure
```json
{"op": "rotate", "kind": "rot90"}
```
- `kind`: `rot90` (default), `rot180`, `rot270`, `transpose`

### `mirror` — mirror the whole structure
```json
{"op": "mirror", "kind": "mirror_x"}
```
- `kind`: `mirror_x` (default) or `mirror_z`

### `resize` — replace the grid dimensions (recipes: use as first step)
```json
{"op": "resize", "size": [64, 32, 64], "fill": -1}
```
- `size`: 3 ints, each 1..512. The grid is replaced (documented; intended for
  the start of a recipe before content exists).

## Response

```json
{"applied": 2, "dry_run": false, "size": [46, 29, 38], "palette_count": 48}
```

## Tests

- `tests/test_harness_subprocess.py::test_batch_50_ops_dry_run_and_atomic_rollback` —
  ≥50-op batch with `--dry-run`, real apply, and mid-batch rollback (op_index 49
  out of bounds → session unchanged).
- `tests/test_cli_session_mcp.py::test_session_undo_redo_and_atomic_batch_50_ops`.
