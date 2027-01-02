package net.quber.afactorymode;

import android.content.Context;
import android.os.PowerManager;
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
        PowerManager.WakeLock awake = LiveUsbStockExport.stayAwake(context, "home-panel:usb-install-arm");
        try (AdbNetworkSetup.BackupAccess access = AdbNetworkSetup.beginUsbInstaller(context)) {
            BootMediaClient.Result res = BootMediaClient.armUsbInstall(context, access);
            if (!"ok".equals(res.status)) {
                return new KtApkExport.Result(UsbHelperMessages.arm(res.reason), "reason=" + res.reason + "\n" + res.evidence);
            }
            return new KtApkExport.Result(
                    "준비가 끝났습니다.\n\n1) USB 메모리를 꽂아 둔 채로 전원 어댑터를 뽑았다가 다시 꽂으세요.\n"
                    + "2) USB 구동용으로 만든 USB는 8초 뒤 그 시스템을 시작합니다. 메뉴를 쓰려면 그 전에 리모컨의 아무 키나 누르세요.\n"
                    + "3) 내장 저장소에 설치하려면 메뉴의 [USB에 백업]으로 순정 백업을 먼저 만들고 [설치]를 진행하세요. 그 백업이 있어야 나중에 순정으로 되돌릴 수 있습니다.\n\n"
                    + "설치를 끝내거나 [순정 복원]으로 부팅 설정을 되돌리기 전에는 USB 없이 켜지지 않을 수 있습니다.\n\n"
                    + "바꾸기 전의 부팅 설정은 USB의 ct1105-stock-로 시작하는 폴더에 저장했습니다. 지우지 말고 PC에도 복사해 두세요.",
                    res.evidence);
        } catch (Exception error) {
            return LiveUsbStockExport.notStarted(error);
        } finally {
            LiveUsbStockExport.release(awake);
        }
    }
}
