// Static AArch64 helper. No path, command line, daemon, network or listener.
// Consume one private connected Unix socket and one bounded memfd from parent.
#include "dav1d_wire.h"
#include <stdatomic.h>
#include <dav1d/dav1d.h>
#include <string.h>
#ifdef __ANDROID__
#include <sys/prctl.h>
#endif

static int push(Dav1dContext *ctx, const uint8_t *input, const Av1dMsg *m) {
    if (!av1d_valid_input(m->index, m->pts, m->size)) return -EINVAL;
    // dav1d may keep a reference after send returns. Never lend it the IPC slot.
    Dav1dData data = {0};
    uint8_t *buf = dav1d_data_create(&data, m->size);
    if (!buf) return -ENOMEM;
    memcpy(buf, input, m->size);
    data.m.timestamp = m->pts;
    data.m.offset = (int64_t)m->index;
    int rc = dav1d_send_data(ctx, &data);
    if (rc) dav1d_data_unref(&data);
    return rc;
}

// dav1d allocates on the main thread, but may release on any decode
// thread. Keep the last returned picture referenced across the IPC boundary.
typedef struct Pool {
    uint8_t *base;
    atomic_uint busy;
    Dav1dPicture borrowed;
} Pool;
_Static_assert(AV1D_SLOTS <= 32 && DAV1D_PICTURE_ALIGNMENT == 64, "pool layout");

static int allocate_slot(Dav1dPicture *pic, void *cookie) {
    Pool *pool = cookie;
    unsigned w = pic->p.w, h = pic->p.h;
    if (!w || !h || w > AV1D_MAX_WIDTH || h > AV1D_MAX_HEIGHT ||
        pic->p.bpc != 8 || pic->p.layout != DAV1D_PIXEL_LAYOUT_I420) return -ENOTSUP;
    unsigned stride = av1d_stride(w), uv_stride = av1d_uv_stride(w);
    unsigned ph = (h+127u) & ~127u;
    if (stride * ph + 64 > AV1D_Y_CAP || uv_stride * (ph / 2) + 64 > AV1D_UV_CAP)
        return -ENOTSUP;
    unsigned busy = atomic_load_explicit(&pool->busy, memory_order_acquire);
    for (unsigned i = 0; i < AV1D_SLOTS; ++i) {
        unsigned bit = 1u << i;
        if (busy & bit) continue;
        if (atomic_fetch_or_explicit(&pool->busy, bit, memory_order_acq_rel) & bit) continue;
        uint8_t *y = pool->base + AV1D_SLOT_SIZE*i;
        pic->allocator_data = y;
        pic->data[0] = y;
        pic->data[1] = y + AV1D_Y_CAP;
        pic->data[2] = y + AV1D_Y_CAP + AV1D_UV_CAP;
        pic->stride[0] = stride;
        pic->stride[1] = uv_stride;
        return 0;
    }
    return -ENOMEM;
}

static void release_slot(Dav1dPicture *pic, void *cookie) {
    Pool *pool = cookie;
    unsigned i = ((uint8_t *)pic->allocator_data - pool->base) / AV1D_SLOT_SIZE;
    if (i < AV1D_SLOTS) atomic_fetch_and_explicit(&pool->busy, ~(1u << i), memory_order_release);
}

static int export_picture(const Dav1dPicture *p, Pool *pool, Av1dMsg *m) {
    const unsigned w = p->p.w, h = p->p.h;
    const uintptr_t offset = (uintptr_t)p->data[0] - (uintptr_t)pool->base;
    if (!av1d_valid_size(w, h) || !p->seq_hdr || offset >= AV1D_OUTPUT ||
        offset % AV1D_SLOT_SIZE || p->data[1] != pool->base + offset + AV1D_Y_CAP ||
        p->data[2] != pool->base + offset + AV1D_Y_CAP + AV1D_UV_CAP ||
        p->p.bpc != 8 || p->p.layout != DAV1D_PIXEL_LAYOUT_I420 ||
        p->stride[0] != av1d_stride(w) || p->stride[1] != av1d_uv_stride(w) ||
        p->m.offset < 0 || p->m.timestamp == INT64_MIN) return -ENOTSUP;
    m->slot = offset / AV1D_SLOT_SIZE;
    m->width = w;
    m->stride = av1d_stride(w);
    m->height = h;
    m->size = w * h * 3 / 2;
    m->pts = p->m.timestamp;
    m->index = (uint64_t)p->m.offset;
    m->primaries = p->seq_hdr->pri;
    m->transfer = p->seq_hdr->trc;
    m->coeffs = p->seq_hdr->mtrx;
    m->fullRange = p->seq_hdr->color_range;
    return 0;
}

