package org.ct1105.input.tv;

public final class InputSession {
    public interface Editor {
        void commit(String text);
        void composing(String text);
        void finish();
        void deleteOneCodePoint();
    }

    private final HangulComposer dubeolsik = new HangulComposer();
    private final ChunjiinComposer chunjiin = new ChunjiinComposer();
    private final Editor editor;

    public InputSession(Editor editor) {
        this.editor = editor;
    }

    public boolean isComposing() {
        return chunjiin.isComposing() || dubeolsik.isComposing();
    }

    public void reset() {
        chunjiin.reset();
        dubeolsik.reset();
    }

    private void flushDubeolsik() {
        if (dubeolsik.isComposing()) {
            editor.commit(dubeolsik.getComposing());
            dubeolsik.reset();
            editor.finish();
        }
    }

    private void flushChunjiin() {
        if (chunjiin.isComposing()) {
            editor.commit(chunjiin.flushComposing());
            editor.finish();
        }
    }

    private void applyChunjiinResult(ChunjiinComposer.Result result) {
        if (!result.commit.isEmpty()) {
            editor.commit(result.commit);
        }
        editor.composing(result.composing);
        if (result.composing.isEmpty()) {
            editor.finish();
        }
    }

    public void chunjiinDigit(int digit, KeyboardModel.Mode mode, boolean upperCase, long nowMs) {
        flushDubeolsik();
        if (mode == KeyboardModel.Mode.KOREAN) {
            applyChunjiinResult(chunjiin.pressKoreanDigit(digit, nowMs));
        } else if (mode == KeyboardModel.Mode.ENGLISH) {
            applyChunjiinResult(chunjiin.pressEnglishDigit(digit, upperCase, nowMs));
        } else {
            flushChunjiin();
            editor.commit(String.valueOf(digit));
        }
    }

    public void starKey(KeyboardModel.Mode mode, long nowMs) {
        flushDubeolsik();
        if (mode == KeyboardModel.Mode.SYMBOLS) {
            applyChunjiinResult(chunjiin.pressSymbolStar(nowMs));
        } else {
            applyChunjiinResult(chunjiin.advanceOrSpace());
        }
    }

    public void text(int codePoint, boolean korean) {
        flushChunjiin();
        if (korean && codePoint >= 0x3131 && codePoint <= 0x3163) {
            HangulComposer.Result result = dubeolsik.compose(codePoint);
            if (!result.commit.isEmpty()) editor.commit(result.commit);
            editor.composing(result.composing);
            if (result.composing.isEmpty()) editor.finish();
        } else {
            finish();
            editor.commit(new String(Character.toChars(codePoint)));
        }
    }

    public void delete() {
        if (chunjiin.isComposing()) {
            String remaining = chunjiin.backspace();
            editor.composing(remaining);
            if (remaining.isEmpty()) editor.finish();
        } else if (dubeolsik.isComposing()) {
            String remaining = dubeolsik.backspace();
            editor.composing(remaining);
            if (remaining.isEmpty()) editor.finish();
        } else {
            editor.deleteOneCodePoint();
        }
    }

    public void finish() {
        if (chunjiin.isComposing()) {
            editor.commit(chunjiin.flushComposing());
        }
        if (dubeolsik.isComposing()) {
            editor.commit(dubeolsik.getComposing());
            dubeolsik.reset();
        }
        chunjiin.reset();
        editor.finish();
    }

    public void selectionMoved() {
        chunjiin.reset();
        dubeolsik.reset();
        editor.finish();
    }
}
