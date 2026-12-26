package org.ct1105.input.tv;

public final class KeyboardModel {
    public enum Mode { KOREAN, ENGLISH, SYMBOLS }
    public enum Action {
        TEXT, LANGUAGE, SYMBOLS, SHIFT, SPACE, DELETE, ENTER, HIDE, CURSOR_LEFT, CURSOR_RIGHT
    }
    public enum Direction { LEFT, RIGHT, UP, DOWN }

    static final int UNITS = 11;
    static final int ROWS = 5;

    public static final class Key {
        public final String label;
        public final Action action;
        public final int codePoint;
        final int units;

        Key(String label, Action action, int codePoint, int units) {
            this.label = label;
            this.action = action;
            this.codePoint = codePoint;
            this.units = units;
        }
    }

    private Mode mode = Mode.KOREAN;
    private Mode alphabet = Mode.KOREAN;
    private boolean shifted;
    private boolean keypadFocused;
    private int row = 1;
    private int column;
    private int targetUnit;
    private final Key[][] keys = new Key[ROWS][];

    public KeyboardModel() {
        rebuild();
    }

    public Mode mode() { return mode; }
    public boolean shifted() { return shifted; }
    public boolean isKeypadFocused() { return keypadFocused; }
    public void setKeypadFocused(boolean focused) { keypadFocused = focused; }
    public int row() { return row; }
    public int column() { return column; }
    public int rowCount() { return keys.length; }
    public int columnCount(int r) { return keys[r].length; }
    public Key key(int r, int c) { return keys[r][c]; }
    public Key selected() { return key(row, column); }

    public void select(int r, int c) {
        if (r < 0 || r >= keys.length || c < 0 || c >= keys[r].length) {
            throw new IllegalArgumentException("Key outside keyboard");
        }
        row = r;
        column = c;
        targetUnit = 0;
        for (int i = 0; i < column; ++i) targetUnit += keys[row][i].units;
    }

    public void move(Direction direction) {
        if (direction == Direction.LEFT || direction == Direction.RIGHT) {
            int length = keys[row].length;
            select(row, (column + (direction == Direction.LEFT ? -1 : 1) + length) % length);
        } else {
            row = (row + (direction == Direction.UP ? -1 : 1) + ROWS) % ROWS;
            // Keep the original horizontal position when passing through a wide key.
            int unit = targetUnit;
            column = 0;
            while (unit >= keys[row][column].units) {
                unit -= keys[row][column++].units;
            }
        }
    }

    public void setMode(Mode value) {
        mode = value;
        if (value != Mode.SYMBOLS) alphabet = value;
        shifted = false;
        rebuild();
        select(1, 0);
    }

    public void toggleLanguage() {
        setMode(alphabet == Mode.KOREAN ? Mode.ENGLISH : Mode.KOREAN);
    }

    public void toggleSymbols() {
        setMode(mode == Mode.SYMBOLS ? alphabet : Mode.SYMBOLS);
    }

    public void toggleShift() {
        if (mode == Mode.SYMBOLS) return;
        shifted = !shifted;
        rebuild();
    }

    public static int koreanForLatin(int value) {
        String latin = "qwertyuiopasdfghjklzxcvbnmQWERTOP";
        String jamo = "ㅂㅈㄷㄱㅅㅛㅕㅑㅐㅔㅁㄴㅇㄹㅎㅗㅓㅏㅣㅋㅌㅊㅍㅠㅜㅡㅃㅉㄸㄲㅆㅒㅖ";
        int index = latin.indexOf(value);
        if (index < 0 && value >= 'A' && value <= 'Z') index = latin.indexOf(Character.toLowerCase(value));
        return index < 0 ? value : jamo.charAt(index);
    }

    private static Key actionKey(String label, Action action, int units) {
        return new Key(label, action, 0, units);
    }

    private Key[] characters(String layout) {
        Key[] result = new Key[UNITS];
        for (int i = 0; i < layout.length(); ++i) {
            char ch = layout.charAt(i);
            if (shifted) ch = Character.toUpperCase(ch);
            if (mode == Mode.KOREAN) ch = (char) koreanForLatin(ch);
            result[i] = new Key(String.valueOf(ch), Action.TEXT, ch, 1);
        }
        return result;
    }

    private void rebuild() {
        keys[0] = characters("1234567890");
        keys[0][10] = actionKey("지움", Action.DELETE, 1);
        if (mode == Mode.SYMBOLS) {
            keys[1] = characters("!@#$%^&*()~");
            keys[2] = characters("-_=+[]{}\\|`");
            keys[3] = characters(";:'\",.<>/?₩");
        } else {
            keys[1] = characters("qwertyuiop@");
            keys[2] = characters("asdfghjkl.!");
            keys[3] = characters(" zxcvbnm,-_");
            keys[3][0] = actionKey(shifted ? "⇧ 켬" : "⇧", Action.SHIFT, 1);
        }
        String alphabetLabel = alphabet == Mode.KOREAN ? "한글" : "ABC";
        keys[4] = new Key[]{
                actionKey(alphabet == Mode.KOREAN ? "ABC" : "한글", Action.LANGUAGE, 2),
                actionKey(mode == Mode.SYMBOLS ? alphabetLabel : "특수문자", Action.SYMBOLS, 2),
                actionKey("←", Action.CURSOR_LEFT, 1),
                actionKey("띄어쓰기", Action.SPACE, 2),
                actionKey("→", Action.CURSOR_RIGHT, 1),
                actionKey("확인 ↵", Action.ENTER, 2),
                actionKey("닫기", Action.HIDE, 1)
        };
    }
}
