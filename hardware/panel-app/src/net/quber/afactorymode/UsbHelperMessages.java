package net.quber.afactorymode;

/**
 * What the screen says for each reason code of buttons 2 and 3. A reason that stays the same however
 * often the button is pressed must not tell people to check the power and try again.
 */
final class UsbHelperMessages {
    private static final String UNCHANGED = "TV는 바꾸지 않았습니다.";
    private static final String REPORT = "다시 눌러도 결과는 같습니다. 아래 내용을 프로젝트 GitHub 이슈에 올려 주세요.";
    private static final String POWER_CYCLE = "전원 어댑터를 뽑았다가 다시 꽂고, TV가 켜진 뒤 한 번만 다시 눌러 주세요.";

    private UsbHelperMessages() {}

    /** The library that runs the helper is not one of the known builds, so no button can work here. */
    static String unknownService() {
        return "이 TV의 KT 소프트웨어는 아직 확인하지 못한 버전입니다. 잘못된 명령이 실행될 수 있어 아무것도 하지 않았습니다.\n"
                + "다시 눌러도 결과는 같습니다. 아래의 모델명, 라이브러리 크기와 SHA-256을 프로젝트 GitHub 이슈에 올려 주시면 확인하겠습니다.";
    }

    /** The helper was never started: reasons from AdbNetworkSetup. */
    static String notStarted(String reason) {
        if (reason == null) reason = "";
        if (reason.equals("security_preconditions") || reason.equals("security_preconditions_changed")) {
            return "개발자 옵션의 'USB 디버깅'이 꺼져 있거나 이 TV의 보안 설정이 확인된 것과 다릅니다. 'USB 디버깅'을 확인해 주세요.";
        }
        if (reason.equals("device_mismatch")) return "이 모델은 지원하지 않습니다. " + UNCHANGED;
        if (reason.equals("operation_in_progress") || reason.equals("binder_still_in_flight")) {
            return "앞에서 시작한 작업이 아직 끝나지 않았습니다. 끝날 때까지 기다려 주세요.";
        }
        return "시작하지 못했습니다 (" + reason + "). " + UNCHANGED + "\n" + POWER_CYCLE;
    }

    static String arm(String reason) {
        if (reason == null) reason = "";
        if (reason.equals("tv_rollback_failed")) {
            return "TV에 쓴 부팅 설정을 확인하지 못했고 원래대로 되돌리지도 못했습니다. 전원을 뽑지 말고 ③번을 한 번 더 눌러 주세요. "
                    + "그래도 같으면 전원을 켠 채로 아래 내용을 프로젝트 GitHub 이슈에 올려 주세요.";
        }
        if (reason.equals("bootargs2_write_failed") || reason.equals("misc_write_failed")) {
            return "TV에 쓰지 못해 원래대로 되돌렸습니다 (" + reason + "). ③번을 한 번만 다시 눌러 주세요.";
        }
        if (reason.startsWith("helper_") && !reason.equals("helper_already_running") && !reason.equals("helper_lock_failed")) {
            return "작업이 끝났는지 확인하지 못했습니다 (" + reason + "). USB를 꽂아 둔 채 10분 정도 기다린 뒤 ③번을 다시 눌러 주세요. "
                    + "이미 준비된 TV에서는 다시 눌러도 저장해 둔 원본이 바뀌지 않습니다.";
        }
        return common(reason) + "\n" + UNCHANGED;
    }

    static String export(String reason, boolean diagnosticsSaved) {
        if (reason == null) reason = "";
        String text = reason.startsWith("helper_") && !reason.equals("helper_already_running")
                ? "추출이 끝났는지 확인하지 못했습니다 (" + reason + "). " + POWER_CYCLE : common(reason);
        return diagnosticsSaved ? text + "\n\n" + DIAGNOSTICS : text;
    }

    static final String DIAGNOSTICS = "진단 파일은 USB의 ct1105-diag-로 시작하는 폴더에 저장했습니다. 그 안의 info.txt만 공개해도 됩니다. "
            + "private 폴더에는 이 TV의 식별 정보가 들어 있을 수 있으니 올리지 마세요.";

