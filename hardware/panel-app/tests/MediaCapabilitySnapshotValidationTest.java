package net.quber.afactorymode;

import org.json.JSONArray;
import org.json.JSONObject;

public final class MediaCapabilitySnapshotValidationTest {
    private static int count;
    private interface Change { void apply(JSONObject value) throws Exception; }
    private static JSONObject observed() throws Exception {
        JSONObject value = MediaCapabilitySnapshot.failure(); value.put("status", "ok"); value.put("reason", "media_observed");
        JSONObject env = value.getJSONObject("environment"); env.put("state", "ok"); env.put("api", 22);
        env.put("release", "5.1.1"); env.put("model", "CT1105_SB"); env.put("abis", new JSONArray().put("armeabi-v7a"));
        value.getJSONObject("packages").put("state", "ok");
        JSONObject row = new JSONObject(); row.put("name", "com.netflix.bolt"); row.put("versionCode", 1); row.put("versionName", "1.0");
        row.put("enabled", true); row.put("launchIntent", true); value.getJSONObject("packages").getJSONArray("entries").put(row);
        value.getJSONObject("codecs").put("state", "ok");
        row = new JSONObject(); row.put("name", "OMX.hisi.video.decoder.avc"); row.put("mime", "video/avc"); value.getJSONObject("codecs").getJSONArray("entries").put(row);
        JSONObject wv = value.getJSONObject("drm").getJSONObject("widevine"); wv.put("state", "ok"); wv.put("supported", "no"); wv.put("securityLevel", "not_supported");
        JSONObject pr = value.getJSONObject("drm").getJSONObject("playready"); pr.put("state", "ok"); pr.put("supported", "yes"); return value;
    }
    private static void accepts(JSONObject value) throws Exception { MediaCapabilitySnapshot.validate(value); count++; }
    private static void rejects(Change change) throws Exception {
        JSONObject value = observed(); change.apply(value); count++;
        try { MediaCapabilitySnapshot.validate(value); } catch (Exception expected) { return; }
        throw new AssertionError("invalid snapshot accepted " + count);
    }
    public static void main(String[] args) throws Exception {
        accepts(observed()); accepts(MediaCapabilitySnapshot.failure());
        accepts(MediaCapabilitySnapshot.failure("media_preflight")); accepts(MediaCapabilitySnapshot.failure("media_attempt_interrupted"));
        JSONObject value = observed(); value.put("status", "partial"); value.put("reason", "media_partial"); value.getJSONObject("codecs").put("state", "error"); accepts(value);
        value = observed(); value.getJSONObject("packages").put("entries", new JSONArray()); accepts(value);
        rejects(v -> v.put("playbackVerified", true)); rejects(v -> v.put("playbackVerified", "false"));
        rejects(v -> v.put("serial", "not-allowed")); rejects(v -> v.put("schema", true));
        rejects(v -> v.put("schema", 1.0)); rejects(v -> v.put("reason", "played"));
        rejects(v -> v.put("status", "partial")); rejects(v -> v.put("status", "error"));
        rejects(v -> v.getJSONObject("environment").put("api", "22"));
        rejects(v -> v.getJSONObject("environment").put("api", 0));
        rejects(v -> v.getJSONObject("environment").put("model", "CT1105_SB\nsecret"));
        rejects(v -> v.getJSONObject("environment").put("state", "unobserved"));
        rejects(v -> v.getJSONObject("environment").getJSONArray("abis").put("armeabi-v7a"));
        rejects(v -> v.getJSONObject("environment").put("serial", "not-allowed"));
        rejects(v -> v.getJSONObject("packages").put("scope", "all_installed"));
        rejects(v -> v.getJSONObject("packages").getJSONArray("entries").getJSONObject(0).put("name", "com.netflix.ninja.evil"));
        rejects(v -> v.getJSONObject("packages").getJSONArray("entries").getJSONObject(0).put("versionCode", true));
        rejects(v -> v.getJSONObject("packages").getJSONArray("entries").getJSONObject(0).put("versionCode", 2147483648L));
        rejects(v -> v.getJSONObject("packages").getJSONArray("entries").getJSONObject(0).put("enabled", 1));
        rejects(v -> v.getJSONObject("packages").getJSONArray("entries").getJSONObject(0).put("launchIntent", "true"));
        rejects(v -> v.getJSONObject("packages").getJSONArray("entries").getJSONObject(0).put("token", "not-allowed"));
        rejects(v -> v.getJSONObject("packages").getJSONArray("entries").put(v.getJSONObject("packages").getJSONArray("entries").getJSONObject(0)));
        rejects(v -> v.getJSONObject("codecs").getJSONArray("entries").getJSONObject(0).put("mime", "video/avc;secret=1"));
        rejects(v -> v.getJSONObject("codecs").getJSONArray("entries").getJSONObject(0).put("name", "OMX\nsecret"));
        rejects(v -> v.getJSONObject("codecs").getJSONArray("entries").put(v.getJSONObject("codecs").getJSONArray("entries").getJSONObject(0)));
        rejects(v -> { JSONArray rows = new JSONArray(); for (int i=0;i<33;i++) rows.put(new JSONObject().put("name", "OMX.codec"+i).put("mime", "video/avc")); v.getJSONObject("codecs").put("entries",rows); });
        rejects(v -> v.getJSONObject("drm").getJSONObject("widevine").put("securityLevel", "L1"));
        rejects(v -> v.getJSONObject("drm").getJSONObject("widevine").put("deviceUniqueId", "not-allowed"));
        rejects(v -> v.getJSONObject("drm").getJSONObject("playready").put("supported", true));
        rejects(v -> v.getJSONObject("drm").getJSONObject("playready").put("supported", "unknown"));
        value = observed(); JSONObject wv = value.getJSONObject("drm").getJSONObject("widevine"); wv.put("supported", "yes"); wv.put("securityLevel", "L1"); accepts(value);
        if (args.length == 1) {
            java.nio.file.Files.write(java.nio.file.Paths.get(args[0]), observed().toString().getBytes(MediaCapabilitySnapshotPolicy.UTF8),
                    java.nio.file.StandardOpenOption.CREATE_NEW, java.nio.file.StandardOpenOption.WRITE);
        }
        System.out.println("MediaCapabilitySnapshotValidationTest: " + count + " checks passed");
    }
}
