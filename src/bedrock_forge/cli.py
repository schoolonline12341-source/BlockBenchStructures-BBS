"""Bedrock Forge CLI & REPL.

Every command supports ``--json`` for machine-readable output:
    {"ok": true, "command": "...", "data": {...}}
or on error:
    {"ok": false, "command": "...", "error": {"code": "...", "message": "...", ...}}

Running with no subcommand starts the interactive REPL (CLI-Anything pattern).
"""

from __future__ import annotations

import json
import shlex
import sys
from pathlib import Path
from typing import Any

import click

from . import __version__, mcstructure
from .catalog import CatalogError, load_catalog, validate_block
from .generators import GENERATORS, generate
from .io_utils import PathTraversalError, safe_join
from .model import VoxelGrid
from .render import ascii_layer, render_isometric
from .session import BatchError, Session

DEFAULT_SESSION_FILE = Path(".bedrock-forge-session.mcstructure")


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
        if v.isdigit() or (v.startswith("-") and v[1:].isdigit()):
            out[k] = int(v)
        else:
            out[k] = v
    return out


def _load_active_grid(input_path: str | None) -> VoxelGrid:
    p = Path(input_path) if input_path else DEFAULT_SESSION_FILE
    if not p.exists():
        raise FileNotFoundError(f"No structure at {p}. Run 'new' first or pass --input.")
    return mcstructure.load(str(p))


@click.group(invoke_without_command=True)
@click.option("--bedrock-version", default="1.26.70", show_default=True,
              help="Bedrock block catalog version.")
@click.pass_context
def main(ctx: click.Context, bedrock_version: str) -> None:
    """Bedrock Forge: AI-native headless Minecraft Bedrock structure editor."""
    ctx.ensure_object(dict)
    ctx.obj["bedrock_version"] = bedrock_version
    if ctx.invoked_subcommand is None:
        _run_repl(bedrock_version)


@main.command()
@click.option("--json", "as_json", is_flag=True, help="Emit structured JSON.")
@click.pass_context
def version(ctx: click.Context, as_json: bool) -> None:
    """Show Bedrock Forge and catalog version."""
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
@click.option("--out", type=str, default=None, help="Optional .mcstructure output path.")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def cmd_new(ctx: click.Context, generator_name: str, width: int, depth: int,
            stories: int, seed: int, out: str | None, as_json: bool) -> None:
    """Generate a new structure and store it in the active session."""
    try:
        grid = generate(generator_name, width=width, depth=depth, stories=stories, seed=seed)
        target = out or str(DEFAULT_SESSION_FILE)
        mcstructure.dump(grid, target, format_version=2, compression=0)
        data = {
            "generator": generator_name,
            "size": list(grid.size),
            "distinct_blocks": len(grid.distinct_blocks()),
            "palette_count": len(grid.palette),
            "session_file": target,
        }
        _emit(True, "new", as_json, data=data,
              text=f"Generated {generator_name} {grid.size} -> {target}")
    except (ValueError, PathTraversalError) as e:
        _emit(False, "new", as_json, error={"code": "new_failed", "message": str(e)})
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
        grid = _load_active_grid(path)
        cat = load_catalog(ctx.obj["bedrock_version"])
        errs = grid.validate(cat)
        if layer is not None:
            art = ascii_layer(grid, layer)
            data = {"size": list(grid.size), "layer": layer, "ascii": art}
            _emit(True, "inspect", as_json, data=data, text=art)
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
    except (FileNotFoundError, IndexError, mcstructure.StructureError, CatalogError) as e:
        _emit(False, "inspect", as_json, error={"code": "inspect_failed", "message": str(e)})
        sys.exit(1)


@main.command("render")
@click.argument("path", required=False)
@click.option("--out", "out_path", required=True, help="Output PNG path.")
@click.option("--tile", type=int, default=8, show_default=True)
@click.option("--json", "as_json", is_flag=True)
def cmd_render(path: str | None, out_path: str, tile: int, as_json: bool) -> None:
    """Render an isometric PNG of a structure."""
    try:
        grid = _load_active_grid(path)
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


@main.command("rotate")
@click.argument("path", required=False)
@click.option("--kind", type=click.Choice(_TRANSFORM_KINDS), default="rot90", show_default=True)
@click.option("--out", "out_path", default=None, help="Output path (default: overwrite input/session).")
@click.option("--json", "as_json", is_flag=True)
def cmd_rotate(path: str | None, kind: str, out_path: str | None, as_json: bool) -> None:
    """Rotate the structure 90/180/270 degrees, transforming directional states."""
    try:
        grid = _load_active_grid(path)
        out = grid.transformed(kind)
        target = out_path or (path or str(DEFAULT_SESSION_FILE))
        mcstructure.dump(out, target, format_version=grid.format_version, compression=grid.compression)
        data = {"kind": kind, "in_size": list(grid.size), "out_size": list(out.size), "out": target}
        _emit(True, "rotate", as_json, data=data, text=f"Rotated {kind}: {grid.size} -> {out.size}")
    except (FileNotFoundError, mcstructure.StructureError, PathTraversalError, ValueError) as e:
        _emit(False, "rotate", as_json, error={"code": "rotate_failed", "message": str(e)})
        sys.exit(1)


