#ifndef EXPERIMENTAL_AIAO_DMA_RING_H
#define EXPERIMENTAL_AIAO_DMA_RING_H

typedef __UINT32_TYPE__ aiao_u32;
typedef __UINT64_TYPE__ aiao_u64;

enum aiao_ring_kind { AIAO_RING_TX_I2S = 1 };
enum aiao_ring_status {
    AIAO_RING_OK = 0,
    AIAO_RING_ARGUMENT = -1,
    AIAO_RING_UNSUPPORTED = -2,
    AIAO_RING_ADDRESS = -3,
    AIAO_RING_ALIGNMENT = -4,
    AIAO_RING_PERIOD = -5,
    AIAO_RING_CAPACITY = -6
};

struct aiao_ring_request {
    aiao_u64 dma_address;
    aiao_u64 allocation_bytes;
    aiao_u64 period_bytes;
    aiao_u64 period_count;
    aiao_u32 kind;
};

struct aiao_ring_plan {
    aiao_u32 tx_buff_saddr;
    aiao_u32 tx_buff_size;
    aiao_u32 tx_buff_wptr;
    aiao_u32 tx_buff_rptr;
    aiao_u32 tx_buff_alempty_th;
    aiao_u32 tx_trans_size;
};

int aiao_plan_external_tx_ring(const struct aiao_ring_request *request,
                              struct aiao_ring_plan *plan);

#endif
