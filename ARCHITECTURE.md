# Architecture & language boundary (measured)

## Measured benchmark (this environment, Python 3.11.2, Linux x86-64 sandbox)

Repeatable commands and best-of-3 timings:

| operation | 46×38×29 medieval house (50k cells) | 128³ empty grid (2.1M cells) |
|---|---|---|
| `generate medieval-house --seed 42` | **22.5 ms** | — |
| `export` v2 plain / compressed | 40.5 ms / 37.5 ms | 1605 ms (16.78 MB file) |
| `load` v2 | 38.8 ms | 1646 ms |
| `render` isometric PNG (tile=8) | 189.9 ms | — |
| `rot90` transform | 47.7 ms | — |
| floating-cluster check | 88.6 ms | — |
| **peak RSS** | **38 MiB** | **669 MiB** |

Full pipeline generate → export → render ≈ **0.25 s**, peak memory **38 MiB** —
comfortably inside the 5 s / 512 MiB budgets in `CONSTRAINTS.md` for the
flagship build.

## Where the time/memory actually goes

Profiling shows the cost is **not** in Python-level logic (generator math,
palette interning, transforms are all sub-100 ms at house scale). It is in
the dense storage model: two Python `list[int]` layers mean ~28 bytes per
cell per layer, so a 128³ structure costs ~670 MiB and the 200M-cell codec
cap is unreachable in RAM. Export/load time is dominated by per-int `struct`
packing in `nbt.py` (pure-Python loop), ~1.6 s per 2.1M cells.

## Language decision

The original spec asks for a Rust core (NBT/`.mcstructure` codec, sparse voxel
grid, CSG/transforms, generators, rasterizer) behind one Python boundary.
**Hard blocker in this environment:** no `cargo`/`rustc` is installed, and the
sandbox's outbound network allowlist (github.com, codeload.github.com,
api.github.com, registry.npmjs.org, pypi.org, files.pythonhosted.org) does not
include `static.rust-lang.org`/`rustup.rs` (toolchain) or `crates.io`
(dependencies such as `nbtx`), so a Rust core with external crates cannot be
installed or built here, and a fresh clone could not build it offline either.

Per the spec's own fallback rule, the measured evidence above justifies the
current single-language Python core for now:

- The user-facing operations are all well inside budget at the specified
  46×38 house scale (worst single op 190 ms render; whole pipeline 0.25 s).
- The measured bottleneck is dense in-memory storage + per-int NBT
  packing at very large volumes — the first thing a future Rust core (or a
  Python `array('i')` layer migration) should absorb, behind the same
  `VoxelGrid` interface, with byte-identical output checked by the existing
  golden tests.

This decision requires explicit user sign-off (see git history / PR notes);
if a Rust toolchain becomes available, the migration plan is: port
`nbt.py` + `mcstructure.py` codec first (pure byte-level, easiest to verify
byte-for-byte), then the layer storage, keeping `VoxelGrid` as the single
boundary type and never duplicating voxel logic in both languages.
