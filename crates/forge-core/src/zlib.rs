//! zlib compress/decompress.
//!
//! Portability (closeout C1): on Linux/macOS we link the **system zlib**
//! (`#[link(name = "z")]` resolves to `libz.so.1` / `libz.dylib`), which keeps
//! output byte-identical with Python's `zlib` (both use libz). On Windows —
//! where no system zlib exists on GitHub runners — we use the vendored
//! pure-Rust `miniz_oxide` (path dependency, target-gated, no crates.io, no
//! extra linker). No `linker=zigcc` or any custom linker config is committed.

#[cfg(not(target_os = "windows"))]
mod imp {
    use std::os::raw::{c_int, c_ulong};

    // Linux runners/sandboxes may only ship libz.so.1 (no libz.so dev
    // symlink); macOS resolves -lz to the system libz.dylib.
    #[cfg_attr(target_os = "linux", link(name = ":libz.so.1"))]
    #[cfg_attr(not(target_os = "linux"), link(name = "z"))]
    extern "C" {
        fn compressBound(source_len: c_ulong) -> c_ulong;
        fn compress2(
            dest: *mut u8,
            dest_len: *mut c_ulong,
            source: *const u8,
            source_len: c_ulong,
            level: c_int,
        ) -> c_int;
        fn uncompress(
            dest: *mut u8,
            dest_len: *mut c_ulong,
            source: *const u8,
            source_len: c_ulong,
        ) -> c_int;
        fn zlibVersion() -> *const std::os::raw::c_char;
    }

    pub fn compress(data: &[u8], level: i32) -> Result<Vec<u8>, String> {
        let bound = unsafe { compressBound(data.len() as c_ulong) };
        let mut out = vec![0u8; bound as usize];
        let mut out_len = bound;
        let r = unsafe {
            compress2(
                out.as_mut_ptr(),
                &mut out_len,
                data.as_ptr(),
                data.len() as c_ulong,
                level as c_int,
            )
        };
        if r != 0 {
            return Err(format!("zlib compress failed: {r}"));
        }
        out.truncate(out_len as usize);
        Ok(out)
    }

    pub fn decompress(data: &[u8], max_out: usize) -> Result<Vec<u8>, String> {
        let mut cap = data
            .len()
            .saturating_mul(4)
            .max(1024)
            .min(max_out.max(1024));
        loop {
            let mut out = vec![0u8; cap];
            let mut out_len = cap as c_ulong;
            let r = unsafe {
                uncompress(
                    out.as_mut_ptr(),
                    &mut out_len,
                    data.as_ptr(),
                    data.len() as c_ulong,
                )
            };
            match r {
                0 => {
                    out.truncate(out_len as usize);
                    return Ok(out);
                }
                -5 => {
                    // BUF_ERROR: need more space
                    if cap >= max_out {
                        return Err(format!("decompressed output exceeds cap {max_out}"));
                    }
                    cap = (cap * 2).min(max_out);
                }
                e => return Err(format!("zlib decompress failed: {e}")),
            }
        }
    }

    pub fn version() -> String {
        unsafe {
            let p = zlibVersion();
            if p.is_null() {
                return "unknown".into();
            }
            std::ffi::CStr::from_ptr(p).to_string_lossy().into_owned()
        }
    }
}

#[cfg(target_os = "windows")]
mod imp {
    pub fn compress(data: &[u8], level: i32) -> Result<Vec<u8>, String> {
        let lvl = u8::try_from(level.clamp(0, 9)).map_err(|e| e.to_string())?;
        Ok(miniz_oxide::deflate::compress_to_vec_zlib(data, lvl))
    }

    pub fn decompress(data: &[u8], max_out: usize) -> Result<Vec<u8>, String> {
        // bounded variant: never allocates beyond the caller's cap
        miniz_oxide::inflate::decompress_to_vec_zlib_with_limit(data, max_out)
            .map_err(|e| format!("zlib decompress failed: {e:?}"))
    }

    pub fn version() -> String {
        concat!("miniz_oxide ", env!("CARGO_PKG_VERSION")).to_string()
    }
}

pub use imp::{compress, decompress, version};

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn roundtrip() {
        let data: Vec<u8> = (0..100_000u32).map(|i| (i % 251) as u8).collect();
        let c = compress(&data, 6).unwrap();
        assert!(c.len() < data.len());
        let d = decompress(&c, data.len() * 4).unwrap();
        assert_eq!(d, data);
    }

    #[test]
    fn roundtrip_empty_and_tiny() {
        for data in [&b""[..], b"a", b"hello world"] {
            let c = compress(data, 9).unwrap();
            let d = decompress(&c, 1 << 20).unwrap();
            assert_eq!(d, data);
        }
    }

    #[test]
    fn decompress_rejects_garbage() {
        assert!(decompress(b"not zlib at all", 1 << 20).is_err());
    }

    #[test]
    fn decompress_cap_enforced() {
        let data = vec![7u8; 4096];
        let c = compress(&data, 6).unwrap();
        assert!(decompress(&c, 100).is_err());
    }

    #[test]
    fn version_nonempty() {
        assert!(!version().is_empty());
    }
}
