package net.quber.afactorymode;

import android.app.ActivityManager;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.os.Build;
import android.os.SystemClock;
import android.system.ErrnoException;
import android.system.Os;
import android.system.OsConstants;
import android.system.StructStat;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileDescriptor;
import java.io.InputStream;
import java.security.MessageDigest;
import java.util.Arrays;
import java.util.Iterator;
import java.util.List;
import org.json.JSONObject;

public final class FactoryOverlayProbe {
    private static final String[] BOOLS = {"windowVerified", "processVerified", "serviceStopRequested", "serviceStopped", "signalSent", "processGone", "windowGone"};
    private static final String KEYS = "schema,bdinfoState,factoryFlagState,windowCount,matchingWindowCount,pid,windowVerified,processVerified,serviceStopRequested,serviceStopped,signalSent,processGone,windowGone";
    private static final ComponentName SERVICE = new ComponentName(FactoryOverlayPolicy.PACKAGE, FactoryOverlayPolicy.COMPONENT);
    private final long deadline = SystemClock.elapsedRealtime() + 25000L;
    private final ActivityManager manager;
    private final Context context;

    private FactoryOverlayProbe(Context context) {
        this.context = context; this.manager = (ActivityManager)context.getSystemService(Context.ACTIVITY_SERVICE);
    }

    public static JSONObject inspectAndDismiss(Context context) throws Exception {
        JSONObject report = fresh();
        String reason = "overlay_preflight";
        try {
            if (context == null || Os.getuid() != 0 || Os.geteuid() != 0 || android.os.Process.myUid() != 0
                    || !"CT1105_SB".equals(Build.MODEL) || Build.VERSION.SDK_INT != 22 || !"armeabi-v7a".equals(Build.CPU_ABI)) {
                throw new IllegalStateException();
            }
            FactoryOverlayProbe probe = new FactoryOverlayProbe(context);
            BdInfo bd = probe.bdinfo();
            report.put("bdinfoState", bd.state); report.put("factoryFlagState", probe.factoryFlag());
            reason = "overlay_dump_failed";
            FactoryOverlayPolicy.Windows windows = probe.windows();
            report.put("windowCount", windows.total); report.put("matchingWindowCount", windows.matching);
            if (windows.matching == 0) { report.put("windowGone", true); return result("ok", "overlay_absent", report); }
            report.put("pid", windows.pid); report.put("windowVerified", true);
            reason = "overlay_package_guard"; probe.verifyPackage();
            reason = "overlay_process_guard";
            probe.requireRunningProcess(windows.pid);
            FactoryOverlayPolicy.ProcessIdentity identity = probe.process(windows.pid);
            report.put("processVerified", true);
            if (!"present_deviceid".equals(bd.state)) return result("error", "overlay_bdinfo_not_ready", report);
            if (!"absent".equals(report.getString("factoryFlagState"))) return result("error", "overlay_factory_flag", report);
            reason = "overlay_service_guard"; probe.requireService(windows.pid);
            reason = "overlay_window_guard";
            FactoryOverlayPolicy.Windows current = probe.windows();
            reason = "overlay_process_changed";
            probe.requireRunningProcess(windows.pid);
            BdInfo beforeStop = probe.bdinfo();
            if (!Arrays.equals(bd.digest, beforeStop.digest)) throw new IllegalStateException();
            FactoryOverlayPolicy.requireMutation(beforeStop.state, probe.factoryFlag(), windows, current, identity, probe.process(windows.pid));
            probe.checkTime();
            reason = "overlay_service_stop";
            report.put("serviceStopRequested", true);
            probe.stopTargetService();
            long stopDeadline = Math.min(probe.deadline, SystemClock.elapsedRealtime() + 3000L);
            while (probe.servicePresent(windows.pid)) {
                if (SystemClock.elapsedRealtime() >= stopDeadline) throw new IllegalStateException();
                probe.checkTime(); SystemClock.sleep(100L);
            }
            report.put("serviceStopped", true);
            reason = "overlay_window_guard"; current = probe.windows();
            reason = "overlay_process_changed";
            probe.requireRunningProcess(windows.pid);
            BdInfo beforeSignal = probe.bdinfo();
            if (!Arrays.equals(bd.digest, beforeSignal.digest)) throw new IllegalStateException();
            FactoryOverlayPolicy.requireMutation(beforeSignal.state, probe.factoryFlag(), windows, current, identity, probe.process(windows.pid));
            if (probe.servicePresent(windows.pid)) throw new IllegalStateException();
            probe.checkTime();
            reason = "overlay_signal_failed";
            if (!identity.same(probe.process(windows.pid))) throw new IllegalStateException();
            Os.kill(windows.pid, OsConstants.SIGKILL);
            report.put("signalSent", true);
            reason = "overlay_not_cleared";
            long goneDeadline = Math.min(probe.deadline, SystemClock.elapsedRealtime() + 3000L);
            while (!probe.processGone(windows.pid)) {
                if (SystemClock.elapsedRealtime() >= goneDeadline) throw new IllegalStateException();
                probe.checkTime(); SystemClock.sleep(100L);
            }
            report.put("processGone", true);
            FactoryOverlayPolicy.Windows after = probe.windows();
            if (after.matching != 0) throw new IllegalStateException();
            report.put("windowGone", true);
            return result("ok", "overlay_dismissed", report);
        } catch (Deadline error) { reason = "overlay_deadline"; }
        catch (Exception error) { }
        catch (LinkageError error) { }
        return result("error", reason, report);
    }

