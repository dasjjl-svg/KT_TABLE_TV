use crate::crypto::{crc32_bytes, hex_decode, sha1_boot_id, sha256_bytes, sha256_file};
use crate::stock::{STOCK_BL31_BYTES, STOCK_BL31_SHA256};
use flate2::read::GzDecoder;
use flate2::Compression;
use flate2::GzBuilder;
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::io::{Read, Write};
use std::path::Path;

pub const PATCHED_BL31_UNLOCK_NS_SHA256: &str =
    "e79d10489acdf4beb0d5854dbd81642eb96c5e9fcc71156480be077985df9f65";
pub const FIP_TOC_NAME: u32 = 0xAA640001;
pub const FIP_TOC_SERIAL: u32 = 0x12345678;

pub const UIMAGE_LOAD_ADDR: u32 = 0x04000000;
pub const KERNEL_STAGE_ADDR: u32 = 0x07000000;
pub const RAMDISK_LOAD_ADDR: u32 = 0x09800000;
pub const SECOND_LOAD_ADDR: u32 = 0x09700000;
pub const TAGS_LOAD_ADDR: u32 = 0x00010100;
pub const ANDROID_PAGE_SIZE: usize = 16384;
pub const MAX_BOOT_BYTES: usize = 32 * 1024 * 1024;
pub const BOOTCONFIG_MAGIC: &[u8; 12] = b"#BOOTCONFIG\n";

#[derive(Debug, Clone)]
pub struct CpioEntry {
    pub name: String,
    pub fields: [u32; 13],
    pub body: Vec<u8>,
}

#[derive(Debug, Clone)]
#[allow(dead_code)]
pub struct BootLayout {
    pub dtb_offset: usize,
    pub initrd_start: u32,
    pub initrd_end: u32,
    pub ramdisk_offset: usize,
    pub ramdisk_bytes: usize,
}

pub fn align_up(n: usize, align: usize) -> usize {
    (n + align - 1) & !(align - 1)
}

fn read_u32_le(buf: &[u8], off: usize) -> u32 {
    u32::from_le_bytes([buf[off], buf[off + 1], buf[off + 2], buf[off + 3]])
}

fn read_u32_be(buf: &[u8], off: usize) -> u32 {
    u32::from_be_bytes([buf[off], buf[off + 1], buf[off + 2], buf[off + 3]])
}

fn read_u64_le(buf: &[u8], off: usize) -> u64 {
    let mut a = [0u8; 8];
    a.copy_from_slice(&buf[off..off + 8]);
    u64::from_le_bytes(a)
}

pub fn patch_bl31_unlock_ns_peripherals(bl31_bytes: &[u8]) -> Result<Vec<u8>, String> {
    if bl31_bytes.len() != STOCK_BL31_BYTES || sha256_bytes(bl31_bytes) != STOCK_BL31_SHA256 {
        return Err("BL31 입력이 CT1105-SB 순정 BL31 해시/크기와 일치하지 않습니다.".into());
    }
    let mut buf = bl31_bytes.to_vec();
    if read_u32_le(&buf, 0x0A2C) != 0x17FFFE4E {
        return Err("BL31+0x0a2c 분기 명령이 예상과 다릅니다.".into());
    }
    for off in (0x8FC0..0x8FD8).step_by(4) {
        if read_u32_le(&buf, off) != 0xD503201F {
            return Err(format!("BL31+{:#x} 패딩 NOP 검증 실패", off));
        }
    }
    buf[0x0A2C..0x0A30].copy_from_slice(&0x14002165u32.to_le_bytes());
    let trampoline: [u32; 6] = [
        0xD2800200,
        0xF2BF1500,
        0x12A000C1,
        0xB9000001,
        0xD5033F9F,
        0x17FFDCE4,
    ];
    for (idx, word) in trampoline.iter().enumerate() {
        let off = 0x8FC0 + idx * 4;
        buf[off..off + 4].copy_from_slice(&word.to_le_bytes());
    }
    if sha256_bytes(&buf) != PATCHED_BL31_UNLOCK_NS_SHA256 {
        return Err("BL31 NS 주변장치 언락 패치 결과 해시 검증 실패".into());
    }
    Ok(buf)
}

