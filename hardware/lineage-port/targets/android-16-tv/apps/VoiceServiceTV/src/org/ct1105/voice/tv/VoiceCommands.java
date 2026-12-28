package org.ct1105.voice.tv;

import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.provider.Settings;

import java.text.Normalizer;
import java.util.Locale;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Only an exact, local app request may leave the voice prompt. */
final class VoiceCommands {
    private static final String TV_SETTINGS = "com.android.tv.settings";
    private static final Pattern WAKE = Pattern.compile(
            "^(?:기가지니야?|헤이지니|하이지니|지니야|지니아|진이야|진희야|헤이빅스비|하이빅스비"
            + "|빅스비야?|heygenie|genie|(?:hi|hey)?bixby)[,.!?~…]*");
    private static final Pattern OPEN = Pattern.compile(
            "([가-힣a-z]+?)(?:앱)?(?:[을를]?(?:실행(?:해|시켜)?|열어|켜|틀어|띄워|보여)"
            + "|(?:으로|로)가)(?:줘|줘요|주세요|주라|줄래)?");

    private VoiceCommands() {}

    static String packageFor(String transcript) {
        if (transcript == null || transcript.length() > 160) return null;
        String text = Normalizer.normalize(transcript, Normalizer.Form.NFKC)
                .toLowerCase(Locale.ROOT).replaceAll("[\\s\\p{Z}]+", "")
                .replaceAll("^[,.!?~…]+|[,.!?~…]+$", "");
        text = WAKE.matcher(text).replaceFirst("");
        // Korean near-homophones in short media requests. Keep recognizer results
        // unchanged for dictation and only match complete, affirmative commands.
        text = text.replaceFirst("^(유[튜투]브(?:뮤직)?|음악|뮤직)들어,?(줘|주세요)$", "$1틀어$2")
                .replaceFirst("실행[어에],?(줘|주세요)$", "실행해$1");
        Matcher open = OPEN.matcher(text);
        if (open.matches()) text = open.group(1);
        switch (text) {
            case "유튜브": case "유투브": case "youtube": case "스마트튜브": case "smarttube":
                return "org.smarttube.stable";
            case "유튜브뮤직": case "유투브뮤직": case "youtubemusic": case "메트로리스트":
            case "metrolist": case "뮤직": case "음악":
                return "com.metrolist.music.ct1105";
            case "넷플릭스": case "넷플": case "netflix":
                return "org.ct1105.netflix.tv";
            case "라프텔": case "라프틀": case "laftel":
                return "net.laftel.tvapp.gts";
            case "치지직": case "chzzk":
                return "com.navercorp.game.android.community";
            case "숲": case "soop": case "아프리카티비": case "아프리카tv":
                return "kr.co.afreecatv.atv";
            case "인터넷": case "웹브라우저": case "브라우저": case "browser":
                return "org.ct1105.homebrowser.tv";
            case "설정": case "안드로이드설정": case "시스템설정": case "settings":
                return TV_SETTINGS;
            default:
                return null;
        }
    }

    static boolean launchIfKnown(Activity activity, String transcript) {
        String pkg = packageFor(transcript);
        if (activity == null || pkg == null) return false;
        try {
            Intent target;
            if (TV_SETTINGS.equals(pkg)) {
                target = new Intent(Settings.ACTION_SETTINGS).setPackage(TV_SETTINGS);
            } else {
                PackageManager pm = activity.getPackageManager();
                target = pm.getLeanbackLaunchIntentForPackage(pkg);
                if (target == null) target = pm.getLaunchIntentForPackage(pkg);
                if (target == null || target.getComponent() == null
                        || !pkg.equals(target.getComponent().getPackageName())) return false;
            }
            activity.startActivity(target.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
            return true;
        } catch (RuntimeException unavailable) {
            // Uninstalled, disabled, or blocked since lookup. The caller keeps the prompt.
            return false;
        }
    }
}
