"""Compile the clock policy with small in-memory substitutes for Android services."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


HERE = Path(__file__).resolve().parent
SRC = HERE.parent / 'src/com/android/tv/settings/ct1105'
BIN = Path(os.environ['JAVA_HOME']) / 'bin' if os.environ.get('JAVA_HOME') else Path()

STUBS = {
    'android.content.BroadcastReceiver': '''
        public abstract class BroadcastReceiver { public abstract void onReceive(Context c, Intent i); }''',
    'android.content.Intent': '''
        public class Intent {
            public static final String ACTION_BOOT_COMPLETED = "android.intent.action.BOOT_COMPLETED";
            public String getAction() { return ACTION_BOOT_COMPLETED; }
        }''',
    'android.content.ComponentName': '''
        public class ComponentName {
            final String id;
            public ComponentName(String p, String name) { id = p + "/" + name; }
            public boolean equals(Object o) { return o instanceof ComponentName && id.equals(((ComponentName)o).id); }
            public static ComponentName unflattenFromString(String s) {
                int i = s.indexOf('/');
                if (i < 0) return null;
                String p = s.substring(0, i), name = s.substring(i + 1);
                return new ComponentName(p, name.startsWith(".") ? p + name : name);
            }
        }''',
    'android.content.pm.PackageManager': '''
        public class PackageManager {
            public static class NameNotFoundException extends Exception {}
            public boolean installed = true, enabled = true;
            public PackageManager getServiceInfo(android.content.ComponentName name, int flags)
                    throws NameNotFoundException {
                if (!installed) throw new NameNotFoundException();
                return this;
            }
        }''',
    'android.content.Context': '''
        import android.content.pm.PackageManager;
        public class Context {
            public final ContentResolver resolver = new ContentResolver();
            public final PackageManager pm = new PackageManager();
            public ContentResolver getContentResolver() { return resolver; }
            public PackageManager getPackageManager() { return pm; }
            public Context getApplicationContext() { return this; }
        }''',
    'android.content.ContentResolver': '''
        import android.database.ContentObserver;
        public class ContentResolver {
            public String component;
            public int enabled = 1, sleep = 1, mask, writes;
            public ContentObserver observer;
            public void registerContentObserver(String key, boolean descendants, ContentObserver o) {
                assert "stay_on_while_plugged_in".equals(key) && observer == null;
                observer = o;
            }
            public void unregisterContentObserver(ContentObserver o) { assert observer == o; observer = null; }
            public void change(int value) {
                mask = value;
                if (observer != null) observer.onChange(false);
            }
        }''',
    'android.database.ContentObserver': '''
        public abstract class ContentObserver {
            public ContentObserver(android.os.Handler h) {}
            public abstract void onChange(boolean self);
        }''',
    'android.os.Looper': 'public class Looper { public static Looper getMainLooper() { return null; } }',
    'android.os.Handler': '''
        public class Handler {
            public static Runnable pending;
            public Handler(Looper l) {}
            public void postDelayed(Runnable r, long delay) { assert delay > 0 && pending == null; pending = r; }
            public void removeCallbacks(Runnable r) { assert pending == r; pending = null; }
        }''',
    'android.provider.Settings': '''
        import android.content.ContentResolver;
        public class Settings {
            public static class Secure {
                public static String getString(ContentResolver r, String k) {
                    assert k.equals("screensaver_components"); return r.component;
                }
                public static int getInt(ContentResolver r, String k, int fallback) {
                    if (k.equals("screensaver_enabled")) return r.enabled;
                    assert k.equals("screensaver_activate_on_sleep"); return r.sleep;
                }
                public static boolean putInt(ContentResolver r, String k, int value) {
                    assert k.equals("screensaver_activate_on_sleep"); r.sleep = value; return true;
                }
            }
            public static class Global {
                public static final String STAY_ON_WHILE_PLUGGED_IN = "stay_on_while_plugged_in";
                public static String getUriFor(String key) { return key; }
                public static int getInt(ContentResolver r, String k, int fallback) {
                    assert k.equals(STAY_ON_WHILE_PLUGGED_IN); return r.mask;
                }
                public static boolean putInt(ContentResolver r, String k, int value) {
                    assert k.equals(STAY_ON_WHILE_PLUGGED_IN); r.writes++; r.change(value); return true;
                }
            }
        }''',
    'androidx.preference.Preference': 'public interface Preference { String getKey(); }',
    'com.android.tv.settings.device.display.daydream.DaydreamFragment': '''
        import android.content.Context;
        public class DaydreamFragment {
            public Context activity;
            public Context getActivity() { return activity; }
            public boolean onPreferenceChange(androidx.preference.Preference p, Object value) {
                if ("activeDream".equals(p.getKey())) {
                    boolean off = "NONE".equals(value);
                    activity.resolver.component = off ? null : (String)value;
                    activity.resolver.enabled = off ? 0 : 1;
                }
                return true;
            }
        }''',
}


class ClockTest(unittest.TestCase):
    def test_boot_and_picker(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name, body in STUBS.items():
                package, cls = name.rsplit('.', 1)
                (root / (cls + '.java')).write_text(f'package {package};\n{body}', encoding='utf-8')
            subprocess.run([BIN / 'javac', '--release', '11', '-d', root, *root.glob('*.java'),
                            SRC / 'PanelBootReceiver.java', SRC / 'PanelDaydreamFragment.java',
                            HERE / 'ClockTest.java'], check=True)
            subprocess.run([BIN / 'java', '-ea', '-cp', root,
                            'com.android.tv.settings.ct1105.ClockTest'], check=True)


if __name__ == '__main__':
    unittest.main()