pub fn read_cpio(raw: &[u8]) -> Result<Vec<CpioEntry>, String> {
    let mut entries = Vec::new();
    let mut pos = 0usize;
    let mut names = BTreeSet::new();
    loop {
        if pos + 110 > raw.len() || &raw[pos..pos + 6] != b"070701" {
            return Err("유효하지 않은 SVR4 newc CPIO 헤더".into());
        }
        let mut fields = [0u32; 13];
        for i in 0..13 {
            let s = std::str::from_utf8(&raw[pos + 6 + i * 8..pos + 14 + i * 8])
                .map_err(|_| "CPIO 헤더 인코딩 오류")?;
            fields[i] = u32::from_str_radix(s, 16).map_err(|_| "CPIO 헤더 hex 오류")?;
        }
        let namesize = fields[11] as usize;
        if namesize == 0 {
            return Err("비어 있는 CPIO 파일명".into());
        }
        let name_end = pos + 110 + namesize;
        if name_end > raw.len() || raw[name_end - 1] != 0 {
            return Err("잘린 CPIO 파일명".into());
        }
        let name = std::str::from_utf8(&raw[pos + 110..name_end - 1])
            .map_err(|_| "CPIO 파일명 UTF-8 오류")?
            .to_string();
        if !names.insert(name.clone()) {
            return Err(format!("중복된 CPIO 엔트리: {}", name));
        }
        if name.contains('\0') || name.split('/').any(|p| p.is_empty() || p == "." || p == "..") {
            return Err(format!("안전하지 않은 CPIO 경로: {}", name));
        }
        pos = align_up(name_end, 4);
        let filesize = fields[6] as usize;
        if pos + filesize > raw.len() {
            return Err("잘린 CPIO 데이터".into());
        }
        let body = raw[pos..pos + filesize].to_vec();
        pos = align_up(pos + filesize, 4);
        let is_trailer = name == "TRAILER!!!";
        entries.push(CpioEntry { name, fields, body });
        if is_trailer {
            if filesize != 0 {
                return Err("비어 있지 않은 CPIO 트레일러".into());
            }
            if raw[pos..].iter().any(|&b| b != 0) {
                return Err("예기치 않은 CPIO 후행 데이터".into());
            }
            return Ok(entries);
        }
    }
}

pub fn write_cpio(entries: &[CpioEntry]) -> Vec<u8> {
    let mut out = Vec::new();
    for entry in entries {
        let mut fields = entry.fields;
        let mut encoded = entry.name.as_bytes().to_vec();
        encoded.push(0);
        fields[6] = entry.body.len() as u32;
        fields[11] = encoded.len() as u32;
        out.extend_from_slice(b"070701");
        for f in &fields {
            out.extend_from_slice(format!("{:08x}", f).as_bytes());
        }
        out.extend_from_slice(&encoded);
        let pad1 = align_up(out.len(), 4) - out.len();
        out.resize(out.len() + pad1, 0);
        out.extend_from_slice(&entry.body);
        let pad2 = align_up(out.len(), 4) - out.len();
        out.resize(out.len() + pad2, 0);
    }
    out
}

pub fn split_ramdisk(rd: &[u8]) -> Result<(Vec<CpioEntry>, Vec<u8>), String> {
    if rd.len() <= 20 || !rd.ends_with(BOOTCONFIG_MAGIC) {
        return Err("ramdisk에 #BOOTCONFIG 트레일러가 없습니다.".into());
    }
    let meta_off = rd.len() - 20;
    let n = read_u32_le(rd, meta_off) as usize;
    let checksum = read_u32_le(rd, meta_off + 4);
    if n == 0 || n > meta_off {
        return Err("잘못된 bootconfig 길이".into());
    }
    let config = rd[meta_off - n..meta_off].to_vec();
    let calc_sum: u32 = config.iter().fold(0u32, |acc, &b| acc.wrapping_add(b as u32));
    if calc_sum != checksum {
        return Err("bootconfig 체크섬 불일치".into());
    }
    let stream = &rd[..meta_off - n];
    // Trim trailing zero alignment padding after gzip stream safely via GzDecoder
    let mut gz = GzDecoder::new(stream);
    let mut archive = Vec::new();
    gz.read_to_end(&mut archive)
        .map_err(|e| format!("ramdisk GZIP 압축 해제 실패: {}", e))?;
    let entries = read_cpio(&archive)?;
    Ok((entries, config))
}

