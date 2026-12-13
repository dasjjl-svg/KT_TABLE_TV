package org.ct1105.input.tv;

/**
 * Korean Chunjiin (천지인) 3x4 keypad composer + ITU ABC multi-tap composer for TV remotes.
 *
 * <p>Standard Korean Chunjiin layout:
 * <ul>
 *   <li>1: ㅣ, 2: ㆍ, 3: ㅡ</li>
 *   <li>4: ㄱ ㅋ ㄲ, 5: ㄴ ㄹ, 6: ㄷ ㅌ ㄸ</li>
 *   <li>7: ㅂ ㅍ ㅃ, 8: ㅅ ㅎ ㅆ, 9: ㅈ ㅊ ㅉ</li>
 *   <li>0: ㅇ ㅁ, *: 확정 / 띄어쓰기</li>
 * </ul>
 */
public final class ChunjiinComposer {
    public static final long MULTI_TAP_WINDOW_MS = 1200L;

    private static final int HANGUL_BASE = 0xAC00;
    private static final int JUNGSEONG_COUNT = 21;
    private static final int JONGSEONG_COUNT = 28;

    private static final int V_NONE = -1;
    private static final int V_DOT1 = 21; // ㆍ (U+318D)
    private static final int V_DOT2 = 22; // ᆢ (U+318E)

    private static final int TARGET_NONE = 0;
    private static final int TARGET_CHOSEONG = 1;
    private static final int TARGET_SIMPLE_JONG = 2;
    private static final int TARGET_COMPOUND_JONG = 3;

    private static final char[][] CONSONANT_GROUPS = new char[][]{
            {'\u3147', '\u3141'},           // 0: ㅇ ㅁ
            null,                           // 1: ㅣ
            null,                           // 2: ㆍ
            null,                           // 3: ㅡ
            {'\u3131', '\u314B', '\u3132'}, // 4: ㄱ ㅋ ㄲ
            {'\u3134', '\u3139'},           // 5: ㄴ ㄹ
            {'\u3137', '\u314C', '\u3138'}, // 6: ㄷ ㅌ ㄸ
            {'\u3142', '\u314D', '\u3143'}, // 7: ㅂ ㅍ ㅃ
            {'\u3145', '\u314E', '\u3146'}, // 8: ㅅ ㅎ ㅆ
            {'\u3148', '\u314A', '\u3149'}  // 9: ㅈ ㅊ ㅉ
    };

    private static final String[] ENGLISH_GROUPS = new String[]{
            " 0",       // 0
            "./:@-_",   // 1
            "abc2",     // 2
            "def3",     // 3
            "ghi4",     // 4
            "jkl5",     // 5
            "mno6",     // 6
            "pqrs7",    // 7
            "tuv8",     // 8
            "wxyz9"     // 9
    };

    private static final String SYMBOL_STAR_CYCLE = ".:/?=&-_@#";

    public static final class Result {
        public final String commit;
        public final String composing;

        public Result(String commit, String composing) {
            this.commit = commit;
            this.composing = composing;
        }
    }

    // Korean state
    private int mChoseong = -1;
    private int mJungseong = V_NONE;
    private int mJongseong = 0;
    private int mBaseJong = 0;
    private int mConsonantTarget = TARGET_NONE;
    private int mLastGroup = -1;
    private int mGroupTapIndex = 0;
    private long mLastTapMs = -10_000L;

    // English / Symbol multi-tap state
    private char mPendingAscii = 0;
    private int mAsciiGroup = -1;
    private int mAsciiTapIndex = 0;
    private long mAsciiTapMs = -10_000L;

    public boolean isComposing() {
        return mChoseong >= 0 || mJungseong != V_NONE || mPendingAscii != 0;
    }

