"""Filesystem helpers: path-traversal protection and atomic writes.

Every file the CLI reads or writes goes through :func:`safe_join` and
:func:`atomic_write_bytes` so a malformed path or interrupted write can never
corrupt an existing structure or escape the workspace.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path


class PathTraversalError(ValueError):
    """Raised when a path escapes the allowed base directory."""


def safe_join(path: str | os.PathLike, base: str | os.PathLike | None = None) -> Path:
    """Resolve ``path`` under ``base`` (default: current working directory).

    Workspace-root validator used for **every** user-supplied path (CLI, REPL,
    batch scripts, MCP tools):

    - Relative paths are joined to ``base`` and must stay inside it.
    - Absolute paths are allowed only when they resolve inside ``base``;
      any absolute path outside the workspace is rejected.
    - ``..`` segments and symlink escapes are rejected (``resolve()`` follows
      symlinks before the containment check).

    Raises :class:`PathTraversalError` on any escape.
    """
    b = Path(base).resolve() if base is not None else Path.cwd().resolve()
    p = Path(path)
    r = p.resolve() if p.is_absolute() else (b / p).resolve()
    if r != b and b not in r.parents:
        raise PathTraversalError(
            f"path {str(path)!r} escapes the workspace root {str(b)!r}"
        )
    return r


def atomic_write_bytes(path: str | os.PathLike, data: bytes) -> None:
    """Write ``data`` to ``path`` atomically (temp file + fsync + rename)."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{p.name}.", suffix=".tmp", dir=str(p.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def atomic_write_text(path: str | os.PathLike, text: str, encoding: str = "utf-8") -> None:
    atomic_write_bytes(path, text.encode(encoding))


def ensure_parent(path: str | os.PathLike) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)


__all__ = [
    "PathTraversalError",
    "safe_join",
    "atomic_write_bytes",
    "atomic_write_text",
    "ensure_parent",
]
