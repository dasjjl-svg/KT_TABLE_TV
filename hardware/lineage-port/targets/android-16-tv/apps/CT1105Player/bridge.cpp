#include <android/hardware_buffer.h>
#include <android/log.h>
#include <android/native_window_jni.h>
#include <android/surface_control_jni.h>
#include <android/sync.h>
#include <media/NdkImageReader.h>
#include <time.h>
#include <poll.h>
#include <unistd.h>
#include <sys/resource.h>
#include <chrono>
#include <atomic>
#include <condition_variable>
#include <deque>
#include <memory>
#include <mutex>
#include <thread>
#include "stats.h"

#define JNI_METHOD(n) extern "C" JNIEXPORT n JNICALL
#define FN(name) Java_org_ct1105_media3_FrameBridge_##name
#define LOG(...) __android_log_print(ANDROID_LOG_INFO,"WebCheck",__VA_ARGS__)
static int64_t now(){
    timespec t{}; clock_gettime(CLOCK_MONOTONIC,&t);
    return static_cast<int64_t>(t.tv_sec)*1000000000+t.tv_nsec;
}
// This playback-only test uses one active session. Image callbacks never dereference a
// user pointer. A late notification can only prompt a harmless empty-queue check.
static std::mutex signalLock;
static std::condition_variable condition;
static uint64_t generation=0;
static void signalWorker(){
    {std::lock_guard lock(signalLock);++generation;}
    condition.notify_all();
}
struct Bridge;
using Ptr=std::shared_ptr<Bridge>;
static std::mutex activeLock;
static Ptr active;
static Ptr current(){std::lock_guard lock(activeLock); return active;}
struct Ticket { Ptr session; int idx; AImage* image; };
struct Bridge : std::enable_shared_from_this<Bridge> {
    AImageReader *reader=nullptr;
    ASurfaceControl *child=nullptr;
    std::thread worker;
    std::atomic<bool> stop{false};
    std::mutex lock;
    Records r;
    std::deque<std::pair<int,int>> pending;
    int width=0,height=0,capacity=0;
    bool timeline=false;
    ~Bridge(){
        for(auto entry:pending) close(entry.second);
        if(reader) AImageReader_delete(reader);
    }
    void fail(const char* where,int code){
        std::lock_guard hold(lock);
        if(r.error.empty()){r.status=code;r.error=where;LOG("BRIDGE ERROR %s %d",where,code);}
    }
    void collect(){
        while(!pending.empty()){
            auto [idx,fd]=pending.front();
            pollfd p{fd,POLLIN,0};
            int rc=poll(&p,1,0);
            if(rc==0 || (rc<0&&errno==EINTR))break;
            int64_t stamp=0;
            if(rc>0 && (p.revents&POLLIN)){
                auto *info=sync_file_info(fd);
                if(info){
                    auto *f=sync_get_fence_info(info);
                    if(info->status>0)for(uint32_t j=0;j<info->num_fences;j++){
                        if(f[j].status>0)stamp=std::max(stamp,static_cast<int64_t>(f[j].timestamp_ns));
                    }
                    sync_file_info_free(info);
                }
            }
            if(!stamp)r.badFence++;
            if(idx<Records::limit)r.f[idx].presented=stamp;
            close(fd);pending.pop_front();
        }
    }
    static void complete(void* context, ASurfaceTransactionStats* stats) {
        std::unique_ptr<Ticket> ticket(static_cast<Ticket*>(context));
        Bridge& s=*ticket->session;
        int64_t latched=ASurfaceTransactionStats_getLatchTime(stats);
        int fd=ASurfaceTransactionStats_getPresentFenceFd(stats);
        std::lock_guard hold(s.lock);
        int i=ticket->idx;
        if(i<Records::limit)s.r.f[i].latch=latched;
        s.r.completed++;
        if(fd>=0)s.pending.emplace_back(i,fd);else s.r.noFence++;
        // Avoid checking each incomplete fence at every callback. At most a
        // few duplicated fds are retained. The EOS drain always checks the tail.
        if(s.pending.size() >= 4)s.collect();
    }
    static void release(void* context,int fd){
        std::unique_ptr<Ticket> ticket(static_cast<Ticket*>(context));
        Bridge& s=*ticket->session;
        // Transfer the release fence to ImageReader. It must not be closed or waited on twice.
        AImage_deleteAsync(ticket->image,fd);
        {
            std::lock_guard hold(s.lock);
            if(ticket->idx<Records::limit)s.r.f[ticket->idx].released=now();
            if(fd>=0)s.r.releaseFences++;
            s.r.released++;
        }
        signalWorker();
    }
    void run(){
        // Similar priority to the Android display workers. No real-time policy.
        if(getpriority(PRIO_PROCESS,0)>-8) (void)setpriority(PRIO_PROCESS,0,-8);
        uint64_t seen=0;
        bool first=true;
        for(;;){
            std::unique_lock waiter(signalLock);
            condition.wait(waiter,[&]{return stop || generation!=seen;});
            if(stop)return;
            seen=generation;
            waiter.unlock();
            while(!stop){
                {
                    std::lock_guard hold(lock);
                    if(r.acquired-r.released>=capacity)break;
                }
                AImage* image=nullptr;
                int fence=-1;
                auto rc=AImageReader_acquireNextImageAsync(reader,&image,&fence);
                if(rc==AMEDIA_IMGREADER_NO_BUFFER_AVAILABLE)break;
                if(rc==AMEDIA_IMGREADER_MAX_IMAGES_ACQUIRED){std::lock_guard hold(lock);r.full++;break;}
                if(rc!=AMEDIA_OK||!image){fail("acquireNextImageAsync",rc);return;}
                int64_t received=now(),timestamp=0;
                // Buffer a short burst before the first latch. VideoDecoder reports READY
                // on handing off the first image and then feeds its remaining buffered frames.
                if(first){
                    first=false;
                    std::unique_lock guard(signalLock);
                    condition.wait_for(guard,std::chrono::milliseconds(195),[&]{
                        return stop || generation>seen;
                    });
                    if(stop){ AImage_deleteAsync(image,fence); return; }
                }
                AHardwareBuffer* buf=nullptr;
                int32_t ds=0;
                AImageCropRect crop{};
                int idx;
                {
                    std::lock_guard hold(lock);idx=r.acquired++;
                    r.maxHeld=std::max(r.maxHeld,r.acquired-r.released);
                    if(fence>=0)r.acquireFences++;
                }
                auto bad=[&](const char* msg,int value){
                    AImage_deleteAsync(image,fence); fail(msg,value);
                };
                if((rc=AImage_getHardwareBuffer(image,&buf))!=AMEDIA_OK || !buf){bad("getHardwareBuffer",rc);return;}
                if((rc=AImage_getTimestamp(image,&timestamp))!=AMEDIA_OK){bad("getTimestamp",rc);return;}
                if((rc=AImage_getCropRect(image,&crop))!=AMEDIA_OK){bad("getCropRect",rc);return;}
                AImage_getDataSpace(image,&ds);
                AHardwareBuffer_Desc d{};
                AHardwareBuffer_describe(buf,&d);
                if(idx==0){
                    std::lock_guard hold(lock);
                    r.flags=d.usage; r.format=d.format;r.dataSpace=ds;r.bufW=d.width;r.bufH=d.height;
                    LOG("BRIDGE input %ux%u format=%u usage=%llx crop=%d,%d,%d,%d ds=%d",d.width,d.height,d.format,
                        (unsigned long long)d.usage,crop.left,crop.top,crop.right,crop.bottom,ds);
                }
                if(!(d.usage&AHARDWAREBUFFER_USAGE_GPU_SAMPLED_IMAGE)){bad("missingGpuSampleUsage",0);return;}
                if(crop.left!=0||crop.top!=0||crop.right<=0||crop.bottom<=0||
                    crop.right>(int)d.width||crop.bottom>(int)d.height){bad("invalidCrop",0);return;}
                auto* t=ASurfaceTransaction_create();
                if(idx==0){
                    ASurfaceTransaction_setEnableBackPressure(t,child,true);
                    ASurfaceTransaction_setVisibility(t,child,ASURFACE_TRANSACTION_VISIBILITY_SHOW);
                    ASurfaceTransaction_setZOrder(t,child,1);
                    ASurfaceTransaction_setBufferTransparency(t,child,ASURFACE_TRANSACTION_TRANSPARENCY_OPAQUE);
                    ASurfaceTransaction_setCrop(t,child,ARect{0,0,crop.right,crop.bottom});
                    ASurfaceTransaction_setScale(t,child,float(width)/crop.right,float(height)/crop.bottom);
                    if(ds!=0)ASurfaceTransaction_setBufferDataSpace(t,child,static_cast<ADataSpace>(ds));
                }
                ASurfaceTransaction_setBufferWithRelease(t,child,buf,fence,
                       new Ticket{shared_from_this(),idx,image},release);
                ASurfaceTransaction_setOnComplete(t,new Ticket{shared_from_this(),idx,nullptr},complete);
                {
                    std::lock_guard hold(lock);
                    if(idx<Records::limit){
                        r.f[idx].acquired=received;r.f[idx].imageNs=timestamp;r.f[idx].sent=now();
                    }
                    r.sent++;r.highWater=std::max(r.highWater,r.sent-r.completed);
                }
                ASurfaceTransaction_apply(t);
                ASurfaceTransaction_delete(t);
            }
        }
    }
    void detach(){
        if(stop.exchange(true))return;
        if(reader) AImageReader_setImageListener(reader,nullptr);
        signalWorker();
        if(worker.joinable())worker.join();
        if(child){
            auto* t=ASurfaceTransaction_create();
            ASurfaceTransaction_setVisibility(t,child,ASURFACE_TRANSACTION_VISIBILITY_HIDE);
            ASurfaceTransaction_reparent(t,child,nullptr);
            ASurfaceTransaction_apply(t);
            ASurfaceTransaction_delete(t);
            ASurfaceControl_release(child);
            child=nullptr;
        }
    }
};