pub fn inject_into_ramdisk(
    base_ramdisk_bytes: &[u8],
    extra_files: &BTreeMap<String, (u32, Vec<u8>)>,
) -> Result<Vec<u8>, String> {
    let (entries, config) = split_ramdisk(base_ramdisk_bytes)?;
    let trailer = &base_ramdisk_bytes[base_ramdisk_bytes.len() - (20 + config.len())..];

    let template_fields = [0, 0o100644, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0];
    let dir_template = [0, 0o040755, 0, 0, 2, 0, 0, 0, 0, 0, 0, 0, 0];

    let mut existing_names: BTreeSet<String> = entries.iter().map(|e| e.name.clone()).collect();
    let mut out_entries: Vec<CpioEntry> = Vec::new();

    for e in entries {
        if e.name == "TRAILER!!!" {
            continue;
        }
        if let Some((fmode, fbody)) = extra_files.get(&e.name) {
            let mut nf = e.fields;
            nf[1] = 0o100000 | fmode;
            nf[6] = fbody.len() as u32;
            out_entries.push(CpioEntry {
                name: e.name,
                fields: nf,
                body: fbody.clone(),
            });
        } else {
            out_entries.push(e);
        }
    }

    for (rel_path, (fmode, fbody)) in extra_files {
        if existing_names.contains(rel_path) {
            continue;
        }
        let parts: Vec<&str> = rel_path.split('/').collect();
        if parts.len() > 1 {
            let mut cur = String::new();
            for seg in &parts[..parts.len() - 1] {
                if !cur.is_empty() {
                    cur.push('/');
                }
                cur.push_str(seg);
                if existing_names.insert(cur.clone()) {
                    out_entries.push(CpioEntry {
                        name: cur.clone(),
                        fields: dir_template,
                        body: Vec::new(),
                    });
                }
            }
        }
        existing_names.insert(rel_path.clone());
        let mut rf = template_fields;
        rf[1] = 0o100000 | *fmode;
        rf[6] = fbody.len() as u32;
        out_entries.push(CpioEntry {
            name: rel_path.clone(),
            fields: rf,
            body: fbody.clone(),
        });
    }

    for (idx, ent) in out_entries.iter_mut().enumerate() {
        ent.fields[0] = (idx + 1) as u32;
    }
    out_entries.push(CpioEntry {
        name: "TRAILER!!!".to_string(),
        fields: [0u32; 13],
        body: Vec::new(),
    });

    let raw_cpio = write_cpio(&out_entries);
    let mut gz_out = Vec::new();
    {
        let mut enc = GzBuilder::new()
            .mtime(0)
            .write(&mut gz_out, Compression::best());
        enc.write_all(&raw_cpio).map_err(|e| e.to_string())?;
        enc.finish().map_err(|e| e.to_string())?;
    }
    let aligned = align_up(gz_out.len(), 4);
    gz_out.resize(aligned, 0);
    gz_out.extend_from_slice(trailer);
    Ok(gz_out)
}

