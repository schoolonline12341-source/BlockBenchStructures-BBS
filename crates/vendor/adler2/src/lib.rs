//! Minimal adler2-compatible shim: only the API surface miniz_oxide uses.
//! Adler-32 as defined in RFC 1950 (MOD 65521, a=1, b=0 init).

pub struct Adler32 {
    a: u32,
    b: u32,
}

impl Adler32 {
    pub fn new() -> Self {
        Self { a: 1, b: 0 }
    }
    pub fn from_checksum(checksum: u32) -> Self {
        Self {
            a: checksum & 0xFFFF,
            b: checksum >> 16,
        }
    }
    pub fn write_slice(&mut self, data: &[u8]) {
        // process in chunks to avoid overflow (5552 is the classic NMAX)
        for chunk in data.chunks(5552) {
            for &byte in chunk {
                self.a += byte as u32;
                self.b += self.a;
            }
            self.a %= 65521;
            self.b %= 65521;
        }
    }
    pub fn checksum(&self) -> u32 {
        (self.b << 16) | self.a
    }
}

impl Default for Adler32 {
    fn default() -> Self {
        Self::new()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn known_vectors() {
        let mut h = Adler32::new();
        h.write_slice(b"Wikipedia");
        assert_eq!(h.checksum(), 0x11E60398);
        let mut h = Adler32::new();
        h.write_slice(b"");
        assert_eq!(h.checksum(), 1);
    }
}
