/*
 * SPDX-License-Identifier: Apache-2.0
 *
 * ct1105_audio_main.cpp - Unified Android 16 Audio Core (V3), Audio Effect (V3),
 * and Bluetooth Audio (V5) AIDL HAL daemon for Kaonmedia CT1105-SB.
 *
 * Registers in a single process (sharing in-memory BluetoothAudioSession state):
 *   1. android.hardware.bluetooth.audio.IBluetoothAudioProviderFactory/default (V5)
 *   2. android.hardware.audio.effect.IFactory/default (V3, clean zero-bloat factory)
 *   3. android.hardware.audio.core.IConfig/default (V3)
 *   4. android.hardware.audio.core.IModule/{default,usb,bluetooth,r_submix} (V3)
 *
 * The default output uses ALSA card 0. On the speaker-equipped board profile
 * its kernel driver owns the amplifier and follows PCM start, progress and stop.
 */

#include <cstdlib>
#include <ctime>
#include <optional>
#include <string>
#include <unistd.h>
#include <utility>
#include <vector>

#define LOG_TAG "ct1105-audio-hal"
#include <android-base/logging.h>
#include <android/binder_ibinder_platform.h>
#include <android/binder_manager.h>
#include <android/binder_process.h>

#include <aidl/android/hardware/audio/effect/BnFactory.h>
#include <aidl/android/hardware/audio/effect/Descriptor.h>
#include <aidl/android/hardware/audio/effect/IEffect.h>
#include <aidl/android/hardware/audio/effect/Processing.h>
#include <aidl/android/media/audio/common/AudioUuid.h>

#include "core-impl/AudioPolicyConfigXmlConverter.h"
#include "core-impl/ChildInterface.h"
#include "core-impl/Config.h"
#include "core-impl/Module.h"

extern "C" binder_status_t createIBluetoothAudioProviderFactory();

namespace {

using aidl::android::hardware::audio::core::ChildInterface;
using aidl::android::hardware::audio::core::Config;
using aidl::android::hardware::audio::core::Module;
using aidl::android::hardware::audio::core::internal::AudioPolicyConfigXmlConverter;
using aidl::android::hardware::audio::effect::BnFactory;
using aidl::android::hardware::audio::effect::Descriptor;
using aidl::android::hardware::audio::effect::IEffect;
using aidl::android::hardware::audio::effect::Processing;
using aidl::android::media::audio::common::AudioUuid;

class Ct1105CleanEffectFactory : public BnFactory {
  public:
    ndk::ScopedAStatus queryEffects(
            const std::optional<AudioUuid>& /*in_type*/,
            const std::optional<AudioUuid>& /*in_impl*/,
            const std::optional<AudioUuid>& /*in_proxy*/,
            std::vector<Descriptor>* _aidl_return) override {
        if (!_aidl_return) {
            return ndk::ScopedAStatus::fromExceptionCode(EX_ILLEGAL_ARGUMENT);
        }
        _aidl_return->clear();
        return ndk::ScopedAStatus::ok();
    }

    ndk::ScopedAStatus queryProcessing(
            const std::optional<Processing::Type>& /*in_type*/,
            std::vector<Processing>* _aidl_return) override {
        if (!_aidl_return) {
            return ndk::ScopedAStatus::fromExceptionCode(EX_ILLEGAL_ARGUMENT);
        }
        _aidl_return->clear();
        return ndk::ScopedAStatus::ok();
    }

    ndk::ScopedAStatus createEffect(
            const AudioUuid& /*in_impl_uuid*/,
            std::shared_ptr<IEffect>* /*_aidl_return*/) override {
        return ndk::ScopedAStatus::fromExceptionCode(EX_ILLEGAL_ARGUMENT);
    }

