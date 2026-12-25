use crate::crypto::{hex_decode, sha256_bytes};
use serde_json::json;
use std::collections::BTreeMap;
use std::fs::{self, File};
use std::io::{Read, Seek, SeekFrom};
use std::path::{Path, PathBuf};

pub const ADVCA_MAGIC: &[u8] = b"Hisilicon_ADVCA_ImgHead_MagicNum";
pub const STOCK_BL31_BYTES: usize = 36904;
pub const STOCK_BL31_SHA256: &str =
    "6adfcb7f8d78263476646c9d2a6d26ba5a3da14f6b640d5f3b4beb1985ef97ab";
pub const STOCK_FASTBOOT_BYTES: usize = 300032;
pub const STOCK_FASTBOOT_SHA256: &str =
    "c4461947bdeebe3d81dfb0c0162e4d257397c93866518486bd178f8cd139cf26";
const FIP_TOC_NAME: u32 = 0xAA640001;
const QCA6174_BOARD_DATA_BYTES: usize = 8124;

#[derive(Debug, Clone)]
#[allow(dead_code)]
pub struct StockInputsSummary {
    pub fastboot_bytes: usize,
    pub fastboot_sha256: String,
    pub bl31_bytes: usize,
    pub bl31_sha256: String,
}

fn read_u16_le(buf: &[u8], off: usize) -> u16 {
    u16::from_le_bytes([buf[off], buf[off + 1]])
}

fn read_u32_le(buf: &[u8], off: usize) -> u32 {
    u32::from_le_bytes([buf[off], buf[off + 1], buf[off + 2], buf[off + 3]])
}

fn read_u64_le(buf: &[u8], off: usize) -> u64 {
    let mut a = [0u8; 8];
    a.copy_from_slice(&buf[off..off + 8]);
    u64::from_le_bytes(a)
}

pub fn is_valid_fastboot_header(region: &[u8]) -> bool {
    let head_lim = region.len().min(0x4000);
    if region[..head_lim]
        .windows(ADVCA_MAGIC.len())
        .any(|w| w == ADVCA_MAGIC)
    {
        return true;
    }
    if region.len() >= 0x3400
        && region[0x3000..0x3040]
            .windows(b"Hi3798CV200".len())
            .any(|w| w == b"Hi3798CV200")
    {
        return true;
    }
    false
}

pub fn verify_stock_inputs_dir(stock_dir: &Path) -> Result<StockInputsSummary, String> {
    let fb_p = stock_dir.join("fastboot.bin");
    let bl_p = stock_dir.join("bl31.bin");
    if !fb_p.is_file() || !bl_p.is_file() {
        return Err(format!(
            "필수 부트파일(fastboot.bin, bl31.bin)이 없습니다: {}",
            stock_dir.display()
        ));
    }
    let fb = fs::read(&fb_p).map_err(|e| e.to_string())?;
    let bl = fs::read(&bl_p).map_err(|e| e.to_string())?;
    if !is_valid_fastboot_header(&fb) {
        return Err("fastboot.bin에 순정 Hi3798CV200 BootROM / ADVCA 서명 헤더가 없습니다.".into());
    }
    if bl.len() != STOCK_BL31_BYTES {
        return Err(format!(
            "bl31.bin 크기가 예상(36,904 B)과 다릅니다: {} B",
            bl.len()
        ));
    }
    let bl_sha = sha256_bytes(&bl);
    Ok(StockInputsSummary {
        fastboot_bytes: fb.len(),
        fastboot_sha256: sha256_bytes(&fb),
        bl31_bytes: bl.len(),
        bl31_sha256: bl_sha,
    })
}

pub fn detect_spi_bootid(spi_bytes: &[u8]) -> u8 {
    for &env_off in &[0x100000usize, 0x200000usize] {
        if env_off + 0x20000 <= spi_bytes.len() {
            let win = &spi_bytes[env_off..env_off + 0x20000];
            for w in win.windows(9) {
                if &w[..7] == b"bootid=" && (w[7] == b'1' || w[7] == b'2') && w[8] == 0 {
                    return w[7] - b'0';
                }
            }
        }
    }
    2
}

