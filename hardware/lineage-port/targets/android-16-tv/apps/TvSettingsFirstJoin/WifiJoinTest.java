package com.android.tv.settings.connectivity.setup;

import android.net.Network;
import android.net.wifi.WifiConfiguration;
import android.net.wifi.SecurityParams;
import com.android.tv.settings.connectivity.security.WifiSecurityHelper;
import android.net.wifi.WifiManager;
import androidx.fragment.app.Fragment;
import androidx.fragment.app.FragmentActivity;
import androidx.lifecycle.ViewModelProviders;
import com.android.tv.settings.connectivity.ConnectivityListener;
import com.android.tv.settings.connectivity.setup.ConnectState.ConnectToWifiFragment;
import com.android.tv.settings.connectivity.setup.UserChoiceInfo.ConnectionFailedStatus;
import com.android.tv.settings.connectivity.util.State;
import com.android.tv.settings.connectivity.util.StateMachine;
import com.android.tv.settings.library.network.AccessPoint;
import com.android.wifitrackerlib.WifiEntry;
import java.util.ArrayList;
import java.util.List;

public class WifiJoinTest extends FragmentActivity implements State.FragmentChangeListener {
    private final UserChoiceInfo choice = new UserChoiceInfo();
    private final StateMachine machine = new StateMachine();
    private final List<Integer> outcomes = new ArrayList<>();
    private final WifiEntry entry = new WifiEntry() {};
    private final WifiConfiguration config = new WifiConfiguration();
    private ConnectToWifiFragment f;
    private static int passed;

    private WifiJoinTest(boolean saved) {
        Fragment.activity = this;
        WifiSecurityHelper.requested = 2;
        machine.current = new ConnectState(this);
        machine.listener = (fragment, result) -> outcomes.add(result);
        ViewModelProviders.provider.models.put(UserChoiceInfo.class, choice);
        ViewModelProviders.provider.models.put(StateMachine.class, machine);
        choice.selected = entry;
        config.networkId = 7;
        if (saved) {
            entry.config = config;
            manager.configs.add(config);
        }
        AccessPoint ap = new AccessPoint();
        ap.entry = entry;
        ConnectivityListener.aps.clear();
        ConnectivityListener.aps.add(ap);
        machine.current.processForward();
        f.onCreate(null);
        f.onCreateView(null, null, null);
    }

    public void onFragmentChange(Fragment fragment, boolean moving) {
        f = (ConnectToWifiFragment) fragment;
    }

    private static WifiJoinTest saved() {
        WifiJoinTest t = new WifiJoinTest(true);
        t.f.onResume();
        check(t.entry.connects == 1);
        return t;
    }

    private void event(int status) {
        entry.result.onConnectResult(status);
        waitFor(0);
    }

    private void link(int id, boolean provisioned) {
        manager.network = new Network();
        manager.wifi.id = id;
        cm.info.connected = provisioned;
    }

    private void waitFor(long ms) { f.mHandler.advance(ms); }
    private void pending() { check(outcomes.isEmpty()); }
    private static void check(boolean b) { if (!b) throw new AssertionError(); }

    private void complete(ConnectionFailedStatus failure) {
        waitFor(61000);
        check(outcomes.equals(List.of(failure == null ? 14 : 15)));
        check(choice.failure == failure);
        check(f.mHandler.queued() == 0);
        passed++;
    }

    // Security fallback is deliberately limited to a fresh save before Tracker has an ID.
    private static WifiJoinTest transition(int requested, int actual) {
        WifiJoinTest test = new WifiJoinTest(false);
        WifiSecurityHelper.requested = requested;
        test.entry.security = requested;
        test.f.onResume();
        test.manager.configs.add(test.config);
        test.manager.saved.onSuccess();
        test.waitFor(0);
        test.link(7, true);
        test.manager.wifi.security = actual;
        test.config.modes.put(2, new SecurityParams(true, false));
        test.config.modes.put(4, new SecurityParams(true, true));
        return test;
    }

