package org.ct1105.homepanel.tv;

import java.util.Arrays;
import java.util.HashSet;
import java.util.Set;

/** Slot IDs survive rearrangement. Empty slots occupy no space on the home row. */
final class QuickSlots {
    static final String PREF = "quick_slot_apps";
    static final String HIDDEN_PREF = "hidden_apps";
    static final String COUPANG_PACKAGE = "com.coupang.mobile.play";
    static final String COUPANG = "pkg:" + COUPANG_PACKAGE;
    static final String COUPANG_PLACED = "coupang_shortcut_placed";
    static final int MAX = 12;
    private static final int DEFAULTS = GenieCommandPolicy.TILE_LABELS.length;
    private static final String EMPTY = "-";
    private final String[] apps = new String[MAX];

    QuickSlots(String saved) {
        Arrays.fill(apps, EMPTY);
        if (saved != null) {
            String[] entries = saved.split(",", -1);
            // Preserve slot IDs and the separately saved order from 7- and 10-slot layouts.
            if (entries.length == DEFAULTS || entries.length == 10 || entries.length == MAX) {
                Set<String> seen = new HashSet<>();
                boolean valid = true;
                for (String key : entries) {
                    if (EMPTY.equals(key)) continue;
                    if (!validKey(key) || !seen.add(key)) {
                        valid = false;
                        break;
                    }
                }
                if (valid) {
                    System.arraycopy(entries, 0, apps, 0, entries.length);
                    return;
                }
            }
        }
        for (int i = 0; i < DEFAULTS; i++) apps[i] = tile(i);
    }

    static String tile(int id) { return "tile" + id; }

    static String positionLabel(int number) {
        switch (number) {
            case 10: return "10번 (0)";
            case 11: return "11번 (*)";
            case 12: return "12번 (#)";
            default: return number + "번";
        }
    }

    static int tileId(String key) {
        for (int i = 0; i < DEFAULTS; i++) if (tile(i).equals(key)) return i;
        return -1;
    }

    private static boolean validKey(String key) {
        return tileId(key) >= 0 || "video".equals(key) || "music".equals(key) || "photo".equals(key)
                || (key != null && key.matches("pkg:[a-zA-Z0-9_.]+"));
    }

    String get(int slot) { return apps[slot]; }

    int[] visible(int[] available) {
        if (available.length < DEFAULTS - 1) return available; // Stock launcher.
        int[] result = new int[MAX];
        int count = 0;
        boolean netflix = available.length == DEFAULTS;
        for (int id : GenieCommandPolicy.androidTvTileOrder(true)) {
            if (EMPTY.equals(apps[id])) continue;
            if (!netflix && tile(GenieCommandPolicy.NETFLIX).equals(apps[id])) continue;
            result[count++] = id;
        }
        for (int id = DEFAULTS; id < MAX; id++) {
            if (!EMPTY.equals(apps[id]) && (netflix || !tile(GenieCommandPolicy.NETFLIX).equals(apps[id])))
                result[count++] = id;
        }
        return Arrays.copyOf(result, count);
    }

    int[] visible(int[] available, Set<String> hidden) {
        int[] order = visible(available);
        if (hidden == null || hidden.isEmpty()) return order;
        int[] shown = new int[order.length];
        int count = 0;
        for (int slot : order) {
            if (!hidden.contains(apps[slot])) shown[count++] = slot;
        }
        return Arrays.copyOf(shown, count);
    }

    String saveOrder(int[] displayed, String previousOrder, Set<String> hidden) {
        if (hidden == null || hidden.isEmpty()) return GenieCommandPolicy.saveTileOrder(displayed);
        // Reconstruct the old row using current bindings so removed slots disappear.
        // Refill only visible positions with the user's edited sequence.
        int[] bound = visible(GenieCommandPolicy.androidTvTileOrder(true));
        int[] previous = GenieCommandPolicy.restoreTileOrder(bound, previousOrder);
        int[] merged = new int[previous.length];
        int count = 0, next = 0;
        for (int slot : previous) {
            if (position(displayed, apps[slot]) >= 0) merged[count++] = displayed[next++];
            else if (hidden.contains(apps[slot])) merged[count++] = slot;
        }
        return GenieCommandPolicy.saveTileOrder(Arrays.copyOf(merged, count));
    }

    int position(int[] order, String key) {
        for (int i = 0; i < order.length; i++) if (get(order[i]).equals(key)) return i;
        return -1;
    }

    // One-time assignment. Keep all existing slot IDs, including hidden apps and
    // moved shortcuts. A user who later removes or moves the app owns that choice.
    String placeCoupang(String previous) {
        int[] all = GenieCommandPolicy.androidTvTileOrder(true);
        int[] bound = visible(all);
        if (position(bound, COUPANG) < 0) {
            if (add(bound, COUPANG) < 0) return null;
            bound = visible(all);
        }
        int[] order = GenieCommandPolicy.restoreTileOrder(bound, previous);
        int from = position(order, COUPANG);
        int netflix = position(order, tile(GenieCommandPolicy.NETFLIX));
        int chzzk = position(order, tile(2));
        if (netflix >= 0) {
            GenieCommandPolicy.moveTile(order, from, netflix + (from < netflix ? 0 : 1));
        } else if (chzzk >= 0) {
            GenieCommandPolicy.moveTile(order, from, chzzk - (from < chzzk ? 1 : 0));
        }
        return GenieCommandPolicy.saveTileOrder(order);
    }

    int add(int[] order, String key) {
        if (order.length >= MAX || !validKey(key)) return -1;
        for (String app : apps) if (key.equals(app)) return -1;
        int spare = -1;
        for (int i = 0; i < MAX; i++) {
            if (EMPTY.equals(apps[i])) {
                spare = i;
                break;
            }
            // Reuse a hidden client's slot only when no empty binding remains.
            if (position(order, apps[i]) < 0) spare = i;
        }
        if (spare >= 0) apps[spare] = key;
        return spare;
    }

    void remove(int slot) {
        if (slot >= 0 && slot < MAX) apps[slot] = EMPTY;
    }

    void assign(int slot, String key) {
        if (slot < 0 || slot >= MAX || EMPTY.equals(apps[slot]) || !validKey(key)) return;
        for (int other = 0; other < MAX; other++) {
            if (apps[other].equals(key)) {
                apps[other] = apps[slot];
                break;
            }
        }
        apps[slot] = key;
    }

    String encode() {
        StringBuilder out = new StringBuilder();
        for (String key : apps) {
            if (out.length() > 0) out.append(',');
            out.append(key);
        }
        return out.toString();
    }
}
