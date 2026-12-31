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

Python orchestration (`>=3.10`, `click`, `Pillow`) over a **Rust core**
(`crates/forge-core`, std-only, zero crates.io deps) for NBT / `.mcstructure`
codec, voxel transforms and dense storage, behind one JSON-lines subprocess
boundary (`bedrock_forge.rust_core`). The toolchain was obtained from PyPI
(`rustc-bin` + `ziglang` as linker) because the network allowlist excludes
rustup/crates.io; see `ARCHITECTURE.md` for the build recipe and the benchmark
table (128³ export 1560→764 ms, compressed 1638→604 ms, rot90 2469→1087 ms;
house pipeline ≈ 0.25 s / 38 MiB peak). The pure-Python codec remains as a
tested fallback and produces byte-identical output (golden tests in
`tests/test_rust_core.py`).