pub fn extract_fastboot_from_spi(spi_bytes: &[u8]) -> Result<Vec<u8>, String> {
    let max_part = 0x100000usize;
    if spi_bytes.len() < max_part {
        return Err("SPI 덤프 크기가 1 MiB fastboot 영역보다 작습니다.".into());
    }
    let region = &spi_bytes[..max_part];
    if !is_valid_fastboot_header(region) {
        return Err("SPI fastboot 영역에서 Hi3798CV200 BootROM / ADVCA 헤더를 찾지 못했습니다.".into());
    }
    if region.len() >= 0x6400
        && region[0x3000..0x3040]
            .windows(b"Hi3798CV200".len())
            .any(|w| w == b"Hi3798CV200")
    {
        let aux_off = read_u32_le(region, 0x0214) as usize;
        let aux_len = read_u32_le(region, 0x0218) as usize;
        let boot_len = read_u32_le(region, 0x0408) as usize;
        let hdr_total = aux_off.saturating_add(aux_len).saturating_add(boot_len);
        if hdr_total > 0x6400
            && hdr_total <= max_part
            && region[hdr_total..].iter().all(|&b| b == 0x00 || b == 0xFF)
        {
            return Ok(region[..hdr_total].to_vec());
        }
    }
    let mut end = region.len();
    while end > 0 && (region[end - 1] == 0x00 || region[end - 1] == 0xFF) {
        end -= 1;
    }
    let aligned_end = (end + 511) & !511;
    if aligned_end == 0 || aligned_end > max_part {
        return Err("SPI 덤프 내 fastboot 이미지 길이가 올바르지 않습니다.".into());
    }
    Ok(region[..aligned_end].to_vec())
}

pub fn extract_bl31_from_kernel_partition(part_bytes: &[u8]) -> Result<(Vec<u8>, usize), String> {
    let search_lim = part_bytes.len().min(32768);
    let boot_off = part_bytes[..search_lim]
        .windows(8)
        .position(|w| w == b"ANDROID!")
        .ok_or_else(|| "커널 파티션 첫 32 KiB 내에 ANDROID! 헤더가 없습니다.".to_string())?;
    if boot_off + 40 > part_bytes.len() {
        return Err("커널 파티션 헤더가 잘려 있습니다.".into());
    }
    let page_size = read_u32_le(part_bytes, boot_off + 36) as usize;
    if !matches!(page_size, 2048 | 4096 | 8192 | 16384) {
        return Err(format!("지원하지 않는 boot.img 페이지 크기: {}", page_size));
    }
    let uuid_bl31 = hex_decode("47d4086d4cfe98469b952950cbbd5a00")?;
    for fip_off in [boot_off + page_size, 24576, 16384, 32768] {
        if fip_off + 136 <= part_bytes.len() && read_u32_le(part_bytes, fip_off) == FIP_TOC_NAME {
            let mut pos = fip_off + 16;
            for _ in 0..8 {
                if pos + 40 > part_bytes.len() {
                    break;
                }
                let uuid = &part_bytes[pos..pos + 16];
                let off = read_u64_le(part_bytes, pos + 16) as usize;
                let size = read_u64_le(part_bytes, pos + 24) as usize;
                if uuid.iter().all(|&b| b == 0) {
                    break;
                }
                if uuid == uuid_bl31.as_slice() {
                    if size == 0 || fip_off + off + size > part_bytes.len() {
                        return Err("BL31 엔트리가 파티션 범위를 벗어납니다.".into());
                    }
                    return Ok((
                        part_bytes[fip_off + off..fip_off + off + size].to_vec(),
                        fip_off + off,
                    ));
                }
                pos += 40;
            }
        }
    }
    Err("커널 파티션에서 ATF FIP ToC (UUID_BL31)를 찾지 못했습니다.".into())
}

/// Minimal pure-Rust read-only ext4 file reader (direct blocks & extent trees).
pub struct ReadOnlyExt4 {
    fp: File,
    block_size: u64,
    inodes_per_group: u32,
    inode_size: u64,
    desc_size: u64,
    gdt_offset: u64,
}

