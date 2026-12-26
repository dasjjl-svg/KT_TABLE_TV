package net.quber.afactorymode;

import android.os.Build;
import android.os.SystemClock;
import android.system.ErrnoException;
import android.system.Os;
import android.system.OsConstants;
import android.system.StructStat;
import java.io.ByteArrayOutputStream;
import java.io.FileDescriptor;
import java.lang.reflect.Method;
import java.util.HashSet;
import java.util.Iterator;
import org.json.JSONArray;
import org.json.JSONObject;

public final class ConsoleEvidence {
    private final long deadline = SystemClock.elapsedRealtime() + 3000L;
    private ConsoleEvidence() { }

    public static JSONObject collect() throws Exception {
        if (Os.getuid() != 0 || Os.geteuid() != 0 || android.os.Process.myUid() != 0
                || Build.VERSION.SDK_INT != 22 || !"CT1105_SB".equals(Build.MODEL)
                || !"armeabi-v7a".equals(Build.CPU_ABI)) return failure("console_preflight");
        ConsoleEvidence probe = new ConsoleEvidence();
        JSONObject result = empty();
        JSONObject proc = result.getJSONObject("procConsoles"), active = result.getJSONObject("active");
        try {
            byte[] bytes = probe.read("/proc/consoles", 4096);
            try {
                JSONArray entries = new JSONArray();
                for (ConsoleEvidencePolicy.Entry entry : ConsoleEvidencePolicy.consoles(bytes)) {
                    JSONObject row = new JSONObject(); row.put("name", entry.name); row.put("major", entry.major); row.put("minor", entry.minor);
                    row.put("enabled", entry.enabled); row.put("preferred", entry.preferred); entries.put(row);
                }
                proc.put("entries", entries); proc.put("state", "ok");
            } catch (IllegalArgumentException malformed) { proc.put("state", "malformed"); }
        } catch (Exception error) { proc.put("state", readError(error)); }
        try {
            byte[] bytes = probe.read("/sys/class/tty/console/active", 512);
            try {
                JSONArray names = new JSONArray();
                for (String name : ConsoleEvidencePolicy.active(bytes)) names.put(name);
                active.put("names", names); active.put("state", "ok");
            } catch (IllegalArgumentException malformed) { active.put("state", "malformed"); }
        } catch (Exception error) { active.put("state", readError(error)); }
        JSONObject boot = result.getJSONObject("bootConsole");
        try {
            String name = ConsoleEvidencePolicy.bootName(probe.property("ro.boot.console"));
            boot.put("name", name); boot.put("state", name.length() == 0 ? "empty" : "ok");
        } catch (IllegalArgumentException malformed) { boot.put("state", "malformed"); }
        catch (Exception error) { boot.put("state", "unreadable"); }
        try { result.getJSONObject("service").put("state", ConsoleEvidencePolicy.service(probe.property("init.svc.console"))); }
        catch (Exception error) { result.getJSONObject("service").put("state", "unreadable"); }
        result.getJSONObject("nodes").put("console", probe.node("/dev/console"));
        result.getJSONObject("nodes").put("uart", probe.node("/dev/ttyAMA0"));
        boolean complete = complete(result);
        result.put("status", complete ? "ok" : "partial"); result.put("reason", complete ? "console_observed" : "console_partial");
        validate(result); return result;
    }

