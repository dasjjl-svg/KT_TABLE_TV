use sha1::Sha1;
use sha2::{Digest, Sha256};
use std::fs::File;
use std::io::{self, Read};
use std::path::Path;

pub fn hex_encode(bytes: &[u8]) -> String {
    let mut out = String::with_capacity(bytes.len() * 2);
    for b in bytes {
        use std::fmt::Write;
        let _ = write!(&mut out, "{:02x}", b);
    }
    out
}

pub fn hex_decode(s: &str) -> Result<Vec<u8>, String> {
    let clean = s.trim();
    if clean.len() % 2 != 0 {
        return Err("Odd-length hex string".to_string());
    }
    let mut out = Vec::with_capacity(clean.len() / 2);
    for i in (0..clean.len()).step_by(2) {
        let byte = u8::from_str_radix(&clean[i..i + 2], 16)
            .map_err(|_| format!("Invalid hex byte at {}", i))?;
        out.push(byte);
    }
    Ok(out)
}

pub fn sha256_bytes(data: &[u8]) -> String {
    let mut h = Sha256::new();
    h.update(data);
    hex_encode(&h.finalize())
}

pub fn sha256_file(path: &Path) -> io::Result<String> {
    let mut f = File::open(path)?;
    let mut h = Sha256::new();
    let mut buf = vec![0u8; 4 << 20];
    loop {
        let n = f.read(&mut buf)?;
        if n == 0 {
            break;
        }
        h.update(&buf[..n]);
    }
    Ok(hex_encode(&h.finalize()))
}

pub fn sha1_boot_id(kernel_fip: &[u8], ramdisk: &[u8]) -> [u8; 32] {
    let mut h = Sha1::new();
    h.update(kernel_fip);
    h.update((kernel_fip.len() as u32).to_le_bytes());
    h.update(ramdisk);
    h.update((ramdisk.len() as u32).to_le_bytes());
    h.update(0u32.to_le_bytes());
    let digest = h.finalize();
    let mut out = [0u8; 32];
    out[..20].copy_from_slice(&digest);
    out
}

pub fn crc32_bytes(data: &[u8]) -> u32 {
    crc32fast::hash(data)
}

/// HiSilicon BootROM / XMODEM CRC-16-CCITT (poly 0x1021, init 0x0000), matching Python `binascii.crc_hqx(data, 0)`.
pub fn crc16_hisi(data: &[u8]) -> u16 {
    let mut crc: u16 = 0;
    for &b in data {
        crc ^= (b as u16) << 8;
        for _ in 0..8 {
            if (crc & 0x8000) != 0 {
                crc = (crc << 1) ^ 0x1021;
            } else {
                crc <<= 1;
            }
        }
    }
    crc
}

pub fn parse_sha256_text(text: &str) -> Result<String, String> {
    for token in text.split(|c: char| !c.is_ascii_hexdigit()) {
        if token.len() == 64 {
            return Ok(token.to_ascii_lowercase());
        }
    }
    Err("SHA-256 텍스트에서 64자리 해시를 찾지 못했습니다.".to_string())
}