    ndk::ScopedAStatus destroyEffect(
            const std::shared_ptr<IEffect>& /*in_handle*/) override {
        return ndk::ScopedAStatus::fromExceptionCode(EX_ILLEGAL_ARGUMENT);
    }
};

ChildInterface<Module> registerAudioModule(const std::string& name,
                                           std::unique_ptr<Module::Configuration>&& config) {
    ChildInterface<Module> result;
    auto moduleType = Module::typeFromString(name);
    if (!moduleType.has_value()) {
        LOG(ERROR) << "Unsupported audio module type: " << name;
        return result;
    }
    auto module = Module::createInstance(*moduleType, std::move(config));
    if (module == nullptr) {
        LOG(ERROR) << "Failed to instantiate audio module: " << name;
        return result;
    }
    result = std::move(module);
    const std::string fqn = std::string(Module::descriptor) + "/" + name;
    binder_status_t status = AServiceManager_addService(result.getBinder(), fqn.c_str());
    if (status != STATUS_OK) {
        LOG(ERROR) << "Failed to register " << fqn << " (status=" << status << ")";
        return ChildInterface<Module>();
    }
    LOG(INFO) << "Registered Audio Core module: " << fqn;
    return result;
}

}  // namespace

int main() {
    std::srand(std::time(nullptr));
    android::base::SetMinimumLogSeverity(::android::base::INFO);
    ABinderProcess_setThreadPoolMaxThreadCount(24);
    ABinderProcess_startThreadPool();

    LOG(INFO) << "Starting CT1105-SB Unified Audio Core (V3) + Effect (V3) + BT Audio (V5) HAL";

    /* 1. Register Bluetooth Audio Provider Factory V5 */
    binder_status_t btStatus = createIBluetoothAudioProviderFactory();
    if (btStatus == STATUS_OK) {
        LOG(INFO) << "Registered IBluetoothAudioProviderFactory/default (V5)";
    } else {
        LOG(ERROR) << "Failed to register IBluetoothAudioProviderFactory/default: " << btStatus;
    }

    /*
     * 2. Only register fallback Ct1105CleanEffectFactory when the Audio APEX
     *    effect service (vendor.audio-effect-hal-aidl) is absent, avoiding
     *    duplicate registration of android.hardware.audio.effect.IFactory/default.
     */
    constexpr const char* kApexEffectService =
            "/apex/com.android.hardware.audio/bin/hw/android.hardware.audio.effect.service-aidl.example";
    std::shared_ptr<Ct1105CleanEffectFactory> effectFactory;
    if (::access(kApexEffectService, X_OK) == 0) {
        LOG(INFO) << "Delegating android.hardware.audio.effect.IFactory/default to APEX "
                  << kApexEffectService;
    } else {
        effectFactory = ndk::SharedRefBase::make<Ct1105CleanEffectFactory>();
        const std::string effectFqn = std::string(Ct1105CleanEffectFactory::descriptor) + "/default";
        binder_status_t efStatus =
                AServiceManager_addService(effectFactory->asBinder().get(), effectFqn.c_str());
        if (efStatus == STATUS_OK) {
            LOG(INFO) << "Registered fallback " << effectFqn << " (V3)";
        } else {
            LOG(ERROR) << "Failed to register " << effectFqn << ": " << efStatus;
        }
    }

    // 3. Parse audio_policy_configuration.xml and register IConfig/default + all IModule instances
    AudioPolicyConfigXmlConverter audioPolicyConverter{
            ::android::audio_get_audio_policy_config_file()};

    auto config = ndk::SharedRefBase::make<Config>(audioPolicyConverter);
    const std::string configFqn = std::string(Config::descriptor) + "/default";
    binder_status_t cfgStatus =
            AServiceManager_addService(config->asBinder().get(), configFqn.c_str());
    if (cfgStatus != STATUS_OK) {
        LOG(ERROR) << "Failed to register " << configFqn << ": " << cfgStatus;
    } else {
        LOG(INFO) << "Registered " << configFqn;
    }

    std::vector<ChildInterface<Module>> moduleInstances;
    auto configs = audioPolicyConverter.releaseModuleConfigs();
    for (auto& [name, modCfg] : *configs) {
        if (auto instance = registerAudioModule(name, std::move(modCfg)); instance) {
            moduleInstances.push_back(std::move(instance));
        }
    }

    ABinderProcess_joinThreadPool();
    return EXIT_FAILURE;
}
