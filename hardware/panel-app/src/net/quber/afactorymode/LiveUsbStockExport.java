package net.quber.afactorymode;

import android.content.Context;
import android.os.PowerManager;
import android.provider.Settings;
import java.util.concurrent.atomic.AtomicBoolean;

final class LiveUsbStockExport {
    private static final AtomicBoolean RUNNING = new AtomicBoolean(false);
    private static final long WAKE_BUDGET_MS = 660000L;

    private LiveUsbStockExport() {}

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
        }, "liveusb-stock-export").start();
        return true;
    }

    private static KtApkExport.Result execute(Context context) {
        if (Settings.Global.getInt(context.getContentResolver(), "adb_enabled", 0) != 1) {
            return new KtApkExport.Result(
                    "USB 디버깅이 아직 꺼져 있습니다.\n먼저 ①번 [개발자 옵션 열기] 버튼을 눌러 '개발자 옵션'과 'USB 디버깅'을 모두 켠 뒤 다시 눌러 주세요.",
                    "reason=adb_debugging_disabled");
        }
        PowerManager.WakeLock awake = null;
        try {
            PowerManager pm = (PowerManager) context.getSystemService(Context.POWER_SERVICE);
            if (pm != null) {
                awake = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "home-panel:liveusb-export");
                awake.acquire(WAKE_BUDGET_MS);
            }
            try (AdbNetworkSetup.BackupAccess access = AdbNetworkSetup.beginUsbInstaller(context)) {
                BootMediaClient.Result res = BootMediaClient.exportLiveUsbStockInputs(context, access);
                if ("ok".equals(res.status)) {
                    return new KtApkExport.Result(
                            "추출 완료! USB 메모리의 CT1105_STOCK_INPUTS 폴더에 순정 부트파일(fastboot.bin · bl31.bin · 무선 펌웨어)을 모두 저장하고 SHA-256 읽기로 검증했습니다.\n\n"
                            + "이제 본체 전원을 끄고 USB 메모리를 뽑아 PC에 꽂은 뒤 [2단계: Live-USB 만들기]를 실행해 주세요!",
                            res.evidence);
                }
                String hint = "usb_vfat_mount_not_found".equals(res.reason)
                        ? "꽂혀 있는 FAT32 USB 메모리를 찾지 못했습니다. USB가 FAT32로 인식되어 있는지 확인해 주세요."
                        : "추출이 완료되지 않았습니다 (" + res.reason + "). 전원과 USB 연결을 확인한 뒤 다시 시도해 주세요.";
                return new KtApkExport.Result(hint, "reason=" + res.reason + "\n" + res.evidence);
            }
        } catch (Exception error) {
            String msg = error.getMessage() == null ? error.getClass().getSimpleName() : error.getMessage();
            return new KtApkExport.Result(
                    "순정 부트파일 추출을 시작하지 못했습니다.\n개발자 옵션의 'USB 디버깅'이 켜져 있는지 확인해 주세요.",
                    "error=" + msg);
        } finally {
            if (awake != null && awake.isHeld()) {
                try { awake.release(); } catch (Exception ignored) {}
            }
        }
    }
}
