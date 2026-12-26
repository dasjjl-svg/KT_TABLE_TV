from pathlib import Path
import subprocess
import tempfile
import unittest


class V0ZmeUnderlayTests(unittest.TestCase):
    def test_v0_128bit_coef_packer_crop_shift_and_zme2_bypass(self):
        driver = (Path(__file__).parent / "drivers/drm_ct1105_vdp.c").read_text()

        def part(start, end):
            return driver[driver.index(start):driver.index(end, driver.index(start))]

        kernel = (
            part("#define VDP_V0_CTRL", "/* VDP VP0") +
            part("#define VDP_VP0_CTRL", "/* VDP G0") +
            part("#define VDP_CBM_BKG1", "/* VDP DHD0") +
            part("#define VDP_STRIDE_ALIGN", "#define VDP_VBLANK_NS") +
            part("static inline u32 vdp_pack_reso", "static int ct1105_vdp_g0_ifmt") +
            part("/* ---------- Hardware Video Underlay Plane (V0 -> VP0) ---------- */",
                 "static const struct drm_plane_helper_funcs ct1105_vdp_v0_helper_funcs")
        )
        stubs = r"""
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef int16_t s16;
typedef uint32_t u32;
typedef uint64_t u64, dma_addr_t;
#define __iomem
struct page;
#define U32_MAX UINT32_MAX
#define BIT(n) (UINT32_C(1) << (n))
#define GENMASK(h,l) ((U32_MAX >> (31-(h))) & (U32_MAX << (l)))
#define lower_32_bits(v) ((u32)(v))
#define ALIGN_DOWN(n,a) ((n) & ~((u64)(a)-1))
#define div_u64(a,b) ((u64)(a)/(u32)(b))
#define max(x,y) ((x) > (y) ? (x) : (y))
#define spin_lock_irqsave(l,f) ((f)=0)
#define spin_unlock_irqrestore(l,f) ((void)(f))
#define dma_wmb() (barrier_at = nwrite)
#define DRM_FORMAT_NV12 0x3231564eU
#define DRM_FORMAT_NV21 0x3132564eU
#define DRM_PLANE_NO_SCALING 65536
struct drm_rect { int x1, y1, x2, y2; };
#define drm_rect_width(r) ((r)->x2-(r)->x1)
#define drm_rect_height(r) ((r)->y2-(r)->y1)
struct drm_display_mode { u32 hdisplay, vdisplay; };
struct drm_crtc_state { struct drm_display_mode adjusted_mode; };
struct drm_crtc { struct drm_crtc_state *state; };
struct format { u32 format; };
struct drm_framebuffer { u32 pitches[2], offsets[2]; struct format *format; };
struct drm_plane_state {
    struct drm_crtc *crtc;
    struct drm_framebuffer *fb;
    bool visible;
    struct drm_rect src, dst;
};
struct drm_gem_dma_object { u64 dma_addr; struct { u64 size; } base; };
struct ct1105_vdp_device {
    u8 *regs;
    int reg_lock;
    bool dhd0_hw_active, v0_enabled, v0_dirty, v0_filter_ready, v0_coef_loaded;
    u64 v0_filter_dma;
};
struct drm_atomic_state { struct drm_plane_state *p; };
struct drm_plane { struct ct1105_vdp_device *dev; };
#define to_ct1105_vdp(p) (p)
#define drm_atomic_get_new_plane_state(a,plane) ((a)->p)
#define drm_atomic_get_new_crtc_state(a,c) ((c)->state)
static struct drm_gem_dma_object y_gem, uv_gem;
#define drm_fb_dma_get_gem_obj(fb,idx) ((idx)==0 ? &y_gem : &uv_gem)
static int drm_atomic_helper_check_plane_state(struct drm_plane_state *p,
        struct drm_crtc_state *c, int minscale, int maxscale, bool pos, bool disabled)
{
    (void)p; (void)c; (void)minscale; (void)maxscale; (void)pos; (void)disabled;
    return 0;
}
static u32 words[0xc000/4], nwrite, barrier_at;
static u32 readl(void *addr) { return *(u32 *)addr; }
static void writel(u32 value, void *addr) {
    u32 reg = (u8 *)addr - (u8 *)words;
    assert(reg % 4 == 0 && reg < sizeof(words));
    nwrite++;
    *(u32 *)addr = value;
}
#define REG(r) words[(r)/4]

static s16 unpack_10bit(const u8 *burst, unsigned idx)
{
    unsigned bit_pos = idx * 10;
    unsigned byte_pos = bit_pos / 8;
    unsigned shift = bit_pos % 8;
    u32 raw = (u32)burst[byte_pos] | ((u32)burst[byte_pos + 1] << 8) |
              ((u32)burst[byte_pos + 2] << 16);
    u32 v = (raw >> shift) & 0x3ffU;
    return (v & 0x200U) ? (s16)(v | ~0x3ffU) : (s16)v;
}
"""
        checks = r"""
int main(void)
{
    u8 page[V0_FILTER_BYTES + 16];
    memset(page, 0xa5, sizeof(page));
    ct1105_v0_linear_filter(page);
    assert(page[V0_FILTER_BYTES] == 0xa5);

    struct { unsigned off, ntaps; } banks[4] = {
        {V0_HL_OFFSET, 8}, {V0_HC_OFFSET, 4}, {V0_VL_OFFSET, 6}, {V0_VC_OFFSET, 4}
    };
    for (unsigned b = 0; b < 4; b++) {
        unsigned ntaps = banks[b].ntaps;
        unsigned total_taps = ntaps * V0_ZME_PHASES;
        unsigned bursts = total_taps / 12;
        const u8 *base = page + banks[b].off;
        s16 all[8 * V0_ZME_PHASES];
        for (unsigned i = 0; i < bursts; i++) {
            /* Top 8 bits [127:120] of every 16-byte burst must be 0 */
            assert(base[i * 16 + 15] == 0);
            for (unsigned j = 0; j < 12; j++)
                all[i * 12 + j] = unpack_10bit(base + i * 16, j);
        }
        for (unsigned phase = 0; phase < V0_ZME_PHASES; phase++) {
            int sum = 0;
            unsigned center = (ntaps / 2) - 1;
            for (unsigned t = 0; t < ntaps; t++) {
                s16 val = all[phase * ntaps + t];
                assert(val >= 0 && val <= 511);
                if (t != center && t != center + 1)
                    assert(val == 0);
                sum += val;
            }
            assert(sum == 512);
        }
    }

    /* Verify 1280x720 -> 1920x1080 V0 atomic update (Laftel / SmartTube 720p) */
    struct format nv12 = {DRM_FORMAT_NV12};
    struct drm_framebuffer fb = {.pitches={1280, 1280}, .offsets={0, 1280*736}, .format=&nv12};
    struct drm_crtc_state cs = {.adjusted_mode={1920, 1080}};
    struct drm_crtc crtc = {.state=&cs};
    struct drm_plane_state ps = {
        .crtc=&crtc, .fb=&fb, .visible=true,
        .src={0, 0, 1280<<16, 720<<16}, .dst={0, 0, 1920, 1080}
    };
    struct ct1105_vdp_device vdp = {
        .regs=(u8*)words, .dhd0_hw_active=true, .v0_filter_ready=true, .v0_filter_dma=0x28400000
    };
    struct drm_plane plane = {&vdp};
    struct drm_atomic_state st = {&ps};
    y_gem.dma_addr = 0x29000000; y_gem.base.size = 1280*736*3/2;
    uv_gem = y_gem;

    /* Pre-seed V0_CTRL with dirty TILE_EN and READ_MODE bits from bootloader */
    REG(VDP_V0_CTRL) = V0_CTRL_TILE_EN | (0x5U << 12);
    assert(ct1105_vdp_v0_atomic_check(&plane, &st) == 0);
    ct1105_vdp_v0_atomic_update(&plane, &st);

    /* VDP_V0_CROP must place (src_w - 1) = 1279 (0x4ff) in bits [23:12], NOT [27:16]! */
    assert(REG(VDP_V0_CROP) == (1279U << 12));
    assert((REG(VDP_V0_DRAW_MODE) & V0_DRAW_MODE_MASK) == 0U);
    assert(REG(VDP_V0_DFPOS) == REG(VDP_V0_VFPOS) && REG(VDP_V0_DLPOS) == REG(VDP_V0_VLPOS));
    assert(REG(VDP_V0_BK) == CBM_BKG_YUV_BLACK && (REG(VDP_V0_BK_ALPHA) & 0xffU) == 0xffU);
    assert(!(REG(VDP_V0_CTRL) & (V0_CTRL_TILE_EN | V0_CTRL_READ_MODE_MASK)));
    assert((REG(VDP_V0_CTRL) & (V0_CTRL_SURFACE_EN | V0_CTRL_UVORDER_NV12 | V0_CTRL_IFIR_MODE_MASK)) ==
           (V0_CTRL_SURFACE_EN | V0_CTRL_UVORDER_NV12 | V0_CTRL_IFIR_MODE_6TAPFIR));
    assert((REG(VDP_VDM_CTRL) & VDM_CTRL_SDR_MASK) == VDM_CTRL_SDR_V0_YUV10);
    assert((REG(VDP_VDM_YUV2RGB_CTRL) & VDM_YUV2RGB_CTRL_MASK) == (VDM_YUV2RGB_EN | VDM_YUV2RGB_V0_EN));
    assert((REG(VDP_VDM_IMAP0_YUV2RGB(0)) & 0xffffU) == 1024U);
    assert((REG(VDP_VDM_IMAP0_YUV2RGB(4)) & 0xffffU) == 1024U);
    assert((REG(VDP_VDM_IMAP0_YUV2RGB(8)) & 0xffffU) == 1024U);
    assert((REG(VDP_VDM_YUV2RGB_SCALE2P) & 0x1fU) == 10U);
    assert((REG(VDP_VCVM_LMS2IPT_CTRL) & VCVM_LMS2IPT_EN) == VCVM_LMS2IPT_EN);
    assert((REG(VDP_VCVM_IMAP_LMS2IPT(0)) & 0xffffU) == 16384U);
    assert((REG(VDP_VCVM_LMS2IPT_SCALE2P) & 0x3fU) == 47U);
    assert((REG(VDP_VDM_LMS2IPT_MAX) & 0xffffU) == 0x7fffU);
    assert(VDP_MIXV0_BKG == 0xb000U && VDP_MIXV0_PRIO == 0xb008U);
    assert(VDP_MIXG0_BKG_ALPHA == 0xb204U);
    assert(VDP_CBM_BKG1 == 0xb400U && VDP_CBM_MIX1 == 0xb408U);
    assert(PERI_CRG211_VDP_CLKS_EN == 0x00727fffU);
    assert(REG(VDP_V0_HLCOEFAD) == 0x28400000U);
    assert(REG(VDP_V0_HCCOEFAD) == 0x28400100U);
    assert(REG(VDP_V0_VLCOEFAD) == 0x28400200U);
    assert(REG(VDP_V0_VCCOEFAD) == 0x28400300U);
    assert((REG(VDP_V0_PARAUP) & V0_PARAUP_ZME_ALL) == V0_PARAUP_ZME_ALL);
    assert((REG(VDP_V0_ZME_HSP) & (V0_ZME_HSP_HFIR_ORDER | V0_ZME_HSP_HLFIR_EN | V0_ZME_HSP_HCFIR_EN)) ==
           (V0_ZME_HSP_HFIR_ORDER | V0_ZME_HSP_HLFIR_EN | V0_ZME_HSP_HCFIR_EN));
    assert((REG(VDP_V0_ZME_VSP) & (V0_ZME_VSP_VLFIR_EN | V0_ZME_VSP_VCFIR_EN)) ==
           (V0_ZME_VSP_VLFIR_EN | V0_ZME_VSP_VCFIR_EN));
    assert(REG(VDP_V0_ZME2_HSP) == 0x00100000U && REG(VDP_V0_ZME2_VSR) == 0x00001000U);
    assert(ct1105_vdp_v0_formats[0] == DRM_FORMAT_NV12 && v0_filter_page == NULL);

    /*
     * Verify CHZZK Back mini-player 4.0x downscale:
     * 1920x1080 -> [1408, 778, 1888, 1048] (480x270) must enable 1/2 vertical
     * DMA pre-decimation (ver_draw=1 -> V0_DRAW_MODE=0x5, zme_in_h=540, vratio=2.0x)
     * and clip DFPOS..DLPOS strictly to [1408, 778]..[1887, 1047].
     */
    struct drm_framebuffer fb1080 = {.pitches={1920, 1920}, .offsets={0, 1920*1088}, .format=&nv12};
    y_gem.base.size = 1920*1088*3/2;
    uv_gem = y_gem;
    ps.fb = &fb1080;
    ps.src = (struct drm_rect){0, 0, 1920<<16, 1080<<16};
    ps.dst = (struct drm_rect){1408, 778, 1888, 1048};
    REG(VDP_V0_ZME_VSP) |= V0_ZME_VSP_VTAP_REDUCE;
    assert(ct1105_vdp_v0_atomic_check(&plane, &st) == 0);
    ct1105_vdp_v0_atomic_update(&plane, &st);
    assert((REG(VDP_V0_DRAW_MODE) & V0_DRAW_MODE_MASK) == 0x5U);
    assert(REG(VDP_V0_IRESO) == (((540U - 1U) << 12) | (1920U - 1U)));
    assert(REG(VDP_V0_ORESO) == (((270U - 1U) << 12) | (480U - 1U)));
    assert((REG(VDP_V0_ZME_VSR) & 0xffffU) == 0x2000U);
    assert(!(REG(VDP_V0_ZME_VSP) & V0_ZME_VSP_VTAP_REDUCE));
    assert(REG(VDP_V0_DFPOS) == ((778U << 12) | 1408U));
    assert(REG(VDP_V0_DLPOS) == ((1047U << 12) | 1887U));
    assert(REG(VDP_V0_VFPOS) == REG(VDP_V0_DFPOS));
    assert(REG(VDP_V0_VLPOS) == REG(VDP_V0_DLPOS));

    /* Verify non-16-byte-aligned horizontal crop (src_x=8 -> crop_x=8) */
    ps.src = (struct drm_rect){8<<16, 0, 1912<<16, 1080<<16};
    ps.dst = (struct drm_rect){0, 0, 1904, 1080};
    ct1105_vdp_v0_atomic_update(&plane, &st);
    assert((REG(VDP_V0_DRAW_MODE) & V0_DRAW_MODE_MASK) == 0U);
    assert(REG(VDP_V0_IRESO) == (((1080U - 1U) << 12) | (8U + 1904U - 1U)));
    assert(REG(VDP_V0_CROP) == (((8U + 1904U - 1U) << 12) | 8U));

    ct1105_vdp_v0_atomic_disable(&plane, &st);
    assert(!vdp.v0_enabled && !(REG(VDP_V0_CTRL) & V0_CTRL_SURFACE_EN));
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as td:
            binary = Path(td) / "test-v0-zme"
            subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                            "-Wno-unused-parameter", "-x", "c", "-", "-o", str(binary)],
                           input=stubs + kernel + checks, text=True, check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    unittest.main()
