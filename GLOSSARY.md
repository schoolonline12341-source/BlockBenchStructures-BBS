# Glossary

- **voxel**: One integer grid cell `(x, y, z)` with `y` up.
- **palette / palette index**: Deduped block permutation table (`block_palette`) and its 0-based integer reference.
- **primary layer / secondary layer**: Bedrock's two block-index layers (`block_indices[0]` and `block_indices[1]`, e.g., waterlogging).
- **structure void**: Palette index `-1`; leaves the existing world block untouched when loaded in Bedrock.
- **block state**: `minecraft:` identifier plus Bedrock state properties (`string`, `byte`, or `int`).
- **generator**: Parameterized code that emits a `VoxelGrid` from high-level arguments and a deterministic `seed`.
- **session**: Undoable editing state with `undo_stack`, `redo_stack`, and optional `auto_save`.
- **check**: Automated structural or format assertion (catalog validity, floating-cluster detection, round-trip).
