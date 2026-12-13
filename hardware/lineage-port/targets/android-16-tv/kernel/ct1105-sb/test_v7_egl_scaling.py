# SPDX-License-Identifier: Apache-2.0
"""Compile the production ring transitions against controllable GPU and KMS fences."""
from pathlib import Path
import subprocess
import unittest
import tempfile
r = Path(__file__).parent / "tools" / "egl-client"
s = (r / 'EglClientBlit.cpp').read_text()
h = (r / 'EglClientBlit.h').read_text()
def part(a,b):
    return s[s.index(a):s.index(b,s.index(a))]
prefix=r'''
#include <cassert>
#include <cerrno>
#include <cstdint>
#include <cstdlib>
#include <cstdio>
#include <utility>
#include <fcntl.h>
#include <unistd.h>
struct AHardwareBuffer { unsigned id; };
struct native_handle_t {int data[1];};
static native_handle_t fake;
static native_handle_t* AHardwareBuffer_getNativeHandle(AHardwareBuffer*){return &fake;}
struct dma_buf_export_sync_file {unsigned flags; int fd;};
#define DMA_BUF_SYNC_READ 1
#define DMA_BUF_IOCTL_EXPORT_SYNC_FILE 2
static int ioctl(int,int,dma_buf_export_sync_file*) {return -1;}
class unique_fd {
 int v;
public:
 explicit unique_fd(int x=-1):v(x){}
 unique_fd(const unique_fd&)=delete;
 unique_fd(unique_fd&&o):v(o.v){o.v=-1;}
 unique_fd& operator=(unique_fd&&o){reset(o.v);o.v=-1;return *this;}
 ~unique_fd(){reset();}
 int get() const {return v;} bool ok() const {return v>=0;}
 void reset(int x=-1){if(v>=0)close(v);v=x;}
};
static int makeFence(int val) {
 char name[]="/tmp/blit-ring.XXXXXX"; int fd=mkstemp(name);assert(fd>=0);unlink(name);
 assert(pwrite(fd,&val,sizeof(val),0)==sizeof(val)); return fd;
}
static int fenceStatus(int fd) {int v;return pread(fd,&v,sizeof(v),0)==sizeof(v)?v:-EINVAL;}
static void signalFence(int fd) {int v=1; assert(pwrite(fd,&v,sizeof(v),0)==sizeof(v));}
static int duplicate(int fd){return fcntl(fd,F_DUPFD_CLOEXEC,0);}
static unsigned flushes;
static void glFlush(){++flushes;}
'''
body=r'''
namespace ct1105 {
constexpr unsigned kCount=3;
enum class State { Free, Drawn, Front, Retiring, Rejected };
struct Slot { State state=State::Free; uint64_t token=0; bool submitted=false; unique_fd gpu; AHardwareBuffer* output=nullptr; };
struct EglClientBlit::Impl {
  AHardwareBuffer data[3]={{0},{1},{2}}; Slot slots[3]; int front=-1,drawn=-1;
  uint64_t serial=0; bool ambiguous=false; unique_fd replacement;
  bool current(){return true;}
  void cleanup(){ }
  int draw(Slot& s,const native_handle_t*,int validate){
    if(validate==-2)return -EINVAL;
    s.gpu.reset(makeFence(validate == -3 ? 0 : 1)); s.submitted=true; return 0;
  }
  void forgetSource(Slot& s){s.gpu.reset();s.submitted=false;}
'''
body += part('    void finishRejected','    void cleanup()') + '};\n'
body += '''int EglClientBlit::create(EglClientBlit** p){auto m=new Impl;for(int i=0;i<3;i++)m->slots[i].output=&m->data[i];*p=new EglClientBlit(m);return 0;}\n'''
body += s[s.index('int EglClientBlit::render'):];
tests=r'''
int main(){
 using B=ct1105::EglClientBlit;
 B* b=nullptr; B::Frame a,z,c,d; native_handle_t h;
 assert(B::create(&b)==0);
 assert(b->render(&h,-2,&a)==-EINVAL);
 assert(!flushes);
 assert(!b->render(&h,-1,&a)); unique_fd fa(a.readyFd);
 assert(b->render(&h,-1,&z)==-EBUSY);
 assert(!b->presented(a.token,-1));
 assert(!b->render(&h,-1,&z)); unique_fd fz(z.readyFd);
 unique_fd flip(makeFence(0));
 assert(!b->presented(z.token,duplicate(flip.get())));
 assert(!b->render(&h,-1,&c)); unique_fd fc(c.readyFd);
 assert(a.output!=z.output && a.output!=c.output && z.output!=c.output);
 assert(!b->presented(c.token,-1));
 signalFence(flip.get()); // obsolete older commit fence doesn't release the current front.
 assert(b->render(&h,-1,&d)==-EAGAIN);
 assert(B::destroy(&b)==-EBUSY);
 unique_fd replace(makeFence(0));
 assert(!b->detached(duplicate(replace.get())));
 assert(B::destroy(&b)==-EBUSY);
 signalFence(replace.get());
 assert(!b->render(&h,-1,&d)); unique_fd fd(d.readyFd);
 // A reported successful yet mismatched commit must quarantine every slot.
 assert(b->presented(d.token+9,-1)==-EPROTO);
 assert(b->cancel(d.token)==-EINVAL);
 assert(b->render(&h,-1,&a)==-EBUSY);
 assert(b->detached(-1)==-EBUSY);
 assert(B::destroy(&b)==-EBUSY);
 assert(!b->detached(duplicate(replace.get())));
 assert(!b->render(&h,-1,&a)); unique_fd second(a.readyFd);
 assert(!b->cancel(a.token));
 assert(!B::destroy(&b) && !b);
 assert(B::create(&b)==0);
 assert(!b->render(&h,-3,&a)); unique_fd protectedRead(a.readyFd);
 assert(!b->cancel(a.token) && flushes == 1);
 assert(B::destroy(&b)==-EBUSY);
 assert(!b->render(&h,-1,&z)); assert(z.output!=a.output);
 unique_fd otherDraw(z.readyFd); assert(!b->cancel(z.token));
 signalFence(protectedRead.get()); assert(!B::destroy(&b));
 puts("host ring: 3 slots, delayed/missing/stale replacement, invalid token, quarantine, cancel, teardown passed");
}
'''
def verify_ring():
 with tempfile.TemporaryDirectory() as t:
    exe = Path(t)/'test'
    code = prefix+h[h.index('namespace ct1105'):]+body+tests
    subprocess.run(['c++','-std=c++17','-Wall','-Wextra','-Werror','-x','c++','-','-o',str(exe)], input=code,text=True,check=True)
    subprocess.run([str(exe)],check=True)

