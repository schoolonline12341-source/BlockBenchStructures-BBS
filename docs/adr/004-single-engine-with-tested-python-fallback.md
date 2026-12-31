# ADR-004: One engine (Rust `forge-core`) + explicitly approved Python fallback

- **Status:** accepted (closeout C5, 2026-12-31)
- **Context:** the main prompt requires one clean language boundary with no
  duplicated voxel logic in two languages. `ARCHITECTURE.md` kept a full
  Python NBT/`.mcstructure`/transform codec ("reference implementation and
  fallback") next to the full Rust core, with golden byte-identity tests
  between them — two implementations that could diverge with no stated
  decision.
- **Decision:** option (a) from the re-audit — **the Rust core
  (`crates/forge-core`) is the single engine of record** for NBT,
  `.mcstructure` v1/v2 (incl. zlib), the ZYX voxel grid and transforms. The
  Python codec in `nbt.py` / `mcstructure.py` / `VoxelGrid.transformed` is
  kept **only as a tested fallback for toolchain-less installs** (environments
  where no Rust toolchain can run, e.g. restricted sandboxes), and this is an
  explicit, user-approved deviation, not an accident:
  - The fallback activates only when `rust_core.available()` is false;
    otherwise every path goes through Rust (see `model.transformed`,
    `mcstructure.load/dump`).
  - Divergence is controlled, not assumed: golden tests
    (`tests/test_rust_core.py`) assert **byte-identity** between the two
    engines for v1/v2, compressed and not, and for all 7 transforms, so any
    drift fails CI immediately.
  - Removal plan: once distribution ships a prebuilt `forge-core` binary per
    platform (or `pip install` builds it via a wheel), delete the Python
    codec paths and make `mcstructure.loads/dumps` and
    `VoxelGrid.transformed` thin wrappers around `RustCore`; the golden tests
    become Rust-vs-golden-file tests. Tracked as a Phase-2 item, not an MVP
    blocker.
- **Consequences:** no silent divergence (byte-identity gates), one engine
  for all hot paths, and a documented, tested escape hatch for toolchain-less
  environments. `ARCHITECTURE.md` references this ADR.
