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

## Phase 1 editor ops (selections, clipboard, layers)

These share the same atomic executor; grid-mutating ops are rejected with
`layer_locked` while the active layer is locked (see `docs/editor.md`).

```json
{"op": "select-box", "min": [2,2,2], "max": [5,5,5], "add": false}
{"op": "select-sphere", "center": [8,4,8], "radius": 2, "hollow": false, "add": false}
{"op": "select-cylinder", "center": [8,8], "a0": 0, "a1": 5, "radius": 2, "axis": "y", "add": false}
{"op": "select-plane", "min": [0,7,0], "max": [15,7,15], "axis": "y", "add": false}
{"op": "select-clear"}
{"op": "clipboard-copy", "min": [2,2,2], "max": [5,5,5]}   # min/max optional -> current selection
{"op": "clipboard-cut"}                                     # copy selection + erase it
{"op": "erase-selection"}
{"op": "paste", "at": [10,2,2]}                             # or "offset": [dx,dy,dz] / "anchor": true
{"op": "paste", "at": [30,2,2], "resize": true}             # grow grid instead of out_of_bounds
{"op": "duplicate", "offset": [0,6,0]}
{"op": "move-selection", "at": [8,2,2]}                     # or "offset": [dx,dy,dz]
{"op": "layers-add", "name": "walls"}
{"op": "layers-rename", "from": "walls", "to": "shell"}
{"op": "layers-select", "name": "walls"}
{"op": "layers-toggle", "name": "walls"}
{"op": "layers-lock", "name": "walls", "locked": true}
{"op": "layers-delete", "name": "walls"}
```

Selection/clipboard/layer state is persisted in the session sidecar
(`v: 2`) and restored by undo/redo together with the grid.

## Phase 2 structural ops

```json
{"op": "snap", "min": [20, -5, 3], "max": [2, 9, 1]}          # normalize+clamp, select result
{"op": "align", "axis": "x", "edge": "max", "to": 15, "resize": false}
{"op": "distribute", "axis": "z", "count": 3, "from": 0, "to": 14, "resize": false}
{"op": "rotate-region", "kind": "rot90", "min": [2,2,2], "max": [5,5,5], "pivot": [3,3,3], "resize": false}
{"op": "mirror-region", "axis": "x", "min": [2,2,2], "max": [5,5,5]}
{"op": "join", "path": "part.mcstructure", "at": [8,8,8], "resize": false}
{"op": "crop", "min": [0,0,0], "max": [7,7,7]}                   # min/max optional -> content bounds
{"op": "trim-air"}
{"op": "pad", "margin": 2}                                     # or [mx,my,mz]
{"op": "offset", "delta": [1,0,0], "resize": false}
```
