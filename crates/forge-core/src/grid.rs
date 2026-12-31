//! Voxel grid: ZYX index math, shared palette with typed states, transforms.
//!
//! ZYX order (Bedrock spec): index = (x * size_y + y) * size_z + z, Z fastest.
//! -1 = structure void. Transform semantics mirror the Python tables in
//! src/bedrock_forge/state_rotation.py (encodings grounded in Chunker's
//! BedrockStateTypes.java — see docs/REFERENCES.md).

use crate::json::Json;
use crate::nbt::{Nbt, TAG_BYTE, TAG_INT, TAG_STRING};

pub const CURRENT_BLOCK_VERSION: i32 = 18168865;

#[derive(Debug, Clone, PartialEq)]
pub struct PaletteEntry {
    pub name: String,
    /// typed states (tag type preserved — P0.1)
    pub states: Vec<(String, Nbt)>,
    pub version: i32,
    /// unknown palette-entry fields, preserved losslessly
    pub extra: Vec<(String, Nbt)>,
}

impl PaletteEntry {
    pub fn state(&self, key: &str) -> Option<&Nbt> {
        self.states.iter().find(|(k, _)| k == key).map(|(_, v)| v)
    }
    pub fn to_json(&self) -> Json {
        Json::obj(vec![
            ("name", Json::Str(self.name.clone())),
            (
                "states",
                Json::Arr(
                    self.states
                        .iter()
                        .map(|(k, v)| Json::Arr(vec![Json::Str(k.clone()), v.to_json()]))
                        .collect(),
                ),
            ),
            ("version", Json::num(self.version as i64)),
            (
                "extra",
                Json::Arr(
                    self.extra
                        .iter()
                        .map(|(k, v)| Json::Arr(vec![Json::Str(k.clone()), v.to_json()]))
                        .collect(),
                ),
            ),
        ])
    }
    pub fn from_json(j: &Json) -> Result<PaletteEntry, String> {
        let name = j
            .get("name")
            .and_then(|x| x.as_str())
            .ok_or("name")?
            .to_string();
        let mut states = Vec::new();
        if let Some(arr) = j.get("states").and_then(|x| x.as_arr()) {
            for pair in arr {
                let p = pair.as_arr().ok_or("state pair")?;
                states.push((
                    p[0].as_str().ok_or("k")?.to_string(),
                    Nbt::from_json(&p[1])?,
                ));
            }
        }
        let version = j
            .get("version")
            .and_then(|x| x.as_num())
            .unwrap_or(CURRENT_BLOCK_VERSION as f64) as i32;
        let mut extra = Vec::new();
        if let Some(arr) = j.get("extra").and_then(|x| x.as_arr()) {
            for pair in arr {
                let p = pair.as_arr().ok_or("extra pair")?;
                extra.push((
                    p[0].as_str().ok_or("k")?.to_string(),
                    Nbt::from_json(&p[1])?,
                ));
            }
        }
        Ok(PaletteEntry {
            name,
            states,
            version,
            extra,
        })
    }
}

#[derive(Debug, Clone, PartialEq)]
pub struct Grid {
    pub size: [usize; 3],
    pub primary: Vec<i32>,
    pub secondary: Vec<i32>,
    pub palette: Vec<PaletteEntry>,
    /// block_position_data: flat index -> compound
    pub bpd: Vec<(i32, Nbt)>,
    pub entities: Vec<Nbt>,
    pub origin: [i32; 3],
    pub format_version: i32,
    pub compression: i32,
    pub extra_root: Vec<(String, Nbt)>,
    pub extra_structure: Vec<(String, Nbt)>,
}

