"""Committed Bedrock block/state catalog + validation.

The catalog (``catalog.json``) is derived from PrismarineJS/minecraft-data
Bedrock 1.26.70 ``blockStates.json`` + ``blocks.json`` (see
``tools/build_catalog.py`` and ``docs/REFERENCES.md``). It is committed so a
fresh clone validates offline with no network.

``validate-block`` and ``--json`` errors use this catalog: on an invalid
``minecraft:`` ID or state name/value, a structured error with valid
alternatives is returned and no corrupted permutation is written.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from . import nbt

_CATALOG_PATH = Path(__file__).with_name("catalog.json")

# Catalog state type -> NBT tag type used in .mcstructure palette entries.
# Grounded in the Bedrock .mcstructure spec (wiki.bedrock.dev/nbt/mcstructure):
# byte states serialize as TAG_Byte, int states as TAG_Int, string states as
# TAG_String, float states as TAG_Float. See docs/block-states.md.
STATE_TYPE_TO_NBT_TAG: dict[str, int] = {
    "byte": nbt.TAG_BYTE,
    "int": nbt.TAG_INT,
    "long": nbt.TAG_LONG,
    "float": nbt.TAG_FLOAT,
    "double": nbt.TAG_DOUBLE,
    "string": nbt.TAG_STRING,
    "bool": nbt.TAG_BYTE,
}


@dataclass
class CatalogError(Exception):
    code: str
    message: str
    block: str | None = None
    state: str | None = None
    valid_alternatives: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "code": self.code,
            "message": self.message,
            "block": self.block,
            "state": self.state,
            "valid_alternatives": self.valid_alternatives,
        }


_CATALOG_DIR = Path(__file__).resolve().parent / "catalogs"
DEFAULT_VERSION = "1.26.70"


def available_versions() -> list[str]:
    """Shipped catalog versions, sorted (newest last)."""
    vs = [DEFAULT_VERSION]
    if _CATALOG_DIR.is_dir():
        for f in _CATALOG_DIR.glob("catalog-*.json"):
            vs.append(f.stem[len("catalog-"):])
    return sorted(set(vs))


@lru_cache(maxsize=8)
def load_catalog(version: str = DEFAULT_VERSION) -> dict:
    """Load the committed catalog for ``version``.

    Shipped versions: see :func:`available_versions` (default 1.26.70 in
    ``catalog.json``, others in ``catalogs/catalog-<version>.json``).
    Unknown versions raise a structured error.
    """
    if version == DEFAULT_VERSION:
        path = _CATALOG_PATH
    else:
        path = _CATALOG_DIR / f"catalog-{version}.json"
    if not path.is_file():
        raise CatalogError(
            code="unknown_bedrock_version",
            message=f"Bedrock catalog version {version!r} is not shipped; available: {available_versions()}",
            valid_alternatives=available_versions(),
        )
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def catalog_version(catalog: dict) -> str:
    return str(catalog.get("bedrock_version", "1.26.70"))


def block_names(catalog: dict) -> list[str]:
    return sorted(catalog["blocks"].keys())


def get_block(catalog: dict, name: str) -> dict | None:
    return catalog["blocks"].get(name)


def normalize_block_name(name: str) -> str:
    """Ensure a ``minecraft:`` namespace prefix."""
    name = name.strip()
    if ":" not in name:
        return f"minecraft:{name}"
    return name


def validate_block(
    catalog: dict, name: str, states: dict[str, object] | None = None
) -> CatalogError | None:
    """Validate a block ID + states against the catalog.

    Returns ``None`` when valid, else a :class:`CatalogError` with valid
    alternatives. State values must match the catalog domain exactly
    (string states are strings, byte states are 0/1 ints, int states are ints).
    """
    norm = normalize_block_name(name)
    entry = catalog["blocks"].get(norm)
    if entry is None:
        # Suggest close matches (prefix / substring)
        base = norm.split(":", 1)[-1]
        cands = [b for b in catalog["blocks"] if base in b or b.endswith(base)]
        return CatalogError(
            code="unknown_block",
            message=f"Unknown block {norm!r}. Did you mean one of these?",
            block=norm,
            valid_alternatives=sorted(cands)[:10],
        )
    if states is None:
        return None
    valid_states: dict = entry.get("states", {})
    for sname, sval in states.items():
        if sname not in valid_states:
            return CatalogError(
                code="unknown_state",
                message=f"Block {norm} has no state {sname!r}.",
                block=norm,
                state=sname,
                valid_alternatives=sorted(valid_states.keys()),
            )
        domain = valid_states[sname]
        expected_type = domain["type"]
        values = domain["values"]
        # Type check (bool is subclass of int in Python; reject bools for int states)
        ok = False
        if expected_type == "string":
            ok = isinstance(sval, str) and sval in values
        elif expected_type == "byte":
            ok = isinstance(sval, int) and not isinstance(sval, bool) and sval in values
        elif expected_type == "int":
            ok = isinstance(sval, int) and not isinstance(sval, bool) and sval in values
        else:  # pragma: no cover - future types
            ok = sval in values
        if not ok:
            return CatalogError(
                code="invalid_state_value",
                message=(
                    f"State {sname!r} on {norm} must be one of {values} "
                    f"(type {expected_type}), got {sval!r}."
                ),
                block=norm,
                state=sname,
                valid_alternatives=[str(v) for v in values],
            )
    return None


def state_nbt_type(catalog: dict, name: str, state: str) -> int | None:
    """Return the NBT tag type a block state must be serialized with.

    Derived from the committed Prismarine catalog (see docs/block-states.md).
    Returns ``None`` when the block/state is unknown.
    """
    entry = get_block(catalog, normalize_block_name(name))
    if entry is None:
        return None
    domain = entry.get("states", {}).get(state)
    if domain is None:
        return None
    return STATE_TYPE_TO_NBT_TAG.get(domain.get("type"))


def default_states(catalog: dict, name: str) -> dict[str, object]:
    entry = get_block(catalog, normalize_block_name(name))
    if entry is None:
        return {}
    return dict(entry.get("default", {}))


def all_permutations(catalog: dict, name: str) -> list[dict[str, object]]:
    """Enumerate all valid permutations for a block (cartesian product of domains).

    Used by tests and by ``palette`` inspection. Capped at 4096 perms.
    """
    import itertools

    entry = get_block(catalog, normalize_block_name(name))
    if entry is None:
        return []
    states: dict = entry.get("states", {})
    if not states:
        return [{}]
    keys = sorted(states.keys())
    domains = [states[k]["values"] for k in keys]
    out = []
    for combo in itertools.product(*domains):
        out.append(dict(zip(keys, combo)))
        if len(out) >= 4096:
            break
    return out


__all__ = [
    "CatalogError",
    "load_catalog",
    "catalog_version",
    "block_names",
    "get_block",
    "normalize_block_name",
    "validate_block",
    "default_states",
    "all_permutations",
    "state_nbt_type",
    "STATE_TYPE_TO_NBT_TAG",
]
