use crate::crypto::{parse_sha256_text, sha256_file};
use std::collections::BTreeMap;
use std::fs::{self, File, OpenOptions};
use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::Duration;

pub const DEFAULT_RELEASE_TAG: &str = "v0.33-liveusb";
pub const EXTRACTOR_APK_NAME: &str = "SmartFactory.apk";
pub const BASE_BUNDLE_NAME: &str = "ct1105-lineage-23.2-opensource-base-v0.33.tar.gz";

const UPSTREAM_LINUX_FW_BASE: &str =
    "https://git.kernel.org/pub/scm/linux/kernel/git/firmware/linux-firmware.git/plain";

const UPSTREAM_ATH10K_FILES: &[(&str, &str)] = &[
    ("ath10k/QCA6174/hw3.0/board-2.bin", "ath10k/QCA6174/hw3.0/board-2.bin"),
    ("ath10k/QCA6174/hw3.0/firmware-6.bin", "ath10k/QCA6174/hw3.0/firmware-6.bin"),
    ("regulatory.db", "regulatory.db"),
    ("regulatory.db.p7s", "regulatory.db.p7s"),
];

pub fn release_base_url() -> String {
    if let Ok(custom) = std::env::var("CT1105_RELEASE_BASE_URL") {
        if !custom.trim().is_empty() {
            return custom.trim_end_matches('/').to_string();
        }
    }
    let tag = std::env::var("CT1105_RELEASE_TAG")
        .ok()
        .filter(|s| !s.trim().is_empty())
        .unwrap_or_else(|| DEFAULT_RELEASE_TAG.to_string());
    format!(
        "https://github.com/dasjjl-svg/KT_TABLE_TV/releases/download/{}",
        tag
    )
}

fn fetch_text_url(url: &str) -> Result<String, String> {
    let agent = ureq::AgentBuilder::new()
        .timeout_connect(Duration::from_secs(20))
        .timeout_read(Duration::from_secs(30))
        .build();
    match agent
        .get(url)
        .set("User-Agent", "KT_TABLE_TV-OneClick/0.33")
        .call()
    {
        Ok(resp) => resp
            .into_string()
            .map_err(|e| format!("텍스트 응답 읽기 실패 ({}): {}", url, e)),
        Err(ureq_err) => {
            // Automatic OS curl fallback for corporate TLS inspection proxies
            let curl_bin = if cfg!(windows) { "curl.exe" } else { "curl" };
            let out = Command::new(curl_bin)
                .args(["-fsSL", "--connect-timeout", "20", url])
                .output()
                .map_err(|_| format!("다운로드 실패 ({}): {}", url, ureq_err))?;
            if !out.status.success() {
                return Err(format!("다운로드 실패 ({}): {}", url, ureq_err));
            }
            Ok(String::from_utf8_lossy(&out.stdout).into_owned())
        }
    }
}

fn download_via_ureq(url: &str, part: &Path, mut existing: u64) -> Result<(), String> {
    let agent = ureq::AgentBuilder::new()
        .timeout_connect(Duration::from_secs(25))
        .timeout_read(Duration::from_secs(120))
        .build();
    let mut req = agent.get(url).set("User-Agent", "KT_TABLE_TV-OneClick/0.33");
    if existing > 0 {
        req = req.set("Range", &format!("bytes={}-", existing));
    }
    let resp = match req.call() {
        Ok(r) => r,
        Err(ureq::Error::Status(416, _)) if part.is_file() => {
            let _ = fs::remove_file(part);
            return download_via_ureq(url, part, 0);
        }
        Err(e) => return Err(format!("{}", e)),
    };
    let status = resp.status();
    let mut out = if existing > 0 && status == 206 {
        OpenOptions::new()
            .create(true)
            .append(true)
            .open(part)
            .map_err(|e| e.to_string())?
    } else {
        existing = 0;
        File::create(part).map_err(|e| e.to_string())?
    };

    let content_len = resp
        .header("Content-Length")
        .and_then(|s| s.parse::<u64>().ok())
        .unwrap_or(0);
    let total = if content_len > 0 {
        existing + content_len
    } else {
        0
    };

    let mut reader = resp.into_reader();
    let mut buf = vec![0u8; 1 << 20];
    let mut done = existing;
    let mut last_pct: i64 = -1;
    loop {
        let n = reader.read(&mut buf).map_err(|e| e.to_string())?;
        if n == 0 {
            break;
        }
        out.write_all(&buf[..n]).map_err(|e| e.to_string())?;
        done += n as u64;
        if total > 0 {
            let pct = ((done * 100) / total) as i64;
            if pct != last_pct && (pct % 2 == 0 || done == total) {
                print!(
                    "\r  진행률: {:3}% ({:.1} / {:.1} MiB)",
                    pct,
                    done as f64 / (1024.0 * 1024.0),
                    total as f64 / (1024.0 * 1024.0)
                );
                let _ = std::io::stdout().flush();
                last_pct = pct;
            }
        }
    }
    out.flush().map_err(|e| e.to_string())?;
    if total > 0 {
        println!();
    }
    Ok(())
}

