package android.os;

import java.util.ArrayDeque;

public class Looper {
    private static final Looper MAIN = new Looper();
    private static Looper current = MAIN;
    final ArrayDeque<Runnable> queue = new ArrayDeque<>();

    final ArrayDeque<Runnable> delayed = new ArrayDeque<>();

    public void runDelayed() {
        queue.addAll(delayed);
        delayed.clear();
        drain();
    }

    public static Looper getMainLooper() { return MAIN; }
    public static Looper myLooper() { return current; }

    public void drain() {
        Looper saved = current;
        current = this;
        try {
            while (!queue.isEmpty()) queue.remove().run();
        } finally {
            current = saved;
        }
    }
}
