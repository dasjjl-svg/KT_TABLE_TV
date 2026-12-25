mod bootimg;
mod crypto;
mod diskimg;
mod download;
mod stock;
mod uart;
mod usb;

use crate::crypto::{sha256_bytes, sha256_file};
use crate::diskimg::{assemble_liveusb_image, build_dos_mbr, build_fat32_partition, DISK_ID, PARTITIONS};
use crate::download::{
    fetch_release_asset, fetch_upstream_wifi_firmware, BASE_BUNDLE_NAME, EXTRACTOR_APK_NAME,
};
use crate::stock::{import_or_extract_stock_inputs, verify_stock_inputs_dir};
use crate::uart::{detect_serial_ports, load_candidate_payload, run_coldboot, run_protocol_selftest};
use crate::usb::{
    flash_image_to_usb_disk, list_mounted_usb_volumes, list_physical_usb_disks,
    open_folder_in_file_manager,
};
use flate2::read::GzDecoder;
use std::fs;
use std::io::{self, Write};
use std::path::{Path, PathBuf};
use std::time::Duration;
use tar::Archive;

fn setup_console() {
    #[cfg(windows)]
    unsafe {
        use windows_sys::Win32::System::Console::{
            GetConsoleMode, GetStdHandle, SetConsoleCP, SetConsoleMode, SetConsoleOutputCP,
            ENABLE_VIRTUAL_TERMINAL_PROCESSING, STD_OUTPUT_HANDLE,
        };
        let _ = SetConsoleOutputCP(65001);
        let _ = SetConsoleCP(65001);
        let h = GetStdHandle(STD_OUTPUT_HANDLE);
        let mut mode: u32 = 0;
        if GetConsoleMode(h, &mut mode) != 0 {
            let _ = SetConsoleMode(h, mode | ENABLE_VIRTUAL_TERMINAL_PROCESSING);
        }
    }
}

#[cfg(target_os = "linux")]
fn ensure_linux_terminal_if_double_clicked() -> bool {
    if std::env::args().len() > 1 {
        return false;
    }
    let has_tty = unsafe { libc::isatty(0) == 1 };
    if has_tty || std::env::var("CT1105_IN_TERMINAL").is_ok() {
        return false;
    }
    let Ok(exe) = std::env::current_exe() else {
        return false;
    };
    let candidates: &[(&str, &[&str])] = &[
        ("x-terminal-emulator", &["-e"]),
        ("gnome-terminal", &["--"]),
        ("konsole", &["-e"]),
        ("xfce4-terminal", &["-x"]),
        ("mate-terminal", &["-x"]),
        ("xterm", &["-e"]),
    ];
    for &(term, flag) in candidates {
        let mut cmd = std::process::Command::new(term);
        cmd.env("CT1105_IN_TERMINAL", "1");
        cmd.args(flag).arg(&exe);
        if cmd.spawn().is_ok() {
            return true;
        }
    }
    false
}

fn resolve_workspace_root() -> PathBuf {
    if let Ok(custom) = std::env::var("CT1105_ONECLICK_HOME") {
        if !custom.trim().is_empty() {
            let p = PathBuf::from(custom);
            let _ = fs::create_dir_all(&p);
            return p;
        }
    }
    // If run inside the git repo, reuse ./runtime so existing users keep their cached stock-inputs
    if let Ok(cwd) = std::env::current_dir() {
        if cwd.join("scripts/lineage_oneclick.py").is_file() {
            return cwd;
        }
    }
    if let Ok(exe) = std::env::current_exe() {
        if let Some(exe_dir) = exe.parent() {
            // macOS AppTranslocation or /Applications bundle handling: if inside .app/Contents/MacOS, step outside .app
            let base_dir = if exe_dir.ends_with("Contents/MacOS") {
                exe_dir
                    .parent()
                    .and_then(|p| p.parent())
                    .and_then(|p| p.parent())
                    .unwrap_or(exe_dir)
            } else {
                exe_dir
            };
            let dir_str = base_dir.to_string_lossy();
            if !dir_str.contains("AppTranslocation") {
                let probe = base_dir.join("KT_TableTV_Data");
                if fs::create_dir_all(&probe).is_ok() {
                    let test_f = probe.join(".write_probe");
                    if fs::write(&test_f, b"ok").is_ok() {
                        let _ = fs::remove_file(&test_f);
                        return probe;
                    }
                }
            }
        }
    }
    let home = std::env::var("USERPROFILE")
        .or_else(|_| std::env::var("HOME"))
        .map(PathBuf::from)
        .unwrap_or_else(|_| PathBuf::from("."));
    let fallback = home.join("KT_TableTV_Data");
    let _ = fs::create_dir_all(&fallback);
    fallback
}

