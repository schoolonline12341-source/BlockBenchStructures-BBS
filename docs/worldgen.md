# World-gen readiness: connectors and behavior-pack scaffolding (P2.4)

## Jigsaw and structure blocks

`minecraft:jigsaw` and `minecraft:structure_block` are ordinary palette blocks
whose behavior lives in block-entity NBT stored in `block_position_data`
(keyed by flat ZYX cell index). Bedrock Forge:

- **recognizes** them (`bedrock-forge connectors [PATH]`, `forge_connectors`
  MCP tool): position, `id`, and fields (`name`, `target`, `pool`,
  `final_state`, `joint` for jigsaw; `mode` for structure blocks);
- **validates** them: a connector block without block-entity NBT, a malformed
  namespaced id (`namespace:path`, lowercase `[a-z0-9_.-]`), or a bad
  `structure_block` mode is reported as a structured problem and fails
  `check`;
- **preserves** them through `rot90`/`rot180`/`rot270`/`mirror_*`: cell keys
  and the nested `x`/`y`/`z` are remapped, and directional fields (`facing`,
  `rotation`, int `direction`) are rotated; `.mcstructure` v1/v2 round-trips
  (compressed or not) preserve `block_position_data` byte-for-byte semantics.

## Behavior-pack scaffolding

`bedrock-forge scaffold-bp [PATH] --out BP --namespace mystructure [--name house]`
copies a structure to `BP/structures/<namespace>/<name>.mcstructure`, so the
in-game structure id is `<namespace>:<name>` (e.g.
`BP/structures/mystructure/house.mcstructure` → `mystructure:house`).
Namespaces and names must match `^[a-z0-9_.-]+$`.

## Structure placement semantics (reference)

When a structure is placed via a structure block / world-gen, Bedrock applies:

- `facing_direction` — the direction the structure faces on placement;
- `adjustment_radius` — random horizontal offset applied around the placement
  position (0 = none);
- `grounded` / `unburied` / `block_intersection` — placement eligibility rules
  (whether the structure must sit on ground, must not be buried, and how
  intersecting blocks are handled);
- rotation happens **around the structure origin** (the `structure_world_origin`
  preserved in the file), not around the world origin;
- **no automatic waterlogging** — waterlogged states are whatever the file
  contains; Bedrock Forge never adds or removes `waterlogged`.

Sources: Bedrock-OSS/bedrock-wiki (structure block / jigsaw NBT), see
`docs/REFERENCES.md`.