    /** The full export is there. A TV that button 3 refuses gets the diagnostic folder as well. */
    static String afterExport(String evidence) {
        if (evidence.contains("diagnostics=saved\n")) return "\n\n" + DIAGNOSTICS;
        return evidence.contains("diagnostics=") ? "\n\n③번이 이 TV에서 멈춘 이유를 알려면 진단 파일(info.txt)도 필요한데, 저장하지 못했습니다. "
                + "USB의 빈 공간을 확인하고 ②번을 다시 눌러 주세요." : "";
    }

    /** Button 2 on a TV that gets the diagnostic folder instead of the full export. */
    static String diagnostics(String exportReason) {
        String why = "export_not_for_bw".equals(exportReason)
                ? "CT1105-BW 계열 본체입니다. 이 본체에는 ②번의 순정 부트파일 추출이 필요하지 않아 진단 파일만 만들었습니다."
                : "이 TV의 소프트웨어나 부트로더가 확인된 것과 달라 순정 부트파일 대신 진단 파일을 만들었습니다 (" + exportReason + ").";
        return why + "\n\n" + DIAGNOSTICS;
    }

    private static String common(String reason) {
        String code = " (" + reason + ").";
        // The USB stick.
        if (reason.equals("usb_vfat_mount_not_found")) return "FAT32 USB 메모리를 찾지 못했습니다. FAT32로 만든 USB를 꽂고 다시 눌러 주세요.";
        if (reason.equals("release_without_bw")) {
            return "이 도우미 앱에는 CT1105-BW 설치 파일의 확인 값이 들어 있지 않습니다. CT1105-BW를 지원하는 묶음의 앱으로 바꿔 주세요.";
        }
        if (reason.equals("installer_version_mismatch") || reason.equals("installer_payload_missing")
                || reason.equals("manifest_invalid") || reason.equals("env_not_in_manifest")) {
            return "USB 설치 파일이 누락됐거나 이 앱과 버전이 다릅니다. v" + UsbInstallerRelease.VERSION + " 전체 묶음으로 USB를 다시 준비하세요.";
        }
        if (reason.equals("install_files_missing") || reason.equals("installer_image_missing")) {
            return "USB에 설치 파일(ct1105.img, ct1105 폴더)이 없습니다. 묶음을 USB 맨 위에 다시 풀어 주세요.";
        }
        if (reason.equals("bw_installer_missing") || reason.equals("bw_installer_damaged")) {
            return "USB의 CT1105-BW 설치 파일(kttvboot.img)이 없거나 손상됐습니다. v" + UsbInstallerRelease.VERSION
                    + " 전체 묶음으로 USB를 다시 준비하세요.";
        }
        if (reason.startsWith("env_")) return "USB의 부팅 설정 파일이 손상됐거나 이 기능용이 아닙니다" + code + " 묶음을 다시 받아 주세요.";
        if (reason.equals("stock_folder_conflict")) {
            return "USB의 ct1105-stock- 폴더에 저장된 원본이 이 TV의 지금 상태와 다릅니다. 그 폴더를 만든 뒤에 KT 소프트웨어가 업데이트됐을 수 있습니다. "
                    + "순정으로 되돌릴 때 필요한 파일이라 덮어쓰지 않았습니다.\n"
                    + "그 폴더를 PC로 옮겨 보관하고, 그 폴더가 없는 USB로 ③번을 다시 진행해 주세요.";
        }
        if (reason.equals("stock_originals_missing")) {
            return "이 TV는 이미 USB로 부팅하도록 준비된 상태이고, 원래 부팅 설정을 저장한 폴더가 이 USB에 없습니다. "
                    + "처음 ③번을 눌렀을 때 쓴 USB를 꽂아 주세요. 그 USB의 ct1105-stock- 폴더가 있어야 순정으로 되돌릴 수 있습니다.";
        }
        if (reason.startsWith("usb_")) {
            return "USB에 저장하지 못했습니다" + code + " 빈 공간이 10MB 이상인지, 쓰기 금지 상태가 아닌지 확인하고, 계속되면 다른 USB를 써 주세요. "
                    + "이 USB에 ct1105-stock-으로 시작하는 폴더가 있으면 새 USB의 맨 위에 먼저 복사하세요.";
        }
        // Another helper, or something that changed while it ran.
        if (reason.equals("helper_already_running")) return "앞에서 시작한 작업이 아직 끝나지 않았습니다. 10분 정도 기다린 뒤 다시 눌러 주세요.";
        if (reason.equals("arm_deadline_passed") || reason.equals("tv_changed_during_checks")
                || reason.equals("timeout") || reason.equals("interrupted")
                || reason.startsWith("registers_changed_") || reason.startsWith("clock_") || reason.startsWith("controller_")
                || reason.startsWith("flash_status_") || reason.startsWith("status_changed") || reason.startsWith("array_")
                || reason.startsWith("restore_failed") || reason.startsWith("suspicious_")) {
            return "이번에는 플래시를 끝까지 확인하지 못했습니다" + code + " " + POWER_CYCLE;
        }
        if (reason.equals("io_failed") || reason.equals("read_failed") || reason.equals("short_read")) {
            return "TV나 USB의 파일을 읽거나 쓰지 못했습니다" + code + " USB가 제대로 꽂혀 있는지 확인한 뒤 한 번만 다시 눌러 주세요.";
        }
        // The TV itself. None of these goes away by pressing the button again.
        if (reason.equals("bootloader_unreviewed")) {
            return "이 TV의 부트로더는 확인된 종류가 아닙니다. CT1105-BB이거나 아직 보지 못한 버전일 수 있습니다. "
                    + "다시 눌러도 결과는 같습니다. ②번으로 진단 파일을 만들어 info.txt를 프로젝트 GitHub 이슈에 올려 주세요.";
        }
        if (reason.equals("stock_settings_not_in_use")) {
            return "이 TV의 지금 부팅 설정이 확인된 순정 설정과 다릅니다" + code
                    + " 이대로 바꾸면 순정으로 되돌릴 수 없어 멈췄습니다. "
                    + "다시 눌러도 결과는 같습니다. ②번으로 진단 파일을 만들어 info.txt를 프로젝트 GitHub 이슈에 올려 주세요.";
        }
        if (reason.equals("boot_slot_unsupported")) {
            return "이 CT1105-BW는 확인된 것과 다른 시스템 영역(슬롯)으로 켜져 있습니다" + code + " " + REPORT;
        }
        if (reason.equals("misc_in_use")) {
            return "KT 소프트웨어 업데이트나 초기화가 예약되어 있습니다" + code + " TV를 한 번 다시 켜서 그 작업을 끝낸 뒤 눌러 주세요.";
        }
        if (reason.equals("fastplay_in_use")) {
            return "LineageOS 부팅 이미지를 둘 영역이 비어 있지 않습니다" + code + " " + REPORT;
        }
        if (reason.endsWith("_signature_missing") || reason.endsWith("_hash_mismatch") || reason.endsWith("_signature_invalid")
                || reason.endsWith("_header_invalid") || reason.endsWith("_size_invalid") || reason.endsWith("_truncated")
                || reason.equals("secure_key_invalid")) {
            return "이 TV의 부트로더가 켤 때마다 검사하는 서명이 맞지 않습니다" + code
                    + " 이대로 부팅 설정을 바꾸면 TV가 켜지지 않을 수 있어 멈췄습니다. " + REPORT;
        }
        if (reason.endsWith("_layout_unexpected") || reason.endsWith("_node_missing")) {
            return "이 TV의 저장소 배치가 확인된 것과 다릅니다" + code + " " + REPORT;
        }
        if (reason.endsWith("_unreviewed") || reason.startsWith("bw_env_") || reason.equals("kernel_mismatch")
                || reason.equals("platform_mismatch") || reason.equals("boot_slot_unknown") || reason.equals("deviceinfo_invalid")
                || reason.equals("unsupported_device_model")) {
            return "이 TV의 소프트웨어가 확인된 것과 다릅니다" + code + " " + REPORT;
        }
        return "작업을 끝내지 못했습니다" + code + " " + REPORT;
    }
}
