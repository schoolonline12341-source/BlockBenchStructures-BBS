"""Declarative recipes (P2.2): JSON documents composed of generator steps
and batch ops, applied atomically through the one executor
(:class:`bedrock_forge.session.Session`). See docs/recipe-format.md."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import mcstructure
from .generators import GENERATORS, generate
from .io_utils import safe_join
from .model import VoxelGrid
from .session import BatchError, Session


class RecipeError(ValueError):
    def __init__(self, code: str, message: str, step_index: int | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.step_index = step_index

    def to_dict(self) -> dict:
        d = {"code": self.code, "message": self.message}
        if self.step_index is not None:
            d["step_index"] = self.step_index
        return d


_REQUIRED = {"name", "steps"}
_KNOWN = {"name", "version", "bedrock_version", "seed", "steps", "export"}
SUPPORTED_RECIPE_VERSIONS = {1}  # versioned schema: unknown versions rejected


def load_recipe(path: str | Path) -> dict[str, Any]:
    p = safe_join(path)
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise RecipeError("bad_json", f"recipe is not valid JSON: {e}") from e
    if not isinstance(doc, dict):
        raise RecipeError("bad_recipe", "recipe must be a JSON object")
    unknown = set(doc) - _KNOWN
    if unknown:
        raise RecipeError("unknown_field", f"unknown recipe fields: {sorted(unknown)}")
    for k in _REQUIRED:
        if k not in doc:
            raise RecipeError("missing_field", f"recipe is missing required field {k!r}")
    ver = doc.get("version", 1)
    if not isinstance(ver, int) or ver not in SUPPORTED_RECIPE_VERSIONS:
        raise RecipeError("unsupported_version",
                          f"recipe schema version {ver!r} not supported "
                          f"(supported: {sorted(SUPPORTED_RECIPE_VERSIONS)})")
    if not isinstance(doc["name"], str) or not doc["name"]:
        raise RecipeError("bad_field_type", "'name' must be a non-empty string")
    if not isinstance(doc["steps"], list) or not doc["steps"]:
        raise RecipeError("bad_field_type", "'steps' must be a non-empty array")
    return doc


def apply_recipe(doc: dict[str, Any], dry_run: bool = False) -> tuple[VoxelGrid, dict[str, Any]]:
    """Run a recipe document; returns (grid, summary). Atomic: any step failure
    raises RecipeError with step_index and leaves nothing written."""
    seed = int(doc.get("seed", 42))
    sess = Session(grid=VoxelGrid.new((1, 1, 1)))  # placeholder, replaced by first generator step
    started = False
    for i, step in enumerate(doc["steps"]):
        if not isinstance(step, dict):
            raise RecipeError("bad_step", f"step {i} must be an object", step_index=i)
        try:
            if "generator" in step:
                kwargs = {k: v for k, v in step.items() if k != "generator"}
                kwargs.setdefault("seed", seed)
                grid = generate(step["generator"], **kwargs)
                sess = Session(grid=grid)
                started = True
            elif "op" in step:
                # ops may precede a generator (e.g. resize); they run on the
                # current grid — a 1x1x1 placeholder until a generator/resize.
                # Steps always apply in-memory (dry_run only suppresses export)
                # so state (e.g. resize) propagates across steps.
                sess.apply_batch([step], dry_run=False)
            else:
                raise RecipeError("bad_step", f"step {i} needs 'generator' or 'op'", step_index=i)
        except RecipeError:
            raise
        except BatchError as e:
            raise RecipeError(e.code, e.message, step_index=i) from e
        except (ValueError, KeyError) as e:
            raise RecipeError("step_failed", str(e), step_index=i) from e
    if not started and sess.grid.size == (1, 1, 1) and all("op" in st and st["op"] != "resize" for st in doc["steps"]):
        raise RecipeError("bad_recipe", "recipe has no generator or resize step")
    summary = {
        "name": doc["name"],
        "size": list(sess.grid.size),
        "palette_count": len(sess.grid.palette),
        "distinct_blocks": len(sess.grid.distinct_blocks()),
        "steps": len(doc["steps"]),
        "dry_run": dry_run,
    }
    return sess.grid, summary


def run_recipe_file(path: str | Path, dry_run: bool = False) -> tuple[VoxelGrid, dict[str, Any]]:
    doc = load_recipe(path)
    grid, summary = apply_recipe(doc, dry_run=dry_run)
    exp = doc.get("export") or {}
    out = exp.get("path")
    if out and not dry_run:
        mcstructure.dump(
            grid, out,
            format_version=int(exp.get("format_version", 2)),
            compression=int(exp.get("compression", 1)),
        )
        summary["exported"] = out
    return grid, summary


def recipe_from_build(grid: VoxelGrid, name: str, seed: int = 42,
                      generator: str = "medieval-house") -> dict[str, Any]:
    """Record a build as a recipe document (recipe from-build)."""
    return {
        "name": name,
        "version": 1,
        "bedrock_version": "1.26.70",
        "seed": int(seed),
        "steps": [{"generator": generator}],
        "export": {"path": f"{name}.mcstructure", "format_version": 2, "compression": 1},
    }


__all__ = ["RecipeError", "load_recipe", "apply_recipe", "run_recipe_file", "recipe_from_build"]
