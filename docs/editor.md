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
