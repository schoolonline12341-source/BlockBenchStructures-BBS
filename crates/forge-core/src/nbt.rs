//! Little-endian NBT codec (Bedrock disk format). Std-only, schemaless and
//! lossless: unknown fields survive a round-trip. All malformed input
//! returns Err — never panics.
//!
//! Spec: https://wiki.bedrock.dev/nbt/mcstructure (Bedrock-OSS/bedrock-wiki)

use crate::json::Json;
use std::fmt::Write as _;

pub const TAG_END: u8 = 0;
pub const TAG_BYTE: u8 = 1;
pub const TAG_SHORT: u8 = 2;
pub const TAG_INT: u8 = 3;
pub const TAG_LONG: u8 = 4;
pub const TAG_FLOAT: u8 = 5;
pub const TAG_DOUBLE: u8 = 6;
pub const TAG_BYTE_ARRAY: u8 = 7;
pub const TAG_STRING: u8 = 8;
pub const TAG_LIST: u8 = 9;
pub const TAG_COMPOUND: u8 = 10;
pub const TAG_INT_ARRAY: u8 = 11;
pub const TAG_LONG_ARRAY: u8 = 12;

#[derive(Debug, Clone, PartialEq)]
pub enum Nbt {
    Byte(i8),
    Short(i16),
    Int(i32),
    Long(i64),
    Float(f32),
    Double(f64),
    ByteArray(Vec<u8>),
    String(String),
    List(u8, Vec<Nbt>), // (elem_type, items)
    Compound(Vec<(String, Nbt)>),
    IntArray(Vec<i32>),
    LongArray(Vec<i64>),
}

