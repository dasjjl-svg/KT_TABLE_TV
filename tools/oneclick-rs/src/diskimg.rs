use crate::bootimg::{
    build_android_boot_img, build_arm64_uimage_with_dtb, build_fip, inject_into_ramdisk,
    make_launch_manifest, patch_bl31_unlock_ns_peripherals,
};
use crate::crypto::{sha256_bytes, sha256_file};
use crate::stock::verify_stock_inputs_dir;
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::fs::{self, File};
use std::io::{Read, Seek, SeekFrom, Write};
use std::path::{Path, PathBuf};

pub const SECTOR_SIZE: usize = 512;
pub const DISK_ID: u32 = 0xC1105A16;
pub const PARTITIONS: [(bool, u8, u32, u32); 4] = [
    (true, 0x0C, 2048, 262144),
    (false, 0x83, 264192, 1638400),
    (false, 0x83, 1902592, 131072),
    (false, 0x83, 2033664, 4194304),
];
pub const TOTAL_IMAGE_BYTES: u64 = (2033664u64 + 4194304u64) * 512u64;

const FORBIDDEN_FAT_NAMES: &[&str] = &[
    "root_rsa_pub_crc.bin",
    "fwinfo.txt",
    "update.zip",
    "usb_update.bin",
];

pub const APKS_README_KO: &str = "\
====================================================================
 [CT1105BOOT / APKS] 스트리밍 앱 · 외부 APK 드래그 앤 드롭 자동 설치 폴더
====================================================================

이 APKS 폴더 안에 원하는 안드로이드 TV용 APK를 복사해 넣으면
부팅 직후 자동으로 설치됩니다! (한 번 설치된 앱은 중복 재설치하지 않음)

1) 단일 APK 파일 (예: SmartTube, Metrolist 등)
   -> 이 폴더 바로 아래에 넣으세요. (예: APKS/SmartTube.apk)

2) 분할(Split) APK 묶음 (예: 치지직 TV, SOOP TV, 라프텔 TV 등)
   -> 앱별로 하위 폴더를 만들고 그 안에 base.apk와 config.*.apk를 함께 넣으세요.
      예시:
        APKS/chzzk_tv/base.apk
        APKS/chzzk_tv/config.armeabi_v7a.apk
        APKS/chzzk_tv/config.ko.apk
        APKS/chzzk_tv/config.xhdpi.apk

※ 주의: CT1105-SB의 Android 16 TV 유저스페이스는 32비트 ARM(armeabi-v7a)입니다.
   네이티브 라이브러리가 포함된 앱은 armeabi-v7a(또는 유니버설) APK를 넣어주세요.
";

pub const PANEL_CONFIG_EXAMPLE: &str = "\
{
  \"panelUrl\": \"http://192.0.2.20:4181\",
  \"deviceToken\": \"<YOUR_LOCAL_PANEL_TOKEN>\"
}
";

fn read_u16_le(buf: &[u8], off: usize) -> u16 {
    u16::from_le_bytes([buf[off], buf[off + 1]])
}

fn read_u32_le(buf: &[u8], off: usize) -> u32 {
    u32::from_le_bytes([buf[off], buf[off + 1], buf[off + 2], buf[off + 3]])
}

fn lba_to_chs(lba: u32) -> [u8; 3] {
    if lba >= 1024 * 255 * 63 {
        return [0xFE, 0xFF, 0xFF];
    }
    let c = lba / (255 * 63);
    let rem = lba % (255 * 63);
    let h = rem / 63;
    let s = (rem % 63) + 1;
    if c > 1023 {
        return [0xFE, 0xFF, 0xFF];
    }
    [
        (h & 0xFF) as u8,
        (((c >> 2) & 0xC0) | (s & 0x3F)) as u8,
        (c & 0xFF) as u8,
    ]
}

pub fn build_dos_mbr(disk_id: u32, partitions: &[(bool, u8, u32, u32)]) -> [u8; 512] {
    let mut mbr = [0u8; 512];
    mbr[0x1B8..0x1BC].copy_from_slice(&disk_id.to_le_bytes());
    for (idx, &(bootable, ptype, start_lba, num_sectors)) in partitions.iter().take(4).enumerate() {
        let off = 0x1BE + idx * 16;
        mbr[off] = if bootable { 0x80 } else { 0x00 };
        mbr[off + 1..off + 4].copy_from_slice(&lba_to_chs(start_lba));
        mbr[off + 4] = ptype;
        mbr[off + 5..off + 8].copy_from_slice(&lba_to_chs(start_lba + num_sectors - 1));
        mbr[off + 8..off + 12].copy_from_slice(&start_lba.to_le_bytes());
        mbr[off + 12..off + 16].copy_from_slice(&num_sectors.to_le_bytes());
    }
    mbr[510] = 0x55;
    mbr[511] = 0xAA;
    mbr
}