static int request(Dav1dContext **ctx, const uint8_t *in, Pool *pool, Av1dMsg *m) {
    if (pool->borrowed.data[0]) dav1d_picture_unref(&pool->borrowed);
    if (!*ctx) {
        if (m->op != AV1D_OPEN || m->delay < 1 || m->delay > 4) return -EINVAL;
        Dav1dSettings s;
        dav1d_default_settings(&s);
        s.n_threads = 4;
        s.max_frame_delay = (int)m->delay;
        s.frame_size_limit = AV1D_MAX_WIDTH * AV1D_MAX_HEIGHT;
        s.logger.callback = NULL;
        s.allocator.cookie = pool;
        s.allocator.alloc_picture_callback = allocate_slot;
        s.allocator.release_picture_callback = release_slot;
        return dav1d_open(ctx, &s);
    }
    switch (m->op) {
    case AV1D_PUSH: return push(*ctx, in, m);
    case AV1D_RECEIVE: {
        int rc = dav1d_get_picture(*ctx, &pool->borrowed);
        if (rc) return rc;
        return export_picture(&pool->borrowed, pool, m);
    }
    case AV1D_FLUSH:
        dav1d_flush(*ctx);
        return 0;
    default: return -EINVAL;
    }
}

int main(void) {
    int type = 0;
    socklen_t len = sizeof(type);
    struct stat st;
    if (getsockopt(AV1D_SOCKET, SOL_SOCKET, SO_TYPE, &type, &len) ||
        type != AV1D_SOCKET_TYPE || fstat(AV1D_MEMORY, &st) || !S_ISREG(st.st_mode) ||
        st.st_size != AV1D_TOTAL || getuid() != geteuid() || getgid() != getegid()) return 2;
#ifdef __ANDROID__
    close(AV1D_EXE);
    struct ucred peer;
    len = sizeof(peer);
    if (getsockopt(AV1D_SOCKET, SOL_SOCKET, SO_PEERCRED, &peer, &len) ||
        len != sizeof(peer) || peer.uid != geteuid() || peer.pid != getppid() ||
        fcntl(AV1D_MEMORY, F_GET_SEALS) != AV1D_SEALS ||
        prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0)) return 3;
#endif
    const uint8_t *in = mmap(NULL, AV1D_INPUT, PROT_READ, MAP_SHARED, AV1D_MEMORY, 0);
    uint8_t *out = mmap(NULL, AV1D_OUTPUT, PROT_READ | PROT_WRITE,
                        MAP_SHARED, AV1D_MEMORY, AV1D_INPUT);
    close(AV1D_MEMORY);
    if (in == MAP_FAILED || out == MAP_FAILED) return 4;
    Pool pool = {.base = out};
    atomic_init(&pool.busy, 0);
    Dav1dContext *ctx = NULL;
    uint32_t seq = 0;
    for (;;) {
        Av1dMsg msg;
        if (av1d_transfer(AV1D_SOCKET, 0, &msg, -1)) break;
        if (msg.magic != AV1D_MAGIC || msg.version != AV1D_VERSION ||
            msg.seq != ++seq || msg.slot || msg.rc) break;
        msg.rc = request(&ctx, in, &pool, &msg);
        if (av1d_transfer(AV1D_SOCKET, 1, &msg, av1d_now_ms()+AV1D_TIMEOUT_MS)) break;
        if (msg.rc && msg.rc != -EAGAIN) break;
    }
    if (pool.borrowed.data[0]) dav1d_picture_unref(&pool.borrowed);
    if (ctx) dav1d_close(&ctx);
    munmap((void *)in, AV1D_INPUT);
    munmap(out, AV1D_OUTPUT);
    close(AV1D_SOCKET);
    return 0;
}
