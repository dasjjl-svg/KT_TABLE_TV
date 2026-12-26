"""Narrow host doubles for the pinned LineageOS 23.2 classes. Never include them in the APK."""
import pathlib

C = 'com.android.tv.settings.connectivity'
P = C + '.setup'
X = 'androidx.fragment.app'
U = 'androidx.lifecycle'
S = 'com.android.wifitrackerlib.WifiEntry'
A = 'com.android.tv.settings.library.network.AccessPoint'

def write(root):
    def add(name, body):
        pkg, cls = name.rsplit('.', 1)
        f = pathlib.Path(root, *pkg.split('.'), cls + '.java')
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text('package ' + pkg + ';\n' + body.strip() + '\n')

    for name in ['android.annotation.Nullable', 'androidx.annotation.VisibleForTesting']:
        add(name, 'public @interface ' + name.split('.')[-1] + ' {}')
    for name in ['android.os.Bundle', 'android.view.LayoutInflater', 'android.view.ViewGroup',
                 'android.net.Network', 'androidx.lifecycle.Lifecycle', 'androidx.lifecycle.ViewModel']:
        add(name, 'public class ' + name.split('.')[-1] + ' {}')
    add('android.text.TextUtils', '''public class TextUtils {
        public static boolean isEmpty(CharSequence text) { return text == null || text.length() == 0; }
    }''')
    add('android.util.Log', 'public class Log { public static int d(String t, String s) { return 0; }}')
    add('android.view.View', '''public class View {
        public View findViewById(int id) { return new android.widget.TextView(); }
    }''')
    add('android.widget.TextView', '''public class TextView extends android.view.View {
        public void setText(CharSequence text) {}
    }''')
    add('android.os.Looper', 'public class Looper { public static Looper getMainLooper() { return null; }}')
    add('android.os.SystemClock', '''public class SystemClock {
        static long now; public static long elapsedRealtime() { return now; }
    }''')
    add('android.os.Handler', '''import java.util.*;
    public class Handler {
        private final Map<Runnable, Long> queue = new LinkedHashMap<>();
        public Handler(Looper l) {}
        public boolean post(Runnable r) { return postDelayed(r, 0); }
        public boolean postDelayed(Runnable r, long ms) { queue.put(r, SystemClock.now + ms); return true; }
        public void removeCallbacks(Runnable r) { queue.remove(r); }
        public void removeCallbacksAndMessages(Object t) { queue.clear(); }
        public int queued() { return queue.size(); }
        public void advance(long ms) {
            long end = SystemClock.now + ms;
            int bound = 1000;
            for (;;) {
                Runnable next = null;
                long due = Long.MAX_VALUE;
                for (Map.Entry<Runnable,Long> e : queue.entrySet()) {
                    if (e.getValue() < due) { next = e.getKey(); due = e.getValue(); }
                }
                if (due > end) break;
                if (--bound == 0) throw new AssertionError("loop");
                SystemClock.now = due;
                queue.remove(next);
                next.run();
            }
            SystemClock.now = end;
        }
    }''')
    add('android.content.Context', '''public class Context {
        public static final String WIFI_SERVICE="wifi", CONNECTIVITY_SERVICE="connectivity";
        public Object getSystemService(String name) { return null; }
        public Context getApplicationContext() { return this; }
        public String getString(int id, Object... args) { return "connecting"; }
    }''')
    add('android.net.NetworkInfo', '''public class NetworkInfo {
        public boolean connected;
        public boolean isConnected() { return connected; }
    }''')
    add('android.net.ConnectivityManager', '''public class ConnectivityManager {
        public NetworkInfo info = new NetworkInfo();
        public NetworkInfo getNetworkInfo(Network n) { return info; }
    }''')
    add('android.net.wifi.WifiInfo', '''public class WifiInfo {
        public int id = -1, security = 2;
        public int getNetworkId() { return id; }
        public int getCurrentSecurityType() { return security; }
    }''')
    add('android.net.wifi.SecurityParams', '''public class SecurityParams {
        public final boolean enabled, autoUpgrade;
        public SecurityParams(boolean enabled, boolean autoUpgrade) {
            this.enabled = enabled;
            this.autoUpgrade = autoUpgrade;
        }
        public boolean isEnabled() { return enabled; }
        public boolean isAddedByAutoUpgrade() { return autoUpgrade; }
    }''')
    add('android.net.wifi.WifiConfiguration', '''public class WifiConfiguration {
        public String SSID = "test";
        public static final int SECURITY_TYPE_PSK=2, SECURITY_TYPE_SAE=4;
        public final java.util.Map<Integer,SecurityParams> modes = new java.util.HashMap<>();
        public SecurityParams getSecurityParams(int type) { return modes.get(type); }
        public int networkId = -1;
        public NetworkSelectionStatus status = new NetworkSelectionStatus();
        public NetworkSelectionStatus getNetworkSelectionStatus() { return status; }
        public static class NetworkSelectionStatus {
            public static final int NETWORK_SELECTION_ENABLED=0, DISABLED_ASSOCIATION_REJECTION=1,
                    DISABLED_AUTHENTICATION_FAILURE=2, DISABLED_DHCP_FAILURE=3,
                    DISABLED_AUTHENTICATION_NO_CREDENTIALS=5, DISABLED_BY_WRONG_PASSWORD=8;
            public int reason, state;
            public int getNetworkSelectionStatus() { return state; }
            public int getNetworkSelectionDisableReason() { return reason; }
        }
    }''')
    add('android.net.wifi.WifiManager', '''import android.net.Network; import java.util.*;
    public class WifiManager {
        public Network network;
        public WifiInfo wifi = new WifiInfo();
        public ActionListener saved;
        public List<WifiConfiguration> configs = new ArrayList<>();
        public int saves;
        public interface ActionListener { void onSuccess(); void onFailure(int status); }
        public boolean changingNetwork;
        public Network getCurrentNetwork() { return changingNetwork ? new Network() : network; }
        public WifiInfo getConnectionInfo() { return wifi; }
        public List<WifiConfiguration> getConfiguredNetworks() { return configs; }
        public void stopEasyConnectSession() {}
        public void save(WifiConfiguration cfg, ActionListener l) { saves++; saved=l; }
    }''')
    add(X + '.FragmentActivity', '''import android.net.*;
    public class FragmentActivity extends android.content.Context {
        public final android.net.wifi.WifiManager manager = new android.net.wifi.WifiManager();
        public final ConnectivityManager cm = new ConnectivityManager();
        public Object getSystemService(String name) { return WIFI_SERVICE.equals(name) ? manager : cm; }
    }''')
    add(X + '.Fragment', '''import android.os.Bundle; import android.view.*;
    public class Fragment {
        public static FragmentActivity activity;
        public FragmentActivity getActivity() { return activity; }
        public android.content.Context getContext() { return activity; }
        public androidx.lifecycle.Lifecycle getLifecycle() { return null; }
        public void onCreate(Bundle b) {}
        public void onResume() {}
        public void onPause() {}
        public void onDestroy() {}
        public void setArguments(Bundle b) {}
        public View onCreateView(LayoutInflater inf, ViewGroup v, Bundle b) { return new View(); }
    }''')
    add(U + '.ViewModelProvider', '''public class ViewModelProvider {
        public final java.util.Map<Class<?>,ViewModel> models = new java.util.HashMap<>();
        public <T extends ViewModel> T get(Class<T> c) { return c.cast(models.get(c)); }
    }''')
    add(U + '.ViewModelProviders', '''public class ViewModelProviders {
        public static final ViewModelProvider provider = new ViewModelProvider();
        public static ViewModelProvider of(androidx.fragment.app.FragmentActivity a) { return provider; }
    }''')
    add('com.android.tv.settings.R', '''public class R {
        public static class id { public static final int status_text = 0x7f0b03c7; }
        public static class string { public static final int wifi_connecting = 0x7f1208be; }
    }''')
    add(C + '.util.State', '''import androidx.fragment.app.Fragment;
    public interface State {
        void processForward(); void processBackward(); Fragment getFragment();
        interface FragmentChangeListener { void onFragmentChange(Fragment f, boolean moving); }
        interface StateCompleteListener { void onComplete(Fragment f, int result); }
    }''')
    add(C + '.util.StateMachine', '''public class StateMachine extends androidx.lifecycle.ViewModel {
        public static final int RESULT_SUCCESS=14, RESULT_FAILURE=15;
        public State current;
        public State.StateCompleteListener listener;
        public State getCurrentState() { return current; }
        public State.StateCompleteListener getListener() { return listener; }
        public void back() {}
    }''')
    add(S, '''import java.util.*; import android.net.wifi.WifiConfiguration;
    public abstract class WifiEntry {
        public static final int CONNECTED_STATE_CONNECTED=2, CONNECTED_STATE_CONNECTING=1;
        public int state, connects, disconnects;
        public WifiConfiguration config;
        public ConnectCallback result;
        public interface ConnectCallback { int CONNECT_STATUS_SUCCESS = 0; void onConnectResult(int status); }
        public interface DisconnectCallback {}
        public WifiConfiguration getWifiConfiguration() { return config; }
        public int getConnectedState() { return state; }
        public int security = 2;
        public List<Integer> getSecurityTypes() { return Collections.singletonList(security); }
        public boolean canDisconnect() { return state == CONNECTED_STATE_CONNECTED; }
        public void connect(ConnectCallback cb) { connects++; result=cb; }
        public void disconnect(DisconnectCallback cb) { disconnects++; }
    }''')
    add(A, '''import com.android.wifitrackerlib.WifiEntry;
    public class AccessPoint {
        public WifiEntry entry;
        public WifiEntry getWifiEntry() { return entry; }
        public String getSsidStr() { return "test"; }
        public static String convertToQuotedString(String s) { return s; }
        public int reads;
        public android.net.wifi.WifiConfiguration getConfig() { reads++; return entry.config; }
    }''')
    add(C + '.ConnectivityListener', '''import java.util.*; import com.android.tv.settings.library.network.AccessPoint;
    public class ConnectivityListener {
        public interface Listener {}
        public interface WifiNetworkListener { void onWifiListChanged(); }
        public static List<AccessPoint> aps = new ArrayList<>();
        public ConnectivityListener(android.content.Context c, Listener l, androidx.lifecycle.Lifecycle o) {}
        public void setWifiListener(WifiNetworkListener l) {}
        public List<AccessPoint> getAvailableNetworks() { return aps; }
    }''')
    add(C + '.security.WifiSecurityHelper', '''import androidx.fragment.app.FragmentActivity;
    public class WifiSecurityHelper {
        public static String getSsid(FragmentActivity a) { return "test"; }
        public static int requested = 2;
        public static Integer getSecurity(FragmentActivity a) { return requested; }
        public static android.net.wifi.WifiConfiguration getConfig(FragmentActivity a) {
            return new android.net.wifi.WifiConfiguration();
        }
    }''')
    add(P + '.UserChoiceInfo', '''import com.android.wifitrackerlib.WifiEntry;
    public class UserChoiceInfo extends androidx.lifecycle.ViewModel {
        public static final int PASSWORD=2;
        public enum ConnectionFailedStatus { AUTHENTICATION, REJECTED, UNKNOWN, TIMEOUT }
        public ConnectionFailedStatus failure;
        public WifiEntry selected;
        public boolean already;
        public int easy=-1;
        public int getEasyConnectNetworkId() { return easy; }
        public WifiEntry getWifiEntry() { return selected; }
        public String getPageSummary(int id) { return null; }
        public void setConnectionFailedStatus(ConnectionFailedStatus s) { failure=s; }
        public boolean isAlreadyConnected() { return already; }
        public void setIsAlreadyConnected(boolean value) { already=value; }
    }''')
    add(P + '.MessageFragment', '''public class MessageFragment extends androidx.fragment.app.Fragment {
        public static void addArguments(android.os.Bundle b, String title, boolean show) {}
    }''')
