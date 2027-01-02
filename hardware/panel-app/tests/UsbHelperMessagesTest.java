package net.quber.afactorymode;

/** A reason that stays must not send people into a retry loop, and one that passes must say what to do. */
public final class UsbHelperMessagesTest {
    private static final String[] PERMANENT = {
        "bootloader_unreviewed", "boot_slot_unknown", "boot_slot_unsupported", "fastplay_in_use", "deviceinfo_invalid",
        "bootargs1_unreviewed", "bootargs2_unreviewed", "bootargs2_signature_unreviewed", "bl31_unreviewed",
        "bw_env_bootcmd_unexpected", "bw_env_result_mismatch", "secure_key_invalid", "kernel_mismatch", "platform_mismatch",
        "spi_env_hash_mismatch", "spi_env_signature_invalid", "spi_env_signature_missing",
        "trustedcore_signature_invalid", "trustedcore_header_invalid", "kernel_signature_invalid", "kernel_truncated",
        "kernel_size_invalid", "kernel_layout_unexpected", "bootargs2_layout_unexpected", "misc_node_missing",
        "unsupported_device_model", "release_without_bw", "stock_settings_not_in_use", "stock_folder_conflict", "some_new_reason"
    };
    private static final String[] PASSING = {
        "controller_state_changed", "controller_active", "controller_error", "registers_changed_between_snapshots",
        "clock_changed_during_snapshot", "timeout", "array_mismatch", "flash_status_busy", "arm_deadline_passed",
        "tv_changed_during_checks"
    };

    public static void main(String[] args) {
        for (String reason : PERMANENT) {
            for (String text : new String[]{UsbHelperMessages.arm(reason), UsbHelperMessages.export(reason, true)}) {
                check(!text.contains("다시 시도") && !text.contains("다시 꽂고") && !text.contains("전원과 USB") && !text.contains("다시 눌러 주세요"),
                        reason + " says retry: " + text);
            }
            check(UsbHelperMessages.arm(reason).endsWith("TV는 바꾸지 않았습니다."), reason + " unchanged");
        }
        for (String reason : PASSING) {
            check(UsbHelperMessages.arm(reason).contains("전원 어댑터를 뽑았다가 다시 꽂고"), reason + " power cycle");
            check(UsbHelperMessages.arm(reason).contains(reason), reason + " code");
        }
        // After these something may have been written, so the text must not claim otherwise.
        for (String reason : new String[]{"tv_rollback_failed", "helper_timeout_no_retry", "helper_transfer_failed", "helper_failed_no_retry",
                "bootargs2_write_failed", "misc_write_failed"}) {
            check(!UsbHelperMessages.arm(reason).contains("바꾸지 않았습니다"), reason + " claims unchanged");
        }
        check(UsbHelperMessages.arm("helper_already_running").contains("바꾸지 않았습니다"), "already_running");
        String settings = UsbHelperMessages.arm("stock_settings_not_in_use");
        check(settings.contains("다시 눌러도 결과는 같습니다") && settings.contains("②번") && settings.contains("info.txt")
                && settings.contains("GitHub 이슈") && settings.contains("(stock_settings_not_in_use)"), "settings_not_in_use");
        String conflict = UsbHelperMessages.arm("stock_folder_conflict");
        check(conflict.contains("업데이트") && conflict.contains("PC로 옮겨") && conflict.contains("그 폴더가 없는 USB"), "folder_conflict");
        String unknown = UsbHelperMessages.unknownService();
        check(unknown.contains("SHA-256") && unknown.contains("GitHub 이슈") && !unknown.contains("다시 시도"), "unknown_service");
        check(UsbHelperMessages.export("timeout", true).contains("info.txt") && !UsbHelperMessages.export("timeout", false).contains("info.txt"), "diagnostics_note");
        check(UsbHelperMessages.diagnostics("export_not_for_bw").contains("CT1105-BW")
                && UsbHelperMessages.diagnostics("kernel_mismatch").contains("kernel_mismatch"), "diagnostics");
        check(UsbHelperMessages.afterExport("a=1\n").isEmpty() && UsbHelperMessages.afterExport("diagnostics=saved\n").contains("private")
                && UsbHelperMessages.afterExport("diagnostics=usb_write_failed\n").contains("저장하지 못했습니다"), "after_export");
        check(UsbHelperMessages.arm("installer_version_mismatch").contains("v" + UsbInstallerRelease.VERSION), "version");
        for (String reason : new String[]{null, "", "security_preconditions", "device_mismatch", "binder_still_in_flight", "x"}) {
            check(UsbHelperMessages.notStarted(reason).length() > 10, "not_started");
        }
        check(UsbHelperMessages.arm(null).length() > 10 && UsbHelperMessages.export(null, false).length() > 10, "null_reason");
        System.out.println("UsbHelperMessagesTest ok");
    }

    private static void check(boolean ok, String what) { if (!ok) throw new AssertionError(what); }
}