    public String getComposing() {
        if (mPendingAscii != 0) {
            return String.valueOf(mPendingAscii);
        }
        if (mChoseong < 0) {
            return vowelOnlyString(mJungseong);
        }
        if (mJungseong == V_NONE) {
            return String.valueOf(choseongToCompat(mChoseong));
        }
        if (mJungseong == V_DOT1 || mJungseong == V_DOT2) {
            return String.valueOf(choseongToCompat(mChoseong)) + vowelOnlyString(mJungseong);
        }
        int syllable = HANGUL_BASE + (mChoseong * JUNGSEONG_COUNT + mJungseong) * JONGSEONG_COUNT
                + (mJongseong > 0 ? mJongseong : 0);
        return String.valueOf((char) syllable);
    }

    public void reset() {
        mChoseong = -1;
        mJungseong = V_NONE;
        mJongseong = 0;
        mBaseJong = 0;
        mConsonantTarget = TARGET_NONE;
        mLastGroup = -1;
        mGroupTapIndex = 0;
        mLastTapMs = -10_000L;
        mPendingAscii = 0;
        mAsciiGroup = -1;
        mAsciiTapIndex = 0;
        mAsciiTapMs = -10_000L;
    }

    public String flushComposing() {
        String text = getComposing();
        reset();
        return text;
    }

    /**
     * Handles the '*' button: if currently composing (or multi-tapping), confirms the current
     * character so the next same-group key starts fresh; if idle, inserts a space.
     */
    public Result advanceOrSpace() {
        if (isComposing()) {
            String committed = flushComposing();
            return new Result(committed, "");
        }
        return new Result(" ", "");
    }

    public Result pressKoreanDigit(int digit, long nowMs) {
        String prefix = "";
        if (mPendingAscii != 0) {
            prefix = String.valueOf(mPendingAscii);
            mPendingAscii = 0;
            mAsciiGroup = -1;
        }
        if (digit == 1 || digit == 2 || digit == 3) {
            Result r = processVowelKey(digit);
            return prefix.isEmpty() ? r : new Result(prefix + r.commit, r.composing);
        }
        if (digit == 0 || (digit >= 4 && digit <= 9)) {
            Result r = processConsonantKey(digit, nowMs);
            return prefix.isEmpty() ? r : new Result(prefix + r.commit, r.composing);
        }
        return new Result(prefix, getComposing());
    }

    public Result pressEnglishDigit(int digit, boolean upperCase, long nowMs) {
        if (digit < 0 || digit > 9) return new Result("", getComposing());
        String prefix = "";
        if (mChoseong >= 0 || mJungseong != V_NONE) {
            prefix = getComposing();
            mChoseong = -1;
            mJungseong = V_NONE;
            mJongseong = 0;
            mLastGroup = -1;
        }
        String chars = ENGLISH_GROUPS[digit];
        if (mPendingAscii != 0 && mAsciiGroup == digit && (nowMs - mAsciiTapMs) <= MULTI_TAP_WINDOW_MS) {
            mAsciiTapIndex = (mAsciiTapIndex + 1) % chars.length();
            char ch = chars.charAt(mAsciiTapIndex);
            if (upperCase && ch >= 'a' && ch <= 'z') ch = Character.toUpperCase(ch);
            mPendingAscii = ch;
            mAsciiTapMs = nowMs;
            return new Result(prefix, getComposing());
        }
        if (mPendingAscii != 0) {
            prefix += mPendingAscii;
        }
        mAsciiGroup = digit;
        mAsciiTapIndex = 0;
        mAsciiTapMs = nowMs;
        char ch = chars.charAt(0);
        if (upperCase && ch >= 'a' && ch <= 'z') ch = Character.toUpperCase(ch);
        if (ch == ' ') {
            // Space commits immediately unless cycled to '0'
            mPendingAscii = ' ';
            return new Result(prefix, getComposing());
        }
        mPendingAscii = ch;
        return new Result(prefix, getComposing());
    }