pub fn build_arm64_uimage_with_dtb(image_bytes: &[u8], dtb_bytes: &[u8]) -> Result<Vec<u8>, String> {
    if image_bytes.len() < 64 || &image_bytes[56..60] != b"ARM\x64" {
        return Err("커널이 ARM64 Image 형식이 아닙니다 (ARM64 매직 누락).".into());
    }
    let text_offset = read_u64_le(image_bytes, 8);
    let image_size = read_u64_le(image_bytes, 16);
    if text_offset != 0 {
        return Err(format!("예기치 않은 ARM64 text_offset={:#x}", text_offset));
    }
    if (UIMAGE_LOAD_ADDR as u64) + image_size > (KERNEL_STAGE_ADDR as u64) {
        return Err("ARM64 Image+BSS가 FIP 스테이징 메모리 영역과 겹칩니다.".into());
    }
    if dtb_bytes.len() < 40 || &dtb_bytes[..4] != b"\xd0\x0d\xfe\xed" {
        return Err("DTB 파일에 FDT 매직 헤더가 없습니다.".into());
    }
    if dtb_bytes.len() > 0x20000 {
        return Err("DTB 크기가 Fastboot 128 KiB 제한을 초과합니다.".into());
    }

    let dcrc = crc32_bytes(image_bytes);
    let mut name = [0u8; 32];
    let label = b"Linux-6.12-ct1105-sb-arm64";
    name[..label.len()].copy_from_slice(label);

    let mut hdr = [0u8; 64];
    hdr[0..4].copy_from_slice(&0x27051956u32.to_be_bytes());
    hdr[4..8].copy_from_slice(&0u32.to_be_bytes());
    hdr[8..12].copy_from_slice(&0u32.to_be_bytes());
    hdr[12..16].copy_from_slice(&(image_bytes.len() as u32).to_be_bytes());
    hdr[16..20].copy_from_slice(&UIMAGE_LOAD_ADDR.to_be_bytes());
    hdr[20..24].copy_from_slice(&UIMAGE_LOAD_ADDR.to_be_bytes());
    hdr[24..28].copy_from_slice(&dcrc.to_be_bytes());
    hdr[28] = 5;  // IH_OS_LINUX
    hdr[29] = 22; // IH_ARCH_ARM64
    hdr[30] = 2;  // IH_TYPE_KERNEL
    hdr[31] = 0;  // IH_COMP_NONE
    hdr[32..64].copy_from_slice(&name);

    let hcrc = crc32_bytes(&hdr);
    hdr[4..8].copy_from_slice(&hcrc.to_be_bytes());

    let mut out = Vec::with_capacity(64 + image_bytes.len() + dtb_bytes.len());
    out.extend_from_slice(&hdr);
    out.extend_from_slice(image_bytes);
    out.extend_from_slice(dtb_bytes);
    Ok(out)
}

pub fn build_fip(bl31_bytes: &[u8], bl33_bytes: &[u8]) -> Result<Vec<u8>, String> {
    if bl31_bytes.len() != STOCK_BL31_BYTES || sha256_bytes(bl31_bytes) != PATCHED_BL31_UNLOCK_NS_SHA256 {
        return Err("FIP 조립용 BL31 해시가 NS 언락 패치본과 일치하지 않습니다.".into());
    }
    let uuid_bl31 = hex_decode("47d4086d4cfe98469b952950cbbd5a00")?;
    let uuid_bl33 = hex_decode("d6d0eea7fcead54b97829934f234b6e4")?;
    let uuid_null = [0u8; 16];

    let bl31_off = 136u64;
    let bl33_off = bl31_off + (bl31_bytes.len() as u64);
    let end_off = bl33_off + (bl33_bytes.len() as u64);

    let mut out = Vec::with_capacity(end_off as usize);
    out.extend_from_slice(&FIP_TOC_NAME.to_le_bytes());
    out.extend_from_slice(&FIP_TOC_SERIAL.to_le_bytes());
    out.extend_from_slice(&0u64.to_le_bytes());

    // Entry 1: BL31
    out.extend_from_slice(&uuid_bl31);
    out.extend_from_slice(&bl31_off.to_le_bytes());
    out.extend_from_slice(&(bl31_bytes.len() as u64).to_le_bytes());
    out.extend_from_slice(&0u64.to_le_bytes());
    // Entry 2: BL33
    out.extend_from_slice(&uuid_bl33);
    out.extend_from_slice(&bl33_off.to_le_bytes());
    out.extend_from_slice(&(bl33_bytes.len() as u64).to_le_bytes());
    out.extend_from_slice(&0u64.to_le_bytes());
    // Entry 3: NULL terminator
    out.extend_from_slice(&uuid_null);
    out.extend_from_slice(&end_off.to_le_bytes());
    out.extend_from_slice(&0u64.to_le_bytes());
    out.extend_from_slice(&0u64.to_le_bytes());

    out.extend_from_slice(bl31_bytes);
    out.extend_from_slice(bl33_bytes);
    Ok(out)
}