JNI_METHOD(jobject) FN(open)(JNIEnv* env,jclass,jobject parent,jint w,jint h,jint images,
                              jboolean yuv,jboolean timeline) {
    Ptr s=std::make_shared<Bridge>();
    {std::lock_guard hold(activeLock);if(active)return nullptr;active=s;}
    auto *surface=ASurfaceControl_fromJava(env,parent);
    if(!surface){s->fail("invalidParent",0);return nullptr;}
    s->child=ASurfaceControl_create(surface,"org.ct1105.av1player SurfaceView[org.ct1105.av1player/AV1Bridge]");
    ASurfaceControl_release(surface);
    if(!s->child){s->fail("createChild",0);return nullptr;}
    s->capacity=images;s->width=w;s->height=h;s->timeline=timeline;s->r.isYuv=yuv;
    int fmt=yuv?AIMAGE_FORMAT_YUV_420_888:AIMAGE_FORMAT_PRIVATE;
    uint64_t usage=AHARDWAREBUFFER_USAGE_GPU_SAMPLED_IMAGE;
    if(yuv)usage|=AHARDWAREBUFFER_USAGE_CPU_READ_RARELY;
    auto rc=AImageReader_newWithUsage(1920,1080,fmt,usage,images,&s->reader);
    if(rc!=AMEDIA_OK){s->fail("newWithUsage",rc);return nullptr;}
    AImageReader_ImageListener cb{nullptr,[](void*,AImageReader*){signalWorker();}};
    rc=AImageReader_setImageListener(s->reader,&cb);
    if(rc!=AMEDIA_OK){s->fail("setListener",rc);return nullptr;}
    ANativeWindow* window=nullptr;
    rc=AImageReader_getWindow(s->reader,&window);
    if(rc!=AMEDIA_OK||!window){s->fail("readerWindow",rc);return nullptr;}
    jobject result=ANativeWindow_toSurface(env,window);
    if(!result){s->fail("readerToSurface",0);return nullptr;}
    auto *t=ASurfaceTransaction_create();
    ASurfaceTransaction_setEnableBackPressure(t,s->child,true);
    ASurfaceTransaction_setVisibility(t,s->child,ASURFACE_TRANSACTION_VISIBILITY_HIDE);
    ASurfaceTransaction_apply(t);ASurfaceTransaction_delete(t);
    s->worker=std::thread([s]{s->run();});
    LOG("BRIDGE open fmt=%d depth=%d view=%dx%d",fmt,images,w,h);
    return result;
}
JNI_METHOD(void) FN(mark)(JNIEnv*,jclass,jlong pts,jlong target){
    Ptr s=current();if(!s)return;
    std::lock_guard hold(s->lock);
    int i=s->r.marks++;
    if(i<Records::limit){s->r.f[i].ptsUs=pts;s->r.f[i].wanted=target;}
}
JNI_METHOD(jboolean) FN(drained)(JNIEnv*,jclass,jint expected){
    Ptr s=current();if(!s)return true;
    std::lock_guard hold(s->lock);s->collect();
    return !s->r.error.empty() || s->r.marks==0 || (s->r.completed>=expected&&s->pending.empty());
}
JNI_METHOD(void) FN(detach)(JNIEnv*,jclass){
    Ptr s=current();if(s)s->detach();
}
JNI_METHOD(jboolean) FN(finished)(JNIEnv*,jclass){
    Ptr s=current();if(!s)return true;
    std::lock_guard hold(s->lock);s->collect();
    return s->r.sent==s->r.completed && s->r.sent==s->r.released && s->pending.empty();
}
JNI_METHOD(jstring) FN(result)(JNIEnv* env,jclass){
    Ptr s=current();if(!s)return env->NewStringUTF("{\"error\":\"missingBridge\"}");
    std::lock_guard hold(s->lock);s->collect();
    if(s->timeline&&!s->r.emitted){
        LOG("BRIDGE timeline index,ptsUs,requestedNs,imageNs,acquiredNs,sentNs,latchNs,presentNs,releasedNs");
        // Called after the last display fence and detach. Pace the diagnostic
        // dump to avoid exhausting the device log socket on a 1,440-row export.
        int groups=0;
        std::ostringstream o;
        for(int i=0;i<std::min(std::max(s->r.acquired,s->r.marks),Records::limit);i++){
            const Frame &f=s->r.f[i];
            o<<i<<','<<f.ptsUs<<','<<f.wanted<<','<<f.imageNs<<','<<f.acquired<<','<<f.sent<<','<<f.latch<<','<<f.presented<<','<<f.released<<';';
            if(o.tellp()>720){
                LOG("BF %s",o.str().c_str());o.str("");
                if(++groups%8==0)usleep(2000);
            }
        }
        if(o.tellp()>0)LOG("BF %s",o.str().c_str());
        usleep(8000);
        s->r.emitted=true;
    }
    return env->NewStringUTF(s->r.report().c_str());
}
JNI_METHOD(void) FN(destroy)(JNIEnv*,jclass){
    Ptr old;{std::lock_guard hold(activeLock);old=std::move(active);}if(old)old->detach();
}