impl Nbt {
    pub fn tag(&self) -> u8 {
        match self {
            Nbt::Byte(_) => TAG_BYTE,
            Nbt::Short(_) => TAG_SHORT,
            Nbt::Int(_) => TAG_INT,
            Nbt::Long(_) => TAG_LONG,
            Nbt::Float(_) => TAG_FLOAT,
            Nbt::Double(_) => TAG_DOUBLE,
            Nbt::ByteArray(_) => TAG_BYTE_ARRAY,
            Nbt::String(_) => TAG_STRING,
            Nbt::List(t, _) => *t,
            Nbt::Compound(_) => TAG_COMPOUND,
            Nbt::IntArray(_) => TAG_INT_ARRAY,
            Nbt::LongArray(_) => TAG_LONG_ARRAY,
        }
    }
    pub fn compound_get<'a>(&'a self, key: &str) -> Option<&'a Nbt> {
        if let Nbt::Compound(items) = self {
            items.iter().find(|(k, _)| k == key).map(|(_, v)| v)
        } else {
            None
        }
    }
    pub fn as_i64(&self) -> Option<i64> {
        match self {
            Nbt::Byte(v) => Some(*v as i64),
            Nbt::Short(v) => Some(*v as i64),
            Nbt::Int(v) => Some(*v as i64),
            Nbt::Long(v) => Some(*v),
            _ => None,
        }
    }
    pub fn as_str(&self) -> Option<&str> {
        if let Nbt::String(s) = self {
            Some(s)
        } else {
            None
        }
    }
    // JSON encoding preserving tag types: {"t": tag, "v": value}
    pub fn to_json(&self) -> Json {
        // an empty List(TAG_END, ..) must still serialize as tag List (10);
        // the element type is carried in "v"."e"
        let t = match self {
            Nbt::List(_, _) => TAG_LIST,
            other => other.tag(),
        };
        let v = match self {
            Nbt::Byte(x) => Json::num(*x as i64),
            Nbt::Short(x) => Json::num(*x as i64),
            Nbt::Int(x) => Json::num(*x as i64),
            Nbt::Long(x) => Json::num(*x),
            Nbt::Float(x) => Json::Num(*x as f64),
            Nbt::Double(x) => Json::Num(*x),
            Nbt::ByteArray(b) => Json::Str(base64_encode(b)),
            Nbt::String(s) => Json::Str(s.clone()),
            Nbt::List(elem, items) => Json::obj(vec![
                ("e", Json::num(*elem as i64)),
                ("i", Json::Arr(items.iter().map(|x| x.to_json()).collect())),
            ]),
            Nbt::Compound(items) => Json::Arr(
                items
                    .iter()
                    .map(|(k, v)| Json::Arr(vec![Json::Str(k.clone()), v.to_json()]))
                    .collect(),
            ),
            Nbt::IntArray(a) => Json::Arr(a.iter().map(|x| Json::num(*x as i64)).collect()),
            Nbt::LongArray(a) => Json::Arr(a.iter().map(|x| Json::num(*x)).collect()),
        };
        Json::obj(vec![("t", Json::num(t as i64)), ("v", v)])
    }
    pub fn from_json(j: &Json) -> Result<Nbt, String> {
        let t = j.get("t").and_then(|x| x.as_num()).ok_or("missing t")? as u8;
        let v = j.get("v").ok_or("missing v")?;
        let n = |x: &Json| x.as_num().ok_or("num expected").map(|n| n as i64);
        Ok(match t {
            TAG_BYTE => Nbt::Byte(n(v)? as i8),
            TAG_SHORT => Nbt::Short(n(v)? as i16),
            TAG_INT => Nbt::Int(n(v)? as i32),
            TAG_LONG => Nbt::Long(n(v)?),
            TAG_FLOAT => Nbt::Float(n(v)? as f32),
            TAG_DOUBLE => Nbt::Double(v.as_num().ok_or("num")?),
            TAG_BYTE_ARRAY => Nbt::ByteArray(base64_decode(v.as_str().ok_or("str")?)?),
            TAG_STRING => Nbt::String(v.as_str().ok_or("str")?.to_string()),
            TAG_LIST => {
                let e = v.get("e").and_then(|x| x.as_num()).ok_or("e")? as u8;
                let items = v
                    .get("i")
                    .and_then(|x| x.as_arr())
                    .ok_or("i")?
                    .iter()
                    .map(Nbt::from_json)
                    .collect::<Result<Vec<_>, _>>()?;
                Nbt::List(e, items)
            }
            TAG_COMPOUND => {
                let arr = v.as_arr().ok_or("compound arr")?;
                let mut items = Vec::new();
                for pair in arr {
                    let p = pair.as_arr().ok_or("pair")?;
                    items.push((
                        p[0].as_str().ok_or("key")?.to_string(),
                        Nbt::from_json(&p[1])?,
                    ));
                }
                Nbt::Compound(items)
            }
            TAG_INT_ARRAY => Nbt::IntArray(
                v.as_arr()
                    .ok_or("ia")?
                    .iter()
                    .map(|x| n(x).map(|v| v as i32))
                    .collect::<Result<_, _>>()?,
            ),
            TAG_LONG_ARRAY => Nbt::LongArray(
                v.as_arr()
                    .ok_or("la")?
                    .iter()
                    .map(n)
                    .collect::<Result<_, _>>()?,
            ),
            _ => return Err(format!("bad tag {t}")),
        })
    }
}

// --- base64 (std-only) ---
const B64: &[u8] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
pub fn base64_encode(data: &[u8]) -> String {
    let mut out = String::new();
    for chunk in data.chunks(3) {
        let b = [
            chunk[0],
            *chunk.get(1).unwrap_or(&0),
            *chunk.get(2).unwrap_or(&0),
        ];
        let n = ((b[0] as u32) << 16) | ((b[1] as u32) << 8) | b[2] as u32;
        out.push(B64[(n >> 18) as usize & 63] as char);
        out.push(B64[(n >> 12) as usize & 63] as char);
        out.push(if chunk.len() > 1 {
            B64[(n >> 6) as usize & 63] as char
        } else {
            '='
        });
        out.push(if chunk.len() > 2 {
            B64[n as usize & 63] as char
        } else {
            '='
        });
    }
    out
}
pub fn base64_decode(s: &str) -> Result<Vec<u8>, String> {
    let mut vals = Vec::new();
    for c in s.chars() {
        if c == '=' {
            break;
        }
        let v = B64
            .iter()
            .position(|&x| x as char == c)
            .ok_or("bad b64 char")? as u32;
        vals.push(v);
    }
    let mut out = Vec::new();
    for chunk in vals.chunks(4) {
        let mut n = 0u32;
        for (i, v) in chunk.iter().enumerate() {
            n |= v << (18 - 6 * i);
        }
        out.push((n >> 16) as u8);
        if chunk.len() > 2 {
            out.push((n >> 8) as u8);
        }
        if chunk.len() > 3 {
            out.push(n as u8);
        }
    }
    Ok(out)
}

