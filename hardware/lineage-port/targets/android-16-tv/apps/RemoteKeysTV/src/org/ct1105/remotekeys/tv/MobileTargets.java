package org.ct1105.remotekeys.tv;

import android.graphics.Rect;
import android.os.SystemClock;
import android.view.accessibility.AccessibilityNodeInfo;

import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.HashSet;

import static android.view.accessibility.AccessibilityNodeInfo.AccessibilityAction.*;
import static org.ct1105.remotekeys.tv.MobileNavigationPolicy.*;

/** One input snapshot. Never keep nodes across events or read text/content descriptions. */
final class MobileTargets {
    static final class Item {
        private static final String PROFILE = "promo_profile_gate_profile";
        final AccessibilityNodeInfo node;
        final Rect bounds;

        Item(AccessibilityNodeInfo node, Rect bounds) {
            this.node = node;
            this.bounds = bounds;
        }

        boolean isProfile() {
            // Compose may expose a bare test tag or a package-qualified view ID.
            // Add/edit have separate IDs. Never match profile names or coordinates.
            if (!NETFLIX.equals(node.getPackageName())) return false;
            String id = node.getViewIdResourceName();
            return node.isClickable() && !node.isEditable()
                    && (PROFILE.equals(id) || (NETFLIX + ":id/" + PROFILE).equals(id));
        }
    }

    private final ArrayList<Item> items = new ArrayList<>();
    private final ArrayList<Item> lists = new ArrayList<>();
    private final Rect viewport;
    private Item focused;

    MobileTargets(String pkg, AccessibilityNodeInfo root, Rect viewport) {
        this.viewport = viewport;
        // Remote callbacks are synchronous. Bound both tree traversal and binder work.
        long until = SystemClock.uptimeMillis() + 105;
        ArrayDeque<AccessibilityNodeInfo> queue = new ArrayDeque<>();
        HashSet<Rect> seen = new HashSet<>();
        queue.add(root);
        int added = 1;
        while (!queue.isEmpty() && SystemClock.uptimeMillis() < until) {
            AccessibilityNodeInfo n = queue.remove();
            if (!pkg.equals(n.getPackageName()) || n.getWindowId() != root.getWindowId()
                    || n.isPassword()) continue;
            Rect rect = new Rect();
            n.getBoundsInScreen(rect);
            if (n.isVisibleToUser() && n.isEnabled() && rect.intersect(viewport)) {
                if (n.isScrollable()) lists.add(new Item(n, rect));
                if ((n.isClickable() || n.isEditable() || n.getActionList().contains(ACTION_CLICK))
                        && rect.width() > 3 && rect.height() > 3
                        && (long) rect.width() * rect.height() * 5
                           < (long) viewport.width() * viewport.height() * 4 && seen.add(rect)) {
                    Item item = new Item(n, rect);
                    items.add(item);
                    if (n.isFocused()) focused = item;
                }
            }
            int count = Math.min(96, n.getChildCount());
            for (int i = 0; i < count && added < 300 && SystemClock.uptimeMillis() < until; i++) {
                AccessibilityNodeInfo child = n.getChild(i);
                if (child != null) {
                    queue.add(child);
                    added++;
                }
            }
        }
    }

    Item first() {
        if (focused != null) return focused;
        Item best = null;
        for (Item item : items) {
            Rect b = item.bounds;
            if (best == null || b.top < best.bounds.top
                    || (b.top == best.bounds.top && b.left < best.bounds.left)) best = item;
        }
        return best;
    }

    Item nearest(Rect anchor) {
        if (anchor.isEmpty()) return first();
        long min = Long.MAX_VALUE;
        Item best = null;
        for (Item item : items) {
            Rect b = item.bounds;
            long dx = b.centerX() - anchor.centerX(), dy = b.centerY() - anchor.centerY();
            long distance = dx * dx + dy * dy;
            if (distance < min) {
                min = distance;
                best = item;
            }
        }
        return best;
    }

    Item move(Item current, int direction) {
        Rect a = current.bounds;
        long best = Long.MAX_VALUE;
        Item target = null;
        for (Item item : items) {
            Rect b = item.bounds;
            long distance = score(direction, a.left, a.top, a.right, a.bottom,
                    b.left, b.top, b.right, b.bottom);
            if (distance < best) {
                best = distance;
                target = item;
            }
        }
        return target;
    }

    boolean scroll(Item current, int direction) {
        AccessibilityNodeInfo.AccessibilityAction action = direction == LEFT ? ACTION_SCROLL_LEFT
                : direction == RIGHT ? ACTION_SCROLL_RIGHT : direction == UP ? ACTION_SCROLL_UP : ACTION_SCROLL_DOWN;
        Rect b = current.bounds;
        // Children of a vertical feed can themselves scroll horizontally.
        for (int i = lists.size() - 1; i >= 0; --i) {
            Item list = lists.get(i);
            if (!list.bounds.contains(b.centerX(), b.centerY())) continue;
            if (list.node.getActionList().contains(action)) {
                if (list.node.performAction(action.getId())) return true;
                continue;
            }
            if (list.node.getActionList().contains(ACTION_SCROLL_LEFT)
                    || list.node.getActionList().contains(ACTION_SCROLL_RIGHT)
                    || list.node.getActionList().contains(ACTION_SCROLL_UP)
                    || list.node.getActionList().contains(ACTION_SCROLL_DOWN)) continue;
            boolean row = list.bounds.height() < viewport.height() * 0.7f
                    && list.bounds.width() > list.bounds.height() * 1.4f;
            if (row != horizontal(direction)) continue;
            int legacy = sign(direction) < 0 ? AccessibilityNodeInfo.ACTION_SCROLL_BACKWARD
                    : AccessibilityNodeInfo.ACTION_SCROLL_FORWARD;
            if (list.node.performAction(legacy)) return true;
        }
        return false;
    }
}