impl Grid {
    pub fn new(size: [usize; 3]) -> Grid {
        let n = size[0] * size[1] * size[2];
        Grid {
            size,
            primary: vec![-1; n],
            secondary: vec![-1; n],
            palette: Vec::new(),
            bpd: Vec::new(),
            entities: Vec::new(),
            origin: [0, 0, 0],
            format_version: 2,
            compression: 0,
            extra_root: Vec::new(),
            extra_structure: Vec::new(),
        }
    }
    pub fn volume(&self) -> usize {
        self.size[0] * self.size[1] * self.size[2]
    }
    /// ZYX flat index: (x * size_y + y) * size_z + z
    pub fn index(&self, x: usize, y: usize, z: usize) -> usize {
        (x * self.size[1] + y) * self.size[2] + z
    }
    pub fn coords(&self, index: usize) -> (usize, usize, usize) {
        let sy = self.size[1];
        let sz = self.size[2];
        let x = index / (sy * sz);
        let rem = index % (sy * sz);
        let y = rem / sz;
        let z = rem % sz;
        (x, y, z)
    }
    pub fn to_json(&self) -> Json {
        Json::obj(vec![
            (
                "size",
                Json::Arr(self.size.iter().map(|v| Json::num(*v as i64)).collect()),
            ),
            (
                "primary",
                Json::Arr(self.primary.iter().map(|v| Json::num(*v as i64)).collect()),
            ),
            (
                "secondary",
                Json::Arr(
                    self.secondary
                        .iter()
                        .map(|v| Json::num(*v as i64))
                        .collect(),
                ),
            ),
            (
                "palette",
                Json::Arr(self.palette.iter().map(|e| e.to_json()).collect()),
            ),
            (
                "bpd",
                Json::Arr(
                    self.bpd
                        .iter()
                        .map(|(i, v)| Json::Arr(vec![Json::num(*i as i64), v.to_json()]))
                        .collect(),
                ),
            ),
            (
                "entities",
                Json::Arr(self.entities.iter().map(|e| e.to_json()).collect()),
            ),
            (
                "origin",
                Json::Arr(self.origin.iter().map(|v| Json::num(*v as i64)).collect()),
            ),
            ("format_version", Json::num(self.format_version as i64)),
            ("compression", Json::num(self.compression as i64)),
            (
                "extra_root",
                Json::Arr(
                    self.extra_root
                        .iter()
                        .map(|(k, v)| Json::Arr(vec![Json::Str(k.clone()), v.to_json()]))
                        .collect(),
                ),
            ),
            (
                "extra_structure",
                Json::Arr(
                    self.extra_structure
                        .iter()
                        .map(|(k, v)| Json::Arr(vec![Json::Str(k.clone()), v.to_json()]))
                        .collect(),
                ),
            ),
        ])
    }
    pub fn from_json(j: &Json) -> Result<Grid, String> {
        let size_a = j.get("size").and_then(|x| x.as_arr()).ok_or("size")?;
        if size_a.len() != 3 {
            return Err("size must have 3 entries".into());
        }
        let size = [
            size_a[0].as_num().ok_or("sx")? as usize,
            size_a[1].as_num().ok_or("sy")? as usize,
            size_a[2].as_num().ok_or("sz")? as usize,
        ];
        let arr = |key: &str| -> Result<Vec<i32>, String> {
            Ok(j.get(key)
                .and_then(|x| x.as_arr())
                .ok_or(key)?
                .iter()
                .map(|x| x.as_num().ok_or("int").map(|n| n as i32))
                .collect::<Result<_, _>>()?)
        };
        let primary = arr("primary")?;
        let secondary = arr("secondary")?;
        let n = size[0] * size[1] * size[2];
        if primary.len() != n || secondary.len() != n {
            return Err("layer size mismatch".into());
        }
        let mut palette = Vec::new();
        if let Some(p) = j.get("palette").and_then(|x| x.as_arr()) {
            for e in p {
                palette.push(PaletteEntry::from_json(e)?);
            }
        }
        let mut bpd = Vec::new();
        if let Some(b) = j.get("bpd").and_then(|x| x.as_arr()) {
            for pair in b {
                let p = pair.as_arr().ok_or("bpd pair")?;
                bpd.push((p[0].as_num().ok_or("idx")? as i32, Nbt::from_json(&p[1])?));
            }
        }
        let mut entities = Vec::new();
        if let Some(e) = j.get("entities").and_then(|x| x.as_arr()) {
            for x in e {
                entities.push(Nbt::from_json(x)?);
            }
        }
        let origin_a = j.get("origin").and_then(|x| x.as_arr()).ok_or("origin")?;
        let origin = [
            origin_a[0].as_num().unwrap_or(0.0) as i32,
            origin_a[1].as_num().unwrap_or(0.0) as i32,
            origin_a[2].as_num().unwrap_or(0.0) as i32,
        ];
        let pairs = |key: &str| -> Result<Vec<(String, Nbt)>, String> {
            let mut out = Vec::new();
            if let Some(a) = j.get(key).and_then(|x| x.as_arr()) {
                for pair in a {
                    let p = pair.as_arr().ok_or("pair")?;
                    out.push((
                        p[0].as_str().ok_or("k")?.to_string(),
                        Nbt::from_json(&p[1])?,
                    ));
                }
            }
            Ok(out)
        };
        Ok(Grid {
            size,
            primary,
            secondary,
            palette,
            bpd,
            entities,
            origin,
            format_version: j
                .get("format_version")
                .and_then(|x| x.as_num())
                .unwrap_or(2.0) as i32,
            compression: j.get("compression").and_then(|x| x.as_num()).unwrap_or(0.0) as i32,
            extra_root: pairs("extra_root")?,
            extra_structure: pairs("extra_structure")?,
        })
    }
}

