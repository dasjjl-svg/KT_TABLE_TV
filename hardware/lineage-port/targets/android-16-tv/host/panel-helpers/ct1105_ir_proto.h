// SPDX-License-Identifier: GPL-2.0-only
// Shared IPC protocol definitions for ct1105_ird (\0ct1105.ir.v1) and HomePanelTV IrClient.
#ifndef CT1105_IR_PROTO_H
#define CT1105_IR_PROTO_H

#include <stdint.h>

#define CT_IR_SOCKET_NAME         "ct1105.ir.v1"
#define CT_IR_PRESET_DIR          "/data/local/ct1105-panel/ir-presets"
#define CT_IR_EXPECTED_FW         "347904347905000101"
#define CT_IR_EXPECTED_FW_LEN     18U

// UEI Mini UART commands
enum {
    CT_UEI_CMD_STOP     = 0x00,
    CT_UEI_CMD_KEY      = 0x01,
    CT_UEI_CMD_KEYMAP   = 0x02,
    CT_UEI_CMD_VERSION  = 0x0b,
    CT_UEI_CMD_DELETE   = 0x0c,
    CT_UEI_CMD_PATTERN  = 0x10,
    CT_UEI_CMD_LIST     = 0x11,
    CT_UEI_CMD_DOWNLOAD = 0x22,
};

// Installed/known codeset flags reported in ct_ir_daemon_state.installed_mask
#define CT_IR_CODE_FLAG_T1860     (1U << 0)  // 0x000744 LG TV
#define CT_IR_CODE_FLAG_T4150     (1U << 1)  // 0x001036 TV
#define CT_IR_CODE_FLAG_T2051     (1U << 2)  // 0x000803 Samsung TV (stock FDRA)
#define CT_IR_CODE_FLAG_E0000     (1U << 3)  // 0x0b0000 Factory preloaded

// Custom/built-in appliance preset slots reported in ct_ir_daemon_state.preset_mask
enum {
    CT_IR_APPLIANCE_AX85_FAN_UP   = 1,  // Built-in AX85N4020WWD fan-up (or ax85_fan_up.json override)
    CT_IR_APPLIANCE_AIR_POWER     = 2,  // air_power.json
    CT_IR_APPLIANCE_AIR_FAN_DOWN  = 3,  // air_fan_down.json
    CT_IR_APPLIANCE_AIR_MODE      = 4,  // air_mode.json
    CT_IR_APPLIANCE_AC_POWER      = 5,  // ac_power.json
    CT_IR_APPLIANCE_AC_TEMP_UP    = 6,  // ac_temp_up.json
    CT_IR_APPLIANCE_AC_TEMP_DOWN  = 7,  // ac_temp_down.json
    CT_IR_APPLIANCE_FAN_POWER     = 8,  // fan_power.json
    CT_IR_APPLIANCE_FAN_SPEED     = 9,  // fan_speed.json
    CT_IR_APPLIANCE_SLOT_MAX      = 9,
};

// Daemon 5-byte binary request: [uint8_t cmd, uint32_t big_endian_arg]
//   '?' (0)               : Refresh chip status & preset availability (no IR sent)
//   'T' (tv_code_num)     : Select active TV codeset (1860, 4150, 2051)
//   'R' (1..5)            : Set repeat count (1=single, 2=double, 3=stock Kaonmedia 3x)
//   'C' (carrier_hz)      : Set appliance carrier frequency (36000, 37900, 38000, 40000)
//   'H' (0 or 80..1500)   : Set continuous hold duration ms (0 = macro 0x80/0x90 mode)
//   'K' ((code24<<8)|key) : Blast TV/FDRA key (if code24==0, uses active TV codeset)
//   'A' (slot 1..9)       : Blast appliance waveform slot (1 = AX85 fan-up)
//   'I' (1860 or 2051)    : Explicitly install stock FDRA codeset (T1860 LG / T2051 Samsung)

// Daemon 10-word (40-byte) big-endian response:
struct ct_ir_daemon_state {
    int32_t  status;           // 0 on success, negative errno or -(0x100 + uei_status)
    uint32_t chip_ready;       // 1 if UEI Mini 347904347905000101 verified on /dev/ttyAMA2
    uint32_t installed_mask;   // CT_IR_CODE_FLAG_* bitmask + (total_count << 16)
    uint32_t active_tv_code;   // 1860, 4150, 2051
    uint32_t repeat_count;     // 1..5 (default 3)
    uint32_t carrier_hz;       // 15000..65000 (default 38000)
    uint32_t hold_ms;          // 0 (macro single-frame per repeat) or 80..1500 (continuous + stopIR)
    uint32_t preset_mask;      // bit (1 << slot) for available appliance waveform slots
    uint32_t last_ack_ms;      // First UEI ACK latency of last TX
    uint32_t last_total_ms;    // Total completion latency of last TX
};

#endif
