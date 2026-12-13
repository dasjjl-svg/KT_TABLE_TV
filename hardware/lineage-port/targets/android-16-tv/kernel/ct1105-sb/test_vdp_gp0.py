from pathlib import Path
import subprocess
import tempfile
import unittest


class Gp0FixedScaleTests(unittest.TestCase):
    def test_filter_framebuffer_and_atomic_register_transitions(self):
        driver = (Path(__file__).parent / "drivers/drm_ct1105_vdp.c").read_text()

        def part(start, end):
            return driver[driver.index(start):driver.index(end, driver.index(start))]

        kernel = (
            part("#define VDP_GP0_CTRL", "/* VDP CBM") +
            part("#define VDP_CBM_BKG1", "/* VDP DHD0") +
            part("#define VDP_V0_CTRL", "/* VDP VP0") +
            part("#define VDP_VP0_CTRL", "/* VDP G0") +
            part("#define VDP_G0_CTRL", "/* VDP GP0") +
            part("#define VDP_STRIDE_ALIGN", "#define VDP_VBLANK_NS") +
            part("#define GP0_HORIZONTAL_BYTES", "static bool gp0_720p;") +
            part("static void ct1105_gp0_linear_filter", "static inline struct ct1105_vdp_device") +
            part("static inline u32 vdp_pack_reso", "/* ---------- Primary Plane") +
            part("static int ct1105_vdp_g0_atomic_check", "static const struct drm_plane_helper_funcs") +
            part("static void ct1105_vdp_crtc_atomic_flush", "static void ct1105_vdp_crtc_atomic_enable")
        )
        stubs = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include <errno.h>
typedef uint8_t u8;
typedef uint16_t u16, __le16;
typedef uint32_t u32;
typedef uint64_t u64, dma_addr_t;
#define U32_MAX UINT32_MAX
#define BIT(n) (UINT32_C(1) << (n))
#define GENMASK(h,l) ((U32_MAX >> (31-(h))) & (U32_MAX << (l)))
#define lower_32_bits(v) ((u32)(v))
#define cpu_to_le16(v) (v)
#define IS_ALIGNED(n,a) (((n) & ((a)-1)) == 0)
#define ALIGN_DOWN(n,a) ((n) & ~((u64)(a)-1))
#define BUILD_BUG_ON(expr) _Static_assert(!(expr), #expr)
#define ARRAY_SIZE(a) (sizeof(a)/sizeof((a)[0]))
#define max(x,y) ((x) > (y) ? (x) : (y))
#define spin_lock_irqsave(l,f) ((f)=0)
#define spin_unlock_irqrestore(l,f) ((void)(f))
#define spin_lock_irq(...) ((void)0)
#define spin_unlock_irq(...) ((void)0)
#define drm_crtc_vblank_get(c) 0
#define drm_crtc_arm_vblank_event(c,e) ((void)0)
#define drm_crtc_send_vblank_event(c,e) ((void)0)
#define dsb(kind) ((void)0)
#define dma_wmb() (barrier_at = nwrite)
#define DRM_FORMAT_ABGR8888 1
#define DRM_FORMAT_XBGR8888 2
#define DRM_FORMAT_ARGB8888 3
#define DRM_FORMAT_XRGB8888 4
#define DRM_FORMAT_RGB565 5
#define DRM_FORMAT_MOD_LINEAR 0
#define DRM_MODE_FB_INTERLACED 1
#define DRM_MODE_ROTATE_0 1
#define DRM_MODE_FLAG_INTERLACE 16
#define DRM_MODE_FLAG_DBLSCAN 32
#define DRM_PLANE_NO_SCALING 65536
struct drm_rect { int x1, y1, x2, y2; };
#define drm_rect_width(r) ((r)->x2-(r)->x1)
#define drm_rect_height(r) ((r)->y2-(r)->y1)
struct drm_display_mode { u32 hdisplay, vdisplay, flags; };
struct drm_pending_vblank_event;
struct drm_crtc_state { struct drm_display_mode adjusted_mode; struct drm_pending_vblank_event *event; };
struct drm_crtc { struct drm_crtc_state *state; struct ct1105_vdp_device *dev; };
struct format { u32 format, cpp[1]; };
struct drm_framebuffer {
    u32 width, height, flags, pitches[1], offsets[1];
    u64 modifier;
    struct format *format;
};
struct drm_plane_state {
    struct drm_crtc *crtc;
    struct drm_framebuffer *fb;
    u32 rotation, src_x, src_y, src_w, src_h, crtc_w, crtc_h;
    int crtc_x, crtc_y;
    bool visible;
    struct drm_rect src, dst;
};
struct drm_gem_dma_object { u64 dma_addr; struct {u64 size;} base; };
struct ct1105_vdp_device {
    u8 *regs;
    bool gp0_scaled, gp0_filter_ready, dhd0_hw_active, g0_enabled, g0_has_alpha, g0_dirty, v0_enabled, v0_dirty;
    u32 gp0_saved[9];
    u64 gp0_filter_dma;
};
struct drm_atomic_state { struct drm_plane_state *p; };
struct drm_plane { struct ct1105_vdp_device *dev; };
#define to_ct1105_vdp(p) (p)
#define drm_atomic_get_new_plane_state(a,plane) ((a)->p)
#define drm_atomic_get_new_crtc_state(a,c) ((c)->state)
static struct drm_gem_dma_object obj;
#define drm_fb_dma_get_gem_obj(fb,p) (&obj)
#define drm_fb_dma_get_gem_addr(fb,ps,p) (obj.dma_addr+(fb)->offsets[0])
static int drm_atomic_helper_check_plane_state(struct drm_plane_state *p,
        struct drm_crtc_state *c, int minscale, int maxscale, bool pos, bool disabled)
{
    (void)c; (void)pos; (void)disabled;
    u32 h = p->src_w/p->crtc_w, v = p->src_h/p->crtc_h;
    return h >= (u32)minscale && v >= (u32)minscale &&
           h <= (u32)maxscale && v <= (u32)maxscale ? 0 : -EINVAL;
}
static u32 words[0xc000/4], nwrite, barrier_at;
static struct { u32 reg, value; } trace[512];
static u32 readl(void *addr) { return *(u32 *)addr; }
static void writel(u32 value, void *addr) {
    u32 reg = (u8 *)addr - (u8 *)words;
    assert(reg % 4 == 0 && reg < sizeof(words) && nwrite < 512);
    trace[nwrite].reg = reg;
    trace[nwrite++].value = value;
    *(u32 *)addr = value;
}
"""
        checks = r"""
