"""Python <-> Rust core bridge.

The heavy paths (`.mcstructure` load/dump, transforms) run in the Rust core
(``crates/forge-core``) as a long-lived subprocess speaking JSON-lines on
stdin/stdout — one request per line, one response per line. This is the only
Python<->Rust boundary (see ARCHITECTURE.md). If the binary is unavailable the
pure-Python codec in :mod:`bedrock_forge.mcstructure` remains the fallback, so
the package never hard-depends on the toolchain.
"""

from __future__ import annotations

import base64
import json
import os
import subprocess
from pathlib import Path

from . import nbt
from .model import CURRENT_BLOCK_VERSION, PaletteEntry, VoxelGrid

_REPO_ROOT = Path(__file__).resolve().parents[2]
_CANDIDATE_BINS = [
    os.environ.get("BEDROCK_FORGE_RUST_CORE", ""),
    str(_REPO_ROOT / "target" / "release" / "forge-core"),
    str(_REPO_ROOT / "target" / "debug" / "forge-core"),
]


def binary_path() -> str | None:
    for c in _CANDIDATE_BINS:
        if c and os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    return None


def available() -> bool:
    return binary_path() is not None


# ---------------------------------------------------------------------------
# NBT tag <-> JSON ({"t": tag, "v": value}) — mirrors crates/forge-core nbt.rs
# ---------------------------------------------------------------------------

def _raw_to_json(elem: int, x: object) -> object:
    if elem in (nbt.TAG_BYTE, nbt.TAG_SHORT, nbt.TAG_INT, nbt.TAG_LONG):
        return int(x)  # type: ignore[arg-type]
    if elem in (nbt.TAG_FLOAT, nbt.TAG_DOUBLE):
        return float(x)  # type: ignore[arg-type]
    if elem == nbt.TAG_STRING:
        return str(x)
    if elem == nbt.TAG_BYTE_ARRAY:
        return base64.b64encode(bytes(x)).decode("ascii")  # type: ignore[arg-type]
    if elem == nbt.TAG_LIST:
        e2, vals = x  # type: ignore[misc]
        return {"e": e2, "i": [_raw_to_json(e2, v) for v in vals]}
    if elem == nbt.TAG_COMPOUND:
        return [[k, nbt_to_json(v)] for k, v in x.items()]  # type: ignore[union-attr]
    if elem in (nbt.TAG_INT_ARRAY, nbt.TAG_LONG_ARRAY):
        return [int(v) for v in x]  # type: ignore[arg-type]
    raise ValueError(f"unsupported list elem type {elem}")


def nbt_to_json(tag: nbt.NbtTag) -> dict:
    t = tag.type
    v: object
    if t in (nbt.TAG_BYTE, nbt.TAG_SHORT, nbt.TAG_INT, nbt.TAG_LONG):
        v = int(tag.value)
    elif t in (nbt.TAG_FLOAT, nbt.TAG_DOUBLE):
        v = float(tag.value)
    elif t == nbt.TAG_STRING:
        v = str(tag.value)
    elif t == nbt.TAG_BYTE_ARRAY:
        v = base64.b64encode(bytes(tag.value)).decode("ascii")
    elif t == nbt.TAG_LIST:
        e, vals = tag.value
        v = {"e": e, "i": [_raw_to_json(e, x) for x in vals]}
    elif t == nbt.TAG_COMPOUND:
        v = [[k, nbt_to_json(x)] for k, x in tag.value.items()]
    elif t in (nbt.TAG_INT_ARRAY, nbt.TAG_LONG_ARRAY):
        v = [int(x) for x in tag.value]
    else:
        raise ValueError(f"unsupported tag type {t}")
    return {"t": t, "v": v}