    private static void transitionTests() {
        for (int requested : new int[]{2, 4}) {
            int negotiated = requested == 2 ? 4 : 2;

            for (boolean upgraded : new boolean[]{true, false}) {
                WifiJoinTest t = transition(requested, negotiated);
                t.config.modes.put(4, new SecurityParams(true, upgraded));
                t.f.onWifiListChanged();
                check(t.outcomes.equals(List.of(14)));
                t.complete(null);
            }
            for (int rejected=0; rejected<9; rejected++) {
                WifiJoinTest t = transition(requested, negotiated);
                switch (rejected) {
                    case 0: t.config.modes.remove(2); break;
                    case 1: t.config.modes.remove(4); break;
                    case 2: t.config.modes.put(2, new SecurityParams(false, false)); break;
                    case 3: t.config.modes.put(4, new SecurityParams(false, true)); break;
                    case 4: t.config.SSID = "unrelated"; break;
                    case 5: t.manager.configs.clear(); break;
                    case 6: t.manager.wifi.id = 8; break;
                    case 7:
                        WifiConfiguration other = new WifiConfiguration();
                        other.networkId = 8;
                        other.modes.put(4, t.config.modes.remove(4));
                        t.manager.configs.add(other);
                        break;
                    case 8: t.cm.info.connected = false; break;
                }
                t.f.onWifiListChanged();
                t.pending();
                t.complete(ConnectionFailedStatus.TIMEOUT);
            }

            // No PSK/SAE alias for open, OWE, WEP, EAP, unknown or WAPI networks.
            for (int unrelated : new int[]{0, 6, 1, 3, -1, 7}) {
                WifiJoinTest t = transition(requested, unrelated);
                t.f.onWifiListChanged();
                t.complete(ConnectionFailedStatus.TIMEOUT);
                if (unrelated >= 0) {
                    t = transition(unrelated, requested);
                    t.f.onWifiListChanged();
                    t.complete(ConnectionFailedStatus.TIMEOUT);
                }
            }

            // API 36 can export legacy entries split by security type. Combine
            // only enabled modes that refer to exactly the same ID and SSID.
            for (int split=0; split<6; split++) {
                WifiJoinTest t = transition(requested, negotiated);
                WifiConfiguration sae = new WifiConfiguration();
                sae.networkId = 7;
                sae.modes.put(4, t.config.modes.remove(4));
                switch (split) {
                    case 2: sae.SSID = "different"; break;
                    case 3: sae.networkId = 8; break;
                    case 4: sae.modes.put(4, new SecurityParams(false, true)); break;
                    case 5: t.config.modes.put(2, new SecurityParams(false, false)); break;
                }
                t.manager.configs.add(split == 1 ? 0 : 1, sae);
                t.f.onWifiListChanged();
                t.complete(split < 2 ? null : ConnectionFailedStatus.TIMEOUT);
            }

            WifiJoinTest refresh = transition(requested, negotiated);
            refresh.config.modes.remove(4);
            refresh.f.onWifiListChanged();
            refresh.pending();
            refresh.config.modes.put(4, new SecurityParams(true, true));
            refresh.waitFor(1000);
            check(refresh.outcomes.equals(List.of(14)));
            refresh.complete(null);
        }
        // Once Tracker has pinned a valid ID, the v2 path needs no activity,
        // security metadata, or saved list to confirm that provisioned network.
        WifiJoinTest known = saved();
        known.link(7, true);
        known.manager.wifi.security = -1;
        known.manager.configs = null;
        Fragment.activity = null;
        WifiSecurityHelper.requested = -1;
        known.event(0);
        check(known.outcomes.equals(List.of(14)));
        known.complete(null);
    }

