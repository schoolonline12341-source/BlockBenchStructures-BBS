# Changelog

All notable changes to Bedrock Forge. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
versioning: [SemVer](https://semver.org/). Migration notes appear under each
version that changes a public contract.

## [0.2.0] — M3: harness, CI, MCP surface

### Closeout (C1–C5, 2026-12-31)

- **C1:** CI green on all 10 jobs (run 52942677812): standard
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
  `TEST.md`/`CHANGELOG.md` cite the newest green run 52942677812 (10/10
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