fn runtime_root(ws: &Path) -> PathBuf {
    if ws.join("scripts/lineage_oneclick.py").is_file() {
        ws.join("runtime")
    } else {
        ws.to_path_buf()
    }
}

fn read_line_trimmed(prompt: &str) -> String {
    if !prompt.is_empty() {
        print!("{}", prompt);
        let _ = io::stdout().flush();
    }
    let mut s = String::new();
    let _ = io::stdin().read_line(&mut s);
    s.trim().to_string()
}

fn pause_before_exit(msg: &str) {
    println!("\n{}", msg);
    let _ = read_line_trimmed("창을 닫으려면 [Enter] 키를 누르세요...");
}

fn extract_tar_gz_safely(tar_gz_path: &Path, out_parent: &Path, target_dir: &Path) -> Result<(), String> {
    if target_dir.exists() {
        fs::remove_dir_all(target_dir).map_err(|e| e.to_string())?;
    }
    fs::create_dir_all(out_parent).map_err(|e| e.to_string())?;
    let f = fs::File::open(tar_gz_path).map_err(|e| e.to_string())?;
    let gz = GzDecoder::new(f);
    let mut archive = Archive::new(gz);
    let mut top_prefix: Option<String> = None;

    for entry in archive.entries().map_err(|e| e.to_string())? {
        let mut entry = entry.map_err(|e| e.to_string())?;
        let rel = entry.path().map_err(|e| e.to_string())?.into_owned();
        if rel.is_absolute()
            || rel
                .components()
                .any(|c| matches!(c, std::path::Component::ParentDir))
        {
            return Err(format!("안전하지 않은 아카이브 경로 차단: {}", rel.display()));
        }
        if top_prefix.is_none() {
            if let Some(first) = rel.components().next() {
                top_prefix = Some(first.as_os_str().to_string_lossy().into_owned());
            }
        }
        entry
            .unpack_in(out_parent)
            .map_err(|e| format!("압축 해제 오류: {}", e))?;
    }

    if let Some(top) = top_prefix {
        let unpacked = out_parent.join(&top);
        if unpacked != target_dir && unpacked.is_dir() {
            fs::rename(&unpacked, target_dir).map_err(|e| e.to_string())?;
        }
    }
    Ok(())
}

fn step1_prepare_extractor(
    ws: &Path,
    extractor_apk_override: Option<&Path>,
    auto_wait_usb: bool,
    yes: bool,
) -> Result<(), String> {
    let rt = runtime_root(ws);
    let cache_dir = rt.join("release-cache");
    let apk_path = match extractor_apk_override {
        Some(p) => p.to_path_buf(),
        None => fetch_release_asset(EXTRACTOR_APK_NAME, &cache_dir)?,
    };

    let mut vols = list_mounted_usb_volumes(ws);
    if vols.is_empty() && auto_wait_usb {
        println!("\n👉 [USB 연결 대기] FAT32로 포맷된 일반 USB 메모리를 이 PC에 꽂아 주세요! (자동 감지 중...)");
        for _ in 0..180 {
            std::thread::sleep(Duration::from_secs(1));
            vols = list_mounted_usb_volumes(ws);
            if !vols.is_empty() {
                break;
            }
        }
    }
    if vols.is_empty() {
        println!(
            "\n[안내] 연결된 USB 메모리를 찾지 못했습니다.\n다운로드된 추출기 파일({})을 USB 최상위 폴더에 'SmartFactory.apk' 이름으로 복사해 주세요.",
            apk_path.display()
        );
        return Ok(());
    }

    println!("\n감지된 외장 USB 메모리:");
    for (idx, v) in vols.iter().enumerate() {
        println!("  [{}] {}  ({}, {} GB)", idx + 1, v.path.display(), v.label, v.size_gb);
    }
    let idx = if vols.len() == 1 && yes {
        0usize
    } else {
        let sel = read_line_trimmed("추출기를 복사할 USB 번호 [그냥 Enter = 1번]: ");
        let n = if sel.is_empty() {
            1usize
        } else {
            sel.parse::<usize>().map_err(|_| "올바른 USB 번호를 입력해 주세요.")?
        };
        if n == 0 || n > vols.len() {
            return Err("올바른 USB 번호를 선택해 주세요.".into());
        }
        n - 1
    };

    let dest_apk = vols[idx].path.join("SmartFactory.apk");
    let data = fs::read(&apk_path).map_err(|e| e.to_string())?;
    {
        let mut f = fs::File::create(&dest_apk).map_err(|e| e.to_string())?;
        f.write_all(&data).map_err(|e| e.to_string())?;
        f.sync_all().map_err(|e| e.to_string())?;
    }
    if sha256_file(&dest_apk).map_err(|e| e.to_string())? != sha256_bytes(&data) {
        return Err("USB 복사 후 SHA-256 검증에 실패했습니다.".into());
    }

    println!("\n✅ [1단계 완료] {} 복사 및 검증 완료! (포맷 없이 파일 1개만 추가됨)", dest_apk.display());
    println!("┌──────────────────────────────────────────────────────────────────────┐");
    println!("│ 이제 아래 순서대로 딱 1분만 진행해 주세요:                           │");
    println!("│  1) 이 USB를 빼서 전원이 꺼진 순정 기가지니 테이블 TV에 꽂고 켜세요. │");
    println!("│  2) 화면에 추출기가 뜨면 [① 개발자 옵션] → 'USB 디버깅' 켜기 → 뒤로  │");
    println!("│  3) [② 순정 부트파일 USB로 추출 시작]을 눌러 완료(약 1분)되면        │");
    println!("│     TV 전원을 끄고, 그 USB를 그대로 다시 이 PC에 꽂아 주세요!        │");
    println!("└──────────────────────────────────────────────────────────────────────┘");
    Ok(())
}