fn lfn_checksum(short_11: &[u8; 11]) -> u8 {
    let mut s: u8 = 0;
    for &b in short_11 {
        s = ((s & 1) << 7).wrapping_add(s >> 1).wrapping_add(b);
    }
    s
}

fn make_short_83_name(filename: &str, used: &mut BTreeSet<[u8; 11]>) -> Result<[u8; 11], String> {
    let (stem, ext) = match filename.rsplit_once('.') {
        Some((a, b)) => (a, b),
        None => (filename, ""),
    };
    let mut clean_stem: String = stem
        .to_ascii_uppercase()
        .chars()
        .filter(|c| c.is_ascii_alphanumeric() || *c == '_')
        .collect();
    let clean_ext: String = ext
        .to_ascii_uppercase()
        .chars()
        .filter(|c| c.is_ascii_alphanumeric() || *c == '_')
        .take(3)
        .collect();
    if clean_stem.is_empty() {
        clean_stem = "FILE".to_string();
    }

    let needs_tail = stem.len() > 8
        || ext.len() > 3
        || stem.contains('.')
        || clean_stem != stem.to_uppercase()
        || clean_ext != ext.to_uppercase();

    let pack_83 = |s: &str, e: &str| -> [u8; 11] {
        let mut out = [b' '; 11];
        let sb = s.as_bytes();
        let eb = e.as_bytes();
        out[..sb.len().min(8)].copy_from_slice(&sb[..sb.len().min(8)]);
        out[8..8 + eb.len().min(3)].copy_from_slice(&eb[..eb.len().min(3)]);
        out
    };

    if !needs_tail {
        let cand = pack_83(&clean_stem, &clean_ext);
        if used.insert(cand) {
            return Ok(cand);
        }
    }
    for n in 1..1000 {
        let suffix = format!("~{}", n);
        let take_len = 8usize.saturating_sub(suffix.len()).min(clean_stem.len());
        let prefix = format!("{}{}", &clean_stem[..take_len], suffix);
        let cand = pack_83(&prefix, &clean_ext);
        if used.insert(cand) {
            return Ok(cand);
        }
    }
    Err(format!("FAT32 8.3 파일명 할당 실패: {}", filename))
}

fn make_lfn_entries(filename: &str, short_11: &[u8; 11]) -> Vec<u8> {
    let chk = lfn_checksum(short_11);
    let mut u16s: Vec<u16> = filename.encode_utf16().collect();
    let num_slots = (u16s.len() + 12) / 13;
    if u16s.len() % 13 != 0 {
        u16s.push(0x0000);
        while u16s.len() % 13 != 0 {
            u16s.push(0xFFFF);
        }
    }
    let mut slots: Vec<[u8; 32]> = Vec::with_capacity(num_slots);
    for seq in 1..=num_slots {
        let chunk = &u16s[(seq - 1) * 13..seq * 13];
        let ord_byte = (seq as u8) | if seq == num_slots { 0x40 } else { 0x00 };
        let mut entry = [0u8; 32];
        entry[0] = ord_byte;
        for i in 0..5 {
            entry[1 + i * 2..3 + i * 2].copy_from_slice(&chunk[i].to_le_bytes());
        }
        entry[11] = 0x0F;
        entry[12] = 0x00;
        entry[13] = chk;
        for i in 0..6 {
            entry[14 + i * 2..16 + i * 2].copy_from_slice(&chunk[5 + i].to_le_bytes());
        }
        entry[26..28].copy_from_slice(&0u16.to_le_bytes());
        for i in 0..2 {
            entry[28 + i * 2..30 + i * 2].copy_from_slice(&chunk[11 + i].to_le_bytes());
        }
        slots.push(entry);
    }
    slots.reverse();
    let mut out = Vec::with_capacity(slots.len() * 32);
    for s in slots {
        out.extend_from_slice(&s);
    }
    out
}

fn make_dent(s11: &[u8; 11], attr: u8, first_c: u32, size: u32) -> [u8; 32] {
    let mut dent = [0u8; 32];
    dent[0..11].copy_from_slice(s11);
    dent[11] = attr;
    dent[12] = 0x00;
    dent[14..16].copy_from_slice(&0x6000u16.to_le_bytes());
    dent[16..18].copy_from_slice(&0x5D7Au16.to_le_bytes());
    dent[18..20].copy_from_slice(&0x5D7Au16.to_le_bytes());
    dent[20..22].copy_from_slice(&(((first_c >> 16) & 0xFFFF) as u16).to_le_bytes());
    dent[22..24].copy_from_slice(&0x6000u16.to_le_bytes());
    dent[24..26].copy_from_slice(&0x5D7Au16.to_le_bytes());
    dent[26..28].copy_from_slice(&((first_c & 0xFFFF) as u16).to_le_bytes());
    dent[28..32].copy_from_slice(&size.to_le_bytes());
    dent
}

