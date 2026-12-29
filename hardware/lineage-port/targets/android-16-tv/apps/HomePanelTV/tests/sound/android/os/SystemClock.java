package android.os;

public final class SystemClock {
    public static int reads;
    public static long elapsedRealtime() { return ++reads; }
    private SystemClock() {}
}
