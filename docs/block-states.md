# Block-state NBT tag types in `.mcstructure`

Bedrock stores each palette entry (`structure.palette.default.block_palette[i]`) as:

```
{ "name": String, "states": Compound, "version": Int }
```

The `states` compound is **heterogeneously typed**: each state property has a
fixed NBT tag type defined by the block's Bedrock state schema. Writing the
wrong tag type produces a palette entry the game rejects or silently misreads.

## Type mapping (Bedrock 1.26.70 catalog)

| catalog state `type` (Prismarine `blockStates.json`) | NBT tag written |
|---|---|
| `byte` (booleans, small integral flags: `upside_down_bit`, `open_bit`, `hanging`, …) | `TAG_Byte` (1) |
| `int` (`weirdo_direction`, `direction`, `facing_direction`, `vine_direction_bits`, …) | `TAG_Int` (3) |
| `string` (`pillar_axis`, `minecraft:cardinal_direction`, `torch_facing_direction`, …) | `TAG_String` (8) |
| `float` / `double` (defensive; no vanilla 1.26.70 state uses these) | `TAG_Float` (5) / `TAG_Double` (6) |

Source: Bedrock `.mcstructure` spec (https://wiki.bedrock.dev/nbt/mcstructure) +
PrismarineJS/minecraft-data Bedrock 1.26.70 `blockStates.json` (`type` field),
committed as `src/bedrock_forge/catalog.json`.

## Rules implemented in `PaletteEntry.to_nbt` (`src/bedrock_forge/model.py`)

1. If the entry was parsed from a file (`raw` present), the original compound
   is re-emitted verbatim — import→export is type-preserving byte-for-byte.
2. Otherwise each state's tag type is resolved in order:
   parsed `state_types` → committed catalog (`catalog.state_nbt_type`) →
   Python-value heuristic (bool→Byte, float→Float, int→Int, str→String).
3. Python `bool` is always written as `TAG_Byte` 0/1, never `TAG_Int`.
4. State rotation/mirroring (`state_rotation.py`) re-encodes transformed
   states with the same resolved tag types.

Golden tests: `tests/test_state_tag_types.py` asserts tag types byte-for-byte
for v1, v2 and v2-compressed exports, plus a hypothesis property over
catalog-derived permutations.