fn download_via_os_curl(url: &str, part: &Path) -> Result<(), String> {
    let curl_bin = if cfg!(windows) { "curl.exe" } else { "curl" };
    let status = Command::new(curl_bin)
        .args(["-fL", "--retry", "3", "-C", "-", "-o"])
        .arg(part)
        .arg(url)
        .status()
        .map_err(|e| format!("curl 실행 실패: {}", e))?;
    if !status.success() {
        return Err(format!("curl 다운로드 실패 (코드 {:?})", status.code()));
    }
    Ok(())
}

pub fn download_file(
    url: &str,
    dest: &Path,
    expected_sha256: Option<&str>,
    label: &str,
) -> Result<PathBuf, String> {
    if let Some(parent) = dest.parent() {
        fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    }
    if dest.is_file() {
        if let Some(exp) = expected_sha256 {
            if let Ok(actual) = sha256_file(dest) {
                if actual == exp {
                    println!(
                        "[캐시 사용] {} (SHA-256 검증 완료)",
                        dest.file_name().unwrap_or_default().to_string_lossy()
                    );
                    return Ok(dest.to_path_buf());
                }
            }
        }
    }

    let mut part_os = dest.as_os_str().to_os_string();
    part_os.push(".part");
    let part = PathBuf::from(part_os);
    let existing = fs::metadata(&part).map(|m| m.len()).unwrap_or(0);

    let title = if label.is_empty() {
        dest.file_name().unwrap_or_default().to_string_lossy().into_owned()
    } else {
        label.to_string()
    };
    println!("[다운로드] {}\n  URL: {}", title, url);

    if let Err(err) = download_via_ureq(url, &part, existing) {
        println!("  [재시도] 시스템 다운로더(curl)로 전환합니다 ({})...", err);
        download_via_os_curl(url, &part)?;
    }

    if let Some(exp) = expected_sha256 {
        let actual = sha256_file(&part).map_err(|e| e.to_string())?;
        if actual != exp {
            let _ = fs::remove_file(&part);
            return Err(format!(
                "{} SHA-256 무결성 불일치 (기대값 {}..., 실제 {}...)",
                title,
                &exp[..16.min(exp.len())],
                &actual[..16.min(actual.len())]
            ));
        }
    }

    if dest.exists() {
        let _ = fs::remove_file(dest);
    }
    fs::rename(&part, dest).map_err(|e| format!("다운로드 파일 저장 실패: {}", e))?;
    Ok(dest.to_path_buf())
}

pub fn fetch_release_asset(asset_name: &str, cache_dir: &Path) -> Result<PathBuf, String> {
    let base = release_base_url();
    let sha_url = format!("{}/{}.sha256", base, asset_name);
    let sha_txt = fetch_text_url(&sha_url)?;
    let expected = parse_sha256_text(&sha_txt)?;
    let asset_url = format!("{}/{}", base, asset_name);
    download_file(&asset_url, &cache_dir.join(asset_name), Some(&expected), asset_name)
}

pub fn fetch_upstream_wifi_firmware(
    fw_cache_dir: &Path,
    offline: bool,
) -> BTreeMap<String, Vec<u8>> {
    let _ = fs::create_dir_all(fw_cache_dir);
    let mut collected = BTreeMap::new();
    for &(remote_rel, local_rel) in UPSTREAM_ATH10K_FILES {
        let cached = fw_cache_dir.join(local_rel);
        if let Ok(meta) = fs::metadata(&cached) {
            if meta.is_file() && meta.len() > 0 {
                if let Ok(bytes) = fs::read(&cached) {
                    collected.insert(local_rel.to_string(), bytes);
                    continue;
                }
            }
        }
        if offline {
            continue;
        }
        let url = format!("{}/{}", UPSTREAM_LINUX_FW_BASE, remote_rel);
        let label = format!("linux-firmware/{}", remote_rel);
        match download_file(&url, &cached, None, &label) {
            Ok(_) => {
                if let Ok(bytes) = fs::read(&cached) {
                    collected.insert(local_rel.to_string(), bytes);
                }
            }
            Err(e) => {
                println!(
                    "[안내] 공식 linux-firmware ({}) 다운로드 건너뜀 ({}) — 유선랜은 정상 동작합니다.",
                    remote_rel, e
                );
            }
        }
    }
    collected
}