fn rescue_stock_from_any_usb(ws: &Path, stock_dir: &Path) -> Result<bool, String> {
    for v in list_mounted_usb_volumes(ws) {
        let usb_export = v.path.join("CT1105_STOCK_INPUTS");
        if usb_export.join("fastboot.bin").is_file() && usb_export.join("bl31.bin").is_file() {
            println!(
                "\n✅ USB({})에서 추출된 내 기기 순정 부트파일(CT1105_STOCK_INPUTS)을 발견했습니다! PC로 안전하게 백업합니다...",
                v.path.display()
            );
            import_or_extract_stock_inputs(&usb_export, stock_dir)?;
            return Ok(true);
        }
    }
    Ok(false)
}

#[allow(clippy::too_many_arguments)]
fn step2_make_and_flash_liveusb(
    ws: &Path,
    stock_override: Option<&Path>,
    bundle_override: Option<&Path>,
    output_override: Option<&Path>,
    adb_override: Option<&Path>,
    apks_override: Option<&Path>,
    offline: bool,
    no_flash: bool,
    include_angle: bool,
) -> Result<PathBuf, String> {
    let rt = runtime_root(ws);
    let stock_dir = rt.join("stock-inputs");
    let cache_dir = rt.join("release-cache");
    let fw_cache = rt.join("firmware-cache");
    let oneclick_dir = rt.join("lineage-oneclick");
    let extracted_base = oneclick_dir.join("base-v0.33");
    let candidate_out = output_override
        .map(Path::to_path_buf)
        .unwrap_or_else(|| oneclick_dir.join("candidate-liveusb"));

    if let Some(sd) = stock_override {
        println!("[1/4] 지정된 경로에서 순정 부트파일 가져오는 중: {}", sd.display());
        import_or_extract_stock_inputs(sd, &stock_dir)?;
    } else if !rescue_stock_from_any_usb(ws, &stock_dir)? {
        if verify_stock_inputs_dir(&stock_dir).is_ok() {
            println!("[1/4] PC에 백업된 내 기기 순정 부트파일({})을 사용합니다.", stock_dir.display());
        } else {
            return Err("추출된 순정 부트파일(fastboot.bin · bl31.bin)을 찾지 못했습니다.".into());
        }
    }

    println!("[2/4] 사전 빌드된 오픈소스 LineageOS 23.2 (Android 16 TV, v0.33) 베이스 번들 준비 중...");
    let tar_path = match bundle_override {
        Some(p) => p.to_path_buf(),
        None => fetch_release_asset(BASE_BUNDLE_NAME, &cache_dir)?,
    };
    if !extracted_base.join("BASE_BUNDLE_MANIFEST.json").is_file() {
        println!("  베이스 번들 압축 해제 중 (약 10~20초 소요)...");
        extract_tar_gz_safely(&tar_path, &oneclick_dir, &extracted_base)?;
    }

    println!("[3/4] 무선랜(QCA6174A) 공식 linux-firmware 확인 중...");
    let fw_files = fetch_upstream_wifi_firmware(&fw_cache, offline);

    let adb_cand = adb_override.map(Path::to_path_buf).unwrap_or_else(|| {
        let home = std::env::var("USERPROFILE")
            .or_else(|_| std::env::var("HOME"))
            .map(PathBuf::from)
            .unwrap_or_default();
        home.join(".android/adbkey.pub")
    });
    let adb_bytes = if adb_cand.is_file() {
        println!("  로컬 ADB 공개키 자동 등록: {}", adb_cand.display());
        fs::read(&adb_cand).ok()
    } else {
        None
    };

    let apks_dir = apks_override
        .map(Path::to_path_buf)
        .or_else(|| {
            let a = ws.join("my-apks");
            let b = ws.join("APKS");
            if a.is_dir() {
                Some(a)
            } else if b.is_dir() {
                Some(b)
            } else {
                None
            }
        });

    println!("[4/4] 내 기기 부트파일 합체 및 3.19 GB Live-USB 이미지 조립·무결성 검증 중...");
    let img_path = assemble_liveusb_image(
        &extracted_base,
        &stock_dir,
        &candidate_out,
        &fw_files,
        adb_bytes.as_deref(),
        apks_dir.as_deref(),
        include_angle,
    )?;

    if !no_flash {
        interactive_flash_usb(ws, &img_path)?;
    }
    Ok(candidate_out)
}

