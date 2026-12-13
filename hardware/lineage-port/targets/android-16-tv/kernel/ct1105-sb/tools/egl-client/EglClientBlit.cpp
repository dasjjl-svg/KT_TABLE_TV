// SPDX-License-Identifier: Apache-2.0
#include "EglClientBlit.h"

#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <GLES2/gl2.h>
#include <GLES2/gl2ext.h>
#include <android-base/unique_fd.h>
#include <cros_gralloc_handle.h>
#include <drm_fourcc.h>
#include <errno.h>
#include <fcntl.h>
#include <hardware/gralloc.h>
#include <linux/dma-buf.h>
#include <linux/sync_file.h>
#include <sync/sync.h>
#include <sys/ioctl.h>
#include <vndk/hardware_buffer.h>

#include <chrono>
#include <condition_variable>
#include <cstring>
#include <memory>
#include <mutex>
#include <new>
#include <thread>
#include <utility>

namespace ct1105 {
using android::base::unique_fd;
namespace {
constexpr unsigned kCount = 3;
int duplicate(int fd) { return fcntl(fd, F_DUPFD_CLOEXEC, 0); }
int fenceStatus(int fd) {
    struct sync_file_info info = {};
    return ioctl(fd, SYNC_IOC_FILE_INFO, &info) == 0 ? info.status : -errno;
}
bool has(const char* list, const char* name) {
    if (!list)
        return false;
    const size_t n = strlen(name);
    for (const char* p = list; (p = strstr(p, name)); p += n)
        if ((p == list || p[-1] == ' ') && (p[n] == 0 || p[n] == ' '))
            return true;
    return false;
}
bool describe(const native_handle_t* raw, unsigned w, unsigned h, AHardwareBuffer_Desc* d) {
    constexpr int words = (sizeof(cros_gralloc_handle) - sizeof(native_handle_t)) / sizeof(int);
    if (!raw || raw->version != sizeof(native_handle_t) || raw->numFds < 1 || raw->numFds > 2 ||
        raw->numInts != words - raw->numFds)
        return false;
    const auto* p = reinterpret_cast<const cros_gralloc_handle*>(raw);
    if (p->magic != 0xABCDDCBAU || p->num_planes != 1 || p->fds[0] < 0 ||
        raw->numFds != 1 + (p->reserved_region_size != 0) || p->width != w || p->height != h ||
        p->format_modifier != DRM_FORMAT_MOD_LINEAR || p->tiling || p->offsets[0] ||
        p->droid_format != AHARDWAREBUFFER_FORMAT_R8G8B8A8_UNORM ||
        p->format != DRM_FORMAT_ABGR8888 || (p->usage & AHARDWAREBUFFER_USAGE_PROTECTED_CONTENT) ||
        p->pixel_stride < w || uint64_t(p->pixel_stride) * 4 != p->strides[0] ||
        uint64_t(p->strides[0]) * (h - 1) + 4 * w > p->sizes[0])
        return false;
    *d = {};
    d->width = w;
    d->height = h;
    d->layers = 1;
    d->format = p->droid_format;
    d->usage = p->usage;
    d->stride = p->pixel_stride;
    return true;
}
GLuint shader(GLenum kind, const char* src) {
    GLuint id = glCreateShader(kind);
    glShaderSource(id, 1, &src, nullptr);
    glCompileShader(id);
    GLint ok = 0;
    glGetShaderiv(id, GL_COMPILE_STATUS, &ok);
    if (!ok) {
        glDeleteShader(id);
        return 0;
    }
    return id;
}
enum class State { Free, Drawn, Front, Retiring, Rejected };
struct Slot {
    State state = State::Free;
    uint64_t token = 0;
    bool submitted = false;
    unique_fd gpu;
    AHardwareBuffer* output = nullptr;
    AHardwareBuffer* source = nullptr;
    EGLImageKHR destImage = EGL_NO_IMAGE_KHR, srcImage = EGL_NO_IMAGE_KHR;
    GLuint rb = 0, fbo = 0, texture = 0;
};
}  // namespace

struct EglClientBlit::Impl {
    EGLDisplay display = EGL_NO_DISPLAY;
    bool initialized = false;
    EGLContext context = EGL_NO_CONTEXT;
    EGLSurface surface = EGL_NO_SURFACE;
    PFNEGLGETNATIVECLIENTBUFFERANDROIDPROC nativeBuffer = nullptr;
    PFNEGLCREATEIMAGEKHRPROC createImage = nullptr;
    PFNEGLDESTROYIMAGEKHRPROC destroyImage = nullptr;
    PFNGLEGLIMAGETARGETTEXTURE2DOESPROC textureImage = nullptr;
    PFNGLEGLIMAGETARGETRENDERBUFFERSTORAGEOESPROC rbImage = nullptr;
    PFNEGLCREATESYNCKHRPROC createSync = nullptr;
    PFNEGLDESTROYSYNCKHRPROC destroySync = nullptr;
    PFNEGLWAITSYNCKHRPROC waitSync = nullptr;
    PFNEGLDUPNATIVEFENCEFDANDROIDPROC exportSync = nullptr;
    GLuint program = 0;
    Slot slots[kCount];
    int front = -1, drawn = -1;
    bool ambiguous = false;
    uint64_t serial = 0;
    unique_fd replacement;
    bool current() const { return eglGetCurrentContext() == context && context != EGL_NO_CONTEXT; }
    int setup();
    int draw(Slot& slot, const native_handle_t* raw, int acquire);
    void forgetSource(Slot& s) {
        if (s.texture)
            glDeleteTextures(1, &s.texture);
        if (s.srcImage)
            destroyImage(display, s.srcImage);
        if (s.source)
            AHardwareBuffer_release(s.source);
        s.texture = 0;
        s.srcImage = EGL_NO_IMAGE_KHR;
        s.source = nullptr;
        s.gpu.reset();
        s.submitted = false;
    }
    void finishRejected(Slot& s) {
        if (!s.submitted || (s.gpu.ok() && fenceStatus(s.gpu.get()) == 1)) {
            forgetSource(s);
            s.state = State::Free;
            return;
        }
        // Submit every queued read before releasing control to SurfaceFlinger. On this
        // fixed Panfrost driver each submitted BO gets a write reservation, which the
        // next GPU producer waits for. Never accept a CPU-writable source here.
        glFlush();
        if (!s.gpu.ok() && s.output) {
            dma_buf_export_sync_file fence = {DMA_BUF_SYNC_READ, -1};
            const auto* raw = AHardwareBuffer_getNativeHandle(s.output);
            if (ioctl(raw->data[0], DMA_BUF_IOCTL_EXPORT_SYNC_FILE, &fence) == 0)
                s.gpu.reset(fence.fd);
        }
        s.state = State::Rejected;
    }
    void reap() {
        for (auto& s : slots) {
            if (s.state == State::Rejected && s.gpu.ok() && fenceStatus(s.gpu.get()) == 1) {
                forgetSource(s);
                s.state = State::Free;
            }
        }
        if (replacement.get() < 0 || fenceStatus(replacement.get()) != 1)
            return;
        for (auto& s : slots)
            if (s.state == State::Retiring) {
                // Valid KMS OUT fence proves scanout replacement. Independently
                // require completion of our draw before modifying this buffer.
                if (!s.submitted || (s.gpu.get() >= 0 && fenceStatus(s.gpu.get()) == 1)) {
                    forgetSource(s);
                    s.state = State::Free;
                }
            }
    }
    void loseScanout() {
        // A real commit with an unknown token cannot be rolled back in userspace.
        // Even an otherwise free cached FB may be scanning out. Pin the entire ring.
        for (auto& s : slots)
            if (s.state != State::Rejected)
                s.state = State::Retiring;
        replacement.reset();
        front = -1;
        drawn = -1;
        ambiguous = true;
    }
    void replace(int next, unique_fd fd) {
        if (front >= 0)
            slots[front].state = State::Retiring;
        front = next;
        if (next >= 0)
            slots[next].state = State::Front;
        // A successful later commit on this CRTC also retires earlier unknown flips.
        replacement = std::move(fd);
        reap();
    }
    void cleanup() {
        const bool gl = context != EGL_NO_CONTEXT && current();
        for (auto& s : slots) {
            if (gl) {
                forgetSource(s);
                if (s.fbo)
                    glDeleteFramebuffers(1, &s.fbo);
                if (s.rb)
                    glDeleteRenderbuffers(1, &s.rb);
            }
            if (s.destImage)
                destroyImage(display, s.destImage);
            if (s.output)
                AHardwareBuffer_release(s.output);
        }
        if (gl) {
            if (program)
                glDeleteProgram(program);
            eglMakeCurrent(display, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
        }
        if (surface != EGL_NO_SURFACE)
            eglDestroySurface(display, surface);
        if (context != EGL_NO_CONTEXT)
            eglDestroyContext(display, context);
        // Android EGL reference-counts initialize/terminate for the shared display.
        if (initialized)
            eglTerminate(display);
    }
};

int EglClientBlit::Impl::setup() {
    if (eglGetCurrentContext() != EGL_NO_CONTEXT)
        return -EBUSY;
    display = eglGetDisplay(EGL_DEFAULT_DISPLAY);
    if (display == EGL_NO_DISPLAY || !eglInitialize(display, nullptr, nullptr))
        return -ENODEV;
    initialized = true;
    const char* ext = eglQueryString(display, EGL_EXTENSIONS);
    if (!has(ext, "EGL_ANDROID_native_fence_sync") || !has(ext, "EGL_KHR_wait_sync") ||
        !has(ext, "EGL_ANDROID_image_native_buffer") || !has(ext, "EGL_KHR_image_base"))
        return -ENOTSUP;
#define RESOLVE(field, name)                                                \
    do {                                                                    \
        field = reinterpret_cast<decltype(field)>(eglGetProcAddress(name)); \
        if (!field)                                                         \
            return -ENOTSUP;                                                \
    } while (0)
    RESOLVE(nativeBuffer, "eglGetNativeClientBufferANDROID");
    RESOLVE(createImage, "eglCreateImageKHR");
    RESOLVE(destroyImage, "eglDestroyImageKHR");
    RESOLVE(textureImage, "glEGLImageTargetTexture2DOES");
    RESOLVE(rbImage, "glEGLImageTargetRenderbufferStorageOES");
    RESOLVE(createSync, "eglCreateSyncKHR");
    RESOLVE(destroySync, "eglDestroySyncKHR");
    RESOLVE(waitSync, "eglWaitSyncKHR");
    RESOLVE(exportSync, "eglDupNativeFenceFDANDROID");
#undef RESOLVE
    EGLConfig cfg = nullptr;
    EGLint count = 0;
    const EGLint attrs[] = {EGL_SURFACE_TYPE,
                            EGL_PBUFFER_BIT,
                            EGL_RENDERABLE_TYPE,
                            EGL_OPENGL_ES2_BIT,
                            EGL_RED_SIZE,
                            8,
                            EGL_GREEN_SIZE,
                            8,
                            EGL_BLUE_SIZE,
                            8,
                            EGL_ALPHA_SIZE,
                            8,
                            EGL_NONE};
    if (!eglBindAPI(EGL_OPENGL_ES_API) || !eglChooseConfig(display, attrs, &cfg, 1, &count) ||
        count != 1)
        return -ENOTSUP;
    const EGLint version[] = {EGL_CONTEXT_CLIENT_VERSION, 2, EGL_NONE};
    context = eglCreateContext(display, cfg, EGL_NO_CONTEXT, version);
    if (!context)
        return -ENODEV;
    if (!has(ext, "EGL_KHR_surfaceless_context")) {
        const EGLint small[] = {EGL_WIDTH, 1, EGL_HEIGHT, 1, EGL_NONE};
        surface = eglCreatePbufferSurface(display, cfg, small);
        if (!surface)
            return -ENODEV;
    }
    if (!eglMakeCurrent(display, surface, surface, context))
        return -ENODEV;
    const char* renderer = reinterpret_cast<const char*>(glGetString(GL_RENDERER));
    if (!renderer || strcmp(renderer, "Mali-T720 (Panfrost)") != 0)
        return -ENOTSUP;
    const char* glExt = reinterpret_cast<const char*>(glGetString(GL_EXTENSIONS));
    if (!has(glExt, "GL_OES_EGL_image") || !has(glExt, "GL_OES_EGL_image_external"))
        return -ENOTSUP;
    const char* vs =
        "attribute vec2 p;varying highp vec2 uv;void main(){gl_Position=vec4(p,0.,1.);uv=p*.5+.5;}";
    const char* fs =
        "#extension GL_OES_EGL_image_external : require\nprecision highp float; varying highp vec2 "
        "uv;"
        "uniform samplerExternalOES src;void main(){gl_FragColor=texture2D(src,uv);}";
    GLuint vert = shader(GL_VERTEX_SHADER, vs), frag = shader(GL_FRAGMENT_SHADER, fs);
    if (!vert || !frag) {
        glDeleteShader(vert);
        glDeleteShader(frag);
        return -ENOTSUP;
    }
    program = glCreateProgram();
    glAttachShader(program, vert);
    glAttachShader(program, frag);
    glBindAttribLocation(program, 0, "p");
    glLinkProgram(program);
    glDeleteShader(vert);
    glDeleteShader(frag);
    GLint linked = 0;
    glGetProgramiv(program, GL_LINK_STATUS, &linked);
    if (!linked)
        return -ENOTSUP;
    glUseProgram(program);
    glUniform1i(glGetUniformLocation(program, "src"), 0);
    glDisable(GL_BLEND);
    glDisable(GL_DITHER);
    glActiveTexture(GL_TEXTURE0);
    static const GLfloat triangle[] = {-1, -1, 3, -1, -1, 3};
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 0, triangle);
    glEnableVertexAttribArray(0);
    glViewport(0, 0, 1920, 1080);
    for (auto& s : slots) {
        AHardwareBuffer_Desc d = {};
        d.width = 1920;
        d.height = 1080;
        d.layers = 1;
        d.format = AHARDWAREBUFFER_FORMAT_R8G8B8A8_UNORM;
        d.usage = AHARDWAREBUFFER_USAGE_GPU_COLOR_OUTPUT | AHARDWAREBUFFER_USAGE_COMPOSER_OVERLAY |
                  AHARDWAREBUFFER_USAGE_GPU_SAMPLED_IMAGE;
        if (AHardwareBuffer_allocate(&d, &s.output))
            return -ENOMEM;
        if (!describe(AHardwareBuffer_getNativeHandle(s.output), 1920, 1080, &d))
            return -ENOTSUP;
        s.destImage = createImage(display, EGL_NO_CONTEXT, EGL_NATIVE_BUFFER_ANDROID,
                                  nativeBuffer(s.output), nullptr);
        if (!s.destImage)
            return -ENOTSUP;
        glGenRenderbuffers(1, &s.rb);
        glBindRenderbuffer(GL_RENDERBUFFER, s.rb);
        rbImage(GL_RENDERBUFFER, s.destImage);
        glGenFramebuffers(1, &s.fbo);
        glBindFramebuffer(GL_FRAMEBUFFER, s.fbo);
        glFramebufferRenderbuffer(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_RENDERBUFFER, s.rb);
        if (glCheckFramebufferStatus(GL_FRAMEBUFFER) != GL_FRAMEBUFFER_COMPLETE ||
            glGetError() != GL_NO_ERROR)
            return -ENOTSUP;
    }
    return 0;
}

int EglClientBlit::Impl::draw(Slot& s, const native_handle_t* raw, int acquire) {
    AHardwareBuffer_Desc d = {};
    if (!describe(raw, 1280, 720, &d) || !(d.usage & AHARDWAREBUFFER_USAGE_GPU_SAMPLED_IMAGE) ||
        !(d.usage & AHARDWAREBUFFER_USAGE_GPU_COLOR_OUTPUT) ||
        (d.usage & AHARDWAREBUFFER_USAGE_CPU_WRITE_MASK))
        return -EINVAL;
    if (acquire < -1 || (acquire >= 0 && fenceStatus(acquire) < 0))
        return -EINVAL;
    if (AHardwareBuffer_createFromHandle(&d, raw, AHARDWAREBUFFER_CREATE_FROM_HANDLE_METHOD_CLONE,
                                         &s.source))
        return -EINVAL;
    s.srcImage = createImage(display, EGL_NO_CONTEXT, EGL_NATIVE_BUFFER_ANDROID,
                             nativeBuffer(s.source), nullptr);
    if (!s.srcImage)
        return -ENOTSUP;
    if (acquire >= 0) {
        int owned = duplicate(acquire);
        if (owned < 0)
            return -errno;
        const EGLint attr[] = {EGL_SYNC_NATIVE_FENCE_FD_ANDROID, owned, EGL_NONE};
        // Ownership transfers to EGL on the eglCreateSyncKHR call, as in AOSP SkiaGLRenderEngine.
        EGLSyncKHR input = createSync(display, EGL_SYNC_NATIVE_FENCE_ANDROID, attr);
        if (!input)
            return -EIO;
        const bool ok = waitSync(display, input, 0) == EGL_TRUE;
        destroySync(display, input);
        if (!ok)
            return -EIO;
    }
    glGenTextures(1, &s.texture);
    glBindTexture(GL_TEXTURE_EXTERNAL_OES, s.texture);
    glTexParameteri(GL_TEXTURE_EXTERNAL_OES, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_EXTERNAL_OES, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_EXTERNAL_OES, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_EXTERNAL_OES, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    textureImage(GL_TEXTURE_EXTERNAL_OES, s.srcImage);
    glBindFramebuffer(GL_FRAMEBUFFER, s.fbo);
    if (glGetError() != GL_NO_ERROR)
        return -EIO;
    glDrawArrays(GL_TRIANGLES, 0, 3);
    s.submitted = true;
    if (glGetError() != GL_NO_ERROR)
        return -EIO;
    EGLSyncKHR done = createSync(display, EGL_SYNC_NATIVE_FENCE_ANDROID, nullptr);
    if (!done)
        return -EIO;
    glFlush();
    s.gpu.reset(exportSync(display, done));
    destroySync(display, done);
    return s.gpu.get() < 0 ? -EIO : 0;
}

int EglClientBlit::create(EglClientBlit** result) {
    if (!result)
        return -EINVAL;
    *result = nullptr;
    Impl* impl = new (std::nothrow) Impl;
    if (!impl)
        return -ENOMEM;
    int rc = impl->setup();
    if (!rc) {
        *result = new (std::nothrow) EglClientBlit(impl);
        if (*result)
            return 0;
        rc = -ENOMEM;
    }
    impl->cleanup();
    delete impl;
    return rc;
}
bool EglClientBlit::isNativeSize(const native_handle_t* raw) {
    constexpr int words = (sizeof(cros_gralloc_handle) - sizeof(native_handle_t)) / sizeof(int);
    if (!raw || raw->version != sizeof(native_handle_t) || raw->numFds < 1 || raw->numFds > 5 ||
        raw->numInts != words - raw->numFds)
        return false;
    const auto* handle = reinterpret_cast<const cros_gralloc_handle*>(raw);
    return handle->magic == 0xABCDDCBAU && handle->width == 1920 && handle->height == 1080;
}
bool EglClientBlit::waitReady(int fd, int timeoutMs) {
    return fd >= 0 && timeoutMs >= 0 && sync_wait(fd, timeoutMs) == 0 && fenceStatus(fd) == 1;
}

EglClientBlit* EglClientBlit::probe() {
    struct Init {
        std::mutex mutex;
        std::condition_variable ready;
        bool finished = false, abandoned = false;
        EglClientBlit* engine = nullptr;
    };
    auto init = std::make_shared<Init>();
    // Only private EGL resources cross this boundary. A late driver startup never
    // retains a DrmClient, a connector, a binder callback or an actual SF input.
    std::thread([init] {
        EglClientBlit* engine = nullptr;
        bool ok = create(&engine) == 0;
        AHardwareBuffer_Desc desc = {};
        desc.width = 1280;
        desc.height = 720;
        desc.layers = 1;
        desc.format = AHARDWAREBUFFER_FORMAT_R8G8B8A8_UNORM;
        desc.usage = AHARDWAREBUFFER_USAGE_GPU_COLOR_OUTPUT |
                     AHARDWAREBUFFER_USAGE_GPU_SAMPLED_IMAGE |
                     AHARDWAREBUFFER_USAGE_COMPOSER_OVERLAY | GRALLOC_USAGE_HW_FB;
        AHardwareBuffer* buffer = nullptr;
        if (ok)
            ok = AHardwareBuffer_allocate(&desc, &buffer) == 0;
        if (ok) {
            Frame frame;
            ok = !engine->render(AHardwareBuffer_getNativeHandle(buffer), -1, &frame);
            if (ok) {
                unique_fd fence(frame.readyFd);
                ok = waitReady(fence.get(), 90);
                engine->cancel(frame.token);
            }
        }
        if (buffer)
            AHardwareBuffer_release(buffer);
        {
            std::unique_lock lock(init->mutex);
            if (ok && !init->abandoned && engine->leave()) {
                init->engine = engine;
                engine = nullptr;
            }
            init->finished = true;
        }
        init->ready.notify_one();
        if (engine) {
            // No output of this private initialisation thread has ever reached KMS.
            engine->m->cleanup();
            delete engine->m;
            delete engine;
        }
    }).detach();
    std::unique_lock lock(init->mutex);
    if (!init->ready.wait_for(lock, std::chrono::milliseconds(600),
                              [&] { return init->finished; })) {
        init->abandoned = true;
        return nullptr;
    }
    return init->engine;
}

void EglClientBlit::collect() {
    if (m->current())
        m->reap();
}

int EglClientBlit::enter() {
    if (eglGetCurrentContext() != EGL_NO_CONTEXT)
        return -EBUSY;
    return eglMakeCurrent(m->display, m->surface, m->surface, m->context) ? 0 : -EIO;
}
bool EglClientBlit::leave() {
    return m->current() &&
           eglMakeCurrent(m->display, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
}
int EglClientBlit::render(const native_handle_t* input, int acquire, Frame* out) {
    if (!out || !m->current())
        return -EINVAL;
    *out = {};
    if (m->drawn >= 0 || m->ambiguous)
        return -EBUSY;
    m->reap();
    for (unsigned i = 0; i < kCount; i++) {
        Slot& s = m->slots[i];
        if (s.state != State::Free)
            continue;
        int rc = m->draw(s, input, acquire);
        int fd = rc == 0 ? duplicate(s.gpu.get()) : -1;
        if (rc || fd < 0) {
            if (!rc)
                rc = -errno;
            m->finishRejected(s);
            return rc;
        }
        s.token = ++m->serial;
        s.state = State::Drawn;
        m->drawn = i;
        *out = {s.token, s.output, fd};
        return 0;
    }
    return -EAGAIN;
}
int EglClientBlit::presented(uint64_t token, int fence) {
    unique_fd owned(fence);
    if (!m->current())
        return -EPERM;
    if (m->drawn < 0 || m->slots[m->drawn].token != token) {
        m->loseScanout();
        return -EPROTO;
    }
    m->replace(m->drawn, std::move(owned));
    m->drawn = -1;
    return 0;
}
int EglClientBlit::cancel(uint64_t token) {
    if (!m->current() || m->drawn < 0 || m->slots[m->drawn].token != token)
        return -EINVAL;
    m->finishRejected(m->slots[m->drawn]);
    m->drawn = -1;
    return 0;
}
int EglClientBlit::detached(int fence) {
    unique_fd owned(fence);
    if (!m->current())
        return -EPERM;
    if (m->drawn >= 0)
        m->loseScanout();
    if (m->ambiguous && (fence < 0 || fenceStatus(fence) < 0))
        return -EBUSY;
    m->ambiguous = false;
    m->replace(-1, std::move(owned));
    return 0;
}
AHardwareBuffer* EglClientBlit::outputAt(unsigned index) const {
    return index < kCount ? m->slots[index].output : nullptr;
}
int EglClientBlit::dupRetirementFence() const {
    return m->replacement.get() >= 0 ? duplicate(m->replacement.get()) : -1;
}
int EglClientBlit::destroy(EglClientBlit** engine) {
    if (!engine || !*engine)
        return -EINVAL;
    auto* e = *engine;
    if (!e->m->current() || e->m->ambiguous || e->m->drawn >= 0 || e->m->front >= 0)
        return -EBUSY;
    e->m->reap();
    for (const auto& s : e->m->slots)
        if (s.state != State::Free)
            return -EBUSY;
    e->m->cleanup();
    delete e->m;
    delete e;
    *engine = nullptr;
    return 0;
}
}  // namespace ct1105
