# Opt-in Bedrock CI (BDS) and `bah` interop — NOT a dependency

Bedrock Forge is fully offline and never requires a Minecraft Bedrock Server.
The only workflow that ships in this repo is **`.github/workflows/ci.yml`**
(offline: Rust core build+test, pytest, snapshot/MCP hash checks,
`skills-ref validate`, offline smoke test). Teams that want to validate
structures against a real BDS can opt in:

- **`bedrockci` BDS CI job (opt-in, EULA-gated, manual only):**
  [laurhinch/bedrockci](https://github.com/laurhinch/bedrockci) downloads a
  real Bedrock Dedicated Server (Linux) under the Minecraft EULA
  (`--accept-eula`) and can load `.mcstructure` files via structure blocks.
  A ready-to-enable template lives at **`docs/templates/bedrockci.yml`** — copy
  it to `.github/workflows/bedrockci.yml` in your fork and set the
  `ACCEPT_EULA` and `BDS_DOWNLOAD_URL` secrets. It is `workflow_dispatch`
  only: it never runs on push/PR, never in `ci.yml`, and never in the offline
  smoke test. It is not a build/runtime dependency.
- **`bah` interop (documented, optional):**
  [KurtThiemann/bedrock-addon-helper](https://github.com/KurtThiemann/bedrock-addon-helper)
  (`bah`) packages `.mcstructure` files from `tests/structures/` or a build
  dir into `.mcpack`/`.mcaddon` behavior packs with GameTests. Bedrock Forge
  reads/writes only the documented `.mcstructure` v1/v2 format and does not
  depend on `bah`; the template shows an optional packaging step.

Neither tool is required for `pytest`, `cargo test`, the offline smoke test,
or any feature of the CLI/MCP. `tests/test_release_hygiene.py` asserts that
this document's claims about `.github/workflows/` cannot drift from reality.
