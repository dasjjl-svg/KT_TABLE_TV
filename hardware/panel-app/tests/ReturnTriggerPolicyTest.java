package net.quber.afactorymode;

public final class ReturnTriggerPolicyTest {
    private static int checks;

    public static void main(String[] args) {
        digitKeyMapping();
        digitSequenceDetection();
        voiceCommandMatching();
        voicePackageAllowlist();
        returnRequestValidation();
        returnPollBackoff();
        accessibilitySettingsList();
        System.out.println("ReturnTriggerPolicyTest passed: " + checks + " checks");
    }

    private static void digitKeyMapping() {
        for (int i = 0; i <= 9; i++) {
            check(ReturnTriggerPolicy.digitFromKeyCode(ReturnTriggerPolicy.KEYCODE_0 + i) == ('0' + i), "row_digit_" + i);
            check(ReturnTriggerPolicy.digitFromKeyCode(ReturnTriggerPolicy.KEYCODE_NUMPAD_0 + i) == ('0' + i), "numpad_digit_" + i);
        }
        check(ReturnTriggerPolicy.digitFromKeyCode(3) == -1, "home_key_not_digit");
        check(ReturnTriggerPolicy.digitFromKeyCode(4) == -1, "back_key_not_digit");
        check(ReturnTriggerPolicy.digitFromKeyCode(23) == -1, "dpad_center_not_digit");
    }

    private static void digitSequenceDetection() {
        ReturnTriggerPolicy.DigitDetector detector = new ReturnTriggerPolicy.DigitDetector();
        check(!detector.onKeyEvent(0, ReturnTriggerPolicy.KEYCODE_9, 0, 1000L, false), "first_9");
        check(!detector.onKeyEvent(1, ReturnTriggerPolicy.KEYCODE_9, 0, 1050L, false), "action_up_ignored");
        check(!detector.onKeyEvent(0, ReturnTriggerPolicy.KEYCODE_9, 1, 1100L, false), "repeat_ignored");
        check(!detector.onKeyEvent(0, ReturnTriggerPolicy.KEYCODE_9, 0, 1400L, false), "second_9");
        check(!detector.onKeyEvent(0, ReturnTriggerPolicy.KEYCODE_NUMPAD_9, 0, 1800L, false), "third_numpad_9");
        check(detector.onKeyEvent(0, ReturnTriggerPolicy.KEYCODE_9, 0, 2200L, false), "fourth_9_triggers");

        check(!detector.onKeyEvent(0, ReturnTriggerPolicy.KEYCODE_9, 0, 2500L, false), "cooldown_1");
        check(!detector.onKeyEvent(0, ReturnTriggerPolicy.KEYCODE_9, 0, 2600L, false), "cooldown_2");
        check(!detector.onKeyEvent(0, ReturnTriggerPolicy.KEYCODE_9, 0, 2700L, false), "cooldown_3");
        check(!detector.onKeyEvent(0, ReturnTriggerPolicy.KEYCODE_9, 0, 2800L, false), "cooldown_4");

        check(!detector.onKeyEvent(0, ReturnTriggerPolicy.KEYCODE_9, 0, 6000L, false), "post_cooldown_1");
        check(!detector.onKeyEvent(0, ReturnTriggerPolicy.KEYCODE_9, 0, 6300L, false), "post_cooldown_2");
        check(!detector.onKeyEvent(0, ReturnTriggerPolicy.KEYCODE_9, 0, 6600L, false), "post_cooldown_3");
        check(detector.onKeyEvent(0, ReturnTriggerPolicy.KEYCODE_9, 0, 6900L, false), "post_cooldown_4_triggers");

        ReturnTriggerPolicy.DigitDetector resetter = new ReturnTriggerPolicy.DigitDetector();
        check(!resetter.onKeyEvent(0, ReturnTriggerPolicy.KEYCODE_9, 0, 1000L, false), "r1");
        check(!resetter.onKeyEvent(0, ReturnTriggerPolicy.KEYCODE_9, 0, 1200L, false), "r2");
        check(!resetter.onKeyEvent(0, ReturnTriggerPolicy.KEYCODE_9, 0, 1400L, false), "r3");
        check(!resetter.onKeyEvent(0, ReturnTriggerPolicy.KEYCODE_0, 0, 1500L, false), "other_digit_resets");
        check(!resetter.onKeyEvent(0, ReturnTriggerPolicy.KEYCODE_9, 0, 1600L, false), "r_after_0");

        ReturnTriggerPolicy.DigitDetector fg = new ReturnTriggerPolicy.DigitDetector();
        check(!fg.onKeyEvent(0, ReturnTriggerPolicy.KEYCODE_9, 0, 1000L, false), "fg1");
        check(!fg.onKeyEvent(0, ReturnTriggerPolicy.KEYCODE_9, 0, 1200L, false), "fg2");
        check(!fg.onKeyEvent(0, ReturnTriggerPolicy.KEYCODE_9, 0, 1400L, false), "fg3");
        check(!fg.onKeyEvent(0, ReturnTriggerPolicy.KEYCODE_9, 0, 1500L, true), "fg_suppresses");
        check(!fg.onKeyEvent(0, ReturnTriggerPolicy.KEYCODE_9, 0, 1600L, false), "fg_cleared_buffer");

        ReturnTriggerPolicy.DigitDetector timing = new ReturnTriggerPolicy.DigitDetector();
        check(!timing.onKeyEvent(0, ReturnTriggerPolicy.KEYCODE_9, 0, 1000L, false), "t_stale");
        check(!timing.onKeyEvent(0, ReturnTriggerPolicy.KEYCODE_9, 0, 3400L, false), "t_b1");
        check(!timing.onKeyEvent(0, ReturnTriggerPolicy.KEYCODE_9, 0, 4400L, false), "t_b2");
        check(!timing.onKeyEvent(0, ReturnTriggerPolicy.KEYCODE_9, 0, 5200L, false), "t_b3_drops_stale");
        check(timing.onKeyEvent(0, ReturnTriggerPolicy.KEYCODE_9, 0, 5600L, false), "t_b4_triggers_sliding");
    }

