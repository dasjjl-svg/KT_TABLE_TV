use std::fs;
use std::path::{Path, PathBuf};
use std::process::Command;

#[derive(Debug, Clone)]
#[allow(dead_code)]
pub struct MountedUsbVolume {
    pub path: PathBuf,
    pub label: String,
    pub device: String,
    pub whole_disk: String,
    pub size_gb: f64,
}

#[derive(Debug, Clone)]
pub struct PhysicalUsbDisk {
    pub device_id: String, // Windows: "PhysicalDrive2", macOS: "/dev/disk4", Linux: "/dev/sdb"
    pub model: String,
    pub size_bytes: u64,
    pub size_gb: f64,
    pub mounted_paths: Vec<PathBuf>,
}

const MIN_USB_BYTES: u64 = 3_400_000_000;       // >= 3.4 GB (image is 3.19 GB)
const MAX_SAFE_USB_BYTES: u64 = 550_000_000_000; // <= 550 GB (protects 1TB+ external HDDs/SSDs)

fn is_protected_path(candidate: &Path, workspace: &Path) -> bool {
    let cand = fs::canonicalize(candidate).unwrap_or_else(|_| candidate.to_path_buf());
    let ws = fs::canonicalize(workspace).unwrap_or_else(|_| workspace.to_path_buf());
    if cand == Path::new("/") || ws.starts_with(&cand) {
        return true;
    }
    if let Ok(exe) = std::env::current_exe() {
        let exe_c = fs::canonicalize(&exe).unwrap_or(exe);
        if exe_c.starts_with(&cand) {
            return true;
        }
    }
    #[cfg(windows)]
    {
        let s = cand.to_string_lossy().to_ascii_uppercase();
        let sys_drive = std::env::var("SystemDrive")
            .unwrap_or_else(|_| "C:".to_string())
            .to_ascii_uppercase();
        if s.starts_with(&sys_drive) || s.starts_with("\\\\?\\C:") || s.starts_with("C:") {
            return true;
        }
    }
    false
}

#[cfg(target_os = "macos")]
fn extract_plist_string(xml: &str, key: &str) -> Option<String> {
    let needle = format!("<key>{}</key>", key);
    let idx = xml.find(&needle)?;
    let rest = &xml[idx + needle.len()..];
    let s_start = rest.find("<string>")? + "<string>".len();
    let s_end = rest[s_start..].find("</string>")?;
    Some(rest[s_start..s_start + s_end].trim().to_string())
}

#[cfg(target_os = "macos")]
fn extract_plist_int(xml: &str, key: &str) -> Option<u64> {
    let needle = format!("<key>{}</key>", key);
    let idx = xml.find(&needle)?;
    let rest = &xml[idx + needle.len()..];
    let s_start = rest.find("<integer>")? + "<integer>".len();
    let s_end = rest[s_start..].find("</integer>")?;
    rest[s_start..s_start + s_end].trim().parse::<u64>().ok()
}

#[cfg(target_os = "macos")]
fn extract_plist_bool(xml: &str, key: &str) -> Option<bool> {
    let needle = format!("<key>{}</key>", key);
    let idx = xml.find(&needle)?;
    let rest = xml[idx + needle.len()..].trim_start();
    if rest.starts_with("<true/>") {
        Some(true)
    } else if rest.starts_with("<false/>") {
        Some(false)
    } else {
        None
    }
}

