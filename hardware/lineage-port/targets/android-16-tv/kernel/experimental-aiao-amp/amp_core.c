#include "amp_core.h"
#ifdef __KERNEL__
#include <linux/errno.h>
#else
#include <errno.h>
#endif

struct amp_pair { aiao_u32 reg, value; };
static const struct amp_pair analog[] = {
    {0x0e, 0x0f}, {0x00, 0x28}, {0x00, 0x29}, {0x91, 0x86},
    {0xaa, 0x45}, {0xa1, 0xd0}, {0xa8, 0x60}, {0xa7, 0x88},
    {0xa9, 0x2d}, {0xa3, 0x02}, {0x14, 0x5c}, {0xa3, 0x06},
    {0xa2, 0x58}, {0x0a, 0x26}, {0x0b, 0x26}, {0x10, 0x10}, {0x11, 0x00}
};
static const struct amp_pair receiver[] = {
    {0x00, 0x00}, {0x02, 0x20}, {0x03, 0x90}, {0x04, 0x04},
    {0x05, 0xbe}, {0x06, 0x6f}, {0x07, 0x48}, {0x08, 0x4a},
    {0x09, 0x48}, {0x0a, 0x02}, {0x0b, 0x08}, {0x0c, 0x84},
    {0x0d, 0x84}, {0x0e, 0x00}, {0x0f, 0x00}, {0x10, 0x00}, {0x16, 0x00}
};
static const struct amp_pair digital[] = {
    {0x0e, 0x0f}, {0x00, 0x28}, {0x00, 0x29}, {0x91, 0x07},
    {0xaa, 0x45}, {0xa1, 0xc8}, {0xa8, 0x60}, {0xa7, 0x88},
    {0xa9, 0x2d}, {0xa3, 0x02}, {0x14, 0x5c}, {0xa3, 0x02},
    {0xa2, 0x40}, {0x0a, 0x30}, {0x0b, 0x30}, {0x10, 0x10}, {0x11, 0x00}
};
static const struct amp_pair off[] = {
    {0x0e, 0xaf}, {0x10, 0x00}, {0x00, 0x00}, {0xa8, 0x00}
};

static int fault(struct aiao_amp_core *c, int error, enum aiao_amp_phase phase,
                 enum aiao_amp_target target, aiao_u32 reg)
{
    c->status.state = AIAO_AMP_FAULT;
    c->status.error = error < 0 ? error : -EIO;
    c->status.failed_phase = phase;
    c->status.failed_target = target;
    c->status.failed_register = reg;
    return c->status.error;
}

static int write_value(struct aiao_amp_core *c, enum aiao_amp_target target,
                       aiao_u32 reg, aiao_u32 value)
{
    int rc = c->ops.write(c->context, target, reg, value);
    if (rc)
        return fault(c, rc, AIAO_AMP_PHASE_WRITE, target, reg);
    ++c->status.successful_writes;
    return 0;
}

static int table(struct aiao_amp_core *c, enum aiao_amp_target target,
                 const struct amp_pair *pairs, unsigned count)
{
    unsigned i;
    int rc = 0;
    for (i = 0; i < count && !rc; ++i)
        rc = write_value(c, target, pairs[i].reg, pairs[i].value);
    return rc;
}

static int receiver_ready(struct aiao_amp_core *c)
{
    unsigned i;
    for (i = 0; i < 11; ++i) {
        aiao_u32 value = 0;
        int rc;
        ++c->status.receiver_reads;
        rc = c->ops.read(c->context, AIAO_AMP_RECEIVER, 1, &value);
        if (rc)
            return fault(c, rc, AIAO_AMP_PHASE_READ, AIAO_AMP_RECEIVER, 1);
        if (value > 255)
            return fault(c, -EIO, AIAO_AMP_PHASE_READ, AIAO_AMP_RECEIVER, 1);
        c->status.receiver_status = value;
        if (value & 0x10U) {
            c->status.receiver_ready_observed = 1;
            return 0;
        }
        ++c->status.unready_reads;
        if (i == 10)
            return fault(c, -ETIMEDOUT, AIAO_AMP_PHASE_POLL, AIAO_AMP_RECEIVER, 1);
        rc = c->ops.delay_ms(c->context, 100);
        if (rc)
            return fault(c, rc, AIAO_AMP_PHASE_WAIT, AIAO_AMP_RECEIVER, 1);
        ++c->status.delays_completed;
    }
    return fault(c, -ETIMEDOUT, AIAO_AMP_PHASE_POLL, AIAO_AMP_RECEIVER, 1);
}

