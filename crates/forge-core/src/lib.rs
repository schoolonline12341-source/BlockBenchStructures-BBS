//! forge-core: Bedrock Forge Rust core.
//!
//! - little-endian NBT codec (`nbt`), lossless and panic-free on bad input
//! - `.mcstructure` v1/v2 reader/writer incl. v2 partial zlib (`mcstructure`)
//! - ZYX voxel grid with typed palette states and semantic transforms (`grid`)
//! - JSON-lines subprocess bridge used by the Python CLI (`bin/forge_core.rs`)
//!
//! Std-only by design: crates.io is unreachable in the offline build environment,
//! so zlib is linked from the system libz via FFI (`zlib`).

pub mod grid;
pub mod json;
pub mod mcstructure;
pub mod nbt;
pub mod zlib;

pub const VERSION: &str = env!("CARGO_PKG_VERSION");