pub fn list_mounted_usb_volumes(workspace: &Path) -> Vec<MountedUsbVolume> {
    let mut out = Vec::new();

    #[cfg(target_os = "macos")]
    {
        let vol_root = Path::new("/Volumes");
        if let Ok(entries) = fs::read_dir(vol_root) {
            let mut paths: Vec<PathBuf> = entries.filter_map(|e| e.ok().map(|x| x.path())).collect();
            paths.sort();
            for entry in paths {
                if !entry.is_dir() || entry.is_symlink() || is_protected_path(&entry, workspace) {
                    continue;
                }
                let Ok(cmd_out) = Command::new("diskutil")
                    .args(["info", "-plist"])
                    .arg(&entry)
                    .output()
                else {
                    continue;
                };
                if !cmd_out.status.success() {
                    continue;
                }
                let xml = String::from_utf8_lossy(&cmd_out.stdout);
                let proto = extract_plist_string(&xml, "BusProtocol")
                    .unwrap_or_default()
                    .to_ascii_uppercase();
                let internal = extract_plist_bool(&xml, "Internal").unwrap_or(true);
                let removable = extract_plist_bool(&xml, "Removable").unwrap_or(false)
                    || extract_plist_bool(&xml, "RemovableMedia").unwrap_or(false)
                    || extract_plist_bool(&xml, "Ejectable").unwrap_or(false);
                if proto != "USB" || (internal && !removable) {
                    continue;
                }
                let size_b = extract_plist_int(&xml, "TotalSize")
                    .or_else(|| extract_plist_int(&xml, "VolumeTotalSpace"))
                    .unwrap_or(0);
                if size_b > MAX_SAFE_USB_BYTES {
                    continue;
                }
                let label = extract_plist_string(&xml, "VolumeName").unwrap_or_else(|| {
                    entry
                        .file_name()
                        .unwrap_or_default()
                        .to_string_lossy()
                        .into_owned()
                });
                let dev_node = extract_plist_string(&xml, "DeviceNode").unwrap_or_default();
                let parent_disk = extract_plist_string(&xml, "ParentWholeDisk")
                    .map(|d| format!("/dev/{}", d))
                    .unwrap_or_default();
                out.push(MountedUsbVolume {
                    path: entry,
                    label,
                    device: dev_node,
                    whole_disk: parent_disk,
                    size_gb: ((size_b as f64) / 1e8).round() / 10.0,
                });
            }
        }
    }

    #[cfg(target_os = "linux")]
    {
        if let Ok(mounts) = fs::read_to_string("/proc/mounts") {
            for line in mounts.lines() {
                let parts: Vec<&str> = line.split_whitespace().collect();
                if parts.len() < 3 {
                    continue;
                }
                let (dev, mnt, fstype) = (parts[0], parts[1], parts[2]);
                if !matches!(fstype, "vfat" | "exfat" | "msdos") || !dev.starts_with("/dev/sd") {
                    continue;
                }
                let base_disk: String = dev["/dev/".len()..]
                    .chars()
                    .take_while(|c| c.is_ascii_alphabetic())
                    .collect();
                if base_disk.is_empty() {
                    continue;
                }
                let sys_block = PathBuf::from(format!("/sys/block/{}", base_disk));
                let Ok(link_target) = fs::read_link(&sys_block) else {
                    continue;
                };
                if !link_target.to_string_lossy().contains("/usb") {
                    continue;
                }
                let mnt_unescaped = mnt.replace("\\040", " ");
                let mp = PathBuf::from(&mnt_unescaped);
                if !mp.is_dir() || is_protected_path(&mp, workspace) {
                    continue;
                }
                let sectors = fs::read_to_string(sys_block.join("size"))
                    .ok()
                    .and_then(|s| s.trim().parse::<u64>().ok())
                    .unwrap_or(0);
                let size_b = sectors * 512;
                if size_b > MAX_SAFE_USB_BYTES {
                    continue;
                }
                out.push(MountedUsbVolume {
                    label: mp
                        .file_name()
                        .unwrap_or_default()
                        .to_string_lossy()
                        .into_owned(),
                    path: mp,
                    device: dev.to_string(),
                    whole_disk: format!("/dev/{}", base_disk),
                    size_gb: ((size_b as f64) / 1e8).round() / 10.0,
                });
            }
        }
    }

    #[cfg(windows)]
    {
        out.extend(win32_usb::list_mounted_usb_volumes(workspace));
    }

    out
}