impl ReadOnlyExt4 {
    pub fn open(path: &Path) -> Result<Self, String> {
        let mut fp = File::open(path).map_err(|e| e.to_string())?;
        fp.seek(SeekFrom::Start(0x400)).map_err(|e| e.to_string())?;
        let mut sb = [0u8; 0x400];
        fp.read_exact(&mut sb).map_err(|e| e.to_string())?;
        if read_u16_le(&sb, 0x38) != 0xEF53 {
            return Err("유효한 raw ext4 이미지가 아닙니다.".into());
        }
        let log_blk = read_u32_le(&sb, 0x18);
        let block_size = 1024u64 << log_blk;
        let inodes_per_group = read_u32_le(&sb, 0x28);
        let inode_size = read_u16_le(&sb, 0x58) as u64;
        let incompat = read_u32_le(&sb, 0x60);
        let desc = if (incompat & 0x80) != 0 {
            let d = read_u16_le(&sb, 0xFE) as u64;
            if d == 0 { 32 } else { d }
        } else {
            32
        };
        let gdt_offset = if block_size > 1024 { block_size } else { 2048 };
        Ok(Self {
            fp,
            block_size,
            inodes_per_group,
            inode_size,
            desc_size: desc,
            gdt_offset,
        })
    }

    fn read_at(&mut self, offset: u64, len: usize) -> Result<Vec<u8>, String> {
        self.fp
            .seek(SeekFrom::Start(offset))
            .map_err(|e| e.to_string())?;
        let mut buf = vec![0u8; len];
        self.fp.read_exact(&mut buf).map_err(|e| e.to_string())?;
        Ok(buf)
    }

    fn read_inode_raw(&mut self, ino: u32) -> Result<Vec<u8>, String> {
        let grp = ((ino - 1) / self.inodes_per_group) as u64;
        let idx = ((ino - 1) % self.inodes_per_group) as u64;
        let gd = self.read_at(
            self.gdt_offset + grp * self.desc_size,
            self.desc_size as usize,
        )?;
        let it_lo = read_u32_le(&gd, 8) as u64;
        let it_hi = if self.desc_size >= 64 {
            read_u32_le(&gd, 40) as u64
        } else {
            0
        };
        let it_blk = (it_hi << 32) | it_lo;
        self.read_at(
            it_blk * self.block_size + idx * self.inode_size,
            self.inode_size as usize,
        )
    }

    fn walk_extents(&mut self, buf: &[u8], out: &mut Vec<u8>) -> Result<(), String> {
        let magic = read_u16_le(buf, 0);
        if magic != 0xF30A {
            return Err("손상된 ext4 extent 헤더".into());
        }
        let entries = read_u16_le(buf, 2) as usize;
        let depth = read_u16_le(buf, 6);
        let bs = self.block_size as usize;
        if depth == 0 {
            for i in 0..entries {
                let off = 12 + i * 12;
                let ee_blk = read_u32_le(buf, off) as usize;
                let ee_len = read_u16_le(buf, off + 4);
                let ee_hi = read_u16_le(buf, off + 6) as u64;
                let ee_lo = read_u32_le(buf, off + 8) as u64;
                let pblk = (ee_hi << 32) | ee_lo;
                let nblks = (ee_len & 0x7FFF) as usize;
                while out.len() < ee_blk * bs {
                    out.resize(out.len() + bs, 0);
                }
                if ee_len > 0x8000 {
                    out.resize(out.len() + nblks * bs, 0);
                } else {
                    let chunk = self.read_at(pblk * self.block_size, nblks * bs)?;
                    out.extend_from_slice(&chunk);
                }
            }
        } else {
            for i in 0..entries {
                let off = 12 + i * 12;
                let lo = read_u32_le(buf, off + 4) as u64;
                let hi = read_u16_le(buf, off + 8) as u64;
                let child = self.read_at(((hi << 32) | lo) * self.block_size, bs)?;
                self.walk_extents(&child, out)?;
            }
        }
        Ok(())
    }

    fn read_inode_bytes(&mut self, ino: u32) -> Result<(u16, Vec<u8>), String> {
        let raw = self.read_inode_raw(ino)?;
        let mode = read_u16_le(&raw, 0);
        let size_lo = read_u32_le(&raw, 4) as usize;
        let flags = read_u32_le(&raw, 0x20);
        let iblock = raw[0x28..0x64].to_vec();
        let mut out = Vec::new();
        if (flags & 0x80000) != 0 {
            self.walk_extents(&iblock, &mut out)?;
        } else {
            for i in 0..12 {
                let blk = read_u32_le(&iblock, i * 4) as u64;
                if blk != 0 {
                    let chunk = self.read_at(blk * self.block_size, self.block_size as usize)?;
                    out.extend_from_slice(&chunk);
                }
            }
        }
        if out.len() > size_lo {
            out.truncate(size_lo);
        }
        Ok((mode, out))
    }

