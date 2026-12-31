# Bedrock Forge Design

## Architecture

1. **`nbt.py`**: Pure-Python little-endian (and big-endian) NBT codec. Schemaless `NbtTag` tree preserving unknown fields.
2. **`catalog.py` + `catalog.json`**: Offline Bedrock 1.26.70 block/state catalog (1,507 blocks) with structured `CatalogError` suggestions.
3. **`model.py`**: `VoxelGrid` with ZYX flat indexing `index = (x * size_y + y) * size_z + z`, shared `PaletteEntry` table, `-1` structure voids, rotation/mirror transforms, and 6-connected floating-cluster analysis.
4. **`mcstructure.py`**: `.mcstructure` v1/v2 reader/writer supporting v2 `compression=1` (zlib on `structure` compound only) and lossless round-trips.
5. **`build.py` & `generators/`**: Parameterized build primitives (`fill_box`, `hollow_box`, `set_cell`, `line`, `replace_region`) and registered generators (`medieval-house`).
6. **`session.py`**: Undo/redo stack, auto-save, and atomic `apply_batch` with `--dry-run` and rollback.
7. **`render.py`**: Headless Pillow isometric PNG renderer and `ascii_layer` inspector.
8. **`cli.py` & `mcp_server.py`**: Click CLI + REPL default + `--json` envelope + stdio MCP server.

## Implementation Choice

Single-language Python core (`>=3.10`, `click`, `Pillow`), justified by
**measurement**, not by taste or by a missing toolchain: see `ARCHITECTURE.md`
for the benchmark table (house pipeline ≈ 0.25 s / 38 MiB peak; the measured
bottleneck is dense list storage + per-int NBT packing at very large volumes,
not Python-level logic). A Rust core is blocked in this environment (no
`cargo`/`rustc`, and the network allowlist excludes rustup/crates.io); the
migration plan and its trigger are documented in `ARCHITECTURE.md` and require
explicit user sign-off.