pub fn list_physical_usb_disks(workspace: &Path) -> Vec<PhysicalUsbDisk> {
    #[cfg(target_os = "macos")]
    {
        let mut out = Vec::new();
        let Ok(list_out) = Command::new("diskutil")
            .args(["list", "external", "physical"])
            .output()
        else {
            return out;
        };
        let txt = String::from_utf8_lossy(&list_out.stdout);
        let vols = list_mounted_usb_volumes(workspace);
        for line in txt.lines() {
            if let Some(rest) = line.strip_prefix("/dev/disk") {
                let digits: String = rest.chars().take_while(|c| c.is_ascii_digit()).collect();
                if digits.is_empty() {
                    continue;
                }
                let dev = format!("/dev/disk{}", digits);
                let Ok(info_out) = Command::new("diskutil")
                    .args(["info", "-plist", &dev])
                    .output()
                else {
                    continue;
                };
                let xml = String::from_utf8_lossy(&info_out.stdout);
                let proto = extract_plist_string(&xml, "BusProtocol")
                    .unwrap_or_default()
                    .to_ascii_uppercase();
                if proto != "USB" {
                    continue;
                }
                let size_b = extract_plist_int(&xml, "TotalSize").unwrap_or(0);
                if !(MIN_USB_BYTES..=MAX_SAFE_USB_BYTES).contains(&size_b) {
                    continue;
                }
                let mounted: Vec<PathBuf> = vols
                    .iter()
                    .filter(|v| v.whole_disk == dev)
                    .map(|v| v.path.clone())
                    .collect();
                if mounted.iter().any(|p| is_protected_path(p, workspace)) {
                    continue;
                }
                let model = extract_plist_string(&xml, "MediaName").unwrap_or_else(|| dev.clone());
                out.push(PhysicalUsbDisk {
                    device_id: dev,
                    model,
                    size_bytes: size_b,
                    size_gb: ((size_b as f64) / 1e8).round() / 10.0,
                    mounted_paths: mounted,
                });
            }
        }
        out
    }

    #[cfg(target_os = "linux")]
    {
        let mut out = Vec::new();
        let vols = list_mounted_usb_volumes(workspace);
        if let Ok(entries) = fs::read_dir("/sys/block") {
            let mut names: Vec<String> = entries
                .filter_map(|e| e.ok().map(|x| x.file_name().to_string_lossy().into_owned()))
                .filter(|n| n.starts_with("sd"))
                .collect();
            names.sort();
            for name in names {
                let sys_p = PathBuf::from(format!("/sys/block/{}", name));
                let Ok(link) = fs::read_link(&sys_p) else {
                    continue;
                };
                if !link.to_string_lossy().contains("/usb") {
                    continue;
                }
                let sectors = fs::read_to_string(sys_p.join("size"))
                    .ok()
                    .and_then(|s| s.trim().parse::<u64>().ok())
                    .unwrap_or(0);
                let size_b = sectors * 512;
                if !(MIN_USB_BYTES..=MAX_SAFE_USB_BYTES).contains(&size_b) {
                    continue;
                }
                let dev = format!("/dev/{}", name);
                let mounted: Vec<PathBuf> = vols
                    .iter()
                    .filter(|v| v.whole_disk == dev)
                    .map(|v| v.path.clone())
                    .collect();
                if mounted.iter().any(|p| is_protected_path(p, workspace)) {
                    continue;
                }
                let vendor = fs::read_to_string(sys_p.join("device/vendor"))
                    .unwrap_or_default()
                    .trim()
                    .to_string();
                let model_raw = fs::read_to_string(sys_p.join("device/model"))
                    .unwrap_or_default()
                    .trim()
                    .to_string();
                let model = format!("{} {}", vendor, model_raw).trim().to_string();
                out.push(PhysicalUsbDisk {
                    device_id: dev.clone(),
                    model: if model.is_empty() { dev } else { model },
                    size_bytes: size_b,
                    size_gb: ((size_b as f64) / 1e8).round() / 10.0,
                    mounted_paths: mounted,
                });
            }
        }
        out
    }

    #[cfg(windows)]
    {
        win32_usb::list_physical_usb_disks(workspace)
    }
}

/// Folder that the USB installer or its helper saved from a TV. It is the owner's only way back to stock.
fn owner_backup(volume: &Path) -> Option<PathBuf> {
    fs::read_dir(volume).ok()?.flatten().map(|e| e.path()).find(|p| {
        let name = p.file_name().unwrap_or_default().to_string_lossy().to_ascii_lowercase();
        name.starts_with("ct1105-stock-") || name.starts_with("ct1105-backup-")
    })
}

pub fn flash_image_to_usb_disk(
    image_path: &Path,
    disk: &PhysicalUsbDisk,
    workspace: &Path,
) -> Result<(), String> {
    if !(MIN_USB_BYTES..=MAX_SAFE_USB_BYTES).contains(&disk.size_bytes) {
        return Err("안전 제한(3.4 GB ~ 550 GB)을 벗어난 디스크에는 기록할 수 없습니다.".into());
    }
    if disk
        .mounted_paths
        .iter()
        .any(|p| is_protected_path(p, workspace))
    {
        return Err("시스템 또는 현재 프로그램이 실행 중인 드라이브에는 기록할 수 없습니다.".into());
    }
    if let Some(p) = disk.mounted_paths.iter().find_map(|v| owner_backup(v)) {
        return Err(format!(
            "이 USB에는 TV에서 저장한 백업 폴더({})가 있어 지울 수 없습니다. 다른 USB 메모리를 사용하세요.",
            p.display()
        ));
    }

    #[cfg(target_os = "macos")]
    {
        let rdisk = format!(
            "/dev/r{}",
            disk.device_id.strip_prefix("/dev/").unwrap_or(&disk.device_id)
        );
        let st = Command::new("diskutil")
            .args(["unmountDisk", &disk.device_id])
            .status()
            .map_err(|e| e.to_string())?;
        if !st.success() {
            return Err(format!("{} 마운트 해제 실패", disk.device_id));
        }
        println!(
            "[USB 굽기] {} ({}, {} GB)에 기록 중... (맥 관리자 암호를 물어보면 입력해 주세요)",
            rdisk, disk.model, disk.size_gb
        );
        let is_root = unsafe { libc::geteuid() == 0 };
        if is_root {
            stream_copy_with_progress(image_path, Path::new(&rdisk))?;
        } else {
            let exe = std::env::current_exe().map_err(|e| e.to_string())?;
            let status = Command::new("sudo")
                .arg(&exe)
                .args([
                    "flash-usb",
                    "--image",
                    &image_path.to_string_lossy(),
                    "--drive",
                    &disk.device_id,
                    "--yes",
                ])
                .status()
                .map_err(|e| format!("sudo 실행 실패: {}", e))?;
            if !status.success() {
                return Err("USB 기록 중 오류가 발생했거나 취소되었습니다.".into());
            }
        }
        let _ = Command::new("sync").status();
        let _ = Command::new("diskutil")
            .args(["mount", &format!("{}s1", disk.device_id)])
            .status();
        Ok(())
    }

    #[cfg(target_os = "linux")]
    {
        let is_root = unsafe { libc::geteuid() == 0 };
        if !is_root {
            println!(
                "[USB 굽기] {} ({}, {} GB)에 기록을 위해 관리자 권한을 요청합니다...",
                disk.device_id, disk.model, disk.size_gb
            );
            let exe = std::env::current_exe().map_err(|e| e.to_string())?;
            let status = Command::new("sudo")
                .arg(&exe)
                .args([
                    "flash-usb",
                    "--image",
                    &image_path.to_string_lossy(),
                    "--drive",
                    &disk.device_id,
                    "--yes",
                ])
                .status()
                .map_err(|e| format!("sudo 실행 실패: {}", e))?;
            if !status.success() {
                return Err("USB 기록 중 오류가 발생했거나 취소되었습니다.".into());
            }
            return Ok(());
        }
        let base_name = disk
            .device_id
            .strip_prefix("/dev/")
            .unwrap_or(&disk.device_id);
        if let Ok(devs) = fs::read_dir("/dev") {
            for d in devs.flatten() {
                let nm = d.file_name().to_string_lossy().into_owned();
                if nm.starts_with(base_name) && nm.len() > base_name.len() {
                    let _ = Command::new("umount").arg(d.path()).output();
                }
            }
        }
        stream_copy_with_progress(image_path, Path::new(&disk.device_id))?;
        let _ = Command::new("partprobe").arg(&disk.device_id).output();
        Ok(())
    }

    #[cfg(windows)]
    {
        win32_usb::flash_physical_drive(image_path, disk)
    }
}

