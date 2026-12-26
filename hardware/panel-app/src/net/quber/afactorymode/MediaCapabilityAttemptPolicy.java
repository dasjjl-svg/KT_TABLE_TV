package net.quber.afactorymode;

final class MediaCapabilityAttemptPolicy {
    enum Action { SKIP, COLLECT, INTERRUPTED, SEND_CACHED }
    private MediaCapabilityAttemptPolicy() { }

    static Action next(boolean managed, int version, boolean attempted,
                       boolean cached, boolean delivered, int deliveries) {
        if (!managed || version != 56 || delivered || deliveries < 0 || deliveries >= 3) return Action.SKIP;
        if (!attempted) return !cached && deliveries == 0 ? Action.COLLECT : Action.SKIP;
        if (cached) return Action.SEND_CACHED;
        // A result is persisted before any delivery. Missing it after delivery is
        // inconsistent state, not permission to manufacture a new collection.
        return deliveries == 0 ? Action.INTERRUPTED : Action.SKIP;
    }
}
