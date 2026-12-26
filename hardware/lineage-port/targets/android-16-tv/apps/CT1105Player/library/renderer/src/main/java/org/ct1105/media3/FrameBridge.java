package org.ct1105.media3;

import android.view.Surface;
import android.view.SurfaceControl;

/** Internal to the Android 16 CT1105 diagnostic APK. One non-secure 1080p60 AV1 session. */
public final class FrameBridge {
    static { System.loadLibrary("ctbridge"); }
    private FrameBridge() {}
    public static native Surface open(SurfaceControl parent,int width,int height,int images,
                                      boolean yuv,boolean timeline);
    static native void mark(long ptsUs,long requestedNs);
    public static native boolean drained(int expected);
    public static native void detach();
    public static native boolean finished();
    public static native String result();
    public static native void destroy();
}