    private static void voiceCommandMatching() {
        String[] accepted = {
            "홈패널로 복귀", "홈패널로복귀", "홈 패널로 복귀", "홈 패널 로 복귀.",
            "\"홈패널로 복귀\"", "기가지니 홈패널로 복귀", "기가지니, 홈패널로 복귀해줘",
            "기가지니야 홈패널로 복귀해주세요", "지니야 홈 패널로 복귀해",
            "헤이 구글 홈패널로 복귀 실행", "홈패널로 복귀 이동!"
        };
        for (String phrase : accepted) {
            check(ReturnTriggerPolicy.matchesVoiceCommand(phrase), "voice_accept_" + phrase);
        }

        String[] rejected = {
            null, "", "   ", "홈 화면으로 이동", "채널 9999", "홈패널", "복귀",
            "홈패널로 복귀하는 방법 알려줘", "홈패널로 복귀라고 말해 보세요",
            "기가지니 오늘 날씨 알려줘", "홈패널로 복귀\u0000"
        };
        for (String phrase : rejected) {
            check(!ReturnTriggerPolicy.matchesVoiceCommand(phrase), "voice_reject_" + phrase);
        }
    }

    private static void voicePackageAllowlist() {
        check(ReturnTriggerPolicy.allowedVoiceSourcePackage("com.kt.gigagenie.launcher"), "kt_launcher");
        check(ReturnTriggerPolicy.allowedVoiceSourcePackage("com.kt.gigagenie.voicerecognition"), "kt_voice");
        check(ReturnTriggerPolicy.allowedVoiceSourcePackage("com.kt.gigagenie.mc"), "kt_mc");
        check(ReturnTriggerPolicy.allowedVoiceSourcePackage("com.kt.gigagenie.ollehtv"), "kt_ollehtv");
        check(!ReturnTriggerPolicy.allowedVoiceSourcePackage("dev.mimi.homepanel"), "reject_self");
        check(!ReturnTriggerPolicy.allowedVoiceSourcePackage("net.quber.afactorymode"), "reject_bootstrap");
        check(!ReturnTriggerPolicy.allowedVoiceSourcePackage("com.android.settings"), "reject_settings");
        check(!ReturnTriggerPolicy.allowedVoiceSourcePackage(null), "reject_null_pkg");
    }

