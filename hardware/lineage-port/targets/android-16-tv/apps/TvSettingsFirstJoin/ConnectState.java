/*
 * Copyright (C) 2017 The Android Open Source Project
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *      http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */

// Modified for CT1105-SB. Reconcile WifiEntry, saved configuration and actual
// network state within one deadline, and report a single result per fragment.
package com.android.tv.settings.connectivity.setup;

import static android.net.wifi.WifiConfiguration.NetworkSelectionStatus.DISABLED_AUTHENTICATION_FAILURE;
import static android.net.wifi.WifiConfiguration.NetworkSelectionStatus.DISABLED_AUTHENTICATION_NO_CREDENTIALS;
import static android.net.wifi.WifiConfiguration.NetworkSelectionStatus.DISABLED_BY_WRONG_PASSWORD;
import static android.net.wifi.WifiConfiguration.NetworkSelectionStatus.NETWORK_SELECTION_ENABLED;
import static com.android.wifitrackerlib.WifiEntry.ConnectCallback.CONNECT_STATUS_SUCCESS;

import android.annotation.Nullable;
import android.content.Context;
import android.net.ConnectivityManager;
import android.net.wifi.SecurityParams;
import android.net.wifi.WifiConfiguration;
import android.net.wifi.WifiConfiguration.NetworkSelectionStatus;
import android.net.wifi.WifiManager;
import android.os.Bundle;
import android.os.Handler;
import android.net.Network;
import android.net.NetworkInfo;
import android.net.wifi.WifiInfo;
import android.os.SystemClock;
import android.text.TextUtils;
import android.util.Log;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.TextView;

import androidx.annotation.VisibleForTesting;
import androidx.fragment.app.Fragment;
import androidx.fragment.app.FragmentActivity;
import androidx.lifecycle.ViewModelProviders;

import com.android.tv.settings.R;
import com.android.tv.settings.connectivity.ConnectivityListener;
import com.android.tv.settings.connectivity.security.WifiSecurityHelper;
import com.android.tv.settings.connectivity.util.State;
import com.android.tv.settings.connectivity.util.StateMachine;
import com.android.tv.settings.library.network.AccessPoint;
import com.android.wifitrackerlib.WifiEntry;

import java.util.List;

/**
 * State responsible for showing the connect page.
 */
public class ConnectState implements State {
    private final FragmentActivity mActivity;
    private Fragment mFragment;

    public ConnectState(FragmentActivity wifiSetupActivity) {
        this.mActivity = wifiSetupActivity;
    }

    @Override
    public void processForward() {
        FragmentChangeListener listener = (FragmentChangeListener) mActivity;
        mFragment = ConnectToWifiFragment.newInstance("", true);
        if (listener != null) {
            listener.onFragmentChange(mFragment, true);
        }
    }

    @Override
    public void processBackward() {
        StateMachine stateMachine = ViewModelProviders.of(mActivity).get(StateMachine.class);
        stateMachine.back();
    }

    @Override
    public Fragment getFragment() {
        return mFragment;
    }