class EglScaling(unittest.TestCase):
    def test_output_retirement_and_rejected_gpu_read(self):
        verify_ring()

    def test_debuggable_board_profile(self):
        patch = (r / "egl-scaled-client.patch").read_text()
        start = patch.index("+bool requestEgl720()")
        end = patch.index("\n+}\n+}", start) + len("\n+}")
        policy = "\n".join(line[1:] for line in patch[start:end].splitlines())
        fixture = r"""
#include <cassert>
#include <string>
namespace android::base {
std::string device, build, setting;
bool debuggable, product;
int persistentReads;
std::string GetProperty(const char* key, const char*) {
    std::string name(key);
    if(name=="ro.product.vendor.device")return device;
    if(name=="ro.build.type")return build;
    assert(name=="persist.ct1105.egl_720p"); ++persistentReads; return setting;
}
bool GetBoolProperty(const char* key,bool) {
    if(std::string(key)=="ro.debuggable") return debuggable;
    assert(std::string(key)=="ro.vendor.ct1105.egl_720p");return product;
}
}
"""
        scenarios = r"""
int main(){
    using namespace android::base;
    for (const bool debug : {false, true}) for (const bool isCt1105 : {false, true})
    for (const bool defaultValue : {false, true}) for (const std::string buildType : {"user","userdebug","eng"})
    for (const std::string overrideValue : {"", "true", "false", "1", "yes", " TRUE ", "FALSE"}) {
        debuggable=debug; device=isCt1105?"ct1105_sb_android16":"another_board";
        build=buildType; product=defaultValue; setting=overrideValue; persistentReads=0;
        bool expected=defaultValue;
#ifdef CT1105_EGL_720P_ENGINEERING
        if(debug && setting.empty() && build=="userdebug")expected=true;
#endif
        if(debug && setting=="true")expected=true;
        if(debug && setting=="false")expected=false;
        assert(requestEgl720()==(isCt1105 && expected));
        assert(persistentReads==(isCt1105 && debug ? 1 : 0));
    }
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            for flags in ([], ["-DCT1105_EGL_720P_ENGINEERING=1"]):
                exe = Path(tmp) / "policy"
                subprocess.run(["c++", "-std=c++17", "-Wall", "-Werror", *flags, "-x", "c++", "-", "-o", exe],
                               input=fixture + policy + scenarios, text=True, check=True)
                subprocess.run([exe], check=True)

    def test_real_present_path(self):
        # Exercise the exact HWC method added to goldfish, with explicit outcomes
        # for acquire, blit, output fence export and atomic commit.
        patch = (r / "egl-scaled-client.patch").read_text()
        section = patch.split("DrmClient::presentEgl(", 1)[1].split(
            "std::optional<std::vector<uint8_t>> DrmClient::getEdid", 1
        )[0]
        method = "std::tuple<HWC3::Error, ::android::base::unique_fd> DrmClient::presentEgl(" + "\n".join(
            line[1:] for line in section.splitlines() if line.startswith(("+", " "))
        )
        program = r"""