@main.command("mirror")
@click.argument("path", required=False)
@click.option("--axis", type=click.Choice(["x", "z"]), default="x", show_default=True)
@click.option("--out", "out_path", default=None, help="Output path (default: overwrite input/session).")
@click.option("--json", "as_json", is_flag=True)
def cmd_mirror(path: str | None, axis: str, out_path: str | None, as_json: bool) -> None:
    """Mirror the structure across the X or Z axis, flipping handedness states."""
    try:
        grid = _load_active_grid(path)
        kind = f"mirror_{axis}"
        out = grid.transformed(kind)
        target = out_path or (path or str(DEFAULT_SESSION_FILE))
        mcstructure.dump(out, target, format_version=grid.format_version, compression=grid.compression)
        data = {"kind": kind, "in_size": list(grid.size), "out_size": list(out.size), "out": target}
        _emit(True, "mirror", as_json, data=data, text=f"Mirrored {kind}: {out.size}")
    except (FileNotFoundError, mcstructure.StructureError, PathTraversalError, ValueError) as e:
        _emit(False, "mirror", as_json, error={"code": "mirror_failed", "message": str(e)})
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
    """Apply an atomic JSON batch of operations."""
    try:
        grid = _load_active_grid(in_path)
        ops = json.loads(safe_join(ops_file).read_text(encoding="utf-8"))
        if not isinstance(ops, list):
            raise BatchError("invalid_ops", "Batch file must be a JSON array of operations.")
        sess = Session(grid=grid, path=Path(out_path or in_path or DEFAULT_SESSION_FILE),
                       bedrock_version=ctx.obj["bedrock_version"], auto_save=not dry_run)
        res = sess.apply_batch(ops, dry_run=dry_run)
        _emit(True, "batch", as_json, data=res)
    except BatchError as e:
        _emit(False, "batch", as_json, error=e.to_dict())
        sys.exit(1)
    except (FileNotFoundError, json.JSONDecodeError, mcstructure.StructureError,
            PathTraversalError) as e:
        _emit(False, "batch", as_json, error={"code": "batch_failed", "message": str(e)})
        sys.exit(1)


def _run_repl(bedrock_version: str) -> None:
    """Interactive REPL (default when invoked with no subcommand)."""
    sess = Session(
        grid=VoxelGrid.new((16, 16, 16)),
        path=DEFAULT_SESSION_FILE,
        bedrock_version=bedrock_version,
        auto_save=True,
    )
    click.echo(f"Bedrock Forge REPL (catalog {bedrock_version}). Type 'help' or 'quit'.")
    while True:
        try:
            line = input("forge> ").strip()
        except (EOFError, KeyboardInterrupt):
            click.echo("")
            break
        if not line:
            continue
        parts = shlex.split(line)
        cmd, args = parts[0], parts[1:]
        if cmd in ("quit", "exit"):
            break
        if cmd == "help":
            click.echo("Commands: new <gen>, set x y z block [k=v...], fill x0 y0 z0 x1 y1 z1 block,")
            click.echo("  rotate [rot90|rot180|rot270], mirror [x|z], undo, redo, inspect, export <path>, quit")
        elif cmd == "undo":
            click.echo("undone" if sess.undo() else "nothing to undo")
        elif cmd == "redo":
            click.echo("redone" if sess.redo() else "nothing to redo")
        elif cmd == "inspect":
            click.echo(f"size={sess.grid.size} palette={len(sess.grid.palette)}")
        elif cmd == "new" and args:
            sess.snapshot()
            sess.grid = generate(args[0])
            sess._maybe_autosave()
            click.echo(f"generated {args[0]} {sess.grid.size}")
        elif cmd == "set" and len(args) >= 4:
            try:
                x, y, z = int(args[0]), int(args[1]), int(args[2])
            except ValueError:
                click.echo(f"Error: set expects integer coords, got {args[:3]}")
                continue
            states = _parse_state_kv(tuple(a for a in args[4:] if "=" in a))
            try:
                sess.apply_batch([{"op": "set", "x": x, "y": y, "z": z, "block": args[3],
                                   "states": states}])
                click.echo("ok")
            except BatchError as e:
                click.echo(f"Error: {e.message} (op_index={e.op_index})")
        elif cmd == "fill" and len(args) >= 7:
            try:
                nums = [int(a) for a in args[:6]]
            except ValueError:
                click.echo(f"Error: fill expects 6 integer coords, got {args[:6]}")
                continue
            try:
                sess.apply_batch([{"op": "fill", "min": nums[:3], "max": nums[3:], "block": args[6]}])
                click.echo("ok")
            except BatchError as e:
                click.echo(f"Error: {e.message} (op_index={e.op_index})")
        elif cmd == "rotate" and len(args) <= 1:
            kind = args[0] if args else "rot90"
            if kind not in _TRANSFORM_KINDS:
                click.echo(f"Error: rotate kind must be one of {_TRANSFORM_KINDS}")
                continue
            sess.snapshot()
            sess.grid = sess.grid.transformed(kind)
            sess._maybe_autosave()
            click.echo(f"rotated {kind}: {sess.grid.size}")
        elif cmd == "mirror" and len(args) <= 1:
            axis = args[0] if args else "x"
            if axis not in ("x", "z"):
                click.echo("Error: mirror axis must be x or z")
                continue
            sess.snapshot()
            sess.grid = sess.grid.transformed(f"mirror_{axis}")
            sess._maybe_autosave()
            click.echo(f"mirrored {axis}: {sess.grid.size}")
        elif cmd == "export" and args:
            mcstructure.dump(sess.grid, args[0])
            click.echo(f"exported {args[0]}")
        else:
            click.echo(f"unknown or invalid command: {line}")


if __name__ == "__main__":
    main()