// ---------------------------------------------------------------------------
// Transforms with directional-state rotation (versioned table, 1.26.70)
// ---------------------------------------------------------------------------

// Python: transpose falls back to the rot90 table for int states / vine bits,
// and to the rot180 map for string directions / connection keys.
fn eff_int(kind: &str) -> &str {
    if kind == "transpose" {
        "rot90"
    } else {
        kind
    }
}
fn eff_str(kind: &str) -> &str {
    if kind == "transpose" {
        "rot180"
    } else {
        kind
    }
}
fn is_mirrorish(kind: &str) -> bool {
    kind == "mirror_x" || kind == "mirror_z" || kind == "transpose"
}

fn rot_dir_str(kind: &str, d: &str) -> String {
    // rot90: N->E->S->W->N ; rot270 inverse ; rot180 swaps opposites
    let m: &[(&str, &str)] = match eff_str(kind) {
        "rot90" => &[
            ("north", "east"),
            ("east", "south"),
            ("south", "west"),
            ("west", "north"),
        ],
        "rot180" => &[
            ("north", "south"),
            ("south", "north"),
            ("east", "west"),
            ("west", "east"),
        ],
        "rot270" => &[
            ("north", "west"),
            ("west", "south"),
            ("south", "east"),
            ("east", "north"),
        ],
        "mirror_x" => &[("east", "west"), ("west", "east")],
        "mirror_z" => &[("north", "south"), ("south", "north")],
        _ => &[],
    };
    for (from, to) in m {
        if *from == d {
            return to.to_string();
        }
    }
    d.to_string()
}

/// weirdo_direction: 0=E,1=W,2=S,3=N (Chunker WEIRDO_DIRECTION)
fn rot_weirdo(kind: &str, v: i32) -> i32 {
    let t: &[i32] = match eff_int(kind) {
        "rot90" => &[2, 3, 1, 0],
        "rot180" => &[1, 0, 3, 2],
        "rot270" => &[3, 2, 0, 1],
        "mirror_x" => &[1, 0, 2, 3],
        "mirror_z" => &[0, 1, 3, 2],
        _ => return v,
    };
    if (0..4).contains(&v) {
        t[v as usize]
    } else {
        v
    }
}

/// direction (door/trapdoor): 0=E,1=S,2=W,3=N (Chunker DOOR_DIRECTION)
fn rot_door(kind: &str, v: i32) -> i32 {
    let t: &[i32] = match eff_int(kind) {
        "rot90" => &[1, 2, 3, 0],
        "rot180" => &[2, 3, 0, 1],
        "rot270" => &[3, 0, 1, 2],
        "mirror_x" => &[2, 1, 0, 3],
        "mirror_z" => &[0, 3, 2, 1],
        _ => return v,
    };
    if (0..4).contains(&v) {
        t[v as usize]
    } else {
        v
    }
}

/// facing_direction 6-way: 0=DOWN,1=UP,2=N,3=S,4=W,5=E (FACING_DIRECTION_LEGACY)
fn rot_facing6(kind: &str, v: i32) -> i32 {
    let t: &[i32] = match eff_int(kind) {
        "rot90" => &[0, 1, 5, 4, 2, 3],
        "rot180" => &[0, 1, 3, 2, 5, 4],
        "rot270" => &[0, 1, 4, 5, 3, 2],
        "mirror_x" => &[0, 1, 2, 3, 5, 4],
        "mirror_z" => &[0, 1, 3, 2, 4, 5],
        _ => return v,
    };
    if (0..6).contains(&v) {
        t[v as usize]
    } else {
        v
    }
}