#[cfg(unix)]
fn stream_copy_with_progress(image_path: &Path, raw_dev: &Path) -> Result<(), String> {
    use std::fs::File;
    use std::io::{Read, Write};
    use std::time::Instant;
    let total = fs::metadata(image_path).map_err(|e| e.to_string())?.len();
    let mut src = File::open(image_path).map_err(|e| e.to_string())?;
    let mut dst = fs::OpenOptions::new()
        .write(true)
        .open(raw_dev)
        .map_err(|e| format!("{} 열기 실패: {}", raw_dev.display(), e))?;
    let mut buf = vec![0u8; 4 << 20];
    let mut written = 0u64;
    let t0 = Instant::now();
    while written < total {
        let n = src.read(&mut buf).map_err(|e| e.to_string())?;
        if n == 0 {
            break;
        }
        dst.write_all(&buf[..n]).map_err(|e| e.to_string())?;
        written += n as u64;
        let pct = (written * 100) / total;
        let secs = t0.elapsed().as_secs_f64().max(0.01);
        let mbps = (written as f64 / (1024.0 * 1024.0)) / secs;
        print!(
            "\r  기록 진행률: {:3}% ({:.0} / {:.0} MiB, {:.1} MiB/s)",
            pct,
            written as f64 / (1024.0 * 1024.0),
            total as f64 / (1024.0 * 1024.0),
            mbps
        );
        let _ = std::io::stdout().flush();
    }
    dst.sync_all().map_err(|e| e.to_string())?;
    println!();
    Ok(())
}

pub fn open_folder_in_file_manager(folder: &Path) {
    #[cfg(target_os = "macos")]
    {
        let _ = Command::new("open").arg(folder).spawn();
    }
    #[cfg(target_os = "linux")]
    {
        let _ = Command::new("xdg-open").arg(folder).spawn();
    }
    #[cfg(windows)]
    {
        let _ = Command::new("explorer.exe").arg(folder).spawn();
    }
}

#[cfg(windows)]
mod win32_usb {
    use super::{
        is_protected_path, MountedUsbVolume, PhysicalUsbDisk, MAX_SAFE_USB_BYTES, MIN_USB_BYTES,
    };
    use std::fs::File;
    use std::io::{Read, Write};
    use std::path::{Path, PathBuf};
    use std::ptr::{null, null_mut};
    use std::time::Instant;
    use windows_sys::Win32::Foundation::{CloseHandle, GetLastError, HANDLE, INVALID_HANDLE_VALUE};
    use windows_sys::Win32::Security::{
        GetTokenInformation, TokenElevation, TOKEN_ELEVATION, TOKEN_QUERY,
    };
    use windows_sys::Win32::Storage::FileSystem::{
        CreateFileW, FlushFileBuffers, GetDiskFreeSpaceExW, GetDriveTypeW, GetLogicalDrives,
        GetVolumeInformationW, WriteFile, FILE_FLAG_WRITE_THROUGH, FILE_SHARE_READ,
        FILE_SHARE_WRITE, OPEN_EXISTING,
    };
    use windows_sys::Win32::System::IO::DeviceIoControl;
    use windows_sys::Win32::System::Ioctl::{
        FSCTL_ALLOW_EXTENDED_DASD_IO, FSCTL_DISMOUNT_VOLUME, FSCTL_LOCK_VOLUME,
        FSCTL_UNLOCK_VOLUME, IOCTL_DISK_GET_LENGTH_INFO, IOCTL_DISK_UPDATE_PROPERTIES,
        IOCTL_STORAGE_GET_DEVICE_NUMBER, IOCTL_STORAGE_QUERY_PROPERTY,
    };
    use windows_sys::Win32::UI::Shell::{
        ShellExecuteExW, SEE_MASK_NOCLOSEPROCESS, SHELLEXECUTEINFOW,
    };
    use windows_sys::Win32::UI::WindowsAndMessaging::SW_SHOWNORMAL;

