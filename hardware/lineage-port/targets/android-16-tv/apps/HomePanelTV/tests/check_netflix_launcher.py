"""Exercise the HomePanelTV launch decisions with host-side Android stubs."""
from pathlib import Path
import subprocess
import tempfile

app = Path(__file__).resolve().parents[1]
source = (app / "modern-src/org/ct1105/homepanel/tv/HomePlatform.java").read_text()
policy = app / "src/org/ct1105/homepanel/tv/GenieCommandPolicy.java"
jdk = Path("/opt/homebrew/opt/openjdk/bin")


def section(start, end):
    pos = source.index(start)
    return source[pos:source.index(end, pos)]


test = """
package org.ct1105.homepanel.tv;
import java.util.Arrays;
class LaunchCheck {
    static final String MOBILE = "com.netflix.mediaclient";
    static final class Rect {
        int left, top, right, bottom;
        Rect(int l, int t, int r, int b) { left=l; top=t; right=r; bottom=b; }
        int width() { return right - left; }
        int height() { return bottom - top; }
    }
    static class Bundle {
        int mode;
        void putInt(String key, int value) { assert key.equals("android.activity.windowingMode"); mode=value; }
    }
    static class ActivityOptions {
        Rect frame;
        void setLaunchBounds(Rect r) { frame = r; }
        Bundle toBundle() { return new Bundle(); }
    }
    static class ActivityInfo {
        boolean enabled = true, exported = true;
        String permission;
        ActivityInfo applicationInfo = this;
    }
    static class Intent {
        ActivityInfo info = new ActivityInfo();
        String pkg = MOBILE;
        ActivityInfo resolveActivityInfo(PackageManager pm, int flags) { return info; }
        Intent getComponent() { return this; }
        String getPackageName() { return pkg; }
    }
    static class PackageManager {
        static final int PERMISSION_GRANTED=0;
        static class NameNotFoundException extends Exception {}
        Intent installed;
        boolean suspended;
        Intent getLaunchIntentForPackage(String name) { assert name.equals(MOBILE); return installed; }
        boolean isPackageSuspended(String name) throws NameNotFoundException { return suspended; }
    }
    PackageManager pm = new PackageManager();
    PackageManager getPackageManager() { return pm; }
    int checkSelfPermission(String permission) { return -1; }
    LaunchCheck getWindowManager() { return this; }
    LaunchCheck getMaximumWindowMetrics() { return this; }
    Rect display = new Rect(0,0,1920,1080);
    Rect getBounds() { return display; }
""" + section("    private static final String WINDOW_MODE", "    final boolean supportsPanelWindow") + \
    section("    final Bundle mediaOptions", "    private boolean windowAnnounced") + \
    section("    final Intent mobileNetflixIntent", "    private static volatile Boolean lastIdleState") + """
    void check() {
        int[] basic = {0,1,2,3,4,5};
        assert Arrays.equals(basic, availableMediaTiles());
        Intent i = pm.installed = new Intent();
        assert Arrays.equals(new int[]{0,1,6,2,3,4,5}, availableMediaTiles());
        assert mobileNetflixIntent() == i;
        pm.suspended = true;
        assert Arrays.equals(basic, availableMediaTiles());
        pm.suspended = false;
        i.info.exported = false;
        assert mobileNetflixIntent() == null;
        i.info.exported = true;
        i.info.enabled = false;
        assert mobileNetflixIntent() == null;
        i.info.enabled = true;
        i.info.permission = "missing";
        assert mobileNetflixIntent() == null;
        i.info.permission = null;
        i.pkg = "com.netflix.ninja";
        assert mobileNetflixIntent() == null;
        int[] b = {472,262,1880,1054};
        for (String pkg : new String[]{MOBILE, "com.coupang.mobile.play", "com.coupang.mobile.play.tv",
                "net.laftel.tvapp.gts", null}) {
            ActivityOptions mini = new ActivityOptions();
            assert mediaOptions(mini,b,pkg).mode == 5;
            assert mini.frame.left == b[0] && mini.frame.top == b[1];
            assert mini.frame.right == b[2] && mini.frame.bottom == b[3];
            assert mini.frame.width()*9 == mini.frame.height()*16;
            for (int w : new int[]{1280,1920,3840}) {
                display = new Rect(0,0,w,w*9/16);
                ActivityOptions full = new ActivityOptions();
                boolean mobile = MOBILE.equals(pkg) || "com.coupang.mobile.play".equals(pkg);
                assert mediaOptions(full,null,pkg).mode == (mobile ? 5 : 1);
                assert full.frame == (mobile ? display : null);
            }
        }
        System.out.println("HomePanelTV mobile launcher and landscape bounds checks passed");
    }
    public static void main(String[] args) { new LaunchCheck().check(); }
}
"""

with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp) / "LaunchCheck.java"
    path.write_text(test, encoding="utf-8")
    subprocess.run([jdk / "javac", "-encoding", "UTF-8", "-d", tmp, path, policy, policy.with_name("QuickSlots.java")], check=True)
    subprocess.run([jdk / "java", "-ea", "-cp", tmp, "org.ct1105.homepanel.tv.LaunchCheck"], check=True)
