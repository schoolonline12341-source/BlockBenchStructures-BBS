# MCP tools

Bedrock Forge exposes a curated **31-tool** MCP surface (12 core + 10 editor tools Phase 1 + 8 structural tools Phase 2 + `forge_explain` Phase 5) over stdio JSON-RPC
(protocol pinned to MCP SDK v1.x wire format, `protocolVersion: "2024-11-05"`).
Run the server with:

```sh
python -m bedrock_forge.mcp_server        # stdio JSON-RPC
```

stdout carries **only** protocol messages; diagnostics go to stderr. Every
tool call is validated against its JSON schema, runs with a 60 s wall-clock
timeout, and returns structured error payloads (`{"error": {"code", "message",
"data"}}`) — never a raw traceback. All file paths are confined to the
workspace root via `safe_join`.

The `tools/list` payload is hash-pinned in CI: `tests/snapshots/mcp_tools_list.sha256`
(SHA-256 of the canonical JSON). Any surface change must regenerate the snapshot
with `UPDATE_SNAPSHOTS=1 python -m pytest tests/test_snapshots.py` in the
same commit.

## Tool reference

| tool | side effect | description |
|---|---|---|
| `forge_new` | **write** | Generate a deterministic structure into a `.mcstructure` file. Args: `generator` (enum), `width`, `depth`, `stories`, `seed`, `out` (required). |
| `forge_inspect` | read | Size, palette, validation, floating clusters of a `.mcstructure` file. Args: `path` (required). |
| `forge_check` | read | Full structural check: catalog validation, floating clusters, door/entry clearance, enclosed interior, bounds, block histogram. Args: `path` (required). |
| `forge_validate_block` | read | Validate a Bedrock block ID + optional `states` object against the catalog. Args: `block` (required), `states`. |
| `forge_render` | **write** | Render an isometric PNG preview. Args: `path`, `out` (required), `tile` (default 8). |
| `forge_export` | **write** | Re-encode a file with `format_version` (1/2) and `compression` (0/1). Args: `input`, `out` (required). |
| `forge_import` | **write** | Load a `.mcstructure` into the active session file (undoable). Args: `path` (required), `session` (default `.bedrock-forge-session.mcstructure`). |
| `forge_transform` | **write** | Rotate/mirror a file, rotating directional block states. Args: `path` (required), `kind` (`rot90`…`identity`, default `rot90`), `out` (default: overwrite). |
| `forge_batch` | **write** | Atomic JSON batch of edit ops; all-or-nothing with rollback. Args: `ops` (array, required), `input`, `out`, `dry_run` (default false). See `docs/batch-schema.md`. |
| `forge_session` | read/write | Session `action` (`status`/`undo`/`redo`/`save`) on the session file. Args: `action`, `session`, `out`, `format_version`, `compression`. |
| `forge_select` | **write** | Set/add a selection shape or clear it. Args: `shape` (`box`/`sphere`/`cylinder`/`plane`/`clear`, required), `min`, `max`, `center`, `radius`, `a0`, `a1`, `axis`, `hollow`, `add`, `session`. |
| `forge_selection_info` | read | Selection bounds, volume, filled count, block histogram. Args: `session`. |
| `forge_copy` | **write** | Copy selection (or `min`/`max` region) to the clipboard. Args: `min`, `max`, `session`. |
| `forge_cut` | **write** | Copy selection to clipboard and erase it. Args: `min`, `max`, `session`. |
| `forge_erase` | **write** | Erase the current selection. Args: `session`. |
| `forge_paste` | **write** | Paste clipboard; exactly one of `at` / `offset` / `anchor`; `resize` grows the grid instead of failing out of bounds. Args: `at`, `offset`, `anchor`, `resize`, `session`. |
| `forge_duplicate` | **write** | Duplicate selection at selection-min + `offset`. Args: `offset` (required), `session`. |
| `forge_move` | **write** | Move selection to `at` or by `offset`. Args: `at`, `offset`, `session`. |
| `forge_clipboard_info` | read | Clipboard origin, size, cell/entity counts, block histogram. Args: `session`. |
| `forge_layers` | **write** | Manage layers. Args: `action` (`list`/`add`/`rename`/`select`/`toggle`/`lock`/`unlock`/`delete`, required), `name`, `from`, `to`, `session`. |
| `forge_align` | **write** | Paste clipboard aligned by edge on an axis. Args: `axis`, `edge` (`min`/`max`/`center`), `to` (required), `resize`, `session`. |
| `forge_distribute` | **write** | Paste clipboard `count` times (2..64) spaced from `from` to `to` on `axis`. Args: `axis`, `count`, `from`, `to` (required), `resize`, `session`. |
| `forge_transform_region` | **write** | Rotate/mirror a box region about a pivot. Args: `kind` (`rot90`/`rot180`/`rot270`/`transpose`/`mirror_x`/`mirror_z`), `min`, `max` (required), `pivot`, `resize`, `session`. |
| `forge_join` | **write** | Merge a `.mcstructure` at `at`. Args: `path`, `at` (required), `resize`, `session`. |
| `forge_crop` | **write** | Crop to `min`/`max` (default content bounds). Args: `min`, `max`, `session`. |
| `forge_trim_air` | **write** | Crop to content bounds. Args: `session`. |
| `forge_pad` | **write** | Grow by `margin` (int or `[mx,my,mz]`). Args: `margin` (required), `session`. |
| `forge_offset` | **write** | Shift content by `delta`. Args: `delta` (required), `resize`, `session`. |
| `forge_connectors` | read | List and validate jigsaw/structure_block connectors (block-entity NBT preserved through transforms). Args: `path` (required). |
| `forge_score` | read | Quality score 0-100 with hard gates (validation, floating, doors, connectors, bounds, palette). Args: `path`, `bedrock_version`. |
| `forge_explain` | read | Explain check failures with per-problem remediation suggestions (read-only). Args: `path` (required). |

## Error contract

- `-32700` parse error (malformed JSON-RPC line)
- `-32600` invalid request (not an object / missing `method`)
- `-32601` unknown method or tool
- `-32602` invalid params / invalid tool arguments (`data.code = "invalid_args"`, `data.field` names the field)
- `-32000` tool failure (`data.code` e.g. `out_of_bounds`, `unknown_block`, `session_locked`, `timeout`)

## Evals

`evals/tasks.json` holds 10 deterministic agent-style tasks (correct tool
choice, valid arguments, recovery from structured errors). Run:

```sh
python evals/run_evals.py        # writes evals/results.json, exit 1 on failure
python -m pytest tests/test_evals.py   # CI gate
```
