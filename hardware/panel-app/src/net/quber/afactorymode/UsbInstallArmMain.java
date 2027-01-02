package net.quber.afactorymode;

import android.os.Build;
import android.os.Process;
import java.io.IOException;
import org.json.JSONObject;

/**
 * Root helper of button 3 on a stock CT1105: makes the next start boot the installer from the USB stick.
 *
 * It writes USB-first boot settings to bootargs2 and a command to misc. On the next start the stock
 * bootloader copies those settings to its SPI flash and clears misc. Nothing else on the TV is
 * written. UsbInstallFlow has the checks and the order.
 */
public final class UsbInstallArmMain {
    private UsbInstallArmMain() {}

    public static void main(String[] args) {
        int callerUid = Process.myUid();
        String status = "error";
        String reason = "arm_failed";
        String evidence = "caller_uid=" + callerUid + "\n";
        StockTv tv = null;
        UsbInstallFlow flow = null;
        try {
            if (args == null || args.length != 0) {
                reason = "helper_args_invalid";
            } else if (callerUid != 0) {
                reason = "helper_uid_invalid";
            } else if (!UsbInstallerModels.supports(Build.MODEL)) {
                reason = "unsupported_device_model";
            } else {
                tv = new StockTv();
                flow = new UsbInstallFlow(BoardProfiles.KNOWN, UsbInstallFlow.PINNED, tv);
                flow.arm();
                status = "ok";
                reason = "usb_installer_armed";
            }
        } catch (IllegalArgumentException bad) {
            reason = sanitizeCode(bad.getMessage(), "validation_failed");
        } catch (IOException io) {
            reason = sanitizeCode(io.getMessage(), "io_failed");
        } catch (Throwable error) {
            reason = "unexpected_arm_exception";
        }
        if (flow != null) evidence += flow.evidence() + tv.spiSummary();
        // The app accepts 2048 characters.
        if (evidence.length() > 2000) evidence = evidence.substring(0, 2000) + "\n";
        try {
            JSONObject reply = new JSONObject()
                    .put("version", 1)
                    .put("status", status)
                    .put("reason", reason)
                    .put("data", "")
                    .put("evidence", evidence);
            System.out.print(reply.toString());
            System.out.flush();
        } catch (Exception ignored) {
        }
    }

    static String sanitizeCode(String raw, String fallback) {
        if (raw != null && raw.matches("[a-z][a-z0-9_]{1,63}")) return raw;
        return fallback;
    }
}
