# Constraints

1. **Headless only**: No GUI, no display server, no live Minecraft server/world connection.
2. **Offline build & test**: Fresh clone builds and passes `pytest` with no network access; block catalog (`src/bedrock_forge/catalog.json`) is committed.
3. **Permissive licensing**: MIT only; no GPL-3.0 code or Mojang assets vendored.
4. **Safety on untrusted input**: Malformed NBT raises structured errors (`NbtError` / `StructureError`), never panics; path-traversal protection via `safe_join`; atomic writes via `atomic_write_bytes`.
5. **Lossless `.mcstructure`**: Unknown root/structure/palette fields, `block_position_data`, `entities`, and `structure_world_origin` are preserved on round-trip.