#[derive(Default)]
struct FatDirNode {
    dirs: BTreeMap<String, FatDirNode>,
    files: Vec<(String, Vec<u8>)>,
}

pub fn build_fat32_partition(
    total_sectors: u32,
    hidden_sectors: u32,
    label: &str,
    files: &[(String, Vec<u8>)],
) -> Result<Vec<u8>, String> {
    let sec_per_clus: u32 = 2;
    let clus_bytes = (SECTOR_SIZE as usize) * (sec_per_clus as usize);
    let rsvd_sec: u32 = 32;
    let num_fats: u32 = 2;

    let avail = (total_sectors - rsvd_sec) as u64;
    let num_denom = (SECTOR_SIZE as u64) * (2 * (sec_per_clus as u64) + 8);
    let mut fat_sz32 = ((avail * 4 + 8 * (sec_per_clus as u64) * (SECTOR_SIZE as u64) + num_denom - 1)
        / num_denom) as u32;
    let num_clusters: u32;
    loop {
        let data_sec = total_sectors - rsvd_sec - num_fats * fat_sz32;
        let nc = data_sec / sec_per_clus;
        if (nc + 2) * 4 <= fat_sz32 * (SECTOR_SIZE as u32) {
            num_clusters = nc;
            break;
        }
        fat_sz32 += 1;
    }
    if num_clusters < 65525 {
        return Err(format!("FAT32 최소 클러스터 수 미달: {}", num_clusters));
    }

    let mut img = vec![0u8; (total_sectors as usize) * SECTOR_SIZE];
    let mut vol_label = [b' '; 11];
    let lb = label.to_ascii_uppercase();
    let lbytes = lb.as_bytes();
    vol_label[..lbytes.len().min(11)].copy_from_slice(&lbytes[..lbytes.len().min(11)]);

    let mut fat_entries = vec![0u32; (fat_sz32 as usize) * SECTOR_SIZE / 4];
    fat_entries[0] = 0x0FFFFFF8;
    fat_entries[1] = 0x0FFFFFFF;

    let mut vol_ent = [0u8; 32];
    vol_ent[0..11].copy_from_slice(&vol_label);
    vol_ent[11] = 0x08;
    vol_ent[22..24].copy_from_slice(&0x6000u16.to_le_bytes());
    vol_ent[24..26].copy_from_slice(&0x5D7Au16.to_le_bytes());

    let data_start_byte = ((rsvd_sec + num_fats * fat_sz32) as usize) * SECTOR_SIZE;
    let cluster_offset = |c: u32| -> usize { data_start_byte + ((c - 2) as usize) * clus_bytes };

    let mut tree = FatDirNode::default();
    for (rel_path, payload) in files {
        let norm = rel_path.replace('\\', "/");
        let parts: Vec<&str> = norm.split('/').filter(|p| !p.is_empty()).collect();
        if parts.is_empty() {
            return Err("빈 FAT32 파일 경로".into());
        }
        let leaf = parts[parts.len() - 1];
        if FORBIDDEN_FAT_NAMES
            .iter()
            .any(|f| f.eq_ignore_ascii_case(leaf))
        {
            return Err(format!("금지된 자동 업데이트 트리거 파일명 거부: {}", rel_path));
        }
        let mut node = &mut tree;
        for &dname in &parts[..parts.len() - 1] {
            if dname == "." || dname == ".." {
                return Err(format!("잘못된 FAT32 디렉터리 이름: {}", rel_path));
            }
            node = node.dirs.entry(dname.to_string()).or_default();
        }
        node.files.push((leaf.to_string(), payload.clone()));
    }

    let mut next_cluster: u32 = 2;

    fn measure_dir(node: &FatDirNode, is_root: bool) -> Result<usize, String> {
        let mut local_used = BTreeSet::new();
        let mut total = if is_root { 32 } else { 64 };
        for dname in node.dirs.keys() {
            let s11 = make_short_83_name(dname, &mut local_used)?;
            total += make_lfn_entries(dname, &s11).len() + 32;
        }
        for (fname, _) in &node.files {
            let s11 = make_short_83_name(fname, &mut local_used)?;
            total += make_lfn_entries(fname, &s11).len() + 32;
        }
        Ok(total)
    }

    let mut alloc_chain = |byte_len: usize, fat: &mut [u32]| -> Result<u32, String> {
        let n_clus = ((byte_len.max(1) + clus_bytes - 1) / clus_bytes) as u32;
        let first_c = next_cluster;
        if first_c + n_clus - 2 > num_clusters {
            return Err("CT1105BOOT FAT32 파티션(128 MiB) 용량이 부족합니다.".into());
        }
        for idx in 0..n_clus {
            let cur = (first_c + idx) as usize;
            fat[cur] = if idx + 1 < n_clus {
                first_c + idx + 1
            } else {
                0x0FFFFFFF
            };
        }
        next_cluster += n_clus;
        Ok(first_c)
    };

    let root_first = alloc_chain(measure_dir(&tree, true)?, &mut fat_entries)?;
    if root_first != 2 {
        return Err("FAT32 루트 클러스터 할당 오류".into());
    }

    #[allow(clippy::too_many_arguments)]
    fn populate_dir(
        node: &FatDirNode,
        self_clus: u32,
        parent_clus: u32,
        is_root: bool,
        vol_ent: &[u8; 32],
        clus_bytes: usize,
        num_clusters: u32,
        next_cluster: &mut u32,
        fat_entries: &mut [u32],
        img: &mut [u8],
        cluster_offset: &dyn Fn(u32) -> usize,
    ) -> Result<(), String> {
        let mut alloc = |byte_len: usize, fat: &mut [u32]| -> Result<u32, String> {
            let n_clus = ((byte_len.max(1) + clus_bytes - 1) / clus_bytes) as u32;
            let first_c = *next_cluster;
            if first_c + n_clus - 2 > num_clusters {
                return Err("CT1105BOOT FAT32 파티션 용량 부족".into());
            }
            for idx in 0..n_clus {
                let cur = (first_c + idx) as usize;
                fat[cur] = if idx + 1 < n_clus {
                    first_c + idx + 1
                } else {
                    0x0FFFFFFF
                };
            }
            *next_cluster += n_clus;
            Ok(first_c)
        };

        let mut local_used = BTreeSet::new();
        let mut out = Vec::new();
        if is_root {
            out.extend_from_slice(vol_ent);
        } else {
            out.extend_from_slice(&make_dent(b".          ", 0x10, self_clus, 0));
            let dotdot = if parent_clus == 2 { 0 } else { parent_clus };
            out.extend_from_slice(&make_dent(b"..         ", 0x10, dotdot, 0));
        }

        let mut sub_allocs: Vec<(&FatDirNode, u32)> = Vec::new();
        for (dname, sub_node) in &node.dirs {
            let s11 = make_short_83_name(dname, &mut local_used)?;
            out.extend_from_slice(&make_lfn_entries(dname, &s11));
            let sub_clus = alloc(measure_dir(sub_node, false)?, fat_entries)?;
            out.extend_from_slice(&make_dent(&s11, 0x10, sub_clus, 0));
            sub_allocs.push((sub_node, sub_clus));
        }
        for (fname, payload) in &node.files {
            let s11 = make_short_83_name(fname, &mut local_used)?;
            out.extend_from_slice(&make_lfn_entries(fname, &s11));
            let f_clus = if !payload.is_empty() {
                let fc = alloc(payload.len(), fat_entries)?;
                let off = cluster_offset(fc);
                img[off..off + payload.len()].copy_from_slice(payload);
                fc
            } else {
                0
            };
            out.extend_from_slice(&make_dent(&s11, 0x20, f_clus, payload.len() as u32));
        }
        let self_off = cluster_offset(self_clus);
        img[self_off..self_off + out.len()].copy_from_slice(&out);
        for (sub_node, sub_clus) in sub_allocs {
            populate_dir(
                sub_node,
                sub_clus,
                self_clus,
                false,
                vol_ent,
                clus_bytes,
                num_clusters,
                next_cluster,
                fat_entries,
                img,
                cluster_offset,
            )?;
        }
        Ok(())
    }

    populate_dir(
        &tree,
        2,
        0,
        true,
        &vol_ent,
        clus_bytes,
        num_clusters,
        &mut next_cluster,
        &mut fat_entries,
        &mut img,
        &cluster_offset,
    )?;

    let mut bs = [0u8; 512];
    bs[0..3].copy_from_slice(&[0xEB, 0x58, 0x90]);
    bs[3..11].copy_from_slice(b"MSWIN4.1");
    bs[11..13].copy_from_slice(&(SECTOR_SIZE as u16).to_le_bytes());
    bs[13] = sec_per_clus as u8;
    bs[14..16].copy_from_slice(&(rsvd_sec as u16).to_le_bytes());
    bs[16] = num_fats as u8;
    bs[21] = 0xF8;
    bs[24..26].copy_from_slice(&63u16.to_le_bytes());
    bs[26..28].copy_from_slice(&255u16.to_le_bytes());
    bs[28..32].copy_from_slice(&hidden_sectors.to_le_bytes());
    bs[32..36].copy_from_slice(&total_sectors.to_le_bytes());
    bs[36..40].copy_from_slice(&fat_sz32.to_le_bytes());
    bs[44..48].copy_from_slice(&2u32.to_le_bytes());
    bs[48..50].copy_from_slice(&1u16.to_le_bytes());
    bs[50..52].copy_from_slice(&6u16.to_le_bytes());
    bs[64] = 0x80;
    bs[66] = 0x29;
    bs[67..71].copy_from_slice(&0xC1105FA7u32.to_le_bytes());
    bs[71..82].copy_from_slice(&vol_label);
    bs[82..90].copy_from_slice(b"FAT32   ");
    bs[510..512].copy_from_slice(&[0x55, 0xAA]);

    let free_clusters = num_clusters - (next_cluster - 2);
    let mut fsi = [0u8; 512];
    fsi[0..4].copy_from_slice(&0x41615252u32.to_le_bytes());
    fsi[484..488].copy_from_slice(&0x61417272u32.to_le_bytes());
    fsi[488..492].copy_from_slice(&free_clusters.to_le_bytes());
    fsi[492..496].copy_from_slice(&next_cluster.to_le_bytes());
    fsi[510..512].copy_from_slice(&[0x55, 0xAA]);

    img[0..512].copy_from_slice(&bs);
    img[512..1024].copy_from_slice(&fsi);
    img[6 * 512..7 * 512].copy_from_slice(&bs);
    img[7 * 512..8 * 512].copy_from_slice(&fsi);

    let mut fat_raw = Vec::with_capacity(fat_entries.len() * 4);
    for &e in &fat_entries {
        fat_raw.extend_from_slice(&e.to_le_bytes());
    }
    let fat1_off = (rsvd_sec as usize) * SECTOR_SIZE;
    let fat2_off = ((rsvd_sec + fat_sz32) as usize) * SECTOR_SIZE;
    img[fat1_off..fat1_off + fat_raw.len()].copy_from_slice(&fat_raw);
    img[fat2_off..fat2_off + fat_raw.len()].copy_from_slice(&fat_raw);
    Ok(img)
}

