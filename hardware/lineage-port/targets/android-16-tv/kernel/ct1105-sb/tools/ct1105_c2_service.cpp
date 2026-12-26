// SPDX-License-Identifier: Apache-2.0
/*
 * CT1105-SB (HiSilicon Hi3798CV200) Vendor Codec2 V1 AIDL Service
 *
 * Registers android.hardware.media.c2.IComponentStore/default serving 4-core
 * ARMv8-A Cortex-A53 SIMD + Direct-to-NV12 CMA DMA-BUF video decoders:
 *   - c2.ct1105.avc.decoder  (video/avc, rank 8, KEEP_THREADS_ACTIVE=1, IV_YUV_420SP_UV)
 *   - c2.ct1105.hevc.decoder (video/hevc, rank 8, KEEP_THREADS_ACTIVE=1, IV_YUV_420SP_UV)
 *   - c2.ct1105.vp8.decoder  (video/x-vnd.on2.vp8, rank 8, FFmpeg frame threads + NV12)
 *   - c2.ct1105.vp9.decoder  (video/x-vnd.on2.vp9, rank 8, 4-thread NEON + I420ToNV12)
 *   - c2.ct1105.av1.decoder  (video/av01, rank 6, 4-thread NEON dav1d + I420ToNV12)
 *
 * Pairs with Hi3798CV200 Native VDP KMS (hisi-vdp V0 hardware underlay + ZME + CBM)
 * and v7 minigbm/hwc3 for zero-copy 1080p60 scanout.
 */

#define LOG_TAG "android.hardware.media.c2-ct1105"

#include <signal.h>
#include <unistd.h>

#include <atomic>
#include <cstring>
#include <functional>
#include <memory>
#include <mutex>
#include <string>
#include <vector>

#include <android-base/logging.h>
#include <android/binder_manager.h>
#include <android/binder_process.h>

#include <C2Component.h>
#include <C2ComponentFactory.h>
#include <C2Config.h>
#include <C2PlatformSupport.h>
#include <codec2/aidl/ComponentStore.h>
#include <media/stagefright/foundation/MediaDefs.h>
#include <util/C2InterfaceHelper.h>

extern "C" ::C2ComponentFactory* CreateCt1105AvcFactory(
    const std::shared_ptr<C2ReflectorHelper>& helper);
extern "C" ::C2ComponentFactory* CreateCt1105HevcFactory(
    const std::shared_ptr<C2ReflectorHelper>& helper);
extern "C" ::C2ComponentFactory* CreateCt1105Vp8Factory(
    const std::shared_ptr<C2ReflectorHelper>& helper);
extern "C" ::C2ComponentFactory* CreateCt1105Vp9Factory(
    const std::shared_ptr<C2ReflectorHelper>& helper);
extern "C" ::C2ComponentFactory* CreateCt1105Av1Factory(
    const std::shared_ptr<C2ReflectorHelper>& helper);

namespace {

constexpr int kBinderThreadCount = 8;

struct ComponentEntry {
    const char* name;
    const char* mediaType;
    const char* alias;
    uint32_t rank;
    ::C2ComponentFactory* (*createFactory)(const std::shared_ptr<C2ReflectorHelper>&);
};

constexpr ComponentEntry kDecoders[] = {
    {"c2.ct1105.avc.decoder", "video/avc", "OMX.ct1105.avc.decoder", 8u,
     &CreateCt1105AvcFactory},
    {"c2.ct1105.hevc.decoder", "video/hevc", "OMX.ct1105.hevc.decoder", 8u,
     &CreateCt1105HevcFactory},
    {"c2.ct1105.vp8.decoder", "video/x-vnd.on2.vp8", "OMX.ct1105.vp8.decoder", 8u,
     &CreateCt1105Vp8Factory},
    {"c2.ct1105.vp9.decoder", "video/x-vnd.on2.vp9", "OMX.ct1105.vp9.decoder", 8u,
     &CreateCt1105Vp9Factory},
    {"c2.ct1105.av1.decoder", "video/av01", "OMX.ct1105.av1.decoder", 6u,
     &CreateCt1105Av1Factory},
};

class Ct1105ComponentStore : public C2ComponentStore {
public:
    Ct1105ComponentStore()
        : mReflectorHelper(std::make_shared<C2ReflectorHelper>()),
          mInterface(mReflectorHelper),
          mNextNodeId(1u) {
        for (const auto& entry : kDecoders) {
            auto traits = std::make_shared<C2Component::Traits>();
            traits->name = entry.name;
            traits->domain = C2Component::DOMAIN_VIDEO;
            traits->kind = C2Component::KIND_DECODER;
            traits->rank = entry.rank;
            traits->mediaType = entry.mediaType;
            traits->aliases = {entry.alias};
            mTraitsList.push_back(traits);
        }
    }

