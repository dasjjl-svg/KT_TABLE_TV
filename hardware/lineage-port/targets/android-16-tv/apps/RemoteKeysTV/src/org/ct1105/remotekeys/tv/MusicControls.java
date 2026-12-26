package org.ct1105.remotekeys.tv;

import android.view.accessibility.AccessibilityNodeInfo;

import java.util.ArrayList;
import java.util.List;

/** One live view of Metrolist. Never keep this or its nodes across a posted callback. */
final class MusicControls {
    static final String[] SHUFFLE = {"셔플", "Shuffle"};
    static final String[] ADD = {"대기열에 추가", "Add to queue"};
    static final String[] RELEASES = {"싱글 및 EP", "Singles & EPs", "Singles and EPs", "앨범", "Albums"};
    final List<AccessibilityNodeInfo> nodes = new ArrayList<>();

    MusicControls(AccessibilityNodeInfo root) {
        nodes.add(root);
        for (int i = 0; i < nodes.size() && nodes.size() < 160; i++) {
            AccessibilityNodeInfo n = nodes.get(i);
            for (int j = 0; j < n.getChildCount() && nodes.size() < 160; j++) {
                AccessibilityNodeInfo c = n.getChild(j);
                if (valid(c)) nodes.add(c);
            }
        }
    }

    static boolean valid(AccessibilityNodeInfo node) {
        return node != null && node.isEnabled() && node.isVisibleToUser() && !node.isPassword()
                && !node.isEditable() && node.getPackageName() != null
                && "com.metrolist.music".contentEquals(node.getPackageName());
    }

    private static boolean label(AccessibilityNodeInfo n, String... labels) {
        if (!valid(n)) return false;
        for (String text : labels) {
            if ((n.getText() != null && text.contentEquals(n.getText()))
                    || (n.getContentDescription() != null && text.contentEquals(n.getContentDescription()))) return true;
        }
        return false;
    }

    static boolean has(AccessibilityNodeInfo n, String... labels) {
        if (label(n, labels)) return true;
        if (!valid(n)) return false;
        for (int i = 0; i < n.getChildCount(); i++) {
            if (label(n.getChild(i), labels)) return true;
        }
        return false;
    }

    static boolean artistCard(AccessibilityNodeInfo n) {
        if (!valid(n) || !n.isClickable() || !has(n, "아티스트", "Artist")) return false;
        for (int i = 0; i < n.getChildCount(); i++) {
            AccessibilityNodeInfo c = n.getChild(i);
            if (valid(c) && c.isClickable() && has(c, "Mix", "믹스")) return true;
        }
        return false;
    }

    static boolean artistHeader(AccessibilityNodeInfo n) {
        if (!valid(n) || !n.isScrollable()) return false;
        boolean radio = false, play = false;
        for (int i = 0; i < n.getChildCount(); i++) {
            AccessibilityNodeInfo c = n.getChild(i);
            if (valid(c) && c.isClickable()) {
                radio |= has(c, "라디오", "Radio", "Mix", "믹스");
                play |= has(c, "모두 재생", "Play all", "Play All");
            }
        }
        return radio && play;
    }

    // Opaque per-operation identifier for matching a card to its own detail/menu.
    static CharSequence line(AccessibilityNodeInfo n, int index) {
        if (valid(n)) for (int i = 0; i < n.getChildCount(); i++) {
            AccessibilityNodeInfo t = n.getChild(i);
            if (!valid(t) || t.isClickable() || t.getText() == null || t.getText().length() == 0) continue;
            if (index-- == 0) return t.getText();
        }
        return null;
    }

    static int title(AccessibilityNodeInfo n, int salt) {
        return ShufflePolicy.token(line(n, 0), salt);
    }

    // The toolbar title and More actions must belong to the same album.
    AccessibilityNodeInfo albumActions(int expected, int salt) {
        AccessibilityNodeInfo more = button("More actions", "추가 작업");
        if (more == null || !valid(more.getParent())) return null;
        AccessibilityNodeInfo bar = more.getParent();
        for (int i = 0; i < bar.getChildCount(); i++) {
            if (title(bar.getChild(i), salt) == expected) return more;
        }
        return null;
    }

    AccessibilityNodeInfo button(String... labels) {
        AccessibilityNodeInfo result = null;
        for (AccessibilityNodeInfo n : nodes) {
            if (!n.isClickable() || !has(n, labels)) continue;
            if (result != null) return null;
            result = n;
        }
        return result;
    }

    AccessibilityNodeInfo releaseHeading() {
        for (AccessibilityNodeInfo n : nodes) {
            if (!label(n, RELEASES)) continue;
            AccessibilityNodeInfo heading = n.getParent();
            if (valid(heading) && valid(heading.getParent()) && heading.getParent().isScrollable())
                return heading;
        }
        return null;
    }

    // Only the row immediately after the release heading is eligible.
    List<AccessibilityNodeInfo> releases(AccessibilityNodeInfo heading) {
        List<AccessibilityNodeInfo> result = new ArrayList<>();
        if (heading == null) return result;
        AccessibilityNodeInfo body = heading.getParent();
        for (int i = 1; i < body.getChildCount(); i++) {
            if (!heading.equals(body.getChild(i - 1))) continue;
            AccessibilityNodeInfo row = body.getChild(i);
            if (!valid(row) || !row.isScrollable()) break;
            for (int j = 0; j < row.getChildCount(); j++) {
                AccessibilityNodeInfo c = row.getChild(j);
                if (valid(c) && c.isLongClickable() && c.isClickable()) result.add(c);
            }
            break;
        }
        return result;
    }

    AccessibilityNodeInfo miniPlayer() {
        AccessibilityNodeInfo prev = button("Previous", "Previous song", "이전", "이전 곡", "이전 노래");
        AccessibilityNodeInfo next = button("Next", "Next song", "다음", "다음 곡", "다음 노래");
        if (prev == null || next == null) return null;
        AccessibilityNodeInfo bar = prev.getParent();
        if (!valid(bar) || !bar.equals(next.getParent()) || bar.getChildCount() != 3) return null;
        AccessibilityNodeInfo player = bar.isClickable() ? bar : bar.getParent();
        return valid(player) && player.isClickable() && !player.isLongClickable() ? player : null;
    }
}
