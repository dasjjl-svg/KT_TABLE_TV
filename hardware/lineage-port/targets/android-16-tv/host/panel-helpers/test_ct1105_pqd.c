// SPDX-License-Identifier: GPL-2.0-only
#include <assert.h>
#define CT_PQ_TEST 1
#include "ct1105_pqd.c"

static struct ct_pq_state mock_hw = {
    .preset = 0,
    .eyecare = 0,
    .brightness = 50,
    .contrast = 50,
    .saturation = 50,
    .hue = 50,
    .sharpness = 0,
    .flags = 0,
};
static int mock_fail_errno;

static int pq_ioctl(int fd, unsigned long req, struct ct_pq_state *state) {
    static const uint8_t presets[4][5] = {
        {50, 50, 50, 50,  0},
        {50, 53, 53, 50, 50},
        {49, 54, 58, 50, 75},
        {50, 52, 48, 50, 20},
    };
    assert(fd == 7);
    if (mock_fail_errno) {
        errno = mock_fail_errno;
        return -1;
    }
    if (req == CT_PQ_GET) {
        *state = mock_hw;
        return 0;
    }
    if (req == CT_PQ_SET) {
        if (state->preset >= CT_PQ_PRESET_COUNT || state->eyecare >= CT_PQ_EYECARE_COUNT) {
            errno = EINVAL;
            return -1;
        }
        mock_hw.preset = state->preset;
        mock_hw.eyecare = state->eyecare;
        if (state->preset <= CT_PQ_PRESET_CINEMA) {
            mock_hw.brightness = presets[state->preset][0];
            mock_hw.contrast   = presets[state->preset][1];
            mock_hw.saturation = presets[state->preset][2];
            mock_hw.hue        = presets[state->preset][3];
            mock_hw.sharpness  = presets[state->preset][4];
        }
        mock_hw.flags = (mock_hw.eyecare || mock_hw.preset) ? CT_PQ_FLAG_GCVM_ACTIVE : 0;
        if (mock_hw.sharpness > 0)
            mock_hw.flags |= CT_PQ_FLAG_SHARPEN_ACTIVE;
        *state = mock_hw;
        return 0;
    }
    errno = ENOTTY;
    return -1;
}

int main(void) {
    struct pq_control ctrl = {.fd = 7};
    assert(pq_refresh(&ctrl) == 0);
    assert(pq_command(&ctrl, '?', 0) == 0);
    assert(pq_command(&ctrl, '?', 1) == -EINVAL);

    /* Preset selection preserves current Eye-Care */
    assert(pq_command(&ctrl, 'P', CT_PQ_PRESET_CLEAR) == 0);
    assert(ctrl.state.preset == CT_PQ_PRESET_CLEAR && ctrl.state.sharpness == 50);
    assert(ctrl.state.eyecare == CT_PQ_EYECARE_OFF);

    /* Eye-Care selection preserves current Preset */
    assert(pq_command(&ctrl, 'E', CT_PQ_EYECARE_STOCK) == 0);
    assert(ctrl.state.preset == CT_PQ_PRESET_CLEAR);
    assert(ctrl.state.eyecare == CT_PQ_EYECARE_STOCK);

    /* Combined boot restore 'B' sets both atomically */
    uint32_t packed = CT_PQ_PRESET_CINEMA | ((uint32_t)CT_PQ_EYECARE_NIGHT << 8);
    assert(pq_command(&ctrl, 'B', packed) == 0);
    assert(ctrl.state.preset == CT_PQ_PRESET_CINEMA && ctrl.state.sharpness == 20);
    assert(ctrl.state.eyecare == CT_PQ_EYECARE_NIGHT);

    /* Reject out-of-range commands and arguments */
    assert(pq_command(&ctrl, 'P', CT_PQ_PRESET_CUSTOM) == -EINVAL);
    assert(pq_command(&ctrl, 'P', 99) == -EINVAL);
    assert(pq_command(&ctrl, 'E', 4) == -EINVAL);
    assert(pq_command(&ctrl, 'B', 0x10000U) == -EINVAL);
    assert(pq_command(&ctrl, 'X', 0) == -EINVAL);

    /* Reset restores STANDARD + EYECARE_OFF */
    assert(pq_command(&ctrl, 'R', 0) == 0);
    assert(ctrl.state.preset == CT_PQ_PRESET_STANDARD);
    assert(ctrl.state.eyecare == CT_PQ_EYECARE_OFF);
    assert(ctrl.state.sharpness == 0 && ctrl.state.flags == 0);

    /* Propagate kernel errno cleanly */
    mock_fail_errno = ENODEV;
    assert(pq_command(&ctrl, 'P', CT_PQ_PRESET_VIVID) == -ENODEV);
    mock_fail_errno = 0;
    return 0;
}
