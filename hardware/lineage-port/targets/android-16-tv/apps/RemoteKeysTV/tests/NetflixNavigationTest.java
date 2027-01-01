package org.ct1105.remotekeys.tv;

import static org.ct1105.remotekeys.tv.MobileNavigationPolicy.*;

public final class NetflixNavigationTest {
    static long move(int dir, int x, int y) {
        return score(dir, 380, 180, 460, 300, x, y, x + 80, y + 120);
    }

    public static void main(String[] args) {
        assert accepts(NETFLIX, NETFLIX, true, false, false);
        assert accepts(COUPANG, COUPANG, true, false, false);
        assert !accepts(COUPANG, NETFLIX, true, false, false);
        assert !accepts(NETFLIX, COUPANG, true, false, false);
        assert !accepts(COUPANG, COUPANG, false, false, false);
        assert !accepts(COUPANG, COUPANG, true, true, false);
        assert !accepts(COUPANG, COUPANG, true, false, true);
        assert !supported(COUPANG + ".tv");
        for (String pkg : new String[]{null, "com.netflix.ninja", "com.netflix.bolt", NETFLIX + ".clone", "android"}) {
            assert !accepts(pkg, NETFLIX, true, false, false);
            assert !accepts(NETFLIX, pkg, true, false, false);
        }
        assert !accepts(NETFLIX, NETFLIX, false, false, false);
        assert !accepts(NETFLIX, NETFLIX, true, true, false);
        assert !accepts(NETFLIX, NETFLIX, true, false, true);
        assert move(RIGHT, 465, 180) < move(RIGHT, 550, 180);
        assert move(LEFT, 295, 180) < move(LEFT, 200, 180);
        assert move(LEFT, 465, 180) == Long.MAX_VALUE;
        assert move(RIGHT, 465, 315) == Long.MAX_VALUE;
        assert move(RIGHT, 465, 37) == Long.MAX_VALUE;
        assert move(UP, 380, 50) < move(UP, 465, 50);
        assert move(DOWN, 380, 310) < move(DOWN, 200, 310);
        assert move(DOWN, 380, 50) == Long.MAX_VALUE;
        assert move(UP, 380, 180) == Long.MAX_VALUE;
        assert score(RIGHT, 20, 10, 52, 40, 0, 0, 200, 200) == Long.MAX_VALUE;
        assert correctBounds(1, 1920, 1080, 1920, 1080);
        assert correctBounds(5, 400, 900, 1920, 1080);
        assert !correctBounds(5, 1408, 792, 1920, 1080);
        assert !correctBounds(2, 600, 900, 1920, 1080);
        assert !correctBounds(1, 700, 900, 1080, 1920);
        assert clamp(1, 490, 1866) == 490 && clamp(1900, 490, 1866) == 1865;
        assert clamp(780, 490, 1866) == 780;
        System.out.println("Mobile navigation, window scope and input guards passed");
    }
}
