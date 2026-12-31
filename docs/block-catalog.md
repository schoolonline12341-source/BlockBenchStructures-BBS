# Block catalog

The catalog (`src/bedrock_forge/catalog.json`, committed) is generated from
PrismarineJS/minecraft-data for **Bedrock 1.26.70**: 1,507 block IDs and
25,047 permutations, each with its state names, types (bool/int/string or
`{min,max}` ranges) and defaults. Sources are credited in `docs/REFERENCES.md`.

- `forge --bedrock-version 1.26.70 ...` selects the catalog (default
  `1.26.70`; the flag exists so multi-version catalogs can be added without
  code changes).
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

Adding another version means committing `catalog-<version>.json` and mapping
`--bedrock-version` to it in `catalog.py`.
