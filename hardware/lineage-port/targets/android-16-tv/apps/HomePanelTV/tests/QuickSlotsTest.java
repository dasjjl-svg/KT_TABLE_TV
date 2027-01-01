package org.ct1105.homepanel.tv;

import java.util.Arrays;
import java.util.Collections;
import java.util.HashSet;
import java.util.Set;

public final class QuickSlotsTest {
    private static void check(boolean ok) {
        if (!ok) throw new AssertionError("Quick slot check failed");
    }

    public static void run() {
        QuickSlots slots = new QuickSlots(null);
        String defaults = slots.encode();
        int[] plain = GenieCommandPolicy.androidTvTileOrder(false);
        int[] full = GenieCommandPolicy.androidTvTileOrder(true);
        check(Arrays.equals(slots.visible(plain), plain));
        check(Arrays.equals(slots.visible(full), full));
        check(Arrays.equals(slots.visible(new int[]{0,1,4}), new int[]{0,1,4}));
        int[] order = GenieCommandPolicy.restoreTileOrder(full, "4,2,5,0,1,6,3");
        slots.assign(order[1], "video");
        slots.assign(order[2], "music");
        slots.assign(order[4], "photo");
        slots.assign(order[6], "pkg:com.example.tv");
        slots = new QuickSlots(slots.encode());
        check(slots.position(order, "video") == 1);
        check(slots.position(order, "music") == 2);
        check(slots.position(order, "photo") == 4);
        check(slots.position(order, "pkg:com.example.tv") == 6);
        check(slots.position(order, "tile2") < 0);
        slots.assign(order[2], "video");
        check(slots.position(order, "video") == 2 && slots.position(order, "music") == 1);
        slots.assign(order[4], "tile6");
        check(slots.position(slots.visible(plain), "tile6") == -1);
        check(slots.position(slots.visible(plain), "photo") >= 0);
        check(slots.position(order, "tile6") == 4);
        GenieCommandPolicy.moveTile(order, 2, 0);
        check(slots.position(order, "video") == 0);
        String saved = slots.encode();
        slots.assign(order[0], "video");
        slots.assign(-1, "music");
        slots.assign(7, "pkg:invalid");
        slots.assign(0, "intent:bad");
        slots.assign(0, "pkg:bad,data");
        check(saved.equals(slots.encode()));
        QuickSlots growing = new QuickSlots("tile0,tile1,tile2,tile3,tile4,tile5,tile6");
        check(growing.encode().equals(defaults));
        for (String key : new String[]{"video", "music", "photo"}) {
            int[] visible = growing.visible(full);
            check(growing.add(visible, key) == visible.length);
            check(growing.add(growing.visible(full), key) == -1);
        }
        check(growing.visible(full).length == 10);
        QuickSlots upgraded = new QuickSlots("tile0,tile1,tile2,tile3,tile4,tile5,tile6,video,music,photo");
        check(upgraded.encode().equals(growing.encode()));
        check(upgraded.add(upgraded.visible(full), "pkg:another.app") == 10);
        check(upgraded.add(upgraded.visible(full), "pkg:last.app") == 11);
        upgraded = new QuickSlots(upgraded.encode());
        check(upgraded.visible(full).length == 12);
        check(upgraded.add(upgraded.visible(full), "pkg:overflow") == -1);
        int[] arranged = GenieCommandPolicy.restoreTileOrder(upgraded.visible(full), "11,10,8,7,9,0,1,6,2,3,4,5");
        check(upgraded.position(arranged, "pkg:last.app") == 0);
        check(upgraded.position(arranged, "pkg:another.app") == 1);
        check(upgraded.position(arranged, "tile5") == 11);
        upgraded.remove(10);
        check(upgraded.add(upgraded.visible(full), "pkg:replacement") == 10);
        check(upgraded.get(11).equals("pkg:last.app"));
        growing.assign(9, "tile6");
        check(growing.visible(plain).length == 9);
        check(growing.position(growing.visible(plain), "photo") >= 0);
        growing = new QuickSlots(growing.encode());
        check(growing.get(9).equals("tile6"));
        growing.remove(4);
        check(growing.visible(full).length == 9);
        check(growing.add(growing.visible(full), "pkg:replacement") == 4);
        for (int i = 0; i < 10; i++) growing.remove(i);
        check(growing.visible(full).length == 0);
        check(growing.add(growing.visible(full), "music") == 0);
        check(growing.visible(full).length == 1);
        check(defaults.equals(new QuickSlots("video,photo").encode()));
        check(defaults.equals(new QuickSlots("tile1,tile1,tile2,tile3,tile4,tile5,tile6").encode()));
        check(defaults.equals(new QuickSlots("tile0,tile1,tile2,file:///tmp,tile4,tile5,tile6").encode()));
        hiddenApps(full, plain);
        coupangShortcut(full, plain);
    }

