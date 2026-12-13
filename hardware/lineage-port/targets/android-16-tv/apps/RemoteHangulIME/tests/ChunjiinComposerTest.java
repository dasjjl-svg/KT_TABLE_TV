import org.ct1105.input.tv.ChunjiinComposer;

public final class ChunjiinComposerTest {
    private static int passed;

    private static void check(String expected, String actual, String label) {
        if (!expected.equals(actual)) {
            throw new AssertionError(label + ": expected <" + expected + "> but got <" + actual + ">");
        }
        passed++;
    }

    /**
     * Simulates pressing a sequence of Chunjiin keys:
     * '0'..'9' -> Korean digit, '*' -> advanceOrSpace, '<' -> backspace, '|' -> 2s pause.
     */
    private static String typeKorean(String sequence) {
        ChunjiinComposer c = new ChunjiinComposer();
        StringBuilder committed = new StringBuilder();
        long now = 1000L;
        for (int i = 0; i < sequence.length(); i++) {
            char ch = sequence.charAt(i);
            if (ch == '|') {
                now += 2000L;
                continue;
            }
            now += 150L;
            if (ch >= '0' && ch <= '9') {
                ChunjiinComposer.Result r = c.pressKoreanDigit(ch - '0', now);
                committed.append(r.commit);
            } else if (ch == '*') {
                ChunjiinComposer.Result r = c.advanceOrSpace();
                committed.append(r.commit);
            } else if (ch == '<') {
                if (c.isComposing()) {
                    c.backspace();
                } else if (committed.length() > 0) {
                    committed.setLength(committed.length() - 1);
                }
            }
        }
        committed.append(c.flushComposing());
        return committed.toString();
    }

    private static String typeEnglish(String sequence, boolean upper) {
        ChunjiinComposer c = new ChunjiinComposer();
        StringBuilder committed = new StringBuilder();
        long now = 1000L;
        for (int i = 0; i < sequence.length(); i++) {
            char ch = sequence.charAt(i);
            if (ch == '|') {
                now += 2000L;
                continue;
            }
            now += 150L;
            if (ch >= '0' && ch <= '9') {
                ChunjiinComposer.Result r = c.pressEnglishDigit(ch - '0', upper, now);
                committed.append(r.commit);
            } else if (ch == '*') {
                ChunjiinComposer.Result r = c.advanceOrSpace();
                committed.append(r.commit);
            }
        }
        committed.append(c.flushComposing());
        return committed.toString();
    }

    public static void main(String[] args) {
        // 1. All 21 Korean vowels combined with ㅇ (0)
        check("이", typeKorean("01"), "vowel ㅣ");
        check("아", typeKorean("012"), "vowel ㅏ");
        check("야", typeKorean("0122"), "vowel ㅑ");
        check("애", typeKorean("0121"), "vowel ㅐ");
        check("얘", typeKorean("01221"), "vowel ㅒ");
        check("어", typeKorean("021"), "vowel ㅓ");
        check("여", typeKorean("0221"), "vowel ㅕ");
        check("에", typeKorean("0211"), "vowel ㅔ");
        check("예", typeKorean("02211"), "vowel ㅖ");
        check("으", typeKorean("03"), "vowel ㅡ");
        check("의", typeKorean("031"), "vowel ㅢ");
        check("오", typeKorean("023"), "vowel ㅗ");
        check("요", typeKorean("0223"), "vowel ㅛ");
        check("외", typeKorean("0231"), "vowel ㅚ");
        check("와", typeKorean("02312"), "vowel ㅘ");
        check("왜", typeKorean("023121"), "vowel ㅙ");
        check("우", typeKorean("032"), "vowel ㅜ");
        check("유", typeKorean("0322"), "vowel ㅠ");
        check("위", typeKorean("0321"), "vowel ㅟ");
        check("워", typeKorean("03221"), "vowel ㅝ");
        check("웨", typeKorean("032211"), "vowel ㅞ");

        // 2. Real Korean TV / Smart Home phrases
        check("지니야", typeKorean("91510122"), "지니야");
        check("유튜브", typeKorean("03226632273"), "유튜브");
        check("넷플릭스", typeKorean("5211877355*551483"), "넷플릭스");
        check("라프텔", typeKorean("55127736621155"), "라프텔");
        check("쿠팡플레이", typeKorean("44327712077355*5521101"), "쿠팡플레이");
        check("학교", typeKorean("88124*4223"), "학교 with * advance");
        check("학교", typeKorean("88124|4223"), "학교 with timeout advance");
        check("안녕 세상", typeKorean("0125*52210**82118120"), "안녕 세상 with * space");
        check("고마워", typeKorean("423001203221"), "고마워 liaison");
        check("없어", typeKorean("02178021"), "없어 compound batchim");
        check("업소", typeKorean("0217823"), "업소 compound batchim split");
        check("업하", typeKorean("02178812"), "업하 compound batchim revert on multi-tap");
        check("일거", typeKorean("0155421"), "일거 compound batchim liaison");
        check("읽어", typeKorean("01554021"), "읽어 compound batchim + ㅇㅓ");

        // 3. Backspace decomposition
        check("와", typeKorean("023121<"), "왜 backspace -> 와");
        check("한", typeKorean("881254<"), "한+ㄱ backspace");

        // 4. English multi-tap
        check("tv", typeEnglish("8*888", false), "English tv with * advance");
        check("tv", typeEnglish("8|888", false), "English tv with timeout advance");
        check("KT", typeEnglish("558", true), "English KT");
        check("a.b", typeEnglish("2122", false), "English URL dot");

        System.out.println(passed + " ChunjiinComposer cases passed");
    }
}
