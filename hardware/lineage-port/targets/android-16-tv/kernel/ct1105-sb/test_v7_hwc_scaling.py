"""Exercise the HWC atomic geometry and error paths with a recording DRM implementation."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

SOURCE = Path(__file__).with_name("build_ct1105_v7_hals.sh")

PRELUDE = r"""
#include <cassert>
#include <cstdint>
#include <map>
#include <memory>
#include <optional>
#include <tuple>
#include <unistd.h>
#define ALOGE(...) ((void)0)
namespace android::base {
struct unique_fd { int value; unique_fd(int fd=-1): value(fd) {} int get() const { return value; } };
using borrowed_fd = unique_fd;
}
using Fd = android::base::unique_fd;
namespace HWC3 { enum class Error { None, BadParameter, BadConfig, NoResources }; }
struct drmModeModeInfo { int hdisplay=1920, vdisplay=1080, flags=0; };
struct drmModeCrtc { int mode_valid=1; drmModeModeInfo mode; };
struct drmModeConnector { int connector_type=1, connection=1, count_modes=1; };
constexpr int DRM_MODE_FLAG_INTERLACE=16, DRM_MODE_CONNECTOR_HDMIA=1, DRM_MODE_CONNECTED=1;
drmModeCrtc current;
drmModeConnector connector;
drmModeCrtc* drmModeGetCrtc(int, int) { return &current; }
drmModeConnector* drmModeGetConnectorCurrent(int, int) { return &connector; }
void drmModeFreeCrtc(drmModeCrtc*) {}
void drmModeFreeConnector(drmModeConnector*) {}
template<typename T> uint64_t addressAsUint(T* p) { return reinterpret_cast<uintptr_t>(p); }
enum Property { crtc, fb, dx, dy, dw, dh, sx, sy, sw, sh, inFence, outFence };
struct Object {
    int id;
    int getId() const { return id; }
    bool isPrimary() const { return id == 1; }
#define PROP(method, value) Property get##method##Property() const { return value; }
    PROP(Crtc,crtc) PROP(Fb,fb) PROP(CrtcX,dx) PROP(CrtcY,dy) PROP(CrtcW,dw) PROP(CrtcH,dh)
    PROP(SrcX,sx) PROP(SrcY,sy) PROP(SrcW,sw) PROP(SrcH,sh) PROP(InFence,inFence) PROP(OutFence,outFence)
};
struct DrmAtomicRequest {
    using Map = std::map<std::pair<int,Property>,uint64_t>;
    Map state;
    static inline Map displayed, tested;
    static inline int tests=0, commits=0;
    static inline bool canTest=true, canCommit=true, canSet=true;
    static auto create() { return std::make_unique<DrmAtomicRequest>(); }
    bool Set(int o,Property p,uint64_t v) { state[{o,p}]=v; return canSet; }
    bool Test(Fd) { ++tests; tested=state; return canTest; }
    bool Commit(Fd) { ++commits; if (canCommit) displayed=state; return canCommit; }
};
struct DrmBuffer {
    uint32_t mWidth, mHeight;
    bool mLinearNonsecureRgb = true;
    std::optional<uint32_t> mDrmFramebuffer=17;
};
struct DrmVideoOverlay {
    std::shared_ptr<DrmBuffer> buffer;
    Fd waitSyncFd;
    int srcX=0,srcY=0,srcW=0,srcH=0,dstX=0,dstY=0,dstW=0,dstH=0;
};
struct DrmDisplay {
    Object primary{1}, video{2}, output{3}, conn{65};
    Object *mPlane=&primary,*mVideoPlane=&video,*mCrtc=&output,*mConnector=&conn;
    bool mSupportsScaledClient=false;
    std::shared_ptr<DrmBuffer> mPreviousBuffer,mPreviousVideoBuffer;
    bool isConnected() const { return true; }
    bool setPrimary(DrmAtomicRequest&, const DrmBuffer&, uint32_t,uint32_t) const;
    bool setVideoOff(DrmAtomicRequest&) const;
    std::optional<drmModeModeInfo> scaledOutputMode(Fd) const;
    void probeScaledClient(Fd,const DrmBuffer&);
    std::tuple<HWC3::Error,Fd> flush(Fd,Fd,const std::shared_ptr<DrmBuffer>&,const DrmVideoOverlay*,bool);
};
"""

CASES = r"""
int main() {
    using K = DrmAtomicRequest;
    using E = HWC3::Error;
    DrmDisplay display;
    auto native=std::make_shared<DrmBuffer>(DrmBuffer{1920,1080});
    auto scaled=std::make_shared<DrmBuffer>(DrmBuffer{1280,720});
    auto submit=[&](auto fb, bool scale) { return std::get<0>(display.flush(3,4,fb,nullptr,scale)); };
    assert(submit(native,false)==E::None && K::tests==0 && K::commits==1);
    const auto nativeFrame=K::displayed;
    assert(nativeFrame.at({1,dw})==1920 && nativeFrame.at({1,sw})==(1920u<<16));
    K::canTest=false;
    display.probeScaledClient(3,*scaled);
    assert(!display.mSupportsScaledClient && K::commits==1);
    assert(submit(scaled,true)==E::BadParameter && K::displayed==nativeFrame);
    K::canTest=true;
    connector.count_modes=2;
    display.probeScaledClient(3,*scaled);
    assert(!display.mSupportsScaledClient);
    connector.count_modes=1;
    display.probeScaledClient(3,*scaled);
    assert(display.mSupportsScaledClient && K::commits==1);
    assert(submit(scaled,true)==E::None);
    assert(K::tested.at({1,sw})==(1280u<<16) && K::tested.at({1,sh})==(720u<<16));
    assert(K::tested.at({1,dw})==1920 && K::tested.at({1,dh})==1080);
    assert(!K::tested.count({1,inFence}) && !K::tested.count({3,outFence}));
    assert(K::tested.at({2,fb})==0 && K::displayed.at({1,inFence})==4);
    const auto scanned=K::displayed;
    const int before=K::commits;
    scaled->mLinearNonsecureRgb=false;
    assert(submit(scaled,true)==E::BadParameter);
    scaled->mLinearNonsecureRgb=true;
    scaled->mWidth=1279;
    assert(submit(scaled,true)==E::BadParameter);
    scaled->mWidth=1280;
    current.mode.flags=DRM_MODE_FLAG_INTERLACE;
    assert(submit(scaled,true)==E::BadConfig);
    current.mode.flags=0;
    K::canTest=false;
    assert(submit(scaled,true)==E::NoResources && K::commits==before);
    K::canTest=true; K::canSet=false;
    assert(submit(scaled,true)==E::NoResources && K::commits==before);
    K::canSet=true; K::canCommit=false;
    assert(submit(scaled,true)==E::NoResources && K::displayed==scanned);
    K::canCommit=true;
    assert(submit(scaled,false)==E::BadParameter);
    assert(submit(native,false)==E::None && K::displayed.at({1,sw})==(1920u<<16));
}
"""


class ScaledClientContracts(unittest.TestCase):
    def test_atomic_geometry_and_rollback(self):
        src = SOURCE.read_text()
        start = src.index("bool DrmDisplay::setPrimary(")
        end = src.index("bool DrmDisplay::onConnect(", start)
        compiler = shutil.which("c++")
        self.assertIsNotNone(compiler, "host C++17 compiler required")
        with tempfile.TemporaryDirectory() as temp:
            cpp = Path(temp) / "atomic.cpp"
            exe = Path(temp) / "atomic"
            cpp.write_text(PRELUDE + src[start:end] + CASES)
            subprocess.run([compiler, "-std=c++17", str(cpp), "-o", str(exe)], check=True)
            subprocess.run([exe], check=True)


if __name__ == "__main__":
    unittest.main()