    public Result pressSymbolStar(long nowMs) {
        String prefix = "";
        if (mChoseong >= 0 || mJungseong != V_NONE) {
            prefix = getComposing();
            mChoseong = -1;
            mJungseong = V_NONE;
            mJongseong = 0;
            mLastGroup = -1;
        }
        if (mPendingAscii != 0 && mAsciiGroup == 99 && (nowMs - mAsciiTapMs) <= MULTI_TAP_WINDOW_MS) {
            mAsciiTapIndex = (mAsciiTapIndex + 1) % SYMBOL_STAR_CYCLE.length();
            mPendingAscii = SYMBOL_STAR_CYCLE.charAt(mAsciiTapIndex);
            mAsciiTapMs = nowMs;
            return new Result(prefix, getComposing());
        }
        if (mPendingAscii != 0) {
            prefix += mPendingAscii;
        }
        mAsciiGroup = 99;
        mAsciiTapIndex = 0;
        mAsciiTapMs = nowMs;
        mPendingAscii = SYMBOL_STAR_CYCLE.charAt(0);
        return new Result(prefix, getComposing());
    }

    public String backspace() {
        if (!isComposing()) return null;
        if (mPendingAscii != 0) {
            reset();
            return "";
        }
        mLastGroup = -1;
        mConsonantTarget = TARGET_NONE;
        if (mJongseong > 0) {
            int[] split = splitCompoundJongseong(mJongseong);
            mJongseong = split != null ? split[0] : 0;
            return getComposing();
        }
        if (mJungseong != V_NONE) {
            mJungseong = previousVowel(mJungseong);
            return getComposing();
        }
        reset();
        return "";
    }

    private Result processVowelKey(int key) {
        mLastGroup = -1;
        mConsonantTarget = TARGET_NONE;
        mBaseJong = 0;

        // If CVC is active, split final consonant to become initial of new syllable
        if (mChoseong >= 0 && mJungseong >= 0 && mJungseong < JUNGSEONG_COUNT && mJongseong > 0) {
            int[] split = splitCompoundJongseong(mJongseong);
            String committed;
            if (split != null) {
                committed = syllable(mChoseong, mJungseong, split[0]);
                mChoseong = split[1];
            } else {
                committed = syllable(mChoseong, mJungseong, 0);
                mChoseong = jongseongToChoseong(mJongseong);
                if (mChoseong < 0) mChoseong = 11;
            }
            mJongseong = 0;
            mJungseong = transitionVowel(V_NONE, key);
            return new Result(committed, getComposing());
        }

        // Try combining into current vowel state
        int combined = transitionVowel(mJungseong, key);
        if (combined != -99) {
            mJungseong = combined;
            return new Result("", getComposing());
        }

        // Cannot combine further: commit current syllable/vowel and start new standalone vowel
        String committed = getComposing();
        mChoseong = -1;
        mJongseong = 0;
        mJungseong = transitionVowel(V_NONE, key);
        return new Result(committed, getComposing());
    }

