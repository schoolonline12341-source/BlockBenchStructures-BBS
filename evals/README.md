# Evals

Deterministic, third-party-agent-style tasks that gate the CLI/MCP surface:

```sh
python evals/run_evals.py     # drives a live MCP stdio server; writes results.json
python -m pytest tests/test_evals.py
```

Each task in `tasks.json` is a natural-language request plus the exact tool
calls a correct agent makes — covering correct tool choice, valid arguments,
and recovery from structured errors (invalid enum, unknown tool, out-of-bounds
batch op with rollback). 10/10 tasks must pass.
