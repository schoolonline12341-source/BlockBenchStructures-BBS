# Block catalog (multi-version, P2.4)

Catalogs are generated from PrismarineJS/minecraft-data and committed, so a
fresh clone validates offline. Shipped versions:

| version | file | blocks |
|---|---|---|
| `1.20.0` | `src/bedrock_forge/catalogs/catalog-1.20.0.json` | 839 |
| `1.21.50` | `src/bedrock_forge/catalogs/catalog-1.21.50.json` | 1,253 |
| `1.26.70` (default) | `src/bedrock_forge/catalog.json` | 1,507 (25,047 permutations) |

Each catalog entry carries state names, types (bool/int/string or
`{min,max}` ranges) and defaults. Sources are credited in
`docs/REFERENCES.md`.

- `bedrock-forge --bedrock-version 1.21.50 ...` selects the catalog globally
  (CLI, REPL, batch, MCP `forge_score`, and `validate-block`).
  `available_versions()` lists the shipped set; an unknown version raises a
  structured `unknown_bedrock_version` error with the valid alternatives.
- `validate-block` checks block IDs and state values/types against the catalog
  (`unknown_block`, `unknown_state`, `invalid_state` error codes).
- Palette states are serialized with their **schema NBT tag type**
  (byte/int/float/string — see `docs/block-states.md`); a Python `bool` is
  never written as `Int`.
- The catalog is embedded in the wheel, so fresh offline installs validate
  blocks without network access.

## Regenerating

`tools/build_catalog.py` (network required, run by maintainers):

```sh
python tools/build_catalog.py --bedrock-version 1.26.70 --out src/bedrock_forge/catalog.json
```

Adding another version means committing
`src/bedrock_forge/catalogs/catalog-<version>.json` — `catalog.py` picks it up
automatically:

```sh
python tools/build_catalog.py --bedrock-version 1.21.90 --out src/bedrock_forge/catalogs/catalog-1.21.90.json
```
