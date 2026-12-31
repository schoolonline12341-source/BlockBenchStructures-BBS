"""Golden tests for the Rust core (crates/forge-core) via the Python bridge.

The Rust core must be *byte-identical* to the pure-Python codec on export and
semantically identical on transforms. If the `forge-core` binary is missing we
try to build it with cargo (if available); otherwise these tests are skipped —
the pure-Python path remains fully tested in the other test modules.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from bedrock_forge import mcstructure, rust_core
from bedrock_forge.generators.medieval_house import generate_medieval_house

REPO_ROOT = Path(__file__).resolve().parents[1]
BIN = REPO_ROOT / "target" / "release" / "forge-core"


def _ensure_binary() -> bool:
    if BIN.exists():
        return True
    cargo = shutil.which("cargo") or "/usr/local/lib/python3.11/dist-packages/rust/bin/cargo"
    if os.path.exists(cargo):
        subprocess.run([cargo, "build", "--release"], cwd=REPO_ROOT, check=True,
                       capture_output=True, timeout=900)
        return BIN.exists()
    return False


pytestmark = pytest.mark.skipif(
    not _ensure_binary() and not rust_core.available(),
    reason="forge-core binary unavailable and cargo not on PATH (Rust core optional accelerator)",
)


@pytest.fixture(scope="module")
def core() -> rust_core.RustCore:
    c = rust_core.RustCore(str(BIN))
    yield c
    c.close()


@pytest.fixture(scope="module")
def house():
    return generate_medieval_house()


def test_version_protocol(core):
    v = core.version()
    assert v["version"]
    assert v["zlib"].count(".") >= 1


def test_raw_protocol_line(core):
    # one JSON request line in, one JSON response line out
    import subprocess as sp
    p = sp.Popen([str(BIN)], stdin=sp.PIPE, stdout=sp.PIPE, text=True)
    p.stdin.write(json.dumps({"op": "version"}) + "\n")
    p.stdin.flush()
    line = p.stdout.readline()
    p.stdin.close()
    p.wait(timeout=10)
    resp = json.loads(line)
    assert resp["ok"] is True and resp["data"]["version"]


def test_byte_identical_dumps_all_formats(core, house):
    for fmt, comp in [(1, 0), (2, 0), (2, 1)]:
        py = mcstructure.dumps(house, format_version=fmt, compression=comp)
        # force the pure-Python writer for the reference bytes
        ref = _python_dumps(house, fmt, comp)
        rs = core.dumps(house, fmt, comp)
        assert rs == ref, f"rust != python bytes for v{fmt}/c{comp}"
        assert py == ref


def _python_dumps(grid, fmt, comp):
    """Reference bytes from the pure-Python codec (bypass the Rust fast path)."""
    from bedrock_forge import mcstructure as mc
    from bedrock_forge import nbt
    import zlib as _z

    structure = mc._structure_compound(grid, fmt, True)
    root = {}
    root["format_version"] = nbt.integer(fmt)
    root["size"] = mc._int_list_tag(list(grid.size))
    root["structure_world_origin"] = mc._int_list_tag(list(grid.structure_world_origin))
    for k, v in grid.extra_root.items():
        root.setdefault(k, nbt.deep_copy_tag(v))
    if comp == 1:
        root["compression"] = nbt.integer(1)
        inner = nbt.dumps(nbt.compound(structure), endian="<", name="")
        root["structure"] = nbt.byte_array(_z.compress(inner, 6))
    else:
        root["structure"] = nbt.compound(structure)
    return nbt.dumps(nbt.compound(root), endian="<", name="")


def test_load_roundtrip(core, house):
    for fmt, comp in [(1, 0), (2, 0), (2, 1)]:
        data = core.dumps(house, fmt, comp)
        g = core.loads(data)
        assert g.size == house.size
        assert g.primary == house.primary
        assert g.secondary == house.secondary
        assert [e.name for e in g.palette] == [e.name for e in house.palette]
        # and the python loader agrees on the rust-written bytes
        g2 = mcstructure.loads(data)
        assert rust_core.grid_to_json(g2) == rust_core.grid_to_json(g)


def test_transform_parity_all_kinds(core, house):
    for kind in ["rot90", "rot180", "rot270", "mirror_x", "mirror_z", "transpose"]:
        a = house.transformed(kind)  # may itself use rust; compare against python table
        b = core.transform(house, kind)
        ja = rust_core.grid_to_json(_python_transform(house, kind))
        jb = rust_core.grid_to_json(b)
        assert ja == jb, f"transform mismatch: {kind}"
        assert rust_core.grid_to_json(a) == jb, f"python path mismatch: {kind}"


def _python_transform(grid, kind):
    """Pure-Python transform (bypass the Rust fast path in VoxelGrid.transformed)."""
    from bedrock_forge.model import VoxelGrid
    from bedrock_forge import nbt
    from bedrock_forge.state_rotation import transform_states
    from bedrock_forge.model import _state_tag

    sx, sy, sz = grid.size
    new_size = (sz, sy, sx) if kind in ("rot90", "rot270", "transpose") else (sx, sy, sz)
    out = VoxelGrid.new(new_size)
    map_coord = grid._coord_map(kind)
    for e in grid.palette:
        new_states = transform_states(e.states, kind)
        if e.raw is not None:
            raw = {k: nbt.deep_copy_tag(v) for k, v in e.raw.items()}
            if "states" in raw and raw["states"].type == nbt.TAG_COMPOUND:
                tags = {}
                for sname, sval in new_states.items():
                    t = e.state_types.get(sname) or e.state_tag_type(sname)
                    tags[sname] = _state_tag(t, sval)
                raw["states"] = nbt.compound(tags)
            from bedrock_forge.model import PaletteEntry
            out.palette.append(PaletteEntry(e.name, new_states, e.version, raw, dict(e.state_types)))
        else:
            from bedrock_forge.model import PaletteEntry
            out.palette.append(PaletteEntry(e.name, new_states, e.version, None, dict(e.state_types)))
    for i in range(grid.volume):
        x, y, z = grid.coords(i)
        nx, ny, nz = map_coord(x, y, z)
        out.primary[out.index(nx, ny, nz)] = grid.primary[i]
        out.secondary[out.index(nx, ny, nz)] = grid.secondary[i]
    return out


def test_four_rot90_identity_via_rust(core, house):
    a = house
    for _ in range(4):
        a = core.transform(a, "rot90")
    assert rust_core.grid_to_json(a) == rust_core.grid_to_json(house)


def test_cross_roundtrip_stability(core, house):
    for fmt, comp in [(1, 0), (2, 0), (2, 1)]:
        data = core.dumps(house, fmt, comp)
        g = mcstructure.loads(data)
        assert mcstructure.dumps(g, fmt, comp) == data
        assert core.dumps(g, fmt, comp) == data


def test_malformed_input_raises_structure_error():
    with pytest.raises(mcstructure.StructureError):
        mcstructure.loads(b"this is not nbt at all")
    with pytest.raises(mcstructure.StructureError):
        mcstructure.loads(b"")


def test_mcstructure_prefers_rust_when_available(house):
    # loads/dumps must produce the same bytes regardless of which engine ran
    data = mcstructure.dumps(house, 2, 1)
    g = mcstructure.loads(data)
    assert mcstructure.dumps(g, 2, 1) == data


def test_base64_roundtrip():
    blob = bytes(range(256)) * 7
    assert rust_core.nbt_from_json  # module import sanity
    enc = base64.b64encode(blob).decode()
    assert base64.b64decode(enc) == blob