fn rot_vine_bits(kind: &str, b: i32) -> i32 {
    let b = b & 0xF;
    match eff_int(kind) {
        "rot90" => ((b << 1) & 0xF) | ((b >> 3) & 1),
        "rot270" => (b >> 1) | ((b & 1) << 3),
        "rot180" => ((b & 0b0101) << 1) | ((b & 0b1010) >> 1),
        "mirror_x" => (b & 0b0101) | (((b >> 1) & 1) << 3) | (((b >> 3) & 1) << 1),
        "mirror_z" => (b & 0b1010) | ((b >> 2) & 1) | ((b & 1) << 2),
        _ => b,
    }
}

fn rot_num(state: &str, v: i32, kind: &str) -> i32 {
    match state {
        "weirdo_direction" => rot_weirdo(kind, v),
        "direction" => rot_door(kind, v),
        "facing_direction" => rot_facing6(kind, v),
        "vine_direction_bits" => rot_vine_bits(kind, v),
        "door_hinge_bit" if is_mirrorish(kind) => 1 - v,
        _ => v,
    }
}

fn transform_state_value(state: &str, val: &Nbt, kind: &str) -> Nbt {
    match val {
        // numeric states keep their tag type (byte hinge bits, int dirs, ...)
        Nbt::Byte(v) => Nbt::Byte(rot_num(state, *v as i32, kind) as i8),
        Nbt::Short(v) => Nbt::Short(rot_num(state, *v as i32, kind) as i16),
        Nbt::Int(v) => Nbt::Int(rot_num(state, *v, kind)),
        Nbt::Long(v) => Nbt::Long(rot_num(state, *v as i32, kind) as i64),
        Nbt::String(s) => {
            let ns = match state {
                "minecraft:cardinal_direction"
                | "torch_facing_direction"
                | "minecraft:block_face" => rot_dir_str(kind, s),
                "pillar_axis" => match kind {
                    "rot90" | "rot270" => match s.as_str() {
                        "x" => "z".into(),
                        "z" => "x".into(),
                        o => o.to_string(),
                    },
                    _ => s.clone(),
                },
                "minecraft:corner" if is_mirrorish(kind) => match s.as_str() {
                    "inner_left" => "inner_right".into(),
                    "inner_right" => "inner_left".into(),
                    "outer_left" => "outer_right".into(),
                    "outer_right" => "outer_left".into(),
                    o => o.to_string(),
                },
                _ => s.clone(),
            };
            Nbt::String(ns)
        }
        other => other.clone(),
    }
}

fn transform_state_key(key: &str, kind: &str) -> String {
    if let Some(dir) = key.strip_prefix("minecraft:connection_") {
        let nd = rot_dir_str(kind, dir);
        return format!("minecraft:connection_{nd}");
    }
    key.to_string()
}

pub fn transform_states(states: &[(String, Nbt)], kind: &str) -> Vec<(String, Nbt)> {
    states
        .iter()
        .map(|(k, v)| {
            (
                transform_state_key(k, kind),
                transform_state_value(k, v, kind),
            )
        })
        .collect()
}

/// Coordinate map for a transform kind (matches Python VoxelGrid._coord_map).
pub type CoordMap = Box<dyn Fn(usize, usize, usize) -> (usize, usize, usize)>;

pub fn coord_map(size: [usize; 3], kind: &str) -> CoordMap {
    let (sx, _sy, sz) = (size[0], size[1], size[2]);
    match kind {
        "rot90" => Box::new(move |x, y, z| (sz - 1 - z, y, x)),
        "rot180" => Box::new(move |x, y, z| (sx - 1 - x, y, sz - 1 - z)),
        "rot270" => Box::new(move |x, y, z| (z, y, sx - 1 - x)),
        "mirror_x" => Box::new(move |x, y, z| (sx - 1 - x, y, z)),
        "mirror_z" => Box::new(move |x, y, z| (x, y, sz - 1 - z)),
        "transpose" => Box::new(move |x, y, z| (z, y, x)),
        _ => Box::new(move |x, y, z| (x, y, z)),
    }
}

pub const TRANSFORM_KINDS: &[&str] = &[
    "rot90",
    "rot180",
    "rot270",
    "mirror_x",
    "mirror_z",
    "transpose",
    "identity",
];

