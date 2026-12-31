# Architecture & language boundary (measured)

## Status: Rust core ONLINE (M2)

The Rust core specified by the original prompt is now built and used as the
default engine for the heavy paths. It lives in `crates/forge-core/`
(workspace root `Cargo.toml`), std-only with **zero crates.io dependencies**:

- `src/nbt.rs` — little-endian NBT codec, all 13 tags, strict truncation /
  invalid-tag / trailing-byte errors (lossless, panic-free on bad input)
- `src/mcstructure.rs` — `.mcstructure` v1/v2 read + write, incl. v2
  `compression=1` (partial zlib of the `structure` compound via the system
  `libz.so.1` FFI in `src/zlib.rs`)
- `src/grid.rs` — ZYX voxel grid, typed palette states, semantic transforms
  (rot90/180/270, mirror_x/z, transpose) mirroring `state_rotation.py`
- `src/bin/forge_core.rs` — JSON-lines subprocess protocol (one request per
  line on stdin, one response per line on stdout)

The **single Python↔Rust boundary** is that subprocess protocol, driven by
`src/bedrock_forge/rust_core.py`. `mcstructure.loads/dumps` and
`VoxelGrid.transformed` call the Rust core when the binary is present and
fall back to the pure-Python codec otherwise — output is **byte-identical**
(the Python codec is an explicitly approved, golden-tested fallback for
toolchain-less installs; decision and removal plan: `docs/adr/004-single-engine-with-tested-python-fallback.md`)
either way (enforced by `tests/test_rust_core.py` golden tests: v1/c0, v2/c0,
v2/c1 exports, all 7 transforms, cross-roundtrip stability).

### How the toolchain was obtained (offline allowlist: PyPI + github only)

`static.rust-lang.org`, `sh.rustup.rs`, `crates.io`, `archive.ubuntu.com` are
unreachable from this sandbox, so:

- `pip install rustc-bin` → prebuilt `rustc`/`cargo` 1.101.0 wheel
  (`/usr/local/lib/python3.11/dist-packages/rust/bin/`)
- `pip install ziglang` → `/usr/local/bin/zigcc` wrapper
  (`exec python3 -m ziglang cc "$@"`) used as the linker:
  `.cargo/config.toml` sets
  `rustflags = ["-C", "linker=zigcc", "-C", "link-self-contained=no"]`
- zlib comes from the system `libz.so.1` via `#[link(name = ":libz.so.1")]`
  FFI (compressBound/compress2/uncompress/zlibVersion)

Rebuild from a fresh clone: `pip install rustc-bin ziglang`, put
`.../rust/bin` on `PATH`, write the `zigcc` wrapper, then `cargo build
--release` (see `CONSTRAINTS.md` / CI in M3). With no toolchain, the Python
fallback keeps everything working; the tests detect the binary and build it
when cargo is available.

## Measured benchmark (this environment, Python 3.11.2 + rustc 1.101.0, Linux x86-64 sandbox)

Best-of-3 timings; "python" = pure-Python codec, "rust" = `forge-core`
subprocess incl. JSON bridge overhead.

| operation | 46×38×29 medieval house (50k cells) | 128³ grid (2.1M cells) |
|---|---|---|
| `generate medieval-house --seed 42` | **22.5 ms** | — |
| export v2 plain | 40.5 ms | python 1560 ms → **rust 764 ms (2.0×)**, 16.78 MB |
| export v2 compressed | 37.5 ms | python 1638 ms → **rust 604 ms (2.7×)**, 0.02 MB |
| load v2 | 38.8 ms | python 1596 ms → **rust 1199 ms (1.3×)** |
| rot90 transform | 47.7 ms | python 2469 ms → **rust 1087 ms (2.3×)** |
| render isometric PNG (tile=8) | 189.9 ms | — |
| floating-cluster check | 88.6 ms | — |
| peak RSS (house) | 38 MiB | python 669 MiB |

Full pipeline generate → export → render ≈ **0.25 s**, peak memory **38 MiB** —
inside the 5 s / 512 MiB budgets in `CONSTRAINTS.md`. The Rust core roughly
halves large-structure codec/transform time through the JSON bridge (the
remaining gap to raw Rust is JSON marshalling of the 2-layer int arrays; a
future binary-framed protocol can close it without changing semantics).

## Where the time/memory actually goes

Python-level logic (generator math, palette interning, transforms) is
sub-100 ms at house scale. The cost is the dense storage model: two Python
`list[int]` layers ≈ 28 bytes/cell/layer, so 128³ costs ~670 MiB in Python.
The Rust core stores `Vec<i32>` layers (~8 bytes/cell both layers) and does
per-int packing in compiled code, which is where the 2–2.7× comes from.

## Boundary rules

- Never duplicate voxel/NBT logic in both languages: Rust owns
  load/dump/transform; Python owns CLI/MCP/generators/render/session and the
  catalog, and calls Rust through `rust_core.RustCore` only.
- Golden tests (`tests/test_rust_core.py`) must stay green: any drift between
  the two engines fails the build.
- The Python codec remains the reference implementation and fallback; it is
  fully tested on its own.