    private void time() {
        MaintenanceRoot.checkTime();
        if (SystemClock.elapsedRealtime() >= deadline) throw new IllegalStateException("console_deadline");
    }
    private String property(String name) throws Exception {
        time(); Method get = Class.forName("android.os.SystemProperties").getMethod("get", String.class);
        Object value = get.invoke(null, name);
        if (!(value instanceof String)) throw new IllegalStateException();
        return (String)value;
    }
    private byte[] read(String path, int maximum) throws Exception {
        time(); StructStat before = Os.lstat(path);
        if (!OsConstants.S_ISREG(before.st_mode) || before.st_uid != 0 || before.st_size < 0) throw new IllegalStateException();
        FileDescriptor fd = Os.open(path, OsConstants.O_RDONLY | OsConstants.O_NOFOLLOW | OsConstants.O_NONBLOCK | 02000000, 0);
        try {
            if (!same(before, Os.fstat(fd))) throw new IllegalStateException();
            ByteArrayOutputStream output = new ByteArrayOutputStream(); byte[] buffer = new byte[256];
            for (;;) {
                time(); int count = Os.read(fd, buffer, 0, Math.min(buffer.length, maximum + 1 - output.size()));
                if (count == 0) break;
                if (count < 0 || count > maximum - output.size()) throw new IllegalArgumentException("console_input_limit");
                output.write(buffer, 0, count);
            }
            if (!same(before, Os.fstat(fd)) || !same(before, Os.lstat(path))) throw new IllegalStateException();
            return output.toByteArray();
        } finally { Os.close(fd); }
    }
    private static boolean same(StructStat a, StructStat b) {
        return a.st_dev == b.st_dev && a.st_ino == b.st_ino && a.st_mode == b.st_mode && a.st_uid == b.st_uid && a.st_size == b.st_size;
    }
    private static String readError(Exception error) {
        return error instanceof ErrnoException && ((ErrnoException)error).errno == OsConstants.ENOENT ? "missing"
                : error instanceof IllegalArgumentException ? "malformed" : "unreadable";
    }
    private JSONObject node(String path) throws Exception {
        JSONObject value = emptyNode();
        try {
            time(); StructStat stat = Os.lstat(path);
            if (!OsConstants.S_ISCHR(stat.st_mode)) value.put("state", "not_character");
            else {
                int major = ConsoleEvidencePolicy.major(stat.st_rdev), minor = ConsoleEvidencePolicy.minor(stat.st_rdev);
                if (stat.st_uid < 0) throw new IllegalStateException();
                value.put("state", "character"); value.put("major", major); value.put("minor", minor);
                value.put("uid", stat.st_uid); value.put("mode", stat.st_mode & 07777);
            }
        } catch (ErrnoException error) { value.put("state", error.errno == OsConstants.ENOENT ? "missing" : "unreadable"); }
        catch (Exception error) { value.put("state", "unreadable"); }
        return value;
    }

    private static JSONObject emptyNode() throws Exception {
        JSONObject value = new JSONObject(); value.put("state", "unobserved");
        for (String key : new String[]{"major", "minor", "uid", "mode"}) value.put(key, 0);
        return value;
    }
    private static JSONObject empty() throws Exception {
        JSONObject value = new JSONObject(); value.put("schema", 1); value.put("status", "error"); value.put("reason", "console_helper_unavailable");
        JSONObject proc = new JSONObject(); proc.put("state", "unobserved"); proc.put("entries", new JSONArray()); value.put("procConsoles", proc);
        JSONObject active = new JSONObject(); active.put("state", "unobserved"); active.put("names", new JSONArray()); value.put("active", active);
        JSONObject boot = new JSONObject(); boot.put("state", "unobserved"); boot.put("name", ""); value.put("bootConsole", boot);
        JSONObject service = new JSONObject(); service.put("state", "unobserved"); value.put("service", service);
        JSONObject nodes = new JSONObject(); nodes.put("console", emptyNode()); nodes.put("uart", emptyNode()); value.put("nodes", nodes);
        return value;
    }
    public static JSONObject failure() throws Exception { return failure("console_helper_unavailable"); }
    public static JSONObject failure(String reason) throws Exception {
        if (!reason.matches("console_preflight|console_helper_unavailable")) throw new IllegalArgumentException("console_reason");
        JSONObject value = empty(); value.put("reason", reason); validate(value); return value;
    }
    private static boolean complete(JSONObject value) throws Exception {
        return "ok".equals(value.getJSONObject("procConsoles").getString("state"))
                && "ok".equals(value.getJSONObject("active").getString("state"))
                && value.getJSONObject("bootConsole").getString("state").matches("ok|empty")
                && value.getJSONObject("service").getString("state").matches(ConsoleEvidencePolicy.SERVICE_NORMAL)
                && "character".equals(value.getJSONObject("nodes").getJSONObject("console").getString("state"))
                && "character".equals(value.getJSONObject("nodes").getJSONObject("uart").getString("state"));
    }

