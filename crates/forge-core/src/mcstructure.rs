//! `.mcstructure` v1/v2 reader/writer (Bedrock), incl. v2 `compression=1`
//! partial zlib of the `structure` compound only. Lossless: unknown root /
//! structure / palette fields, block_position_data, entities and
//! structure_world_origin survive a round-trip. Spec:
//! https://wiki.bedrock.dev/nbt/mcstructure

use crate::grid::{Grid, PaletteEntry, CURRENT_BLOCK_VERSION};
use crate::nbt::{
    self, Nbt, TAG_BYTE_ARRAY, TAG_COMPOUND, TAG_INT, TAG_INT_ARRAY, TAG_LIST, TAG_STRING,
};
use crate::zlib;

pub const MAX_DIMENSION: usize = 512;
pub const MAX_VOLUME: usize = 200_000_000;

fn req(cond: bool, msg: &str) -> Result<(), String> {
    if cond {
        Ok(())
    } else {
        Err(msg.to_string())
    }
}

fn int_list(values: &[i32]) -> Nbt {
    nbt::int_list(values)
}

fn decode_indices(payload: &Nbt, expected: usize, ctx: &str) -> Result<Vec<i32>, String> {
    match payload {
        Nbt::List(elem, items) => {
            req(*elem == TAG_INT, &format!("{ctx}: expected List<Int>"))?;
            let out: Vec<i32> = items
                .iter()
                .map(|v| v.as_i64().unwrap_or(0) as i32)
                .collect();
            req(
                out.len() == expected,
                &format!("{ctx}: {} cells, expected {expected}", out.len()),
            )?;
            Ok(out)
        }
        Nbt::IntArray(a) => {
            req(
                a.len() == expected,
                &format!("{ctx}: {} cells, expected {expected}", a.len()),
            )?;
            Ok(a.clone())
        }
        _ => Err(format!("{ctx}: unexpected payload")),
    }
}

fn palette_order(map: &[(String, Nbt)]) -> Vec<String> {
    let mut numeric: Vec<(i64, String)> = Vec::new();
    for (k, _) in map {
        match k.parse::<i64>() {
            Ok(n) => numeric.push((n, k.clone())),
            Err(_) => return map.iter().map(|(k, _)| k.clone()).collect(),
        }
    }
    numeric.sort();
    if numeric.len() == map.len() && numeric.iter().map(|(n, _)| *n).eq(0..map.len() as i64) {
        numeric.into_iter().map(|(_, k)| k).collect()
    } else {
        map.iter().map(|(k, _)| k.clone()).collect()
    }
}

