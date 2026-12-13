#ifndef EXPERIMENTAL_AIAO_AMP_CORE_H
#define EXPERIMENTAL_AIAO_AMP_CORE_H
#include "../experimental-aiao/dma_ring.h"

enum aiao_amp_target { AIAO_AMP_TARGET_NONE, AIAO_AMP_AMPLIFIER, AIAO_AMP_RECEIVER };
enum aiao_amp_profile { AIAO_AMP_ANALOG, AIAO_AMP_DIGITAL };
enum aiao_amp_operation { AIAO_AMP_OP_NONE, AIAO_AMP_OP_PREPARE, AIAO_AMP_OP_OFF };
enum aiao_amp_state {
    AIAO_AMP_EMPTY, AIAO_AMP_OWNED, AIAO_AMP_PREPARING, AIAO_AMP_MUTED_READY,
    AIAO_AMP_POWERING_OFF, AIAO_AMP_FAULT, AIAO_AMP_OFF
};
enum aiao_amp_phase {
    AIAO_AMP_PHASE_NONE, AIAO_AMP_PHASE_LEASE, AIAO_AMP_PHASE_ISOLATE,
    AIAO_AMP_PHASE_QUIESCENT, AIAO_AMP_PHASE_ROUTE, AIAO_AMP_PHASE_READ,
    AIAO_AMP_PHASE_WRITE, AIAO_AMP_PHASE_WAIT, AIAO_AMP_PHASE_POLL
};
struct aiao_amp_ops {
    int (*validate_lease)(void *, aiao_u64);
    int (*force_isolation)(void *);
    int (*validate_quiescent)(void *, enum aiao_amp_operation, enum aiao_amp_profile);
    int (*set_route)(void *, enum aiao_amp_profile);
    int (*read)(void *, enum aiao_amp_target, aiao_u32, aiao_u32 *);
    int (*write)(void *, enum aiao_amp_target, aiao_u32, aiao_u32);
    int (*delay_ms)(void *, aiao_u32);
};
struct aiao_amp_status {
    enum aiao_amp_state state;
    enum aiao_amp_operation operation;
    enum aiao_amp_profile profile;
    enum aiao_amp_phase failed_phase;
    enum aiao_amp_target failed_target;
    int error;
    aiao_u32 failed_register, successful_writes;
    aiao_u32 receiver_reads, unready_reads, delays_completed, receiver_status;
    int isolation_callback_completed, route_command_completed;
    int receiver_ready_observed, soft_mute_write_completed, off_table_completed;
};
struct aiao_amp_core {
    struct aiao_amp_ops ops;
    void *context;
    aiao_u64 lease_id;
    struct aiao_amp_status status;
    int busy;
};
int aiao_amp_core_init(struct aiao_amp_core *, const struct aiao_amp_ops *, void *, aiao_u64);
int aiao_amp_core_prepare(struct aiao_amp_core *, enum aiao_amp_profile);
int aiao_amp_core_power_off(struct aiao_amp_core *);
#endif