    private static void coupangShortcut(int[] full, int[] plain) {
        QuickSlots s = new QuickSlots(null);
        String saved = s.placeCoupang(null);
        check(saved.equals("0,1,6,7,2,3,4,5"));
        check(s.get(7).equals("pkg:com.coupang.mobile.play"));
        check(saved.equals(s.placeCoupang(saved)));
        check(Arrays.equals(GenieCommandPolicy.restoreTileOrder(s.visible(plain), saved),
                new int[]{0,1,7,2,3,4,5}));
        check(Arrays.equals(GenieCommandPolicy.restoreTileOrder(
                s.visible(full, Collections.singleton(QuickSlots.COUPANG)), saved), full));
        s = new QuickSlots("tile0,tile1,tile2,tile3,tile4,tile5,tile6,video,music,photo");
        saved = s.placeCoupang("3,1,6,2,0,4,5,9,7,8");
        check(saved.equals("3,1,6,10,2,0,4,5,9,7,8"));
        check(s.get(7).equals("video") && s.get(10).equals(QuickSlots.COUPANG));
        check(s.placeCoupang("10,1,6,2,3,0,4,5,7,8,9").equals("1,6,10,2,3,0,4,5,7,8,9"));
        s = new QuickSlots("tile0,tile1,tile2,tile3,tile4,tile5,photo");
        check(s.placeCoupang(null).equals("0,1,6,7,2,3,4,5"));
        s = new QuickSlots("tile0,tile1,tile2,tile3,tile4,tile5,tile6,video,music,photo,pkg:a,pkg:b");
        String before = s.encode();
        check(s.placeCoupang(null) == null && before.equals(s.encode()));
        System.out.println("PASS Coupang #4 between Netflix and CHZZK, saved order, hidden and full rows");
    }

    private static void hiddenApps(int[] full, int[] plain) {
        QuickSlots slots = new QuickSlots(null);
        slots.assign(1, "photo");
        slots.assign(3, "pkg:local.app");
        Set<String> hidden = new HashSet<>(Arrays.asList("photo", "pkg:local.app", "tile4"));
        String bindings = slots.encode();
        check(Arrays.equals(slots.visible(full, hidden), new int[]{0, 6, 2, 5}));
        check(Arrays.equals(slots.visible(plain, hidden), new int[]{0, 2, 5}));
        check(Arrays.equals(slots.visible(full, Collections.emptySet()), full));
        check(slots.saveOrder(new int[]{5, 6, 0, 2}, null, hidden).equals("5,1,6,0,3,4,2"));
        String prior = "2,1,3,0,5,4,6";
        // A hide action may be saved before the row has been redrawn.
        check(slots.saveOrder(GenieCommandPolicy.restoreTileOrder(full, prior), prior, hidden).equals(prior));
        int[] shown = GenieCommandPolicy.restoreTileOrder(slots.visible(full, hidden), prior);
        check(Arrays.equals(shown, new int[]{2, 0, 5, 6}));
        GenieCommandPolicy.moveTile(shown, 3, 0);
        String saved = slots.saveOrder(shown, prior, hidden);
        check(saved.equals("6,1,3,2,0,4,5"));
        check(Arrays.equals(GenieCommandPolicy.restoreTileOrder(slots.visible(full, hidden), saved), shown));
        check(slots.encode().equals(bindings));
        check(slots.add(shown, "photo") == -1);
        check(slots.add(shown, "music") == 7);
        saved = slots.saveOrder(new int[]{6, 2, 0, 5, 7}, saved, hidden);
        check(saved.equals("6,1,3,2,0,4,5,7"));
        slots.remove(2);
        saved = slots.saveOrder(new int[]{6, 0, 5, 7}, saved, hidden);
        check(saved.equals("6,1,3,0,4,5,7"));
        slots = new QuickSlots(slots.encode());
        check(Arrays.equals(GenieCommandPolicy.restoreTileOrder(slots.visible(full), saved),
                new int[]{6, 1, 3, 0, 4, 5, 7}));
        slots.assign(0, "photo");
        check(Arrays.equals(slots.visible(full, hidden), new int[]{1, 6, 5, 7}));
        check(slots.add(slots.visible(full, hidden), "video") == 2);
        check(slots.get(0).equals("photo"));
        QuickSlots packed = new QuickSlots("tile0,tile1,tile2,tile3,tile4,tile5,tile6,video,music,photo,pkg:a,pkg:b");
        Set<String> one = Collections.singleton("video");
        check(packed.add(packed.visible(full, one), "pkg:c") == 7);
        check(packed.visible(full, one).length == QuickSlots.MAX && packed.get(7).equals("pkg:c"));
        Set<String> all = new HashSet<>(Arrays.asList(packed.encode().split(",")));
        check(packed.visible(full, all).length == 0);
        check(packed.saveOrder(new int[0], null, all).equals("0,1,6,2,3,4,5,7,8,9,10,11"));
    }
}
