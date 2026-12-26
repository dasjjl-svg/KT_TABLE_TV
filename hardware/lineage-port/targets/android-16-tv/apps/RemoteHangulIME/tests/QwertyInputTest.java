package org.ct1105.input.tv;

public final class QwertyInputTest {
    // Committing replaces the editor's composing span. Finishing preserves it as ordinary text.
    private static final class FakeEditor implements InputSession.Editor {
        final StringBuilder committed = new StringBuilder();
        String composing = "";

        @Override public void commit(String text) {
            committed.append(text);
            composing = "";
        }

        @Override public void composing(String text) {
            composing = text;
        }

        @Override public void finish() {
            commit(composing);
        }

        @Override public void deleteOneCodePoint() {
            if (!composing.isEmpty()) throw new AssertionError("deleted past active composition");
            int end = committed.length();
            if (end > 0) committed.delete(committed.offsetByCodePoints(end, -1), end);
        }
    }

    private final FakeEditor editor = new FakeEditor();
    private final InputSession session = new InputSession(editor);

    private void type(String keys, boolean korean) {
        keys.codePoints().forEach(key ->
                session.text(korean ? KeyboardModel.koreanForLatin(key) : key, korean));
    }

    private void expect(String committed, String composing) {
        if (!committed.contentEquals(editor.committed) || !composing.equals(editor.composing)
                || session.isComposing() == composing.isEmpty()) {
            throw new AssertionError("expected " + committed + "[" + composing + "] but got "
                    + editor.committed + "[" + editor.composing + "], active=" + session.isComposing());
        }
    }

    private void syllables() {
        type("gksrmf", true);
        expect("한", "글");
        session.finish();
        session.finish();
        expect("한글", "");
        type(" rkqt", true);
        expect("한글 ", "값");
        type("k", true);
        expect("한글 갑", "사");
        session.selectionMoved();
        expect("한글 갑사", "");
        type("k", true);
        expect("한글 갑사", "ㅏ");
        session.reset();
        if (session.isComposing()) throw new AssertionError("reset retained composition");
    }

    private void shiftedKeys() {
        String keys = "QWERTOPAK";
        String expected = "ㅃㅉㄸㄲㅆㅒㅖㅁㅏ";
        for (int i = 0; i < keys.length(); i++) {
            if (KeyboardModel.koreanForLatin(keys.charAt(i)) != expected.charAt(i)) {
                throw new AssertionError("incorrect shifted key " + keys.charAt(i));
            }
        }
        type("Rk dO dP", true);
        expect("까 얘 ", "예");
    }

    private void deletion() {
        type("A", false);
        type("rkqt", true);
        for (String remaining : new String[]{"갑", "가", "ㄱ", ""}) {
            session.delete();
            expect("A", remaining);
        }
        type("rhk", true);
        expect("A", "과");
        for (String remaining : new String[]{"고", "ㄱ", ""}) {
            session.delete();
            expect("A", remaining);
        }
        session.text(0x1F600, false);
        session.delete();
        expect("A", "");
        session.delete();
        expect("", "");
    }

    private void mixedText() {
        type("gks", true);
        type("TV09", false);
        type("rmf123", true);
        expect("한TV09글123", "");
        String punctuation = " !\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~";
        type("rk", true);
        type(punctuation, true);
        type(punctuation, false);
        expect("한TV09글123가" + punctuation + punctuation, "");
    }

    public static void main(String[] args) {
        new QwertyInputTest().syllables();
        new QwertyInputTest().shiftedKeys();
        new QwertyInputTest().deletion();
        new QwertyInputTest().mixedText();
        System.out.println("QwertyInputTest passed");
    }
}
