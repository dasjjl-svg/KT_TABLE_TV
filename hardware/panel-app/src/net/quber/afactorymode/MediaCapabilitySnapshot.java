package net.quber.afactorymode;

import android.content.Context;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.media.MediaCodecInfo;
import android.media.MediaCodecList;
import android.media.MediaDrm;
import android.os.Build;
import android.os.SystemClock;
import java.util.HashSet;
import java.util.Iterator;
import java.util.UUID;
import org.json.JSONArray;
import org.json.JSONObject;

public final class MediaCapabilitySnapshot {
    private static final UUID WIDEVINE = UUID.fromString("edef8ba9-79d6-4ace-a3c8-27dcd51d21ed");
    private static final UUID PLAYREADY = UUID.fromString("9a04f079-9840-4286-ab92-e65be0885f95");
    private final long deadline = SystemClock.elapsedRealtime() + MediaCapabilitySnapshotPolicy.MAXIMUM_MS;
    private MediaCapabilitySnapshot() { }

    public static JSONObject collect(Context context) throws Exception {
        if (context == null || Build.VERSION.SDK_INT < 21) return failure("media_preflight");
        MediaCapabilitySnapshot probe = new MediaCapabilitySnapshot();
        JSONObject result = empty();
        probe.environment(result.getJSONObject("environment"));
        probe.packages(context, result.getJSONObject("packages"));
        probe.codecs(result.getJSONObject("codecs"));
        probe.widevine(result.getJSONObject("drm").getJSONObject("widevine"));
        probe.playready(result.getJSONObject("drm").getJSONObject("playready"));
        boolean complete = complete(result);
        result.put("status", complete ? "ok" : "partial");
        result.put("reason", complete ? "media_observed" : "media_partial");
        validate(result); return result;
    }
    private void time() {
        if (MediaCapabilitySnapshotPolicy.expired(SystemClock.elapsedRealtime(), deadline)) throw new IllegalStateException("media_deadline");
    }
    private void environment(JSONObject target) throws Exception {
        try {
            time(); String release = Build.VERSION.RELEASE, model = Build.MODEL;
            if (Build.VERSION.SDK_INT > 100 || release == null || !release.matches(MediaCapabilitySnapshotPolicy.RELEASE)
                    || model == null || !model.matches(MediaCapabilitySnapshotPolicy.MODEL)) throw new IllegalArgumentException();
            JSONArray abis = new JSONArray(); HashSet<String> seen = new HashSet<String>();
            for (String abi : Build.SUPPORTED_ABIS) {
                if (abi == null || !abi.matches(MediaCapabilitySnapshotPolicy.ABI)) throw new IllegalArgumentException();
                if (seen.add(abi)) abis.put(abi);
                if (abis.length() > 4) throw new IllegalArgumentException();
            }
            if (abis.length() == 0) throw new IllegalArgumentException();
            target.put("api", Build.VERSION.SDK_INT); target.put("release", release); target.put("model", model);
            target.put("abis", abis); target.put("state", "ok");
        } catch (Exception ignored) { target.put("state", "error"); }
    }
    private void packages(Context context, JSONObject target) throws Exception {
        JSONArray entries = target.getJSONArray("entries");
        try {
            time(); PackageManager manager = context.getPackageManager();
            for (String name : MediaCapabilitySnapshotPolicy.PACKAGES) {
                time(); PackageInfo info;
                try { info = manager.getPackageInfo(name, 0); }
                catch (PackageManager.NameNotFoundException absent) { continue; }
                time();
                if (info == null || !name.equals(info.packageName) || info.versionCode < 0 || info.applicationInfo == null)
                    throw new IllegalArgumentException();
                boolean launch = manager.getLaunchIntentForPackage(name) != null;
                time();
                if (!launch) launch = manager.getLeanbackLaunchIntentForPackage(name) != null;
                time();
                JSONObject row = new JSONObject(); row.put("name", name); row.put("versionCode", info.versionCode);
                row.put("versionName", MediaCapabilitySnapshotPolicy.version(info.versionName));
                row.put("enabled", info.applicationInfo.enabled); row.put("launchIntent", launch); entries.put(row);
            }
            time(); target.put("state", "ok");
        } catch (Exception ignored) { target.put("state", "error"); }
    }
    private void codecs(JSONObject target) throws Exception {
        JSONArray entries = target.getJSONArray("entries"); HashSet<String> seen = new HashSet<String>();
        try {
            time(); MediaCodecInfo[] infos = new MediaCodecList(MediaCodecList.ALL_CODECS).getCodecInfos(); time();
            if (infos == null || infos.length > 512) throw new IllegalArgumentException();
            for (MediaCodecInfo info : infos) {
                time(); if (info.isEncoder()) continue;
                String name = info.getName();
                if (name == null || !name.matches(MediaCapabilitySnapshotPolicy.CODEC)) throw new IllegalArgumentException();
                String[] types = info.getSupportedTypes();
                if (types == null || types.length > 64) throw new IllegalArgumentException();
                for (String mime : types) {
                    time();
                    if (!MediaCapabilitySnapshotPolicy.mime(mime) || !seen.add(name + "\n" + mime)) continue;
                    if (entries.length() == MediaCapabilitySnapshotPolicy.MAX_CODECS) { target.put("state", "limit"); return; }
                    JSONObject row = new JSONObject(); row.put("name", name); row.put("mime", mime); entries.put(row);
                }
            }
            time(); target.put("state", "ok");
        } catch (Exception ignored) { target.put("state", "error"); }
    }
    private void widevine(JSONObject target) throws Exception {
        MediaDrm drm = null;
        try {
            time(); boolean supported = MediaDrm.isCryptoSchemeSupported(WIDEVINE); time();
            target.put("supported", supported ? "yes" : "no");
            if (!supported) { target.put("securityLevel", "not_supported"); target.put("state", "ok"); return; }
            time(); drm = new MediaDrm(WIDEVINE); time();
            String level = drm.getPropertyString("securityLevel"); time();
            if (level == null || !level.matches("L1|L2|L3")) throw new IllegalArgumentException();
            target.put("securityLevel", level); target.put("state", "ok");
        } catch (Exception ignored) { target.put("state", "error"); target.put("securityLevel", "unknown"); }
        finally {
            if (drm != null) try { drm.release(); }
            catch (Exception ignored) { target.put("state", "error"); target.put("securityLevel", "unknown"); }
        }
    }
    private void playready(JSONObject target) throws Exception {
        try {
            time(); boolean supported = MediaDrm.isCryptoSchemeSupported(PLAYREADY); time();
            target.put("supported", supported ? "yes" : "no"); target.put("state", "ok");
        } catch (Exception ignored) { target.put("state", "error"); target.put("supported", "unknown"); }
    }
    private static JSONObject empty() throws Exception {
        JSONObject result = new JSONObject(); result.put("schema", 1); result.put("status", "error");
        result.put("reason", "media_helper_unavailable"); result.put("playbackVerified", false);
        JSONObject env = new JSONObject(); env.put("state", "unobserved"); env.put("api", 0);
        env.put("release", ""); env.put("model", ""); env.put("abis", new JSONArray()); result.put("environment", env);
        JSONObject packages = new JSONObject(); packages.put("state", "unobserved"); packages.put("scope", "visible_matching_packages");
        packages.put("entries", new JSONArray()); result.put("packages", packages);
        JSONObject codecs = new JSONObject(); codecs.put("state", "unobserved"); codecs.put("entries", new JSONArray()); result.put("codecs", codecs);
        JSONObject widevine = new JSONObject(); widevine.put("state", "unobserved"); widevine.put("supported", "unknown"); widevine.put("securityLevel", "unobserved");
        JSONObject playready = new JSONObject(); playready.put("state", "unobserved"); playready.put("supported", "unknown");
        JSONObject drm = new JSONObject(); drm.put("widevine", widevine); drm.put("playready", playready); result.put("drm", drm);
        return result;
    }
    public static JSONObject failure() throws Exception { return failure("media_helper_unavailable"); }
    public static JSONObject failure(String reason) throws Exception {
        if (reason == null || !reason.matches("media_preflight|media_helper_unavailable|media_attempt_interrupted")) throw new IllegalArgumentException("media_reason");
        JSONObject value = empty(); value.put("reason", reason); validate(value); return value;
    }
    private static boolean complete(JSONObject value) throws Exception {
        JSONObject drm = value.getJSONObject("drm");
        return MediaCapabilitySnapshotPolicy.complete(value.getJSONObject("environment").getString("state"),
                value.getJSONObject("packages").getString("state"), value.getJSONObject("codecs").getString("state"),
                drm.getJSONObject("widevine").getString("state"), drm.getJSONObject("playready").getString("state"));
    }
    public static void validate(JSONObject value) throws Exception {
        keys(value, "schema", "status", "reason", "playbackVerified", "environment", "packages", "codecs", "drm");
        number(value, "schema", 1, 1); bool(value, "playbackVerified");
        if (value.getBoolean("playbackVerified")) throw new IllegalArgumentException("media_playback");
        String status = text(value, "status", "ok|partial|error"), reason = text(value, "reason", "media_observed|media_partial|media_preflight|media_helper_unavailable|media_attempt_interrupted");
        JSONObject env = value.getJSONObject("environment"); keys(env, "state", "api", "release", "model", "abis");
        String envState = text(env, "state", "unobserved|ok|error"); number(env, "api", 0, 100);
        String release = text(env, "release", "|" + MediaCapabilitySnapshotPolicy.RELEASE), model = text(env, "model", "|" + MediaCapabilitySnapshotPolicy.MODEL);
        JSONArray abis = env.getJSONArray("abis"); if (abis.length() > 4) throw new IllegalArgumentException("media_abis");
        HashSet<String> seen = new HashSet<String>();
        for (int i = 0; i < abis.length(); i++) {
            Object abi = abis.get(i);
            if (!(abi instanceof String) || !((String)abi).matches(MediaCapabilitySnapshotPolicy.ABI) || !seen.add((String)abi)) throw new IllegalArgumentException("media_abi");
        }
        if ("ok".equals(envState)) {
            if (env.getInt("api") < 1 || release.isEmpty() || model.isEmpty() || abis.length() == 0) throw new IllegalArgumentException("media_environment");
        } else if (env.getInt("api") != 0 || !release.isEmpty() || !model.isEmpty() || abis.length() != 0) throw new IllegalArgumentException("media_environment");
        JSONObject packages = value.getJSONObject("packages"); keys(packages, "state", "scope", "entries");
        String packagesState = text(packages, "state", "unobserved|ok|error|limit"); text(packages, "scope", "visible_matching_packages");
        JSONArray rows = packages.getJSONArray("entries"); if (rows.length() > MediaCapabilitySnapshotPolicy.MAX_PACKAGES || ("unobserved".equals(packagesState) && rows.length() != 0)) throw new IllegalArgumentException("media_packages");
        seen.clear();
        for (int i = 0; i < rows.length(); i++) {
            JSONObject row = rows.getJSONObject(i); keys(row, "name", "versionCode", "versionName", "enabled", "launchIntent");
            Object name = row.get("name");
            if (!(name instanceof String) || !MediaCapabilitySnapshotPolicy.packageName((String)name) || !seen.add((String)name)) throw new IllegalArgumentException("media_package");
            number(row, "versionCode", 0, Integer.MAX_VALUE); text(row, "versionName", "|" + MediaCapabilitySnapshotPolicy.VERSION);
            bool(row, "enabled"); bool(row, "launchIntent");
        }
        JSONObject codecs = value.getJSONObject("codecs"); keys(codecs, "state", "entries");
        String codecsState = text(codecs, "state", "unobserved|ok|error|limit"); rows = codecs.getJSONArray("entries");
        if (rows.length() > MediaCapabilitySnapshotPolicy.MAX_CODECS || ("unobserved".equals(codecsState) && rows.length() != 0)) throw new IllegalArgumentException("media_codecs");
        seen.clear();
        for (int i = 0; i < rows.length(); i++) {
            JSONObject row = rows.getJSONObject(i); keys(row, "name", "mime");
            String name = text(row, "name", MediaCapabilitySnapshotPolicy.CODEC); Object mime = row.get("mime");
            if (!(mime instanceof String) || !MediaCapabilitySnapshotPolicy.mime((String)mime) || !seen.add(name + "\n" + mime)) throw new IllegalArgumentException("media_codec");
        }
        JSONObject drm = value.getJSONObject("drm"); keys(drm, "widevine", "playready");
        JSONObject wv = drm.getJSONObject("widevine"); keys(wv, "state", "supported", "securityLevel");
        String wvState = text(wv, "state", "unobserved|ok|error"), wvSupported = text(wv, "supported", "unknown|yes|no");
        String level = text(wv, "securityLevel", "unobserved|not_supported|L1|L2|L3|unknown");
        if (!MediaCapabilitySnapshotPolicy.normalWidevine(wvState, wvSupported, level)) throw new IllegalArgumentException("media_widevine");
        JSONObject pr = drm.getJSONObject("playready"); keys(pr, "state", "supported");
        String prState = text(pr, "state", "unobserved|ok|error"), prSupported = text(pr, "supported", "unknown|yes|no");
        if (!MediaCapabilitySnapshotPolicy.normalPlayready(prState, prSupported)) throw new IllegalArgumentException("media_playready");
        boolean complete = complete(value);
        if ("error".equals(status)) {
            if (!reason.matches("media_preflight|media_helper_unavailable|media_attempt_interrupted") || !envState.equals("unobserved")
                    || !packagesState.equals("unobserved") || !codecsState.equals("unobserved") || !wvState.equals("unobserved") || !prState.equals("unobserved"))
                throw new IllegalArgumentException("media_failure");
        } else if (complete != "ok".equals(status) || !(complete ? "media_observed" : "media_partial").equals(reason)) throw new IllegalArgumentException("media_status");
        if (value.toString().getBytes(MediaCapabilitySnapshotPolicy.UTF8).length > MediaCapabilitySnapshotPolicy.MAX_BYTES) throw new IllegalArgumentException("media_limit");
    }
    private static void keys(JSONObject value, String... names) throws Exception {
        HashSet<String> expected = new HashSet<String>(); for (String name : names) expected.add(name);
        Iterator<String> keys = value.keys(); while (keys.hasNext()) if (!expected.remove(keys.next())) throw new IllegalArgumentException("media_keys");
        if (!expected.isEmpty()) throw new IllegalArgumentException("media_keys");
    }
    private static String text(JSONObject value, String key, String pattern) throws Exception {
        Object text = value.get(key); if (!(text instanceof String) || !((String)text).matches(pattern)) throw new IllegalArgumentException("media_text"); return (String)text;
    }
    private static void number(JSONObject value, String key, int minimum, int maximum) throws Exception {
        if (!MediaCapabilitySnapshotPolicy.integer(value.get(key), minimum, maximum)) throw new IllegalArgumentException("media_number");
    }
    private static void bool(JSONObject value, String key) throws Exception {
        if (!(value.get(key) instanceof Boolean)) throw new IllegalArgumentException("media_bool");
    }
}
