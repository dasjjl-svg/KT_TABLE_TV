package org.ct1105.input.tv;

public final class KeyboardModel {
    public enum Mode { KOREAN, ENGLISH, SYMBOLS }
    public enum Action {
        CHUNJIIN_DIGIT, STAR, CYCLE_MODE, TEXT, LANGUAGE, SYMBOLS, SHIFT, SPACE, DELETE, ENTER, HIDE
    }
    public enum Direction { LEFT, RIGHT, UP, DOWN }

    public static final class Key {
        public final String badge;
        public final String label;
        public final Action action;
        public final int codePoint;

        Key(String badge, String label, Action action, int codePoint) {
            this.badge = badge;
            this.label = label;
            this.action = action;
            this.codePoint = codePoint;
        }
    }

    private Mode mode = Mode.KOREAN;
    private Mode alphabet = Mode.KOREAN;
    private boolean shifted;
    private boolean keypadFocused;
    private int row;
    private int column;
    private Key[][] keys;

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
    }

    public void selectDigitCell(int digit) {
        if (digit == 0) {
            row = 3;
            column = 1;
        } else if (digit >= 1 && digit <= 9) {
            row = (digit - 1) / 3;
            column = (digit - 1) % 3;
        }
    }

    public void move(Direction direction) {
        if (direction == Direction.LEFT) {
            column = (column + keys[row].length - 1) % keys[row].length;
        } else if (direction == Direction.RIGHT) {
            column = (column + 1) % keys[row].length;
        } else if (direction == Direction.UP) {
            row = (row + keys.length - 1) % keys.length;
            column = Math.min(column, keys[row].length - 1);
        } else {
            row = (row + 1) % keys.length;
            column = Math.min(column, keys[row].length - 1);
        }
    }

    public void setMode(Mode value) {
        mode = value;
        if (value != Mode.SYMBOLS) alphabet = value;
        shifted = false;
        rebuild();
    }

    public void toggleLanguage() {
        setMode(alphabet == Mode.KOREAN ? Mode.ENGLISH : Mode.KOREAN);
    }

    public void toggleSymbols() {
        setMode(mode == Mode.SYMBOLS ? alphabet : Mode.SYMBOLS);
    }

    public void cycleMode() {
        if (mode == Mode.KOREAN) setMode(Mode.ENGLISH);
        else if (mode == Mode.ENGLISH) setMode(Mode.SYMBOLS);
        else setMode(Mode.KOREAN);
    }

    public void toggleShift() {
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

    private static Key digitKey(int digit, String label) {
        return new Key(String.valueOf(digit), label, Action.CHUNJIIN_DIGIT, digit);
    }

    private static Key actionKey(String badge, String label, Action action) {
        return new Key(badge, label, action, 0);
    }

    private static Key textKey(String label, char ch) {
        return new Key("", label, Action.TEXT, ch);
    }

    private void rebuild() {
        if (mode == Mode.KOREAN) {
            keys = new Key[][]{
                    {
                            digitKey(1, "ㅣ"),
                            digitKey(2, "ㆍ"),
                            digitKey(3, "ㅡ"),
                            actionKey("", "← 지움", Action.DELETE),
                            actionKey("", "띄움", Action.SPACE)
                    },
                    {
                            digitKey(4, "ㄱ ㅋ"),
                            digitKey(5, "ㄴ ㄹ"),
                            digitKey(6, "ㄷ ㅌ"),
                            actionKey("", "영문", Action.LANGUAGE),
                            actionKey("", "123", Action.SYMBOLS)
                    },
                    {
                            digitKey(7, "ㅂ ㅍ"),
                            digitKey(8, "ㅅ ㅎ"),
                            digitKey(9, "ㅈ ㅊ"),
                            textKey(".", '.'),
                            actionKey("", "입력 ↵", Action.ENTER)
                    },
                    {
                            actionKey("*", "확정·띄움", Action.STAR),
                            digitKey(0, "ㅇ ㅁ"),
                            actionKey("#", "한/영/123", Action.CYCLE_MODE),
                            textKey("?", '?'),
                            actionKey("", "닫기", Action.HIDE)
                    }
            };
        } else if (mode == Mode.ENGLISH) {
            keys = new Key[][]{
                    {
                            digitKey(1, "./:@"),
                            digitKey(2, shifted ? "ABC" : "abc"),
                            digitKey(3, shifted ? "DEF" : "def"),
                            actionKey("", "← 지움", Action.DELETE),
                            actionKey("", "띄움", Action.SPACE)
                    },
                    {
                            digitKey(4, shifted ? "GHI" : "ghi"),
                            digitKey(5, shifted ? "JKL" : "jkl"),
                            digitKey(6, shifted ? "MNO" : "mno"),
                            actionKey("", shifted ? "⇧ 대문자" : "⇧ 소문자", Action.SHIFT),
                            actionKey("", "123", Action.SYMBOLS)
                    },
                    {
                            digitKey(7, shifted ? "PQRS" : "pqrs"),
                            digitKey(8, shifted ? "TUV" : "tuv"),
                            digitKey(9, shifted ? "WXYZ" : "wxyz"),
                            textKey("/", '/'),
                            actionKey("", "입력 ↵", Action.ENTER)
                    },
                    {
                            actionKey("*", "확정·띄움", Action.STAR),
                            digitKey(0, "띄움·0"),
                            actionKey("#", "한/영/123", Action.CYCLE_MODE),
                            textKey("@", '@'),
                            actionKey("", "닫기", Action.HIDE)
                    }
            };
        } else {
            keys = new Key[][]{
                    {
                            digitKey(1, "1"),
                            digitKey(2, "2"),
                            digitKey(3, "3"),
                            actionKey("", "← 지움", Action.DELETE),
                            actionKey("", "띄움", Action.SPACE)
                    },
                    {
                            digitKey(4, "4"),
                            digitKey(5, "5"),
                            digitKey(6, "6"),
                            textKey(":", ':'),
                            actionKey("", "한글", Action.LANGUAGE)
                    },
                    {
                            digitKey(7, "7"),
                            digitKey(8, "8"),
                            digitKey(9, "9"),
                            textKey("/", '/'),
                            actionKey("", "입력 ↵", Action.ENTER)
                    },
                    {
                            actionKey("*", ".:/?-", Action.STAR),
                            digitKey(0, "0"),
                            actionKey("#", "한/영/123", Action.CYCLE_MODE),
                            textKey("-", '-'),
                            actionKey("", "닫기", Action.HIDE)
                    }
            };
        }
        row = Math.min(row, keys.length - 1);
        column = Math.min(column, keys[row].length - 1);
    }
}
