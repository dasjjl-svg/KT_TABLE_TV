use crate::bootimg::{parse_boot_layout, BootLayout, MAX_BOOT_BYTES};
use crate::crypto::{crc16_hisi, crc32_bytes, hex_encode, sha256_bytes};
use crate::stock::{STOCK_FASTBOOT_BYTES, STOCK_FASTBOOT_SHA256};
use serde_json::Value;
use std::fs::{self, File};
use std::io::Write;
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

pub const BAUDRATE: u32 = 115200;

const FRAME_TYPE: u8 = 0xBD;
const FRAME_HEAD: u8 = 0xFE;
const FRAME_DATA: u8 = 0xDA;
const FRAME_TAIL: u8 = 0xED;
const FRAME_BOARD: u8 = 0xCE;

const XHEAD: u8 = 0xAB;
const XCMD: u8 = 0xCD;

const ACK: u8 = 0xAA;
const NAK: u8 = 0x55;

const USB_LOAD_ADDR: u32 = 0x01000000;

pub const DEFAULT_LIVEUSB_BOOTARGS: &str = "mem=1983M console=ttyAMA0,115200n8 earlycon=pl011,0xf8b00000 loglevel=5 printk.devkmsg=ratelimit rdinit=/init clk_ignore_unused stack_depot_disable=on cgroup_disable=pressure kasan.stacktrace=off bootconfig androidboot.selinux=permissive androidboot.hardware=bigfish androidboot.fstab_suffix=bigfish_liveusb androidboot.verifiedbootstate=orange androidboot.serialno=EXAMPLE0001";

const CACHE_SYNC_WORDS: &[u32] = &[
    0xE59F002C, 0xEE070F3A, 0xE59F0028, 0xEE070F3A, 0xE2800020, 0xEE070F3A, 0xE2800020,
    0xEE070F3A, 0xE3A00000, 0xEE070F15, 0xF57FF04F, 0xF57FF06F, 0xE12FFF1E, 0x00C17664,
    0x02000100,
];

const LCD_INIT_WORDS: &[u32] = &[
    0xE92D4010, 0xE59F402C, 0xE12FFF34, 0xE59F4028, 0xE12FFF34, 0xE3A00001, 0xE3A01000,
    0xE59F401C, 0xE12FFF34, 0xE3A0007D, 0xE59F4014, 0xE12FFF34, 0xE3A00000, 0xE8BD8010,
    0x00C2308C, 0x00C3778C, 0x00C22DB8, 0x00C24254,
];

const CACHE_SYNC_03000000: &[u32] = &[
    0xE3A00403, 0xE2801B02, 0xEE070F3A, 0xE2800020, 0xE1500001, 0x3AFFFFFB, 0xE3A00000,
    0xEE070F15, 0xF57FF04F, 0xF57FF06F, 0xE12FFF1E,
];

const USB_HS_STUB_03000100: &[u32] = &[
    0xE92D4FF8, 0xE28DB020, 0xE59F63C8, 0xE5960008, 0xE3800A33, 0xE5860008, 0xE30C0350,
    0xEB0000F3, 0xE596000C, 0xE3800E21, 0xE586000C, 0xE30C0350, 0xEB0000EE, 0xE59F53A0,
    0xE30F1DF6, 0xE34F1FFF, 0xE595000C, 0xE0000001, 0xE3800008, 0xE585000C, 0xE3070530,
    0xEB0000E5, 0xE596000C, 0xE30886A0, 0xE3408001, 0xE3800001, 0xE586000C, 0xE1A00008,
    0xEB0000DE, 0xE596000C, 0xE30297C0, 0xE3409009, 0xE3C00010, 0xE586000C, 0xE1A00009,
    0xEB0000D7, 0xE1A00005, 0xE3A01000, 0xE3A02006, 0xE3A03004, 0xE3A04000, 0xEB0000DE,
    0xE1A00009, 0xEB0000CF, 0xE1A00005, 0xE3A01001, 0xE3A02000, 0xE3A0301C, 0xEB0000D7,
    0xE1A00005, 0xE3A01000, 0xE3A02006, 0xE3A03007, 0xEB0000D2, 0xE1A00005, 0xE3A01001,
    0xE3A02007, 0xE3A03000, 0xEB0000CD, 0xE1A00005, 0xE3A01000, 0xE3A0200A, 0xE3A030AB,
    0xEB0000C8, 0xE1A00005, 0xE3A01001, 0xE3A02011, 0xE3A03040, 0xEB0000C3, 0xE1A00005,
    0xE3A01001, 0xE3A02010, 0xE3A03041, 0xEB0000BE, 0xE596000C, 0xE3C00C02, 0xE586000C,
    0xE1A00009, 0xEB0000AC, 0xE5960008, 0xE380003F, 0xE5860008, 0xE30E0A60, 0xEB0000A7,
    0xE5960008, 0xE3C00A33, 0xE5860008, 0xE30E0A60, 0xEB0000A2, 0xE59F0274, 0xE3A02000,
    0xE3A0301C, 0xE5901000, 0xE3C11031, 0xE5801000, 0xE59F0260, 0xE3A01000, 0xE5804000,
    0xE1A00005, 0xEB0000A4, 0xE1A00005, 0xE3A01000, 0xE3A02007, 0xE3A03000, 0xEB00009F,
    0xE1A00005, 0xE3A01000, 0xE3A02011, 0xE3A03040, 0xEB00009A, 0xE596000C, 0xE3C00C01,
    0xE586000C, 0xE1A00009, 0xEB000088, 0xE59600D8, 0xE3800008, 0xE58600D8, 0xE3070530,
    0xEB000083, 0xE59600D8, 0xE3800001, 0xE58600D8, 0xE30E0A60, 0xEB00007E, 0xE59600D8,
    0xE309A3E0, 0xE340A004, 0xE3C00010, 0xE58600D8, 0xE1A0000A, 0xEB000077, 0xE5960000,
    0xE3800061, 0xE5860000, 0xE3070530, 0xEB000072, 0xE5960000, 0xE3C00A01, 0xE5860000,
    0xE30E0A60, 0xEB00006D, 0xE3000000, 0xE3A01001, 0xE34F098A, 0xEB000087, 0xE5960000,
    0xE380001E, 0xE5860000, 0xE1A0000A, 0xEB000064, 0xE59F0184, 0xE3004000, 0xE3424310,
    0xE3841702, 0xE5804000, 0xE5801004, 0xE5150118, 0xE2007B06, 0xE3570B02, 0x1595001C,
    0x13800020, 0x1585001C, 0xE596000C, 0xE3800004, 0xE586000C, 0xE1A00008, 0xEB000053,
    0xE596000C, 0xE3C00040, 0xE586000C, 0xE1A00008, 0xEB00004E, 0xE2855004, 0xE3A01000,
    0xE3A02006, 0xE3A03004, 0xE1A00005, 0xEB000055, 0xE3010A80, 0xE3400006, 0xEB000045,
    0xE1A00005, 0xE3A01000, 0xE3A02000, 0xE3A0301C, 0xEB00004D, 0xE1A00005, 0xE3A01000,
    0xE3A02005, 0xE3A03092, 0xEB000048, 0xE1A00005, 0xE3A01000, 0xE3A02006, 0xE3A03006,
    0xEB000043, 0xE1A00005, 0xE3A01000, 0xE3A0200A, 0xE3A030AB, 0xEB00003E, 0xE1A00005,
    0xE3A01000, 0xE3A02007, 0xE3A03000, 0xEB000039, 0xE1A00005, 0xE3A01000, 0xE3A02011,
    0xE3A03047, 0xEB000034, 0xE596000C, 0xE3C00B01, 0xE586000C, 0xE1A00009, 0xEB000022,
    0xE5960000, 0xE3800861, 0xE5860000, 0xE3070530, 0xEB00001D, 0xE5960000, 0xE3C00201,
    0xE5860000, 0xE30E0A60, 0xEB000018, 0xE2470B02, 0xE16F0F10, 0xE1A012A0, 0xE3000000,
    0xE34F098B, 0xEB000030, 0xE5960000, 0xE380081E, 0xE5860000, 0xE1A0000A, 0xEB00000D,
    0xE59F002C, 0xE2841702, 0xE5804000, 0xE5801004, 0xE3A00000, 0xF57FF04F, 0xE24BD01C,
    0xE8BD8FF0, 0xF8A220B0, 0xF8A20120, 0xF9890010, 0xF9880004, 0xF98AC108, 0xF98BC108,
    0xE92D4C00, 0xE28DB004, 0xE3A01000, 0xE58D1000, 0xE59D1000, 0xE1510000, 0x2A000003,
    0xE320F000, 0xE59D1000, 0xE2811001, 0xEAFFFFF7, 0xE1A0D00B, 0xE8BD8800, 0xE92D4C70,
    0xE28DB010, 0xE1A04000, 0xE1830402, 0xE1805801, 0xE3A00F7D, 0xE385660A, 0xE5846000,
    0xEBFFFFE9, 0xE385060E, 0xE5840000, 0xE3A00F7D, 0xEBFFFFE5, 0xE5846000, 0xE3A00E7D,
    0xE8BD4C70, 0xEAFFFFE1, 0xE92D4800, 0xE1A0B00D, 0xE3A02CC2, 0xE1A03000, 0xE7B32002,
    0xE1A0C000, 0xE3510000, 0xE3C22161, 0xE5832000, 0xE30C2110, 0xE3A03001, 0xE7BC2002,
    0xE7CD2613, 0xE58C2000, 0x08BD8800, 0xE30C12C0, 0xE30F2FE9, 0xE7B01001, 0xE34F2FFD,
    0xE0011002, 0xE3811012, 0xE5801000, 0xE8BD8800,
];