fn interactive_flash_usb(ws: &Path, img_path: &Path) -> Result<bool, String> {
    let mut disks = list_physical_usb_disks(ws);
    if disks.is_empty() {
        println!("\n👉 [USB 연결 대기] Live-USB로 만들 16GB 이상 USB 메모리를 PC에 꽂아 주세요! (15초간 자동 탐색, 건너뛰려면 기다리세요)");
        for _ in 0..15 {
            std::thread::sleep(Duration::from_secs(1));
            disks = list_physical_usb_disks(ws);
            if !disks.is_empty() {
                break;
            }
        }
    }
    if disks.is_empty() {
        println!(
            "\n[안내] 연결된 외장 USB 메모리를 찾지 못했습니다. 생성된 이미지 파일 위치:\n  {}",
            img_path.display()
        );
        return Ok(false);
    }

    println!("\n======================================================================");
    println!(" [Rufus 불필요] 외장 USB 메모리에 Live-USB 직접 굽기");
    println!("======================================================================");
    for (idx, d) in disks.iter().enumerate() {
        let mounts: Vec<String> = d
            .mounted_paths
            .iter()
            .map(|p| p.to_string_lossy().into_owned())
            .collect();
        let m_info = if mounts.is_empty() {
            String::new()
        } else {
            format!(" [마운트: {}]", mounts.join(", "))
        };
        println!(
            "  [{}] {}  ({}, {} GB){}",
            idx + 1,
            d.device_id,
            d.model,
            d.size_gb,
            m_info
        );
    }

    let sel = read_line_trimmed("\n구울 USB 번호를 입력하세요 [그냥 Enter = 1번, S = 건너뛰기]: ");
    if sel.eq_ignore_ascii_case("s") {
        println!("USB 굽기를 건너뛰었습니다. 완성된 이미지: {}", img_path.display());
        return Ok(false);
    }
    let idx = if sel.is_empty() {
        0usize
    } else {
        let n = sel.parse::<usize>().map_err(|_| "올바른 번호를 입력해 주세요.")?;
        if n == 0 || n > disks.len() {
            return Err("잘못된 USB 번호입니다.".into());
        }
        n - 1
    };

    let chosen = &disks[idx];
    let confirm = read_line_trimmed(&format!(
        "⚠️  확인: {} ({}, {} GB)의 기존 데이터가 초기화되고 LineageOS 23.2 Live-USB가 기록됩니다.\n    진행하시려면 [Y] 입력 후 Enter (취소: N): ",
        chosen.device_id, chosen.model, chosen.size_gb
    ));
    if !matches!(confirm.to_ascii_lowercase().as_str(), "y" | "yes") {
        println!("USB 굽기를 취소했습니다.");
        return Ok(false);
    }

    flash_image_to_usb_disk(img_path, chosen, ws)?;
    println!("\n✅ Live-USB 직접 굽기 완료!");

    // Locate newly mounted CT1105BOOT/APKS if mounted
    for v in list_mounted_usb_volumes(ws) {
        let apks_p = v.path.join("APKS");
        if apks_p.is_dir() {
            println!("  📂 스트리밍 앱 자동 설치 폴더가 준비되었습니다: {}", apks_p.display());
            println!("     (치지직·SOOP·라프텔·SmartTube 등의 APK가 있다면 지금 해당 APKS 폴더에 넣으셔도 됩니다)");
            open_folder_in_file_manager(&apks_p);
            break;
        }
    }
    Ok(true)
}