    private void checkTime() throws Exception {
        MaintenanceRoot.checkTime();
        if (SystemClock.elapsedRealtime() >= deadline) throw new Deadline();
    }
    private static final class Deadline extends Exception { }

    private static final class BdInfo {
        final String state; final byte[] digest;
        BdInfo(String state, byte[] digest) { this.state = state; this.digest = digest; }
    }
    private BdInfo bdinfo() {
        byte[] bytes = null;
        try {
            bytes = readFile("/var/bdinfo", 16384, -1);
            return new BdInfo(FactoryOverlayPolicy.bdinfo(bytes), MessageDigest.getInstance("SHA-256").digest(bytes));
        } catch (ErrnoException error) {
            return new BdInfo(error.errno == OsConstants.ENOENT ? "missing" : "unreadable", null);
        } catch (Exception error) { return new BdInfo("unreadable", null); }
        finally { if (bytes != null) Arrays.fill(bytes, (byte)0); }
    }
    private String factoryFlag() {
        try { checkTime(); Os.lstat("/data/_pref/user_factory"); return "present"; }
        catch (ErrnoException error) { return error.errno == OsConstants.ENOENT ? "absent" : "unreadable"; }
        catch (Exception error) { return "unreadable"; }
    }

    private byte[] readFile(String path, int maximum, int owner) throws Exception {
        checkTime();
        StructStat before = Os.lstat(path);
        if (!OsConstants.S_ISREG(before.st_mode) || before.st_size > maximum
                || !FactoryOverlayPolicy.allowedOwner(owner, before.st_uid)) throw new IllegalStateException();
        FileDescriptor fd = Os.open(path, OsConstants.O_RDONLY | OsConstants.O_NOFOLLOW | OsConstants.O_NONBLOCK | 02000000, 0);
        try {
            if (!same(before, Os.fstat(fd))) throw new IllegalStateException();
            ByteArrayOutputStream output = new ByteArrayOutputStream(); byte[] buffer = new byte[4096];
            for (;;) {
                checkTime(); int count = Os.read(fd, buffer, 0, Math.min(buffer.length, maximum + 1 - output.size()));
                if (count == 0) break;
                if (count < 0 || output.size() + count > maximum) throw new IllegalStateException();
                output.write(buffer, 0, count);
            }
            if (!same(before, Os.fstat(fd)) || !same(before, Os.lstat(path))) throw new IllegalStateException();
            return output.toByteArray();
        } finally { Os.close(fd); }
    }
    private static boolean same(StructStat a, StructStat b) {
        return a.st_dev == b.st_dev && a.st_ino == b.st_ino && a.st_mode == b.st_mode && a.st_uid == b.st_uid
                && a.st_gid == b.st_gid && a.st_size == b.st_size && a.st_mtime == b.st_mtime && a.st_ctime == b.st_ctime;
    }