    fn listdir(&mut self, ino: u32) -> Result<BTreeMap<String, u32>, String> {
        let (_, data) = self.read_inode_bytes(ino)?;
        let mut pos = 0usize;
        let mut entries = BTreeMap::new();
        while pos + 8 <= data.len() {
            let d_ino = read_u32_le(&data, pos);
            let rec_len = read_u16_le(&data, pos + 4) as usize;
            let name_len = data[pos + 6] as usize;
            if rec_len == 0 {
                break;
            }
            if d_ino != 0 && pos + 8 + name_len <= data.len() {
                let name = String::from_utf8_lossy(&data[pos + 8..pos + 8 + name_len]).into_owned();
                entries.insert(name, d_ino);
            }
            pos += rec_len;
        }
        Ok(entries)
    }

    pub fn read_file(&mut self, posix_path: &str) -> Result<Option<Vec<u8>>, String> {
        let mut ino = 2u32;
        for part in posix_path.split('/').filter(|s| !s.is_empty()) {
            let children = self.listdir(ino)?;
            match children.get(part) {
                Some(&next) => ino = next,
                None => return Ok(None),
            }
        }
        let (mode, data) = self.read_inode_bytes(ino)?;
        if (mode & 0xF000) != 0x8000 {
            return Err(format!("ext4 내 일반 파일이 아닙니다: {}", posix_path));
        }
        Ok(Some(data))
    }
}

fn copy_dir_all(src: &Path, dst: &Path) -> Result<(), String> {
    fs::create_dir_all(dst).map_err(|e| e.to_string())?;
    for entry in fs::read_dir(src).map_err(|e| e.to_string())? {
        let entry = entry.map_err(|e| e.to_string())?;
        let ty = entry.file_type().map_err(|e| e.to_string())?;
        let sp = entry.path();
        let dp = dst.join(entry.file_name());
        if ty.is_dir() {
            copy_dir_all(&sp, &dp)?;
        } else if ty.is_file() {
            fs::copy(&sp, &dp).map_err(|e| e.to_string())?;
        }
    }
    Ok(())
}

fn find_spi_dump(dir: &Path) -> Option<PathBuf> {
    let entries = fs::read_dir(dir).ok()?;
    let mut cands: Vec<PathBuf> = entries
        .filter_map(|e| e.ok().map(|x| x.path()))
        .filter(|p| {
            let n = p
                .file_name()
                .unwrap_or_default()
                .to_string_lossy()
                .to_ascii_lowercase();
            p.is_file() && n.contains("spi") && n.contains("4mib") && n.ends_with(".img")
        })
        .collect();
    cands.sort();
    cands.into_iter().next()
}

