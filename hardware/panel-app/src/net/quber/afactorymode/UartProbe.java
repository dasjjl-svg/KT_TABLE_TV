package net.quber.afactorymode;

import android.content.Context;
import android.os.Build;
import android.os.Process;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.system.Os;
import android.system.OsConstants;
import android.system.StructStat;
import java.io.File;
import java.io.FileDescriptor;
import java.lang.reflect.Method;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.util.Iterator;
import org.json.JSONObject;

public final class UartProbe {
    private static boolean started;
    private static native String runNative(String nonce);

    private UartProbe() { }

    private static final String REASONS = "uart_roundtrip_confirmed|uart_already_started|uart_preflight|uart_console_active|uart_console_unavailable|uart_native_library|uart_native_result|uart_native_preflight|uart_device_identity|uart_open|uart_device_changed|uart_probe_busy|uart_signal_guard|uart_termios_read|uart_baud_set|uart_termios_set|uart_termios_readback|uart_ready_write|uart_timeout|uart_cancelled|uart_read_poll|uart_read|uart_input_limit|uart_ack_write|uart_termios_restore_failed|uart_signal_restore_failed|uart_helper_unavailable|uart_attempt_interrupted";
    private static final String[] BOOLS = {"deviceVerified", "readyWritten", "matched", "ackWritten", "termiosChanged", "termiosRestored"};

    private static JSONObject freshEvidence() throws Exception {
        byte[] random = new byte[8];
        new SecureRandom().nextBytes(random);
        StringBuilder token = new StringBuilder();
        for (byte value : random) {
            token.append("0123456789abcdef".charAt((value >>> 4) & 15));
            token.append("0123456789abcdef".charAt(value & 15));
        }
        JSONObject uart = new JSONObject();
        uart.put("schema", 1); uart.put("nonce", token.toString());
        uart.put("consoleState", "unobserved"); uart.put("maximumMs", 25000);
        uart.put("receivedBytes", 0); uart.put("receivedLines", 0);
        uart.put("nativeSha256", UartProbeBuildConfig.SHA256);
        for (String key : BOOLS) uart.put(key, false);
        return uart;
    }

    static JSONObject failureResult(String reason) throws Exception {
        if (!"uart_helper_unavailable".equals(reason) && !"uart_attempt_interrupted".equals(reason)) {
            throw new IllegalArgumentException("uart_fallback_reason");
        }
        return result("error", reason, freshEvidence());
    }

    public static synchronized JSONObject run() throws Exception {
        JSONObject uart = freshEvidence();
        String status = "error", reason = "uart_preflight";
        if (started) return result(status, "uart_already_started", uart);
        started = true;
        try {
            if (Process.myUid() != 0 || Os.getuid() != 0 || Os.geteuid() != 0
                    || !"CT1105_SB".equals(Build.MODEL) || Build.VERSION.SDK_INT != 22
                    || !"armeabi-v7a".equals(Build.CPU_ABI)) throw new IllegalStateException();
            Context context = MaintenanceRoot.systemContext();
            String apk = System.getenv("CLASSPATH");
            String caller = SystemBackupProtocol.panelPackage(apk);
            PackageInfo installed = context.getPackageManager().getPackageInfo(caller, PackageManager.GET_SIGNATURES);
            if (!apk.equals(installed.applicationInfo.sourceDir) || !apk.equals(new File(apk).getCanonicalPath())) {
                throw new IllegalStateException();
            }
            StructStat archive = Os.lstat(apk);
            if (!OsConstants.S_ISREG(archive.st_mode) || (archive.st_uid != 0 && archive.st_uid != 1000)
                    || (archive.st_mode & 0022) != 0 || archive.st_size < 1 || archive.st_size > 2 * 1024 * 1024) {
                throw new IllegalStateException();
            }
            MaintenanceRoot.verifySignedArchive(context, new File(apk), caller, installed.versionCode);
            reason = "uart_console_unavailable";
            uart.put("consoleState", "unavailable");
            Method getter = Class.forName("android.os.SystemProperties").getMethod("get", String.class);
            String console = (String) getter.invoke(null, "init.svc.console");
            if (!"".equals(console) && !"stopped".equals(console)) {
                uart.put("consoleState", "active");
                return result("error", "uart_console_active", uart);
            }
            uart.put("consoleState", "".equals(console) ? "absent" : "stopped");
            reason = "uart_native_library";
            System.load(verifiedLibrary(apk));
            MaintenanceRoot.checkTime();
            reason = "uart_native_result";
            String raw = runNative(uart.getString("nonce"));
            if (raw == null || raw.length() > 1024) throw new IllegalStateException();
            JSONObject nativeResult = new JSONObject(raw);
            exactKeys(nativeResult, "schema,status,reason,deviceVerified,readyWritten,matched,ackWritten,termiosChanged,termiosRestored,receivedBytes,receivedLines,maximumMs");
            if (!(nativeResult.get("schema") instanceof Integer) || nativeResult.getInt("schema") != 1
                    || !(nativeResult.get("maximumMs") instanceof Integer) || nativeResult.getInt("maximumMs") != 25000) {
                throw new IllegalStateException();
            }
            String nativeStatus = nativeResult.getString("status"), nativeReason = nativeResult.getString("reason");
            if (!nativeStatus.matches("ok|error") || !nativeReason.matches(REASONS)) throw new IllegalStateException();
            validateCounts(nativeResult);
            for (String key : BOOLS) {
                if (!(nativeResult.get(key) instanceof Boolean)) throw new IllegalStateException();
                uart.put(key, nativeResult.getBoolean(key));
            }
            uart.put("receivedBytes", nativeResult.getInt("receivedBytes"));
            uart.put("receivedLines", nativeResult.getInt("receivedLines"));
            status = nativeStatus; reason = nativeReason;
        } catch (Exception failure) { status = "error"; }
        catch (LinkageError failure) { status = "error"; }
        return result(status, reason, uart);
    }