    private Result processConsonantKey(int group, long nowMs) {
        char[] cycle = CONSONANT_GROUPS[group];
        boolean sameGroupMultiTap = (mLastGroup == group)
                && (mConsonantTarget != TARGET_NONE)
                && ((nowMs - mLastTapMs) <= MULTI_TAP_WINDOW_MS);

        if (sameGroupMultiTap) {
            mGroupTapIndex = (mGroupTapIndex + 1) % cycle.length;
            mLastTapMs = nowMs;
            char nextCompat = cycle[mGroupTapIndex];
            int nextCho = compatToChoseong(nextCompat);

            if (mConsonantTarget == TARGET_CHOSEONG) {
                mChoseong = nextCho;
                return new Result("", getComposing());
            }
            if (mConsonantTarget == TARGET_SIMPLE_JONG) {
                int nextJong = compatToJongseong(nextCompat);
                if (nextJong > 0) {
                    mJongseong = nextJong;
                    return new Result("", getComposing());
                }
                // Tense consonant (ㄸ, ㅃ, ㅉ) cannot be batchim -> commit CV and start new choseong
                mJongseong = 0;
                String committed = getComposing();
                mChoseong = nextCho;
                mJungseong = V_NONE;
                mJongseong = 0;
                mBaseJong = 0;
                mConsonantTarget = TARGET_CHOSEONG;
                return new Result(committed, getComposing());
            }
            if (mConsonantTarget == TARGET_COMPOUND_JONG) {
                int compound = tryCompoundJongseong(mBaseJong, nextCompat);
                if (compound > 0) {
                    mJongseong = compound;
                    return new Result("", getComposing());
                }
                // Revert compound batchim back to mBaseJong, commit CVC, and start new choseong
                mJongseong = mBaseJong;
                String committed = getComposing();
                mChoseong = nextCho;
                mJungseong = V_NONE;
                mJongseong = 0;
                mBaseJong = 0;
                mConsonantTarget = TARGET_CHOSEONG;
                return new Result(committed, getComposing());
            }
        }

        // Fresh consonant press
        char firstCompat = cycle[0];
        int firstCho = compatToChoseong(firstCompat);
        mLastGroup = group;
        mGroupTapIndex = 0;
        mLastTapMs = nowMs;

        // Empty state
        if (mChoseong < 0 && mJungseong == V_NONE) {
            mChoseong = firstCho;
            mConsonantTarget = TARGET_CHOSEONG;
            return new Result("", getComposing());
        }

        // CV state (with real vowel, not dot-only) -> attach simple jongseong
        if (mChoseong >= 0 && mJungseong >= 0 && mJungseong < JUNGSEONG_COUNT && mJongseong == 0) {
            int jong = compatToJongseong(firstCompat);
            if (jong > 0) {
                mJongseong = jong;
                mBaseJong = 0;
                mConsonantTarget = TARGET_SIMPLE_JONG;
                return new Result("", getComposing());
            }
        }

        // CVC state -> try compound jongseong
        if (mChoseong >= 0 && mJungseong >= 0 && mJungseong < JUNGSEONG_COUNT && mJongseong > 0) {
            int compound = tryCompoundJongseong(mJongseong, firstCompat);
            if (compound > 0) {
                mBaseJong = mJongseong;
                mJongseong = compound;
                mConsonantTarget = TARGET_COMPOUND_JONG;
                return new Result("", getComposing());
            }
        }

        // Otherwise commit current composing and start new syllable with firstCho
        String committed = getComposing();
        mChoseong = firstCho;
        mJungseong = V_NONE;
        mJongseong = 0;
        mBaseJong = 0;
        mConsonantTarget = TARGET_CHOSEONG;
        return new Result(committed, getComposing());
    }

