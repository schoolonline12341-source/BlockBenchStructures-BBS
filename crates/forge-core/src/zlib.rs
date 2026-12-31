//! zlib compress/decompress via the system libz (FFI) — no crates.io needed.

use std::os::raw::{c_int, c_ulong, c_ulonglong};

#[link(name = ":libz.so.1")]
extern "C" {
    fn compressBound(source_len: c_ulong) -> c_ulong;
    fn compress2(dest: *mut u8, dest_len: *mut c_ulong, source: *const u8, source_len: c_ulong, level: c_int) -> c_int;
    fn uncompress(dest: *mut u8, dest_len: *mut c_ulong, source: *const u8, source_len: c_ulong) -> c_int;
    fn zlibVersion() -> *const std::os::raw::c_char;
}

pub fn compress(data: &[u8], level: i32) -> Result<Vec<u8>, String> {
    let bound = unsafe { compressBound(data.len() as c_ulong) };
    let mut out = vec![0u8; bound as usize];
    let mut out_len = bound;
    let r = unsafe {
        compress2(out.as_mut_ptr(), &mut out_len, data.as_ptr(), data.len() as c_ulong, level as c_int)
    };
    if r != 0 { return Err(format!("zlib compress failed: {r}")); }
    out.truncate(out_len as usize);
    Ok(out)
}

pub fn decompress(data: &[u8], max_out: usize) -> Result<Vec<u8>, String> {
    // grow the output buffer until inflate succeeds or a cap is hit
    let mut cap = data.len().saturating_mul(4).max(1024).min(max_out.max(1024));
    loop {
        let mut out = vec![0u8; cap];
        let mut out_len = cap as c_ulong;
        let r = unsafe {
            uncompress(out.as_mut_ptr(), &mut out_len, data.as_ptr(), data.len() as c_ulong)
        };
        match r {
            0 => { out.truncate(out_len as usize); return Ok(out); }
            -5 => { // BUF_ERROR: need more space
                if cap >= max_out { return Err(format!("decompressed output exceeds cap {max_out}")); }
                cap = (cap * 2).min(max_out);
            }
            e => return Err(format!("zlib decompress failed: {e}")),
        }
    }
}

pub fn version() -> String {
    unsafe {
        let p = zlibVersion();
        if p.is_null() { return "unknown".into(); }
        std::ffi::CStr::from_ptr(p).to_string_lossy().into_owned()
    }
}

#[allow(dead_code)]
fn _unused(_: c_ulonglong) {}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn roundtrip() {
        let data: Vec<u8> = (0..10000u32).map(|i| (i % 251) as u8).collect();
        let c = compress(&data, 6).unwrap();
        let d = decompress(&c, 1 << 24).unwrap();
        assert_eq!(d, data);
        assert!(c.len() < data.len());
    }
    #[test]
    fn bad_input() {
        assert!(decompress(b"not zlib at all", 1 << 20).is_err());
    }
}
