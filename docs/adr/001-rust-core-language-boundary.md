# ADR-001: Rust core behind one Python↔Rust boundary

- **Status:** accepted (M2, 2026-12-31)
- **Context:** The original spec requires a Rust core (NBT/`.mcstructure`
  codec, voxel grid, transforms) with a Python Click CLI over one clean
  boundary. The sandbox allowlist excludes rustup/crates.io, so the toolchain
  comes from PyPI (`rustc-bin` + `ziglang` linker wrapper); the core is
  std-only, zero crates.io deps, zlib via system `libz.so.1` FFI.
- **Decision:** `crates/forge-core` owns NBT codec, `.mcstructure` codec,
  grid transforms. The single boundary is a JSON-lines subprocess protocol
  (`forge-core` binary ↔ `bedrock_forge.rust_core.RustCore`). Python keeps
  CLI/MCP/session/generators/render/catalog and calls Rust for load/dump/
  transform, with a pure-Python fallback that is byte-identical (golden
  tests in `tests/test_rust_core.py`).
- **Consequences:** measured 1.3–2.7× faster at 128³ scale (see ARCHITECTURE.md);
  no logic is duplicated — Python tests pin byte-identity, so drift fails CI.