pub fn verify_erofs_sb(sb: &[u8], partition_bytes: u64, expected_bytes: u64) -> Result<(), String> {
    if sb.len() != 1024 || read_u32_le(sb, 0) != 0xE0F5E1E2 {
        return Err("EROFS 슈퍼블록 매직 검증 실패".into());
    }
    let blk_shift = sb[12];
    if !(9..=14).contains(&blk_shift) {
        return Err("잘못된 EROFS 블록 크기".into());
    }
    let used = (read_u32_le(sb, 36) as u64) << blk_shift;
    if used != expected_bytes || expected_bytes > partition_bytes {
        return Err("EROFS 사용 크기 불일치".into());
    }
    if read_u32_le(sb, 8) != 7 || read_u32_le(sb, 80) != 1 || read_u16_le(sb, 86) != 0 {
        return Err("EROFS 기능 플래그 불일치".into());
    }
    Ok(())
}

pub fn verify_ext4_sb(sb: &[u8], partition_bytes: u64, label: &str) -> Result<(), String> {
    if sb.len() != 1024 || &sb[56..58] != b"\x53\xef" {
        return Err(format!("ext4 슈퍼블록 매직 검증 실패 ({})", label));
    }
    let shift = read_u32_le(sb, 24);
    let blocks = read_u32_le(sb, 4) as u64;
    if shift > 6 || read_u32_le(sb, 0x150) != 0 || (blocks << (10 + shift)) != partition_bytes {
        return Err(format!("ext4 블록 수 불일치 ({})", label));
    }
    let mut expected_lbl = [0u8; 16];
    let lb = label.as_bytes();
    expected_lbl[..lb.len().min(16)].copy_from_slice(&lb[..lb.len().min(16)]);
    if sb[120..136] != expected_lbl {
        return Err(format!("ext4 볼륨 라벨 불일치 ({})", label));
    }
    let state = read_u16_le(sb, 58);
    if state != 1 {
        return Err(format!("ext4 클린 마운트 상태가 아닙니다 ({})", label));
    }
    Ok(())
}