const RTK_TSP_STUB_03000600: &[u32] = &[
    0xE92D48F0, 0xE24DD020, 0xE3030848, 0xE3021EB9, 0xE0810000, 0xE58D001C, 0xE3000384,
    0xE59F4094, 0xE3400010, 0xE28028D1, 0xE58D2018, 0xE3032748, 0xE0812002, 0xE28D3008,
    0xE58D2014, 0xE280260D, 0xE8A30007, 0xE12FFF34, 0xE28450F4, 0xE3A07006, 0xE3A00003,
    0xE3A0106E, 0xE3A02051, 0xE3A03001, 0xE28D6018, 0xE1CD60F0, 0xE12FFF35, 0xE3A00003,
    0xE3A0106E, 0xE3A02051, 0xE3A03001, 0xE28D6010, 0xE1CD60F0, 0xE12FFF35, 0xE3A00003,
    0xE3A0106E, 0xE3A02051, 0xE3A03001, 0xE28D6008, 0xE1CD60F0, 0xE12FFF35, 0xE2840018,
    0xE12FFF30, 0xE3A00000, 0xE28DD020, 0xE8BD88F0, 0x00C3BE74,
];

#[derive(Debug, Clone)]
#[allow(dead_code)]
pub struct LoadedPayload {
    pub usb_name: String,
    pub bytes: usize,
    pub sha256: String,
    pub usb_crc32: u32,
    pub fastboot_path: PathBuf,
    pub layout: BootLayout,
}

pub fn make_frame(ftype: u8, seq: u8, payload: &[u8]) -> Vec<u8> {
    let mut body = Vec::with_capacity(3 + payload.len() + 2);
    body.push(ftype);
    body.push(seq);
    body.push(!seq);
    body.extend_from_slice(payload);
    let crc = crc16_hisi(&body);
    body.extend_from_slice(&crc.to_be_bytes());
    body
}

pub fn make_head_req(size: u32, addr: u32) -> Vec<u8> {
    let mut p = [0u8; 9];
    p[0] = 1;
    p[1..5].copy_from_slice(&size.to_be_bytes());
    p[5..9].copy_from_slice(&addr.to_be_bytes());
    make_frame(FRAME_HEAD, 0, &p)
}

pub fn make_type_req_fastboot_download() -> Vec<u8> {
    let mut p = [0u8; 9];
    p[0] = 1;
    p[1..5].copy_from_slice(&1u32.to_be_bytes());
    p[5..9].copy_from_slice(&0u32.to_be_bytes());
    make_frame(FRAME_TYPE, 0, &p)
}

pub fn make_board_req() -> Vec<u8> {
    let mut p = [0u8; 9];
    p[0] = 1;
    make_frame(FRAME_BOARD, 0, &p)
}

pub fn validate_bootargs(val: &str) -> Result<(), String> {
    if val.is_empty()
        || !val.chars().all(|c| {
            c.is_ascii_alphanumeric() || matches!(c, '_' | '.' | ',' | ':' | '=' | '/' | '+' | ' ' | '-')
        })
    {
        return Err("bootargs에 허용되지 않은 문자가 포함되어 있습니다.".into());
    }
    let tokens: Vec<&str> = val.split_whitespace().collect();
    let mut seen_keys = std::collections::BTreeSet::new();
    for t in &tokens {
        let k = t.split('=').next().unwrap_or("");
        if !seen_keys.insert(k) {
            return Err("중복된 bootargs 키는 허용되지 않습니다.".into());
        }
        if k == "root" || k == "init" {
            return Err("내장 플래시 보호를 위해 root=/init= 커맨드라인은 거부됩니다.".into());
        }
    }
    for req in [
        "mem=1983M",
        "rdinit=/init",
        "androidboot.hardware=bigfish",
        "androidboot.fstab_suffix=bigfish_liveusb",
    ] {
        if !tokens.contains(&req) {
            return Err(format!("필수 Live-USB 격리 인자 누락: {}", req));
        }
    }
    Ok(())
}

pub fn validate_command_usb2hs(cmd: &str) -> Result<(), String> {
    if cmd.chars().any(|c| matches!(c, '\r' | '\n' | '\0' | '\t' | '|' | '&' | '$' | '`' | '<' | '>' | '\\' | '"' | '\'')) {
        return Err("허용되지 않은 U-Boot 제어 문자가 포함되어 있습니다.".into());
    }
    let parts: Vec<&str> = cmd.split("; ").collect();
    if parts.len() > 1 && !parts.iter().all(|p| p.starts_with("mw.l ")) {
        return Err("세미콜론 배치는 승인된 RAM 워드 쓰기(mw.l)에만 허용됩니다.".into());
    }
    for part in parts {
        if let Some(rest) = part.strip_prefix("mw.l ") {
            let toks: Vec<&str> = rest.split_whitespace().collect();
            if toks.len() != 2 || !toks[0].starts_with("0x") || !toks[1].starts_with("0x") {
                return Err(format!("잘못된 mw.l 구문: {}", part));
            }
            let addr = u64::from_str_radix(&toks[0][2..], 16).map_err(|_| "주소 파싱 실패")?;
            let val = u64::from_str_radix(&toks[1][2..], 16).map_err(|_| "값 파싱 실패")?;
            let ok_addr = addr == 0x00C17664
                || addr == (USB_LOAD_ADDR as u64 + 16)
                || addr == 0xF8A80010
                || (0x02000000..0x02000148).contains(&addr)
                || (0x02EB0148..0x02EB4000).contains(&addr)
                || (0x03000000..0x03000800).contains(&addr);
            if val > 0xFFFF_FFFF || (addr % 4) != 0 || !ok_addr {
                return Err(format!("승인되지 않은 RAM 주소 쓰기 차단: {}", part));
            }
            continue;
        }
        if let Some(ba) = part.strip_prefix("setenv bootargs ") {
            validate_bootargs(ba)?;
            continue;
        }
        if matches!(
            part,
            "version"
                | "usb reset"
                | "usb stop"
                | "usb stop force"
                | "setenv bootargs_2G mem=1983M"
                | "go 0x02000000"
                | "go 0x02000100"
                | "go 0x03000000"
                | "go 0x03000100"
                | "go 0x03000600"
                | "md.l 0xf8001000 16"
                | "md.l 0x01000010 1"
                | "md.l 0xf8a220b8 2"
                | "md.l 0xf8a80010 1"
                | "md.l 0xf8a2012c 1"
                | "md.l 0xf9890010 1"
                | "md.l 0xf98ac110 1"
                | "md.l 0xf98bc110 1"
                | "fdt print /chosen"
                | "fdt rm /soc@f0000000 dma-ranges"
                | "fdt set /soc@f0000000/usb@98a0000 phys-names inno combo"
                | "fdt set /soc@f0000000/usb@98b0000 phys-names inno"
                | "fdt set /soc@f0000000/mmc@9830000 status disabled"
                | "fdt set /soc@f0000000/ir@8001000 status disabled"
                | "fdt print /soc@f0000000/mmc@9830000"
                | "fdt print /soc@f0000000/ir@8001000"
                | "fatls usb 0:1"
                | "fatls usb 1:1"
                | "bootm 0x01000000"
        ) {
            continue;
        }
        if matches!(
            part,
            "fdt rm /soc@f0000000/usb@9880000 phys"
                | "fdt rm /soc@f0000000/usb@9880000 phy-names"
                | "fdt rm /soc@f0000000/usb@9890000 phys"
                | "fdt rm /soc@f0000000/usb@9890000 phy-names"
                | "fdt rm /soc@f0000000/usb@98a0000 phys"
                | "fdt rm /soc@f0000000/usb@98a0000 phy-names"
                | "fdt rm /soc@f0000000/usb@98b0000 phys"
                | "fdt rm /soc@f0000000/usb@98b0000 phy-names"
        ) {
            continue;
        }
        if part.starts_with("fatload usb 0:1 0x01000000 ")
            || part.starts_with("fatload usb 1:1 0x01000000 ")
            || part.starts_with("crc32 0x01000000 0x")
            || part.starts_with("fdt addr 0x")
            || part.starts_with("fdt chosen 0x")
        {
            continue;
        }
        return Err(format!("RAM 전용 안전 프로토콜 외 명령 차단: {}", part));
    }
    Ok(())
}