impl Grid {
    /// Semantically faithful transform: repositions voxels, rotates directional
    /// states, remaps block_position_data indices + block-entity coords, and
    /// transforms entity Pos. Unknown palette/root/structure fields preserved.
    pub fn transformed(&self, kind: &str) -> Result<Grid, String> {
        if !TRANSFORM_KINDS.contains(&kind) {
            return Err(format!("unknown transform kind {kind}"));
        }
        if kind == "identity" {
            return Ok(self.clone());
        }
        let (sx, sy, sz) = (self.size[0], self.size[1], self.size[2]);
        let new_size = match kind {
            "rot90" | "rot270" | "transpose" => [sz, sy, sx],
            _ => [sx, sy, sz],
        };
        let mut out = Grid::new(new_size);
        let map = coord_map(self.size, kind);

        // palette with rotated states, extra fields preserved
        for e in &self.palette {
            out.palette.push(PaletteEntry {
                name: e.name.clone(),
                states: transform_states(&e.states, kind),
                version: e.version,
                extra: e.extra.clone(),
            });
        }

        // block_position_data: remap flat indices + block-entity x/y/z
        for (old_idx, data) in &self.bpd {
            let (ox, oy, oz) = self.coords(*old_idx as usize);
            let (nx, ny, nz) = map(ox, oy, oz);
            let mut nd = data.clone();
            if let Nbt::Compound(items) = &mut nd {
                // transform nested block_entity_data coords
                for (k, v) in items.iter_mut() {
                    if k == "block_entity_data" {
                        if let Nbt::Compound(inner) = v {
                            let get_i = |key: &str| {
                                inner
                                    .iter()
                                    .find(|(kk, _)| kk == key)
                                    .and_then(|(_, vv)| vv.as_i64())
                                    .unwrap_or(0) as i32
                            };
                            let (ex, ey, ez) = (get_i("x"), get_i("y"), get_i("z"));
                            let (mx, my, mz) = map(ex as usize, ey as usize, ez as usize);
                            for (kk, vv) in inner.iter_mut() {
                                match kk.as_str() {
                                    "x" => *vv = Nbt::Int(mx as i32),
                                    "y" => *vv = Nbt::Int(my as i32),
                                    "z" => *vv = Nbt::Int(mz as i32),
                                    _ => {}
                                }
                            }
                        }
                    }
                }
            }
            out.bpd.push((out.index(nx, ny, nz) as i32, nd));
        }

        // entities: transform Pos [x,y,z] doubles
        for e in &self.entities {
            let mut ne = e.clone();
            if let Nbt::Compound(items) = &mut ne {
                for (k, v) in items.iter_mut() {
                    if k == "Pos" {
                        if let Nbt::List(elem, vals) = v {
                            if *elem == 6 && vals.len() >= 3 {
                                let (px, py, pz) = match (&vals[0], &vals[1], &vals[2]) {
                                    (Nbt::Double(a), Nbt::Double(b), Nbt::Double(c)) => {
                                        (*a, *b, *c)
                                    }
                                    _ => (0.0, 0.0, 0.0),
                                };
                                let (mx, my, mz) = map(px as usize, py as usize, pz as usize);
                                vals[0] = Nbt::Double(mx as f64 + px - px.floor());
                                vals[1] = Nbt::Double(my as f64 + py - py.floor());
                                vals[2] = Nbt::Double(mz as f64 + pz - pz.floor());
                            }
                        }
                    }
                }
            }
            out.entities.push(ne);
        }

        out.origin = self.origin;
        out.format_version = self.format_version;
        out.compression = self.compression;
        out.extra_root = self.extra_root.clone();
        out.extra_structure = self.extra_structure.clone();

        for i in 0..self.volume() {
            let (x, y, z) = self.coords(i);
            let (nx, ny, nz) = map(x, y, z);
            let di = out.index(nx, ny, nz);
            out.primary[di] = self.primary[i];
            out.secondary[di] = self.secondary[i];
        }
        Ok(out)
    }
}

/// Convenience constructors used by tests/bridge
pub fn entry(name: &str, states: Vec<(&str, Nbt)>) -> PaletteEntry {
    PaletteEntry {
        name: name.to_string(),
        states: states
            .into_iter()
            .map(|(k, v)| (k.to_string(), v))
            .collect(),
        version: CURRENT_BLOCK_VERSION,
        extra: Vec::new(),
    }
}
pub fn st_byte(v: i8) -> Nbt {
    Nbt::Byte(v)
}
pub fn st_int(v: i32) -> Nbt {
    Nbt::Int(v)
}
pub fn st_str(s: &str) -> Nbt {
    Nbt::String(s.to_string())
}
pub const _T: (u8, u8) = (TAG_BYTE, TAG_INT);
pub const _S: u8 = TAG_STRING;

#[cfg(test)]
mod tests {
    use super::*;

