# References & Provenance

- **`.mcstructure` format**: [Bedrock Wiki — `.mcstructure`](https://wiki.bedrock.dev/nbt/mcstructure) (Bedrock-OSS/bedrock-wiki). Primary specification for `format_version` (1/2), `compression` (v2 partial zlib), ZYX `block_indices` ordering, `-1` structure void, `palette.default.block_palette`, and `block_position_data`.
- **Bedrock 1.26.70 block/state catalog**: [PrismarineJS/minecraft-data](https://github.com/PrismarineJS/minecraft-data) (`data/bedrock/1.26.70/blockStates.json` and `blocks.json`), transformed into `src/bedrock_forge/catalog.json` by `tools/build_catalog.py`.
- **Directional block-state encodings** (used by the versioned rotation table in `src/bedrock_forge/state_rotation.py`): [HiveGamesOSS/Chunker](https://github.com/HiveGamesOSS/Chunker) (MIT), `cli/.../bedrock/base/resolver/identifier/BedrockStateTypes.java` — `weirdo_direction` 0=E,1=W,2=S,3=N; door/trapdoor `direction` 0=E,1=S,2=W,3=N; 6-way `facing_direction` 0=DOWN,1=UP,2=N,3=S,4=W,5=E; `pillar_axis`/cardinal/torch strings are literal; `vine_direction_bits` bit0=S,1=W,2=N,3=E. Chunker itself is a study reference only — none of its code is vendored.
- **Block orientation concepts**: [Bedrock Wiki — Block Orientation](https://wiki.bedrock.dev/blocks/block-orientation) (Bedrock-OSS/bedrock-wiki).
- **CLI/Agent conventions**: Inspired by HKUDS/CLI-Anything (REPL default, `--json` envelope, `SKILL.md`) and agentskills.io.

## P2.4/P2.5 additions

- PrismarineJS/minecraft-data `data/bedrock/{1.20.0,1.21.50,1.26.70}/blockStates.json`
  and `blocks.json` (via the GitHub API) — multi-version block catalogs
  committed under `src/bedrock_forge/catalog.json` and
  `src/bedrock_forge/catalogs/`.
- Bedrock-OSS/bedrock-wiki — structure block (`facing_direction`,
  `adjustment_radius`, `grounded`/`unburied`/`block_intersection`, rotation
  around the structure origin, no automatic waterlogging) and jigsaw block
  NBT; see `docs/worldgen.md`.
- cli-anything harness conventions (`cli-anything-plugin/HARNESS.md`,
  `cli-anything-hub` registry) — CLI-Hub publish step documented in
  `docs/quality-program.md` / README release notes.