    const GENERIC_READ: u32 = 0x80000000;
    const GENERIC_WRITE: u32 = 0x40000000;
    const DRIVE_REMOVABLE: u32 = 2;
    const DRIVE_FIXED: u32 = 3;
    const BUS_TYPE_USB: u32 = 7;

    extern "system" {
        fn GetCurrentProcess() -> HANDLE;
        fn OpenProcessToken(
            ProcessHandle: HANDLE,
            DesiredAccess: u32,
            TokenHandle: *mut HANDLE,
        ) -> i32;
        fn WaitForSingleObject(hHandle: HANDLE, dwMilliseconds: u32) -> u32;
        fn GetExitCodeProcess(hProcess: HANDLE, lpExitCode: *mut u32) -> i32;
    }

    fn to_wide(s: &str) -> Vec<u16> {
        s.encode_utf16().chain(std::iter::once(0)).collect()
    }

    #[repr(C)]
    struct StoragePropertyQuery {
        property_id: u32,
        query_type: u32,
        additional_parameters: [u8; 4],
    }

    #[repr(C)]
    struct StorageDeviceNumber {
        device_type: u32,
        device_number: u32,
        partition_number: u32,
    }

    fn query_bus_and_model(handle: HANDLE) -> Option<(u32, String)> {
        let query = StoragePropertyQuery {
            property_id: 0, // StorageDeviceProperty
            query_type: 0,  // PropertyStandardQuery
            additional_parameters: [0; 4],
        };
        let mut buf = [0u8; 1024];
        let mut ret_bytes: u32 = 0;
        let ok = unsafe {
            DeviceIoControl(
                handle,
                IOCTL_STORAGE_QUERY_PROPERTY,
                &query as *const _ as *const _,
                std::mem::size_of::<StoragePropertyQuery>() as u32,
                buf.as_mut_ptr() as *mut _,
                buf.len() as u32,
                &mut ret_bytes,
                null_mut(),
            )
        };
        if ok == 0 || (ret_bytes as usize) < 32 {
            return None;
        }
        let vendor_off = u32::from_le_bytes([buf[12], buf[13], buf[14], buf[15]]) as usize;
        let prod_off = u32::from_le_bytes([buf[16], buf[17], buf[18], buf[19]]) as usize;
        let bus_type = u32::from_le_bytes([buf[28], buf[29], buf[30], buf[31]]);

        let read_cstr = |off: usize| -> String {
            if off == 0 || off >= (ret_bytes as usize) {
                return String::new();
            }
            let slice = &buf[off..ret_bytes as usize];
            let end = slice.iter().position(|&b| b == 0).unwrap_or(slice.len());
            String::from_utf8_lossy(&slice[..end]).trim().to_string()
        };
        let vendor = read_cstr(vendor_off);
        let prod = read_cstr(prod_off);
        let model = format!("{} {}", vendor, prod).trim().to_string();
        Some((bus_type, model))
    }

    fn query_device_number(vol_dev: &str) -> Option<u32> {
        let wide = to_wide(vol_dev);
        let h = unsafe {
            CreateFileW(
                wide.as_ptr(),
                0,
                FILE_SHARE_READ | FILE_SHARE_WRITE,
                null(),
                OPEN_EXISTING,
                0,
                null_mut(),
            )
        };
        if h == INVALID_HANDLE_VALUE || h.is_null() {
            return None;
        }
        let mut sdn = StorageDeviceNumber {
            device_type: 0,
            device_number: 0,
            partition_number: 0,
        };
        let mut ret: u32 = 0;
        let ok = unsafe {
            DeviceIoControl(
                h,
                IOCTL_STORAGE_GET_DEVICE_NUMBER,
                null(),
                0,
                &mut sdn as *mut _ as *mut _,
                std::mem::size_of::<StorageDeviceNumber>() as u32,
                &mut ret,
                null_mut(),
            )
        };
        let bus = query_bus_and_model(h).map(|x| x.0).unwrap_or(0);
        unsafe {
            CloseHandle(h);
        }
        if ok != 0 && bus == BUS_TYPE_USB {
            Some(sdn.device_number)
        } else if ok != 0 {
            Some(sdn.device_number | 0x8000_0000)
        } else {
            None
        }
    }