    /**
     * Samsung Chunjiin vowel transition table.
     * key: 1 = ㅣ, 2 = ㆍ, 3 = ㅡ. Returns -99 if not combinable.
     */
    private static int transitionVowel(int current, int key) {
        if (current == V_NONE) {
            if (key == 1) return 20;     // ㅣ
            if (key == 2) return V_DOT1; // ㆍ
            if (key == 3) return 18;     // ㅡ
            return -99;
        }
        switch (current) {
            case V_DOT1: // ㆍ
                if (key == 2) return V_DOT2; // ᆢ
                if (key == 1) return 4;      // ㅓ
                if (key == 3) return 8;      // ㅗ
                return -99;
            case V_DOT2: // ᆢ
                if (key == 2) return V_DOT1; // cycle ᆢ -> ㆍ
                if (key == 1) return 6;      // ㅕ
                if (key == 3) return 12;     // ㅛ
                return -99;
            case 20: // ㅣ
                if (key == 2) return 0;      // ㅏ
                return -99;
            case 0: // ㅏ
                if (key == 2) return 2;      // ㅑ
                if (key == 1) return 1;      // ㅐ
                return -99;
            case 2: // ㅑ
                if (key == 2) return 0;      // cycle ㅑ -> ㅏ
                if (key == 1) return 3;      // ㅒ
                return -99;
            case 4: // ㅓ
                if (key == 1) return 5;      // ㅔ
                if (key == 2) return 6;      // ㅕ convenience
                return -99;
            case 6: // ㅕ
                if (key == 1) return 7;      // ㅖ
                return -99;
            case 18: // ㅡ
                if (key == 2) return 13;     // ㅜ
                if (key == 1) return 19;     // ㅢ
                return -99;
            case 8: // ㅗ
                if (key == 1) return 11;     // ㅚ
                if (key == 2) return 12;     // ㅛ convenience
                return -99;
            case 11: // ㅚ
                if (key == 2) return 9;      // ㅘ (ㅗ+ㅣ+ㆍ)
                return -99;
            case 9: // ㅘ
                if (key == 1) return 10;     // ㅙ (ㅘ+ㅣ)
                return -99;
            case 13: // ㅜ
                if (key == 2) return 17;     // ㅠ
                if (key == 1) return 16;     // ㅟ
                return -99;
            case 17: // ㅠ
                if (key == 2) return 13;     // cycle ㅠ -> ㅜ
                if (key == 1) return 14;     // ㅝ (ㅡ+ㆍ+ㆍ+ㅣ)
                return -99;
            case 14: // ㅝ
                if (key == 1) return 15;     // ㅞ (ㅝ+ㅣ)
                return -99;
            default:
                return -99;
        }
    }

    private static int previousVowel(int v) {
        switch (v) {
            case V_DOT2: return V_DOT1;
            case V_DOT1: return V_NONE;
            case 0: return 20;      // ㅏ -> ㅣ
            case 1: return 0;       // ㅐ -> ㅏ
            case 2: return 0;       // ㅑ -> ㅏ
            case 3: return 2;       // ㅒ -> ㅑ
            case 4: return V_DOT1;  // ㅓ -> ㆍ
            case 5: return 4;       // ㅔ -> ㅓ
            case 6: return V_DOT2;  // ㅕ -> ᆢ
            case 7: return 6;       // ㅖ -> ㅕ
            case 8: return V_DOT1;  // ㅗ -> ㆍ
            case 9: return 11;      // ㅘ -> ㅚ
            case 10: return 9;      // ㅙ -> ㅘ
            case 11: return 8;      // ㅚ -> ㅗ
            case 12: return V_DOT2; // ㅛ -> ᆢ
            case 13: return 18;     // ㅜ -> ㅡ
            case 14: return 17;     // ㅝ -> ㅠ
            case 15: return 14;     // ㅞ -> ㅝ
            case 16: return 13;     // ㅟ -> ㅜ
            case 17: return 13;     // ㅠ -> ㅜ
            case 19: return 18;     // ㅢ -> ㅡ
            default: return V_NONE;
        }
    }

    private static String vowelOnlyString(int v) {
        if (v == V_NONE) return "";
        if (v == V_DOT1) return "\u318D"; // ㆍ
        if (v == V_DOT2) return "\u318E"; // ᆢ
        return String.valueOf((char) (0x314F + v));
    }

    private static String syllable(int cho, int jung, int jong) {
        return String.valueOf((char) (HANGUL_BASE + (cho * JUNGSEONG_COUNT + jung) * JONGSEONG_COUNT + jong));
    }

    private static int compatToChoseong(char code) {
        switch (code) {
            case 0x3131: return 0;  // ㄱ
            case 0x3132: return 1;  // ㄲ
            case 0x3134: return 2;  // ㄴ
            case 0x3137: return 3;  // ㄷ
            case 0x3138: return 4;  // ㄸ
            case 0x3139: return 5;  // ㄹ
            case 0x3141: return 6;  // ㅁ
            case 0x3142: return 7;  // ㅂ
            case 0x3143: return 8;  // ㅃ
            case 0x3145: return 9;  // ㅅ
            case 0x3146: return 10; // ㅆ
            case 0x3147: return 11; // ㅇ
            case 0x3148: return 12; // ㅈ
            case 0x3149: return 13; // ㅉ
            case 0x314A: return 14; // ㅊ
            case 0x314B: return 15; // ㅋ
            case 0x314C: return 16; // ㅌ
            case 0x314D: return 17; // ㅍ
            case 0x314E: return 18; // ㅎ
            default: return -1;
        }
    }

