package net.quber.afactorymode;

final class BootReadinessAttemptPolicy {
    enum Action { SKIP, COLLECT, INTERRUPTED, SEND_CACHED }
    enum Phase { BEFORE_ROOT, AFTER_ROOT }
    private BootReadinessAttemptPolicy() { }
    static Action next(boolean managed, int version, boolean attempted,
                       boolean cached, boolean delivered, int deliveries, Phase phase) {
        if (!managed || version != 55 || delivered || deliveries < 0 || deliveries >= 3 || phase == null) return Action.SKIP;
        Action action = !attempted ? (cached ? Action.SKIP : Action.COLLECT)
                : (cached ? Action.SEND_CACHED : Action.INTERRUPTED);
        if (phase == Phase.BEFORE_ROOT && action == Action.COLLECT) return Action.SKIP;
        if (phase == Phase.AFTER_ROOT && action != Action.COLLECT) return Action.SKIP;
        return action;
    }
}