    private static JSONObject result(String status, String reason, JSONObject uart) throws Exception {
        JSONObject value = new JSONObject();
        value.put("status", status); value.put("reason", reason); value.put("uart", uart);
        validateResult(value);
        return value;
    }

    public static void validateResult(JSONObject result) throws Exception {
        exactKeys(result, "status,reason,uart");
        Object status = result.get("status"), reason = result.get("reason");
        if (!(status instanceof String) || !((String)status).matches("ok|error")
                || !(reason instanceof String) || !((String)reason).matches(REASONS)) throw new IllegalArgumentException("uart_result");
        JSONObject uart = result.getJSONObject("uart");
        validateUart(uart);
        boolean success = "ok".equals(status);
        if (success != "uart_roundtrip_confirmed".equals(reason)) throw new IllegalArgumentException("uart_status");
        if (success) for (String key : BOOLS) if (!uart.getBoolean(key)) throw new IllegalArgumentException("uart_success");
        if ("uart_attempt_interrupted".equals(reason) || "uart_helper_unavailable".equals(reason)) {
            if (!"unobserved".equals(uart.getString("consoleState"))) throw new IllegalArgumentException("uart_fallback_state");
            for (String key : BOOLS) if (uart.getBoolean(key)) throw new IllegalArgumentException("uart_fallback_state");
        }
    }

    public static void validateUart(JSONObject uart) throws Exception {
        exactKeys(uart, "schema,nonce,consoleState,deviceVerified,readyWritten,matched,ackWritten,termiosChanged,termiosRestored,receivedBytes,receivedLines,maximumMs,nativeSha256");
        if (!(uart.get("schema") instanceof Integer) || uart.getInt("schema") != 1
                || !(uart.get("maximumMs") instanceof Integer) || uart.getInt("maximumMs") != 25000
                || !(uart.get("nonce") instanceof String) || !uart.getString("nonce").matches("[0-9a-f]{16}")
                || !(uart.get("nativeSha256") instanceof String) || !uart.getString("nativeSha256").matches("[0-9a-f]{64}")
                || !(uart.get("consoleState") instanceof String)
                || !uart.getString("consoleState").matches("unobserved|absent|stopped|active|unavailable")) {
            throw new IllegalArgumentException("uart_evidence");
        }
        for (String key : BOOLS) if (!(uart.get(key) instanceof Boolean)) throw new IllegalArgumentException("uart_boolean");
        validateCounts(uart);
        if ((!uart.getBoolean("readyWritten") && (uart.getInt("receivedBytes") != 0 || uart.getInt("receivedLines") != 0))
                || (uart.getBoolean("matched") && (uart.getInt("receivedBytes") < 35 || uart.getInt("receivedLines") < 1))) {
            throw new IllegalArgumentException("uart_receive_state");
        }
        if ((uart.getBoolean("matched") && !uart.getBoolean("readyWritten"))
                || (uart.getBoolean("ackWritten") && !uart.getBoolean("matched"))
                || (uart.getBoolean("readyWritten") && !uart.getBoolean("termiosChanged"))
                || (uart.getBoolean("termiosChanged") && !uart.getBoolean("deviceVerified"))
                || (uart.getBoolean("termiosRestored") && !uart.getBoolean("deviceVerified"))) {
            throw new IllegalArgumentException("uart_state");
        }
        if (!uart.getString("consoleState").matches("absent|stopped")) {
            for (String key : BOOLS) if (uart.getBoolean(key)) throw new IllegalArgumentException("uart_console_state");
        }
    }

