# Constraints

1. **Headless only**: No GUI, no display server, no live Minecraft server/world connection.
2. **Offline build & test**: Fresh clone builds and passes `pytest` with no network access; block catalog (`src/bedrock_forge/catalog.json`) is committed.
3. **Permissive licensing**: MIT only; no GPL-3.0 code or Mojang assets vendored.
4. **Safety on untrusted input**: Malformed NBT raises structured errors (`NbtError` / `StructureError`), never panics; path-traversal protection via `safe_join`; atomic writes via `atomic_write_bytes`.
5. **Lossless `.mcstructure`**: Unknown root/structure/palette fields, `block_position_data`, `entities`, and `structure_world_origin` are preserved on round-trip.
6. **Block-state tag types**: palette states are serialized with their schema NBT tag type (byte/int/float/string per the committed catalog — see `docs/block-states.md`); a Python `bool` is never written as `Int`, an `int` is never written where Bedrock expects `Byte`/`Float`.
7. **Support rule for `check structure` / floating clusters** (`VoxelGrid.find_floating_clusters`): a solid voxel is *supported* iff reachable from the ground plane (`y=0`) through solid voxels where stacking **up** is free, **horizontal** moves consume a bounded overhang budget of `MAX_OVERHANG = 2` voxels (eaves/brackets/floor rims allowed, long cantilevers and sideways-attached high blocks beyond the budget are floating), and **hanging decorations** (vines, lanterns, torches, flower pots, chains, ladders, bells, paintings, trapdoors, signs, banners) are supported when attached to any supported neighbor. Doors and carpets are deliberately not exempt. Zero floating clusters is a hard gate for generated builds.
8. **Transform fidelity**: `rotate`/`mirror` must transform directional block states via the versioned table in `src/bedrock_forge/state_rotation.py`, remap `block_position_data` indices and block-entity/entity coordinates, and preserve unknown palette fields. Four 90° rotations or two mirrors must be semantically identity.

## Review and expiry rules

- This file is reviewed at every milestone commit and at least quarterly; each
  constraint carries an owner (the area module) and an expiry: a constraint
  expires only when a superseding ADR in `docs/adr/` is accepted AND the
  affected tests are updated in the same commit.
- New constraints must cite the measured evidence or the user requirement that
  motivates them (never "best practice" alone).
- `GLOSSARY.md` terms must match the code (`VoxelGrid`, `Session`, `safe_join`,
  transform kinds); rename in code and glossary together.
