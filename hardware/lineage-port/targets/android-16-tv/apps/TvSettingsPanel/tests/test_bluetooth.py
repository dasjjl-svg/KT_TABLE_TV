"""Exercise the inline preference and Bluetooth broadcasts without a TV or radio."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


HERE = Path(__file__).resolve().parent
PANEL = HERE.parent / 'src/com/android/tv/settings/ct1105'
BIN = Path(os.environ['JAVA_HOME']) / 'bin' if os.environ.get('JAVA_HOME') else Path()
STUBS = {
    'android.Manifest': '''
        public class Manifest {
            public static class permission { public static final String BLUETOOTH_PRIVILEGED = "protected"; }
        }''',
    'android.util.AttributeSet': 'public interface AttributeSet {}',
    'android.os.Build': 'public class Build { public static final String MODEL = "CT1105-SB"; }',
    'android.os.Looper': 'public class Looper { public static Looper getMainLooper() { return null; } }',
    'android.os.Handler': '''
        public class Handler {
            public Handler(Looper ignored) {}
            public static Runnable pending;
            public void postDelayed(Runnable r, long delay) { assert pending == null; pending = r; }
            public void removeCallbacks(Runnable r) { if (pending == r) pending = null; }
        }''',
    'android.os.UserManager': '''
        public class UserManager {
            public static final String DISALLOW_BLUETOOTH = "no_bluetooth";
            public static final String DISALLOW_CONFIG_BLUETOOTH = "no_config_bluetooth";
            public String restriction;
            public boolean hasUserRestriction(String key) { return key.equals(restriction); }
        }''',
    'android.provider.Settings': '''
        public class Settings {
            public static class Global {
                public static final String DEVICE_NAME = "name";
                public static String getString(android.content.Context c, String key) { return c.name; }
            }
        }''',
    'android.content.Context': '''
        import android.bluetooth.BluetoothManager;
        import android.os.UserManager;
        public class Context {
            public static final int RECEIVER_EXPORTED = 2;
            public UserManager user = new UserManager();
            public BluetoothManager radio = new BluetoothManager();
            public int requests;
            public String name;
            public BroadcastReceiver receiver;
            public <T> T getSystemService(Class<T> type) {
                if (type == UserManager.class) return type.cast(user);
                requests++;
                return type.cast(radio);
            }
            public Context getResources() { return this; }
            public Context getContentResolver() { return this; }
            public String getPackageName() { return "com.android.tv.settings"; }
            public int getIdentifier(String n, String kind, String pkg) { return 12; }
            public void registerReceiver(BroadcastReceiver r, IntentFilter f, String p, Object h, int flags) {
                assert receiver == null && "protected".equals(p);
                receiver = r;
            }
            public void unregisterReceiver(BroadcastReceiver r) { assert receiver == r; receiver = null; }
            public void send(String action, android.bluetooth.BluetoothDevice d) {
                receiver.onReceive(this, new Intent(action, d));
            }
        }''',
    'android.content.BroadcastReceiver': '''
        public abstract class BroadcastReceiver { public abstract void onReceive(Context c, Intent i); }''',
    'android.content.IntentFilter': '''
        public class IntentFilter { public IntentFilter(String s) {} public void addAction(String s) {} }''',
    'android.content.Intent': '''
        public class Intent {
            String action;
            Object device;
            Intent(String action, Object d) { this.action = action; device = d; }
            public String getAction() { return action; }
            public <T> T getParcelableExtra(String key, Class<T> type) { return type.cast(device); }
            public String getStringExtra(String key) { return null; }
        }''',
    'android.bluetooth.BluetoothManager': '''
        public class BluetoothManager {
            public BluetoothAdapter adapter = new BluetoothAdapter();
            public BluetoothAdapter getAdapter() { return adapter; }
        }''',
    'android.bluetooth.BluetoothAdapter': '''
        public class BluetoothAdapter {
            public static final String ACTION_STATE_CHANGED="state", ACTION_LOCAL_NAME_CHANGED="local",
                ACTION_DISCOVERY_FINISHED="end";
            public static final int STATE_ON=12, STATE_OFF=10;
            public int state=STATE_ON, enabled, scans, cancels;
            public boolean scanning, denied;
            public String name;
            public java.util.Set<BluetoothDevice> devices=new java.util.HashSet<>();
            public String getName() { return name; }
            public int getState() { return state; }
            public boolean isEnabled() { return state==STATE_ON; }
            public boolean enable() { enabled++; return true; }
            public boolean isDiscovering() { return scanning; }
            public boolean startDiscovery() {
                if (denied) throw new SecurityException();
                scans++;
                return scanning=true;
            }
            public void cancelDiscovery() { cancels++; scanning=false; }
            public java.util.Set<BluetoothDevice> getBondedDevices() { return devices; }
        }''',
    'android.bluetooth.BluetoothDevice': '''
        public class BluetoothDevice {
            public static final String ACTION_FOUND="found", ACTION_BOND_STATE_CHANGED="bond",
                ACTION_ALIAS_CHANGED="alias", ACTION_NAME_CHANGED="name", ACTION_ACL_CONNECTED="connect",
                ACTION_ACL_DISCONNECTED="disconnect", EXTRA_DEVICE="dev", EXTRA_NAME="name";
            public static final int BOND_NONE=10, BOND_BONDING=11, BOND_BONDED=12;
            public String name;
            public boolean connected;
            public int state=BOND_NONE, attempts;
            public String getAddress() { return "02:00:00:00:AB:CD"; }
            public String getAlias() { return null; }
            public String getName() { return name; }
            public int getBondState() { return state; }
            public boolean createBond() { attempts++; return true; }
        }''',
    'android.view.View': '''
        public class View {
            public boolean focused=true;
            public ViewTreeObserver tree=new ViewTreeObserver();
            public ViewTreeObserver getViewTreeObserver() { return tree; }
            public boolean hasFocus() { return focused; }
        }''',
    'android.view.ViewTreeObserver': '''
        public class ViewTreeObserver {
            public interface OnGlobalFocusChangeListener { void changed(View a, View b); }
            public interface OnWindowFocusChangeListener { void changed(boolean active); }
            public OnGlobalFocusChangeListener focus;
            public OnWindowFocusChangeListener window;
            public boolean isAlive() { return true; }
            public void addOnGlobalFocusChangeListener(OnGlobalFocusChangeListener l) { focus=l; }
            public void addOnWindowFocusChangeListener(OnWindowFocusChangeListener l) { window=l; }
            public void removeOnGlobalFocusChangeListener(OnGlobalFocusChangeListener l) { focus=null; }
            public void removeOnWindowFocusChangeListener(OnWindowFocusChangeListener l) { window=null; }
        }''',
    'androidx.fragment.app.Fragment': '''
        public class Fragment {
            public android.view.View view=new android.view.View();
            public android.view.View getView() { return view; }
        }''',
    'androidx.preference.Preference': '''
        import android.content.Context;
        public class Preference {
            public interface Listener { boolean clicked(Preference p); }
            Context context;
            public androidx.fragment.app.Fragment host=new androidx.fragment.app.Fragment();
            public String title, summary, fragment, key;
            public boolean selectable=true, visible=true;
            public int order;
            Listener listener;
            public Preference(Context c, android.util.AttributeSet a) { context=c; }
            public Context getContext() { return context; }
            public Preference getPreferenceManager() { return this; }
            public Object getOnPreferenceTreeClickListener() { return host; }
            public void setOnPreferenceClickListener(Listener l) { listener=l; }
            public void click() { assert selectable && listener.clicked(this); }
            public void setTitle(String s) { title=s; }
            public void setSummary(String s) { summary=s; }
            public void setKey(String s) { key=s; }
            public void setIcon(int i) {}
            public void setFragment(String s) { fragment=s; }
            public Object getExtras() { return this; }
            public void setPersistent(boolean b) { assert !b; }
            public void setVisible(boolean b) { visible=b; }
            public void setSelectable(boolean b) { selectable=b; }
            public void setOrder(int n) { order=n; }
            public void onDetached() {}
        }''',
    'androidx.preference.PreferenceGroup': '''
        public class PreferenceGroup extends Preference {
            public java.util.List<Preference> rows=new java.util.ArrayList<>();
            public PreferenceGroup(android.content.Context c, android.util.AttributeSet a, int style) { super(c,a); }
            public void addPreference(Preference p) {
                rows.add(p);
                rows.sort(java.util.Comparator.comparingInt(r -> r.order));
            }
            public void removePreference(Preference p) { assert rows.remove(p); }
            public void removeAll() { rows.clear(); }
        }''',
    'com.android.tv.settings.accessories.AccessoryUtils': '''
        public class AccessoryUtils {
            public static boolean isConnected(android.bluetooth.BluetoothDevice d) { return d.connected; }
            public static void getLocalBluetoothManager(android.content.Context c) {}
        }''',
    'com.android.tv.settings.accessories.BluetoothAccessoryFragment': '''
        public class BluetoothAccessoryFragment {
            public static void prepareArgs(Object extras, String address, String name, int icon) {
                assert address.endsWith("AB:CD") && name.equals("헤드폰") && icon!=0;
            }
        }''',
}


class BluetoothTest(unittest.TestCase):
    def test_inline_bluetooth(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name, body in STUBS.items():
                package, cls = name.rsplit('.', 1)
                (root / (cls + '.java')).write_text(f'package {package};\n{body}', encoding='utf-8')
            subprocess.run([BIN / 'javac', '--release', '11', '-encoding', 'UTF-8', '-d', root,
                            *root.glob('*.java'), HERE.parent / 'stubs/androidx/preference/PreferenceCategory.java',
                            PANEL / 'InlineBluetoothPreference.java', HERE / 'InlineBluetoothTest.java'], check=True)
            subprocess.run([BIN / 'java', '-ea', '-cp', root, 'InlineBluetoothTest'], check=True)


if __name__ == '__main__':
    unittest.main()
