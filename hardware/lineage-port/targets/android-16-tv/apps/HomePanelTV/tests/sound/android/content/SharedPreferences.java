package android.content;

import java.util.HashMap;
import java.util.Map;

public class SharedPreferences {
    private final Map<String, Object> values = new HashMap<>();

    public String getString(String key, String fallback) {
        Object v = values.get(key);
        if (v == null) return fallback;
        if (v instanceof String) return (String) v;
        throw new ClassCastException(key);
    }

    public int getInt(String key, int fallback) {
        Object v = values.get(key);
        if (v == null) return fallback;
        if (v instanceof Integer) return (Integer) v;
        throw new ClassCastException(key);
    }

    public boolean getBoolean(String key, boolean fallback) {
        Object v = values.get(key);
        if (v == null) return fallback;
        if (v instanceof Boolean) return (Boolean) v;
        throw new ClassCastException(key);
    }

    public Editor edit() { return new Editor(); }

    public final class Editor {
        private final Map<String, Object> pending = new HashMap<>();
        public Editor putString(String key, String value) {
            pending.put(key, value);
            return this;
        }
        public Editor putInt(String key, int value) {
            pending.put(key, value);
            return this;
        }
        public Editor putBoolean(String key, boolean value) {
            pending.put(key, value);
            return this;
        }
        public void apply() { values.putAll(pending); }
    }
}