    pub fn list_mounted_usb_volumes(workspace: &Path) -> Vec<MountedUsbVolume> {
        let mut out = Vec::new();
        let bitmask = unsafe { GetLogicalDrives() };
        for idx in 0..26u32 {
            if (bitmask & (1 << idx)) == 0 {
                continue;
            }
            let letter = (b'A' + (idx as u8)) as char;
            let root = format!("{}:\\", letter);
            let root_path = PathBuf::from(&root);
            if is_protected_path(&root_path, workspace) {
                continue;
            }
            let wide_root = to_wide(&root);
            let dtype = unsafe { GetDriveTypeW(wide_root.as_ptr()) };
            if dtype != DRIVE_REMOVABLE && dtype != DRIVE_FIXED {
                continue;
            }
            let vol_dev = format!("\\\\.\\{}:", letter);
            let dev_num_raw = query_device_number(&vol_dev);
            let is_usb_bus = dev_num_raw.map(|n| (n & 0x8000_0000) == 0).unwrap_or(false);
            if dtype != DRIVE_REMOVABLE && !is_usb_bus {
                continue;
            }
            let phys_num = dev_num_raw.map(|n| n & 0x7FFF_FFFF);
            let mut total_bytes: u64 = 0;
            unsafe {
                let _ = GetDiskFreeSpaceExW(
                    wide_root.as_ptr(),
                    null_mut(),
                    &mut total_bytes,
                    null_mut(),
                );
            }
            if total_bytes > MAX_SAFE_USB_BYTES {
                continue;
            }
            let mut vname = [0u16; 256];
            let ok_lbl = unsafe {
                GetVolumeInformationW(
                    wide_root.as_ptr(),
                    vname.as_mut_ptr(),
                    vname.len() as u32,
                    null_mut(),
                    null_mut(),
                    null_mut(),
                    null_mut(),
                    0,
                )
            };
            let label = if ok_lbl != 0 {
                let end = vname.iter().position(|&c| c == 0).unwrap_or(vname.len());
                let s = String::from_utf16_lossy(&vname[..end]).trim().to_string();
                if s.is_empty() {
                    root.clone()
                } else {
                    format!("{} ({})", s, root)
                }
            } else {
                root.clone()
            };
            out.push(MountedUsbVolume {
                path: root_path,
                label,
                device: root,
                whole_disk: phys_num
                    .map(|n| format!("PhysicalDrive{}", n))
                    .unwrap_or_default(),
                size_gb: ((total_bytes as f64) / 1e8).round() / 10.0,
            });
        }
        out
    }

    pub fn list_physical_usb_disks(workspace: &Path) -> Vec<PhysicalUsbDisk> {
        let mut out = Vec::new();
        // Map ALL logical drives (even protected ones!) to their PhysicalDrive number so we block C:\'s disk
        let mut all_drive_map: Vec<(u32, PathBuf)> = Vec::new();
        let bitmask = unsafe { GetLogicalDrives() };
        for idx in 0..26u32 {
            if (bitmask & (1 << idx)) == 0 {
                continue;
            }
            let letter = (b'A' + (idx as u8)) as char;
            let vol_dev = format!("\\\\.\\{}:", letter);
            if let Some(raw_num) = query_device_number(&vol_dev) {
                all_drive_map.push((raw_num & 0x7FFF_FFFF, PathBuf::from(format!("{}:\\", letter))));
            }
        }

        for n in 0..16u32 {
            let dev_id = format!("PhysicalDrive{}", n);
            let dev_path = format!("\\\\.\\{}", dev_id);
            let wide = to_wide(&dev_path);
            let h = unsafe {
                CreateFileW(
                    wide.as_ptr(),
                    0,
                    FILE_SHARE_READ | FILE_SHARE_WRITE,
                    null(),
                    OPEN_EXISTING,
                    0,
                    null_mut(),
                )
            };
            if h == INVALID_HANDLE_VALUE || h.is_null() {
                continue;
            }
            let bus_model = query_bus_and_model(h);
            let mut disk_len: u64 = 0;
            let mut ret: u32 = 0;
            let ok_len = unsafe {
                DeviceIoControl(
                    h,
                    IOCTL_DISK_GET_LENGTH_INFO,
                    null(),
                    0,
                    &mut disk_len as *mut _ as *mut _,
                    std::mem::size_of::<u64>() as u32,
                    &mut ret,
                    null_mut(),
                )
            };
            unsafe {
                CloseHandle(h);
            }
            let Some((bus, model)) = bus_model else {
                continue;
            };
            if bus != BUS_TYPE_USB || ok_len == 0 {
                continue;
            }
            if !(MIN_USB_BYTES..=MAX_SAFE_USB_BYTES).contains(&disk_len) {
                continue;
            }
            let mounted: Vec<PathBuf> = all_drive_map
                .iter()
                .filter(|(dn, _)| *dn == n)
                .map(|(_, p)| p.clone())
                .collect();
            if mounted.iter().any(|p| is_protected_path(p, workspace)) {
                continue;
            }
            out.push(PhysicalUsbDisk {
                device_id: dev_id.clone(),
                model: if model.is_empty() { dev_id } else { model },
                size_bytes: disk_len,
                size_gb: ((disk_len as f64) / 1e8).round() / 10.0,
                mounted_paths: mounted,
            });
        }
        out
    }

