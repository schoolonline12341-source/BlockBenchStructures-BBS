# Editor state: selections, clipboard, layers (Phase 1)

Bedrock Forge has a stateful, headless editing model. Selection, clipboard, and
layer state live in the **session sidecar** (`<session>.mcstructure.session.json`,
format `v: 2`) next to the undo/redo stacks, so they survive across one-shot CLI
invocations, REPL lines, and MCP tool calls. Selection and clipboard state
participate in undo/redo history together with the grid.

All three interfaces — CLI/REPL commands, batch/recipe ops, and MCP tools — call
**one engine** (`Session.apply_batch`), so behavior cannot drift.

## Selections

Shapes: `box` (inclusive min/max), `sphere` (center + radius, optional
`hollow`), `cylinder` (`center` = the two cross-section coordinates, `a0`/`a1`
= extent along `axis`, `radius`, `axis` x|y|z), `plane` (one-cell-thick slice:
`min`/`max`/`axis`, the axis component must be equal in min and max).
Multiple shapes union into one selection with `add: true`; overlapping regions
are deduplicated. Selections are clamped to the grid.

CLI:
```sh
forge select box --min 2 2 2 --max 5 5 5 [--add] [--json]
forge select sphere --center 8 4 8 --radius 2 [--hollow] [--add] [--json]
forge select cylinder --center 8 8 --a0 0 --a1 5 --radius 2 [--axis y] [--add] [--json]
forge select plane --min 0 7 0 --max 15 7 15 --axis y [--json]
forge select clear [--json]
forge selection info --json      # bounds, volume, filled count, block histogram
```

Batch ops: `select-box`, `select-sphere`, `select-cylinder`, `select-plane`,
`select-clear` (see `docs/batch-schema.md`). MCP: `forge_select`,
`forge_selection_info`.

## Clipboard

`copy` captures the current selection (or an explicit `min`/`max` region) into
the clipboard. The clipboard preserves, per cell: the full palette entry
(block name + states + raw NBT), structure-void (`-1`) cells, the secondary
layer, and block-position data (jigsaw / structure_block connectors), plus any
entities whose `Pos` lies inside the copied region (remapped on paste).

```sh
forge copy [--min X Y Z --max X Y Z] [--dry-run] [--json]
forge cut   [--min ... --max ...] [--json]        # copy + erase
forge erase [--dry-run] [--json]                    # erase selection, keep clipboard
forge paste (--at X Y Z | --offset DX DY DZ | --anchor) [--resize] [--dry-run] [--json]
forge duplicate --offset DX DY DZ [--json]         # selection -> min+offset
forge move (--at X Y Z | --offset DX DY DZ) [--json]
forge clipboard info --json
```

Batch ops: `clipboard-copy`, `clipboard-cut`, `erase-selection`, `paste`,
`duplicate`, `move-selection`. MCP: `forge_copy`, `forge_cut`, `forge_erase`,
`forge_paste`, `forge_duplicate`, `forge_move`, `forge_clipboard_info`.

### Paste placement contract

- `--at` / `at`: absolute origin corner.
- `--offset` / `offset`: clipboard origin + offset.
- `--anchor` / `anchor`: current selection's min corner (error `empty_selection`
  if none).
- Exactly one mode is required (`missing_field` otherwise).
- Pasting outside the grid is rejected with `out_of_bounds` **unless**
  `resize: true`, which grows the grid (never shrinks, max 512 per axis) and
  preserves all existing content, palette, block-position data, and entities.
  It never silently corrupts or truncates data.

## Layers

Named editor layers with `visible` / `locked` flags; one active layer
(`main` by default):

```sh
forge layers list|add NAME|rename FROM TO|select NAME|toggle NAME|lock NAME|unlock NAME|delete NAME [--json]
```

Batch ops: `layers-add`, `layers-rename`, `layers-select`, `layers-toggle`,
`layers-lock` (`locked` default true), `layers-delete`. MCP: `forge_layers`
(`action` = list|add|rename|select|toggle|lock|unlock|delete).

**Lock semantics:** while the active layer is locked, every grid-mutating op
(set/fill/paste/cut/erase/move/duplicate/…) fails atomically with a structured
`layer_locked` error and the session is left unchanged. Selection, clipboard
reads, and layer management remain available. The last layer cannot be
deleted (`last_layer`).

## Errors

All editor failures are structured (`{"code", "message", ...}` with `op_index`
in batches): `empty_selection`, `empty_clipboard`, `out_of_bounds`, `bad_size`,
`bad_shape`, `bad_coords`, `layer_locked`, `no_such_layer`, `layer_exists`,
`last_layer`, `bad_layer_name`, `missing_field`, `bad_field_type`.

## Phase 2: advanced structural operations

All of these are batch ops (and CLI commands / MCP tools) on the same atomic
executor; grid-mutating ones respect the layer lock.

| op | CLI | MCP | meaning |
|---|---|---|---|
| `snap` | `snap --min --max` | — | normalize (swap) + clamp a region to the grid, select it |
| `align` | `align --axis --edge min\|max\|center --to N` | `forge_align` | paste clipboard so its edge on an axis lands on `to` (other axes at the selection anchor) |
| `distribute` | `distribute --axis --count N --from A --to B` | `forge_distribute` | paste `count` (2..64) evenly spaced copies between A and B |
| `rotate-region` | `rotate-region --kind rot90\|rot180\|rot270\|transpose --min --max [--pivot]` | `forge_transform_region` | rotate a box region about a pivot (default: region center); states, block-entity coords, connectors, entities remapped |
| `mirror-region` | `mirror-region --axis x\|z --min --max [--pivot]` | `forge_transform_region` | mirror a box region about a pivot |
| `join` | `join FILE --at X Y Z [--resize]` | `forge_join` | merge another `.mcstructure` at an origin (path-traversal rejected) |
| `crop` | `crop [--min --max]` | `forge_crop` | crop to a region (default: content bounds); world origin shifts to preserve absolute positions; unknown NBT preserved |
| `trim-air` | `trim-air` | `forge_trim_air` | crop to the content bounding box |
| `pad` | `pad --margin M \| --margin MX MY MZ` | `forge_pad` | grow every side by a margin; content shifts, origin shifts back |
| `offset` | `offset --delta DX DY DZ [--resize]` | `forge_offset` | shift all content; errors `out_of_bounds` if real content would leave the grid unless `resize` grows it |

Region transforms are bounded: region volume ≤ 1,000,000 cells
(`region_too_large`), grids ≤ 512 per axis (`bad_size`), distribute count
2..64, batches ≤ 10,000 ops (`batch_too_large`).

## Phase 4/5 additions (2026-12-31)

- `explain [PATH] [--json]` — read-only: reports structural check failures
  (validation errors, floating clusters, door clearance, connector problems)
  with actionable remediation suggestions per problem class. Also exposed as
  MCP tool `forge_explain` (31 tools total).
- `checks.check_structure()` now includes a `remediation` list in its report.
- Recipe schema is versioned: `version` must be 1 (unknown versions rejected
  with `unsupported_version` before anything is written).
- Format interop verified: `.mcstructure` format_version 1 (v8, uncompressed)
  and 2 (v10, uncompressed/zlib) round-trip byte-identical; Sponge `.schem`
  v2/v3 import; `.bbmodel` export. All paths workspace-confined
  (`path_traversal` errors); malformed/untrusted inputs always produce
  structured JSON errors, never a traceback.
- Offline guarantee test: full CLI flow (new/check/explain/score/export/
  render/recipe/validate-block/version) passes with sockets disabled.