    private static char choseongToCompat(int cho) {
        final char[] table = {
                0x3131, 0x3132, 0x3134, 0x3137, 0x3138, 0x3139, 0x3141, 0x3142, 0x3143,
                0x3145, 0x3146, 0x3147, 0x3148, 0x3149, 0x314A, 0x314B, 0x314C, 0x314D, 0x314E
        };
        return (cho >= 0 && cho < table.length) ? table[cho] : 0;
    }

    private static int compatToJongseong(char code) {
        switch (code) {
            case 0x3131: return 1;  // ㄱ
            case 0x3132: return 2;  // ㄲ
            case 0x3134: return 4;  // ㄴ
            case 0x3137: return 7;  // ㄷ
            case 0x3139: return 8;  // ㄹ
            case 0x3141: return 16; // ㅁ
            case 0x3142: return 17; // ㅂ
            case 0x3145: return 19; // ㅅ
            case 0x3146: return 20; // ㅆ
            case 0x3147: return 21; // ㅇ
            case 0x3148: return 22; // ㅈ
            case 0x314A: return 23; // ㅊ
            case 0x314B: return 24; // ㅋ
            case 0x314C: return 25; // ㅌ
            case 0x314D: return 26; // ㅍ
            case 0x314E: return 27; // ㅎ
            default: return 0;
        }
    }

    private static int jongseongToChoseong(int jong) {
        switch (jong) {
            case 1: return 0;
            case 2: return 1;
            case 4: return 2;
            case 7: return 3;
            case 8: return 5;
            case 16: return 6;
            case 17: return 7;
            case 19: return 9;
            case 20: return 10;
            case 21: return 11;
            case 22: return 12;
            case 23: return 14;
            case 24: return 15;
            case 25: return 16;
            case 26: return 17;
            case 27: return 18;
            default: return -1;
        }
    }

    private static int tryCompoundJongseong(int jong1, char newCode) {
        if (jong1 == 1 && newCode == 0x3145) return 3;   // ㄳ
        if (jong1 == 4 && newCode == 0x3148) return 5;   // ㄵ
        if (jong1 == 4 && newCode == 0x314E) return 6;   // ㄶ
        if (jong1 == 8 && newCode == 0x3131) return 9;   // ㄺ
        if (jong1 == 8 && newCode == 0x3141) return 10;  // ㄻ
        if (jong1 == 8 && newCode == 0x3142) return 11;  // ㄼ
        if (jong1 == 8 && newCode == 0x3145) return 12;  // ㄽ
        if (jong1 == 8 && newCode == 0x314C) return 13;  // ㄾ
        if (jong1 == 8 && newCode == 0x314D) return 14;  // ㄿ
        if (jong1 == 8 && newCode == 0x314E) return 15;  // ㅀ
        if (jong1 == 17 && newCode == 0x3145) return 18; // ㅄ
        return 0;
    }

    private static int[] splitCompoundJongseong(int compound) {
        switch (compound) {
            case 3: return new int[]{1, 9};
            case 5: return new int[]{4, 12};
            case 6: return new int[]{4, 18};
            case 9: return new int[]{8, 0};
            case 10: return new int[]{8, 6};
            case 11: return new int[]{8, 7};
            case 12: return new int[]{8, 9};
            case 13: return new int[]{8, 16};
            case 14: return new int[]{8, 17};
            case 15: return new int[]{8, 18};
            case 18: return new int[]{17, 9};
            default: return null;
        }
    }
}