pub fn build_android_boot_img(kernel_fip: &[u8], ramdisk_bytes: &[u8]) -> Result<Vec<u8>, String> {
    let digest_padded = sha1_boot_id(kernel_fip, ramdisk_bytes);
    let mut name_field = [0u8; 16];
    let nm = b"ct1105-a16";
    name_field[..nm.len()].copy_from_slice(nm);

    let mut page0 = vec![0u8; ANDROID_PAGE_SIZE];
    page0[0..8].copy_from_slice(b"ANDROID!");
    page0[8..12].copy_from_slice(&(kernel_fip.len() as u32).to_le_bytes());
    page0[12..16].copy_from_slice(&KERNEL_STAGE_ADDR.to_le_bytes());
    page0[16..20].copy_from_slice(&(ramdisk_bytes.len() as u32).to_le_bytes());
    page0[20..24].copy_from_slice(&RAMDISK_LOAD_ADDR.to_le_bytes());
    page0[24..28].copy_from_slice(&0u32.to_le_bytes());
    page0[28..32].copy_from_slice(&SECOND_LOAD_ADDR.to_le_bytes());
    page0[32..36].copy_from_slice(&TAGS_LOAD_ADDR.to_le_bytes());
    page0[36..40].copy_from_slice(&(ANDROID_PAGE_SIZE as u32).to_le_bytes());
    page0[40..44].copy_from_slice(&0u32.to_le_bytes());
    page0[44..48].copy_from_slice(&0u32.to_le_bytes());
    page0[48..64].copy_from_slice(&name_field);
    // cmdline [64..576] = 0 (bootconfig supplies kernel args)
    page0[576..608].copy_from_slice(&digest_padded);

    let k_padded_len = align_up(kernel_fip.len(), ANDROID_PAGE_SIZE);
    let r_padded_len = align_up(ramdisk_bytes.len(), ANDROID_PAGE_SIZE);
    let total_len = ANDROID_PAGE_SIZE + k_padded_len + r_padded_len;
    if total_len > MAX_BOOT_BYTES {
        return Err("생성된 boot.img가 USB SelfBoot 32 MiB 상한을 초과합니다.".into());
    }

    let mut out = Vec::with_capacity(total_len);
    out.extend_from_slice(&page0);
    out.extend_from_slice(kernel_fip);
    out.resize(ANDROID_PAGE_SIZE + k_padded_len, 0);
    out.extend_from_slice(ramdisk_bytes);
    out.resize(total_len, 0);

    // Self-verify layout immediately
    let _ = parse_boot_layout(&out)?;
    Ok(out)
}

