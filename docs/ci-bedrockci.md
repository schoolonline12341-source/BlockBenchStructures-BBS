# Opt-in Bedrock CI (BDS) and `bah` interop — NOT a dependency

Bedrock Forge is fully offline and never requires a Minecraft Bedrock Server.
Teams that want to validate structures against a real BDS can opt in:

- **`bedrockci` BDS CI job (opt-in, EULA-gated):** a separate, opt-in GitHub
  Actions workflow (not part of `.github/workflows/ci.yml`) downloads the BDS
  under the Minecraft EULA and loads exported `.mcstructure` files via a
  structure block. It is never a build/runtime dependency and never runs in
  the offline smoke test. Enable it per-repository with a secret holding the
  accepted EULA and a BDS download URL.
- **`bah` interop (documented, optional):** [BDS-Bah](https://github.com/bedrock-anything) style
  tooling can consume our export-only `.mcstructure` output; we read/write
  only the documented v1/v2 format and do not depend on `bah`.

Neither is required for `pytest`, `cargo test`, the offline smoke test, or any
feature of the CLI/MCP.