    fn dir_grid() -> Grid {
        let mut g = Grid::new([4, 3, 5]);
        g.palette.push(entry(
            "minecraft:oak_stairs",
            vec![
                ("minecraft:corner", st_str("none")),
                ("upside_down_bit", st_byte(0)),
                ("weirdo_direction", st_int(0)), // EAST
            ],
        ));
        let _i = g.index(0, 0, 0);
        g.primary[_i] = 0;
        g.palette.push(entry(
            "minecraft:dark_oak_door",
            vec![
                ("door_hinge_bit", st_byte(0)),
                ("minecraft:cardinal_direction", st_str("south")),
                ("open_bit", st_byte(0)),
                ("upper_block_bit", st_byte(0)),
            ],
        ));
        let _i = g.index(3, 1, 4);
        g.primary[_i] = 1;
        g.palette.push(entry(
            "minecraft:oak_log",
            vec![("pillar_axis", st_str("x"))],
        ));
        let _i = g.index(1, 2, 2);
        g.primary[_i] = 2;
        g
    }

    #[test]
    fn zyx_math() {
        let g = Grid::new([2, 3, 4]);
        assert_eq!(g.index(0, 0, 0), 0);
        assert_eq!(g.index(0, 0, 1), 1);
        assert_eq!(g.index(0, 1, 0), 4);
        assert_eq!(g.index(1, 0, 0), 12);
        for x in 0..2 {
            for y in 0..3 {
                for z in 0..4 {
                    assert_eq!(g.coords(g.index(x, y, z)), (x, y, z));
                }
            }
        }
    }

    #[test]
    fn four_rot90_is_identity_semantic() {
        let g = dir_grid();
        let mut r = g.clone();
        for _ in 0..4 {
            r = r.transformed("rot90").unwrap();
        }
        assert_eq!(r.size, g.size);
        assert_eq!(r.primary, g.primary);
        assert_eq!(r.palette, g.palette);
    }

    #[test]
    fn two_mirrors_identity() {
        let g = dir_grid();
        for kind in ["mirror_x", "mirror_z"] {
            let m = g.transformed(kind).unwrap().transformed(kind).unwrap();
            assert_eq!(m.primary, g.primary);
            assert_eq!(m.palette, g.palette);
        }
    }

    #[test]
    fn rot90_expected_states() {
        let g = dir_grid();
        let r = g.transformed("rot90").unwrap();
        // (0,0,0) -> (4,0,0); stair EAST(0) -> SOUTH(2)
        assert_eq!(r.primary[r.index(4, 0, 0)], 0);
        assert_eq!(r.palette[0].state("weirdo_direction"), Some(&Nbt::Int(2)));
        // door (3,1,4) -> (0,1,3); south -> west
        assert_eq!(r.primary[r.index(0, 1, 3)], 1);
        assert_eq!(
            r.palette[1].state("minecraft:cardinal_direction"),
            Some(&Nbt::String("west".into()))
        );
        // log axis x -> z
        assert_eq!(
            r.palette[2].state("pillar_axis"),
            Some(&Nbt::String("z".into()))
        );
    }

    #[test]
    fn bpd_remapped() {
        let mut g = Grid::new([4, 3, 5]);
        g.palette.push(entry(
            "minecraft:chest",
            vec![("minecraft:cardinal_direction", st_str("north"))],
        ));
        let _i = g.index(0, 0, 0);
        g.primary[_i] = 0;
        g.bpd.push((
            g.index(0, 0, 0) as i32,
            crate::nbt::compound(vec![(
                "block_entity_data".into(),
                crate::nbt::compound(vec![
                    ("id".into(), st_str("Chest")),
                    ("x".into(), Nbt::Int(0)),
                    ("y".into(), Nbt::Int(0)),
                    ("z".into(), Nbt::Int(0)),
                ]),
            )]),
        ));
        let r = g.transformed("rot90").unwrap();
        let ni = r.index(4, 0, 0) as i32;
        let be = r.bpd.iter().find(|(i, _)| *i == ni).unwrap().1.clone();
        let inner = be.compound_get("block_entity_data").unwrap();
        assert_eq!(inner.compound_get("x").and_then(|v| v.as_i64()), Some(4));
        assert_eq!(
            inner.compound_get("id").and_then(|v| v.as_str()),
            Some("Chest")
        );
        // chest facing north -> east
        assert_eq!(
            r.palette[0].state("minecraft:cardinal_direction"),
            Some(&Nbt::String("east".into()))
        );
    }
}