pub fn parse_boot_layout(data: &[u8]) -> Result<BootLayout, String> {
    if data.len() <= 0x10000 || data.len() > MAX_BOOT_BYTES || &data[..8] != b"ANDROID!" {
        return Err("유효하지 않거나 크기가 초과된 Android boot.img 입니다.".into());
    }
    let k_size = read_u32_le(data, 8) as usize;
    let r_size = read_u32_le(data, 16) as usize;
    let r_addr = read_u32_le(data, 20);
    let second = read_u32_le(data, 24);
    let page = read_u32_le(data, 36) as usize;
    let version = read_u32_le(data, 40);
    if page != ANDROID_PAGE_SIZE || version != 0 || second != 0 || r_size == 0 || r_addr != RAMDISK_LOAD_ADDR {
        return Err("지원하지 않는 boot.img 헤더 레이아웃입니다.".into());
    }
    let r_offset = page + align_up(k_size, page);
    if r_offset + r_size > data.len() || (r_addr as usize) + r_size >= 0x0FFF0000 {
        return Err("ramdisk 범위가 이미지 또는 예약 RAM 경계를 벗어납니다.".into());
    }
    if read_u32_le(data, page) != FIP_TOC_NAME {
        return Err("FIP ToC 매직 누락".into());
    }
    let bl33_uuid = hex_decode("d6d0eea7fcead54b97829934f234b6e4")?;
    let mut bl33_found = None;
    for i in 0..3 {
        let eoff = page + 16 + i * 40;
        if &data[eoff..eoff + 16] == bl33_uuid.as_slice() {
            if bl33_found.is_some() {
                return Err("FIP 내 중복된 BL33 엔트리".into());
            }
            let off = read_u64_le(data, eoff + 16) as usize;
            let sz = read_u64_le(data, eoff + 24) as usize;
            bl33_found = Some((off, sz));
        }
    }
    let (offset, size) = bl33_found.ok_or_else(|| "FIP 내 BL33 엔트리가 없습니다.".to_string())?;
    if offset < 136 || size < 104 || offset + size > k_size {
        return Err("BL33 범위가 커널 FIP를 벗어납니다.".into());
    }
    let uoff = page + offset;
    let magic = read_u32_be(data, uoff);
    let image_size = read_u32_be(data, uoff + 12) as usize;
    let load = read_u32_be(data, uoff + 16);
    let entry = read_u32_be(data, uoff + 20);
    let arch = data[uoff + 29];
    let comp = data[uoff + 31];
    if magic != 0x27051956 || arch != 22 || comp != 0 || load != UIMAGE_LOAD_ADDR || entry != load {
        return Err("0x04000000 비압축 ARM64 uImage 헤더 검증 실패".into());
    }
    let dtb_offset = uoff + 64 + image_size;
    if dtb_offset + 40 > page + offset + size {
        return Err("내장 DTB가 BL33 범위를 벗어납니다.".into());
    }
    let dtb_magic = read_u32_be(data, dtb_offset);
    let dtb_size = read_u32_be(data, dtb_offset + 4) as usize;
    if dtb_magic != 0xD00DFEED || !(40..=0x5000).contains(&dtb_size) {
        return Err("내장 DTB 헤더/크기 검증 실패".into());
    }
    if dtb_offset + dtb_size > page + offset + size || dtb_offset + 0x5000 > r_offset {
        return Err("DTB 확장 여유 공간이 ramdisk와 겹칩니다.".into());
    }
    Ok(BootLayout {
        dtb_offset,
        initrd_start: r_addr,
        initrd_end: r_addr + (r_size as u32),
        ramdisk_offset: r_offset,
        ramdisk_bytes: r_size,
    })
}

pub fn make_launch_manifest(fastboot_path: &Path, boot_name: &str, boot_bytes: &[u8]) -> Result<Value, String> {
    let layout = parse_boot_layout(boot_bytes)?;
    let fb_meta = std::fs::metadata(fastboot_path).map_err(|e| e.to_string())?;
    let fb_sha = sha256_file(fastboot_path).map_err(|e| e.to_string())?;
    let crc = crc32_bytes(boot_bytes);
    Ok(json!({
        "schema": 1,
        "fastboot": {
            "path": "p1-fat32-root/fastboot.bin",
            "bytes": fb_meta.len(),
            "sha256": fb_sha,
        },
        "boot_image": {
            "path": format!("p1-fat32-root/{}", boot_name),
            "usb_name": boot_name,
            "bytes": boot_bytes.len(),
            "sha256": sha256_bytes(boot_bytes),
            "usb_crc32": format!("{:08x}", crc),
            "dtb_offset": layout.dtb_offset,
            "initrd_start": layout.initrd_start,
            "initrd_end": layout.initrd_end,
        }
    }))
}

#[cfg(test)]
pub fn build_cpio_test_fixture() -> Vec<CpioEntry> {
    vec![
        CpioEntry {
            name: "hello.txt".to_string(),
            fields: [1, 0o100644, 0, 0, 1, 0, 5, 0, 0, 0, 0, 0, 0],
            body: b"world".to_vec(),
        },
        CpioEntry {
            name: "TRAILER!!!".to_string(),
            fields: [0; 13],
            body: Vec::new(),
        },
    ]
}