    private void verifyPackage() throws Exception {
        checkTime();
        PackageInfo pkg = context.getPackageManager().getPackageInfo(FactoryOverlayPolicy.PACKAGE, PackageManager.GET_SERVICES);
        String apk = pkg.applicationInfo.sourceDir;
        if (pkg.versionCode != 102 || pkg.applicationInfo.uid != 1000 || !"android.uid.system".equals(pkg.sharedUserId)
                || !FactoryOverlayPolicy.PACKAGE.equals(pkg.applicationInfo.processName)
                || !(apk.startsWith("/system/app/") || apk.startsWith("/system/priv-app/"))
                || !apk.equals(new File(apk).getCanonicalPath())) throw new IllegalStateException();
        byte[] bytes = readFile(apk, 262144, 0);
        try {
            if (!FactoryOverlayPolicy.APK_SHA256.equals(hex(MessageDigest.getInstance("SHA-256").digest(bytes)))) throw new IllegalStateException();
        } finally { Arrays.fill(bytes, (byte)0); }
    }
    private static String hex(byte[] bytes) {
        StringBuilder output = new StringBuilder();
        for (byte value : bytes) { output.append("0123456789abcdef".charAt((value >>> 4) & 15)); output.append("0123456789abcdef".charAt(value & 15)); }
        return output.toString();
    }
    private void requireRunningProcess(int pid) throws Exception {
        checkTime(); int found = 0;
        List<ActivityManager.RunningAppProcessInfo> processes = manager.getRunningAppProcesses();
        if (processes == null || processes.size() > 1024) throw new IllegalStateException();
        for (ActivityManager.RunningAppProcessInfo process : processes) {
            if (process.pid == pid || FactoryOverlayPolicy.PACKAGE.equals(process.processName)) {
                FactoryOverlayPolicy.requireProcess(pid, process.pid, process.uid, process.processName, process.pkgList); found++;
            }
        }
        if (found != 1) throw new IllegalStateException();
    }
    private FactoryOverlayPolicy.ProcessIdentity process(int pid) throws Exception {
        checkTime();
        if (pid <= 1 || pid > FactoryOverlayPolicy.MAX_PID || pid == android.os.Process.myPid()) throw new IllegalStateException();
        String base = "/proc/" + pid + "/";
        byte[] first = readFile(base + "stat", 4096, -2);
        byte[] command = readFile(base + "cmdline", 1024, -2);
        byte[] status = readFile(base + "status", 8192, -2);
        FactoryOverlayPolicy.ProcessIdentity a = FactoryOverlayPolicy.proc(pid, command, first, status);
        FactoryOverlayPolicy.ProcessIdentity b = FactoryOverlayPolicy.proc(pid, command, readFile(base + "stat", 4096, -2), status);
        if (!a.same(b)) throw new IllegalStateException();
        return b;
    }
    private void stopTargetService() throws Exception {
        checkTime();
        Object activity = Class.forName("android.app.ActivityManagerNative").getMethod("getDefault").invoke(null);
        Object stopped = Class.forName("android.app.IActivityManager").getMethod("stopService",
                Class.forName("android.app.IApplicationThread"), Intent.class, String.class, Integer.TYPE)
                .invoke(activity, new Object[]{null, new Intent().setComponent(SERVICE), null, Integer.valueOf(0)});
        if (!(stopped instanceof Integer) || ((Integer)stopped).intValue() != 1) throw new IllegalStateException();
    }

