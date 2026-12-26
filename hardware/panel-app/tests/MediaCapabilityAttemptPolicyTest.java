package net.quber.afactorymode;

public final class MediaCapabilityAttemptPolicyTest {
    private static int checks;

    private static void check(MediaCapabilityAttemptPolicy.Action expected, boolean managed, int version,
                              boolean attempted, boolean cached, boolean delivered, int deliveries) {
        checks++;
        if (MediaCapabilityAttemptPolicy.next(managed, version, attempted, cached, delivered, deliveries) != expected)
            throw new AssertionError("media capability attempt policy " + checks);
    }

    private static void interruptionNeverRecollects() {
        check(MediaCapabilityAttemptPolicy.Action.COLLECT, true, 56, false, false, false, 0);
        // Attempt/provenance commit survived, but the process ended before caching.
        check(MediaCapabilityAttemptPolicy.Action.INTERRUPTED, true, 56, true, false, false, 0);
        // The interrupted result is cached once and every delivery uses that result.
        for (int deliveries = 0; deliveries < 3; deliveries++)
            check(MediaCapabilityAttemptPolicy.Action.SEND_CACHED, true, 56, true, true, false, deliveries);
        check(MediaCapabilityAttemptPolicy.Action.SKIP, true, 56, true, true, false, 3);
    }

    public static void main(String[] args) {
        for (int version : new int[] {0, 45, 54, 55, 57, Integer.MAX_VALUE}) {
            check(MediaCapabilityAttemptPolicy.Action.SKIP, true, version, false, false, false, 0);
            check(MediaCapabilityAttemptPolicy.Action.SKIP, true, version, true, true, false, 1);
        }
        check(MediaCapabilityAttemptPolicy.Action.SKIP, false, 56, false, false, false, 0);
        check(MediaCapabilityAttemptPolicy.Action.SKIP, false, 56, true, true, false, 0);
        for (int deliveries : new int[] {-1, 3, Integer.MAX_VALUE}) {
            check(MediaCapabilityAttemptPolicy.Action.SKIP, true, 56, false, false, false, deliveries);
            check(MediaCapabilityAttemptPolicy.Action.SKIP, true, 56, true, true, false, deliveries);
        }
        for (int deliveries = 0; deliveries < 3; deliveries++) {
            check(MediaCapabilityAttemptPolicy.Action.SKIP, true, 56, true, true, true, deliveries);
            check(MediaCapabilityAttemptPolicy.Action.SKIP, true, 56, false, true, false, deliveries);
        }
        for (int deliveries = 1; deliveries < 3; deliveries++) {
            check(MediaCapabilityAttemptPolicy.Action.SKIP, true, 56, false, false, false, deliveries);
            check(MediaCapabilityAttemptPolicy.Action.SKIP, true, 56, true, false, false, deliveries);
        }
        interruptionNeverRecollects();
        // Normal result collection, POST failure, restart, retry, then durable ACK.
        check(MediaCapabilityAttemptPolicy.Action.COLLECT, true, 56, false, false, false, 0);
        check(MediaCapabilityAttemptPolicy.Action.SEND_CACHED, true, 56, true, true, false, 1);
        check(MediaCapabilityAttemptPolicy.Action.SKIP, true, 56, true, true, true, 2);
        System.out.println("Media capability attempt policy checks=" + checks);
    }
}