pub fn verify_assembled_disk_image(
    image_path: &Path,
    expected_system_bytes: u64,
) -> Result<(), String> {
    let meta = fs::metadata(image_path).map_err(|e| e.to_string())?;
    if meta.len() != TOTAL_IMAGE_BYTES {
        return Err(format!(
            "Live-USB 이미지 크기가 {} B가 아닙니다 ({} B)",
            TOTAL_IMAGE_BYTES,
            meta.len()
        ));
    }
    let mut f = File::open(image_path).map_err(|e| e.to_string())?;
    let mut mbr = [0u8; 512];
    f.read_exact(&mut mbr).map_err(|e| e.to_string())?;
    if mbr != build_dos_mbr(DISK_ID, &PARTITIONS) {
        return Err("DOS MBR (disk_id=0xc1105a16) 섹터 검증 실패".into());
    }
    let mut lba1 = [0u8; 512];
    f.read_exact(&mut lba1).map_err(|e| e.to_string())?;
    if &lba1[..8] == b"EFI PART" {
        return Err("예기치 않은 GPT 헤더가 발견되었습니다.".into());
    }

    // Verify FAT32 boot sector
    f.seek(SeekFrom::Start(2048 * 512)).map_err(|e| e.to_string())?;
    let mut fat_bs = [0u8; 512];
    f.read_exact(&mut fat_bs).map_err(|e| e.to_string())?;
    if &fat_bs[82..90] != b"FAT32   " || &fat_bs[510..512] != b"\x55\xAA" {
        return Err("CT1105BOOT FAT32 부트 섹터 검증 실패".into());
    }

    // Verify EROFS & ext4 superblocks
    let mut sb = [0u8; 1024];
    f.seek(SeekFrom::Start(264192u64 * 512 + 1024))
        .map_err(|e| e.to_string())?;
    f.read_exact(&mut sb).map_err(|e| e.to_string())?;
    verify_erofs_sb(&sb, 1638400u64 * 512, expected_system_bytes)?;

    f.seek(SeekFrom::Start(1902592u64 * 512 + 1024))
        .map_err(|e| e.to_string())?;
    f.read_exact(&mut sb).map_err(|e| e.to_string())?;
    verify_ext4_sb(&sb, 131072u64 * 512, "CT1105_META_V6")?;

    f.seek(SeekFrom::Start(2033664u64 * 512 + 1024))
        .map_err(|e| e.to_string())?;
    f.read_exact(&mut sb).map_err(|e| e.to_string())?;
    verify_ext4_sb(&sb, 4194304u64 * 512, "CT1105_DATA_V6")?;
    Ok(())
}

