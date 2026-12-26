package org.ct1105.input.tv;

public final class InputSession {
    public interface Editor {
        void commit(String text);
        void composing(String text);
        void finish();
        void deleteOneCodePoint();
    }

    private final HangulComposer dubeolsik = new HangulComposer();
    private final Editor editor;

    public InputSession(Editor editor) {
        this.editor = editor;
    }

    public boolean isComposing() {
        return dubeolsik.isComposing();
    }

    public void reset() {
        dubeolsik.reset();
    }

    public void text(int codePoint, boolean korean) {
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
        if (dubeolsik.isComposing()) {
            String remaining = dubeolsik.backspace();
            editor.composing(remaining);
            if (remaining.isEmpty()) editor.finish();
        } else {
            editor.deleteOneCodePoint();
        }
    }

    public void finish() {
        if (dubeolsik.isComposing()) {
            editor.commit(dubeolsik.getComposing());
            dubeolsik.reset();
        }
        editor.finish();
    }

    public void selectionMoved() {
        dubeolsik.reset();
        editor.finish();
    }
}