// --- reader ---
pub struct Reader<'a> {
    pub b: &'a [u8],
    pub i: usize,
}

impl<'a> Reader<'a> {
    pub fn new(b: &'a [u8]) -> Self {
        Reader { b, i: 0 }
    }
    pub fn take(&mut self, n: usize) -> Result<&'a [u8], String> {
        if self.i + n > self.b.len() {
            return Err(format!("truncated: need {n} at {}", self.i));
        }
        let s = &self.b[self.i..self.i + n];
        self.i += n;
        Ok(s)
    }
    pub fn u8(&mut self) -> Result<u8, String> {
        Ok(self.take(1)?[0])
    }
    pub fn i8(&mut self) -> Result<i8, String> {
        Ok(self.take(1)?[0] as i8)
    }
    pub fn u16(&mut self) -> Result<u16, String> {
        let b = self.take(2)?;
        Ok(u16::from_le_bytes([b[0], b[1]]))
    }
    pub fn i16(&mut self) -> Result<i16, String> {
        let b = self.take(2)?;
        Ok(i16::from_le_bytes([b[0], b[1]]))
    }
    pub fn i32(&mut self) -> Result<i32, String> {
        let b = self.take(4)?;
        Ok(i32::from_le_bytes([b[0], b[1], b[2], b[3]]))
    }
    pub fn u32(&mut self) -> Result<u32, String> {
        let b = self.take(4)?;
        Ok(u32::from_le_bytes([b[0], b[1], b[2], b[3]]))
    }
    pub fn i64(&mut self) -> Result<i64, String> {
        let b = self.take(8)?;
        Ok(i64::from_le_bytes([
            b[0], b[1], b[2], b[3], b[4], b[5], b[6], b[7],
        ]))
    }
    pub fn f32(&mut self) -> Result<f32, String> {
        Ok(f32::from_bits(self.u32()?))
    }
    pub fn f64(&mut self) -> Result<f64, String> {
        Ok(f64::from_bits(self.i64()? as u64))
    }
    pub fn string(&mut self) -> Result<String, String> {
        let n = self.u16()? as usize;
        let raw = self.take(n)?;
        String::from_utf8(raw.to_vec()).map_err(|e| format!("invalid UTF-8 at {}: {e}", self.i - n))
    }
}