pub fn build_xhead_xcmd(cmd: &str) -> Result<(Vec<u8>, Vec<u8>), String> {
    validate_command_usb2hs(cmd)?;
    let b = cmd.as_bytes();
    if b.len() + 3 >= 1024 {
        return Err("U-Boot 명령 길이가 1024B 버퍼를 초과합니다.".into());
    }
    let xh_body = [XHEAD, ((b.len() >> 8) & 0xFF) as u8, (b.len() & 0xFF) as u8];
    let mut xh = xh_body.to_vec();
    xh.extend_from_slice(&crc16_hisi(&xh_body).to_be_bytes());

    let mut xc_body = Vec::with_capacity(1 + b.len() + 2);
    xc_body.push(XCMD);
    xc_body.extend_from_slice(b);
    let crc = crc16_hisi(&xc_body);
    xc_body.extend_from_slice(&crc.to_be_bytes());
    Ok((xh, xc_body))
}

pub fn load_candidate_payload(
    cand_dir: &Path,
    image_name: &str,
) -> Result<LoadedPayload, String> {
    let manifest_name = if image_name.contains("panfrost") {
        "LAUNCH_MANIFEST_PANFROST.json"
    } else {
        "LAUNCH_MANIFEST.json"
    };
    let mp = cand_dir.join(manifest_name);
    let txt = fs::read_to_string(&mp)
        .map_err(|e| format!("{} 읽기 실패: {}", mp.display(), e))?;
    let m: Value = serde_json::from_str(&txt).map_err(|e| e.to_string())?;
    if m["schema"].as_i64() != Some(1) {
        return Err("지원하지 않는 LAUNCH_MANIFEST 스키마".into());
    }
    let fb_rel = m["fastboot"]["path"].as_str().unwrap_or("");
    let fb_path = cand_dir.join(fb_rel);
    let fb = fs::read(&fb_path).map_err(|e| e.to_string())?;
    let fb_sha = sha256_bytes(&fb);
    if fb.len() != STOCK_FASTBOOT_BYTES || fb_sha != STOCK_FASTBOOT_SHA256 {
        return Err(format!("fastboot.bin 서명 무결성 불일치 ({})", fb_sha));
    }

    let boot = &m["boot_image"];
    if boot["usb_name"].as_str() != Some(image_name) {
        return Err("매니페스트 usb_name 불일치".into());
    }
    let img_path = cand_dir.join(boot["path"].as_str().unwrap_or(""));
    let data = fs::read(&img_path).map_err(|e| e.to_string())?;
    if data.len() > MAX_BOOT_BYTES
        || Some(data.len() as u64) != boot["bytes"].as_u64()
        || Some(sha256_bytes(&data).as_str()) != boot["sha256"].as_str()
    {
        return Err(format!("부트 이미지({}) SHA-256/크기 검증 실패", image_name));
    }
    let layout = parse_boot_layout(&data)?;
    let crc = crc32_bytes(&data);
    let expected_crc = boot["usb_crc32"].as_str().unwrap_or("");
    if expected_crc != format!("{:08x}", crc) {
        return Err("매니페스트 usb_crc32 불일치".into());
    }
    Ok(LoadedPayload {
        usb_name: image_name.to_string(),
        bytes: data.len(),
        sha256: sha256_bytes(&data),
        usb_crc32: crc,
        fastboot_path: fb_path,
        layout,
    })
}

pub fn run_protocol_selftest() -> Result<(), String> {
    let h0 = make_head_req(0, 0);
    if hex_encode(&h0) != "fe00ff010000000000000000b8a0" || h0.contains(&ACK) {
        return Err("BootROM HEAD(0,0) 프레임 검증 실패".into());
    }
    let t0 = make_type_req_fastboot_download();
    if hex_encode(&t0[..12]) != "bd00ff010000000100000000" {
        return Err("BootROM TYPE 프레임 검증 실패".into());
    }
    validate_bootargs(DEFAULT_LIVEUSB_BOOTARGS)?;
    for bad in [
        "sf write 0x1000000 0 0x1000",
        "mmc write 0 0x1000000 0 10",
        "saveenv",
        "otp write",
    ] {
        if build_xhead_xcmd(bad).is_ok() {
            return Err(format!("안전 차단기 누락: {}", bad));
        }
    }
    Ok(())
}

pub fn detect_serial_ports() -> Vec<(String, String)> {
    #[cfg(target_os = "macos")]
    {
        let ignore = [
            "bluetooth",
            "wlan-debug",
            "debug-console",
            "iphone",
            "ipad",
            "airpods",
        ];
        let mut usb_first = Vec::new();
        let mut others = Vec::new();
        if let Ok(entries) = fs::read_dir("/dev") {
            let mut names: Vec<String> = entries
                .filter_map(|e| e.ok().map(|x| x.file_name().to_string_lossy().into_owned()))
                .filter(|n| n.starts_with("cu."))
                .collect();
            names.sort();
            for n in names {
                let low = n.to_ascii_lowercase();
                if ignore.iter().any(|tok| low.contains(tok)) {
                    continue;
                }
                let full = format!("/dev/{}", n);
                if ["usbserial", "wchusbserial", "slab_usbtouart", "usbmodem"]
                    .iter()
                    .any(|k| low.contains(k))
                {
                    usb_first.push((full, "macOS USB-UART".to_string()));
                } else {
                    others.push((full, "macOS Serial".to_string()));
                }
            }
        }
        usb_first.extend(others);
        usb_first
    }

    #[cfg(target_os = "linux")]
    {
        let mut ports = Vec::new();
        if let Ok(entries) = fs::read_dir("/dev") {
            let mut names: Vec<String> = entries
                .filter_map(|e| e.ok().map(|x| x.file_name().to_string_lossy().into_owned()))
                .filter(|n| n.starts_with("ttyUSB") || n.starts_with("ttyACM"))
                .collect();
            names.sort();
            for n in names {
                ports.push((format!("/dev/{}", n), "Linux USB-UART".to_string()));
            }
        }
        ports
    }

    #[cfg(windows)]
    {
        win32_serial::list_ports()
    }
}

trait RawSerial {
    fn purge(&mut self);
    fn write_all_bytes(&mut self, data: &[u8]) -> Result<(), String>;
    fn drain(&mut self);
    fn read_avail(&mut self, max_len: usize) -> Result<Vec<u8>, String>;
}

#[cfg(unix)]
struct PosixSerial {
    fd: i32,
}

#[cfg(unix)]
impl PosixSerial {
    fn open(port: &str, baud: u32) -> Result<Self, String> {
        let actual_port = if cfg!(target_os = "macos") && port.starts_with("/dev/tty.") {
            let alt = format!("/dev/cu.{}", &port["/dev/tty.".len()..]);
            if Path::new(&alt).exists() {
                alt
            } else {
                port.to_string()
            }
        } else {
            port.to_string()
        };
        let c_path = std::ffi::CString::new(actual_port.as_str()).map_err(|_| "잘못된 포트 경로")?;
        let fd = unsafe {
            libc::open(
                c_path.as_ptr(),
                libc::O_RDWR | libc::O_NOCTTY | libc::O_NONBLOCK,
            )
        };
        if fd < 0 {
            return Err(format!(
                "시리얼 포트 {} 열기 실패 ({}). 다른 터미널이 점유 중인지 확인해 주세요.",
                actual_port,
                std::io::Error::last_os_error()
            ));
        }

        #[cfg(target_os = "macos")]
        let tiocexcl: libc::c_ulong = 0x2000_740D;
        #[cfg(target_os = "linux")]
        let tiocexcl: libc::c_ulong = 0x540C;

        unsafe {
            if libc::ioctl(fd, tiocexcl) < 0 {
                let err = std::io::Error::last_os_error();
                if err.raw_os_error() == Some(libc::EBUSY) {
                    libc::close(fd);
                    return Err(format!(
                        "시리얼 포트 {} 가 이미 다른 프로그램에서 사용 중입니다 (EBUSY).",
                        actual_port
                    ));
                }
            }
        }

        let mut tio: libc::termios = unsafe { std::mem::zeroed() };
        if unsafe { libc::tcgetattr(fd, &mut tio) } < 0 {
            unsafe { libc::close(fd); }
            return Err("tcgetattr 실패".into());
        }
        tio.c_iflag = 0;
        tio.c_oflag = 0;
        tio.c_cflag = libc::CS8 | libc::CREAD | libc::CLOCAL;
        tio.c_lflag = 0;
        tio.c_cc[libc::VMIN] = 0;
        tio.c_cc[libc::VTIME] = 0;

        let bspeed: libc::speed_t = match baud {
            9600 => libc::B9600,
            19200 => libc::B19200,
            38400 => libc::B38400,
            57600 => libc::B57600,
            230400 => libc::B230400,
            _ => libc::B115200,
        };
        unsafe {
            libc::cfsetispeed(&mut tio, bspeed);
            libc::cfsetospeed(&mut tio, bspeed);
            if libc::tcsetattr(fd, libc::TCSANOW, &tio) < 0 {
                libc::close(fd);
                return Err("tcsetattr 실패".into());
            }
        }

        #[cfg(target_os = "macos")]
        let tiocmbic: libc::c_ulong = 0x8004_746B;
        #[cfg(target_os = "linux")]
        let tiocmbic: libc::c_ulong = 0x5417;

        let bits: libc::c_int = 0x0002 | 0x0004; // TIOCM_DTR | TIOCM_RTS
        unsafe {
            let _ = libc::ioctl(fd, tiocmbic, &bits);
            let _ = libc::tcflush(fd, libc::TCIOFLUSH);
        }
        Ok(Self { fd })
    }
}