    public static void validate(JSONObject value) throws Exception {
        exact(value, "schema,status,reason,procConsoles,active,bootConsole,service,nodes"); integer(value, "schema", 1, 1);
        String status = choice(value, "status", "ok|partial|error"), reason = choice(value, "reason", "console_observed|console_partial|console_preflight|console_helper_unavailable");
        JSONObject proc = value.getJSONObject("procConsoles"), active = value.getJSONObject("active"), boot = value.getJSONObject("bootConsole"), service = value.getJSONObject("service"), nodes = value.getJSONObject("nodes");
        exact(proc, "state,entries"); exact(active, "state,names"); exact(boot, "state,name"); exact(service, "state"); exact(nodes, "console,uart");
        String ps = choice(proc, "state", ConsoleEvidencePolicy.READ_STATES), as = choice(active, "state", ConsoleEvidencePolicy.READ_STATES);
        String bs = choice(boot, "state", "unobserved|ok|empty|unreadable|malformed"), ss = choice(service, "state", ConsoleEvidencePolicy.SERVICE_STATES);
        JSONArray entries = proc.getJSONArray("entries"), names = active.getJSONArray("names");
        if (entries.length() > 8 || names.length() > 8 || (!"ok".equals(ps) && entries.length() != 0) || (!"ok".equals(as) && names.length() != 0)) throw new IllegalArgumentException("console_array");
        HashSet<String> seen = new HashSet<String>();
        for (int i = 0; i < entries.length(); i++) {
            JSONObject entry = entries.getJSONObject(i); exact(entry, "name,major,minor,enabled,preferred");
            String name = choice(entry, "name", ConsoleEvidencePolicy.NAME); if (!seen.add(name)) throw new IllegalArgumentException("console_duplicate");
            integer(entry, "major", 0, 4095); integer(entry, "minor", 0, 1048575);
            if (!(entry.get("enabled") instanceof Boolean) || !(entry.get("preferred") instanceof Boolean)) throw new IllegalArgumentException("console_bool");
        }
        seen.clear();
        for (int i = 0; i < names.length(); i++) {
            if (!(names.get(i) instanceof String) || !names.getString(i).matches(ConsoleEvidencePolicy.NAME) || !seen.add(names.getString(i))) throw new IllegalArgumentException("console_name");
        }
        if (!(boot.get("name") instanceof String) || ("ok".equals(bs) ? !boot.getString("name").matches(ConsoleEvidencePolicy.NAME) : !"".equals(boot.getString("name")))) throw new IllegalArgumentException("console_boot");
        for (String key : new String[]{"console", "uart"}) {
            JSONObject node = nodes.getJSONObject(key); exact(node, "state,major,minor,uid,mode");
            String state = choice(node, "state", "unobserved|character|missing|unreadable|not_character");
            integer(node, "major", 0, 4095); integer(node, "minor", 0, 1048575); integer(node, "uid", 0, Integer.MAX_VALUE); integer(node, "mode", 0, 4095);
            if (!"character".equals(state)) for (String field : new String[]{"major", "minor", "uid", "mode"}) if (node.getInt(field) != 0) throw new IllegalArgumentException("console_node_state");
        }
        if ("error".equals(status)) {
            if (!reason.matches("console_preflight|console_helper_unavailable") || !"unobserved".equals(ps) || !"unobserved".equals(as) || !"unobserved".equals(bs) || !"unobserved".equals(ss)
                    || !"unobserved".equals(nodes.getJSONObject("console").getString("state")) || !"unobserved".equals(nodes.getJSONObject("uart").getString("state"))) throw new IllegalArgumentException("console_failure");
        } else if (("ok".equals(status) != complete(value)) || !("ok".equals(status) ? "console_observed" : "console_partial").equals(reason)) throw new IllegalArgumentException("console_status");
        if (value.toString().getBytes(ConsoleEvidencePolicy.UTF8).length > 2048) throw new IllegalArgumentException("console_report_limit");
    }
    private static String choice(JSONObject value, String key, String allowed) throws Exception {
        if (!(value.get(key) instanceof String) || !value.getString(key).matches(allowed)) throw new IllegalArgumentException("console_enum");
        return value.getString(key);
    }
    private static int integer(JSONObject value, String key, int low, int high) throws Exception {
        if (!(value.get(key) instanceof Integer) || value.getInt(key) < low || value.getInt(key) > high) throw new IllegalArgumentException("console_integer");
        return value.getInt(key);
    }
    private static void exact(JSONObject value, String keys) throws Exception {
        int count = 0;
        for (Iterator<String> i = value.keys(); i.hasNext();) { String key = i.next();
            if (!("," + keys + ",").contains("," + key + ",")) throw new IllegalArgumentException("console_keys"); count++;
        }
        if (count != keys.split(",").length) throw new IllegalArgumentException("console_keys");
    }
}
