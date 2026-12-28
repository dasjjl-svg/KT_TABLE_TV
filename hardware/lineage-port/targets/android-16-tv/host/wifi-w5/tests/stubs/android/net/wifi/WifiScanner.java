package android.net.wifi;

public class WifiScanner {
    public static class ScanSettings {
        public ChannelSpec[] channels;
    }

    public static class ChannelSpec {
        public int frequency;

        public ChannelSpec(int mhz) { frequency = mhz; }
    }
}