    fn is_elevated() -> bool {
        let mut token: HANDLE = null_mut();
        let ok = unsafe { OpenProcessToken(GetCurrentProcess(), TOKEN_QUERY, &mut token) };
        if ok == 0 || token.is_null() {
            return false;
        }
        let mut elev = TOKEN_ELEVATION { TokenIsElevated: 0 };
        let mut ret_len: u32 = 0;
        let ok_info = unsafe {
            GetTokenInformation(
                token,
                TokenElevation,
                &mut elev as *mut _ as *mut _,
                std::mem::size_of::<TOKEN_ELEVATION>() as u32,
                &mut ret_len,
            )
        };
        unsafe {
            CloseHandle(token);
        }
        ok_info != 0 && elev.TokenIsElevated != 0
    }

    pub fn flash_physical_drive(image_path: &Path, disk: &PhysicalUsbDisk) -> Result<(), String> {
        if !is_elevated() {
            println!(
                "[권한 요청] Windows 물리 USB({})에 직접 기록하기 위해 관리자 권한(UAC) 확인 창을 띄웁니다.",
                disk.device_id
            );
            println!("            화면에 뜨는 Windows 확인 창에서 [예(Yes)]를 클릭해 주세요!");
            let exe = std::env::current_exe().map_err(|e| e.to_string())?;
            let exe_w = to_wide(&exe.to_string_lossy());
            let verb_w = to_wide("runas");
            let params = format!(
                "flash-usb --image \"{}\" --drive \"{}\" --yes --pause-on-error",
                image_path.display(),
                disk.device_id
            );
            let params_w = to_wide(&params);
            let mut sei = SHELLEXECUTEINFOW {
                cbSize: std::mem::size_of::<SHELLEXECUTEINFOW>() as u32,
                fMask: SEE_MASK_NOCLOSEPROCESS,
                hwnd: null_mut(),
                lpVerb: verb_w.as_ptr(),
                lpFile: exe_w.as_ptr(),
                lpParameters: params_w.as_ptr(),
                lpDirectory: null(),
                nShow: SW_SHOWNORMAL as i32,
                hInstApp: null_mut(),
                lpIDList: null_mut(),
                lpClass: null(),
                hkeyClass: null_mut(),
                dwHotKey: 0,
                Anonymous: unsafe { std::mem::zeroed() },
                hProcess: null_mut(),
            };
            let ok = unsafe { ShellExecuteExW(&mut sei) };
            if ok == 0 || sei.hProcess.is_null() {
                return Err("관리자 권한(UAC) 승인이 취소되었거나 실행에 실패했습니다.".into());
            }
            unsafe {
                WaitForSingleObject(sei.hProcess, 0xFFFF_FFFF);
            }
            let mut exit_code: u32 = 1;
            unsafe {
                GetExitCodeProcess(sei.hProcess, &mut exit_code);
                CloseHandle(sei.hProcess);
            }
            if exit_code != 0 {
                return Err(format!("관리자 권한 USB 기록이 실패했습니다 (코드 {}).", exit_code));
            }
            return Ok(());
        }

        // Running elevated: lock & dismount all mounted volumes on this PhysicalDrive first
        let mut locked_vols: Vec<HANDLE> = Vec::new();
        for mp in &disk.mounted_paths {
            let s = mp.to_string_lossy();
            let trimmed = s.trim_end_matches('\\');
            let vol_dev = format!("\\\\.\\{}", trimmed);
            let wide_v = to_wide(&vol_dev);
            let vh = unsafe {
                CreateFileW(
                    wide_v.as_ptr(),
                    GENERIC_READ | GENERIC_WRITE,
                    FILE_SHARE_READ | FILE_SHARE_WRITE,
                    null(),
                    OPEN_EXISTING,
                    0,
                    null_mut(),
                )
            };
            if vh != INVALID_HANDLE_VALUE && !vh.is_null() {
                let mut ret = 0u32;
                unsafe {
                    let _ = DeviceIoControl(vh, FSCTL_LOCK_VOLUME, null(), 0, null_mut(), 0, &mut ret, null_mut());
                    let _ = DeviceIoControl(vh, FSCTL_DISMOUNT_VOLUME, null(), 0, null_mut(), 0, &mut ret, null_mut());
                }
                locked_vols.push(vh);
            }
        }

        let phys_path = if disk.device_id.starts_with("\\\\.\\") {
            disk.device_id.clone()
        } else {
            format!("\\\\.\\{}", disk.device_id)
        };
        let wide_p = to_wide(&phys_path);
        let dh = unsafe {
            CreateFileW(
                wide_p.as_ptr(),
                GENERIC_READ | GENERIC_WRITE,
                FILE_SHARE_READ | FILE_SHARE_WRITE,
                null(),
                OPEN_EXISTING,
                FILE_FLAG_WRITE_THROUGH,
                null_mut(),
            )
        };
        if dh == INVALID_HANDLE_VALUE || dh.is_null() {
            let err = unsafe { GetLastError() };
            for vh in locked_vols {
                unsafe { CloseHandle(vh); }
            }
            return Err(format!("물리 USB {} 열기 실패 (WinError {})", phys_path, err));
        }

        let mut ret_io = 0u32;
        unsafe {
            let _ = DeviceIoControl(
                dh,
                FSCTL_ALLOW_EXTENDED_DASD_IO,
                null(),
                0,
                null_mut(),
                0,
                &mut ret_io,
                null_mut(),
            );
        }

        let res = (|| -> Result<(), String> {
            let total = std::fs::metadata(image_path).map_err(|e| e.to_string())?.len();
            let mut src = File::open(image_path).map_err(|e| e.to_string())?;
            let mut buf = vec![0u8; 4 << 20]; // 4 MiB sector-aligned buffer
            let mut written = 0u64;
            let t0 = Instant::now();
            println!(
                "[USB 굽기] {} ({}, {} GB)에 3.19 GB Live-USB 이미지를 직접 기록 중...",
                disk.device_id, disk.model, disk.size_gb
            );
            while written < total {
                let mut filled = 0usize;
                while filled < buf.len() {
                    let n = src.read(&mut buf[filled..]).map_err(|e| e.to_string())?;
                    if n == 0 {
                        break;
                    }
                    filled += n;
                }
                if filled == 0 {
                    break;
                }
                // Pad final chunk to 512-byte sector boundary if needed
                let aligned_len = (filled + 511) & !511;
                if aligned_len > filled {
                    buf[filled..aligned_len].fill(0);
                }
                let mut out_bytes = 0u32;
                let ok_w = unsafe {
                    WriteFile(
                        dh,
                        buf.as_ptr(),
                        aligned_len as u32,
                        &mut out_bytes,
                        null_mut(),
                    )
                };
                if ok_w == 0 || (out_bytes as usize) != aligned_len {
                    let err = unsafe { GetLastError() };
                    return Err(format!("USB 섹터 쓰기 오류 (WinError {})", err));
                }
                written += filled as u64;
                let pct = (written * 100) / total;
                let secs = t0.elapsed().as_secs_f64().max(0.01);
                let mbps = (written as f64 / (1024.0 * 1024.0)) / secs;
                print!(
                    "\r  기록 진행률: {:3}% ({:.0} / {:.0} MiB, {:.1} MiB/s)",
                    pct,
                    written as f64 / (1024.0 * 1024.0),
                    total as f64 / (1024.0 * 1024.0),
                    mbps
                );
                let _ = std::io::stdout().flush();
            }
            println!();
            unsafe {
                let _ = FlushFileBuffers(dh);
                let _ = DeviceIoControl(
                    dh,
                    IOCTL_DISK_UPDATE_PROPERTIES,
                    null(),
                    0,
                    null_mut(),
                    0,
                    &mut ret_io,
                    null_mut(),
                );
            }
            Ok(())
        })();

        unsafe {
            CloseHandle(dh);
            for vh in locked_vols {
                let mut r = 0u32;
                let _ = DeviceIoControl(vh, FSCTL_UNLOCK_VOLUME, null(), 0, null_mut(), 0, &mut r, null_mut());
                CloseHandle(vh);
            }
        }
        std::thread::sleep(std::time::Duration::from_millis(1800));
        res
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_owner_backup_is_never_erased() {
        let root = std::env::temp_dir().join(format!("kt-owner-backup-{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        fs::create_dir_all(root.join("CT1105_STOCK_INPUTS")).unwrap();
        assert_eq!(owner_backup(&root), None);
        // The image does not exist and the device name is invalid: only the guard may answer.
        let disk = PhysicalUsbDisk {
            device_id: "no-such-disk".into(),
            model: String::new(),
            size_bytes: MIN_USB_BYTES,
            size_gb: 3.4,
            mounted_paths: vec![root.clone()],
        };
        for name in ["ct1105-stock-0123456789ab", "CT1105-BACKUP-1234abcd", "ct1105-stock-bootargs"] {
            let dir = root.join(name);
            fs::create_dir(&dir).unwrap();
            assert_eq!(owner_backup(&root), Some(dir.clone()));
            let err = flash_image_to_usb_disk(&root.join("none.img"), &disk, Path::new("/nowhere")).unwrap_err();
            assert!(err.contains(name), "{err}");
            fs::remove_dir(&dir).unwrap();
        }
        fs::remove_dir_all(&root).unwrap();
    }
}