def _raw_from_json(elem: int, x: object) -> object:
    if elem in (nbt.TAG_BYTE, nbt.TAG_SHORT, nbt.TAG_INT, nbt.TAG_LONG):
        return int(x)  # type: ignore[arg-type]
    if elem in (nbt.TAG_FLOAT, nbt.TAG_DOUBLE):
        return float(x)  # type: ignore[arg-type]
    if elem == nbt.TAG_STRING:
        return str(x)
    if elem == nbt.TAG_BYTE_ARRAY:
        return base64.b64decode(x)  # type: ignore[arg-type]
    if elem == nbt.TAG_LIST:
        d = x  # type: ignore[assignment]
        e2 = int(d["e"])
        return (e2, [_raw_from_json(e2, v) for v in d["i"]])
    if elem == nbt.TAG_COMPOUND:
        return {k: nbt_from_json(v) for k, v in x}  # type: ignore[union-attr]
    if elem in (nbt.TAG_INT_ARRAY, nbt.TAG_LONG_ARRAY):
        return [int(v) for v in x]  # type: ignore[arg-type]
    raise ValueError(f"unsupported list elem type {elem}")


def nbt_from_json(d: dict) -> nbt.NbtTag:
    t = int(d["t"])
    v = d["v"]
    if t in (nbt.TAG_BYTE, nbt.TAG_SHORT, nbt.TAG_INT, nbt.TAG_LONG):
        return nbt.NbtTag(t, int(v))
    if t in (nbt.TAG_FLOAT, nbt.TAG_DOUBLE):
        return nbt.NbtTag(t, float(v))
    if t == nbt.TAG_STRING:
        return nbt.string(str(v))
    if t == nbt.TAG_BYTE_ARRAY:
        return nbt.byte_array(base64.b64decode(v))
    if t == nbt.TAG_LIST:
        e = int(v["e"])
        return nbt.list_(e, [_raw_from_json(e, x) for x in v["i"]])
    if t == nbt.TAG_COMPOUND:
        return nbt.compound({k: nbt_from_json(x) for k, x in v})
    if t == nbt.TAG_INT_ARRAY:
        return nbt.int_array([int(x) for x in v])
    if t == nbt.TAG_LONG_ARRAY:
        return nbt.long_array([int(x) for x in v])
    raise ValueError(f"unsupported tag type {t}")


# ---------------------------------------------------------------------------
# VoxelGrid <-> JSON — mirrors crates/forge-core grid.rs
# ---------------------------------------------------------------------------

def _entry_to_json(e: PaletteEntry) -> dict:
    states_j: list = []
    extra_j: list = []
    if e.raw is not None:
        raw_states = e.raw.get("states")
        if raw_states is not None and raw_states.type == nbt.TAG_COMPOUND:
            for k, tag in raw_states.value.items():
                states_j.append([k, nbt_to_json(tag)])
        for k, tag in e.raw.items():
            if k not in ("name", "states", "version"):
                extra_j.append([k, nbt_to_json(tag)])
    else:
        for k, val in e.states.items():
            t = e.state_tag_type(k)
            from .model import _state_tag
            states_j.append([k, nbt_to_json(_state_tag(t, val))])
    return {
        "name": e.name,
        "states": states_j,
        "version": int(e.version),
        "extra": extra_j,
    }


def grid_to_json(g: VoxelGrid) -> dict:
    return {
        "size": list(g.size),
        "primary": list(g.primary),
        "secondary": list(g.secondary),
        "palette": [_entry_to_json(e) for e in g.palette],
        "bpd": [[int(i), nbt_to_json(nbt.compound(dict(v)))] for i, v in g.block_position_data.items()],
        "entities": [nbt_to_json(nbt.compound(dict(e))) for e in g.entities],
        "origin": list(g.structure_world_origin),
        "format_version": int(g.format_version),
        "compression": int(g.compression),
        "extra_root": [[k, nbt_to_json(v)] for k, v in g.extra_root.items()],
        "extra_structure": [[k, nbt_to_json(v)] for k, v in g.extra_structure.items()],
    }


