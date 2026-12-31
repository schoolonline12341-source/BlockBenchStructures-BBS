# Contributing to Bedrock Forge

## Workflow

1. Work on a branch off `main`; open a PR (do not push to `main` directly).
2. Red-green-refactor: write the failing test first, watch it fail, implement,
   watch it pass. No skips, xfails, TODO stubs, or weakened assertions to get
   green — if a test cannot run in your environment, say so in the PR instead
   of skipping it.
3. Commit after each verified milestone; report completion with real command
   output, not intentions.

## Local checks (all must pass)

```sh
python -m pytest                 # unit + property + snapshots + subprocess + evals
UPDATE_SNAPSHOTS=1 python -m pytest tests/test_snapshots.py   # only when a contract intentionally changes
cargo test --release             # Rust core (see scripts/build_rust_core.sh for the toolchain)
python evals/run_evals.py        # 10/10 agent-style MCP tasks
skills-ref validate skills/bedrock-forge
sh tools/smoke_offline.sh        # offline fresh-install smoke (needs ./wheelhouse once)
```

## Layout

- `src/bedrock_forge/` — Python core (model, codec, catalog, CLI, MCP, session, render, generators)
- `src/cli_anything/bedrock_forge/` — CLI-Anything harness package + shipped `SKILL.md`
- `crates/forge-core/` — Rust core (std-only, zero crates.io deps); **never
  duplicate voxel/NBT logic in both languages** — Python calls Rust through
  `rust_core.RustCore` only
- `tests/` — pytest (unit/property/snapshot/subprocess/harness)
- `evals/` — deterministic MCP eval tasks
- `docs/adr/` — architecture decision records

## Contracts that must not drift silently

- CLI `--json` envelope: `{"ok", "command", "data"|"error"}`
- `forge version --json` key set (pinned by snapshot)
- MCP `tools/list` SHA-256 (`tests/snapshots/mcp_tools_list.sha256`)
- `.mcstructure` bytes: Rust core and Python codec must stay byte-identical
  (`tests/test_rust_core.py`)
- `SKILL.md` must pass `skills-ref validate` in both locations

## Licensing

MIT only. Do not vendor Mojang assets or GPL code (see `CONSTRAINTS.md`).
