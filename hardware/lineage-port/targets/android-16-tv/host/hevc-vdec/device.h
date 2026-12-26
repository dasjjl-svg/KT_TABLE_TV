#pragma once
// CT1105-SB / HiVDHV400R003 continuous HEVC decoding.
#include "ct1105_io.h"
#include <linux/dma-buf.h>
#include <linux/dma-heap.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <time.h>
#include <fcntl.h>
#include <unistd.h>
#include <cerrno>
#include <cstdio>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <memory>
#include <vector>
#include <stdexcept>
namespace ct1105_vdh {
static_assert(sizeof(ct1105_vdec_frame_req) == 1496);
static_assert(sizeof(ct1105_vdec_aux_io) == 16);
[[noreturn]] static void fail(const char *msg) { throw std::runtime_error(msg); }
static void demand(bool ok, const char *msg) {
    if (!ok) fail(msg);
}
struct Handle {
    int fd;
    explicit Handle(int fd) : fd(fd) {
        if (fd < 0) fail("open");
    }
    Handle(const Handle &) = delete;
    Handle &operator=(const Handle &) = delete;
    ~Handle() { close(fd); }
};
static int alloc(size_t n) {
    Handle heap(open("/dev/dma_heap/linux,cma@20000000", O_RDWR | O_CLOEXEC));
    dma_heap_allocation_data a{};
    a.len = n;
    a.fd_flags = O_RDWR | O_CLOEXEC;
    if (ioctl(heap.fd, DMA_HEAP_IOCTL_ALLOC, &a)) fail("CMA allocation");
    return a.fd;
}
struct Buffer : Handle {
    size_t n;
    uint8_t *data;
    explicit Buffer(size_t n) : Handle(alloc(n)), n(n) {
        data = (uint8_t *)mmap(nullptr, n, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
        if (data == MAP_FAILED) fail("mmap");
    }
    ~Buffer() { munmap(data, n); }
    void sync(uint64_t flags) {
        dma_buf_sync s{flags};
        if (ioctl(fd, DMA_BUF_IOCTL_SYNC, &s)) fail("dma-buf sync");
    }
    void fill(uint8_t v) {
        sync(DMA_BUF_SYNC_START | DMA_BUF_SYNC_WRITE);
        memset(data, v, n);
        sync(DMA_BUF_SYNC_END | DMA_BUF_SYNC_WRITE);
    }
};
struct Decoder : Handle {
    Decoder() : Handle(open("/dev/ct1105-vdec", O_RDWR | O_CLOEXEC)) {
        ct1105_vdec_caps c{};
        if (ioctl(fd, CT1105_VDEC_IOC_GET_CAPS, &c)) fail("GET_CAPS");
        demand(c.hw_version == 0x04000003 && (c.supported_stds_mask & (1u << 13)) &&
                   c.tile_width_align == 256 && c.tile_height_align == 64 &&
                   c.halmem_bytes == HALMEM_TOTAL_BYTES && c.max_slices == 136,
               "Unexpected kernel ABI");
    }
    void init() {
        uint32_t flags = 0;
        demand(!ioctl(fd, CT1105_VDEC_IOC_GET_FEATURES, &flags) &&
                   (flags & CT1105_VDEC_FEATURE_HEVC_CONTINUOUS),
               "driver lacks HEVC continuous mode");
        if (ioctl(fd, CT1105_VDEC_IOC_ALLOC_CTX)) fail("ALLOC_CTX");
    }
    void aux(bool write, uint32_t id, void *ptr, uint32_t length) {
        ct1105_vdec_aux_io io{id, length, (uintptr_t)ptr};
        if (ioctl(fd, write ? CT1105_VDEC_IOC_WRITE_AUX : CT1105_VDEC_IOC_READ_AUX, &io)) fail("AUX");
    }
    void detile(Buffer &src, Buffer &dst, unsigned w, unsigned h) {
        unsigned stride = (w + 255) & ~255u, uv = stride * ((h + 63) & ~63u);
        demand(src.n >= uv * 3 / 2 && dst.n >= w * h * 3 / 2, "detile bounds");
        ct1105_vdec_detile_req r{src.fd, dst.fd, w, h, 0, uv, stride, 0, w * h, w};
        if (ioctl(fd, CT1105_VDEC_IOC_DETILE_NV21, &r)) fail("DETILE_NV21");
    }
};
[[maybe_unused]] static void probe(Decoder &d) {
    unsigned w = 1920, h = 1080, uv = 2048 * 1088;
    Buffer in(uv * 3 / 2), out(w * h * 3 / 2);
    in.sync(DMA_BUF_SYNC_START | DMA_BUF_SYNC_WRITE);
    memset(in.data, 57, uv);
    for (size_t i = uv; i < in.n; i += 2) {
        in.data[i] = 155;
        in.data[i + 1] = 77;
    }
    in.sync(DMA_BUF_SYNC_END | DMA_BUF_SYNC_WRITE);
    d.detile(in, out, w, h);
    out.sync(DMA_BUF_SYNC_START | DMA_BUF_SYNC_READ);
    for (size_t i = 0; i < out.n; i++)
        demand(out.data[i] == (i < w * h ? 57 : (i % 2 ? 155 : 77)), "detile mismatch");
    out.sync(DMA_BUF_SYNC_END | DMA_BUF_SYNC_READ);
    printf("CMA + detile 1920x1080 NV12 checked %zu bytes\n", out.n);
}

}  // namespace ct1105_vdh