#define REG(r) words[(r)/4]
static unsigned requests(void)
{
    unsigned n = 0;
    for (unsigned i = 0; i < nwrite; ++i)
        if (trace[i].reg == VDP_GP0_PARAUP) n++;
    return n;
}
int main(void)
{
    /* Deliberate poison around both banks also catches overruns into DMA padding. */
    __le16 banks[GP0_FILTER_BYTES/2 + 1];
    memset(banks, 0xaa, sizeof(banks));
    ct1105_gp0_linear_filter(banks);
    assert(banks[GP0_FILTER_BYTES/2] == 0xaaaa);
    /* Unity is 512 across all signed ten-bit taps. Test each phase, channel and tap. */
    for (unsigned dir = 0; dir < 2; dir++) {
        unsigned phases = dir ? 16 : 8, taps = dir ? 4 : 8;
        for (unsigned phase = 0; phase < phases; phase++) {
            for (unsigned chan = 0; chan < 2; chan++) {
                const u16 *row = dir ? banks + 152 + phase*8 + chan*4 :
                                       banks + chan*64 + phase*8;
                unsigned total = 0, moment = 0;
                for (unsigned t = 0; t < taps; t++) {
                    assert(row[t] <= 511);
                    if (t < taps/2-1 || t > taps/2) assert(!row[t]);
                    total += row[t];
                    moment += t*row[t];
                }
                assert(total == 512);
                assert(moment == (taps/2-1)*512 + max(1U, phase*512/phases));
            }
        }
    }
    for (unsigned i = 128; i < 152; ++i) assert(banks[i] == 0);
    for (unsigned i = 280; i < ARRAY_SIZE(banks)-1; ++i) assert(banks[i] == 0);

    struct format rgb = {DRM_FORMAT_XRGB8888, {4}};
    struct drm_framebuffer fb = {.width=1280,.height=720,.format=&rgb,.pitches={5120}};
    struct drm_crtc_state cs = {.adjusted_mode={1920,1080,0}};
    struct drm_crtc crtc = {.state=&cs};
    struct drm_plane_state p = {.crtc=&crtc,.fb=&fb,.rotation=1,.visible=true,
        .src_w=1280U<<16,.src_h=720U<<16,.crtc_w=1920,.crtc_h=1080,
        .src={0,0,1280<<16,720<<16},.dst={0,0,1920,1080}};
    struct ct1105_vdp_device vdp = {.regs=(u8*)words,.dhd0_hw_active=true,
        .gp0_filter_dma=0x21500000};
    crtc.dev=&vdp;
    struct drm_plane plane = {&vdp};
    struct drm_atomic_state commit = {&p};
    obj.dma_addr = 0x22100000;
    obj.base.size = 5120*720;
    assert(ct1105_vdp_g0_atomic_check(&plane,&commit) == -EINVAL);
    vdp.gp0_filter_ready=true;
    assert(ct1105_vdp_g0_atomic_check(&plane,&commit) == 0 && nwrite==0);
#define REJECT(field, bad) do { __typeof__(field) saved = field; (field) = bad; \
    assert(ct1105_vdp_g0_atomic_check(&plane,&commit) == -EINVAL); (field) = saved; } while(0)
    REJECT(p.src_x,1); REJECT(p.crtc_x,1); REJECT(p.rotation,2); REJECT(p.crtc_w,1919);
    REJECT(fb.width,1281); REJECT(fb.modifier,1); REJECT(cs.adjusted_mode.flags,16);
    REJECT(fb.pitches[0],5119); REJECT(fb.pitches[0],5104); REJECT(fb.pitches[0],0x10000*16);
    REJECT(obj.base.size,5120*720-1); REJECT(fb.offsets[0],1);
    REJECT(obj.dma_addr,VDP_MAX_DDR_END-16); REJECT(obj.dma_addr,0x22100001);
    REJECT(rgb.format,99);
    assert(nwrite==0);
    u32 before[ARRAY_SIZE(gp0_fields)];
    for (unsigned i=0;i<ARRAY_SIZE(gp0_fields);i++) {
        /* Existing 1:1 bypass and sentinel values for unrelated controls. */
        before[i] = 0x6a17db9e;
        REG(gp0_fields[i].reg) = before[i];
    }
    REG(VDP_GP0_HCOEFAD)=0xdead0000; REG(VDP_GP0_VCOEFAD)=0xbeef0000;
    ct1105_vdp_g0_atomic_update(&plane,&commit);
    assert(vdp.gp0_scaled && REG(VDP_G0_IRESO)==vdp_pack_reso(1280,720));
    assert(REG(VDP_G0_DLPOS)==vdp_pack_pos(1279,719) && REG(VDP_G0_VLPOS)==REG(VDP_G0_DLPOS));
    assert(REG(VDP_GP0_IRESO)==REG(VDP_G0_IRESO) && REG(VDP_GP0_ORESO)==vdp_pack_reso(1920,1080));
    assert(REG(VDP_GP0_DLPOS)==vdp_pack_pos(1919,1079));
    assert(REG(VDP_GP0_HCOEFAD)==0x21500000 && REG(VDP_GP0_VCOEFAD)==0x21500130);
    assert((REG(VDP_GP0_ZME_HSP)&0xffffff)==0xaaaaa && (REG(VDP_GP0_ZME_VSR)&0xffff)==0xaaa);
    assert((REG(VDP_GP0_ZME_HSP)&0xf7000000)==0xf7000000);
    assert((REG(VDP_GP0_ZME_VSP)&0xf7800000)==0xf1800000);
    assert((REG(VDP_GP0_CTRL)&0x3333)==0x1203);
    assert(!((REG(VDP_GP0_ZME_LTI)|REG(VDP_GP0_ZME_CTI)) & BIT(31)));
    assert(requests()==2 && trace[barrier_at].reg==VDP_GP0_PARAUP);
    assert(trace[barrier_at].value==1 && trace[barrier_at+1].value==3);
    assert(!REG(VDP_GP0_UPD) && !REG(VDP_G0_UPD)); /* flush owns both latches */
    ct1105_vdp_crtc_atomic_flush(&crtc,&commit);
    assert(trace[nwrite-2].reg==VDP_GP0_UPD && trace[nwrite-1].reg==VDP_G0_UPD);
    assert(!vdp.g0_dirty && !REG(VDP_V0_UPD) && !REG(VDP_VP0_UPD));
    ct1105_vdp_g0_atomic_update(&plane,&commit);
    assert(requests()==2);
    fb.width=1920; fb.height=1080; fb.pitches[0]=7680; obj.base.size=7680*1080;
    p.src_w=1920U<<16; p.src_h=1080U<<16; p.src.x2=p.src_w; p.src.y2=p.src_h;
    assert(ct1105_vdp_g0_atomic_check(&plane,&commit)==0);
    ct1105_vdp_g0_atomic_update(&plane,&commit);
    assert(!vdp.gp0_scaled && REG(VDP_GP0_IRESO)==vdp_pack_reso(1920,1080));
    assert(REG(VDP_G0_DLPOS)==vdp_pack_reso(1920,1080) && requests()==2);
    assert(REG(VDP_GP0_HCOEFAD)==0x21500000 && REG(VDP_GP0_VCOEFAD)==0x21500130);
    for (unsigned i=0;i<ARRAY_SIZE(gp0_fields);i++)
        assert((REG(gp0_fields[i].reg)&gp0_fields[i].mask)==(before[i]&gp0_fields[i].mask));
    ct1105_gp0_set_scaling(&vdp,true);
    ct1105_vdp_g0_atomic_disable(&plane,&commit);
    assert(REG(VDP_GP0_HCOEFAD)==0x21500000 && REG(VDP_GP0_VCOEFAD)==0x21500130);
    assert(!vdp.gp0_scaled && !vdp.g0_enabled && !(REG(VDP_G0_CTRL)&G0_CTRL_SURFACE_EN));
    assert(REG(VDP_GP0_IRESO)==vdp_pack_reso(1920,1080) && requests()==4);
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as td:
            binary = Path(td) / "test-gp0"
            subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-parameter", "-x", "c",
                            "-", "-o", str(binary)], input=stubs + kernel + checks,
                           text=True, check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    unittest.main()