#[cfg(unix)]
impl Drop for PosixSerial {
    fn drop(&mut self) {
        if self.fd >= 0 {
            unsafe {
                libc::close(self.fd);
            }
            self.fd = -1;
        }
    }
}

#[cfg(unix)]
impl RawSerial for PosixSerial {
    fn purge(&mut self) {
        unsafe {
            let _ = libc::tcflush(self.fd, libc::TCIOFLUSH);
        }
    }

    fn write_all_bytes(&mut self, data: &[u8]) -> Result<(), String> {
        let mut total = 0usize;
        let deadline = Instant::now() + Duration::from_secs(2);
        while total < data.len() {
            if Instant::now() >= deadline {
                return Err("시리얼 포트 쓰기 시간 초과".into());
            }
            let n = unsafe {
                libc::write(
                    self.fd,
                    data[total..].as_ptr() as *const _,
                    data.len() - total,
                )
            };
            if n > 0 {
                total += n as usize;
            } else {
                let err = std::io::Error::last_os_error();
                if matches!(
                    err.raw_os_error(),
                    Some(libc::EAGAIN) | Some(libc::EINTR)
                ) {
                    std::thread::sleep(Duration::from_millis(2));
                } else {
                    return Err(format!("시리얼 쓰기 오류: {}", err));
                }
            }
        }
        Ok(())
    }

    fn drain(&mut self) {
        unsafe {
            let _ = libc::tcdrain(self.fd);
        }
    }

    fn read_avail(&mut self, max_len: usize) -> Result<Vec<u8>, String> {
        let mut buf = vec![0u8; max_len];
        let n = unsafe { libc::read(self.fd, buf.as_mut_ptr() as *mut _, max_len) };
        if n > 0 {
            buf.truncate(n as usize);
            Ok(buf)
        } else if n == 0 {
            Ok(Vec::new())
        } else {
            let err = std::io::Error::last_os_error();
            if matches!(
                err.raw_os_error(),
                Some(libc::EAGAIN) | Some(libc::EINTR)
            ) {
                Ok(Vec::new())
            } else {
                Err(format!("시리얼 읽기 오류: {}", err))
            }
        }
    }
}

#[cfg(windows)]
mod win32_serial {
    use super::RawSerial;
    use std::ptr::{null, null_mut};
    use windows_sys::Win32::Devices::Communication::{
        ClearCommBreak, EscapeCommFunction, GetCommState, PurgeComm, SetCommState,
        SetCommTimeouts, SetupComm, CLRDTR, CLRRTS, COMMTIMEOUTS, DCB, PURGE_RXABORT,
        PURGE_RXCLEAR, PURGE_TXABORT, PURGE_TXCLEAR,
    };
    use windows_sys::Win32::Foundation::{CloseHandle, GetLastError, HANDLE, INVALID_HANDLE_VALUE};
    use windows_sys::Win32::Storage::FileSystem::{
        CreateFileW, ReadFile, WriteFile, OPEN_EXISTING,
    };
    use windows_sys::Win32::System::Registry::{
        RegCloseKey, RegEnumValueW, RegOpenKeyExW, HKEY, HKEY_LOCAL_MACHINE, KEY_READ,
    };

    const GENERIC_READ: u32 = 0x80000000;
    const GENERIC_WRITE: u32 = 0x40000000;

    fn to_wide(s: &str) -> Vec<u16> {
        s.encode_utf16().chain(std::iter::once(0)).collect()
    }

    pub fn list_ports() -> Vec<(String, String)> {
        let mut ports = Vec::new();
        let subkey = to_wide("HARDWARE\\DEVICEMAP\\SERIALCOMM");
        let mut hkey: HKEY = null_mut();
        let rc = unsafe { RegOpenKeyExW(HKEY_LOCAL_MACHINE, subkey.as_ptr(), 0, KEY_READ, &mut hkey) };
        if rc != 0 {
            return ports;
        }
        let mut idx: u32 = 0;
        loop {
            let mut val_name = [0u16; 256];
            let mut val_len = val_name.len() as u32;
            let mut data = [0u16; 256];
            let mut data_bytes = (data.len() * 2) as u32;
            let mut vtype = 0u32;
            let st = unsafe {
                RegEnumValueW(
                    hkey,
                    idx,
                    val_name.as_mut_ptr(),
                    &mut val_len,
                    null(),
                    &mut vtype,
                    data.as_mut_ptr() as *mut u8,
                    &mut data_bytes,
                )
            };
            if st != 0 {
                break;
            }
            let d_u16_len = (data_bytes as usize) / 2;
            let d_end = data[..d_u16_len]
                .iter()
                .position(|&c| c == 0)
                .unwrap_or(d_u16_len);
            let port_name = String::from_utf16_lossy(&data[..d_end]).trim().to_string();
            let dev_desc = String::from_utf16_lossy(&val_name[..val_len as usize])
                .trim()
                .to_string();
            if port_name.to_ascii_uppercase().starts_with("COM") {
                ports.push((port_name, dev_desc));
            }
            idx += 1;
        }
        unsafe {
            RegCloseKey(hkey);
        }
        ports.sort_by_key(|(p, _)| {
            p[3..].parse::<u32>().unwrap_or(999)
        });
        ports
    }

    pub struct Win32Serial {
        handle: HANDLE,
    }

    impl Win32Serial {
        pub fn open(port: &str, baud: u32) -> Result<Self, String> {
            let dev = if port.starts_with("\\\\.\\") {
                port.to_string()
            } else {
                format!("\\\\.\\{}", port)
            };
            let wide = to_wide(&dev);
            let h = unsafe {
                CreateFileW(
                    wide.as_ptr(),
                    GENERIC_READ | GENERIC_WRITE,
                    0,
                    null(),
                    OPEN_EXISTING,
                    0,
                    null_mut(),
                )
            };
            if h == INVALID_HANDLE_VALUE || h.is_null() {
                let err = unsafe { GetLastError() };
                return Err(format!(
                    "시리얼 포트 {} 열기 실패 (WinError {}). 다른 프로그램(PuTTY 등)이 점유 중이면 닫아 주세요.",
                    port, err
                ));
            }
            unsafe {
                let _ = ClearCommBreak(h);
                let _ = EscapeCommFunction(h, CLRDTR);
                let _ = EscapeCommFunction(h, CLRRTS);
                let _ = SetupComm(h, 65536, 65536);
            }
            let mut dcb: DCB = unsafe { std::mem::zeroed() };
            dcb.DCBlength = std::mem::size_of::<DCB>() as u32;
            if unsafe { GetCommState(h, &mut dcb) } == 0 {
                unsafe { CloseHandle(h); }
                return Err("GetCommState 실패".into());
            }
            dcb.BaudRate = baud;
            dcb._bitfield = 0x0001; // fBinary = 1, no flow control
            dcb.ByteSize = 8;
            dcb.Parity = 0;
            dcb.StopBits = 0;
            if unsafe { SetCommState(h, &dcb) } == 0 {
                unsafe { CloseHandle(h); }
                return Err("SetCommState 실패".into());
            }
            let ct = COMMTIMEOUTS {
                ReadIntervalTimeout: 0xFFFF_FFFF,
                ReadTotalTimeoutMultiplier: 0,
                ReadTotalTimeoutConstant: 0,
                WriteTotalTimeoutMultiplier: 0,
                WriteTotalTimeoutConstant: 1000,
            };
            if unsafe { SetCommTimeouts(h, &ct) } == 0 {
                unsafe { CloseHandle(h); }
                return Err("SetCommTimeouts 실패".into());
            }
            let mut s = Self { handle: h };
            s.purge();
            Ok(s)
        }
    }

    impl Drop for Win32Serial {
        fn drop(&mut self) {
            if !self.handle.is_null() && self.handle != INVALID_HANDLE_VALUE {
                unsafe {
                    CloseHandle(self.handle);
                }
                self.handle = null_mut();
            }
        }
    }