fn collect_apks_recursive(base: &Path, cur: &Path, out: &mut Vec<(String, Vec<u8>)>) -> Result<(), String> {
    if !cur.is_dir() {
        return Ok(());
    }
    let mut entries: Vec<PathBuf> = fs::read_dir(cur)
        .map_err(|e| e.to_string())?
        .filter_map(|e| e.ok().map(|x| x.path()))
        .collect();
    entries.sort();
    for item in entries {
        let name = item.file_name().unwrap_or_default().to_string_lossy();
        if name.starts_with('.') {
            continue;
        }
        if item.is_dir() {
            collect_apks_recursive(base, &item, out)?;
        } else if item.is_file() && name.to_ascii_lowercase().ends_with(".apk") {
            let rel = item
                .strip_prefix(base)
                .map_err(|e| e.to_string())?
                .to_string_lossy()
                .replace('\\', "/");
            let bytes = fs::read(&item).map_err(|e| e.to_string())?;
            out.push((format!("APKS/{}", rel), bytes));
        }
    }
    Ok(())
}

fn copy_file_into_offset(src: &Path, dst: &mut File, start_lba: u32) -> Result<(), String> {
    dst.seek(SeekFrom::Start((start_lba as u64) * 512))
        .map_err(|e| e.to_string())?;
    let mut sf = File::open(src).map_err(|e| e.to_string())?;
    let mut buf = vec![0u8; 8 << 20];
    loop {
        let n = sf.read(&mut buf).map_err(|e| e.to_string())?;
        if n == 0 {
            break;
        }
        dst.write_all(&buf[..n]).map_err(|e| e.to_string())?;
    }
    Ok(())
}

