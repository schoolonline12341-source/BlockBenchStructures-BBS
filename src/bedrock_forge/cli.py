"""Bedrock Forge CLI & REPL (CLI-Anything layout).

Every command supports ``--json`` for machine-readable output:
    {"ok": true, "command": "...", "data": {...}}
or on error:
    {"ok": false, "command": "...", "error": {"code": "...", "message": "...", ...}}

Running with no subcommand starts the interactive REPL, which invokes the real
Click command tree (``invoke_without_command=True``): every line typed at the
``forge>`` prompt is dispatched through the same commands one-shot mode uses.
Session state is persisted to the session file under an exclusive lock
(see :class:`bedrock_forge.session.SessionStore`), with undo/redo, auto-save
after one-shot mutations, and ``--dry-run`` on every mutating command.
"""

from __future__ import annotations

import json
import shlex
import sys
from pathlib import Path
from typing import Any

import click

from . import __version__, mcstructure, nbt
from .catalog import CatalogError, load_catalog, validate_block
from .generators import GENERATORS, generate
from .io_utils import PathTraversalError, safe_join
from .model import VoxelGrid
from .render import ascii_layer, render_isometric
from .session import BatchError, Session, SessionLockedError, SessionStore
from . import checks, recipe as recipe_mod, schem, bbmodel
from .score import score_build

DEFAULT_SESSION_FILE = Path(".bedrock-forge-session.mcstructure")

SKILL_PATH = Path(__file__).resolve().parent / "skills" / "bedrock-forge" / "SKILL.md"


def _emit(ok: bool, command: str, as_json: bool, data: Any = None,
          error: dict | None = None, text: str | None = None) -> None:
    if as_json:
        payload: dict[str, Any] = {"ok": ok, "command": command}
        if ok:
            payload["data"] = data if data is not None else {}
        else:
            payload["error"] = error or {"code": "error", "message": "unknown error"}
        click.echo(json.dumps(payload))
    else:
        if ok:
            if text is not None:
                click.echo(text)
            elif data is not None:
                click.echo(json.dumps(data, indent=2))
        else:
            msg = (error or {}).get("message", "unknown error")
            click.echo(f"Error: {msg}", err=True)


def _parse_state_kv(items: tuple[str, ...]) -> dict[str, object]:
    out: dict[str, object] = {}
    for item in items:
        if "=" not in item:
            raise click.BadParameter(f"state must be key=value, got {item!r}")
        k, v = item.split("=", 1)
        if not k:
            raise click.BadParameter(f"state key must be non-empty, got {item!r}")
        if v == "true":
            out[k] = 1
        elif v == "false":
            out[k] = 0
        elif v.isdigit() or (v.startswith("-") and v[1:].isdigit()):
            out[k] = int(v)
        else:
            try:
                out[k] = float(v)
            except ValueError:
                out[k] = v
    return out


def _parse_int_triplet(raw: list[str], what: str) -> tuple[int, int, int]:
    """Parse exactly three integer coordinates with a structured error."""
    if len(raw) != 3:
        raise click.BadParameter(f"{what} expects 3 integer coordinates, got {len(raw)}: {raw!r}")
    try:
        return int(raw[0]), int(raw[1]), int(raw[2])
    except ValueError:
        raise click.BadParameter(
            f"{what} expects integer coordinates, got {raw!r} (non-integer value)"
        ) from None



def _palette_legend(grid: VoxelGrid) -> list[str]:
    """One legend line per palette entry: index, block, states."""
    lines = []
    for i, e in enumerate(grid.palette):
        states = ",".join(f"{k}={v}" for k, v in sorted(e.states.items()))
        lines.append(f"[{i:02d}] {e.name}" + (f" {{{states}}}" if states else ""))
    return lines


def _connector_summary(grid: VoxelGrid) -> list[dict]:
    """jigsaw / structure_block connector positions and directions from
    block-entity NBT, preserved (and direction-rotated) through transforms."""
    from .connectors import find_connectors
    return find_connectors(grid)


def _session_path(ctx: click.Context) -> Path:
    return Path(ctx.obj.get("session") or DEFAULT_SESSION_FILE)


def _load_active_grid(input_path: str | None, ctx: click.Context | None = None) -> VoxelGrid:
    p = Path(input_path) if input_path else (
        Path(ctx.obj["session"]) if ctx and ctx.obj and ctx.obj.get("session") else DEFAULT_SESSION_FILE
    )
    if not p.exists():
        raise FileNotFoundError(f"No structure at {p}. Run 'new' first or pass --input / 'open'.")
    return mcstructure.load(str(p))


@click.group(invoke_without_command=True)
@click.option("--bedrock-version", default="1.26.70", show_default=True,
              help="Bedrock block catalog version.")
@click.option("--session", default=None, help="Session file for stateful commands "
              f"(default: {DEFAULT_SESSION_FILE}).")
@click.pass_context
def main(ctx: click.Context, bedrock_version: str, session: str | None) -> None:
    """Bedrock Forge: AI-native headless Minecraft Bedrock structure editor."""
    ctx.ensure_object(dict)
    ctx.obj["bedrock_version"] = bedrock_version
    ctx.obj["session"] = session
    if ctx.invoked_subcommand is None:
        _run_repl(ctx.obj)


@main.command()
@click.option("--json", "as_json", is_flag=True, help="Emit structured JSON.")
@click.pass_context
def version(ctx: click.Context, as_json: bool) -> None:
    """Show Bedrock Forge and catalog version (contract-pinned JSON)."""
    bv = ctx.obj["bedrock_version"]
    data = {
        "version": __version__,
        "bedrock_version": bv,
        "generators": sorted(GENERATORS.keys()),
    }
    _emit(True, "version", as_json, data=data,
          text=f"bedrock-forge {__version__} (catalog {bv})")


@main.command("new")
@click.argument("generator_name", type=click.Choice(sorted(GENERATORS.keys())))
@click.option("--width", type=int, default=46, show_default=True)
@click.option("--depth", type=int, default=38, show_default=True)
@click.option("--stories", type=int, default=3, show_default=True)
@click.option("--seed", type=int, default=42, show_default=True)
@click.option("--style", type=str, default="timberframe", show_default=True,
              help="Wall style for house generators (timberframe|stone|plaster).")
@click.option("--out", type=str, default=None, help="Optional .mcstructure output path "
              "(default: the active session file).")
@click.option("--dry-run", is_flag=True, help="Validate the generator parameters without writing.")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_new(ctx: click.Context, generator_name: str, width: int, depth: int,
            stories: int, seed: int, style: str, out: str | None, dry_run: bool, as_json: bool) -> None:
    """Generate a new structure and store it in the active session."""
    try:
        grid = generate(generator_name, width=width, depth=depth, stories=stories,
                        seed=seed, style=style)
        target = out or str(_session_path(ctx))
        data = {
            "generator": generator_name,
            "style": style,
            "size": list(grid.size),
            "distinct_blocks": len(grid.distinct_blocks()),
            "palette_count": len(grid.palette),
            "session_file": target,
            "dry_run": dry_run,
        }
        if not dry_run:
            with SessionStore(target, bedrock_version=ctx.obj["bedrock_version"],
                              create_empty=True) as sess:
                sess.snapshot()
                sess.grid = grid
            data["written"] = True
        else:
            data["written"] = False
        _emit(True, "new", as_json, data=data,
              text=f"Generated {generator_name} {grid.size} -> {target}"
              + (" (dry-run, not written)" if dry_run else ""))
    except (ValueError, PathTraversalError, SessionLockedError) as e:
        _emit(False, "new", as_json,
              error=e.to_dict() if isinstance(e, SessionLockedError)
              else {"code": "new_failed", "message": str(e)})
        sys.exit(1)


@main.command("export")
@click.argument("out_path")
@click.option("--input", "in_path", default=None, help="Source .mcstructure (default: active session).")
@click.option("--format-version", type=click.Choice(["1", "2"]), default="2", show_default=True)
@click.option("--compression", type=click.Choice(["0", "1"]), default="0", show_default=True)
@click.option("--json", "as_json", is_flag=True)
def cmd_export(out_path: str, in_path: str | None, format_version: str,
               compression: str, as_json: bool) -> None:
    """Export the active session (or --input) to .mcstructure."""
    try:
        grid = _load_active_grid(in_path)
        fmt = int(format_version)
        comp = int(compression)
        mcstructure.dump(grid, out_path, format_version=fmt, compression=comp)
        data = {
            "out": out_path,
            "format_version": fmt,
            "compression": comp,
            "size": list(grid.size),
            "bytes": Path(out_path).stat().st_size,
        }
        _emit(True, "export", as_json, data=data,
              text=f"Exported {out_path} (v{fmt}, compression={comp})")
    except (FileNotFoundError, mcstructure.StructureError, PathTraversalError) as e:
        _emit(False, "export", as_json, error={"code": "export_failed", "message": str(e)})
        sys.exit(1)