def _entry_from_json(d: dict) -> PaletteEntry:
    name = str(d["name"])
    version = int(d.get("version", CURRENT_BLOCK_VERSION))
    state_tags: dict[str, nbt.NbtTag] = {}
    for pair in d.get("states", []):
        state_tags[str(pair[0])] = nbt_from_json(pair[1])
    raw: dict[str, nbt.NbtTag] = {
        "name": nbt.string(name),
        "states": nbt.compound(state_tags),
        "version": nbt.integer(version),
    }
    for k, v in d.get("extra", []):
        raw[str(k)] = nbt_from_json(v)
    return PaletteEntry(
        name=name,
        states={k: t.value for k, t in state_tags.items()},
        version=version,
        raw=raw,
        state_types={k: t.type for k, t in state_tags.items()},
    )


def grid_from_json(d: dict) -> VoxelGrid:
    g = VoxelGrid(
        size=tuple(int(x) for x in d["size"]),
        primary=[int(x) for x in d["primary"]],
        secondary=[int(x) for x in d["secondary"]],
        palette=[_entry_from_json(e) for e in d.get("palette", [])],
        block_position_data={int(i): nbt.compound_dict(nbt_from_json(v)) for i, v in d.get("bpd", [])},
        entities=[nbt.compound_dict(nbt_from_json(e)) for e in d.get("entities", [])],
        structure_world_origin=tuple(int(x) for x in d.get("origin", [0, 0, 0])),
        format_version=int(d.get("format_version", 2)),
        compression=int(d.get("compression", 0)),
        extra_root={k: nbt_from_json(v) for k, v in d.get("extra_root", [])},
        extra_structure={k: nbt_from_json(v) for k, v in d.get("extra_structure", [])},
    )
    return g


# ---------------------------------------------------------------------------
# Subprocess protocol
# ---------------------------------------------------------------------------

class RustCoreError(RuntimeError):
    pass


class RustCore:
    """Long-lived `forge-core` subprocess (JSON-lines)."""

    def __init__(self, binary: str | None = None):
        self.binary = binary or binary_path()
        if not self.binary:
            raise RustCoreError("forge-core binary not found (set BEDROCK_FORGE_RUST_CORE or build crates/forge-core)")
        self._proc: subprocess.Popen | None = None

    def _start(self) -> subprocess.Popen:
        if self._proc is None or self._proc.poll() is not None:
            self._proc = subprocess.Popen(
                [self.binary],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
            )
        return self._proc

    def call(self, req: dict) -> dict:
        proc = self._start()
        assert proc.stdin is not None and proc.stdout is not None
        proc.stdin.write(json.dumps(req) + "\n")
        proc.stdin.flush()
        line = proc.stdout.readline()
        if not line:
            err = proc.stderr.read() if proc.stderr else ""
            raise RustCoreError(f"forge-core died: {err.strip()[:500]}")
        resp = json.loads(line)
        if not resp.get("ok"):
            e = resp.get("error", {})
            raise RustCoreError(f"{e.get('code', 'error')}: {e.get('message', '')}")
        return resp["data"]

    def version(self) -> dict:
        return self.call({"op": "version"})

    def loads(self, data: bytes) -> VoxelGrid:
        return grid_from_json(self.call({"op": "load", "data_b64": base64.b64encode(data).decode("ascii")}))

    def dumps(self, grid: VoxelGrid, format_version: int = 2, compression: int = 0) -> bytes:
        return self.dumps_opts(grid, format_version, compression, True)

    def dumps_opts(self, grid: VoxelGrid, format_version: int, compression: int,
                   include_secondary: bool = True) -> bytes:
        d = self.call({"op": "dumps", "grid": grid_to_json(grid),
                       "format_version": format_version, "compression": compression,
                       "include_secondary": include_secondary})
        return base64.b64decode(d["data_b64"])

    def transform(self, grid: VoxelGrid, kind: str) -> VoxelGrid:
        return grid_from_json(self.call({"op": "transform", "grid": grid_to_json(grid), "kind": kind}))

    def close(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            try:
                self._proc.stdin.close()  # type: ignore[union-attr]
                self._proc.wait(timeout=5)
            except Exception:
                self._proc.kill()
        self._proc = None


_default: RustCore | None = None


def default_core() -> RustCore:
    """Process-wide shared RustCore instance (lazy)."""
    global _default
    if _default is None:
        _default = RustCore()
    return _default
