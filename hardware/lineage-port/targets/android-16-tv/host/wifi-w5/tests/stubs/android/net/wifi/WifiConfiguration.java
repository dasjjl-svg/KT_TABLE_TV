package android.net.wifi;

public class WifiConfiguration {
    public String SSID;
    public int networkId = -1;
    public boolean trusted = true, allowAutojoin = true;
    public boolean ephemeral, fromWifiNetworkSpecifier, fromWifiNetworkSuggestion, passpoint;
    public NetworkSelectionStatus status = new NetworkSelectionStatus();

    public boolean isPasspoint() { return passpoint; }
    public NetworkSelectionStatus getNetworkSelectionStatus() { return status; }

    public static class NetworkSelectionStatus {
        public boolean connected = true, enabled = true;
        public ScanResult candidate;

        public boolean hasEverConnected() { return connected; }
        public boolean isNetworkEnabled() { return enabled; }
        public ScanResult getCandidate() { return candidate; }
    }
}