    ~Ct1105ComponentStore() override = default;

    C2String getName() const override { return "ct1105.vdp.c2.store"; }

    c2_status_t createComponent(C2String name,
                                std::shared_ptr<C2Component>* const component) override {
        component->reset();
        std::unique_ptr<::C2ComponentFactory> factory(findAndCreateFactory(name));
        if (!factory) {
            return C2_NOT_FOUND;
        }
        const c2_node_id_t id = mNextNodeId.fetch_add(1u, std::memory_order_relaxed);
        return factory->createComponent(id, component, [](C2Component* p) { delete p; });
    }

    c2_status_t createInterface(C2String name,
                                std::shared_ptr<C2ComponentInterface>* const interface) override {
        interface->reset();
        std::unique_ptr<::C2ComponentFactory> factory(findAndCreateFactory(name));
        if (!factory) {
            return C2_NOT_FOUND;
        }
        const c2_node_id_t id = mNextNodeId.fetch_add(1u, std::memory_order_relaxed);
        return factory->createInterface(id, interface,
                                        [](C2ComponentInterface* p) { delete p; });
    }

    std::vector<std::shared_ptr<const C2Component::Traits>> listComponents() override {
        return mTraitsList;
    }

    c2_status_t copyBuffer(std::shared_ptr<C2GraphicBuffer> /*src*/,
                           std::shared_ptr<C2GraphicBuffer> /*dst*/) override {
        return C2_OMITTED;
    }

    c2_status_t query_sm(const std::vector<C2Param*>& stackParams,
                         const std::vector<C2Param::Index>& heapParamIndices,
                         std::vector<std::unique_ptr<C2Param>>* const heapParams) const override {
        return mInterface.query(stackParams, heapParamIndices, C2_MAY_BLOCK, heapParams);
    }

    c2_status_t config_sm(const std::vector<C2Param*>& params,
                          std::vector<std::unique_ptr<C2SettingResult>>* const failures) override {
        return mInterface.config(params, C2_MAY_BLOCK, failures);
    }

    std::shared_ptr<C2ParamReflector> getParamReflector() const override {
        return mReflectorHelper;
    }

    c2_status_t querySupportedParams_nb(
        std::vector<std::shared_ptr<C2ParamDescriptor>>* const params) const override {
        return mInterface.querySupportedParams(params);
    }

    c2_status_t querySupportedValues_sm(
        std::vector<C2FieldSupportedValuesQuery>& fields) const override {
        return mInterface.querySupportedValues(fields, C2_MAY_BLOCK);
    }

private:
    ::C2ComponentFactory* findAndCreateFactory(const C2String& name) const {
        for (const auto& entry : kDecoders) {
            if (name == entry.name || name == entry.alias) {
                return entry.createFactory(mReflectorHelper);
            }
        }
        return nullptr;
    }

