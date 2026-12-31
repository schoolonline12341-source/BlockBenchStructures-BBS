# References & Provenance

- **`.mcstructure` format**: [Bedrock Wiki — `.mcstructure`](https://wiki.bedrock.dev/nbt/mcstructure) (Bedrock-OSS/bedrock-wiki). Primary specification for `format_version` (1/2), `compression` (v2 partial zlib), ZYX `block_indices` ordering, `-1` structure void, `palette.default.block_palette`, and `block_position_data`.
- **Bedrock 1.26.70 block/state catalog**: [PrismarineJS/minecraft-data](https://github.com/PrismarineJS/minecraft-data) (`data/bedrock/1.26.70/blockStates.json` and `blocks.json`), transformed into `src/bedrock_forge/catalog.json` by `tools/build_catalog.py`.
- **CLI/Agent conventions**: Inspired by HKUDS/CLI-Anything (REPL default, `--json` envelope, `SKILL.md`) and agentskills.io.
