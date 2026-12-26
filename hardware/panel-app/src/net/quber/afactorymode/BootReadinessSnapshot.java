package net.quber.afactorymode;

import android.content.Context;
import android.os.Build;
import android.os.SystemClock;
import java.util.Arrays;
import java.util.HashSet;
import java.util.Iterator;
import java.util.concurrent.atomic.AtomicBoolean;
import org.json.JSONObject;

public final class BootReadinessSnapshot {
    private static final AtomicBoolean STARTED = new AtomicBoolean();
    private static final SystemBackupProtocol.Query[] QUERIES = {
        SystemBackupProtocol.Query.PROC_IOMEM, SystemBackupProtocol.Query.CMDLINE,
        SystemBackupProtocol.Query.PARTITIONS, SystemBackupProtocol.Query.PROC_MTD,
        SystemBackupProtocol.Query.MOUNTS
    };
    private BootReadinessSnapshot() { }

    public static JSONObject collect(Context context) throws Exception {
        if (context == null || !"dev.homepanel.community".equals(context.getPackageName()) || Build.VERSION.SDK_INT != 22
                || !"CT1105_SB".equals(Build.MODEL) || !"armeabi-v7a".equals(Build.CPU_ABI)) return failure("snapshot_preflight");
        if (!STARTED.compareAndSet(false, true)) return failure("snapshot_attempt_interrupted");
        JSONObject result = empty(); JSONObject files = result.getJSONObject("files");
        long deadline = SystemClock.elapsedRealtime() + 30000L; int accepted = 0; boolean opened = false;
        try (AdbNetworkSetup.BackupAccess access = AdbNetworkSetup.beginBackup(context)) {
            opened = true;
            for (int i = 0; i < QUERIES.length; i++) {
                if (Thread.currentThread().isInterrupted() || SystemClock.elapsedRealtime() + 5000L > deadline) break;
                JSONObject row = files.getJSONObject(BootReadinessSnapshotPolicy.FILES[i]);
                SystemBackupSource.Result source;
                try { source = access.read(QUERIES[i]); }
                catch (Exception unavailable) { row.put("status", "error"); break; }
                try {
                    if (!source.propertyCleared) { row.put("status", "error"); break; }
                    if (source.data.length > BootReadinessSnapshotPolicy.MAX_RAW - accepted) { row.put("status", "limit"); break; }
                    accepted += source.data.length;
                    if (!source.status.matches("ok|absent|unreadable|error|truncated")) { row.put("status", "error"); break; }
                    row.put("status", source.status);
                    if ("ok".equals(source.status)) {
                        try {
                            String text = BootReadinessSnapshotPolicy.sanitize(BootReadinessSnapshotPolicy.FILES[i], source.data);
                            row.put("text", text); row.put("bytes", text.getBytes(BootReadinessSnapshotPolicy.UTF8).length);
                        } catch (IllegalArgumentException malformed) { row.put("status", "malformed"); }
                    }
                } finally { Arrays.fill(source.data, (byte)0); }
            }
        } catch (Exception unavailable) {
            if (!opened) return failure("snapshot_preflight");
        }
        boolean complete = complete(files); result.put("status", complete ? "ok" : "partial");
        result.put("reason", complete ? "snapshot_observed" : "snapshot_partial"); validate(result); return result;
    }

    private static JSONObject empty() throws Exception {
        JSONObject value = new JSONObject().put("schema", 1).put("status", "error").put("reason", "snapshot_helper_unavailable");
        JSONObject files = new JSONObject();
        for (String name : BootReadinessSnapshotPolicy.FILES) files.put(name, new JSONObject().put("status", "unobserved").put("text", "").put("bytes", 0));
        return value.put("files", files);
    }
    public static JSONObject failure(String reason) throws Exception {
        if (reason == null || !reason.matches("snapshot_preflight|snapshot_helper_unavailable|snapshot_attempt_interrupted")) throw new IllegalArgumentException("snapshot_reason");
        JSONObject result = empty().put("reason", reason); validate(result); return result;
    }
    public static JSONObject failure() throws Exception { return failure("snapshot_helper_unavailable"); }

    private static boolean complete(JSONObject files) throws Exception {
        for (String name : BootReadinessSnapshotPolicy.FILES) if (!"ok".equals(files.getJSONObject(name).getString("status"))) return false;
        return true;
    }
    public static void validate(JSONObject value) throws Exception {
        exact(value, "schema,status,reason,files"); integer(value, "schema", 1, 1);
        String status = choice(value, "status", "ok|partial|error"), reason = choice(value, "reason", "snapshot_observed|snapshot_partial|snapshot_preflight|snapshot_helper_unavailable|snapshot_attempt_interrupted");
        JSONObject files = value.getJSONObject("files"); exact(files, "iomem,cmdline,partitions,mtd,mounts"); int total = 0;
        for (String name : BootReadinessSnapshotPolicy.FILES) {
            JSONObject row = files.getJSONObject(name); exact(row, "status,text,bytes");
            String state = choice(row, "status", BootReadinessSnapshotPolicy.STATES);
            int length = integer(row, "bytes", 0, BootReadinessSnapshotPolicy.MAX_RAW);
            if (!(row.get("text") instanceof String)) throw new IllegalArgumentException("snapshot_text");
            String text = row.getString("text"); byte[] bytes = text.getBytes(BootReadinessSnapshotPolicy.UTF8);
            if (bytes.length != length || (!"ok".equals(state) && (length != 0 || !text.isEmpty()))) throw new IllegalArgumentException("snapshot_bytes");
            if ("ok".equals(state) && !text.equals(BootReadinessSnapshotPolicy.sanitize(name, bytes))) throw new IllegalArgumentException("snapshot_normalized");
            total += length;
            if ("error".equals(status) && !"unobserved".equals(state)) throw new IllegalArgumentException("snapshot_failure");
        }
        if (total > BootReadinessSnapshotPolicy.MAX_RAW) throw new IllegalArgumentException("snapshot_limit");
        if ("error".equals(status)) {
            if (!reason.matches("snapshot_preflight|snapshot_helper_unavailable|snapshot_attempt_interrupted")) throw new IllegalArgumentException("snapshot_failure");
        } else if (("ok".equals(status) != complete(files)) || !("ok".equals(status) ? "snapshot_observed" : "snapshot_partial").equals(reason)) throw new IllegalArgumentException("snapshot_status");
        if (value.toString().getBytes(BootReadinessSnapshotPolicy.UTF8).length > 24576) throw new IllegalArgumentException("snapshot_report_limit");
    }
    private static String choice(JSONObject value, String key, String choices) throws Exception {
        if (!(value.get(key) instanceof String) || !value.getString(key).matches(choices)) throw new IllegalArgumentException("snapshot_enum");
        return value.getString(key);
    }
    private static int integer(JSONObject value, String key, int minimum, int maximum) throws Exception {
        if (!(value.get(key) instanceof Integer) || value.getInt(key) < minimum || value.getInt(key) > maximum) throw new IllegalArgumentException("snapshot_integer");
        return value.getInt(key);
    }
    private static void exact(JSONObject value, String names) {
        HashSet<String> expected = new HashSet<String>(Arrays.asList(names.split(","))); Iterator<String> keys = value.keys();
        while (keys.hasNext()) if (!expected.remove(keys.next())) throw new IllegalArgumentException("snapshot_fields");
        if (!expected.isEmpty()) throw new IllegalArgumentException("snapshot_fields");
    }
}
