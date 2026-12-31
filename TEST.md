# TEST.md — test plan and results

## Plan

| layer | what | where |
|---|---|---|
| unit | NBT codec, `.mcstructure` v1/v2/compressed, catalog validation, state tag types, transforms, floating clusters, security (traversal, malformed input) | `tests/test_nbt_and_mcstructure.py`, `test_state_tag_types.py`, `test_transform_fidelity.py`, `test_floating_clusters.py`, `test_security.py` |
| rust core | `cargo test` (19 tests): NBT round-trip, mcstructure v1/v2/zlib, transforms; golden byte-identity vs Python | `crates/forge-core`, `tests/test_rust_core.py` |
| property | hypothesis: NBT round-trip, ZYX index↔coords inverse, transform invariants (4×rot90 = identity, mirror² = identity), byte round-trip, malformed-never-panics | `tests/test_properties.py` |
| harness (subprocess) | `TestCLISubprocess` + `_resolve_cli()`: real-file E2E over the CLI and REPL — generate, set/fill, undo/redo, 50-op batch dry-run + rollback, exclusive-lock rejection, structured errors (bad ints, traversal, unknown block), rotate/render/export | `tests/harness.py`, `tests/test_harness_subprocess.py` |
| snapshots (golden) | `--help` of all 68 commands, `version --json` contract, error payloads, MCP `tools/list` SHA-256 — regenerate with `UPDATE_SNAPSHOTS=1` | `tests/test_snapshots.py`, `tests/snapshots/` |
| MCP | all 31 tools via `handle_request`/`_dispatch_tool`, typed-arg errors, unknown tool, timeout guard | `tests/test_mcp_tools.py`, `tests/test_cli_session_mcp.py` |
| evals | 14 deterministic agent-style tasks against a live MCP stdio server (tool choice, args, error recovery); latest results committed at `evals/results.json` | `evals/tasks.json`, `evals/run_evals.py`, `tests/test_evals.py` |
| skill | `skills-ref validate` on both shipped SKILL.md copies | CI (`.github/workflows/ci.yml`) |
| offline smoke | clean venv + `pip install --no-index` from wheelhouse → generate/check/render/export | `tools/smoke_offline.sh`, CI job `offline-smoke` |

## Results (this environment, 2026-12-31)

```
$ cargo test --release
test result: ok. 19 passed (forge-core lib) + bin/doc targets; 0 failed

$ python -m pytest
346 passed in ~26 s

$ python evals/run_evals.py
14/14 eval tasks passed

$ python3 tools/bench.py
all benchmarks OK within documented budgets -> benchmarks/results.json

$ bash tools/smoke_offline.sh
OFFLINE SMOKE OK

$ skills-ref validate skills/bedrock-forge && skills-ref validate src/cli_anything/bedrock_forge/skills/bedrock-forge
Valid skill: skills/bedrock-forge
Valid skill: src/cli_anything/bedrock_forge/skills/bedrock-forge
```

Full CI (3 OS × 3 Python versions, cargo test, snapshots, skills-ref, offline
smoke) runs in `.github/workflows/ci.yml`.

## Regenerating snapshots

```sh
UPDATE_SNAPSHOTS=1 python -m pytest tests/test_snapshots.py
```

## CI status (closeout C1)

`.github/workflows/ci.yml` runs on every push to `main`/`arena/*`:
9 `test (OS, Python)` matrix jobs (ubuntu/macos/windows × 3.10/3.11/3.12) +
`offline-smoke`. Each matrix job executes: `cargo build --release`,
`cargo test --release`, per-file `pytest` steps + one full-suite step,
the MCP `tools/list` hash snapshot check, and `skills-ref validate` on both
`SKILL.md` copies. Latest run (see Actions tab for current status): https://github.com/schoolonline12341-source/BlockBenchStructures-BBS/actions — the most recent run after the Phase 7 fixes is linked below.

Latest run after Phase 7 fixes: https://github.com/schoolonline12341-source/BlockBenchStructures-BBS/actions/runs/52967387733 (was red on macOS/Windows due to `tools/bench.py` using Unix-only `resource`; fixed cross-platform in the follow-up commit)

Portability notes (C1): no committed `.cargo/config.toml`; Linux links
`:libz.so.1`, macOS `-lz`, Windows uses the vendored pure-Rust
`miniz_oxide` (`crates/vendor/`, target-gated path dep, `with-alloc`
default). The sandbox-only `zigcc` linker lives only in
`scripts/build_rust_core.sh` as an env var.

## Rust lint/format (CI gates)

CI gates on `cargo build --release`, `cargo fmt --all --check` and
`cargo clippy --all-targets -- -D warnings` (rustfmt/clippy components via
`dtolnay/rust-toolchain@stable`) on every matrix job, plus `cargo test
--release`. Maintainers with a local toolchain run the same:

```sh
rustup component add rustfmt clippy
cargo fmt --all --check
cargo clippy --all-targets -- -D warnings
```