    public static void main(String[] args) {
        WifiJoinTest t = new WifiJoinTest(false);
        t.f.onResume();
        check(t.manager.saves == 1);
        t.manager.saved.onSuccess();
        t.waitFor(2000);
        t.pending();
        check(t.entry.connects == 0);
        t.entry.config = t.config;
        t.f.onWifiListChanged();
        check(t.entry.connects == 1);
        t.event(2);
        t.waitFor(7000);
        t.pending();
        t.link(7, true);
        t.waitFor(1000);
        t.f.onDestroy();
        check(t.entry.disconnects == 0);
        t.complete(null);

        t = saved();
        t.event(2);
        t.link(8, true);
        t.waitFor(14999);
        t.pending();
        t.event(2);
        t.waitFor(1);
        t.event(0);
        t.complete(ConnectionFailedStatus.UNKNOWN);

        t = saved();
        t.event(2);
        t.link(7, false);
        t.waitFor(14000);
        t.pending();
        t.cm.info.connected = true;
        t.waitFor(1000);
        t.complete(null);

        t = saved();
        t.entry.config = null;
        t.manager.configs.clear();
        t.event(2);
        t.waitFor(2000);
        t.pending();
        t.link(7, true);
        t.complete(null);

        t = saved();
        t.entry.config = null;
        t.manager.configs.clear();
        t.event(2);
        t.complete(ConnectionFailedStatus.UNKNOWN);

        for (int reason : new int[]{2, 5, 8, 1}) {
            t = saved();
            t.config.status.reason = reason;
            t.config.status.state = 1;
            t.event(2);
            check(t.outcomes.size() == 1);
            t.complete(reason == 1 ? ConnectionFailedStatus.REJECTED : ConnectionFailedStatus.AUTHENTICATION);
        }

        t = saved();
        t.config.status.reason = 8;
        t.config.status.state = 0;
        t.event(2);
        t.pending();
        t.entry.state = 2;
        t.link(7, true);
        t.f.onWifiListChanged();
        t.complete(null);

        t = saved();
        t.config.status.reason = 3;
        t.config.status.state = 1;
        t.event(2);
        t.pending();
        t.waitFor(15000);
        t.event(2);
        t.complete(ConnectionFailedStatus.UNKNOWN);

        t = saved();
        t.event(2);
        t.link(7, true);
        t.event(0);
        t.event(2);
        t.event(0);
        t.complete(null);

        t = saved();
        t.f.onPause();
        t.link(7, true);
        t.event(0);
        t.pending();
        t.f.onResume();
        t.complete(null);

        t = saved();
        t.waitFor(55000);
        t.f.onPause();
        t.waitFor(4500);
        t.f.onResume();
        t.event(2);
        t.waitFor(499);
        t.pending();
        t.waitFor(1);
        check(t.outcomes.size() == 1);
        t.complete(ConnectionFailedStatus.TIMEOUT);

        t = saved();
        t.entry.state = 1;
        t.f.onPause();
        t.f.onDestroy();
        t.event(0);
        t.waitFor(61000);
        t.pending();
        check(!t.entry.canDisconnect() && t.entry.disconnects == 0 && t.f.mHandler.queued() == 0);
        passed++;

        t = saved();
        t.machine.current = new ConnectState(t);
        t.event(2);
        t.event(0);
        t.waitFor(61000);
        t.pending();
        check(t.f.mHandler.queued() == 0);
        passed++;

        t = new WifiJoinTest(false);
        t.f.onResume();
        t.manager.saved.onFailure(1);
        t.manager.saved.onSuccess();
        t.waitFor(0);
        check(t.entry.connects == 0 && t.outcomes.size() == 1);
        t.complete(ConnectionFailedStatus.UNKNOWN);

        t = new WifiJoinTest(false);
        t.f.onResume();
        t.manager.saved.onSuccess();
        t.waitFor(59999);
        t.pending();
        t.waitFor(1);
        check(t.entry.connects == 0 && t.outcomes.size() == 1);
        t.complete(ConnectionFailedStatus.TIMEOUT);

        t = new WifiJoinTest(true);
        t.entry.state = 2;
        t.link(7, true);
        t.f.onResume();
        check(t.entry.connects == 0 && t.choice.already);
        t.complete(null);

        t = new WifiJoinTest(true);
        t.choice.easy = 7;
        t.f.onResume();
        t.link(7, true);
        t.event(0);
        t.complete(null);

        t = saved();
        t.link(7, true);
        t.waitFor(1000);
        check(t.outcomes.size() == 1);
        t.complete(null);

        t = saved();
        t.entry.config = new WifiConfiguration();
        t.entry.config.networkId = 8;
        t.entry.state = 2;
        t.link(8, true);
        t.event(0);
        t.complete(ConnectionFailedStatus.TIMEOUT);

        // A success callback delivered while paused is stale if the link was lost.
        t = saved();
        t.f.onPause();
        t.link(7, true);
        t.entry.state = 2;
        t.event(0);
        t.manager.network = null;
        t.f.onResume();
        t.waitFor(2000);
        t.pending();
        t.complete(ConnectionFailedStatus.TIMEOUT);

        t = saved();
        t.f.onPause();
        t.link(7, true);
        t.entry.state = 2;
        t.event(0);
        t.link(8, true);
        t.f.onResume();
        t.pending();
        t.complete(ConnectionFailedStatus.TIMEOUT);

        t = saved();
        t.entry.state = 2;
        t.link(7, false);
        t.event(0);
        t.waitFor(2000);
        t.pending();
        t.cm.info.connected = true;
        t.waitFor(1000);
        t.complete(null);

        t = saved();
        t.entry.state = 2;
        t.link(7, true);
        t.manager.changingNetwork = true;
        t.event(0);
        t.pending();
        t.complete(ConnectionFailedStatus.TIMEOUT);

        // The newly saved profile is already online. The scan still has no config.
        t = new WifiJoinTest(false);
        t.f.onResume();
        t.manager.configs.add(t.config);
        t.link(7, true);
        t.manager.saved.onSuccess();
        t.waitFor(0);
        check(t.entry.connects == 0 && t.outcomes.equals(List.of(14)));
        t.complete(null);

        t = new WifiJoinTest(false);
        t.f.onResume();
        ConnectivityListener.aps.clear();
        t.manager.configs.add(t.config);
        t.manager.saved.onSuccess();
        t.waitFor(5000);
        t.pending();
        t.link(7, true);
        t.waitFor(1000);
        check(t.entry.connects == 0 && t.outcomes.equals(List.of(14)));
        t.complete(null);

        // Never use an unrelated, partially provisioned, or unidentifiable connection.
        for (int mismatch = 0; mismatch < 10; mismatch++) {
            t = new WifiJoinTest(false);
            t.f.onResume();
            ConnectivityListener.aps.clear();
            t.manager.configs.add(t.config);
            t.link(7, true);
            switch (mismatch) {
                case 0: t.config.SSID = "not-selected"; break;
                case 1: t.manager.wifi.security = 3; break;
                case 2: t.manager.wifi.id = 8; break;
                case 3: t.manager.wifi.id = -1; break;
                case 4: t.f.mWifiConfiguration.networkId = 8; break;
                case 5: t.cm.info.connected = false; break;
                case 6: t.manager.changingNetwork = true; break;
                case 7: t.manager.configs = null; break;
                case 8: t.manager.wifi.security = -1; break;
                case 9:
                    t.entry.config = new WifiConfiguration();
                    t.entry.config.networkId = 8;
                    break;
            }
            t.manager.saved.onSuccess();
            t.waitFor(0);
            t.pending();
            t.complete(ConnectionFailedStatus.TIMEOUT);
        }

        // Closing a stale tracker while a different network is active cannot disconnect it.
        t = saved();
        t.entry.state = 2;
        t.link(8, true);
        t.f.onPause();
        t.f.onDestroy();
        t.event(0);
        t.pending();
        check(t.entry.canDisconnect() && t.entry.disconnects == 0);
        passed++;

        // A scan may temporarily list the saved and unsaved versions of one network.
        for (int order = 0; order < 2; order++) {
            t = new WifiJoinTest(false);
            t.f.onResume();
            AccessPoint duplicate = new AccessPoint();
            duplicate.entry = new WifiEntry() {};
            duplicate.entry.config = t.config;
            t.manager.configs.add(t.config);
            ConnectivityListener.aps.add(order, duplicate);
            t.manager.saved.onSuccess();
            t.waitFor(0);
            check(duplicate.entry.connects == 1 && t.entry.connects == 0);
            t.link(7, true);
            t.complete(null);
        }

        t = new WifiJoinTest(true);
        AccessPoint other = new AccessPoint();
        other.entry = new WifiEntry() {};
        other.entry.config = new WifiConfiguration();
        other.entry.config.networkId = 8;
        ConnectivityListener.aps.add(0, other);
        t.f.onResume();
        check(t.entry.connects == 1 && other.entry.connects == 0);
        t.link(7, true);
        t.complete(null);

        t = new WifiJoinTest(true);
        t.choice.easy = 7;
        t.f.onResume();
        check(ConnectivityListener.aps.get(0).reads == 1);
        t.link(7, true);
        t.complete(null);

        transitionTests();
        System.out.println("PASS " + passed + " simulated Wi-Fi connection transitions");
    }
}
