package net.quber.afactorymode;

final class FactoryOverlayAttemptPolicy {
    enum Action { SKIP, RUN_ONCE, REPORT, REPORT_INTERRUPTED }

    static Action next(boolean managed, int version, boolean attempted, boolean cached, boolean delivered) {
        if (!managed || version != 52 || delivered) return Action.SKIP;
        if (cached) return Action.REPORT;
        return attempted ? Action.REPORT_INTERRUPTED : Action.RUN_ONCE;
    }
}