/// Parse `.mcstructure` bytes (v1, v2, v2 compression=1) into a Grid.
pub fn loads(data: &[u8]) -> Result<Grid, String> {
    let root_tag = nbt::loads(data)?;
    let root = match &root_tag {
        Nbt::Compound(items) => items,
        _ => return Err("root must be a Compound".into()),
    };
    let get = |k: &str| root.iter().find(|(kk, _)| kk == k).map(|(_, v)| v);

    let fmt = get("format_version").and_then(|v| v.as_i64()).unwrap_or(0);
    req(
        fmt == 1 || fmt == 2,
        &format!("unsupported format_version {fmt}"),
    )?;

    let size_tag = get("size").ok_or("missing size")?;
    let dims: Vec<i32> = match size_tag {
        Nbt::List(_, items) => items
            .iter()
            .map(|v| v.as_i64().unwrap_or(0) as i32)
            .collect(),
        Nbt::IntArray(a) => a.clone(),
        _ => return Err("size must be List<Int> or IntArray".into()),
    };
    req(dims.len() == 3, "size must have 3 entries")?;
    let (sx, sy, sz) = (dims[0] as usize, dims[1] as usize, dims[2] as usize);
    req(sx > 0 && sy > 0 && sz > 0, "invalid size")?;
    req(
        sx <= MAX_DIMENSION && sy <= MAX_DIMENSION && sz <= MAX_DIMENSION,
        "size exceeds bound",
    )?;
    req(sx * sy * sz <= MAX_VOLUME, "structure too large")?;

    let compression = get("compression").and_then(|v| v.as_i64()).unwrap_or(0) as i32;
    req(
        compression == 0 || compression == 1,
        "unsupported compression",
    )?;

    let origin: [i32; 3] = match get("structure_world_origin") {
        Some(Nbt::List(_, items)) if items.len() >= 3 => [
            items[0].as_i64().unwrap_or(0) as i32,
            items[1].as_i64().unwrap_or(0) as i32,
            items[2].as_i64().unwrap_or(0) as i32,
        ],
        _ => [0, 0, 0],
    };

    let struct_tag = get("structure").ok_or("missing structure")?;
    let structure_items: Vec<(String, Nbt)> = if compression == 1 {
        match struct_tag {
            Nbt::ByteArray(raw) => {
                let inner = zlib::decompress(raw, 1 << 30)?;
                match nbt::loads(&inner)? {
                    Nbt::Compound(items) => items,
                    _ => return Err("compressed structure must be a Compound".into()),
                }
            }
            _ => return Err("compression=1 requires structure ByteArray".into()),
        }
    } else {
        match struct_tag {
            Nbt::Compound(items) => items.clone(),
            _ => return Err("uncompressed structure must be a Compound".into()),
        }
    };
    let sget = |k: &str| {
        structure_items
            .iter()
            .find(|(kk, _)| kk == k)
            .map(|(_, v)| v)
    };

    let mut grid = Grid::new([sx, sy, sz]);
    grid.format_version = fmt as i32;
    grid.compression = compression;
    grid.origin = origin;

    // block_indices
    let bi = sget("block_indices").ok_or("missing block_indices")?;
    let layers = match bi {
        Nbt::List(_, items) => items.clone(),
        _ => return Err("block_indices must be a List".into()),
    };
    req(!layers.is_empty(), "block_indices must have >= 1 layer")?;
    grid.primary = decode_indices(&layers[0], grid.volume(), "block_indices[0]")?;
    grid.secondary = if layers.len() >= 2 {
        decode_indices(&layers[1], grid.volume(), "block_indices[1]")?
    } else {
        vec![-1; grid.volume()]
    };

    // palette
    let palette = sget("palette").ok_or("missing palette")?;
    let default = palette
        .compound_get("default")
        .ok_or("missing palette.default")?;
    let bp = default
        .compound_get("block_palette")
        .ok_or("missing block_palette")?;
    let bp_items = match bp {
        Nbt::Compound(items) => items.clone(),
        _ => return Err("block_palette must be a Compound".into()),
    };
    for key in palette_order(&bp_items) {
        let entry_tag = bp_items.iter().find(|(k, _)| *k == key).unwrap().1.clone();
        let items = match &entry_tag {
            Nbt::Compound(items) => items.clone(),
            _ => return Err(format!("palette entry {key} must be a Compound")),
        };
        let mut name = String::new();
        let mut states = Vec::new();
        let mut version = CURRENT_BLOCK_VERSION;
        let mut extra = Vec::new();
        for (k, v) in &items {
            match k.as_str() {
                "name" => name = v.as_str().unwrap_or("").to_string(),
                "states" => {
                    if let Nbt::Compound(sitems) = v {
                        states = sitems.clone();
                    }
                }
                "version" => version = v.as_i64().unwrap_or(CURRENT_BLOCK_VERSION as i64) as i32,
                _ => extra.push((k.clone(), v.clone())),
            }
        }
        grid.palette.push(PaletteEntry {
            name,
            states,
            version,
            extra,
        });
    }

    // block_position_data
    if let Some(bpd) = sget("block_position_data") {
        if let Nbt::Compound(items) = bpd {
            for (k, v) in items {
                if let Ok(idx) = k.parse::<i32>() {
                    grid.bpd.push((idx, v.clone()));
                }
            }
        }
    }

    // entities
    if let Some(ent) = sget("entities") {
        if let Nbt::List(_, items) = ent {
            for v in items {
                grid.entities.push(v.clone());
            }
        }
    }

    // unknown fields preserved
    let known_root = [
        "format_version",
        "size",
        "structure",
        "structure_world_origin",
        "compression",
    ];
    for (k, v) in root {
        if !known_root.contains(&k.as_str()) {
            grid.extra_root.push((k.clone(), v.clone()));
        }
    }
    let known_struct = [
        "block_indices",
        "palette",
        "block_position_data",
        "entities",
    ];
    for (k, v) in &structure_items {
        if !known_struct.contains(&k.as_str()) {
            grid.extra_structure.push((k.clone(), v.clone()));
        }
    }

    Ok(grid)
}

fn structure_compound(grid: &Grid, fmt: i32, include_secondary: bool) -> Nbt {
    let volume = grid.volume();
    let mut layers: Vec<Nbt> = Vec::new();
    if fmt == 1 {
        layers.push(int_list(&grid.primary));
        if include_secondary || grid.secondary.iter().any(|v| *v != -1) {
            layers.push(int_list(&grid.secondary));
        } else {
            layers.push(int_list(&vec![-1; grid.volume()]));
        }
    } else {
        layers.push(Nbt::IntArray(grid.primary.clone()));
        if include_secondary || grid.secondary.iter().any(|v| *v != -1) {
            layers.push(Nbt::IntArray(grid.secondary.clone()));
        }
    }
    let _ = volume;
    let block_indices = Nbt::List(if fmt == 1 { TAG_LIST } else { TAG_INT_ARRAY }, layers);

    let entities = Nbt::List(TAG_COMPOUND, grid.entities.clone());

    let mut block_palette_items: Vec<(String, Nbt)> = Vec::new();
    for (i, e) in grid.palette.iter().enumerate() {
        let mut pairs: Vec<(String, Nbt)> = Vec::new();
        pairs.push(("name".into(), Nbt::String(e.name.clone())));
        pairs.push(("states".into(), Nbt::Compound(e.states.clone())));
        pairs.push(("version".into(), Nbt::Int(e.version)));
        for (k, v) in &e.extra {
            pairs.push((k.clone(), v.clone()));
        }
        block_palette_items.push((i.to_string(), Nbt::Compound(pairs)));
    }
    let palette = nbt::compound(vec![(
        "default".into(),
        nbt::compound(vec![(
            "block_palette".into(),
            Nbt::Compound(block_palette_items),
        )]),
    )]);

    let mut items: Vec<(String, Nbt)> = vec![
        ("block_indices".into(), block_indices),
        ("entities".into(), entities),
        ("palette".into(), palette),
    ];
    if !grid.bpd.is_empty() {
        let bpd: Vec<(String, Nbt)> = grid
            .bpd
            .iter()
            .map(|(i, v)| (i.to_string(), v.clone()))
            .collect();
        items.push(("block_position_data".into(), Nbt::Compound(bpd)));
    }
    for (k, v) in &grid.extra_structure {
        if !items.iter().any(|(kk, _)| kk == k) {
            items.push((k.clone(), v.clone()));
        }
    }
    Nbt::Compound(items)
}

