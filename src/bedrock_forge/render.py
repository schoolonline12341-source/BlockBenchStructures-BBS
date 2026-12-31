"""Headless isometric PNG renderer (Pillow, no GUI/display).

Draws each non-void voxel as a shaded 3-face isometric cube in painter's
order (back-to-front by ``x + z``, then ``y``). Colours are deterministic
from the block name, with a curated palette for common architectural blocks.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from PIL import Image, ImageDraw

from .io_utils import atomic_write_bytes, safe_join
from .model import VoxelGrid

_BLOCK_COLORS: dict[str, tuple[int, int, int]] = {
    "minecraft:grass_block": (96, 152, 72),
    "minecraft:dirt": (134, 96, 67),
    "minecraft:moss_block": (88, 128, 56),
    "minecraft:stone": (128, 128, 128),
    "minecraft:cobblestone": (115, 115, 115),
    "minecraft:stone_bricks": (122, 122, 122),
    "minecraft:mossy_stone_bricks": (106, 122, 102),
    "minecraft:cobbled_deepslate": (78, 78, 84),
    "minecraft:polished_andesite": (136, 138, 136),
    "minecraft:gravel": (132, 128, 126),
    "minecraft:dark_oak_log": (74, 52, 34),
    "minecraft:spruce_log": (92, 66, 40),
    "minecraft:dark_oak_planks": (82, 56, 36),
    "minecraft:spruce_planks": (118, 86, 52),
    "minecraft:oak_planks": (162, 130, 78),
    "minecraft:white_terracotta": (209, 178, 161),
    "minecraft:calcite": (223, 224, 220),
    "minecraft:spruce_stairs": (114, 82, 50),
    "minecraft:dark_oak_stairs": (78, 54, 34),
    "minecraft:glass_pane": (176, 212, 228),
    "minecraft:dark_oak_door": (72, 48, 30),
    "minecraft:dark_oak_trapdoor": (76, 52, 34),
    "minecraft:dark_oak_fence": (78, 54, 34),
    "minecraft:oak_fence": (156, 124, 74),
    "minecraft:brick_block": (150, 88, 74),
    "minecraft:lantern": (244, 198, 92),
    "minecraft:torch": (250, 212, 102),
    "minecraft:campfire": (232, 134, 48),
    "minecraft:vine": (64, 122, 48),
    "minecraft:spruce_leaves": (58, 98, 54),
    "minecraft:hay_block": (202, 172, 68),
    "minecraft:poppy": (212, 48, 48),
    "minecraft:oxeye_daisy": (236, 236, 228),
    "minecraft:cornflower": (76, 114, 212),
    "minecraft:dandelion": (242, 214, 52),
    "minecraft:flower_pot": (138, 82, 62),
    "minecraft:chest": (158, 114, 52),
    "minecraft:barrel": (128, 92, 54),
    "minecraft:ladder": (146, 114, 68),
    "minecraft:iron_chain": (96, 104, 112),
    "minecraft:fern": (72, 124, 52),
    "minecraft:sweet_berry_bush": (62, 116, 48),
}


def _color_for(name: str) -> tuple[int, int, int]:
    if name in _BLOCK_COLORS:
        return _BLOCK_COLORS[name]
    h = hashlib.sha256(name.encode("utf-8")).digest()
    return (64 + h[0] % 160, 64 + h[1] % 160, 64 + h[2] % 160)


def _shade(rgb: tuple[int, int, int], factor: float) -> tuple[int, int, int]:
    return (
        max(0, min(255, int(rgb[0] * factor))),
        max(0, min(255, int(rgb[1] * factor))),
        max(0, min(255, int(rgb[2] * factor))),
    )


def render_isometric(
    grid: VoxelGrid,
    out_path: str | Path,
    tile: int = 8,
    bg: tuple[int, int, int] = (24, 28, 36),
) -> tuple[int, int]:
    """Render ``grid`` to an isometric PNG at ``out_path``. Returns ``(w, h)``."""
    sx, sy, sz = grid.size
    tw = tile
    th = max(2, tile // 2)
    vh = tile

    w = (sx + sz) * tw + 32
    h = (sx + sz) * th + sy * vh + 32
    img = Image.new("RGB", (w, h), bg)
    draw = ImageDraw.Draw(img)

    origin_x = sz * tw + 16
    origin_y = sy * vh + 16

    # Painter's order: back-to-front by (x + z), then y ascending
    cells: list[tuple[int, int, int, str]] = []
    for x, y, z, idx in grid.iter_cells("primary"):
        if idx < 0:
            continue
        name = grid.palette[idx].name
        if name == "minecraft:air":
            continue
        cells.append((x, y, z, name))

    cells.sort(key=lambda c: (c[0] + c[2], c[1], c[0]))

    for x, y, z, name in cells:
        base = _color_for(name)
        top_c = _shade(base, 1.05)
        left_c = _shade(base, 0.80)
        right_c = _shade(base, 0.62)

        px = origin_x + (x - z) * tw
        py = origin_y + (x + z) * th - y * vh

        # Top diamond
        draw.polygon([
            (px, py - vh),
            (px + tw, py + th - vh),
            (px, py + 2 * th - vh),
            (px - tw, py + th - vh),
        ], fill=top_c)
        # Left face
        draw.polygon([
            (px - tw, py + th - vh),
            (px, py + 2 * th - vh),
            (px, py + 2 * th),
            (px - tw, py + th),
        ], fill=left_c)
        # Right face
        draw.polygon([
            (px, py + 2 * th - vh),
            (px + tw, py + th - vh),
            (px + tw, py + th),
            (px, py + 2 * th),
        ], fill=right_c)

    import io
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    atomic_write_bytes(safe_join(out_path), buf.getvalue())
    return (w, h)


def ascii_layer(grid: VoxelGrid, y: int) -> str:
    """Render a horizontal slice ``y`` as ASCII for ``inspect --layer``."""
    sx, sy, sz = grid.size
    if y < 0 or y >= sy:
        raise IndexError(f"layer y={y} out of range 0..{sy - 1}")
    lines = []
    for z in range(sz):
        row = []
        for x in range(sx):
            idx = grid.get(x, y, z)
            if idx < 0:
                row.append(".")
            else:
                name = grid.palette[idx].name.split(":", 1)[-1]
                if name == "air":
                    row.append(" ")
                else:
                    row.append(name[0].upper())
        lines.append("".join(row))
    return "\n".join(lines)


__all__ = ["render_isometric", "ascii_layer"]