    impl RawSerial for Win32Serial {
        fn purge(&mut self) {
            unsafe {
                let _ = PurgeComm(
                    self.handle,
                    PURGE_RXABORT | PURGE_RXCLEAR | PURGE_TXABORT | PURGE_TXCLEAR,
                );
            }
        }

        fn write_all_bytes(&mut self, data: &[u8]) -> Result<(), String> {
            let mut written: u32 = 0;
            let ok = unsafe {
                WriteFile(
                    self.handle,
                    data.as_ptr(),
                    data.len() as u32,
                    &mut written,
                    null_mut(),
                )
            };
            if ok == 0 || (written as usize) != data.len() {
                return Err("시리얼 포트 쓰기 실패".into());
            }
            Ok(())
        }

        fn drain(&mut self) {}

        fn read_avail(&mut self, max_len: usize) -> Result<Vec<u8>, String> {
            let mut buf = vec![0u8; max_len];
            let mut got: u32 = 0;
            let ok = unsafe {
                ReadFile(
                    self.handle,
                    buf.as_mut_ptr(),
                    max_len as u32,
                    &mut got,
                    null_mut(),
                )
            };
            if ok == 0 {
                return Err("시리얼 포트 읽기 실패".into());
            }
            buf.truncate(got as usize);
            Ok(buf)
        }
    }
}

fn open_serial_box(port: &str, baud: u32) -> Result<Box<dyn RawSerial>, String> {
    #[cfg(unix)]
    {
        Ok(Box::new(PosixSerial::open(port, baud)?))
    }
    #[cfg(windows)]
    {
        Ok(Box::new(win32_serial::Win32Serial::open(port, baud)?))
    }
}

fn log_msg(fp: &mut File, msg: &str) {
    let secs = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs();
    let h = (secs / 3600) % 24;
    let m = (secs / 60) % 60;
    let s = secs % 60;
    let line = format!("[{:02}:{:02}:{:02}] {}", h, m, s, msg);
    println!("{}", line);
    let _ = writeln!(fp, "{}", line);
    let _ = fp.flush();
}

fn control_ack(rx: &[u8], transmitted: &[u8]) -> Result<Option<u8>, String> {
    if rx.is_empty() {
        return Ok(None);
    }
    if rx.starts_with(transmitted) {
        return Err("시리얼 루프백/에코 신호 감지 — TX/RX 배선 단락 여부를 확인해 주세요.".into());
    }
    if transmitted.starts_with(rx) {
        return Ok(None);
    }
    if rx[0] == ACK || rx[0] == NAK {
        return Ok(Some(rx[0]));
    }
    Err("ACK 이전 예기치 않은 시리얼 응답 수신; 안전을 위해 재전송을 중단합니다.".into())
}

fn send_and_expect(
    ser: &mut dyn RawSerial,
    fp: &mut File,
    frame: &[u8],
    reply_type: Option<u8>,
    seq: u8,
    timeout_s: f64,
    retransmit_s: f64,
) -> Result<Option<Vec<u8>>, String> {
    let deadline = Instant::now() + Duration::from_secs_f64(timeout_s);
    let mut rx: Vec<u8> = Vec::new();
    let mut next_tx = Instant::now();
    while Instant::now() < deadline {
        let now = Instant::now();
        if now >= next_tx {
            ser.write_all_bytes(frame)?;
            next_tx = now + Duration::from_secs_f64(retransmit_s);
        }
        let chunk = ser.read_avail(1024)?;
        if chunk.is_empty() {
            std::thread::sleep(Duration::from_micros(500));
            continue;
        }
        rx.extend_from_slice(&chunk);
        if rx.len() > 65536 {
            return Err("시리얼 수신 버퍼 상한 초과".into());
        }
        match reply_type {
            None => match control_ack(&rx, frame)? {
                Some(ACK) => return Ok(Some(rx)),
                Some(NAK) => {
                    rx.clear();
                    next_tx = Instant::now();
                }
                _ => {}
            },
            Some(rt) => {
                if rx.windows(frame.len()).any(|w| w == frame) {
                    return Err("기기가 아닌 에코 패킷이 수신되었습니다.".into());
                }
                let hdr = [rt, seq];
                if rt == FRAME_TYPE {
                    let mut off = 0usize;
                    while off + 15 <= rx.len() {
                        if let Some(rel) = rx[off..].windows(2).position(|w| w == hdr) {
                            let idx = off + rel;
                            if idx + 15 <= rx.len() {
                                let sub = &rx[idx..idx + 15];
                                let crc_got = u16::from_be_bytes([sub[12], sub[13]]);
                                if sub[14] == ACK && crc16_hisi(&sub[..12]) == crc_got {
                                    if sub[2] != 0x00 && sub[2] != (!seq) {
                                        return Err("잘못된 TYPE 응답 상태".into());
                                    }
                                    return Ok(Some(sub[2..12].to_vec()));
                                }
                            }
                            off = idx + 1;
                        } else {
                            break;
                        }
                    }
                    continue;
                }
                if let Some(idx) = rx.windows(2).rposition(|w| w == hdr) {
                    if *rx.last().unwrap_or(&0) == ACK && rx.len() - idx >= 7 {
                        let sub = &rx[idx..rx.len() - 1];
                        let crc_got = u16::from_be_bytes([sub[sub.len() - 2], sub[sub.len() - 1]]);
                        if crc16_hisi(&sub[..sub.len() - 2]) == crc_got {
                            return Ok(Some(sub[2..sub.len() - 2].to_vec()));
                        }
                    }
                }
            }
        }
    }
    log_msg(
        fp,
        &format!(
            "[!] 응답 대기 시간 초과 (type={:?}, rx={})",
            reply_type,
            hex_encode(&rx)
        ),
    );
    Ok(None)
}

fn verify_type_reply(payload: &[u8]) -> Result<(), String> {
    if payload.len() != 10 || (payload[0] != 0x00 && payload[0] != 0xFF) {
        return Err("BootROM TYPE 응답 길이/상태 오류".into());
    }
    let kind = payload[1];
    let ver = u32::from_be_bytes([payload[2], payload[3], payload[4], payload[5]]);
    let chip = u32::from_be_bytes([payload[6], payload[7], payload[8], payload[9]]);
    if (kind, ver, chip) != (0x08, 1, 0x37980200) {
        return Err("BootROM TYPE이 CT1105-SB(Hi3798CV200) 프로필과 다릅니다.".into());
    }
    Ok(())
}

fn send_region_usb2hs(
    ser: &mut dyn RawSerial,
    fp: &mut File,
    addr: u32,
    data: &[u8],
    name: &str,
) -> Result<bool, String> {
    let size = data.len();
    log_msg(
        fp,
        &format!("[*] {} 전송 중: addr={:#x}, size={} B...", name, addr, size),
    );
    if send_and_expect(ser, fp, &make_head_req(size as u32, addr), None, 0, 3.0, 0.25)?.is_none() {
        log_msg(fp, &format!("[!] {}: HEAD 응답 없음", name));
        return Ok(false);
    }
    let n = (size + 1023) / 1024;
    let t0 = Instant::now();
    for i in 0..n {
        let part = &data[i * 1024..((i + 1) * 1024).min(size)];
        let seq = ((i + 1) & 0xFF) as u8;
        let dframe = make_frame(FRAME_DATA, seq, part);
        if send_and_expect(ser, fp, &dframe, None, seq, 3.0, 0.30)?.is_none() {
            log_msg(fp, &format!("[!] {}: DATA 청크 {}/{} 실패", name, i + 1, n));
            return Ok(false);
        }
        if n > 15 && ((i + 1) % 50 == 0 || i + 1 == n) {
            let el = t0.elapsed().as_secs_f64().max(0.01);
            let kbps = ((i + 1).min(n) * 1024) as f64 / 1024.0 / el;
            log_msg(
                fp,
                &format!(
                    "    -> {}: {}/{} 청크 ({:5.1}%, {:4.1} KB/s)",
                    name,
                    i + 1,
                    n,
                    ((i + 1) as f64) * 100.0 / (n as f64),
                    kbps
                ),
            );
        }
    }
    let tail_seq = ((n + 1) & 0xFF) as u8;
    let tframe = make_frame(FRAME_TAIL, tail_seq, &[]);
    if send_and_expect(ser, fp, &tframe, None, tail_seq, 3.0, 0.25)?.is_none() {
        log_msg(fp, &format!("[!] {}: TAIL 실패", name));
        return Ok(false);
    }
    log_msg(fp, &format!("[+] {} 전송 완료!", name));

    if name.starts_with("3/3") {
        std::thread::sleep(Duration::from_millis(750));
        let mut quiet_since = Instant::now();
        let deadline = quiet_since + Duration::from_secs(3);
        while Instant::now() < deadline {
            let chunk = ser.read_avail(4096)?;
            if !chunk.is_empty() {
                quiet_since = Instant::now();
            } else if quiet_since.elapsed() >= Duration::from_millis(500) {
                break;
            } else {
                std::thread::sleep(Duration::from_millis(20));
            }
        }
        ser.purge();
    }
    Ok(true)
}