    /**
     * Connects to the wifi network specified by the given configuration.
     */
    public static class ConnectToWifiFragment extends MessageFragment
            implements ConnectivityListener.WifiNetworkListener {

        // save() and the WifiEntry list refresh are independent. Do not try to connect
        // to the old, unsaved entry. Bound all waits, even across pause/resume.
        private static final long CHECK_MS = 1000;
        private static final long FAILURE_GRACE_MS = 15000;
        @VisibleForTesting
        static final int CONNECTION_TIMEOUT = 60000;
        private static final String TAG = "ConnectToWifiFragment";
        private static final boolean DEBUG = false;
        @VisibleForTesting
        StateMachine mStateMachine;
        @VisibleForTesting
        WifiConfiguration mWifiConfiguration;
        @VisibleForTesting
        WifiManager mWifiManager;
        @VisibleForTesting
        Handler mHandler;
        private ConnectivityListener mConnectivityListener;
        private ConnectivityManager mConnectivityManager;
        private UserChoiceInfo mUserChoiceInfo;
        private boolean mStartedConnect;
        private boolean mConnectSucceeded;
        private boolean mStartedSave;
        private boolean mSaveComplete;
        private boolean mActive;
        private boolean mFinished;
        private boolean mDestroyed;
        private boolean mSaveFailed;
        private long mDeadline;
        private long mFailureDeadline = Long.MAX_VALUE;
        private WifiEntry mTarget;
        private int mTargetId = -1;
        private final Runnable mCheck = this::checkResult;

        /**
         * Obtain a new instance of ConnectToWifiFragment.
         *
         * @param title                 title of fragment.
         * @param showProgressIndicator whether show progress indicator.
         * @return new instance.
         */
        public static ConnectToWifiFragment newInstance(String title,
                                                        boolean showProgressIndicator) {
            ConnectToWifiFragment fragment = new ConnectToWifiFragment();
            Bundle args = new Bundle();
            addArguments(args, title, showProgressIndicator);
            fragment.setArguments(args);
            return fragment;
        }

        @Override
        public void onCreate(Bundle icicle) {
            super.onCreate(icicle);
            mUserChoiceInfo = ViewModelProviders.of(getActivity()).get(UserChoiceInfo.class);
            mConnectivityListener = new ConnectivityListener(getActivity(), null,
                    getLifecycle());
            mConnectivityManager = (ConnectivityManager) getActivity().getSystemService(
                    Context.CONNECTIVITY_SERVICE);

            mUserChoiceInfo = ViewModelProviders.of(getActivity()).get(UserChoiceInfo.class);
            mWifiConfiguration = WifiSecurityHelper.getConfig(getActivity());

            mStateMachine = ViewModelProviders
                    .of(getActivity()).get(StateMachine.class);

            mWifiManager = ((WifiManager) getActivity().getApplicationContext()
                    .getSystemService(Context.WIFI_SERVICE));
            mHandler = new Handler(android.os.Looper.getMainLooper());
            mConnectivityListener.setWifiListener(this);
        }

        @Override
        public View onCreateView(LayoutInflater inflater, ViewGroup container, Bundle icicle) {
            View view = super.onCreateView(inflater, container, icicle);
            ((TextView) view.findViewById(R.id.status_text)).setText(
                    getContext().getString(R.string.wifi_connecting,
                            WifiSecurityHelper.getSsid(getActivity())));
            if (!mStartedSave && !mStartedConnect) {
                mSaveComplete = !needsSave();
            }
            return view;
        }

        @Override
        public void onResume() {
            super.onResume();
            if (mDeadline == 0) {
                mDeadline = SystemClock.elapsedRealtime() + CONNECTION_TIMEOUT;
            }
            mActive = true;
            checkResult();
        }

        @Override
        public void onPause() {
            super.onPause();
            mActive = false;
            mHandler.removeCallbacks(mCheck);
        }

        @VisibleForTesting
        void proceedDependOnNetworkState() {
            if (!mActive || mFinished || mDestroyed || mStartedConnect) {
                return;
            }

            int easyConnectNetworkId = mUserChoiceInfo.getEasyConnectNetworkId();
            if (easyConnectNetworkId != -1) {
                if (DEBUG) Log.d(TAG, "Starting to connect via EasyConnect");
                WifiEntry wifiEntry = getEntryForNetworkId(easyConnectNetworkId);
                if (wifiEntry != null) {
                    startConnect(wifiEntry);
                }
            } else if (!mSaveComplete) {
                startSave();
            } else {
                WifiEntry wifiEntry = getEntryForConfiguration();
                if (wifiEntry != null && (!mStartedSave || idOf(wifiEntry) >= 0)) {
                    startConnect(wifiEntry);
                }
            }
        }

        @Override
        public void onDestroy() {
            mDestroyed = true;
            mActive = false;
            mHandler.removeCallbacksAndMessages(null);
            // The framework owns the connection. A saved request cannot be cancelled
            // per attempt via WifiEntry.disconnect(). Teardown only stops observation.

            if (mUserChoiceInfo.getEasyConnectNetworkId() != -1 &&
                    (!mConnectSucceeded || mUserChoiceInfo.isAlreadyConnected())) {
                // This needs to be skipped on successful new connection, else phone will show
                // an error.
                mWifiManager.stopEasyConnectSession();
            }

            super.onDestroy();
        }

        @Override
        public void onWifiListChanged() {
            checkResult();
        }

        @Nullable
        private WifiEntry getEntryForNetworkId(int networkId) {
            for (AccessPoint accessPoint : mConnectivityListener.getAvailableNetworks()) {
                WifiConfiguration config = accessPoint.getConfig();
                if (config != null && config.networkId == networkId) {
                    return accessPoint.getWifiEntry();
                }
            }
            return null;
        }

        @Nullable
        private WifiEntry getEntryForConfiguration() {
            if (mWifiConfiguration == null) return null;
            WifiEntry selected = mUserChoiceInfo.getWifiEntry();
            int selectedId = selected == null ? -1 : idOf(selected);
            int expected = mWifiConfiguration.networkId >= 0
                    ? mWifiConfiguration.networkId : selectedId;
            Integer security = WifiSecurityHelper.getSecurity(getActivity());
            WifiEntry unsaved = null;
            for (AccessPoint accessPoint : mConnectivityListener.getAvailableNetworks()) {
                WifiEntry candidate = accessPoint.getWifiEntry();
                if (candidate == null || !AccessPoint.convertToQuotedString(accessPoint.getSsidStr())
                        .equals(mWifiConfiguration.SSID)
                        || !candidate.getSecurityTypes().contains(security)) continue;
                int id = idOf(candidate);
                if (expected >= 0 && expected != id) continue;
                if (id >= 0) return candidate;
                if (unsaved == null) unsaved = candidate;
            }
            return unsaved;
        }

        private static int idOf(WifiEntry entry) {
            WifiConfiguration config = entry.getWifiConfiguration();
            return config == null ? -1 : config.networkId;
        }

        private void startConnect(WifiEntry entry) {
            mTarget = entry;
            int easyId = mUserChoiceInfo.getEasyConnectNetworkId();
            mTargetId = easyId >= 0 ? easyId : idOf(entry);
            mStartedConnect = true;
            if (entry.getConnectedState() == WifiEntry.CONNECTED_STATE_CONNECTED) {
                if (isTargetConnected()) mUserChoiceInfo.setIsAlreadyConnected(true);
                return;
            }
            entry.connect(status -> mHandler.post(() -> {
                if (mFinished || mDestroyed) return;
                // The callback can be queued across pause/resume or outlive its link.
                // Treat success only as a reason to recheck the live network.
                if (status != CONNECT_STATUS_SUCCESS && mFailureDeadline == Long.MAX_VALUE) {
                    mFailureDeadline = SystemClock.elapsedRealtime() + FAILURE_GRACE_MS;
                }
                checkResult();
            }));
        }

        private void startSave() {
            if (mStartedSave) return;
            mStartedSave = true;
            mWifiManager.save(mWifiConfiguration, new WifiManager.ActionListener() {
                @Override
                public void onSuccess() {
                    mHandler.post(() -> {
                        if (mFinished || mDestroyed || mSaveFailed) return;
                        mSaveComplete = true;
                        checkResult();
                    });
                }

                @Override
                public void onFailure(int status) {
                    mHandler.post(() -> {
                        if (mFinished || mDestroyed || mSaveComplete) return;
                        mSaveFailed = true;
                        checkResult();
                    });
                }
            });
        }

        private boolean needsSave() {
            WifiEntry wifiEntry = mUserChoiceInfo.getWifiEntry();
            return wifiEntry == null || wifiEntry.getWifiConfiguration() == null
                    || !TextUtils.isEmpty(mUserChoiceInfo.getPageSummary(UserChoiceInfo.PASSWORD));
        }

        // Android 16 WifiServiceImpl can split one multi-security configuration
        // into separate entries with the same ID. An auto-added mode still has to
        // be present and enabled in WifiManager's current list.
        private static boolean enabled(WifiConfiguration profile, int type) {
            SecurityParams params = profile.getSecurityParams(type);
            return params != null && params.isEnabled();
        }

        private boolean matchesFreshSave(WifiInfo wifi) {
            if (!mStartedSave || !mSaveComplete || mUserChoiceInfo.getEasyConnectNetworkId() != -1
                    || mWifiConfiguration == null || TextUtils.isEmpty(mWifiConfiguration.SSID)) {
                return false;
            }
            int active = wifi.getNetworkId();
            if (active < 0 || (mWifiConfiguration.networkId >= 0
                    && active != mWifiConfiguration.networkId)) return false;
            WifiEntry selected = mUserChoiceInfo.getWifiEntry();
            int selectedId = selected == null ? -1 : idOf(selected);
            if (selectedId >= 0 && selectedId != active) return false;
            Integer requested = WifiSecurityHelper.getSecurity(getActivity());
            int actual = wifi.getCurrentSecurityType();
            if (requested == null || requested < 0 || actual < 0) return false;
            boolean exact = requested == actual;
            if (!exact && !((requested == WifiConfiguration.SECURITY_TYPE_PSK
                            && actual == WifiConfiguration.SECURITY_TYPE_SAE)
                    || (requested == WifiConfiguration.SECURITY_TYPE_SAE
                            && actual == WifiConfiguration.SECURITY_TYPE_PSK))) return false;

            // Save can finish before WifiTracker refreshes. In that case and for
            // transitions require a matching ID and SSID in WifiManager's saved list.
            List<WifiConfiguration> saved = mWifiManager.getConfiguredNetworks();
            if (saved == null) return false;
            boolean psk = false;
            boolean sae = false;
            for (WifiConfiguration config : saved) {
                if (config.networkId != active || !mWifiConfiguration.SSID.equals(config.SSID)) continue;
                if (exact) return true;
                psk |= enabled(config, WifiConfiguration.SECURITY_TYPE_PSK);
                sae |= enabled(config, WifiConfiguration.SECURITY_TYPE_SAE);
                if (psk && sae) return true;
            }
            return false;
        }

        @SuppressWarnings("deprecation")
        private boolean isTargetConnected() {
            if (mConnectivityManager == null) return false;
            int id = mTarget == null ? -1 : idOf(mTarget);
            if (mTargetId >= 0 && id >= 0 && mTargetId != id) return false;
            if (mTargetId < 0) mTargetId = id;
            if (mTargetId < 0 && !(mStartedSave && mSaveComplete)) return false;
            // Require a provisioned Wi-Fi network even on a positive tracker callback.
            // Check the network again to reject a link change during these service calls.
            Network network = mWifiManager.getCurrentNetwork();
            if (network == null) return false;
            WifiInfo wifi = mWifiManager.getConnectionInfo();
            if (wifi == null || wifi.getNetworkId() < 0) return false;
            if (mTargetId >= 0 && wifi.getNetworkId() != mTargetId) return false;
            NetworkInfo info = mConnectivityManager.getNetworkInfo(network);
            if (info == null || !info.isConnected()) return false;
            if (mTargetId < 0 && !matchesFreshSave(wifi)) return false;
            return network.equals(mWifiManager.getCurrentNetwork());
        }

        @Nullable
        private UserChoiceInfo.ConnectionFailedStatus explicitFailure() {
            if (mTargetId < 0) return null;
            List<WifiConfiguration> saved = mWifiManager.getConfiguredNetworks();
            if (saved == null) return null;
            for (WifiConfiguration config : saved) {
                if (config.networkId != mTargetId) continue;
                NetworkSelectionStatus status = config.getNetworkSelectionStatus();
                if (status == null || status.getNetworkSelectionStatus() == NETWORK_SELECTION_ENABLED) {
                    return null; // Historical counters can belong to a previous password.
                }
                switch (status.getNetworkSelectionDisableReason()) {
                    case DISABLED_AUTHENTICATION_FAILURE:
                    case DISABLED_AUTHENTICATION_NO_CREDENTIALS:
                    case DISABLED_BY_WRONG_PASSWORD:
                        return UserChoiceInfo.ConnectionFailedStatus.AUTHENTICATION;
                    case NetworkSelectionStatus.DISABLED_ASSOCIATION_REJECTION:
                        return UserChoiceInfo.ConnectionFailedStatus.REJECTED;
                    default:
                        return null;
                }
            }
            return null;
        }

        private void checkResult() {
            if (!mActive || mDestroyed || mFinished) return;
            mHandler.removeCallbacks(mCheck);
            State current = mStateMachine.getCurrentState();
            if (!(current instanceof ConnectState) || current.getFragment() != this) return;

            long now = SystemClock.elapsedRealtime();
            long deadline = Math.min(mDeadline, mFailureDeadline);
            if (mSaveFailed) {
                finish(UserChoiceInfo.ConnectionFailedStatus.UNKNOWN);
                return;
            }
            // A saved Wi-Fi profile may already have auto-connected while the
            // corresponding scan entry is still missing its configuration.
            if (!mStartedConnect && mStartedSave && mSaveComplete && isTargetConnected()) {
                finish(null);
                return;
            }
            if (now < deadline) proceedDependOnNetworkState();
            if (mStartedConnect && isTargetConnected()) {
                finish(null);
                return;
            }
            if (mFailureDeadline != Long.MAX_VALUE || now >= deadline) {
                UserChoiceInfo.ConnectionFailedStatus reason = explicitFailure();
                if (reason != null) {
                    finish(reason);
                    return;
                }
            }
            if (now >= deadline) {
                finish(mFailureDeadline < mDeadline
                        ? UserChoiceInfo.ConnectionFailedStatus.UNKNOWN
                        : UserChoiceInfo.ConnectionFailedStatus.TIMEOUT);
                return;
            }
            mHandler.postDelayed(mCheck, Math.min(CHECK_MS, deadline - now));
        }

        private void finish(@Nullable UserChoiceInfo.ConnectionFailedStatus reason) {
            mFinished = true;
            mHandler.removeCallbacks(mCheck);
            mConnectSucceeded = reason == null;
            if (reason != null) mUserChoiceInfo.setConnectionFailedStatus(reason);
            mStateMachine.getListener().onComplete(this, mConnectSucceeded
                    ? StateMachine.RESULT_SUCCESS : StateMachine.RESULT_FAILURE);
        }
    }
}