fn step3_coldboot_wizard(
    ws: &Path,
    cand_override: Option<&Path>,
    port_override: Option<&str>,
    image_name: &str,
    auto_wait_port: bool,
) -> Result<(), String> {
    let rt = runtime_root(ws);
    let cand_dir = cand_override
        .map(Path::to_path_buf)
        .unwrap_or_else(|| rt.join("lineage-oneclick/candidate-liveusb"));
    if !cand_dir.join("LAUNCH_MANIFEST_PANFROST.json").is_file()
        && !cand_dir.join("LAUNCH_MANIFEST.json").is_file()
    {
        return Err("아직 생성된 Live-USB 부트 이미지가 없습니다. 2단계를 먼저 실행해 주세요.".into());
    }

    let port = if let Some(p) = port_override {
        p.to_string()
    } else {
        let mut ports = detect_serial_ports();
        if ports.is_empty() && auto_wait_port {
            println!("\n👉 [UART 어댑터 연결 대기] 3.3V USB-UART 시리얼 어댑터를 PC USB 포트에 꽂아 주세요! (자동 감지 중...)");
            for _ in 0..180 {
                std::thread::sleep(Duration::from_secs(1));
                ports = detect_serial_ports();
                if !ports.is_empty() {
                    break;
                }
            }
        }
        if ports.is_empty() {
            let manual = read_line_trimmed(
                "시리얼 포트를 찾지 못했습니다. 직접 입력(예: COM3 또는 /dev/cu.usbserial-0001, 종료는 Enter): ",
            );
            if manual.is_empty() {
                return Err("연결된 3.3V USB-UART 시리얼 어댑터가 없습니다.".into());
            }
            manual
        } else if ports.len() == 1 {
            println!("[자동 감지] 시리얼 포트 선택됨: {} ({})", ports[0].0, ports[0].1);
            ports[0].0.clone()
        } else {
            println!("\n감지된 시리얼 포트 목록:");
            for (idx, (p, desc)) in ports.iter().enumerate() {
                println!("  [{}] {} ({})", idx + 1, p, desc);
            }
            let sel = read_line_trimmed("사용할 포트 번호 [그냥 Enter = 1번]: ");
            let n = sel.parse::<usize>().unwrap_or(1);
            let idx = if (1..=ports.len()).contains(&n) { n - 1 } else { 0 };
            ports[idx].0.clone()
        }
    };

    run_coldboot(&cand_dir, &port, image_name, 600)
}