pub fn read_payload(r: &mut Reader, t: u8) -> Result<Nbt, String> {
    Ok(match t {
        TAG_BYTE => Nbt::Byte(r.i8()?),
        TAG_SHORT => Nbt::Short(r.i16()?),
        TAG_INT => Nbt::Int(r.i32()?),
        TAG_LONG => Nbt::Long(r.i64()?),
        TAG_FLOAT => Nbt::Float(r.f32()?),
        TAG_DOUBLE => Nbt::Double(r.f64()?),
        TAG_BYTE_ARRAY => {
            let n = r.u32()? as usize;
            if n > 1_000_000_000 {
                return Err(format!("byte array too large: {n}"));
            }
            Nbt::ByteArray(r.take(n)?.to_vec())
        }
        TAG_STRING => Nbt::String(r.string()?),
        TAG_LIST => {
            let elem = r.u8()?;
            let n = r.u32()? as usize;
            if elem == TAG_END {
                if n != 0 {
                    return Err("End list must be empty".into());
                }
                Nbt::List(elem, vec![])
            } else {
                if n > 100_000_000 {
                    return Err(format!("list too large: {n}"));
                }
                let mut items = Vec::with_capacity(n.min(1024));
                for _ in 0..n {
                    items.push(read_payload(r, elem)?);
                }
                Nbt::List(elem, items)
            }
        }
        TAG_COMPOUND => {
            let mut items = Vec::new();
            loop {
                let t = r.u8()?;
                if t == TAG_END {
                    break;
                }
                if t == 0 || t > TAG_LONG_ARRAY {
                    return Err(format!("invalid tag type {t} at {}", r.i - 1));
                }
                let name = r.string()?;
                let v = read_payload(r, t)?;
                items.push((name, v));
            }
            Nbt::Compound(items)
        }
        TAG_INT_ARRAY => {
            let n = r.u32()? as usize;
            if n > 100_000_000 {
                return Err(format!("int array too large: {n}"));
            }
            let mut a = Vec::with_capacity(n.min(1024));
            for _ in 0..n {
                a.push(r.i32()?);
            }
            Nbt::IntArray(a)
        }
        TAG_LONG_ARRAY => {
            let n = r.u32()? as usize;
            if n > 100_000_000 {
                return Err(format!("long array too large: {n}"));
            }
            let mut a = Vec::with_capacity(n.min(1024));
            for _ in 0..n {
                a.push(r.i64()?);
            }
            Nbt::LongArray(a)
        }
        _ => return Err(format!("invalid tag type {t}")),
    })
}

/// Parse a full NBT document (root tag type + name + payload), little-endian.
pub fn loads(data: &[u8]) -> Result<Nbt, String> {
    if data.is_empty() {
        return Err("empty NBT input".into());
    }
    let mut r = Reader::new(data);
    let root_type = r.u8()?;
    if root_type == TAG_END {
        return Err("root tag cannot be End".into());
    }
    if root_type > TAG_LONG_ARRAY {
        return Err(format!("invalid root tag type {root_type}"));
    }
    let _name = r.string()?;
    let v = read_payload(&mut r, root_type)?;
    if r.i != data.len() {
        return Err(format!("trailing {} bytes after root", data.len() - r.i));
    }
    Ok(v)
}

// --- writer ---
pub struct Writer {
    pub out: Vec<u8>,
}

impl Writer {
    pub fn new() -> Self {
        Writer { out: Vec::new() }
    }
    pub fn u8(&mut self, v: u8) {
        self.out.push(v);
    }
    pub fn i8(&mut self, v: i8) {
        self.out.push(v as u8);
    }
    pub fn u16(&mut self, v: u16) {
        self.out.extend_from_slice(&v.to_le_bytes());
    }
    pub fn i16(&mut self, v: i16) {
        self.out.extend_from_slice(&v.to_le_bytes());
    }
    pub fn i32(&mut self, v: i32) {
        self.out.extend_from_slice(&v.to_le_bytes());
    }
    pub fn u32(&mut self, v: u32) {
        self.out.extend_from_slice(&v.to_le_bytes());
    }
    pub fn i64(&mut self, v: i64) {
        self.out.extend_from_slice(&v.to_le_bytes());
    }
    pub fn f32(&mut self, v: f32) {
        self.u32(v.to_bits());
    }
    pub fn f64(&mut self, v: f64) {
        self.i64(v.to_bits() as i64);
    }
    pub fn string(&mut self, s: &str) {
        let b = s.as_bytes();
        self.u16(b.len() as u16);
        self.out.extend_from_slice(b);
    }
    pub fn bytes(&mut self, b: &[u8]) {
        self.out.extend_from_slice(b);
    }
}

impl Default for Writer {
    fn default() -> Self {
        Self::new()
    }
}

