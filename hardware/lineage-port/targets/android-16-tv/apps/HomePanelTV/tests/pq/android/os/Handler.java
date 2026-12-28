package android.os;

public class Handler {
    private final Looper looper;

    public Handler(Looper looper) { this.looper = looper; }
    public boolean postDelayed(Runnable task, long millis) { return looper.delayed.add(task); }
    public boolean post(Runnable task) { return looper.queue.add(task); }
}