fn run_oneclick_autopilot() -> Result<(), String> {
    let ws = resolve_workspace_root();
    let rt = runtime_root(&ws);
    let stock_dir = rt.join("stock-inputs");
    let cand_dir = rt.join("lineage-oneclick/candidate-liveusb");

    // Auto-rescue CT1105_STOCK_INPUTS right away if user already plugged the extracted USB in!
    let _ = rescue_stock_from_any_usb(&ws, &stock_dir);

    let has_stock = verify_stock_inputs_dir(&stock_dir).is_ok();
    let has_candidate = load_candidate_payload(&cand_dir, "recovery-panfrost.img").is_ok();
    let usb_vols = list_mounted_usb_volumes(&ws);
    let usb_disks = list_physical_usb_disks(&ws);
    let serial_ports = detect_serial_ports();

    println!("╔══════════════════════════════════════════════════════════════════════╗");
    println!("║  KT 기가지니 테이블 TV (CT1105-SB) · 올인원 딸깍 실행기 v0.33 (Rust) ║");
    println!("║  파이썬 · Git · WSL2 · Rufus 설치 불필요 / 내장 플래시 쓰기 0 Byte   ║");
    println!("╚══════════════════════════════════════════════════════════════════════╝");
    println!("  • 작업 폴더          : {}", rt.display());
    println!(
        "  • [1] 순정 부트파일  : {}",
        if has_stock { "✅ 준비 완료" } else { "⏳ 추출 필요 (자동 진행)" }
    );
    println!(
        "  • [2] Live-USB 이미지: {}",
        if has_candidate { "✅ 조립·검증 완료" } else { "⏳ 생성 필요 (자동 진행)" }
    );
    println!(
        "  • 연결된 USB 메모리  : {}",
        if !usb_disks.is_empty() {
            format!("✅ {}개 감지됨 ({}, {} GB)", usb_disks.len(), usb_disks[0].model, usb_disks[0].size_gb)
        } else if !usb_vols.is_empty() {
            format!("✅ {}개 마운트됨 ({})", usb_vols.len(), usb_vols[0].label)
        } else {
            "➖ 미연결".to_string()
        }
    );
    println!(
        "  • 3.3V USB-UART 포트 : {}",
        if !serial_ports.is_empty() {
            format!("✅ 감지됨 ({})", serial_ports[0].0)
        } else {
            "➖ 미연결".to_string()
        }
    );

    let recommended_desc = if !has_stock {
        "1단계(순정 추출) → 2단계(Live-USB 굽기) → 3단계(콜드부팅) 연속 자동 진행"
    } else if !has_candidate {
        "2단계(Live-USB 조립·굽기) → 3단계(콜드부팅) 연속 자동 진행"
    } else {
        "바로 3단계(480Mbps 무플래싱 콜드부팅) 시작"
    };

    println!("\n----------------------------------------------------------------------");
    println!("  [Enter] 🚀 올인원 자동 진행 ({})", recommended_desc);
    println!("  [1]     1단계만 실행: 순정 부트파일 추출용 USB 만들기");
    println!("  [2]     2단계만 실행: LineageOS 23.2 다운로드 + 합체 + USB 직접 굽기");
    println!("  [3]     3단계만 실행: 480Mbps UART0 무플래싱 콜드부트");
    println!("  [Q]     종료");
    println!("----------------------------------------------------------------------");

    let choice = read_line_trimmed("선택 [그냥 Enter = 자동 진행]: ");
    match choice.to_ascii_lowercase().as_str() {
        "q" | "quit" | "exit" => return Ok(()),
        "1" => return step1_prepare_extractor(&ws, None, true, true),
        "2" => {
            let _ = step2_make_and_flash_liveusb(&ws, None, None, None, None, None, false, false, false)?;
            return Ok(());
        }
        "3" => return step3_coldboot_wizard(&ws, None, None, "recovery-panfrost.img", true),
        "" => {}
        other => return Err(format!("알 수 없는 메뉴 번호입니다: {}", other)),
    }

    // Seamless end-to-end autopilot!
    if !has_stock {
        step1_prepare_extractor(&ws, None, true, true)?;
        println!("\n⏳ [자동 대기 중] 순정 테이블 TV에서 추출을 마친 USB를 이 PC에 다시 꽂아 주세요!");
        println!("   (USB를 꽂는 순간 아무 버튼도 누를 필요 없이 2단계 Live-USB 제작이 자동 시작됩니다...)");
        loop {
            std::thread::sleep(Duration::from_millis(1200));
            if rescue_stock_from_any_usb(&ws, &stock_dir)? {
                break;
            }
        }
    }

    if !has_candidate {
        let _ = step2_make_and_flash_liveusb(&ws, None, None, None, None, None, false, false, false)?;
        let _ = read_line_trimmed(
            "\n👉 구운 Live-USB를 PC에서 안전하게 뽑아 테이블 TV 후면 USB 포트에 꽂은 뒤 [Enter]를 눌러주세요: ",
        );
    }

    step3_coldboot_wizard(&ws, None, None, "recovery-panfrost.img", true)
}

fn run_full_selftest() -> Result<(), String> {
    run_protocol_selftest()?;
    let mbr = build_dos_mbr(DISK_ID, &PARTITIONS);
    if &mbr[510..512] != b"\x55\xAA" || u32::from_le_bytes([mbr[0x1B8], mbr[0x1B9], mbr[0x1BA], mbr[0x1BB]]) != DISK_ID {
        return Err("DOS MBR 자체 검증 실패".into());
    }
    let fat = build_fat32_partition(
        262144,
        2048,
        "CT1105BOOT",
        &[
            ("SHA256SUMS".into(), b"ok\n".to_vec()),
            ("APKS/PUT_APKS_HERE_KO.txt".into(), b"hello".to_vec()),
        ],
    )?;
    if &fat[82..90] != b"FAT32   " || &fat[510..512] != b"\x55\xAA" {
        return Err("FAT32 자체 검증 실패".into());
    }
    println!(
        "[PASS] kt-tabletv-oneclick v{} 내장 암호화·MBR·FAT32(APKS)·UART 프로토콜·안전 차단기 자체 검증 통과!",
        env!("CARGO_PKG_VERSION")
    );
    Ok(())
}

