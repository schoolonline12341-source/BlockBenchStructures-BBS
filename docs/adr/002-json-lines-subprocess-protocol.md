# ADR-002: JSON-lines subprocess protocol as the only Python↔Rust boundary

- **Status:** accepted (M2)
- **Context:** Alternatives were a C-FFI extension module (build fragility
  across 3 OS × 3 Python versions) or duplicating logic in both languages
  (drift). A subprocess with newline-delimited JSON keeps one process
  boundary, is debuggable (`echo '{"op":"version"}' | forge-core`), and is
  identical on every platform.
- **Decision:** one request JSON object per stdin line, one response per
  stdout line: `{"ok": true, "data": ...}` / `{"ok": false, "error": {...}}`.
  Ops: `version`, `load` (`data_b64`), `dumps` (`grid` + `format_version` +
  `compression` + `include_secondary` → `data_b64`), `transform` (`grid` +
  `kind` → `grid`).
- **Consequences:** grid crossing the boundary is JSON (f64 numbers — all real
  values are < 2^53); large grids pay marshalling cost, which is why measured
  speedups are 1.3–2.7× rather than raw Rust. A future binary framing must
  keep byte-identical output (golden tests guard this).