pub fn assemble_liveusb_image(
    base_dir: &Path,
    stock_inputs_dir: &Path,
    out_dir: &Path,
    fw_files: &BTreeMap<String, Vec<u8>>,
    adb_pubkey_bytes: Option<&[u8]>,
    user_apks_dir: Option<&Path>,
    include_angle_on_usb: bool,
) -> Result<PathBuf, String> {
    let manifest_txt =
        fs::read_to_string(base_dir.join("BASE_BUNDLE_MANIFEST.json")).map_err(|e| e.to_string())?;
    let bundle_manifest: Value =
        serde_json::from_str(&manifest_txt).map_err(|e| format!("번들 매니페스트 파싱 실패: {}", e))?;
    verify_stock_inputs_dir(stock_inputs_dir)?;

    let kernel_img = fs::read(base_dir.join("kernel/Image")).map_err(|e| e.to_string())?;
    let dtb_main =
        fs::read(base_dir.join("kernel/hi3798cv200-ct1105-sb-v7-usb2hs.dtb")).map_err(|e| e.to_string())?;
    let dtb_panfrost = fs::read(base_dir.join("kernel/hi3798cv200-ct1105-sb-v7-panfrost-usb2hs.dtb"))
        .map_err(|e| e.to_string())?;
    let preinit_sha = sha256_file(&base_dir.join("kernel/liveusb_preinit")).map_err(|e| e.to_string())?;

    let raw_bl31 = fs::read(stock_inputs_dir.join("bl31.bin")).map_err(|e| e.to_string())?;
    let patched_bl31 = patch_bl31_unlock_ns_peripherals(&raw_bl31)?;

    let mut extra_ramdisk: BTreeMap<String, (u32, Vec<u8>)> = BTreeMap::new();
    let mut fat_extra: Vec<(String, Vec<u8>)> = vec![
        ("APKS/PUT_APKS_HERE_KO.txt".into(), APKS_README_KO.as_bytes().to_vec()),
        ("PANEL_CONFIG.EXAMPLE.JSON".into(), PANEL_CONFIG_EXAMPLE.as_bytes().to_vec()),
    ];

    let mut merged_fw = fw_files.clone();
    for rel_fw in [
        "qca/rampatch_usb_00000302.bin",
        "qca/nvm_usb_00000302.bin",
        "ath10k/QCA6174/hw3.0/board.bin",
    ] {
        let cand_fw = stock_inputs_dir.join("firmware").join(rel_fw);
        if cand_fw.is_file() {
            merged_fw.insert(
                rel_fw.to_string(),
                fs::read(&cand_fw).map_err(|e| e.to_string())?,
            );
        }
    }

    for (rel_fw, fw_body) in &merged_fw {
        extra_ramdisk.insert(format!("lib/firmware/{}", rel_fw), (0o644, fw_body.clone()));
        fat_extra.push((format!("FIRMWARE/{}", rel_fw), fw_body.clone()));
    }

    if let Some(key) = adb_pubkey_bytes {
        let trimmed = String::from_utf8_lossy(key).trim().to_string();
        if !trimmed.is_empty() {
            let mut clean = trimmed.into_bytes();
            clean.push(b'\n');
            extra_ramdisk.insert("adb_keys".into(), (0o640, clean.clone()));
            fat_extra.push(("ADB_KEYS".into(), clean));
        }
    }

    if let Some(apks_dir) = user_apks_dir {
        collect_apks_recursive(apks_dir, apks_dir, &mut fat_extra)?;
    }

    let base_rd_default =
        fs::read(base_dir.join("default.ramdisk-bootconfig.cpio.gz")).map_err(|e| e.to_string())?;
    let base_rd_panfrost =
        fs::read(base_dir.join("panfrost.ramdisk-bootconfig.cpio.gz")).map_err(|e| e.to_string())?;
    let rd_default = inject_into_ramdisk(&base_rd_default, &extra_ramdisk)?;
    let rd_panfrost = inject_into_ramdisk(&base_rd_panfrost, &extra_ramdisk)?;

    let make_boot = |dtb: &[u8], rd: &[u8]| -> Result<Vec<u8>, String> {
        let bl33 = build_arm64_uimage_with_dtb(&kernel_img, dtb)?;
        let fip = build_fip(&patched_bl31, &bl33)?;
        build_android_boot_img(&fip, rd)
    };

    let boot_main = make_boot(&dtb_main, &rd_default)?;
    let boot_panfrost = make_boot(&dtb_panfrost, &rd_panfrost)?;

    if out_dir.exists() {
        fs::remove_dir_all(out_dir).map_err(|e| e.to_string())?;
    }
    let p1_dir = out_dir.join("p1-fat32-root");
    fs::create_dir_all(&p1_dir).map_err(|e| e.to_string())?;
    fs::create_dir_all(out_dir.join("logs")).map_err(|e| e.to_string())?;

    fs::copy(stock_inputs_dir.join("fastboot.bin"), p1_dir.join("fastboot.bin"))
        .map_err(|e| e.to_string())?;
    fs::copy(stock_inputs_dir.join("boot.bin"), p1_dir.join("boot.bin"))
        .map_err(|e| e.to_string())?;
    fs::copy(stock_inputs_dir.join("bootargs.bin"), p1_dir.join("bootargs.bin"))
        .map_err(|e| e.to_string())?;
    fs::write(p1_dir.join("recovery-panfrost.img"), &boot_panfrost).map_err(|e| e.to_string())?;
    fs::write(p1_dir.join("recovery.img"), &boot_main).map_err(|e| e.to_string())?;

    let mut usb_root_names = vec![
        "boot.bin",
        "bootargs.bin",
        "fastboot.bin",
        "recovery-panfrost.img",
    ];
    if include_angle_on_usb {
        usb_root_names.push("recovery.img");
    }
    usb_root_names.sort();

    let mut sha_lines = String::new();
    let mut fat_files: Vec<(String, Vec<u8>)> = Vec::new();
    for &n in &usb_root_names {
        let bytes = fs::read(p1_dir.join(n)).map_err(|e| e.to_string())?;
        sha_lines.push_str(&format!("{}  {}\n", sha256_bytes(&bytes), n));
        fat_files.push((n.to_string(), bytes));
    }
    fs::write(p1_dir.join("SHA256SUMS"), &sha_lines).map_err(|e| e.to_string())?;
    fat_files.push(("SHA256SUMS".into(), sha_lines.into_bytes()));
    fat_files.extend(fat_extra);

    let launch_main = make_launch_manifest(&p1_dir.join("fastboot.bin"), "recovery.img", &boot_main)?;
    let launch_panfrost = make_launch_manifest(
        &p1_dir.join("fastboot.bin"),
        "recovery-panfrost.img",
        &boot_panfrost,
    )?;
    fs::write(
        out_dir.join("LAUNCH_MANIFEST.json"),
        serde_json::to_string_pretty(&launch_main).unwrap_or_default() + "\n",
    )
    .map_err(|e| e.to_string())?;
    fs::write(
        out_dir.join("LAUNCH_MANIFEST_PANFROST.json"),
        serde_json::to_string_pretty(&launch_panfrost).unwrap_or_default() + "\n",
    )
    .map_err(|e| e.to_string())?;

    let system_img = base_dir.join("system.raw.img");
    let metadata_img = base_dir.join("metadata.ext4.img");
    let userdata_img = base_dir.join("userdata.ext4.img");
    let sys_bytes = fs::metadata(&system_img).map_err(|e| e.to_string())?.len();
    let meta_bytes = fs::metadata(&metadata_img).map_err(|e| e.to_string())?.len();
    let ud_bytes = fs::metadata(&userdata_img).map_err(|e| e.to_string())?.len();

    let fat_bytes = build_fat32_partition(262144, 2048, "CT1105BOOT", &fat_files)?;
    let image_path = out_dir.join("ct1105-lineage-23.2-candidate.img");
    println!("[조립 중] 3.19 GB Live-USB 디스크 이미지(ct1105-lineage-23.2-candidate.img) 생성 중...");
    {
        let mut f = File::create(&image_path).map_err(|e| e.to_string())?;
        f.set_len(TOTAL_IMAGE_BYTES).map_err(|e| e.to_string())?;
        f.write_all(&build_dos_mbr(DISK_ID, &PARTITIONS))
            .map_err(|e| e.to_string())?;
        f.seek(SeekFrom::Start(2048 * 512)).map_err(|e| e.to_string())?;
        f.write_all(&fat_bytes).map_err(|e| e.to_string())?;
        copy_file_into_offset(&system_img, &mut f, 264192)?;
        copy_file_into_offset(&metadata_img, &mut f, 1902592)?;
        copy_file_into_offset(&userdata_img, &mut f, 2033664)?;
        f.flush().map_err(|e| e.to_string())?;
    }

    verify_assembled_disk_image(&image_path, sys_bytes)?;
    let img_sha = sha256_file(&image_path).map_err(|e| e.to_string())?;
    let sys_sha = bundle_manifest["system_erofs"]["sha256"]
        .as_str()
        .unwrap_or_default();
    let meta_sha = bundle_manifest["metadata_ext4"]["sha256"]
        .as_str()
        .unwrap_or_default();
    let ud_sha = bundle_manifest["userdata_ext4"]["sha256"]
        .as_str()
        .unwrap_or_default();

    let candidate_manifest = json!({
        "schema": 1,
        "status": "oneclick_verified_ready",
        "bundle_version": bundle_manifest["bundle_version"],
        "device_accessed": false,
        "build_wrote_to_physical_drives": false,
        "storage_contract": {
            "mode": "strict_mbr",
            "disk_id": "c1105a16",
            "partitions": PARTITIONS.iter().map(|p| json!([p.0, p.1, p.2, p.3])).collect::<Vec<_>>(),
        },
        "system_sha256": sys_sha,
        "system_patch": { "image": { "bytes": sys_bytes, "sha256": sys_sha } },
        "preinit_sha256": preinit_sha,
        "compiled_build_report": bundle_manifest["compiled_build_report"],
        "ext4_slices": {
            "metadata.ext4.img": { "bytes": meta_bytes, "sha256": meta_sha },
            "userdata.ext4.img": { "bytes": ud_bytes, "sha256": ud_sha },
        },
        "image": {
            "path": "ct1105-lineage-23.2-candidate.img",
            "bytes": TOTAL_IMAGE_BYTES,
            "sha256": img_sha,
        },
        "launch_manifest": launch_main,
        "launch_manifest_panfrost": launch_panfrost,
    });
    fs::write(
        out_dir.join("CANDIDATE_MANIFEST.json"),
        serde_json::to_string_pretty(&candidate_manifest).unwrap_or_default() + "\n",
    )
    .map_err(|e| e.to_string())?;
    fs::write(
        out_dir.join("STORAGE_VERIFICATION.json"),
        serde_json::to_string_pretty(&json!({
            "schema": 1,
            "status": "storage_headers_verified",
            "image": image_path.to_string_lossy(),
        }))
        .unwrap_or_default()
            + "\n",
    )
    .map_err(|e| e.to_string())?;
    println!(
        "[검증 완료] {} (MBR + FAT32 + EROFS + ext4 무결성 검증 통과)",
        image_path.display()
    );
    Ok(image_path)
}