fn find_eot_marker(buf: &[u8]) -> Option<(bool, usize)> {
    let text = String::from_utf8_lossy(buf);
    for (marker, is_ok) in [("[EOT](OK)", true), ("[EOT](ERROR)", false)] {
        if let Some(pos) = text.find(marker) {
            if pos == 0 || text.as_bytes()[pos - 1] == b'\n' {
                let after = &text[pos + marker.len()..];
                if after.starts_with("\r\n") || after.starts_with('\n') {
                    let end_off = pos
                        + marker.len()
                        + if after.starts_with("\r\n") { 2 } else { 1 };
                    return Some((is_ok, end_off));
                }
            }
        }
    }
    None
}

fn run_xcmd(
    ser: &mut dyn RawSerial,
    fp: &mut File,
    cmd: &str,
    wait_eot: bool,
    timeout_s: f64,
    echo: bool,
) -> Result<(bool, String), String> {
    let (xh, xc) = build_xhead_xcmd(cmd)?;
    let hdr = format!("\n>>> {}\n", cmd);
    let _ = fp.write_all(hdr.as_bytes());
    let _ = fp.flush();
    if echo {
        print!("{}", hdr);
        let _ = std::io::stdout().flush();
    }

    let mut rx_xh = Vec::new();
    let deadline_xh = Instant::now() + Duration::from_secs(3);
    let mut next_tx = Instant::now();
    let mut xh_ok = false;
    while Instant::now() < deadline_xh {
        let now = Instant::now();
        if now >= next_tx {
            ser.write_all_bytes(&xh)?;
            next_tx = now + Duration::from_millis(250);
        }
        let c = ser.read_avail(1024)?;
        if !c.is_empty() {
            rx_xh.extend_from_slice(&c);
            match control_ack(&rx_xh, &xh)? {
                Some(ACK) => {
                    if rx_xh != [ACK] {
                        return Err("예기치 않은 XHEAD 잔여 바이트 감지".into());
                    }
                    xh_ok = true;
                    break;
                }
                Some(NAK) => {
                    rx_xh.clear();
                    next_tx = Instant::now();
                }
                _ => {}
            }
        } else {
            std::thread::sleep(Duration::from_millis(1));
        }
    }
    if !xh_ok {
        return Ok((false, String::new()));
    }

    let mut rx_xc = Vec::new();
    let deadline_xc = Instant::now() + Duration::from_secs(3);
    ser.write_all_bytes(&xc)?;
    let mut xc_ok = false;
    while Instant::now() < deadline_xc {
        let c = ser.read_avail(4096)?;
        if !c.is_empty() {
            rx_xc.extend_from_slice(&c);
            match control_ack(&rx_xc, &xc)? {
                Some(ACK) => {
                    xc_ok = true;
                    break;
                }
                Some(NAK) => return Ok((false, "XCMD rejected".into())),
                _ => {}
            }
        } else {
            std::thread::sleep(Duration::from_millis(1));
        }
    }
    if !xc_ok {
        return Ok((false, String::new()));
    }

    let mut tail: Vec<u8> = rx_xc[1..].to_vec();
    if !wait_eot {
        if !tail.is_empty() {
            let _ = fp.write_all(&tail);
            let _ = fp.flush();
            let clean: Vec<u8> = tail.iter().copied().filter(|&b| b != 0).collect();
            print!("{}", String::from_utf8_lossy(&clean));
            let _ = std::io::stdout().flush();
        }
        return Ok((true, String::new()));
    }

    let deadline = Instant::now() + Duration::from_secs_f64(timeout_s);
    while Instant::now() < deadline {
        if let Some((ok, _end_pos)) = find_eot_marker(&tail) {
            let clean: Vec<u8> = tail.iter().copied().filter(|&b| b != 0).collect();
            let txt = String::from_utf8_lossy(&clean).into_owned();
            let _ = fp.write_all(&tail);
            let _ = fp.flush();
            if echo {
                print!("{}", txt);
                let _ = std::io::stdout().flush();
            }
            return Ok((ok, txt));
        }
        let c = ser.read_avail(4096)?;
        if !c.is_empty() {
            tail.extend_from_slice(&c);
            if tail.len() > 1024 * 1024 {
                return Err("U-Boot 응답이 1 MiB를 초과했습니다.".into());
            }
        } else {
            std::thread::sleep(Duration::from_millis(2));
        }
    }
    let clean: Vec<u8> = tail.iter().copied().filter(|&b| b != 0).collect();
    let txt = String::from_utf8_lossy(&clean).into_owned();
    Ok((false, txt))
}

fn require_xcmd(
    ser: &mut dyn RawSerial,
    fp: &mut File,
    cmd: &str,
    timeout_s: f64,
    echo: bool,
) -> Result<String, String> {
    let (ok, out) = run_xcmd(ser, fp, cmd, true, timeout_s, echo)?;
    if !ok {
        return Err(format!("필수 U-Boot 단계 실패: {} (내장 플래시 보호를 위해 중단)", cmd));
    }
    Ok(out)
}

fn parse_md_words(output: &str, prefix_hex: &str) -> Vec<u32> {
    let pat = format!("{}:", prefix_hex.to_ascii_lowercase());
    for line in output.lines() {
        let low = line.trim().to_ascii_lowercase();
        if let Some(rest) = low.strip_prefix(&pat) {
            return rest
                .split_whitespace()
                .take_while(|tok| tok.len() == 8 && tok.chars().all(|c| c.is_ascii_hexdigit()))
                .filter_map(|tok| u32::from_str_radix(tok, 16).ok())
                .collect();
        }
    }
    Vec::new()
}

fn verify_fdt_disabled(output: &str) -> bool {
    output
        .lines()
        .any(|l| l.trim() == "status = \"disabled\";")
}

fn verify_chosen(output: &str, start: u32, end: u32, bootargs: &str) -> Result<(), String> {
    let want_ba = format!("bootargs = \"{}\";", bootargs);
    if !output.lines().any(|l| l.trim() == want_ba) {
        return Err("FDT /chosen bootargs 리드백 불일치".into());
    }
    for (name, expected) in [("linux,initrd-start", start), ("linux,initrd-end", end)] {
        let swapped = expected.swap_bytes();
        let mut matched = false;
        for line in output.lines() {
            let tr = line.trim();
            if let Some(rest) = tr.strip_prefix(name) {
                if let (Some(lt), Some(gt)) = (rest.find('<'), rest.find('>')) {
                    let cell = rest[lt + 1..gt].trim();
                    if let Some(hex_s) = cell.strip_prefix("0x").or_else(|| cell.strip_prefix("0X")) {
                        if let Ok(val) = u32::from_str_radix(hex_s, 16) {
                            if val == expected || val == swapped {
                                matched = true;
                            }
                        }
                    }
                }
            }
        }
        if !matched {
            return Err(format!("FDT {} 리드백 불일치", name));
        }
    }
    Ok(())
}

fn write_word_batches(
    ser: &mut dyn RawSerial,
    fp: &mut File,
    base_addr: u32,
    words: &[u32],
    batch_size: usize,
) -> Result<(), String> {
    for (chunk_idx, chunk) in words.chunks(batch_size).enumerate() {
        let off = chunk_idx * batch_size;
        let cmds: Vec<String> = chunk
            .iter()
            .enumerate()
            .map(|(i, &w)| format!("mw.l {:#010x} {:#010x}", base_addr + ((off + i) * 4) as u32, w))
            .collect();
        require_xcmd(ser, fp, &cmds.join("; "), 15.0, false)?;
    }
    Ok(())
}