    private List<ActivityManager.RunningServiceInfo> services() throws Exception {
        checkTime(); List<ActivityManager.RunningServiceInfo> values = manager.getRunningServices(1024);
        if (values == null || values.size() >= 1024) throw new IllegalStateException();
        return values;
    }
    private void requireService(int pid) throws Exception {
        int found = 0;
        for (ActivityManager.RunningServiceInfo service : services()) {
            if (service.pid == pid || SERVICE.equals(service.service)) {
                if (!SERVICE.equals(service.service) || service.pid != pid || service.uid != 1000
                        || !FactoryOverlayPolicy.PACKAGE.equals(service.process) || service.clientCount != 0 || !service.started) throw new IllegalStateException();
                found++;
            }
        }
        if (found != 1) throw new IllegalStateException();
    }
    private boolean servicePresent(int pid) throws Exception {
        for (ActivityManager.RunningServiceInfo service : services()) if (service.pid == pid || SERVICE.equals(service.service)) return true;
        return false;
    }
    private boolean processGone(int pid) throws Exception {
        checkTime();
        try { Os.lstat("/proc/" + pid); return false; }
        catch (ErrnoException error) { if (error.errno != OsConstants.ENOENT) throw error; }
        List<ActivityManager.RunningAppProcessInfo> processes = manager.getRunningAppProcesses();
        if (processes == null || processes.size() > 1024) throw new IllegalStateException();
        for (ActivityManager.RunningAppProcessInfo process : processes) if (process.pid == pid || FactoryOverlayPolicy.PACKAGE.equals(process.processName)) return false;
        return true;
    }

    private FactoryOverlayPolicy.Windows windows() throws Exception {
        checkTime();
        StructStat binary = Os.lstat("/system/bin/dumpsys");
        if (!OsConstants.S_ISREG(binary.st_mode) || binary.st_uid != 0 || (binary.st_mode & 0022) != 0) throw new IllegalStateException();
        ProcessBuilder builder = new ProcessBuilder("/system/bin/dumpsys", "window", "windows");
        builder.environment().remove("LD_PRELOAD"); builder.environment().remove("LD_LIBRARY_PATH");
        builder.directory(new File("/system/bin")); builder.redirectErrorStream(true);
        java.lang.Process child = builder.start();
        final InputStream input = child.getInputStream();
        final ByteArrayOutputStream output = new ByteArrayOutputStream();
        final boolean[] failed = new boolean[1];
        Thread reader = new Thread(new Runnable() { public void run() {
            byte[] buffer = new byte[4096];
            try {
                for (;;) { int count = input.read(buffer); if (count < 0) return;
                    if (output.size() + count > FactoryOverlayPolicy.MAX_DUMP) { failed[0] = true; return; }
                    output.write(buffer, 0, count);
                }
            } catch (Exception error) { failed[0] = true; }
        }}, "factory-window-read");
        reader.setDaemon(true); reader.start();
        long end = Math.min(deadline, SystemClock.elapsedRealtime() + 4000L);
        try {
            for (;;) {
                checkTime();
                try { if (child.exitValue() != 0) throw new IllegalStateException(); break; }
                catch (IllegalThreadStateException running) { }
                if (SystemClock.elapsedRealtime() >= end) throw new IllegalStateException();
                SystemClock.sleep(20L);
            }
            reader.join(300L);
            if (reader.isAlive() || failed[0]) throw new IllegalStateException();
            return FactoryOverlayPolicy.windows(FactoryOverlayPolicy.decode(output.toByteArray(), FactoryOverlayPolicy.MAX_DUMP));
        } finally { child.destroy(); input.close(); child.getOutputStream().close(); child.getErrorStream().close(); }
    }