    private static void returnRequestValidation() {
        String id = "0123456789abcdef0123456789abcdef";
        check(ReturnTriggerPolicy.validReturnRequest(1, "return_home", id, "web", 1800000000L), "valid_web");
        check(ReturnTriggerPolicy.validReturnRequest(1, "return_home", id, "ha", 1800000000L), "valid_ha");
        check(ReturnTriggerPolicy.validReturnRequest(1, "return_home", id, "voice", 1800000000L), "valid_voice");
        check(ReturnTriggerPolicy.validReturnRequest(1, "return_home", id, "cli", 1800000000L), "valid_cli");
        check(!ReturnTriggerPolicy.validReturnRequest(2, "return_home", id, "web", 1800000000L), "bad_schema");
        check(!ReturnTriggerPolicy.validReturnRequest(1, "update", id, "web", 1800000000L), "bad_action");
        check(!ReturnTriggerPolicy.validReturnRequest(1, "return_home", "short", "web", 1800000000L), "bad_id");
        check(!ReturnTriggerPolicy.validReturnRequest(1, "return_home", id, "unknown", 1800000000L), "bad_source");
    }

    private static void returnPollBackoff() {
        // Background exponential backoff: 2s -> 4s -> 8s -> 16s -> 30s max, resetting to 2s on success (0 failures)
        check(ReturnTriggerPolicy.nextReturnPollDelayMs(0, false) == 2000L, "backoff_bg_0_base_2s");
        check(ReturnTriggerPolicy.nextReturnPollDelayMs(1, false) == 4000L, "backoff_bg_1_4s");
        check(ReturnTriggerPolicy.nextReturnPollDelayMs(2, false) == 8000L, "backoff_bg_2_8s");
        check(ReturnTriggerPolicy.nextReturnPollDelayMs(3, false) == 16000L, "backoff_bg_3_16s");
        check(ReturnTriggerPolicy.nextReturnPollDelayMs(4, false) == 30000L, "backoff_bg_4_30s_cap");
        check(ReturnTriggerPolicy.nextReturnPollDelayMs(5, false) == 30000L, "backoff_bg_5_30s_cap");
        check(ReturnTriggerPolicy.nextReturnPollDelayMs(Integer.MAX_VALUE, false) == 30000L, "backoff_bg_overflow_safe");
        check(ReturnTriggerPolicy.nextReturnPollDelayMs(-1, false) == 2000L, "backoff_bg_negative_safe");
        // Foreground floor remains 10s, backing off up to 30s if repeatedly offline
        check(ReturnTriggerPolicy.nextReturnPollDelayMs(0, true) == 10000L, "backoff_fg_0_10s");
        check(ReturnTriggerPolicy.nextReturnPollDelayMs(2, true) == 10000L, "backoff_fg_2_10s");
        check(ReturnTriggerPolicy.nextReturnPollDelayMs(3, true) == 16000L, "backoff_fg_3_16s");
        check(ReturnTriggerPolicy.nextReturnPollDelayMs(4, true) == 30000L, "backoff_fg_4_30s");
    }

    private static void accessibilitySettingsList() {
        String own = ReturnTriggerPolicy.RETURN_SERVICE_COMPONENT;
        String other = "com.example.other/com.example.OtherService";
        check(own.equals(ReturnTriggerPolicy.addAccessibilityService(null, own)), "add_empty");
        check((other + ":" + own).equals(ReturnTriggerPolicy.addAccessibilityService(other, own)), "add_preserve_other");
        check((other + ":" + own).equals(ReturnTriggerPolicy.addAccessibilityService(other + ":" + own, own)), "add_idempotent");
        check(ReturnTriggerPolicy.containsAccessibilityService(other + ":" + own, own), "contains_true");
        check(other.equals(ReturnTriggerPolicy.removeAccessibilityService(other + ":" + own, own)), "remove_keeps_other");
        check("".equals(ReturnTriggerPolicy.removeAccessibilityService(own, own)), "remove_only_own");
    }

    private static void check(boolean condition, String label) {
        checks++;
        if (!condition) throw new AssertionError(label);
    }
}