static int preflight(struct aiao_amp_core *c)
{
    int rc = c->ops.validate_lease(c->context, c->lease_id);
    if (rc)
        return fault(c, rc, AIAO_AMP_PHASE_LEASE, AIAO_AMP_TARGET_NONE, 0);
    rc = c->ops.force_isolation(c->context);
    if (rc)
        return fault(c, rc, AIAO_AMP_PHASE_ISOLATE, AIAO_AMP_TARGET_NONE, 0);
    c->status.isolation_callback_completed = 1;
    rc = c->ops.validate_quiescent(c->context, c->status.operation, c->status.profile);
    if (rc)
        return fault(c, rc, AIAO_AMP_PHASE_QUIESCENT, AIAO_AMP_TARGET_NONE, 0);
    rc = c->ops.set_route(c->context, c->status.profile);
    if (rc)
        return fault(c, rc, AIAO_AMP_PHASE_ROUTE, AIAO_AMP_TARGET_NONE, 0);
    c->status.route_command_completed = 1;
    return 0;
}

static int enter(struct aiao_amp_core *c)
{
    if (!c || c->status.state == AIAO_AMP_EMPTY)
        return -ENODEV;
    return c->busy ? -EBUSY : 0;
}

static void begin(struct aiao_amp_core *c, enum aiao_amp_operation operation,
                  enum aiao_amp_profile profile, enum aiao_amp_state state)
{
    c->busy = 1;
    c->status = (struct aiao_amp_status){.state = state, .operation = operation, .profile = profile};
}

int aiao_amp_core_init(struct aiao_amp_core *c, const struct aiao_amp_ops *ops,
                       void *context, aiao_u64 lease)
{
    if (!c || !ops || !lease)
        return -EINVAL;
    if (c->busy || c->status.state != AIAO_AMP_EMPTY)
        return -EBUSY;
    if (!ops->validate_lease || !ops->force_isolation || !ops->validate_quiescent ||
        !ops->set_route || !ops->read || !ops->write || !ops->delay_ms)
        return -ENODEV;
    c->ops = *ops;
    c->context = context;
    c->lease_id = lease;
    c->status = (struct aiao_amp_status){.state = AIAO_AMP_OWNED};
    return 0;
}

int aiao_amp_core_prepare(struct aiao_amp_core *c, enum aiao_amp_profile profile)
{
    int rc = enter(c);
    if (rc)
        return rc;
    if (profile != AIAO_AMP_ANALOG && profile != AIAO_AMP_DIGITAL)
        return -EINVAL;
    if (c->status.state != AIAO_AMP_OWNED)
        return -EBUSY;
    begin(c, AIAO_AMP_OP_PREPARE, profile, AIAO_AMP_PREPARING);
    rc = preflight(c);
    if (!rc && profile == AIAO_AMP_DIGITAL)
        rc = receiver_ready(c);
    if (!rc && profile == AIAO_AMP_DIGITAL)
        rc = table(c, AIAO_AMP_RECEIVER, receiver, sizeof(receiver) / sizeof(receiver[0]));
    if (!rc && profile == AIAO_AMP_DIGITAL)
        rc = table(c, AIAO_AMP_AMPLIFIER, digital, sizeof(digital) / sizeof(digital[0]));
    if (!rc && profile == AIAO_AMP_ANALOG)
        rc = table(c, AIAO_AMP_AMPLIFIER, analog, sizeof(analog) / sizeof(analog[0]));
    if (!rc)
        rc = write_value(c, AIAO_AMP_AMPLIFIER, 0x0e, 0x0f);
    if (!rc) {
        c->status.soft_mute_write_completed = 1;
        c->status.state = AIAO_AMP_MUTED_READY;
    }
    c->busy = 0;
    return rc;
}

int aiao_amp_core_power_off(struct aiao_amp_core *c)
{
    int rc = enter(c);
    if (rc)
        return rc;
    if (c->status.state == AIAO_AMP_OFF)
        return 0;
    if (c->status.state != AIAO_AMP_OWNED && c->status.state != AIAO_AMP_MUTED_READY &&
        c->status.state != AIAO_AMP_FAULT)
        return -EBUSY;
    begin(c, AIAO_AMP_OP_OFF, AIAO_AMP_ANALOG, AIAO_AMP_POWERING_OFF);
    rc = preflight(c);
    if (!rc)
        rc = table(c, AIAO_AMP_AMPLIFIER, off, sizeof(off) / sizeof(off[0]));
    if (!rc) {
        c->status.off_table_completed = 1;
        c->status.state = AIAO_AMP_OFF;
    }
    c->busy = 0;
    return rc;
}