pub fn extract_from_stock_dump(src_dir: &Path, out_dir: &Path) -> Result<(), String> {
    fs::create_dir_all(out_dir).map_err(|e| e.to_string())?;
    let mut bootid = 2u8;
    if let Some(spi_p) = find_spi_dump(src_dir) {
        let spi_raw = fs::read(&spi_p).map_err(|e| e.to_string())?;
        bootid = detect_spi_bootid(&spi_raw);
        let fb = extract_fastboot_from_spi(&spi_raw)?;
        fs::write(out_dir.join("fastboot.bin"), &fb).map_err(|e| e.to_string())?;
        if spi_raw.len() >= 0x110000 {
            fs::write(out_dir.join("bootargs.bin"), &spi_raw[0x100000..0x110000])
                .map_err(|e| e.to_string())?;
        }
    }

    let images_sub = if src_dir.join("images").is_dir() {
        src_dir.join("images")
    } else {
        src_dir.to_path_buf()
    };
    let kernel_order: &[&str] = if bootid == 2 {
        &["reserved2.img", "mmcblk0p18.img", "kernel.img", "mmcblk0p15.img"]
    } else {
        &["kernel.img", "mmcblk0p15.img", "reserved2.img", "mmcblk0p18.img"]
    };
    let kernel_src = kernel_order
        .iter()
        .map(|n| images_sub.join(n))
        .find(|p| p.is_file())
        .ok_or_else(|| {
            "순정 커널 파티션(reserved2.img / mmcblk0p18.img / kernel.img)을 찾지 못했습니다.".to_string()
        })?;
    let kbytes = fs::read(&kernel_src).map_err(|e| e.to_string())?;
    let (bl31, bl31_off) = extract_bl31_from_kernel_partition(&kbytes)?;
    fs::write(out_dir.join("bl31.bin"), &bl31).map_err(|e| e.to_string())?;

    let sys_order: &[&str] = if bootid == 2 {
        &["reserved3.img", "mmcblk0p19.img", "system.img", "mmcblk0p16.img"]
    } else {
        &["system.img", "mmcblk0p16.img", "reserved3.img", "mmcblk0p19.img"]
    };
    if let Some(sys_src) = sys_order.iter().map(|n| images_sub.join(n)).find(|p| p.is_file()) {
        if let Ok(mut ext4) = ReadOnlyExt4::open(&sys_src) {
            if let (Ok(Some(rp)), Ok(Some(nv))) = (
                ext4.read_file("/lib/firmware/btfw32.tlv"),
                ext4.read_file("/lib/firmware/btnv32.bin"),
            ) {
                if rp.len() > 28 && rp[0] == 0x01 && nv.len() > 4 && nv[0] == 0x02 {
                    let qca_dir = out_dir.join("firmware/qca");
                    fs::create_dir_all(&qca_dir).map_err(|e| e.to_string())?;
                    fs::write(qca_dir.join("rampatch_usb_00000302.bin"), &rp)
                        .map_err(|e| e.to_string())?;
                    fs::write(qca_dir.join("nvm_usb_00000302.bin"), &nv)
                        .map_err(|e| e.to_string())?;
                }
            }
            if let Ok(Some(bd)) = ext4.read_file("/lib/firmware/fakeboar.bin") {
                if bd.len() == QCA6174_BOARD_DATA_BYTES {
                    let ath_dir = out_dir.join("firmware/ath10k/QCA6174/hw3.0");
                    fs::create_dir_all(&ath_dir).map_err(|e| e.to_string())?;
                    fs::write(ath_dir.join("board.bin"), &bd).map_err(|e| e.to_string())?;
                }
            }
        }
    }

    let manifest = json!({
        "schema": 2,
        "device_modified": false,
        "bootid_detected": bootid,
        "bl31_offset": bl31_off,
    });
    fs::write(
        out_dir.join("STOCK_INPUTS_MANIFEST.json"),
        serde_json::to_string_pretty(&manifest).unwrap_or_default() + "\n",
    )
    .map_err(|e| e.to_string())?;
    Ok(())
}

pub fn import_or_extract_stock_inputs(
    source_dir: &Path,
    dest_dir: &Path,
) -> Result<StockInputsSummary, String> {
    let actual_src = if source_dir.join("CT1105_STOCK_INPUTS").is_dir() {
        source_dir.join("CT1105_STOCK_INPUTS")
    } else {
        source_dir.to_path_buf()
    };

    let staging = dest_dir
        .parent()
        .unwrap_or_else(|| Path::new("."))
        .join(format!(
            "{}.staging",
            dest_dir.file_name().unwrap_or_default().to_string_lossy()
        ));
    if staging.exists() {
        fs::remove_dir_all(&staging).map_err(|e| e.to_string())?;
    }

    if actual_src.join("fastboot.bin").is_file() && actual_src.join("bl31.bin").is_file() {
        copy_dir_all(&actual_src, &staging)?;
        // Auto-trim raw 1 MiB+ mtd0/SPI partition dump if supplied as fastboot.bin
        let fb_staging = staging.join("fastboot.bin");
        let fb_raw = fs::read(&fb_staging).map_err(|e| e.to_string())?;
        if fb_raw.len() >= 0x100000 {
            let trimmed = extract_fastboot_from_spi(&fb_raw)?;
            fs::write(&fb_staging, &trimmed).map_err(|e| e.to_string())?;
        }
    } else {
        extract_from_stock_dump(&actual_src, &staging)?;
    }

    if !staging.join("boot.bin").is_file() && staging.join("fastboot.bin").is_file() {
        fs::copy(staging.join("fastboot.bin"), staging.join("boot.bin"))
            .map_err(|e| e.to_string())?;
    }
    if !staging.join("bootargs.bin").is_file() {
        fs::write(staging.join("bootargs.bin"), vec![0xFFu8; 65536]).map_err(|e| e.to_string())?;
    }

    let summary = verify_stock_inputs_dir(&staging)?;
    if dest_dir.exists() {
        fs::remove_dir_all(dest_dir).map_err(|e| e.to_string())?;
    }
    if let Some(parent) = dest_dir.parent() {
        fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    }
    fs::rename(&staging, dest_dir).map_err(|e| e.to_string())?;
    Ok(summary)
}
