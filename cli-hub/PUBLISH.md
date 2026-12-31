# Publishing Bedrock Forge to CLI-Hub

CLI-Hub's registry is `registry.json` in `HKUDS/CLI-Anything` (served at
hkuds.github.io/CLI-Anything). Publishing = a PR to that repo adding:

1. `registry-entry.json` (this directory, verbatim) appended to the `clis`
   array in `registry.json`;
2. the harness itself under `<name>/agent-harness/` in that repo (mirror of
   this repo's `src/bedrock_forge` + `pyproject.toml` entry point
   `cli-anything-bedrock-forge`), with `skills/bedrock-forge/SKILL.md` at the
   path named by `skill_md`.

Then verify discovery:

```bash
pip install cli-anything-hub
cli-hub install bedrock-forge     # after the registry PR merges
cli-hub launch bedrock-forge -- --help
```

Note: this session's working rules forbid opening PRs from the sandbox, so the
PR itself is left to the maintainer; the entry above is ready to paste.
