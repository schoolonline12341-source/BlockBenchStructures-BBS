# Changelog

All notable changes to Bedrock Forge. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
versioning: [SemVer](https://semver.org/). Migration notes appear under each
version that changes a public contract.

## [0.2.0] — M3: harness, CI, MCP surface

### Closeout (C1–C5, 2026-12-31)

- **C1:** CI green on all 10 jobs (run 52952012636): standard
  `dtolnay/rust-toolchain` on ubuntu/macos/windows; committed
  `.cargo/config.toml` (zigcc) removed; Linux/macOS link system zlib,
  Windows uses vendored pure-Rust `miniz_oxide` + `adler2` shim
  (`crates/vendor/`, target-gated path dep). pytest runs per test file so
  failures are visible in job step conclusions.
- **C2:** session artifacts (`.bedrock-forge-session.mcstructure.*`)
  untracked and gitignored; hygiene test asserts a clean tree.
- **C3:** `docs/ci-bedrockci.md` rewritten to name the real opt-in tooling
  (`laurhinch/bedrockci`, `KurtThiemann/bedrock-addon-helper`) with a
  disabled-by-default template at `docs/templates/bedrockci.yml`; drift
  test keeps the doc in sync with `.github/workflows/`.
- **C4:** version aligned to `0.2.0` across `pyproject.toml`,
  `__version__`, CLI `version --json`, snapshots, CHANGELOG and the CLI-Hub
  entry; test asserts installed metadata matches.
- **C5:** ADR-004 — Rust `forge-core` is the single engine of record; the
  Python codec is the approved, byte-identity-tested fallback with a
  removal plan.

### Editor expansion Phase 7: docs and release checks (2026-12-31)

- All three shipped `SKILL.md` copies (repo root, `skills/bedrock-forge`,
  `src/cli_anything/bedrock_forge/skills/bedrock-forge`) synced and validated
  (frontmatter + new command coverage for Phases 3-6).
- `docs/mcp-tools.md` now lists all 31 tools (added `forge_connectors`,
  `forge_score`, `forge_explain` rows; count 30 -> 31). Verified by script:
  every `forge_*` name in docs exists in the server and vice versa; every
  command mentioned in README/SKILL exists in the CLI (68 commands).
- `README.md` feature list covers Phases 3-6; `TEST.md` results refreshed
  (346 passed, 14/14 evals, bench OK, offline smoke OK).
- No breaking changes to existing commands, JSON envelopes, exit codes,
  schemas, or MCP contracts; no migration needed.

### Editor expansion Phase 6: scale, reliability, security (2026-12-31)

- New explicit limits, all enforced as structured errors (never panics):
  grid axis 512, region cells 1,000,000 (now also guarding every batch op
  with min/max — `region_too_large`), batch ops 10,000, palette 8,192,
  NBT nesting depth 64, NBT array bounds.
- New `tools/bench.py`: repeatable benchmarks (generate 46x38 + 256x256,
  1000-op batch, import/export round-trip, full score) with documented
  time/memory budgets, exit 1 on regression; artifacts under `benchmarks/`
  (git-ignored).
- Fuzz/property tests: 40 random NBT blobs, 30 random mcstructure blobs,
  30 random batch op lists, 20 random transform sequences — no unstructured
  exceptions; failed batches leave the grid byte-identical (atomicity);
  atomic writes leave no temp files. Suite: 346 passed, evals 14/14,
  offline smoke OK.

### Editor expansion Phases 4-5: interop, paths, offline verify, explain (2026-12-31)

- New read-only command `explain [PATH]` + MCP tool `forge_explain`
  (31 tools total): structural failures reported with per-problem remediation
  suggestions (`remediation` added to `check_structure` reports).
- Versioned recipe schema enforced: `version` must be 1; future versions
  rejected with `unsupported_version` before any file is written.
- Hardened generators: barn/lighthouse/market-stall/stair-run now pass all
  hard gates (0 floats, 0 validation errors) across the full parameter sweep
  (8..256 width/depth incl. CLI/MCP defaults 46x38).
- Tests: `tests/test_editor_phase45.py` — format round-trips (v8/v10,
  zlib), schem v2/v3 import, bbmodel export, path-traversal rejection on
  every file-accepting command, untrusted-input no-panic (structured errors),
  socket-blocked offline verify, explain remediation, empty/degenerate
  builds, MCP forge_explain. Evals extended to 14 tasks (editor copy/paste,
  layer lock recovery, batch dry-run + rollback, region ops) — 14/14.
  Full suite 217 passed; smoke offline OK.

### Editor expansion Phase 3: generators and curated examples (2026-12-31)

- +4 composable generators (`barn`, `lighthouse`, `market-stall`, `stair-run`)
  built from shared parts — no core special cases; 21 generators total.
  Deterministic per seed; verified identical bytes across runs.
- Documented parameter bounds enforced in `generate()` before any write:
  width/depth [8,256], stories [1,8]; structured error otherwise.
- +3 curated example recipes beyond the showcase: `examples/barn.json`,
  `examples/lighthouse.json`, `examples/market_stall.json` (+ iso PNGs);
  all pass `forge score` hard gates (93.64 / 100.0 / 100.0) and are part of
  `tools/quality_gate.py` BUILDS + `results.tsv`.
- Tests: `tests/test_editor_phase3.py` (determinism, bounds errors, example
  gates, recipe export round-trip). Full suite 204 passed.

### Editor expansion Phase 2: advanced structural operations (2026-12-31)

- New ops/CLI/MCP (one engine): `snap` (normalize+clamp), `align`,
  `distribute` (2..64 copies), pivot-based `rotate-region`/`mirror-region`
  (directional states, block-entity coords, connectors, entities remapped via the
  versioned transform), `join` (merge .mcstructure, traversal rejected),
  `crop`/`trim-air` (world origin shifts, unknown NBT preserved), `pad`,
  `offset` (content-aware out_of_bounds, optional resize). MCP: +8 tools
  (30 total), contract hash + snapshots regenerated in the same commit.
- Explicit limits: region volume ≤ 1,000,000 cells, grid axis ≤ 512,
  batch ≤ 10,000 ops (`batch_too_large`).
- Tests: `tests/test_editor_phase2.py` (11 tests incl. CLI/MCP parity,
  subprocess E2E, floating-cluster reporting). Full suite 186 passed.

### Editor expansion Phase 1: selections, clipboard, layers (2026-12-31)

- New `bedrock_forge.editor` engine: selection shapes (box/sphere/cylinder/
  plane, disjoint unions, dedup, grid-clamped), JSON-persisted clipboard
  (palette entries + states + raw NBT, structure void, secondary layer,
  block-position/connector data, entities), and named layers with
  visible/locked flags. One engine behind CLI, REPL, batch ops, and MCP.
- CLI: `select box|sphere|cylinder|plane|clear`, `selection info`, `copy`,
  `cut`, `erase`, `paste --at|--offset|--anchor [--resize]`, `duplicate`,
  `move`, `clipboard info`, `layers list|add|rename|select|toggle|lock|unlock|delete`.
- Batch ops: `select-*`, `clipboard-copy/cut`, `erase-selection`, `paste`,
  `duplicate`, `move-selection`, `layers-*` (docs/batch-schema.md).
- MCP: +10 tools (`forge_select`, `forge_selection_info`, `forge_copy`,
  `forge_cut`, `forge_erase`, `forge_paste`, `forge_duplicate`, `forge_move`,
  `forge_clipboard_info`, `forge_layers`) — tools/list now 22 tools; contract
  hash + snapshots regenerated deliberately in the same commit.
- Locked active layer rejects grid mutations with structured `layer_locked`;
  paste out of bounds is `out_of_bounds` unless `resize: true` (grows grid,
  max 512/axis, content preserved). Selection/clipboard/layers persist in the
  session sidecar (v2) and join undo/redo history.
- Tests: `tests/test_editor_phase1.py` (16 tests: acceptance list incl. CLI
  subprocess E2E and MCP/CLI equivalence). Full suite 170 passed.

### Phase 2 quality loop (2026-12-31)

- Bounded keep-or-revert loop executed: 18 cottage experiments (budget 20),
  logged in `results.tsv`; winner scores 100.00 (was 86.11) and ships as
  `examples/cottage.json` + `examples/cottage_iso.png`. All three example
  builds now pass every `forge score` hard gate at 100.00.

### Final sign-off deviations fixed (2026-12-31)

- `cargo fmt --all --check` and `cargo clippy --all-targets -- -D warnings`
  are now real CI gates on every matrix job (rustfmt/clippy components via
  `dtolnay/rust-toolchain@stable`); the codebase was formatted and
  clippy-fixed by a one-shot runner job (remaining 3 lints fixed by hand).
  `TEST.md`/`CHANGELOG.md` cite the newest green run 52952012636 (10/10
  jobs, fmt+clippy gates included). Vendored third-party code
  (`crates/vendor/`) is workspace-`exclude`d so the gates cover only our
  crates.

### Added
- CLI-Anything harness layout: `cli_anything.bedrock_forge` package with the
  `cli-anything-bedrock-forge` entry point; bare invocation starts a REPL that
  dispatches every line through the real Click command tree
  (`invoke_without_command=True`).
- Session commands `open`, `save`, `status`, `undo`, `redo`, `set`, `fill`
  with `--json` on every command and `--dry-run` on mutating ones; persistent
  session state under an exclusive file lock (`SessionLock`,
  `<session>.lock`), undo/redo persisted in a sidecar, auto-save after one-shot
  mutations.
- `SKILL.md` shipped inside the installed package
  (`cli_anything/bedrock_forge/skills/bedrock-forge/SKILL.md`) and mirrored at
  `skills/bedrock-forge/SKILL.md`; both pass `skills-ref validate`.
- `TestCLISubprocess` / `_resolve_cli()` subprocess harness with real-file E2E
  (CLI + REPL), hypothesis property tests, file-based golden snapshots
  (`tests/snapshots/`, `UPDATE_SNAPSHOTS=1` to regenerate), MCP `tools/list`
  SHA-256 pin.
- MCP surface expanded 5 → 10 tools: added `forge_check`, `forge_import`,
  `forge_transform`, `forge_batch`, `forge_session`; typed argument
  validation, per-tool timeouts, structured error payloads.
- `evals/` deterministic agent-style tasks + runner (`python evals/run_evals.py`).
- CI (`.github/workflows/ci.yml`): pytest (3 OS × 3 Python), `cargo test`,
  snapshot check, `skills-ref validate`, offline fresh-install smoke test.
- Docs: `TEST.md`, `docs/mcp-tools.md`, `docs/batch-schema.md`,
  `docs/recipe-format.md`, `docs/block-catalog.md`, `docs/adr/`,
  `docs/ci-bedrockci.md`, `CONTRIBUTING.md`.

### Fixed
- `cli.py` `except` tuple contained `CatalogError` (a value class, not an
  exception) → any handled error became a `TypeError` traceback.
- REPL `set`/`fill` integer parsing now produces structured `bad_param`
  errors.

### Migration notes
- `forge export` / `rotate` / `mirror` keep their CLI shape; `new` now writes
  the session file by default (pass `--out` for a one-shot file).
- MCP tool names are stable since 0.1.0; the five new names are additive.

## [0.1.0] — M1/M2: core + Rust core

### Added
- Headless `.mcstructure` editor: v1/v2 read+write, v2 `compression=1`.
- Rust core (`crates/forge-core`, std-only) behind one JSON-lines subprocess
  boundary (`bedrock_forge.rust_core`); byte-identical to the pure-Python codec
  (golden tests). Python fallback when the binary is absent.
- Catalog-typed state NBT tags, semantic rotate/mirror transforms, bounded-
  overhang floating-cluster rule, untrusted-input hardening (`safe_join`,
  atomic writes, structured errors).
- CLI: `new export inspect render rotate mirror batch validate-block version`;
  MCP stdio server (5 tools initially); isometric PNG renderer.
