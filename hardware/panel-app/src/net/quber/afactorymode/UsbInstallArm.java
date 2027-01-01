package net.quber.afactorymode;

import android.content.Context;
import android.provider.Settings;
import java.util.concurrent.atomic.AtomicBoolean;

/** Starts the root helper that makes the next start boot the USB installer. */
final class UsbInstallArm {
    private static final AtomicBoolean RUNNING = new AtomicBoolean(false);

    private UsbInstallArm() {}

    static boolean start(final Context context, final KtApkExport.Callback callback) {
        if (context == null || callback == null) return false;
        if (!RUNNING.compareAndSet(false, true)) return false;
        new Thread(new Runnable() {
            @Override public void run() {
                KtApkExport.Result out;
                try {
                    out = execute(context);
                } finally {
                    RUNNING.set(false);
                }
                callback.complete(out);
            }
        }, "usb-install-arm").start();
        return true;
    }

    private static KtApkExport.Result execute(Context context) {
        if (Settings.Global.getInt(context.getContentResolver(), "adb_enabled", 0) != 1) {
            return new KtApkExport.Result(
                    "USB 디버깅이 아직 꺼져 있습니다.\n먼저 [개발자 옵션 열기]에서 '개발자 옵션'과 'USB 디버깅'을 켠 뒤 다시 눌러 주세요.",
                    "reason=adb_debugging_disabled");
        }
        try (AdbNetworkSetup.BackupAccess access = AdbNetworkSetup.beginUsbInstaller(context)) {
            BootMediaClient.Result res = BootMediaClient.armUsbInstall(context, access);
            if ("ok".equals(res.status)) {
                return new KtApkExport.Result(
                        "준비가 끝났습니다.\n\nUSB 메모리를 꽂아 둔 채로 전원 어댑터를 뽑았다가 다시 꽂으세요. "
                        + "TV가 켜지면 설치 프로그램 화면이 뜹니다. 거기서 [설치]를 끝내기 전에는 USB 없이 켜지지 않습니다.\n\n"
                        + "바꾸기 전의 부팅 설정은 USB의 ct1105-stock-bootargs 폴더에 저장했습니다.",
                        res.evidence);
            }
            String hint;
            if ("usb_vfat_mount_not_found".equals(res.reason)) {
                hint = "FAT32 USB 메모리를 찾지 못했습니다.";
            } else if ("installer_version_mismatch".equals(res.reason) || "installer_payload_missing".equals(res.reason)) {
                hint = "USB 설치 파일이 누락됐거나 버전이 다릅니다. 빈 USB에 v1.1.7 전체 묶음을 다시 준비하세요.";
            } else if ("install_files_missing".equals(res.reason) || "installer_image_missing".equals(res.reason)) {
                hint = "USB에 설치 파일(ct1105.img, ct1105 폴더)이 없습니다. 묶음을 USB 맨 위에 다시 풀어 주세요.";
            } else if (res.reason != null && res.reason.startsWith("env_")) {
                hint = "USB의 부팅 설정 파일이 손상됐거나 이 기능용이 아닙니다 (" + res.reason + "). 묶음을 다시 받아 주세요.";
            } else if (res.reason != null && res.reason.endsWith("_layout_unexpected")) {
                hint = "이 TV의 저장소 배치가 확인된 것과 다릅니다 (" + res.reason + "). TV는 바꾸지 않았습니다.";
            } else {
                hint = "준비하지 못했습니다 (" + res.reason + ").";
            }
            return new KtApkExport.Result(hint, "reason=" + res.reason + "\n" + res.evidence);
        } catch (Exception error) {
            String message = error.getMessage() == null ? error.getClass().getSimpleName() : error.getMessage();
            return new KtApkExport.Result(
                    "시작하지 못했습니다.\n개발자 옵션의 'USB 디버깅'이 켜져 있는지 확인해 주세요.", "error=" + message);
        }
    }
}