    class Interface : public C2InterfaceHelper {
    public:
        explicit Interface(const std::shared_ptr<C2ReflectorHelper>& helper)
            : C2InterfaceHelper(helper) {
            setDerivedInstance(this);

            addParameter(
                DefineParam(mIonUsageInfo, "ion-usage")
                    .withDefault(new C2StoreIonUsageInfo())
                    .withFields({
                        C2F(mIonUsageInfo, usage)
                            .flags({C2MemoryUsage::CPU_READ | C2MemoryUsage::CPU_WRITE}),
                        C2F(mIonUsageInfo, capacity).inRange(0, UINT32_MAX, 1024),
                        C2F(mIonUsageInfo, heapMask).any(),
                        C2F(mIonUsageInfo, allocFlags).flags({}),
                        C2F(mIonUsageInfo, minAlignment).equalTo(0),
                    })
                    .withSetter(SetIonUsage)
                    .build());

            addParameter(
                DefineParam(mDmaBufUsageInfo, "dmabuf-usage")
                    .withDefault(C2StoreDmaBufUsageInfo::AllocShared(128))
                    .withFields({
                        C2F(mDmaBufUsageInfo, m.usage)
                            .flags({C2MemoryUsage::CPU_READ | C2MemoryUsage::CPU_WRITE}),
                        C2F(mDmaBufUsageInfo, m.capacity).inRange(0, UINT32_MAX, 1024),
                        C2F(mDmaBufUsageInfo, m.allocFlags).flags({}),
                        C2F(mDmaBufUsageInfo, m.heapName).any(),
                    })
                    .withSetter(SetDmaBufUsage)
                    .build());
        }

    private:
        static C2R SetIonUsage(bool /*mayBlock*/, C2P<C2StoreIonUsageInfo>& me) {
            me.set().heapMask = ~0;
            me.set().allocFlags = 0;
            me.set().minAlignment = 0;
            return C2R::Ok();
        }

        static C2R SetDmaBufUsage(bool /*mayBlock*/, C2P<C2StoreDmaBufUsageInfo>& me) {
            /*
             * Bitstream input linear blocks use fast cached /dev/dma_heap/system,
             * while graphic output blocks come from minigbm (vdp_cma < 1 GiB) unless
             * a caller explicitly requests scanout/contiguous DMA-BUF heap memory.
             */
            const uint64_t u = me.v.m.usage;
            const bool wantContig =
                (u & (static_cast<uint64_t>(1ULL << 11) /* GRALLOC_USAGE_HW_COMPOSER */)) != 0 &&
                access("/dev/dma_heap/linux,cma", R_OK | W_OK) == 0;
            const char* heap = wantContig ? "linux,cma" : "system";
            strncpy(me.set().m.heapName, heap, me.v.flexCount());
            if (me.v.flexCount() > 0) {
                me.set().m.heapName[me.v.flexCount() - 1] = '\0';
            }
            me.set().m.allocFlags = 0;
            return C2R::Ok();
        }

        std::shared_ptr<C2StoreIonUsageInfo> mIonUsageInfo;
        std::shared_ptr<C2StoreDmaBufUsageInfo> mDmaBufUsageInfo;
    };

    std::shared_ptr<C2ReflectorHelper> mReflectorHelper;
    Interface mInterface;
    std::atomic<c2_node_id_t> mNextNodeId;
    std::vector<std::shared_ptr<const C2Component::Traits>> mTraitsList;
};

}  // namespace

int main(int /*argc*/, char** /*argv*/) {
    signal(SIGPIPE, SIG_IGN);

    ABinderProcess_setThreadPoolMaxThreadCount(kBinderThreadCount);
    ABinderProcess_startThreadPool();

    using ::aidl::android::hardware::media::c2::IComponentStore;
    using ::aidl::android::hardware::media::c2::utils::ComponentStore;

    auto c2Store = std::make_shared<Ct1105ComponentStore>();
    ::android::SetPreferredCodec2ComponentStore(c2Store);
    std::shared_ptr<IComponentStore> service = ::ndk::SharedRefBase::make<ComponentStore>(c2Store);

    const std::string instance = std::string(IComponentStore::descriptor) + "/default";
    binder_exception_t status =
        AServiceManager_addService(service->asBinder().get(), instance.c_str());
    if (status != EX_NONE) {
        LOG(FATAL) << "Failed to register " << instance << " (binder status=" << status << ")";
        return 1;
    }

    LOG(INFO) << "Registered " << instance
              << " (c2.ct1105.{avc,hevc,vp8,vp9,av1}.decoder, ARMv8-A Cortex-A53 SIMD + Direct NV12)";
    ABinderProcess_joinThreadPool();
    return 0;
}
