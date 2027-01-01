"""Exercise the right-hand Bluetooth pane and Bluetooth broadcasts without a TV or radio."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from remote_fakes import REMOTE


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
            public static long timeout;
            static java.util.Map<Runnable,Long> tasks = new java.util.LinkedHashMap<>();
            public void post(Runnable r) { r.run(); }
            public void postDelayed(Runnable r, long delay) {
                assert !tasks.containsKey(r);
                tasks.put(r,delay); pending=r; timeout=delay;
            }
            public static void expire(long ms) {
                Runnable r = tasks.keySet().stream().filter(k -> tasks.get(k)==ms).findFirst()
                        .orElseThrow(() -> new AssertionError("Expected " + ms + ", got " + tasks.values()));
                tasks.remove(r); pending=tasks.isEmpty()?null:tasks.keySet().iterator().next(); r.run();
            }
            public void removeCallbacks(Runnable r) {
                tasks.remove(r); pending=tasks.isEmpty()?null:tasks.keySet().iterator().next();
            }
        }''',
    'android.os.UserManager': '''
        public class UserManager {
            public static final String DISALLOW_BLUETOOTH = "no_bluetooth";
            public static final String DISALLOW_CONFIG_BLUETOOTH = "no_config_bluetooth";
            public String restriction;
            public boolean unlocked=true;
            public boolean isUserUnlocked() { return unlocked; }
            public boolean hasUserRestriction(String key) { return key.equals(restriction); }
        }''',
    'android.provider.Settings': '''
        public class Settings {
            public static final String ACTION_BLUETOOTH_SETTINGS="android.settings.BLUETOOTH_SETTINGS";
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
            public Context getApplicationContext() { return this; }
            public android.os.PowerManager power=new android.os.PowerManager();
            public android.app.KeyguardManager guard=new android.app.KeyguardManager();
            public int launches;
            public void startActivity(Intent i) { assert i.target.getSimpleName().equals("KtPairActivity"); launches++; }
            public <T> T getSystemService(Class<T> type) {
                if (type == UserManager.class) return type.cast(user);
                if (type == android.os.PowerManager.class) return type.cast(power);
                if (type == android.app.KeyguardManager.class) return type.cast(guard);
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
            public static final String EXTRA_KEY_EVENT="key";
            public static final int FLAG_ACTIVITY_NEW_TASK=1, FLAG_ACTIVITY_SINGLE_TOP=2;
            public Class<?> target;
            public String extras;
            public Intent(String action) { this.action=action; }
            public Intent putExtras(String extras) { this.extras=extras; return this; }
            public Intent(Context c,Class<?> cls) { target=cls; }
            public Intent addFlags(int n) { return this; }
            public Intent(String action, Object d) { this.action = action; device = d; }
            public String getAction() { return action; }
            public <T> T getParcelableExtra(String key, Class<T> type) { return type.cast(device); }
            public String getStringExtra(String key) { return null; }
        }''',
    'android.bluetooth.BluetoothManager': '''
        public class BluetoothManager {
            public BluetoothAdapter adapter = new BluetoothAdapter();
            public BluetoothAdapter getAdapter() { return adapter; }
        }''',
    'android.bluetooth.BluetoothProfile': 'public interface BluetoothProfile { int A2DP=2, STATE_CONNECTED=2, STATE_DISCONNECTED=0; }',
    'android.bluetooth.BluetoothA2dp': '''
        public class BluetoothA2dp { public static final String ACTION_CONNECTION_STATE_CHANGED="a2dp"; }''',
    'android.bluetooth.BluetoothAdapter': '''
        public class BluetoothAdapter {
            public static final String ACTION_STATE_CHANGED="state", ACTION_LOCAL_NAME_CHANGED="local",
                ACTION_CONNECTION_STATE_CHANGED="connection", ACTION_DISCOVERY_FINISHED="end";
            public static final int STATE_ON=12, STATE_OFF=10, STATE_TURNING_ON=11;
            public android.bluetooth.le.BluetoothLeScanner le = new android.bluetooth.le.BluetoothLeScanner();
            public android.bluetooth.le.BluetoothLeScanner getBluetoothLeScanner() { return le; }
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
            public boolean connected, busy, denied;
            public int state=BOND_NONE, attempts, connects, profile;
            public static final int TRANSPORT_LE=2;
            public BluetoothGatt gatt;
            public BluetoothGatt connectGatt(android.content.Context c, boolean auto, BluetoothGattCallback cb,int mode) {
                assert !auto && mode==2 && state==BOND_BONDED;
                if (denied) throw new SecurityException();
                return gatt = new BluetoothGatt(this,cb);
            }
            public String getAddress() { return "02:00:00:00:AB:CD"; }
            public String getAlias() { return null; }
            public String getName() { return name; }
            public int getBondState() { return state; }
            public boolean createBond() { attempts++; return true; }
        }''',
    'androidx.preference.PreferenceManager': '''
        public class PreferenceManager {
            public PreferenceManager(android.content.Context c) {}
            public PreferenceScreen createPreferenceScreen(android.content.Context c) {
                return new PreferenceScreen(c);
            }
        }''',
    'androidx.preference.PreferenceScreen': '''
        public class PreferenceScreen extends PreferenceGroup {
            public PreferenceScreen(android.content.Context c) { super(c,null,0); }
        }''',
    'com.android.tv.settings.ct1105.BluetoothPane': '''
        import androidx.preference.PreferenceScreen;
        public class BluetoothPane {
            public static BluetoothPane current;
            public final PreferenceScreen screen;
            private final Runnable leave, close;
            private boolean focused = true;
            public BluetoothPane(PreferenceScreen screen, Runnable leave, Runnable close) {
                this.screen=screen; this.leave=leave; this.close=close;
            }
            public void show() { assert current==null; current=this; }
            public void dismiss() { assert current==this; close.run(); current=null; }
            public boolean hasWindowFocus() { return focused; }
            public void focus(boolean value) { focused=value; if (!value) leave.run(); }
        }''',
    'androidx.preference.Preference': '''
        import android.content.Context;
        public class Preference {
            public interface Listener { boolean clicked(Preference p); }
            Context context;
            public android.content.Intent intent;
            public String title, summary, key;
            public boolean selectable=true, visible=true;
            public int order;
            Listener listener;
            public Preference(Context c, android.util.AttributeSet a) { context=c; }
            public Context getContext() { return context; }
            public void setIntent(android.content.Intent i) { intent=i; }
            public void setOnPreferenceClickListener(Listener l) { listener=l; }
            public void click() { assert selectable && listener.clicked(this); }
            public void setTitle(String s) { title=s; }
            public void setSummary(String s) { summary=s; }
            public void setKey(String s) { key=s; }
            public void setIcon(int i) {}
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
    'com.android.settingslib.bluetooth.CachedBluetoothDevice': '''
        import android.bluetooth.BluetoothDevice;
        public class CachedBluetoothDevice {
            private BluetoothDevice device;
            public CachedBluetoothDevice(BluetoothDevice d) { device=d; }
            public BluetoothDevice getDevice() { return device; }
            public boolean isBusy() { return device.busy; }
            public boolean isConnectedProfile(int p) { return device.profile == p; }
            public void connect() {
                assert !device.busy && device.state == BluetoothDevice.BOND_BONDED;
                if (device.denied) throw new SecurityException();
                device.connects++;
            }
        }''',
    'com.android.settingslib.bluetooth.CachedBluetoothDeviceManager': '''
        import android.bluetooth.BluetoothDevice;
        public class CachedBluetoothDeviceManager {
            public CachedBluetoothDevice cached;
            public CachedBluetoothDevice findDevice(BluetoothDevice d) { return cached; }
            public CachedBluetoothDevice addDevice(BluetoothDevice d) { return cached=new CachedBluetoothDevice(d); }
        }''',
    'com.android.settingslib.bluetooth.LocalBluetoothManager': '''
        public class LocalBluetoothManager {
            public CachedBluetoothDeviceManager cache = new CachedBluetoothDeviceManager();
            public CachedBluetoothDeviceManager getCachedDeviceManager() { return cache; }
        }''',
    'com.android.tv.settings.accessories.AccessoryUtils': '''
        import com.android.settingslib.bluetooth.LocalBluetoothManager;
        public class AccessoryUtils {
            public static LocalBluetoothManager manager = new LocalBluetoothManager();
            public static boolean isConnected(android.bluetooth.BluetoothDevice d) { return d.connected; }
            public static LocalBluetoothManager getLocalBluetoothManager(android.content.Context c) { return manager; }
        }''',
    'com.android.tv.settings.accessories.BluetoothAccessoryActivity': '''
        public class BluetoothAccessoryActivity {
            public static String getArguments(String address, String name, int icon) {
                assert address.endsWith("AB:CD") && !name.isEmpty() && icon!=0;
                return address+" "+name;
            }
        }''',
}


class BluetoothTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.root = Path(cls.temp.name)
        cls.compile_tests(cls.root)

    @staticmethod
    def compile_tests(root):
        for name, body in {**STUBS, **REMOTE}.items():
            package, cls = name.rsplit('.', 1)
            (root / (cls + '.java')).write_text(f'package {package};\n{body}', encoding='utf-8')
        subprocess.run([BIN / 'javac', '--release', '11', '-encoding', 'UTF-8', '-d', root,
                        *root.glob('*.java'), HERE.parent / 'stubs/androidx/preference/PreferenceCategory.java',
                        PANEL / 'InlineBluetoothPreference.java', PANEL / 'RemoteComponentFactory.java',
                        PANEL / 'KtRemote.java', PANEL / 'KtRemoteGatt.java', PANEL / 'KtPairSession.java',
                        HERE / 'InlineBluetoothTest.java', HERE / 'KtRemoteTest.java'], check=True)

    def test_bluetooth_pane(self):
        subprocess.run([BIN / 'java', '-ea', '-cp', self.root, 'InlineBluetoothTest'], check=True)

    def test_remote(self):
        for scenario in ('key', 'pair', 'multiple', 'timeout', 'rebond', 'battery', 'locate', 'panel'):
            with self.subTest(scenario=scenario):
                subprocess.run([BIN / 'java', '-ea', '-cp', self.root,
                                'com.android.tv.settings.ct1105.KtRemoteTest', scenario], check=True)


if __name__ == '__main__':
    unittest.main()
