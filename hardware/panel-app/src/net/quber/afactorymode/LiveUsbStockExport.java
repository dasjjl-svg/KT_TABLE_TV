package net.quber.afactorymode;

import android.content.Context;
import android.os.Build;
import android.os.PowerManager;
import android.provider.Settings;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

final class LiveUsbStockExport {
    private static final AtomicBoolean RUNNING = new AtomicBoolean(false);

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
        PowerManager.WakeLock awake = stayAwake(context, "home-panel:liveusb-export");
        try (AdbNetworkSetup.BackupAccess access = AdbNetworkSetup.beginUsbInstaller(context)) {
            BootMediaClient.Result res = BootMediaClient.exportLiveUsbStockInputs(context, access);
            if ("ok".equals(res.status) && "stock_inputs_exported_to_usb".equals(res.reason)) {
                return new KtApkExport.Result(
                        "추출 완료! USB 메모리의 CT1105_STOCK_INPUTS 폴더에 순정 부트파일(fastboot.bin · bl31.bin · 무선 펌웨어)을 모두 저장하고 SHA-256 읽기로 검증했습니다.\n\n"
                        + "이 폴더를 PC에도 복사해 두세요. 이 TV의 부트파일이므로 남에게 주지 마세요. 설치하거나 USB로 구동하려면 ③번을 누르세요."
                        + UsbHelperMessages.afterExport(res.evidence),
                        res.evidence);
            }
            String detail = "reason=" + res.reason + "\n" + res.evidence;
            if ("ok".equals(res.status)) {
                Matcher why = Pattern.compile("(?m)^export_reason=([a-z0-9_]+)$").matcher(res.evidence);
                return new KtApkExport.Result(UsbHelperMessages.diagnostics(why.find() ? why.group(1) : ""), detail);
            }
            return new KtApkExport.Result(
                    UsbHelperMessages.export(res.reason, res.evidence.contains("diagnostics=saved\n")), detail);
        } catch (Exception error) {
            return notStarted(error);
        } finally {
            release(awake);
        }
    }

    static KtApkExport.Result notStarted(Exception error) {
        if (error instanceof HiSysManagerBuilds.UnknownBuild) {
            return new KtApkExport.Result(UsbHelperMessages.unknownService(),
                    "reason=service_build_unknown\nmodel=" + Build.MODEL + "\n" + ((HiSysManagerBuilds.UnknownBuild) error).measured);
        }
        String reason = error.getMessage() == null ? error.getClass().getSimpleName() : error.getMessage();
        return new KtApkExport.Result(UsbHelperMessages.notStarted(reason), "reason=" + reason);
    }

    static PowerManager.WakeLock stayAwake(Context context, String tag) {
        PowerManager manager = (PowerManager) context.getSystemService(Context.POWER_SERVICE);
        if (manager == null) return null;
        PowerManager.WakeLock awake = manager.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, tag);
        awake.acquire(AdbNetworkSetup.USB_HELPER_TIMEOUT_MS + 30000L);
        return awake;
    }

    static void release(PowerManager.WakeLock awake) {
        if (awake == null || !awake.isHeld()) return;
        try { awake.release(); } catch (RuntimeException expired) {}
    }
}