pub fn run_coldboot(
    cand_dir: &Path,
    port_name: &str,
    image_name: &str,
    monitor_seconds: u64,
) -> Result<(), String> {
    run_protocol_selftest()?;
    validate_bootargs(DEFAULT_LIVEUSB_BOOTARGS)?;
    let payload = load_candidate_payload(cand_dir, image_name)?;
    let fb_bytes = fs::read(&payload.fastboot_path).map_err(|e| e.to_string())?;

    let log_dir = cand_dir.join("logs");
    fs::create_dir_all(&log_dir).map_err(|e| e.to_string())?;
    let epoch = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs();
    let log_path = log_dir.join(format!("uart-coldboot-{}.log", epoch));
    let mut fp = File::create(&log_path).map_err(|e| e.to_string())?;

    let mut ser = open_serial_box(port_name, BAUDRATE)?;
    let interrupt_frame = make_head_req(0, 0);
    let dtb_ram_addr = USB_LOAD_ADDR + (payload.layout.dtb_offset as u32);

    log_msg(&mut fp, "======================================================================");
    log_msg(&mut fp, " CT1105-SB 480Mbps 무플래싱(내장 쓰기 0 Byte) 콜드부트 엔진 (Rust)");
    log_msg(
        &mut fp,
        &format!(
            " - 포트: {} @ {} 8N1 | 이미지: {} (CRC32={:08x})",
            port_name, BAUDRATE, payload.usb_name, payload.usb_crc32
        ),
    );
    log_msg(
        &mut fp,
        " 👉 [지금 해주세요] Live-USB가 테이블 TV에 꽂혀 있는지 확인한 뒤, 테이블 TV 전원선을 꽂아주세요!",
    );
    log_msg(&mut fp, "======================================================================");

    let idle_gap = if cfg!(windows) {
        Duration::from_micros(4500)
    } else {
        Duration::from_micros(2200)
    };
    let capture_deadline = Instant::now() + Duration::from_secs(180);

    loop {
        let mut connected = false;
        let mut unpowered_hits = 0usize;
        let mut unpowered_logged = false;
        let mut spi_seen_at: Option<Instant> = None;
        let mut rx_ascii: Vec<u8> = Vec::new();

        while !connected {
            if Instant::now() >= capture_deadline {
                return Err("BootROM 포착 대기 시간(3분)이 초과되었습니다. 전원선을 확인 후 다시 실행해 주세요.".into());
            }
            ser.write_all_bytes(&interrupt_frame)?;
            ser.drain();
            let t_end = Instant::now() + idle_gap;
            while Instant::now() < t_end {
                let inc = ser.read_avail(512)?;
                if inc.is_empty() {
                    std::thread::sleep(Duration::from_micros(300));
                    continue;
                }
                if inc.contains(&ACK) && !inc.windows(3).any(|w| w == [0xFE, 0x00, 0xFF]) {
                    connected = true;
                    log_msg(
                        &mut fp,
                        &format!("[!!!] 기기 전원 감지 및 LibBootrom 진입 성공! (ACK={})", hex_encode(&inc)),
                    );
                    break;
                }
                if inc.windows(3).any(|w| w == [0xFE, 0x00, 0xFF]) {
                    if !unpowered_logged {
                        unpowered_logged = true;
                        log_msg(&mut fp, "[!] TX/RX 루프백 감지 — RX와 TX 배선이 서로 쇼트되지 않았는지 확인해 주세요.");
                    }
                    continue;
                }
                if inc.iter().all(|&b| b < 0x20 || b == 0x20 || b == 0x40) {
                    unpowered_hits += 1;
                    if unpowered_hits == 25 && !unpowered_logged {
                        unpowered_logged = true;
                        log_msg(&mut fp, "[*] 테이블 TV 전원 분리 상태 확인됨 (UART 연결 정상) — 이제 전원을 꽂아 주세요!");
                    }
                }
                if inc.iter().any(|&b| b >= 0x20) {
                    rx_ascii.extend_from_slice(&inc);
                    if rx_ascii.len() > 2048 {
                        let drain_n = rx_ascii.len() - 1024;
                        rx_ascii.drain(..drain_n);
                    }
                    let s = String::from_utf8_lossy(&rx_ascii);
                    if spi_seen_at.is_none()
                        && (s.contains("Bootrom")
                            || s.contains("Boot Media")
                            || s.contains("Decrypt auxiliary"))
                    {
                        spi_seen_at = Some(Instant::now());
                    }
                }
            }
            if !connected {
                if let Some(t_spi) = spi_seen_at {
                    if t_spi.elapsed() >= Duration::from_millis(350) {
                        log_msg(
                            &mut fp,
                            "[!] 순정 SPI 부팅 진행이 감지되었습니다 — 전원을 뽑고 3초 기다린 뒤 다시 꽂아 주세요!",
                        );
                        spi_seen_at = None;
                        unpowered_hits = 0;
                        unpowered_logged = false;
                        rx_ascii.clear();
                    }
                }
            }
        }

        std::thread::sleep(Duration::from_millis(30));
        ser.purge();

        let Some(type_reply) = send_and_expect(
            &mut *ser,
            &mut fp,
            &make_type_req_fastboot_download(),
            Some(FRAME_TYPE),
            0,
            3.0,
            0.20,
        )?
        else {
            log_msg(&mut fp, "[*] 전원 인가 초기 노이즈 감지 — 계속 대기합니다...");
            ser.purge();
            continue;
        };
        verify_type_reply(&type_reply)?;
        log_msg(&mut fp, "[+] Hi3798CV200 하드웨어 프로필 일치 확인 완료.");

        let _ = send_and_expect(
            &mut *ser,
            &mut fp,
            &make_board_req(),
            Some(FRAME_BOARD),
            0,
            3.0,
            0.20,
        )?;
        std::thread::sleep(Duration::from_millis(20));
        ser.purge();

        if !send_region_usb2hs(
            &mut *ser,
            &mut fp,
            0x0,
            &fb_bytes[0x0000..0x3000],
            "1/3 HEAD+Param+TableTV.reg",
        )? {
            return Err("1/3 HEAD/Param 전송 실패".into());
        }
        if !send_region_usb2hs(
            &mut *ser,
            &mut fp,
            0x3000,
            &fb_bytes[0x3000..0x6400],
            "2/3 Auxcode (DDR4 트레이닝)",
        )? {
            return Err("2/3 Auxcode 전송 실패".into());
        }
        std::thread::sleep(Duration::from_millis(550));
        let _ = ser.read_avail(8192)?;
        ser.purge();

        if !send_region_usb2hs(
            &mut *ser,
            &mut fp,
            0x0,
            &fb_bytes[0x0000..0x49400],
            "3/3 순정 서명 fastboot.bin (RAM 전용)",
        )? {
            return Err("3/3 fastboot.bin RAM 전송 실패".into());
        }
        break;
    }

    std::thread::sleep(Duration::from_millis(450));
    ser.purge();

    log_msg(&mut fp, "[*] RAM 전용 U-Boot 활성화 및 11.6인치 1920x1080 화면 점등 중...");
    require_xcmd(&mut *ser, &mut fp, "mw.l 0x00c17664 0xea000001", 10.0, false)?;
    for (idx, &w) in LCD_INIT_WORDS.iter().enumerate() {
        require_xcmd(
            &mut *ser,
            &mut fp,
            &format!("mw.l {:#010x} {:#010x}", 0x02000100 + (idx as u32) * 4, w),
            10.0,
            false,
        )?;
    }
    for (idx, &w) in CACHE_SYNC_WORDS.iter().enumerate() {
        require_xcmd(
            &mut *ser,
            &mut fp,
            &format!("mw.l {:#010x} {:#010x}", 0x02000000 + (idx as u32) * 4, w),
            10.0,
            false,
        )?;
    }
    require_xcmd(&mut *ser, &mut fp, "go 0x02000000", 10.0, false)?;
    require_xcmd(&mut *ser, &mut fp, "version", 10.0, true)?;
    require_xcmd(&mut *ser, &mut fp, "md.l 0xf8001000 16", 10.0, false)?;
    require_xcmd(&mut *ser, &mut fp, "go 0x02000100", 12.0, true)?;

    // USB payload load & CRC32 verify
    require_xcmd(&mut *ser, &mut fp, "usb reset", 20.0, true)?;
    let mut found_usb = Vec::new();
    for dev in ["0:1", "1:1"] {
        let (ok, out) = run_xcmd(&mut *ser, &mut fp, &format!("fatls usb {}", dev), true, 8.0, true)?;
        if ok {
            for line in out.lines() {
                let toks: Vec<&str> = line.trim().split_whitespace().collect();
                if toks.len() == 2 && toks[1].eq_ignore_ascii_case(&payload.usb_name) {
                    if let Ok(sz) = toks[0].parse::<usize>() {
                        if sz == payload.bytes {
                            found_usb.push(dev);
                        }
                    }
                }
            }
        }
    }
    if found_usb.len() != 1 {
        return Err("테이블 TV에 꽂힌 Live-USB 파티션(CT1105BOOT)을 찾지 못했습니다. USB가 기기에 꽂혀 있는지 확인해 주세요.".into());
    }

    let load_cmd = format!(
        "fatload usb {} {:#010x} {} {:#x}",
        found_usb[0], USB_LOAD_ADDR, payload.usb_name, payload.bytes
    );
    let load_out = require_xcmd(&mut *ser, &mut fp, &load_cmd, 45.0, true)?;
    let want_read = format!("{} bytes read", payload.bytes);
    if !load_out.contains(&want_read) {
        return Err("USB 부트 이미지 로드 바이트 수가 일치하지 않습니다.".into());
    }

    let crc_out = require_xcmd(
        &mut *ser,
        &mut fp,
        &format!("crc32 {:#010x} {:#x}", USB_LOAD_ADDR, payload.bytes),
        30.0,
        true,
    )?;
    let want_crc_tail = format!("==> {:08x}", payload.usb_crc32);
    if !crc_out.to_ascii_lowercase().contains(&want_crc_tail) {
        return Err("USB RAM 적재 이미지의 CRC32 해시가 로컬 원본과 일치하지 않습니다.".into());
    }

    // Stop USB & verify reset bits
    let (stop_ok, stop_out) = run_xcmd(&mut *ser, &mut fp, "usb stop", true, 5.0, true)?;
    if !stop_ok {
        if stop_out.contains("usbkbd still using USB") {
            require_xcmd(&mut *ser, &mut fp, "usb stop force", 5.0, true)?;
        } else {
            return Err("U-Boot usb stop 단계 실패".into());
        }
    }
    let crg_stop = parse_md_words(
        &require_xcmd(&mut *ser, &mut fp, "md.l 0xf8a220b8 2", 5.0, false)?,
        "f8a220b8",
    );
    if crg_stop.len() < 2
        || crg_stop[0] == 0xFFFF_FFFF
        || (crg_stop[0] & 0x13000) != 0x13000
        || (crg_stop[1] & 0x210) != 0x210
    {
        return Err("USB 컨트롤러 리셋 비트 검증 실패".into());
    }

    // Initial FDT setup & eMMC hardware isolation
    require_xcmd(
        &mut *ser,
        &mut fp,
        &format!("setenv bootargs {}", DEFAULT_LIVEUSB_BOOTARGS),
        5.0,
        false,
    )?;
    require_xcmd(&mut *ser, &mut fp, "setenv bootargs_2G mem=1983M", 5.0, false)?;
    require_xcmd(
        &mut *ser,
        &mut fp,
        &format!("fdt addr {:#010x} 0x5000", dtb_ram_addr),
        5.0,
        false,
    )?;
    require_xcmd(
        &mut *ser,
        &mut fp,
        "fdt set /soc@f0000000/mmc@9830000 status disabled",
        5.0,
        false,
    )?;
    if !verify_fdt_disabled(&require_xcmd(
        &mut *ser,
        &mut fp,
        "fdt print /soc@f0000000/mmc@9830000",
        5.0,
        false,
    )?) {
        return Err("내장 eMMC 비활성화(disabled) FDT 검증 실패".into());
    }
    require_xcmd(
        &mut *ser,
        &mut fp,
        &format!(
            "fdt chosen {:#010x} {:#010x}",
            payload.layout.initrd_start, payload.layout.initrd_end
        ),
        5.0,
        false,
    )?;

    // USB2 480 Mbps High-Speed + RTD2313E + SEC_CFG unlock calibration
    log_msg(
        &mut fp,
        "[*] USB 2.0 480Mbps 고속 보정 + 리모컨/백라이트 언락 + 내장 eMMC 격리 재검증 중...",
    );
    write_word_batches(&mut *ser, &mut fp, 0x03000000, CACHE_SYNC_03000000, 20)?;
    write_word_batches(&mut *ser, &mut fp, 0x03000100, USB_HS_STUB_03000100, 20)?;
    write_word_batches(&mut *ser, &mut fp, 0x03000600, RTK_TSP_STUB_03000600, 20)?;

    require_xcmd(&mut *ser, &mut fp, "go 0x03000000", 5.0, false)?;
    require_xcmd(&mut *ser, &mut fp, "go 0x03000600", 5.0, false)?;
    require_xcmd(&mut *ser, &mut fp, "go 0x03000100", 8.0, false)?;

    require_xcmd(&mut *ser, &mut fp, "mw.l 0xf8a80010 0xfff9ffff", 5.0, false)?;
    let sec_w = parse_md_words(
        &require_xcmd(&mut *ser, &mut fp, "md.l 0xf8a80010 1", 5.0, false)?,
        "f8a80010",
    );
    if sec_w.first().copied() != Some(0xFFF9_FFFF) {
        return Err("SEC_CFG 0xf8a80010 언락 리드백 불일치".into());
    }

    let crg_hs = parse_md_words(
        &require_xcmd(&mut *ser, &mut fp, "md.l 0xf8a220b8 2", 5.0, false)?,
        "f8a220b8",
    );
    if crg_hs.len() < 2 || (crg_hs[0] & 0x3303F) != 0x0003F || (crg_hs[1] & 0x755) != 0x005 {
        return Err("USB2HS 보정 후 CRG46/47 상태 불일치".into());
    }
    let mux_w = parse_md_words(
        &require_xcmd(&mut *ser, &mut fp, "md.l 0xf8a2012c 1", 5.0, false)?,
        "f8a2012c",
    );
    if mux_w.first().map(|v| v & 0x209) != Some(0x8) {
        return Err("PERI_USB3 Host 먹스 상태 불일치".into());
    }
    let ehci_w = parse_md_words(
        &require_xcmd(&mut *ser, &mut fp, "md.l 0xf9890010 1", 5.0, false)?,
        "f9890010",
    );
    if ehci_w.first().map(|v| v & 0x1) != Some(0) {
        return Err("EHCI USBCMD.RS 정지 상태 불일치".into());
    }
    for addr in ["0xf98ac110", "0xf98bc110"] {
        let gw = parse_md_words(
            &require_xcmd(&mut *ser, &mut fp, &format!("md.l {} 1", addr), 5.0, false)?,
            &addr[2..],
        );
        if gw.first().map(|v| (v >> 12) & 0x3) != Some(0x1) {
            return Err(format!("DWC3 GCTL ({}) Host 모드 불일치", addr));
        }
    }

    let _ = run_xcmd(&mut *ser, &mut fp, "fdt rm /soc@f0000000 dma-ranges", true, 5.0, false)?;
    for unit in ["9880000", "9890000", "98a0000", "98b0000"] {
        for prop in ["phys", "phy-names"] {
            let _ = run_xcmd(
                &mut *ser,
                &mut fp,
                &format!("fdt rm /soc@f0000000/usb@{} {}", unit, prop),
                true,
                5.0,
                false,
            )?;
        }
    }
    require_xcmd(
        &mut *ser,
        &mut fp,
        "fdt set /soc@f0000000/usb@98a0000 phys-names inno combo",
        5.0,
        false,
    )?;
    require_xcmd(
        &mut *ser,
        &mut fp,
        "fdt set /soc@f0000000/usb@98b0000 phys-names inno",
        5.0,
        false,
    )?;

    if !verify_fdt_disabled(&require_xcmd(
        &mut *ser,
        &mut fp,
        "fdt print /soc@f0000000/mmc@9830000",
        5.0,
        false,
    )?) {
        return Err("FDT 수정 후 내장 eMMC 격리(disabled) 재검증 실패".into());
    }
    let chosen_out = require_xcmd(&mut *ser, &mut fp, "fdt print /chosen", 5.0, false)?;
    verify_chosen(
        &chosen_out,
        payload.layout.initrd_start,
        payload.layout.initrd_end,
        DEFAULT_LIVEUSB_BOOTARGS,
    )?;
    log_msg(
        &mut fp,
        "[+] 내장 플래시 0 Byte 쓰기 격리 및 480Mbps 고속 부팅 준비 완료! Linux 6.12.96 + LineageOS 23.2를 시작합니다...",
    );

    let (bm_ok, _) = run_xcmd(
        &mut *ser,
        &mut fp,
        &format!("bootm {:#010x}", USB_LOAD_ADDR),
        false,
        5.0,
        true,
    )?;
    if !bm_ok {
        return Err("bootm 핸드오프 전송 실패".into());
    }

    if monitor_seconds == 0 {
        return Ok(());
    }

    log_msg(
        &mut fp,
        "🚀 커널 진입 성공! 약 60~80초 후 11.6인치 화면에 Android 16 TV 홈 화면이 나타납니다...",
    );
    let mon_deadline = Instant::now() + Duration::from_secs(monitor_seconds);
    let mut recent_log = String::new();
    while Instant::now() < mon_deadline {
        let d = ser.read_avail(4096)?;
        if !d.is_empty() {
            let _ = fp.write_all(&d);
            let _ = fp.flush();
            let clean: Vec<u8> = d.iter().copied().filter(|&b| b != 0).collect();
            let s = String::from_utf8_lossy(&clean);
            print!("{}", s);
            let _ = std::io::stdout().flush();
            recent_log.push_str(&s);
            if recent_log.len() > 8192 {
                let keep_from = recent_log.len() - 4096;
                recent_log = recent_log.split_off(keep_from);
            }
            if recent_log.contains("ct1105-boot") || recent_log.contains("sys.boot_completed=1") {
                println!("\n\n🎉 축하합니다! LineageOS 23.2 (Android 16 TV) 부팅이 완료되었습니다!");
                println!("   이제 시리얼 케이블을 그대로 두거나 창을 닫으셔도 됩니다.");
                return Ok(());
            }
        } else {
            std::thread::sleep(Duration::from_millis(10));
        }
    }
    Ok(())
}
