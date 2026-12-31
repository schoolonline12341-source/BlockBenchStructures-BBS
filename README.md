# Bedrock Forge

AI-native, headless Minecraft Bedrock 3D structure editor (`.mcstructure`) with CLI, interactive REPL, `--json` agent contract, headless isometric PNG renderer, and MCP server.

> Not an official Minecraft product. Not affiliated with Mojang or Microsoft.

## Quick Start

```bash
pip install -e .
cli-anything-bedrock-forge new medieval-house --width 46 --depth 38 --stories 3 --seed 42 --json
cli-anything-bedrock-forge export medieval-house.mcstructure --format-version 2 --json
cli-anything-bedrock-forge inspect medieval-house.mcstructure --json
cli-anything-bedrock-forge render medieval-house.mcstructure --out preview.png --json
cli-anything-bedrock-forge check medieval-house.mcstructure --json
cli-anything-bedrock-forge score medieval-house.mcstructure --json
cli-anything-bedrock-forge recipe apply examples/medieval_house.json --out house.mcstructure --json
```

See `examples/medieval_house_iso.png` for a rendered preview, `docs/` for the
full command and format references (batch schema, recipes, generators, MCP
tools, block catalogs, world-gen, quality program).

Run `bedrock-forge` (or `forge`) with no subcommand to enter the interactive REPL.

## Features

- **Lossless `.mcstructure` codec**: reads v1 and v2 (including v2 `compression=1` zlib), writes v1/v2, preserves unknown NBT fields, `block_position_data`, `entities`, and `structure_world_origin`.
- **Multi-version block catalogs**: 1.20.0 / 1.21.50 / 1.26.70 selectable via
  `--bedrock-version`, validated offline via `validate-block`.
- **Generators & recipes**: 21 deterministic generators (barn, lighthouse,
  market-stall, stair-run, … — all compositions of shared parts, bounds-checked),
  declarative JSON recipes (`examples/`, six curated builds incl. quality-gated
  barn/lighthouse/market_stall),
  structural `check` (floating clusters, door clearance, enclosed interior),
  `.schem` import and `.bbmodel` export.
- **Quality gates**: `bedrock-forge score <build>` with hard gates +
  `docs/quality-program.md` keep-or-revert loop (`results.tsv`).
- **World-gen ready**: jigsaw/structure_block NBT recognized, validated and
  preserved through transforms; `scaffold-bp` behavior-pack scaffolding.
- **Atomic batch & undo/redo**: `batch --dry-run` with rollback on any error.
- **Editor state (Phase 1)**: selections (box/sphere/cylinder/plane, multi
  disjoint), clipboard (copy/cut/paste/duplicate/move/erase with states,
  connectors, entities, structure-void preserved), named layers with
  lock/unlock — shared by CLI, REPL, batch ops, and MCP (`docs/editor.md`).
- **Structural ops (Phase 2)**: pivot rotate/mirror of regions, align,
  distribute, join, crop/trim-air, pad, offset, snap — all atomic and
  undoable (`docs/editor.md`).
- **Headless isometric PNG renderer**: Pillow-based, no GUI or display required.
- **Generators & examples (Phase 3)**: 21 deterministic generators
  (barn/lighthouse/market-stall/stair-run included) with bounds-checked
  parameters; 6 curated example recipes in `examples/` (all quality-gated,
  see `results.tsv`).
- **Explain (Phases 4/5)**: `explain` / MCP `forge_explain` report structural
  failures with remediation suggestions; versioned recipe schema
  (`version: 1`); Sponge `.schem` v2/v3 import + `.bbmodel` export.
- **Limits & benchmarks (Phase 6)**: documented caps (axis 512, region
  1M cells, batch 10k ops, palette 8192, NBT depth 64); `tools/bench.py`
  repeatable benchmarks; fuzz tests guarantee untrusted input never panics.
- **MCP server**: `python -m bedrock_forge.mcp_server` over stdio — 31 tools
  (`docs/mcp-tools.md`).

## License

MIT (see `LICENSE`).