/// Serialize a grid to `.mcstructure` bytes.
pub fn dumps(grid: &Grid, format_version: i32, compression: i32) -> Result<Vec<u8>, String> {
    dumps_opts(grid, format_version, compression, true)
}

pub fn dumps_opts(
    grid: &Grid,
    format_version: i32,
    compression: i32,
    include_secondary: bool,
) -> Result<Vec<u8>, String> {
    req(
        format_version == 1 || format_version == 2,
        "unsupported format_version",
    )?;
    req(
        compression == 0 || compression == 1,
        "unsupported compression",
    )?;
    req(
        !(format_version == 1 && compression == 1),
        "compression=1 requires format_version=2",
    )?;

    let structure = structure_compound(grid, format_version, include_secondary);

    let mut root: Vec<(String, Nbt)> = vec![
        ("format_version".into(), Nbt::Int(format_version)),
        (
            "size".into(),
            int_list(&[
                grid.size[0] as i32,
                grid.size[1] as i32,
                grid.size[2] as i32,
            ]),
        ),
        ("structure_world_origin".into(), int_list(&grid.origin)),
    ];
    for (k, v) in &grid.extra_root {
        if !root.iter().any(|(kk, _)| kk == k) {
            root.push((k.clone(), v.clone()));
        }
    }
    if compression == 1 {
        root.push(("compression".into(), Nbt::Int(1)));
        let inner = nbt::dumps(&structure, "");
        let z = zlib::compress(&inner, 6)?;
        root.push(("structure".into(), Nbt::ByteArray(z)));
    } else {
        root.push(("structure".into(), structure));
    }
    Ok(nbt::dumps(&Nbt::Compound(root), ""))
}

#[allow(unused_imports)]
use TAG_BYTE_ARRAY as _TBA;
#[allow(unused_imports)]
use TAG_STRING as _TS;

#[cfg(test)]
mod tests {
    use super::*;
    use crate::grid::{entry, st_byte, st_int, st_str};

    fn sample() -> Grid {
        let mut g = Grid::new([4, 3, 2]);
        g.palette.push(entry(
            "minecraft:oak_stairs",
            vec![
                ("minecraft:corner", st_str("none")),
                ("upside_down_bit", st_byte(1)),
                ("weirdo_direction", st_int(2)),
            ],
        ));
        let i0 = g.index(0, 0, 0);
        g.primary[i0] = 0;
        g.palette.push(entry(
            "minecraft:oak_log",
            vec![("pillar_axis", st_str("y"))],
        ));
        let i1 = g.index(3, 2, 1);
        g.primary[i1] = 1;
        g.extra_root.push(("future".into(), Nbt::Int(42)));
        g
    }

    #[test]
    fn roundtrip_v1_v2_compressed() {
        let g = sample();
        for (fmt, comp) in [(1, 0), (2, 0), (2, 1)] {
            let bytes = dumps(&g, fmt, comp).unwrap();
            let g2 = loads(&bytes).unwrap();
            assert_eq!(g2.size, g.size, "fmt {fmt}");
            assert_eq!(g2.primary, g.primary);
            assert_eq!(g2.palette, g.palette);
            assert_eq!(g2.extra_root, g.extra_root);
        }
    }

    #[test]
    fn voids_preserved() {
        let g = Grid::new([2, 2, 2]);
        let bytes = dumps(&g, 2, 0).unwrap();
        let g2 = loads(&bytes).unwrap();
        assert!(g2.primary.iter().all(|v| *v == -1));
    }

    #[test]
    fn malformed() {
        assert!(loads(b"").is_err());
        assert!(loads(b"garbage!!").is_err());
    }

    #[test]
    fn tag_types_in_palette() {
        let g = sample();
        let bytes = dumps(&g, 2, 0).unwrap();
        let g2 = loads(&bytes).unwrap();
        let st = &g2.palette[0].states;
        assert_eq!(
            st.iter().find(|(k, _)| k == "upside_down_bit").unwrap().1,
            Nbt::Byte(1)
        );
        assert_eq!(
            st.iter().find(|(k, _)| k == "weirdo_direction").unwrap().1,
            Nbt::Int(2)
        );
        assert_eq!(
            st.iter().find(|(k, _)| k == "minecraft:corner").unwrap().1,
            Nbt::String("none".into())
        );
    }
}