pub fn write_payload(w: &mut Writer, v: &Nbt) {
    match v {
        Nbt::Byte(x) => w.i8(*x),
        Nbt::Short(x) => w.i16(*x),
        Nbt::Int(x) => w.i32(*x),
        Nbt::Long(x) => w.i64(*x),
        Nbt::Float(x) => w.f32(*x),
        Nbt::Double(x) => w.f64(*x),
        Nbt::ByteArray(b) => {
            w.u32(b.len() as u32);
            w.bytes(b);
        }
        Nbt::String(s) => w.string(s),
        Nbt::List(elem, items) => {
            w.u8(*elem);
            w.u32(items.len() as u32);
            for it in items {
                write_payload(w, it);
            }
        }
        Nbt::Compound(items) => {
            for (k, val) in items {
                // An empty List(TAG_END, ..) reports tag()==0, which would
                // terminate the compound — always emit the container tag.
                let t = match val {
                    Nbt::List(_, _) => TAG_LIST,
                    other => other.tag(),
                };
                w.u8(t);
                w.string(k);
                write_payload(w, val);
            }
            w.u8(TAG_END);
        }
        Nbt::IntArray(a) => {
            w.u32(a.len() as u32);
            for x in a {
                w.i32(*x);
            }
        }
        Nbt::LongArray(a) => {
            w.u32(a.len() as u32);
            for x in a {
                w.i64(*x);
            }
        }
    }
}

/// Serialize a root tag (type + name + payload).
pub fn dumps(root: &Nbt, name: &str) -> Vec<u8> {
    let mut w = Writer::new();
    w.u8(root.tag());
    w.string(name);
    write_payload(&mut w, root);
    w.out
}

/// Compound helpers
pub fn compound(pairs: Vec<(String, Nbt)>) -> Nbt {
    Nbt::Compound(pairs)
}
pub fn get<'a>(c: &'a Nbt, key: &str) -> Option<&'a Nbt> {
    c.compound_get(key)
}

pub fn int_list(values: &[i32]) -> Nbt {
    Nbt::List(TAG_INT, values.iter().map(|v| Nbt::Int(*v)).collect())
}

pub fn nbt_to_string(v: &Nbt) -> String {
    match v {
        Nbt::Compound(items) => {
            let mut s = String::from("{");
            for (i, (k, val)) in items.iter().enumerate() {
                if i > 0 {
                    s.push(',');
                }
                let _ = write!(s, "{k}:{:?}", val);
            }
            s.push('}');
            s
        }
        _ => format!("{v:?}"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn roundtrip_all_types() {
        let root = compound(vec![
            ("b".into(), Nbt::Byte(-5)),
            ("i".into(), Nbt::Int(-70000)),
            ("l".into(), Nbt::Long(i64::MAX)),
            ("f".into(), Nbt::Float(1.5)),
            ("d".into(), Nbt::Double(-2.25)),
            ("ba".into(), Nbt::ByteArray(vec![0, 255, 7])),
            ("s".into(), Nbt::String("héllo".into())),
            ("li".into(), int_list(&[1, -2, 3])),
            ("le".into(), Nbt::List(TAG_END, vec![])),
            ("co".into(), compound(vec![("x".into(), Nbt::Int(1))])),
            ("ia".into(), Nbt::IntArray(vec![5, 6])),
            ("la".into(), Nbt::LongArray(vec![7])),
        ]);
        let bytes = dumps(&root, "");
        let back = loads(&bytes).unwrap();
        assert_eq!(root, back);
    }
    #[test]
    fn malformed() {
        assert!(loads(b"").is_err());
        assert!(loads(b"\x00\x00\x00").is_err());
        assert!(loads(b"\x0a\x00\x00").is_err());
        assert!(loads(b"\x0a\x00\x00abc").is_err());
    }
    #[test]
    fn b64() {
        for s in ["", "a", "ab", "abc", "hello world"] {
            assert_eq!(
                base64_decode(&base64_encode(s.as_bytes())).unwrap(),
                s.as_bytes()
            );
        }
    }
}
