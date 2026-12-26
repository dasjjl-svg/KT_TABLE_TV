"""Run the production preference and scale on a JVM without an Android SDK."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


HERE = Path(__file__).resolve().parent
SRC = HERE.parent / 'src/com/android/tv/settings/ct1105'
BIN = Path(os.environ['JAVA_HOME']) / 'bin' if os.environ.get('JAVA_HOME') else Path()

STUBS = {
    'android.util.AttributeSet': 'public interface AttributeSet { String key(); }',
    'android.os.Looper': 'public class Looper { public static Looper getMainLooper() { return null; } }',
    'android.os.Handler': 'public class Handler { public Handler(Looper looper) {} }',
    'android.database.ContentObserver': '''
        public abstract class ContentObserver {
            public ContentObserver(android.os.Handler handler) {}
            public abstract void onChange(boolean selfChange);
        }''',
    'android.content.Context': '''
        import android.database.ContentObserver;
        public class Context {
            public String observed, written;
            public int value, writes;
            public ContentObserver observer;
            public Context getContentResolver() { return this; }
            public void registerContentObserver(String name, boolean descendants, ContentObserver o) {
                observed = name;
                observer = o;
            }
            public void unregisterContentObserver(ContentObserver o) {
                assert observer == o;
                observer = null;
            }
        }''',
    'android.provider.Settings': '''
        import android.content.Context;
        public class Settings {
            public static class Secure {
                public static String getUriFor(String name) { return name; }
                public static int getInt(Context c, String name, int fallback) {
                    assert name.equals(c.observed);
                    return c.value;
                }
                public static boolean putInt(Context c, String name, int value) {
                    c.writes++;
                    c.written = name;
                    c.value = value;
                    return true;
                }
            }
        }''',
    'com.android.tv.settings.widget.SwitchWithSoundPreference': '''
        import android.content.Context;
        public class SwitchWithSoundPreference {
            private final Context context;
            private final String key;
            private String fragment;
            public int fragmentChanges;
            public boolean persistent = true, allowed = true, checked;
            public SwitchWithSoundPreference(Context c, android.util.AttributeSet attrs) {
                context = c;
                key = attrs.key();
            }
            public Context getContext() { return context; }
            public String getKey() { return key; }
            public String getFragment() { return fragment; }
            public void setFragment(String name) { fragment = name; fragmentChanges++; }
            public void setPersistent(boolean value) { persistent = value; }
            public void setChecked(boolean value) { checked = value; }
            public void onAttached() {}
            public void onDetached() {}
            public boolean callChangeListener(Object value) { return allowed; }
        }''',
}


class PanelTest(unittest.TestCase):
    def test_panel(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name, body in STUBS.items():
                package, cls = name.rsplit('.', 1)
                (root / (cls + '.java')).write_text(f'package {package};\n{body}', encoding='utf-8')
            subprocess.run([BIN / 'javac', '--release', '11', '-d', root, *root.glob('*.java'),
                            SRC / 'BrightnessScale.java', SRC / 'PanelSwitchPreference.java',
                            HERE / 'PanelTest.java'], check=True)
            subprocess.run([BIN / 'java', '-ea', '-cp', root,
                            'com.android.tv.settings.ct1105.PanelTest'], check=True)


if __name__ == '__main__':
    unittest.main()
