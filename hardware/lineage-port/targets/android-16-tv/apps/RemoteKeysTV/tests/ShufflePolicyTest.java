package org.ct1105.remotekeys.tv;

import java.util.Arrays;
import java.util.HashSet;
import java.util.List;
import java.util.Random;
import org.ct1105.remotekeys.tv.ShufflePolicy.Snapshot;

public final class ShufflePolicyTest {
    public static void main(String[] args) {
        Snapshot before = new Snapshot(8, 42L, 1000L, true, false, 9);
        assert !before.changedFrom(before);
        assert !before.changedFrom(null);
        assert !new Snapshot(8, 42L, 8000L, true, false, 9).changedFrom(before);
        assert !new Snapshot(8, 42L, 650L, true, false, 9).changedFrom(before);
        assert !new Snapshot(8, 42L, -1L, true, false, 9).changedFrom(before);
        assert new Snapshot(8, 42L, 649L, true, false, 9).changedFrom(before);
        assert new Snapshot(7, 42L, 1000L, true, false, 9).changedFrom(before);
        assert new Snapshot(8, 42L, 1000L, true, false, 10).changedFrom(before);
        assert new Snapshot(8, 43L, 1000L, true, false, 9).changedFrom(before);
        assert new Snapshot(8, 42L, 1000L, false, false, 9).changedFrom(before);
        Snapshot buffering = new Snapshot(8, 42L, 1000L, true, true, 9);
        assert buffering.changedFrom(before);
        assert buffering.changedFrom(buffering);
        assert before.changedFrom(buffering);

        int artist = ShufflePolicy.unaliased("Artist (가수)", 1);
        assert artist == ShufflePolicy.token("Artist", 1);
        assert artist != ShufflePolicy.token("Artist, Other", 1);
        assert artist != ShufflePolicy.token("Artist 2", 1);
        assert artist != ShufflePolicy.token("Artist", 2);
        assert ShufflePolicy.token(null, 1) == 0;
        assert ShufflePolicy.unaliased("", 1) == 0;
        List<Integer> tokens = Arrays.asList(null, 0, -5, 9, 9, 9, 7, -6, -6);
        List<Integer> pair = ShufflePolicy.choose(tokens, new Random(1));
        assert pair.size() == 2 && pair.containsAll(Arrays.asList(-5, 7));
        assert ShufflePolicy.choose(Arrays.asList(0, 3, 3), new Random(1)).isEmpty();
        List<Integer> many = Arrays.asList(1, 2, 3, 4, 5, 6, 7, 8, 9, 1);
        List<Integer> picks = ShufflePolicy.choose(many, new Random(1));
        assert picks.size() == 6 && new HashSet<>(picks).size() == 6;
        assert many.containsAll(picks) && !picks.contains(1);
        assert picks.equals(ShufflePolicy.choose(many, new Random(1)));
        assert !picks.equals(ShufflePolicy.choose(many, new Random(2)));
        System.out.println("Shuffle queue change and release selection tests passed");
    }
}
