package android.net.wifi;

public class WifiInfo {
    public int networkId = -1, frequency;
    public String bssid, ssid;

    public int getNetworkId() { return networkId; }
    public String getBSSID() { return bssid; }
    public String getSSID() { return ssid; }
    public int getFrequency() { return frequency; }
}
