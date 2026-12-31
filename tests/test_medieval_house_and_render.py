"""Architectural quality gate and headless render tests."""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from bedrock_forge.catalog import load_catalog
from bedrock_forge.generators.medieval_house import generate_medieval_house
from bedrock_forge.render import ascii_layer, render_isometric


def test_medieval_house_quality_gate():
    cat = load_catalog()
    g1 = generate_medieval_house(width=46, depth=38, stories=3, seed=42)
    g2 = generate_medieval_house(width=46, depth=38, stories=3, seed=42)

    # Deterministic seed
    assert g1.primary == g2.primary
    assert g1.size == (46, 29, 38)

    # Catalog validity
    assert g1.validate(cat) == []

    # >= 25 distinct block types
    assert len(g1.distinct_blocks()) >= 25

    # Zero floating clusters
    assert g1.find_floating_clusters() == []


def test_headless_isometric_render_and_ascii(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    g = generate_medieval_house(width=28, depth=24, stories=3, seed=7)
    out = Path("house.png")
    w, h = render_isometric(g, out, tile=6)
    assert out.exists()
    assert w > 100 and h > 100
    with Image.open(out) as im:
        assert im.format == "PNG"
        assert im.size == (w, h)

    art = ascii_layer(g, 1)
    assert len(art.splitlines()) == g.size[2]