    private static JSONObject fresh() throws Exception {
        JSONObject value = new JSONObject(); value.put("schema", 1);
        value.put("bdinfoState", "unobserved"); value.put("factoryFlagState", "unobserved");
        value.put("windowCount", 0); value.put("matchingWindowCount", 0); value.put("pid", 0);
        for (String key : BOOLS) value.put(key, false);
        return value;
    }
    public static JSONObject failureResult(String reason) throws Exception {
        if (!reason.matches("overlay_helper_unavailable|overlay_attempt_interrupted")) throw new IllegalArgumentException("overlay_fallback");
        return result("error", reason, fresh());
    }
    private static JSONObject result(String status, String reason, JSONObject overlay) throws Exception {
        JSONObject value = new JSONObject(); value.put("status", status); value.put("reason", reason); value.put("overlay", overlay);
        validateResult(value); return value;
    }
    public static void validateResult(JSONObject value) throws Exception {
        exact(value, "status,reason,overlay");
        String status = string(value, "status", "ok|error"), reason = string(value, "reason", FactoryOverlayPolicy.REASONS);
        JSONObject o = value.getJSONObject("overlay"); exact(o, KEYS);
        integer(o, "schema", 1, 1); int total = integer(o, "windowCount", 0, 256);
        int matching = integer(o, "matchingWindowCount", 0, total), pid = integer(o, "pid", 0, FactoryOverlayPolicy.MAX_PID);
        String bd = string(o, "bdinfoState", FactoryOverlayPolicy.BDINFO_STATES), factory = string(o, "factoryFlagState", FactoryOverlayPolicy.FACTORY_STATES);
        for (String key : BOOLS) if (!(o.get(key) instanceof Boolean)) throw new IllegalArgumentException("overlay_bool");
        boolean ok = "ok".equals(status), absent = "overlay_absent".equals(reason), dismissed = "overlay_dismissed".equals(reason);
        if (ok != (absent || dismissed)
                || (o.getBoolean("windowVerified") && (matching < 1 || pid <= 1))
                || (o.getBoolean("processVerified") && !o.getBoolean("windowVerified"))
                || (o.getBoolean("serviceStopRequested") && (!o.getBoolean("processVerified") || !"present_deviceid".equals(bd) || !"absent".equals(factory)))
                || (o.getBoolean("serviceStopped") && !o.getBoolean("serviceStopRequested"))
                || (o.getBoolean("signalSent") && !o.getBoolean("serviceStopped"))
                || (o.getBoolean("processGone") && !o.getBoolean("signalSent"))
                || (o.getBoolean("windowGone") && !o.getBoolean("signalSent") && !absent)) throw new IllegalArgumentException("overlay_state");
        if (dismissed) for (String key : BOOLS) if (!o.getBoolean(key)) throw new IllegalArgumentException("overlay_success");
        if (absent) {
            if (matching != 0 || pid != 0 || !o.getBoolean("windowGone")) throw new IllegalArgumentException("overlay_absent");
            for (String key : BOOLS) if (!"windowGone".equals(key) && o.getBoolean(key)) throw new IllegalArgumentException("overlay_absent");
        }
        if (reason.matches("overlay_helper_unavailable|overlay_attempt_interrupted")) {
            if (!"unobserved".equals(bd) || !"unobserved".equals(factory) || total != 0 || matching != 0 || pid != 0) throw new IllegalArgumentException("overlay_fallback");
            for (String key : BOOLS) if (o.getBoolean(key)) throw new IllegalArgumentException("overlay_fallback");
        }
    }
    private static int integer(JSONObject o, String key, int minimum, int maximum) throws Exception {
        if (!(o.get(key) instanceof Integer) || o.getInt(key) < minimum || o.getInt(key) > maximum) throw new IllegalArgumentException("overlay_integer");
        return o.getInt(key);
    }
    private static String string(JSONObject o, String key, String allowed) throws Exception {
        if (!(o.get(key) instanceof String) || !o.getString(key).matches(allowed)) throw new IllegalArgumentException("overlay_enum");
        return o.getString(key);
    }
    private static void exact(JSONObject o, String keys) throws Exception {
        int count = 0;
        for (Iterator<String> i = o.keys(); i.hasNext();) { String key = i.next();
            if (!("," + keys + ",").contains("," + key + ",")) throw new IllegalArgumentException("overlay_keys"); count++;
        }
        if (count != keys.split(",").length) throw new IllegalArgumentException("overlay_keys");
    }
}