#include <array>
#include <cassert>
#include <chrono>
#include <cstdio>
#include <fcntl.h>
#include <sys/types.h>
#include <tuple>
#include <unistd.h>
#include <vector>
#include <utility>
struct native_handle_t {};
namespace android::base {
struct unique_fd {
    int fd;
    unique_fd(int value=-1): fd(value) {}
    unique_fd(const unique_fd&) = delete;
    unique_fd(unique_fd&& other):fd(std::exchange(other.fd,-1)) {}
    ~unique_fd(){if(fd>=0)close(fd);}
    int get() const{return fd;}
};
}
namespace HWC3 { enum class Error { None, NoResources }; }
using Result = std::tuple<HWC3::Error, android::base::unique_fd>;
struct AutoWriteLock {explicit AutoWriteLock(int) {}};
namespace ct1105 {
struct EglClientBlit {
    struct Frame {int token=0; int* output=nullptr; int readyFd=-1;};
    static inline bool producer=true, writer=true;
    static inline int tests=0;
    bool hasContext=false, badDraw=false, badToken=false;
    int cancelled=0, marked=0, resultFence=-2;
    std::array<int,3> outputs{};
    int enter(){assert(!hasContext);hasContext=true;return 0;}
    void leave(){assert(hasContext);hasContext=false;}
    static bool waitReady(int,int budget){assert(budget>=0 && budget<=90);return ++tests==1?producer:writer;}
    int render(const native_handle_t*,int,Frame* f){
        assert(hasContext); if(badDraw)return -1;
        *f={9,&outputs[1],open("/dev/null",O_RDONLY)}; return 0;
    }
    int* outputAt(unsigned i){return &outputs[i];}
    void cancel(int token){assert(token==9);++cancelled;}
    int presented(int token,int fd){assert(token==9);++marked; resultFence=fd;
        if(fd>=0)close(fd);return badToken?-1:0;}
};
}
struct Screen {
    int commits=0;
    bool support=true, reject=false, noFence=false;
    bool supportsScaledClient() const {return support;}
    Result flush(int, android::base::unique_fd& ready, int fb, void* overlay, bool scale){
        assert(ready.get()>=0 && fb==101 && !overlay && !scale);++commits;
        if(reject)return {HWC3::Error::NoResources,android::base::unique_fd{}};
        return {HWC3::Error::None,android::base::unique_fd(noFence?-1:open("/dev/null",O_RDONLY))};
    }
};
struct DrmClient {
    int mDisplaysMutex=0,mFd=-1;
    bool mEglEnabled=true,mEglFront=false;
    Screen display;
    ct1105::EglClientBlit engine;
    std::vector<Screen*> mDisplays{&display};
    ct1105::EglClientBlit* mBlit=&engine;
    std::array<int,3> mBlitBuffers{100,101,102};
    Result presentEgl(const native_handle_t*, int);
};
"""
        scenarios = r"""
int main(){
    for(int i=0;i<8;i++){
        DrmClient c;
        auto& e=c.engine;auto& d=c.display;
        e.tests=0;e.producer=i!=1;e.writer=i!=2;e.badDraw=i==3;
        d.reject=i==4;d.noFence=i==5;d.support=i!=6;e.badToken=i==7;
        auto [result,fence]=c.presentEgl(nullptr,7);
        assert(!e.hasContext);
        assert((result==HWC3::Error::None)==(i==0));
        assert((fence.get()>=0)==(i==0));
        assert(d.commits==((i==0||i==4||i==5||i==7)?1:0));
        assert(e.cancelled==((i==2||i==4)?1:0));
        assert(e.marked==((i==0||i==5||i==7)?1:0));
        assert(c.mEglFront==(i==0||i==5||i==7));
    }
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "present"
            subprocess.run(["c++", "-std=c++17", "-Wall", "-Werror", "-x", "c++", "-", "-o", exe],
                           input=program + method + scenarios, text=True, check=True)
            subprocess.run([exe], check=True)


if __name__ == "__main__":
    unittest.main()
