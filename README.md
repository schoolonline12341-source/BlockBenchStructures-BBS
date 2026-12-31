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
```

Run `bedrock-forge` (or `forge`) with no subcommand to enter the interactive REPL.

## Features

- **Lossless `.mcstructure` codec**: reads v1 and v2 (including v2 `compression=1` zlib), writes v1/v2, preserves unknown NBT fields, `block_position_data`, `entities`, and `structure_world_origin`.
- **Bedrock 1.26.70 catalog**: 1,507 blocks and state domains validated offline via `validate-block`.
- **Atomic batch & undo/redo**: `batch --dry-run` with rollback on any error.
- **Headless isometric PNG renderer**: Pillow-based, no GUI or display required.
- **MCP server**: `python -m bedrock_forge.mcp_server` over stdio.

## License

MIT (see `LICENSE`).
