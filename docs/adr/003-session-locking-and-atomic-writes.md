# ADR-003: Exclusive session locking + atomic writes

- **Status:** accepted (M3)
- **Context:** CLI-Anything pattern requires persistent session state safe
  for concurrent agents; untrusted paths must never escape the workspace.
- **Decision:** every session mutation runs under `SessionLock`
  (`fcntl.flock` / `msvcrt.locking`, non-blocking; second process gets a
  structured `session_locked` error). Session grid is written atomically
  (temp file + fsync + `os.replace`); undo/redo stacks persist in a
  `<session>.session.json` sidecar. All user paths go through `safe_join`
  (resolve + containment check, symlink-aware).
- **Consequences:** REPL/one-shot/MCP share identical semantics through the one
  executor (`Session.apply_batch`); batch is all-or-nothing with `op_index`.