    private static void validateCounts(JSONObject uart) throws Exception {
        for (String key : new String[]{"receivedBytes", "receivedLines"}) {
            if (!(uart.get(key) instanceof Integer) || uart.getInt(key) < 0 || uart.getInt(key) > 4096) {
                throw new IllegalArgumentException("uart_receive_count");
            }
        }
        if (uart.getInt("receivedLines") > uart.getInt("receivedBytes")) throw new IllegalArgumentException("uart_receive_count");
    }

    private static void exactKeys(JSONObject object, String keys) throws Exception {
        int count = 0;
        for (Iterator<String> i = object.keys(); i.hasNext();) {
            String key = i.next();
            if (!("," + keys + ",").contains("," + key + ",")) throw new IllegalArgumentException("uart_keys");
            count++;
        }
        if (count != keys.split(",").length) throw new IllegalArgumentException("uart_keys");
    }

    private static String verifiedLibrary(String apk) throws Exception {
        String parent = apk.substring(0, apk.lastIndexOf('/'));
        for (String directory : new String[]{parent, parent + "/lib", parent + "/lib/arm"}) {
            StructStat node = Os.lstat(directory);
            if (!OsConstants.S_ISDIR(node.st_mode) || (node.st_uid != 0 && node.st_uid != 1000)
                    || (node.st_mode & 0022) != 0 || !directory.equals(new File(directory).getCanonicalPath())) {
                throw new IllegalStateException("uart_native_directory");
            }
        }
        String path = parent + "/lib/arm/libhome_panel_uart.so";
        StructStat before = Os.lstat(path);
        if (!OsConstants.S_ISREG(before.st_mode) || (before.st_uid != 0 && before.st_uid != 1000)
                || (before.st_mode & 0022) != 0 || before.st_size < 1 || before.st_size > 262144) {
            throw new IllegalStateException("uart_native_file");
        }
        FileDescriptor fd = Os.open(path, OsConstants.O_RDONLY | OsConstants.O_NOFOLLOW
                | OsConstants.O_NONBLOCK | 02000000, 0);
        long deadline = System.nanoTime() + 2000000000L;
        try {
            if (!same(before, Os.fstat(fd))) throw new IllegalStateException("uart_native_changed");
            MessageDigest hash = MessageDigest.getInstance("SHA-256");
            byte[] buffer = new byte[8192];
            long size = 0;
            for (;;) {
                if (System.nanoTime() >= deadline) throw new IllegalStateException("uart_native_hash_timeout");
                int count = Os.read(fd, buffer, 0, buffer.length);
                if (count == 0) break;
                if (count < 0 || size + count > before.st_size) throw new IllegalStateException("uart_native_changed");
                hash.update(buffer, 0, count); size += count;
            }
            if (size != before.st_size || !same(before, Os.fstat(fd)) || !same(before, Os.lstat(path))) {
                throw new IllegalStateException("uart_native_changed");
            }
            StringBuilder actual = new StringBuilder();
            for (byte value : hash.digest()) {
                actual.append("0123456789abcdef".charAt((value >>> 4) & 15));
                actual.append("0123456789abcdef".charAt(value & 15));
            }
            if (!UartProbeBuildConfig.SHA256.equals(actual.toString())) throw new IllegalStateException("uart_native_hash");
        } finally { Os.close(fd); }
        return path;
    }

    private static boolean same(StructStat a, StructStat b) {
        return a.st_dev == b.st_dev && a.st_ino == b.st_ino && a.st_mode == b.st_mode && a.st_uid == b.st_uid
                && a.st_gid == b.st_gid && a.st_size == b.st_size && a.st_mtime == b.st_mtime && a.st_ctime == b.st_ctime;
    }
}