@main.command("inspect")
@click.argument("path", required=False)
@click.option("--layer", type=int, default=None, help="Print ASCII slice at Y=layer.")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_inspect(ctx: click.Context, path: str | None, layer: int | None, as_json: bool) -> None:
    """Inspect a .mcstructure file or active session."""
    try:
        grid = _load_active_grid(path, ctx)
        cat = load_catalog(ctx.obj["bedrock_version"])
        errs = grid.validate(cat)
        if layer is not None:
            art = ascii_layer(grid, layer)
            legend = _palette_legend(grid)
            connectors = _connector_summary(grid)
            b = grid.bounds()
            data = {"size": list(grid.size), "layer": layer, "ascii": art,
                    "legend": legend,
                    "bounding_box": [list(b[0]), list(b[1])] if b else None,
                    "floating_clusters": len(grid.find_floating_clusters()),
                    "validation_errors": [e.to_dict() for e in errs],
                    "connectors": connectors}
            if as_json:
                _emit(True, "inspect", as_json, data=data)
            else:
                click.echo(art)
                click.echo(f"size={grid.size} bbox={data['bounding_box']} "
                           f"floating_clusters={data['floating_clusters']} "
                           f"validation_errors={len(data['validation_errors'])}")
                click.echo("legend:")
                for line in legend:
                    click.echo("  " + line)
                if connectors:
                    click.echo("connectors (jigsaw/structure_block):")
                    for c in connectors:
                        click.echo("  " + json.dumps(c))
            return
        data = {
            "size": list(grid.size),
            "format_version": grid.format_version,
            "compression": grid.compression,
            "palette_count": len(grid.palette),
            "distinct_blocks": len(grid.distinct_blocks()),
            "floating_clusters": len(grid.find_floating_clusters()),
            "validation_errors": [e.to_dict() for e in errs],
        }
        _emit(True, "inspect", as_json, data=data)
    except (FileNotFoundError, IndexError, mcstructure.StructureError) as e:
        _emit(False, "inspect", as_json, error={"code": "inspect_failed", "message": str(e)})
        sys.exit(1)