fn print_help() {
    println!(
        "KT-TableTV-OneClick v{} — 파이썬/Rufus 불필요 올인원 실행 파일\n\n\
         사용법:\n\
           (인자 없이 더블클릭/실행) : 1~3단계 올인원 자동 감지 마법사 실행\n\
           prepare-extractor        : 1단계 순정 부트파일 추출용 USB 준비\n\
           make-liveusb             : 2단계 LineageOS 23.2 Live-USB 조립 및 USB 직접 굽기\n\
           flash-usb                : 생성된 .img를 물리 USB 드라이브에 직접 기록\n\
           coldboot                 : 3단계 480Mbps 무플래싱 UART0 콜드부트 실행\n\
           selftest                 : 내장 무결성 및 안전 차단기 자체 검증\n",
        env!("CARGO_PKG_VERSION")
    );
}

fn cli_main() -> (i32, bool) {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if args.is_empty() {
        return match run_oneclick_autopilot() {
            Ok(()) => (0, true),
            Err(e) => {
                eprintln!("\n❌ 오류: {}", e);
                (1, true)
            }
        };
    }

    let pause_on_err = args.iter().any(|a| a == "--pause-on-error");
    let sub = args[0].as_str();
    let ws = resolve_workspace_root();

    let res: Result<(), String> = match sub {
        "-h" | "--help" | "help" => {
            print_help();
            Ok(())
        }
        "selftest" | "--selftest" => run_full_selftest(),
        "prepare-extractor" => {
            let mut apk: Option<PathBuf> = None;
            let mut yes = false;
            let mut i = 1;
            while i < args.len() {
                match args[i].as_str() {
                    "--extractor-apk" if i + 1 < args.len() => {
                        apk = Some(PathBuf::from(&args[i + 1]));
                        i += 1;
                    }
                    "--yes" | "-y" => yes = true,
                    "--force" => {}
                    _ => {}
                }
                i += 1;
            }
            step1_prepare_extractor(&ws, apk.as_deref(), false, yes)
        }
        "make-liveusb" => {
            let mut stock: Option<PathBuf> = None;
            let mut bundle: Option<PathBuf> = None;
            let mut out: Option<PathBuf> = None;
            let mut adb: Option<PathBuf> = None;
            let mut apks: Option<PathBuf> = None;
            let mut offline = false;
            let mut no_flash = false;
            let mut angle = false;
            let mut i = 1;
            while i < args.len() {
                match args[i].as_str() {
                    "--stock-dir" if i + 1 < args.len() => {
                        stock = Some(PathBuf::from(&args[i + 1]));
                        i += 1;
                    }
                    "--base-bundle" if i + 1 < args.len() => {
                        bundle = Some(PathBuf::from(&args[i + 1]));
                        i += 1;
                    }
                    "--output" if i + 1 < args.len() => {
                        out = Some(PathBuf::from(&args[i + 1]));
                        i += 1;
                    }
                    "--adb-pubkey" if i + 1 < args.len() => {
                        adb = Some(PathBuf::from(&args[i + 1]));
                        i += 1;
                    }
                    "--apks-dir" if i + 1 < args.len() => {
                        apks = Some(PathBuf::from(&args[i + 1]));
                        i += 1;
                    }
                    "--offline" => offline = true,
                    "--no-flash" => no_flash = true,
                    "--include-angle-on-usb" => angle = true,
                    _ => {}
                }
                i += 1;
            }
            step2_make_and_flash_liveusb(
                &ws,
                stock.as_deref(),
                bundle.as_deref(),
                out.as_deref(),
                adb.as_deref(),
                apks.as_deref(),
                offline,
                no_flash,
                angle,
            )
            .map(|_| ())
        }
        "flash-usb" => {
            let mut image: Option<PathBuf> = None;
            let mut drive: Option<String> = None;
            let mut yes = false;
            let mut i = 1;
            while i < args.len() {
                match args[i].as_str() {
                    "--image" if i + 1 < args.len() => {
                        image = Some(PathBuf::from(&args[i + 1]));
                        i += 1;
                    }
                    "--drive" if i + 1 < args.len() => {
                        drive = Some(args[i + 1].clone());
                        i += 1;
                    }
                    "--yes" | "-y" => yes = true,
                    _ => {}
                }
                i += 1;
            }
            let Some(img_p) = image else {
                return (2, pause_on_err);
            };
            if let Some(drv) = drive {
                let disks = list_physical_usb_disks(&ws);
                match disks.into_iter().find(|d| d.device_id == drv) {
                    Some(target) => {
                        if !yes {
                            let c = read_line_trimmed(&format!(
                                "{} ({} GB) 기록 확인 (Y/N): ",
                                target.device_id, target.size_gb
                            ));
                            if !c.eq_ignore_ascii_case("y") {
                                Ok(())
                            } else {
                                flash_image_to_usb_disk(&img_p, &target, &ws)
                            }
                        } else {
                            flash_image_to_usb_disk(&img_p, &target, &ws)
                        }
                    }
                    None => Err(format!("안전 조건을 만족하는 외장 USB 디스크({})를 찾지 못했습니다.", drv)),
                }
            } else {
                interactive_flash_usb(&ws, &img_p).map(|_| ())
            }
        }
        "coldboot" => {
            let mut port: Option<String> = None;
            let mut cand: Option<PathBuf> = None;
            let mut image = "recovery-panfrost.img".to_string();
            let mut selftest = false;
            let mut no_mon = false;
            let mut i = 1;
            while i < args.len() {
                match args[i].as_str() {
                    "-p" | "--port" if i + 1 < args.len() => {
                        port = Some(args[i + 1].clone());
                        i += 1;
                    }
                    "--candidate-dir" if i + 1 < args.len() => {
                        cand = Some(PathBuf::from(&args[i + 1]));
                        i += 1;
                    }
                    "--image" if i + 1 < args.len() => {
                        image = args[i + 1].clone();
                        i += 1;
                    }
                    "--selftest" => selftest = true,
                    "--no-monitor" => no_mon = true,
                    _ => {}
                }
                i += 1;
            }
            if selftest {
                let cdir = cand.unwrap_or_else(|| runtime_root(&ws).join("lineage-oneclick/candidate-liveusb"));
                run_protocol_selftest().and_then(|_| {
                    let p = load_candidate_payload(&cdir, &image)?;
                    println!(
                        "[PASS] {} ({} B, CRC32={:08x}, DTB={:#x}) 검증 통과!",
                        p.usb_name, p.bytes, p.usb_crc32, p.layout.dtb_offset
                    );
                    Ok(())
                })
            } else if no_mon {
                let cdir = cand.unwrap_or_else(|| runtime_root(&ws).join("lineage-oneclick/candidate-liveusb"));
                let p = port.ok_or_else(|| "시리얼 포트 지정 필요".to_string());
                p.and_then(|pn| run_coldboot(&cdir, &pn, &image, 0))
            } else {
                step3_coldboot_wizard(&ws, cand.as_deref(), port.as_deref(), &image, false)
            }
        }
        other => Err(format!("알 수 없는 명령: {} (--help 참고)", other)),
    };

    match res {
        Ok(()) => (0, false),
        Err(e) => {
            eprintln!("❌ 오류: {}", e);
            (1, pause_on_err)
        }
    }
}

fn main() {
    #[cfg(target_os = "linux")]
    if ensure_linux_terminal_if_double_clicked() {
        return;
    }
    setup_console();
    let (code, should_pause) = cli_main();
    if should_pause {
        pause_before_exit(if code == 0 {
            "모든 작업이 완료되었습니다."
        } else {
            "위 안내 메시지를 확인한 뒤 다시 실행해 주세요."
        });
    }
    std::process::exit(code);
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::bootimg::{build_cpio_test_fixture, read_cpio, write_cpio};

    #[test]
    fn test_selftest_and_uart_guards() {
        run_full_selftest().expect("selftest should pass");
    }

    #[test]
    fn test_cpio_roundtrip() {
        let entries = build_cpio_test_fixture();
        let raw = write_cpio(&entries);
        let parsed = read_cpio(&raw).expect("cpio parse");
        assert_eq!(parsed.len(), 2);
        assert_eq!(parsed[0].name, "hello.txt");
        assert_eq!(parsed[0].body, b"world");
    }
}
