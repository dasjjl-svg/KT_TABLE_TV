package org.ct1105.remotekeys.tv;

import java.util.ArrayList;
import java.util.Collections;
import java.util.HashSet;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Random;
import java.util.Set;

final class ShufflePolicy {
    private ShufflePolicy() {}

    static final class Snapshot {
        final int count;
        final long item;
        final long position;
        final boolean playing;
        final boolean buffering;
        final int order;

        Snapshot(int count, long item, long position, boolean playing, boolean buffering, int order) {
            this.count = count;
            this.item = item;
            this.position = position;
            this.playing = playing;
            this.buffering = buffering;
            this.order = order;
        }

        boolean changedFrom(Snapshot before) {
            // A pending load is enough to stop retries, even across consecutive buffering samples.
            return buffering || (before != null && (before.buffering || count != before.count
                    || order != before.order || item != before.item || playing != before.playing
                    || (position >= 0 && before.position >= 0 && before.position - position > 350L)));
        }
    }

    static int token(CharSequence text, int salt) {
        if (text == null || text.length() == 0) return 0;
        for (int i = 0; i < text.length(); i++) salt = salt * 31 + text.charAt(i);
        return salt;
    }

    // Search may show a localized alias in parentheses; album credits may omit it.
    // Do not split a list of artists or accept substring matches.
    static int unaliased(CharSequence name, int salt) {
        if (name == null) return 0;
        String text = name.toString().trim();
        int start = text.lastIndexOf(" (");
        if (start > 0 && text.endsWith(")")) text = text.substring(0, start);
        return token(text, salt);
    }

    static List<Integer> choose(List<Integer> tokenList, Random random) {
        if (tokenList == null) return Collections.emptyList();
        Set<Integer> unique = new LinkedHashSet<>();
        Set<Integer> ambiguous = new HashSet<>();
        for (Integer token : tokenList) {
            if (token != null && token != 0 && !unique.add(token)) ambiguous.add(token);
        }
        unique.removeAll(ambiguous);
        List<Integer> choices = new ArrayList<>(unique);
        Collections.shuffle(choices, random);
        if (choices.size() > 6) choices.subList(6, choices.size()).clear();
        return choices;
    }
}