@main.command("render")
@click.argument("path", required=False)
@click.option("--out", "out_path", required=True, help="Output PNG path.")
@click.option("--tile", type=int, default=8, show_default=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_render(ctx: click.Context, path: str | None, out_path: str, tile: int, as_json: bool) -> None:
    """Render an isometric PNG of a structure."""
    try:
        grid = _load_active_grid(path, ctx)
        w, h = render_isometric(grid, out_path, tile=tile)
        data = {"out": out_path, "width": w, "height": h}
        _emit(True, "render", as_json, data=data, text=f"Rendered {out_path} ({w}x{h})")
    except (FileNotFoundError, mcstructure.StructureError, PathTraversalError) as e:
        _emit(False, "render", as_json, error={"code": "render_failed", "message": str(e)})
        sys.exit(1)


@main.command("validate-block")
@click.argument("block_name")
@click.option("--state", "states", multiple=True, help="State key=value (repeatable).")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_validate_block(ctx: click.Context, block_name: str,
                       states: tuple[str, ...], as_json: bool) -> None:
    """Validate a Bedrock block ID and optional state values."""
    try:
        cat = load_catalog(ctx.obj["bedrock_version"])
        parsed = _parse_state_kv(states)
        err = validate_block(cat, block_name, parsed if parsed else None)
        if err is not None:
            _emit(False, "validate-block", as_json, error=err.to_dict())
            sys.exit(1)
        _emit(True, "validate-block", as_json,
              data={"block": block_name, "states": parsed, "valid": True},
              text=f"OK: {block_name} {parsed}")
    except (CatalogError, click.BadParameter) as e:
        err_d = e.to_dict() if isinstance(e, CatalogError) else {"code": "bad_param", "message": str(e)}
        _emit(False, "validate-block", as_json, error=err_d)
        sys.exit(1)


_TRANSFORM_KINDS = ("rot90", "rot180", "rot270", "mirror_x", "mirror_z", "transpose", "identity")


def _apply_transform(ctx: click.Context, kind: str, in_path: str | None,
                     out_path: str | None, command: str, dry_run: bool,
                     as_json: bool) -> None:
    try:
        grid = _load_active_grid(in_path, ctx)
        out = grid.transformed(kind)
        target = out_path or (in_path or str(_session_path(ctx)))
        data = {"kind": kind, "in_size": list(grid.size), "out_size": list(out.size),
                "out": target, "dry_run": dry_run}
        if not dry_run:
            mcstructure.dump(out, target, format_version=grid.format_version,
                             compression=grid.compression)
            data["written"] = True
        else:
            data["written"] = False
        _emit(True, command, as_json, data=data,
              text=f"{'Would rotate' if dry_run else 'Rotated'} {kind}: {grid.size} -> {out.size}")
    except (FileNotFoundError, mcstructure.StructureError, PathTraversalError, ValueError) as e:
        _emit(False, command, as_json, error={"code": f"{command}_failed", "message": str(e)})
        sys.exit(1)


@main.command("rotate")
@click.argument("path", required=False)
@click.option("--kind", type=click.Choice(_TRANSFORM_KINDS), default="rot90", show_default=True)
@click.option("--out", "out_path", default=None, help="Output path (default: overwrite input/session).")
@click.option("--dry-run", is_flag=True, help="Compute the transform without writing.")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_rotate(ctx: click.Context, path: str | None, kind: str, out_path: str | None,
               dry_run: bool, as_json: bool) -> None:
    """Rotate the structure 90/180/270 degrees, transforming directional states."""
    _apply_transform(ctx, kind, path, out_path, "rotate", dry_run, as_json)


@main.command("mirror")
@click.argument("path", required=False)
@click.option("--axis", type=click.Choice(["x", "z"]), default="x", show_default=True)
@click.option("--out", "out_path", default=None, help="Output path (default: overwrite input/session).")
@click.option("--dry-run", is_flag=True, help="Compute the mirror without writing.")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_mirror(ctx: click.Context, path: str | None, axis: str, out_path: str | None,
               dry_run: bool, as_json: bool) -> None:
    """Mirror the structure across the X or Z axis, flipping handedness states."""
    _apply_transform(ctx, f"mirror_{axis}", path, out_path, "mirror", dry_run, as_json)


# ---------------------------------------------------------------------------
# Session commands (persistent state under exclusive lock, undo/redo, auto-save)
# ---------------------------------------------------------------------------

@main.command("open")
@click.argument("path")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_open(ctx: click.Context, path: str, as_json: bool) -> None:
    """Open a .mcstructure as the active session (copied into the session file)."""
    try:
        src = safe_join(path)
        grid = mcstructure.loads(src.read_bytes())
        target = str(_session_path(ctx))
        with SessionStore(target, bedrock_version=ctx.obj["bedrock_version"],
                          create_empty=True) as sess:
            sess.snapshot()
            sess.grid = grid
        _emit(True, "open", as_json,
              data={"opened": path, "session_file": target, "size": list(grid.size)},
              text=f"Opened {path} -> {target} {grid.size}")
    except (FileNotFoundError, mcstructure.StructureError, PathTraversalError,
            SessionLockedError) as e:
        _emit(False, "open", as_json,
              error=e.to_dict() if isinstance(e, SessionLockedError)
              else {"code": "open_failed", "message": str(e)})
        sys.exit(1)


@main.command("save")
@click.option("--out", "out_path", default=None, help="Output path (default: session file).")
@click.option("--format-version", type=click.Choice(["1", "2"]), default=None)
@click.option("--compression", type=click.Choice(["0", "1"]), default=None)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_save(ctx: click.Context, out_path: str | None, format_version: str | None,
             compression: str | None, as_json: bool) -> None:
    """Save the active session to a .mcstructure file."""
    try:
        target = out_path or str(_session_path(ctx))
        with SessionStore(_session_path(ctx), bedrock_version=ctx.obj["bedrock_version"]) as sess:
            grid = sess.grid
            fmt = int(format_version) if format_version else grid.format_version
            comp = int(compression) if compression is not None else grid.compression
            mcstructure.dump(grid, target, format_version=fmt, compression=comp)
        _emit(True, "save", as_json,
              data={"out": target, "size": list(grid.size), "format_version": fmt,
                    "compression": comp, "bytes": Path(safe_join(target)).stat().st_size},
              text=f"Saved {target}")
    except (FileNotFoundError, mcstructure.StructureError, PathTraversalError,
            SessionLockedError) as e:
        _emit(False, "save", as_json,
              error=e.to_dict() if isinstance(e, SessionLockedError)
              else {"code": "save_failed", "message": str(e)})
        sys.exit(1)


@main.command("status")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_status(ctx: click.Context, as_json: bool) -> None:
    """Show active session status (size, palette, undo/redo depth, file)."""
    try:
        target = _session_path(ctx)
        with SessionStore(target, bedrock_version=ctx.obj["bedrock_version"]) as sess:
            data = {
                "session_file": str(target),
                "exists": True,
                "size": list(sess.grid.size),
                "palette_count": len(sess.grid.palette),
                "distinct_blocks": len(sess.grid.distinct_blocks()),
                "undo_depth": len(sess.undo_stack),
                "redo_depth": len(sess.redo_stack),
                "bedrock_version": sess.bedrock_version,
            }
        _emit(True, "status", as_json, data=data)
    except (FileNotFoundError, SessionLockedError) as e:
        if isinstance(e, SessionLockedError):
            _emit(False, "status", as_json, error=e.to_dict())
            sys.exit(1)
        _emit(True, "status", as_json,
              data={"session_file": str(_session_path(ctx)), "exists": False,
                    "undo_depth": 0, "redo_depth": 0})


@main.command("undo")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_undo(ctx: click.Context, as_json: bool) -> None:
    """Undo the last session mutation."""
    try:
        with SessionStore(_session_path(ctx), bedrock_version=ctx.obj["bedrock_version"]) as sess:
            ok = sess.undo()
        _emit(True, "undo", as_json, data={"undone": ok, "size": list(sess.grid.size)},
              text="undone" if ok else "nothing to undo")
    except (FileNotFoundError, SessionLockedError) as e:
        _emit(False, "undo", as_json,
              error=e.to_dict() if isinstance(e, SessionLockedError)
              else {"code": "undo_failed", "message": str(e)})
        sys.exit(1)


@main.command("redo")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_redo(ctx: click.Context, as_json: bool) -> None:
    """Redo the last undone session mutation."""
    try:
        with SessionStore(_session_path(ctx), bedrock_version=ctx.obj["bedrock_version"]) as sess:
            ok = sess.redo()
        _emit(True, "redo", as_json, data={"redone": ok, "size": list(sess.grid.size)},
              text="redone" if ok else "nothing to redo")
    except (FileNotFoundError, SessionLockedError) as e:
        _emit(False, "redo", as_json,
              error=e.to_dict() if isinstance(e, SessionLockedError)
              else {"code": "redo_failed", "message": str(e)})
        sys.exit(1)


@main.command("set")
@click.argument("coords", nargs=3, type=str)
@click.argument("block")
@click.argument("states", nargs=-1)
@click.option("--dry-run", is_flag=True, help="Validate without writing.")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_set(ctx: click.Context, coords: tuple[str, str, str], block: str,
            states: tuple[str, ...], dry_run: bool, as_json: bool) -> None:
    """Set one cell: ``set X Y Z BLOCK [state=value ...]``."""
    try:
        x, y, z = _parse_int_triplet(list(coords), "set")
        parsed = _parse_state_kv(states)
        ops = [{"op": "set", "x": x, "y": y, "z": z, "block": block, "states": parsed}]
        with SessionStore(_session_path(ctx), bedrock_version=ctx.obj["bedrock_version"]) as sess:
            res = sess.apply_batch(ops, dry_run=dry_run)
        _emit(True, "set", as_json,
              data={"x": x, "y": y, "z": z, "block": block, **res})
    except click.BadParameter as e:
        _emit(False, "set", as_json, error={"code": "bad_param", "message": str(e)})
        sys.exit(2)
    except BatchError as e:
        _emit(False, "set", as_json, error=e.to_dict())
        sys.exit(1)
    except (FileNotFoundError, SessionLockedError) as e:
        _emit(False, "set", as_json,
              error=e.to_dict() if isinstance(e, SessionLockedError)
              else {"code": "set_failed", "message": str(e)})
        sys.exit(1)


@main.command("fill")
@click.argument("coords", nargs=6, type=str)
@click.argument("block")
@click.argument("states", nargs=-1)
@click.option("--dry-run", is_flag=True, help="Validate without writing.")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_fill(ctx: click.Context, coords: tuple[str, ...], block: str,
             states: tuple[str, ...], dry_run: bool, as_json: bool) -> None:
    """Fill a box: ``fill X0 Y0 Z0 X1 Y1 Z1 BLOCK [state=value ...]``."""
    try:
        nums = _parse_int_triplet(list(coords[:3]), "fill min") 
        nums2 = _parse_int_triplet(list(coords[3:]), "fill max")
        parsed = _parse_state_kv(states)
        ops = [{"op": "fill", "min": list(nums), "max": list(nums2),
                "block": block, "states": parsed}]
        with SessionStore(_session_path(ctx), bedrock_version=ctx.obj["bedrock_version"]) as sess:
            res = sess.apply_batch(ops, dry_run=dry_run)
        _emit(True, "fill", as_json, data={"min": list(nums), "max": list(nums2),
                                            "block": block, **res})
    except click.BadParameter as e:
        _emit(False, "fill", as_json, error={"code": "bad_param", "message": str(e)})
        sys.exit(2)
    except BatchError as e:
        _emit(False, "fill", as_json, error=e.to_dict())
        sys.exit(1)
    except (FileNotFoundError, SessionLockedError) as e:
        _emit(False, "fill", as_json,
              error=e.to_dict() if isinstance(e, SessionLockedError)
              else {"code": "fill_failed", "message": str(e)})
        sys.exit(1)


@main.command("batch")
@click.argument("ops_file")
@click.option("--input", "in_path", default=None)
@click.option("--out", "out_path", default=None)
@click.option("--dry-run", is_flag=True, help="Validate and simulate without writing.")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_batch(ctx: click.Context, ops_file: str, in_path: str | None,
              out_path: str | None, dry_run: bool, as_json: bool) -> None:
    """Apply an atomic JSON batch of operations (rollback on any failure)."""
    try:
        if in_path:
            grid = mcstructure.load(in_path)
            target = out_path or str(_session_path(ctx))
            with SessionStore(target, bedrock_version=ctx.obj["bedrock_version"],
                              create_empty=True) as sess:
                sess.snapshot()
                sess.grid = grid
        ops = json.loads(safe_join(ops_file).read_text(encoding="utf-8"))
        if not isinstance(ops, list):
            raise BatchError("invalid_ops", "Batch file must be a JSON array of operations.")
        target = out_path or in_path or str(_session_path(ctx))
        with SessionStore(target, bedrock_version=ctx.obj["bedrock_version"],
                          create_empty=True) as sess:
            res = sess.apply_batch(ops, dry_run=dry_run)
        _emit(True, "batch", as_json, data=res)
    except BatchError as e:
        _emit(False, "batch", as_json, error=e.to_dict())
        sys.exit(1)
    except (FileNotFoundError, json.JSONDecodeError, mcstructure.StructureError,
            PathTraversalError, SessionLockedError) as e:
        _emit(False, "batch", as_json,
              error=e.to_dict() if isinstance(e, SessionLockedError)
              else {"code": "batch_failed", "message": str(e)})
        sys.exit(1)



# ---------------------------------------------------------------------------
# Editing grammar (P2.1): thin CLI wrappers — every command builds batch ops
# and runs them through the ONE executor (Session.apply_batch), identical to
# REPL / batch files / MCP forge_batch.
# ---------------------------------------------------------------------------

def _run_ops(ctx: click.Context, command: str, ops: list[dict], as_json: bool,
             dry_run: bool = False, out: str | None = None) -> None:
    try:
        target = out or str(_session_path(ctx))
        with SessionStore(target, bedrock_version=ctx.obj["bedrock_version"],
                          create_empty=True) as sess:
            if not Path(target).exists() and not out:
                pass
            res = sess.apply_batch(ops, dry_run=dry_run)
        _emit(True, command, as_json, data={**res, "command": command})
    except BatchError as e:
        _emit(False, command, as_json, error=e.to_dict())
        sys.exit(1)
    except (FileNotFoundError, SessionLockedError) as e:
        _emit(False, command, as_json,
              error=e.to_dict() if isinstance(e, SessionLockedError)
              else {"code": f"{command}_failed", "message": str(e)})
        sys.exit(1)


def _vec3_opt(name: str):
    return click.option(name, nargs=3, type=int, required=True, help=f"{name.upper()} as three ints.")


@main.command("box")
@_vec3_opt("--min")
@_vec3_opt("--max")
@click.argument("block")
@click.option("--state", "states", multiple=True)
@click.option("--dry-run", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_box(ctx, min, max, block, states, dry_run, as_json):
    """Fill a solid box: box --min X Y Z --max X Y Z BLOCK [k=v...]."""
    _run_ops(ctx, "box", [{"op": "box", "min": list(min), "max": list(max), "block": block,
                            "states": _parse_state_kv(states)}], as_json, dry_run)


@main.command("hollow-box")
@_vec3_opt("--min")
@_vec3_opt("--max")
@click.argument("block")
@click.option("--state", "states", multiple=True)
@click.option("--dry-run", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_hollow_box(ctx, min, max, block, states, dry_run, as_json):
    """Shell of a box (walls/floor/ceiling): hollow-box --min .. --max .. BLOCK."""
    _run_ops(ctx, "hollow-box", [{"op": "hollow-box", "min": list(min), "max": list(max),
                                  "block": block, "states": _parse_state_kv(states)}], as_json, dry_run)


@main.command("line")
@_vec3_opt("--p0")
@_vec3_opt("--p1")
@click.argument("block")
@click.option("--state", "states", multiple=True)
@click.option("--dry-run", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_line(ctx, p0, p1, block, states, dry_run, as_json):
    """3D line between two points: line --p0 X Y Z --p1 X Y Z BLOCK."""
    _run_ops(ctx, "line", [{"op": "line", "p0": list(p0), "p1": list(p1), "block": block,
                            "states": _parse_state_kv(states)}], as_json, dry_run)


@main.command("plane")
@_vec3_opt("--min")
@_vec3_opt("--max")
@click.option("--axis", type=click.Choice(["x", "y", "z"]), required=True)
@click.argument("block")
@click.option("--state", "states", multiple=True)
@click.option("--dry-run", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_plane(ctx, min, max, axis, block, states, dry_run, as_json):
    """Plane perpendicular to an axis inside a region."""
    _run_ops(ctx, "plane", [{"op": "plane", "min": list(min), "max": list(max), "axis": axis,
                             "block": block, "states": _parse_state_kv(states)}], as_json, dry_run)


@main.command("cylinder")
@click.option("--center", nargs=2, type=int, required=True, help="CX CZ")
@click.option("--y0", type=int, required=True)
@click.option("--y1", type=int, required=True)
@click.option("--radius", type=float, required=True)
@click.option("--axis", type=click.Choice(["x", "y", "z"]), default="y", show_default=True)
@click.argument("block")
@click.option("--state", "states", multiple=True)
@click.option("--dry-run", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_cylinder(ctx, center, y0, y1, radius, axis, block, states, dry_run, as_json):
    """Cylinder: cylinder --center CX CZ --y0 Y --y1 Y --radius R BLOCK."""
    _run_ops(ctx, "cylinder", [{"op": "cylinder", "center": list(center), "y0": y0, "y1": y1,
                               "radius": radius, "axis": axis, "block": block,
                               "states": _parse_state_kv(states)}], as_json, dry_run)


@main.command("sphere")
@_vec3_opt("--center")
@click.option("--radius", type=float, required=True)
@click.option("--hollow", is_flag=True)
@click.argument("block")
@click.option("--state", "states", multiple=True)
@click.option("--dry-run", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_sphere(ctx, center, radius, hollow, block, states, dry_run, as_json):
    """Sphere: sphere --center X Y Z --radius R [--hollow] BLOCK."""
    _run_ops(ctx, "sphere", [{"op": "sphere", "center": list(center), "radius": radius,
                             "hollow": hollow, "block": block,
                             "states": _parse_state_kv(states)}], as_json, dry_run)


@main.command("stairs")
@_vec3_opt("--min")
@_vec3_opt("--max")
@click.argument("block")
@click.option("--facing", type=int, default=0, show_default=True, help="weirdo_direction 0=E 1=W 2=S 3=N")
@click.option("--upside-down", is_flag=True)
@click.option("--state", "states", multiple=True)
@click.option("--dry-run", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_stairs(ctx, min, max, block, facing, upside_down, states, dry_run, as_json):
    """Stair run filling a box."""
    _run_ops(ctx, "stairs", [{"op": "stairs", "min": list(min), "max": list(max), "block": block,
                             "facing": facing, "upside_down": upside_down,
                             "states": _parse_state_kv(states)}], as_json, dry_run)


@main.command("slab")
@_vec3_opt("--min")
@_vec3_opt("--max")
@click.argument("block")
@click.option("--upper", is_flag=True)
@click.option("--state", "states", multiple=True)
@click.option("--dry-run", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_slab(ctx, min, max, block, upper, states, dry_run, as_json):
    """One-block-thick slab layer in a region."""
    _run_ops(ctx, "slab", [{"op": "slab", "min": list(min), "max": list(max), "block": block,
                           "upper": upper, "states": _parse_state_kv(states)}], as_json, dry_run)


@main.command("wall")
@_vec3_opt("--p0")
@_vec3_opt("--p1")
@click.option("--height", type=int, required=True)
@click.argument("block")
@click.option("--state", "states", multiple=True)
@click.option("--dry-run", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_wall(ctx, p0, p1, height, block, states, dry_run, as_json):
    """Vertical wall along a line: wall --p0 X Y Z --p1 X Y Z --height H BLOCK."""
    _run_ops(ctx, "wall", [{"op": "wall", "p0": list(p0), "p1": list(p1), "height": height,
                           "block": block, "states": _parse_state_kv(states)}], as_json, dry_run)


@main.command("rotated-box")
@_vec3_opt("--center")
@_vec3_opt("--size")
@click.option("--quarter-turns", type=int, default=0, show_default=True)
@click.argument("block")
@click.option("--state", "states", multiple=True)
@click.option("--dry-run", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_rotated_box(ctx, center, size, quarter_turns, block, states, dry_run, as_json):
    """Box rotated about Y through quarter-turns*90 degrees around center."""
    _run_ops(ctx, "rotated-box", [{"op": "rotated-box", "center": list(center), "size": list(size),
                                   "quarter_turns": quarter_turns, "block": block,
                                   "states": _parse_state_kv(states)}], as_json, dry_run)


@main.command("extrude")
@click.argument("profile_file", type=str)
@click.option("--y0", type=int, required=True)
@click.option("--y1", type=int, required=True)
@click.argument("block")
@click.option("--state", "states", multiple=True)
@click.option("--dry-run", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_extrude(ctx, profile_file, y0, y1, block, states, dry_run, as_json):
    """Extrude a 2D profile (JSON array of [x,z]) from y0 to y1."""
    profile = json.loads(safe_join(profile_file).read_text(encoding="utf-8"))
    _run_ops(ctx, "extrude", [{"op": "extrude", "profile": profile, "y0": y0, "y1": y1,
                               "block": block, "states": _parse_state_kv(states)}], as_json, dry_run)


@main.command("copy")
@_vec3_opt("--src-min")
@_vec3_opt("--src-max")
@_vec3_opt("--dst-min")
@click.option("--dry-run", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_copy(ctx, src_min, src_max, dst_min, dry_run, as_json):
    """Copy a region inside the grid (paste)."""
    _run_ops(ctx, "copy", [{"op": "copy", "src_min": list(src_min), "src_max": list(src_max),
                             "dst_min": list(dst_min)}], as_json, dry_run)


@main.command("array")
@_vec3_opt("--src-min")
@_vec3_opt("--src-max")
@_vec3_opt("--offset")
@click.option("--count", type=int, required=True)
@click.option("--dry-run", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_array(ctx, src_min, src_max, offset, count, dry_run, as_json):
    """Repeat a region count times along offset."""
    _run_ops(ctx, "array", [{"op": "array", "src_min": list(src_min), "src_max": list(src_max),
                             "offset": list(offset), "count": count}], as_json, dry_run)


@main.command("noise")
@_vec3_opt("--min")
@_vec3_opt("--max")
@click.argument("block")
@click.option("--seed", type=int, default=0, show_default=True)
@click.option("--threshold", type=float, default=0.5, show_default=True)
@click.option("--base", type=str, default=None)
@click.option("--state", "states", multiple=True)
@click.option("--dry-run", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_noise(ctx, min, max, block, seed, threshold, base, states, dry_run, as_json):
    """Deterministic value-noise terrain fill."""
    _run_ops(ctx, "noise", [{"op": "noise", "min": list(min), "max": list(max), "block": block,
                            "seed": seed, "threshold": threshold, "base": base,
                            "states": _parse_state_kv(states)}], as_json, dry_run)


@main.command("clear")
@_vec3_opt("--min")
@_vec3_opt("--max")
@click.option("--layer", type=click.Choice(["primary", "secondary"]), default="primary", show_default=True)
@click.option("--dry-run", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_clear(ctx, min, max, layer, dry_run, as_json):
    """Clear a region to structure void."""
    _run_ops(ctx, "clear", [{"op": "clear", "min": list(min), "max": list(max), "layer": layer}],
             as_json, dry_run)


@main.command("palette")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_palette(ctx, as_json):
    """List the session palette (index, block, states)."""
    try:
        with SessionStore(_session_path(ctx), bedrock_version=ctx.obj["bedrock_version"]) as sess:
            data = {"palette": [
                {"index": i, "name": e.name, "states": {k: v for k, v in e.states.items()}}
                for i, e in enumerate(sess.grid.palette)]}
        _emit(True, "palette", as_json, data=data)
    except (FileNotFoundError, SessionLockedError) as e:
        _emit(False, "palette", as_json,
              error=e.to_dict() if isinstance(e, SessionLockedError) else {"code": "palette_failed", "message": str(e)})
        sys.exit(1)


@main.command("stats")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_stats(ctx, as_json):
    """Session stats: size, filled cells, bounding box, block histogram."""
    try:
        with SessionStore(_session_path(ctx), bedrock_version=ctx.obj["bedrock_version"]) as sess:
            g = sess.grid
            data = {"size": list(g.size), "volume": g.volume,
                    "filled": sum(1 for v in g.primary if v != -1),
                    "bounds": [list(b) for b in g.bounds()] if g.bounds() else None,
                    "palette_count": len(g.palette),
                    "histogram": g.block_counts()}
        _emit(True, "stats", as_json, data=data)
    except (FileNotFoundError, SessionLockedError) as e:
        _emit(False, "stats", as_json,
              error=e.to_dict() if isinstance(e, SessionLockedError) else {"code": "stats_failed", "message": str(e)})
        sys.exit(1)


@main.command("history")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_history(ctx, as_json):
    """Session history: undo/redo depths and sizes."""
    try:
        with SessionStore(_session_path(ctx), bedrock_version=ctx.obj["bedrock_version"]) as sess:
            data = {"undo_depth": len(sess.undo_stack), "redo_depth": len(sess.redo_stack),
                    "undo_sizes": [list(g.size) for g in sess.undo_stack[-5:]],
                    "redo_sizes": [list(g.size) for g in sess.redo_stack[-5:]],
                    "current_size": list(sess.grid.size)}
        _emit(True, "history", as_json, data=data)
    except (FileNotFoundError, SessionLockedError) as e:
        _emit(False, "history", as_json,
              error=e.to_dict() if isinstance(e, SessionLockedError) else {"code": "history_failed", "message": str(e)})
        sys.exit(1)


@main.command("snapshot")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_snapshot(ctx, as_json):
    """Force a session snapshot (persisted undo point)."""
    try:
        with SessionStore(_session_path(ctx), bedrock_version=ctx.obj["bedrock_version"]) as sess:
            sess.snapshot()
            data = {"undo_depth": len(sess.undo_stack)}
        _emit(True, "snapshot", as_json, data=data)
    except (FileNotFoundError, SessionLockedError) as e:
        _emit(False, "snapshot", as_json,
              error=e.to_dict() if isinstance(e, SessionLockedError) else {"code": "snapshot_failed", "message": str(e)})
        sys.exit(1)


@main.command("info")
@click.argument("path", required=False)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_info(ctx, path, as_json):
    """Full info on a file or the session: summary + validation + floats."""
    try:
        grid = _load_active_grid(path, ctx)
        cat = load_catalog(ctx.obj["bedrock_version"])
        errs = grid.validate(cat)
        data = {"size": list(grid.size), "palette_count": len(grid.palette),
                "distinct_blocks": len(grid.distinct_blocks()),
                "filled": sum(1 for v in grid.primary if v != -1),
                "bounds": [list(b) for b in grid.bounds()] if grid.bounds() else None,
                "format_version": grid.format_version, "compression": grid.compression,
                "floating_clusters": len(grid.find_floating_clusters()),
                "validation_errors": [e.to_dict() for e in errs]}
        _emit(True, "info", as_json, data=data)
    except (FileNotFoundError, mcstructure.StructureError) as e:
        _emit(False, "info", as_json, error={"code": "info_failed", "message": str(e)})
        sys.exit(1)


@main.command("diff")
@click.argument("path_a")
@click.argument("path_b")
@click.option("--json", "as_json", is_flag=True)
def cmd_diff(path_a: str, path_b: str, as_json: bool) -> None:
    """Compare two .mcstructure files: size, block counts, silhouette diff."""
    try:
        ga = mcstructure.load(path_a)
        gb = mcstructure.load(path_b)
        ca, cb = ga.block_counts(), gb.block_counts()
        keys = sorted(set(ca) | set(cb))
        diffs = {k: {"a": ca.get(k, 0), "b": cb.get(k, 0)} for k in keys if ca.get(k, 0) != cb.get(k, 0)}
        same_cells = ga.size == gb.size and sum(
            1 for i in range(min(len(ga.primary), len(gb.primary))) if ga.primary[i] == gb.primary[i])
        total = min(len(ga.primary), len(gb.primary))
        data = {"a": path_a, "b": path_b, "size_a": list(ga.size), "size_b": list(gb.size),
                "block_count_diffs": diffs, "same_size": ga.size == gb.size,
                "same_cells": same_cells, "total_cells": total}
        _emit(True, "diff", as_json, data=data)
    except (FileNotFoundError, mcstructure.StructureError, PathTraversalError) as e:
        _emit(False, "diff", as_json, error={"code": "diff_failed", "message": str(e)})
        sys.exit(1)



# ---------------------------------------------------------------------------
# Recipes, checks, import/export formats (P2.2)
# ---------------------------------------------------------------------------

@main.command("recipe")
@click.argument("action", type=click.Choice(["apply", "export", "from-build"]))
@click.argument("path", required=False)
@click.option("--out", "out_path", default=None, help="Output .mcstructure (apply/export) or recipe JSON (from-build).")
@click.option("--dry-run", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_recipe(ctx: click.Context, action: str, path: str | None, out_path: str | None,
               dry_run: bool, as_json: bool) -> None:
    """Declarative recipes: recipe apply R.json | recipe export R.json | recipe from-build [session]."""
    try:
        if action == "apply":
            if not path:
                raise recipe_mod.RecipeError("missing_path", "recipe apply needs a recipe JSON path")
            grid, summary = recipe_mod.run_recipe_file(path, dry_run=dry_run)
            if out_path and not dry_run:
                mcstructure.dump(grid, out_path, format_version=2, compression=1)
                summary["exported"] = out_path
            _emit(True, "recipe", as_json, data={"action": action, **summary})
        elif action == "export":
            if not path:
                raise recipe_mod.RecipeError("missing_path", "recipe export needs a recipe JSON path")
            doc = recipe_mod.load_recipe(path)
            _emit(True, "recipe", as_json, data={"action": action, "recipe": doc})
        else:  # from-build
            grid = _load_active_grid(path, ctx)
            doc = recipe_mod.recipe_from_build(grid, name=Path(out_path or "build").stem)
            if out_path:
                from .io_utils import atomic_write_text
                atomic_write_text(safe_join(out_path), json.dumps(doc, indent=2))
            _emit(True, "recipe", as_json, data={"action": action, "recipe": doc,
                                                  "session_size": list(grid.size)})
    except (recipe_mod.RecipeError, FileNotFoundError, mcstructure.StructureError,
            PathTraversalError) as e:
        _emit(False, "recipe", as_json,
              error=e.to_dict() if isinstance(e, recipe_mod.RecipeError)
              else {"code": "recipe_failed", "message": str(e)})
        sys.exit(1)


@main.command("check")
@click.argument("path", required=False)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_check(ctx: click.Context, path: str | None, as_json: bool) -> None:
    """Full structural check: catalog validation, floating clusters, door
    clearance, enclosed interior, bounds, histogram."""
    try:
        grid = _load_active_grid(path, ctx)
        report = checks.check_structure(grid)
        _emit(True, "check", as_json, data=report,
              text=f"check: {'OK' if report['ok'] else 'FAILED'} "
                   f"({report['floating_clusters']} floating clusters, "
                   f"{len(report['validation_errors'])} validation errors, "
                   f"{len(report['door_clearance_problems'])} door clearance problems)")
        if not report["ok"]:
            sys.exit(1)
    except (FileNotFoundError, mcstructure.StructureError) as e:
        _emit(False, "check", as_json, error={"code": "check_failed", "message": str(e)})
        sys.exit(1)


@main.command("explain")
@click.argument("path", required=False)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_explain(ctx: click.Context, path: str | None, as_json: bool) -> None:
    """Explain validation/structural failures and possible remediation
    (read-only; never changes the build)."""
    try:
        grid = _load_active_grid(path, ctx)
        report = checks.check_structure(grid)
        data = {"ok": report["ok"], "remediation": report["remediation"],
                "floating_clusters": report["floating_clusters"],
                "validation_errors": report["validation_errors"],
                "door_clearance_problems": report["door_clearance_problems"],
                "connector_problems": report["connector_problems"]}
        _emit(True, "explain", as_json, data=data,
              text=json.dumps(data["remediation"], indent=2))
    except (FileNotFoundError, mcstructure.StructureError) as e:
        _emit(False, "explain", as_json, error={"code": "explain_failed", "message": str(e)})
        sys.exit(1)


@main.command("import-schem")
@click.argument("schem_path")
@click.option("--out", "out_path", required=True)
@click.option("--json", "as_json", is_flag=True)
def cmd_import_schem(schem_path: str, out_path: str, as_json: bool) -> None:
    """Import a Sponge v2/v3 .schem (Java) into a Bedrock .mcstructure."""
    try:
        data = safe_join(schem_path).read_bytes()
        grid, stats = schem.load_schem(data)
        mcstructure.dump(grid, out_path, format_version=2, compression=1)
        _emit(True, "import-schem", as_json,
              data={"in": schem_path, "out": out_path, **stats},
              text=f"Imported {schem_path} -> {out_path} {stats['size']} "
                   f"({stats['mapped']} mapped, {stats['dropped']} dropped)")
    except (schem.SchemError, FileNotFoundError, mcstructure.StructureError,
            PathTraversalError) as e:
        _emit(False, "import-schem", as_json,
              error={"code": "import_failed", "message": str(e)})
        sys.exit(1)


@main.command("export-bbmodel")
@click.argument("path", required=False)
@click.option("--out", "out_path", required=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_export_bbmodel(ctx: click.Context, path: str | None, out_path: str, as_json: bool) -> None:
    """Export Bedrock geometry JSON (.bbmodel-style) for a structure."""
    try:
        grid = _load_active_grid(path, ctx)
        n = bbmodel.dump_bbmodel(grid, out_path)
        _emit(True, "export-bbmodel", as_json,
              data={"out": out_path, "bytes": n, "palette_count": len(grid.palette)},
              text=f"Exported {out_path} ({n} bytes)")
    except (FileNotFoundError, mcstructure.StructureError, PathTraversalError) as e:
        _emit(False, "export-bbmodel", as_json, error={"code": "bbmodel_failed", "message": str(e)})
        sys.exit(1)



# ---------------------------------------------------------------------------
# Connectors, BP scaffolding, quality score (P2.4 / P2.5)
# ---------------------------------------------------------------------------

@main.command("connectors")
@click.argument("path", required=False)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_connectors(ctx: click.Context, path: str | None, as_json: bool) -> None:
    """List jigsaw/structure_block connectors (position, fields) and validate them."""
    from .connectors import find_connectors, validate_connectors
    try:
        grid = _load_active_grid(path, ctx)
        conns = find_connectors(grid)
        problems = validate_connectors(grid)
        _emit(True, "connectors", as_json,
              data={"connectors": conns, "problems": problems, "count": len(conns)},
              text=f"{len(conns)} connector(s), {len(problems)} problem(s)")
        if problems:
            sys.exit(1)
    except (FileNotFoundError, mcstructure.StructureError) as e:
        _emit(False, "connectors", as_json, error={"code": "connectors_failed", "message": str(e)})
        sys.exit(1)


@main.command("scaffold-bp")
@click.argument("path", required=False)
@click.option("--out", "bp_root", required=True, help="Behavior-pack root (the BP/ dir).")
@click.option("--namespace", default="mystructure", show_default=True,
              help="Structure namespace: BP/structures/<namespace>/<name>.mcstructure.")
@click.option("--name", "name", default=None, help="Structure name (default: input file stem).")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_scaffold_bp(ctx: click.Context, path: str | None, bp_root: str, namespace: str,
                    name: str | None, as_json: bool) -> None:
    """Copy a .mcstructure into BP/structures/<namespace>/<name>.mcstructure.

    Namespace rule: the structure id is <namespace>:<name> (e.g.
    BP/structures/mystructure/house.mcstructure -> mystructure:house).
    See docs/worldgen.md for facing_direction, adjustment_radius,
    grounded/unburied/block_intersection placement semantics.
    """
    import re, shutil
    try:
        if not re.match(r"^[a-z0-9_.-]+$", namespace):
            raise ValueError(f"invalid namespace {namespace!r} (lowercase a-z 0-9 _ . - only)")
        grid = _load_active_grid(path, ctx)
        src = Path(path) if path else Path(_session_path(ctx))
        sname = name or src.stem
        if not re.match(r"^[a-z0-9_.-]+$", sname):
            raise ValueError(f"invalid structure name {sname!r}")
        dest = safe_join(bp_root) / "structures" / namespace / f"{sname}.mcstructure"
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(safe_join(str(src)), dest)
        _emit(True, "scaffold-bp", as_json,
              data={"structure_id": f"{namespace}:{sname}", "dest": str(dest),
                    "size": list(grid.size)},
              text=f"{namespace}:{sname} -> {dest}")
    except (FileNotFoundError, mcstructure.StructureError, PathTraversalError, ValueError) as e:
        _emit(False, "scaffold-bp", as_json, error={"code": "scaffold_failed", "message": str(e)})
        sys.exit(1)


@main.command("score")
@click.argument("path", required=False)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_score(ctx: click.Context, path: str | None, as_json: bool) -> None:
    """Quality score with hard gates for a build (see docs/quality-program.md)."""
    try:
        grid = _load_active_grid(path, ctx)
        rep = score_build(grid, ctx.obj["bedrock_version"])
        failed = ",".join(k for k, v in rep["gates"].items() if not v) or "none"
        _emit(True, "score", as_json, data=rep,
              text=f"score {rep['score']}/100 pass={rep['pass']} failed_gates={failed}")
        if not rep["pass"]:
            sys.exit(1)
    except (FileNotFoundError, mcstructure.StructureError) as e:
        _emit(False, "score", as_json, error={"code": "score_failed", "message": str(e)})
        sys.exit(1)


# ---------------------------------------------------------------------------
# Phase 1 editor surface: selections, clipboard, layers (all via the ONE batch
# executor — identical semantics in one-shot CLI, REPL, batch files, MCP).
# ---------------------------------------------------------------------------

@main.group("select")
def select_grp() -> None:
    """Manage the current selection (box/sphere/cylinder/plane/clear)."""


def _add_opt(f):
    return click.option("--add", is_flag=True, help="Add to the existing selection instead of replacing it.")(f)


@select_grp.command("box")
@_vec3_opt("--min")
@_vec3_opt("--max")
@_add_opt
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def select_box(ctx, min, max, add, as_json):
    """Select an inclusive box: ``select box --min X Y Z --max X Y Z``."""
    _run_ops(ctx, "select box", [{"op": "select-box", "min": list(min), "max": list(max), "add": add}], as_json)


@select_grp.command("sphere")
@click.option("--center", nargs=3, type=int, required=True)
@click.option("--radius", type=float, required=True)
@click.option("--hollow", is_flag=True)
@_add_opt
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def select_sphere(ctx, center, radius, hollow, add, as_json):
    """Select a sphere: ``select sphere --center X Y Z --radius R``."""
    _run_ops(ctx, "select sphere", [{"op": "select-sphere", "center": list(center),
                                     "radius": radius, "hollow": hollow, "add": add}], as_json)


@select_grp.command("cylinder")
@click.option("--center", nargs=2, type=int, required=True, help="Cross-section center C0 C1.")
@click.option("--a0", "a0", type=int, required=True, help="Extent start along --axis.")
@click.option("--a1", "a1", type=int, required=True, help="Extent end along --axis (inclusive).")
@click.option("--radius", type=float, required=True)
@click.option("--axis", type=click.Choice(["x", "y", "z"]), default="y", show_default=True)
@_add_opt
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def select_cylinder(ctx, center, a0, a1, radius, axis, add, as_json):
    """Select a cylinder: ``select cylinder --center X Z --a0 Y0 --a1 Y1 --radius R``."""
    _run_ops(ctx, "select cylinder", [{"op": "select-cylinder", "center": list(center), "a0": a0,
                                       "a1": a1, "radius": radius, "axis": axis, "add": add}], as_json)


@select_grp.command("plane")
@_vec3_opt("--min")
@_vec3_opt("--max")
@click.option("--axis", type=click.Choice(["x", "y", "z"]), required=True)
@_add_opt
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def select_plane(ctx, min, max, axis, add, as_json):
    """Select a one-cell-thick plane: ``select plane --min X Y Z --max X Y Z --axis y``."""
    _run_ops(ctx, "select plane", [{"op": "select-plane", "min": list(min), "max": list(max),
                                   "axis": axis, "add": add}], as_json)


@select_grp.command("clear")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def select_clear(ctx, as_json):
    """Clear the current selection."""
    _run_ops(ctx, "select clear", [{"op": "select-clear"}], as_json)


@main.group("selection")
def selection_grp() -> None:
    """Inspect the current selection."""


@selection_grp.command("info")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def selection_info(ctx, as_json):
    """Selection bounds, volume, filled count, and block histogram."""
    try:
        with SessionStore(_session_path(ctx), bedrock_version=ctx.obj["bedrock_version"]) as sess:
            data = {"selection": sess.editor.selection.info(sess.grid)}
        _emit(True, "selection info", as_json, data=data,
              text=json.dumps(data["selection"], indent=2))
    except (FileNotFoundError, SessionLockedError) as e:
        _emit(False, "selection info", as_json,
              error=e.to_dict() if isinstance(e, SessionLockedError)
              else {"code": "no_session", "message": str(e)})
        sys.exit(1)


@main.command("copy")
@click.option("--min", "mn", nargs=3, type=int, default=None, help="Region min (default: selection).")
@click.option("--max", "mx", nargs=3, type=int, default=None, help="Region max (default: selection).")
@click.option("--dry-run", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_copy(ctx, mn, mx, dry_run, as_json):
    """Copy the selection (or --min/--max region) to the clipboard."""
    op: dict = {"op": "clipboard-copy"}
    if mn is not None and mx is not None:
        op["min"], op["max"] = list(mn), list(mx)
    _run_ops(ctx, "copy", [op], as_json, dry_run=dry_run)


@main.command("cut")
@click.option("--min", "mn", nargs=3, type=int, default=None)
@click.option("--max", "mx", nargs=3, type=int, default=None)
@click.option("--dry-run", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_cut(ctx, mn, mx, dry_run, as_json):
    """Copy the selection to the clipboard and erase it from the grid."""
    op: dict = {"op": "clipboard-cut"}
    if mn is not None and mx is not None:
        op["min"], op["max"] = list(mn), list(mx)
    _run_ops(ctx, "cut", [op], as_json, dry_run=dry_run)


@main.command("erase")
@click.option("--dry-run", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_erase(ctx, dry_run, as_json):
    """Erase the current selection from the grid (clipboard unchanged)."""
    _run_ops(ctx, "erase", [{"op": "erase-selection"}], as_json, dry_run=dry_run)


@main.command("paste")
@click.option("--at", nargs=3, type=int, default=None, help="Absolute origin corner X Y Z.")
@click.option("--offset", nargs=3, type=int, default=None, help="Offset DX DY DZ from the clipboard origin.")
@click.option("--anchor", is_flag=True, help="Paste at the current selection's min corner.")
@click.option("--resize", is_flag=True, help="Grow the grid (max 512/axis) if the paste does not fit.")
@click.option("--dry-run", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_paste(ctx, at, offset, anchor, resize, dry_run, as_json):
    """Paste the clipboard: ``paste --at X Y Z`` | ``--offset DX DY DZ`` | ``--anchor``."""
    op: dict = {"op": "paste", "resize": resize}
    modes = sum(1 for m in (at, offset, anchor) if m)
    if modes != 1:
        _emit(False, "paste", as_json, error={"code": "bad_param",
              "message": "paste needs exactly one of --at, --offset, --anchor"})
        sys.exit(2)
    if at is not None:
        op["at"] = list(at)
    if offset is not None:
        op["offset"] = list(offset)
    if anchor:
        op["anchor"] = True
    _run_ops(ctx, "paste", [op], as_json, dry_run=dry_run)


@main.command("duplicate")
@click.option("--offset", nargs=3, type=int, required=True, help="DX DY DZ from the selection's min corner.")
@click.option("--dry-run", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_duplicate(ctx, offset, dry_run, as_json):
    """Duplicate the selection at selection-min + offset."""
    _run_ops(ctx, "duplicate", [{"op": "duplicate", "offset": list(offset)}], as_json, dry_run=dry_run)


@main.command("move")
@click.option("--at", nargs=3, type=int, default=None)
@click.option("--offset", nargs=3, type=int, default=None)
@click.option("--dry-run", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_move(ctx, at, offset, dry_run, as_json):
    """Move the selection: ``move --at X Y Z`` or ``move --offset DX DY DZ``."""
    op: dict = {"op": "move-selection"}
    if (at is None) == (offset is None):
        _emit(False, "move", as_json, error={"code": "bad_param",
              "message": "move needs exactly one of --at, --offset"})
        sys.exit(2)
    if at is not None:
        op["at"] = list(at)
    else:
        op["offset"] = list(offset)
    _run_ops(ctx, "move", [op], as_json, dry_run=dry_run)


@main.group("clipboard")
def clipboard_grp() -> None:
    """Inspect the clipboard."""


@clipboard_grp.command("info")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def clipboard_info(ctx, as_json):
    """Clipboard origin, size, cell count, and block histogram."""
    try:
        with SessionStore(_session_path(ctx), bedrock_version=ctx.obj["bedrock_version"]) as sess:
            cb = sess.editor.clipboard
            data = {"clipboard": cb.info() if cb else {"empty": True}}
        _emit(True, "clipboard info", as_json, data=data,
              text=json.dumps(data["clipboard"], indent=2))
    except (FileNotFoundError, SessionLockedError) as e:
        _emit(False, "clipboard info", as_json,
              error=e.to_dict() if isinstance(e, SessionLockedError)
              else {"code": "no_session", "message": str(e)})
        sys.exit(1)


@main.group("layers")
def layers_grp() -> None:
    """Named editor layers: list/add/rename/select/toggle/lock/unlock/delete."""


@layers_grp.command("list")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def layers_list(ctx, as_json):
    """List layers with visible/locked flags and the active layer."""
    try:
        with SessionStore(_session_path(ctx), bedrock_version=ctx.obj["bedrock_version"]) as sess:
            data = {"layers": sess.editor.layers.info()}
        _emit(True, "layers list", as_json, data=data,
              text=json.dumps(data["layers"], indent=2))
    except (FileNotFoundError, SessionLockedError) as e:
        _emit(False, "layers list", as_json,
              error=e.to_dict() if isinstance(e, SessionLockedError)
              else {"code": "no_session", "message": str(e)})
        sys.exit(1)


def _layers_op(ctx, command, op, as_json, dry_run=False):
    _run_ops(ctx, command, [op], as_json, dry_run=dry_run)


@layers_grp.command("add")
@click.argument("name")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def layers_add(ctx, name, as_json):
    """Add a layer: ``layers add walls``."""
    _layers_op(ctx, "layers add", {"op": "layers-add", "name": name}, as_json)


@layers_grp.command("rename")
@click.argument("old")
@click.argument("new")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def layers_rename(ctx, old, new, as_json):
    """Rename a layer: ``layers rename old new``."""
    _layers_op(ctx, "layers rename", {"op": "layers-rename", "from": old, "to": new}, as_json)


@layers_grp.command("select")
@click.argument("name")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def layers_select(ctx, name, as_json):
    """Make a layer active: ``layers select walls``."""
    _layers_op(ctx, "layers select", {"op": "layers-select", "name": name}, as_json)


@layers_grp.command("toggle")
@click.argument("name")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def layers_toggle(ctx, name, as_json):
    """Toggle a layer's visibility: ``layers toggle walls``."""
    _layers_op(ctx, "layers toggle", {"op": "layers-toggle", "name": name}, as_json)


@layers_grp.command("lock")
@click.argument("name")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def layers_lock(ctx, name, as_json):
    """Lock a layer (mutations on the active locked layer are rejected)."""
    _layers_op(ctx, "layers lock", {"op": "layers-lock", "name": name, "locked": True}, as_json)


@layers_grp.command("unlock")
@click.argument("name")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def layers_unlock(ctx, name, as_json):
    """Unlock a layer: ``layers unlock walls``."""
    _layers_op(ctx, "layers unlock", {"op": "layers-lock", "name": name, "locked": False}, as_json)


@layers_grp.command("delete")
@click.argument("name")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def layers_delete(ctx, name, as_json):
    """Delete a layer (the last layer cannot be deleted)."""
    _layers_op(ctx, "layers delete", {"op": "layers-delete", "name": name}, as_json)


# ---------------------------------------------------------------------------
# Phase 2 structural commands (all via the ONE batch executor).
# ---------------------------------------------------------------------------

@main.command("snap")
@_vec3_opt("--min")
@_vec3_opt("--max")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_snap(ctx, min, max, as_json):
    """Normalize + clamp a region to the grid and select it: ``snap --min X Y Z --max X Y Z``."""
    _run_ops(ctx, "snap", [{"op": "snap", "min": list(min), "max": list(max)}], as_json)


@main.command("align")
@click.option("--axis", type=click.Choice(["x", "y", "z"]), required=True)
@click.option("--edge", type=click.Choice(["min", "max", "center"]), required=True)
@click.option("--to", type=int, required=True, help="Target coordinate on the axis.")
@click.option("--resize", is_flag=True)
@click.option("--dry-run", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_align(ctx, axis, edge, to, resize, dry_run, as_json):
    """Paste the clipboard so its EDGE on AXIS lands on TO (other axes at the selection anchor)."""
    _run_ops(ctx, "align", [{"op": "align", "axis": axis, "edge": edge, "to": to, "resize": resize}],
             as_json, dry_run=dry_run)


@main.command("distribute")
@click.option("--axis", type=click.Choice(["x", "y", "z"]), required=True)
@click.option("--count", type=int, required=True)
@click.option("--from", "frm", type=int, required=True)
@click.option("--to", type=int, required=True)
@click.option("--resize", is_flag=True)
@click.option("--dry-run", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_distribute(ctx, axis, count, frm, to, resize, dry_run, as_json):
    """Paste the clipboard COUNT times evenly spaced from FROM to TO on AXIS."""
    _run_ops(ctx, "distribute", [{"op": "distribute", "axis": axis, "count": count,
                                  "from": frm, "to": to, "resize": resize}], as_json, dry_run=dry_run)


@main.command("rotate-region")
@click.option("--kind", type=click.Choice(["rot90", "rot180", "rot270", "transpose"]), required=True)
@_vec3_opt("--min")
@_vec3_opt("--max")
@click.option("--pivot", nargs=3, type=int, default=None)
@click.option("--resize", is_flag=True)
@click.option("--dry-run", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_rotate_region(ctx, kind, min, max, pivot, resize, dry_run, as_json):
    """Rotate a region about a pivot (default: region center), remapping states/connectors."""
    op = {"op": "rotate-region", "kind": kind, "min": list(min), "max": list(max), "resize": resize}
    if pivot is not None:
        op["pivot"] = list(pivot)
    _run_ops(ctx, "rotate-region", [op], as_json, dry_run=dry_run)


@main.command("mirror-region")
@click.option("--axis", type=click.Choice(["x", "z"]), required=True)
@_vec3_opt("--min")
@_vec3_opt("--max")
@click.option("--pivot", nargs=3, type=int, default=None)
@click.option("--resize", is_flag=True)
@click.option("--dry-run", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_mirror_region(ctx, axis, min, max, pivot, resize, dry_run, as_json):
    """Mirror a region across the X or Z axis about a pivot (default: region center)."""
    op = {"op": "mirror-region", "axis": axis, "min": list(min), "max": list(max), "resize": resize}
    if pivot is not None:
        op["pivot"] = list(pivot)
    _run_ops(ctx, "mirror-region", [op], as_json, dry_run=dry_run)


@main.command("join")
@click.argument("path")
@click.option("--at", nargs=3, type=int, required=True, help="Origin corner X Y Z.")
@click.option("--resize", is_flag=True)
@click.option("--dry-run", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_join(ctx, path, at, resize, dry_run, as_json):
    """Merge another .mcstructure into the session at AT."""
    _run_ops(ctx, "join", [{"op": "join", "path": path, "at": list(at), "resize": resize}],
             as_json, dry_run=dry_run)


@main.command("crop")
@click.option("--min", "mn", nargs=3, type=int, default=None)
@click.option("--max", "mx", nargs=3, type=int, default=None)
@click.option("--dry-run", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_crop(ctx, mn, mx, dry_run, as_json):
    """Crop the grid to a region (default: content bounds)."""
    op: dict = {"op": "crop"}
    if mn is not None and mx is not None:
        op["min"], op["max"] = list(mn), list(mx)
    _run_ops(ctx, "crop", [op], as_json, dry_run=dry_run)


@main.command("trim-air")
@click.option("--dry-run", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_trim_air(ctx, dry_run, as_json):
    """Crop the grid to its content bounding box."""
    _run_ops(ctx, "trim-air", [{"op": "trim-air"}], as_json, dry_run=dry_run)


@main.command("pad")
@click.option("--margin", "margins", multiple=True, type=int, required=True,
              help="Margin per axis: one int (all axes) or three ints MX MY MZ.")
@click.option("--dry-run", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_pad(ctx, margins, dry_run, as_json):
    """Grow the grid by a margin on every side (content preserved, origin shifts)."""
    m = list(margins)
    if len(m) == 1:
        m = m * 3
    if len(m) != 3:
        _emit(False, "pad", as_json, error={"code": "bad_param",
              "message": "--margin takes 1 or 3 ints"})
        sys.exit(2)
    _run_ops(ctx, "pad", [{"op": "pad", "margin": m}], as_json, dry_run=dry_run)


@main.command("offset")
@click.option("--delta", nargs=3, type=int, required=True, help="DX DY DZ shift.")
@click.option("--resize", is_flag=True, help="Grow the grid if content would leave it.")
@click.option("--dry-run", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_offset(ctx, delta, resize, dry_run, as_json):
    """Shift all content by DELTA (origin shifts too)."""
    _run_ops(ctx, "offset", [{"op": "offset", "delta": list(delta), "resize": resize}],
             as_json, dry_run=dry_run)


# ---------------------------------------------------------------------------
# REPL — invokes the real Click command tree for every line
# ---------------------------------------------------------------------------

def _run_repl(obj: dict) -> None:
    """Interactive REPL. Every line is dispatched through the Click command
    tree (the same commands as one-shot mode); session commands mutate the
    locked session file, so REPL state survives across lines and processes."""
    click.echo(f"Bedrock Forge REPL (catalog {obj['bedrock_version']}). "
               f"Type 'help' or 'quit'. Skill: {SKILL_PATH if SKILL_PATH.exists() else 'skills/bedrock-forge/SKILL.md'}")
    while True:
        try:
            line = input("forge> ").strip()
        except (EOFError, KeyboardInterrupt):
            click.echo("")
            break
        if not line:
            continue
        parts = shlex.split(line)
        if not parts:
            continue
        if parts[0] in ("quit", "exit"):
            break
        if parts[0] == "help":
            parts = ["--help"]
        try:
            main.main(args=parts, standalone_mode=False, obj=obj,
                      prog_name="cli-anything-bedrock-forge")
        except SystemExit as e:
            if e.code not in (0, None):
                pass  # error already emitted as structured output
        except click.ClickException as e:
            click.echo(json.dumps({"ok": False, "command": parts[0],
                                   "error": {"code": "bad_param", "message": e.format_message()}}))
        except Exception as e:  # never a raw traceback in the REPL
            click.echo(json.dumps({"ok": False, "command": parts[0],
                                   "error": {"code": "internal", "message": str(e)}}))


if __name__ == "__main__":
    main()
