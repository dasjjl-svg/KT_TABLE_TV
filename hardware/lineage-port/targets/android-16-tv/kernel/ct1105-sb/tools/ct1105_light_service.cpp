/*
 * SPDX-License-Identifier: Apache-2.0
 *
 * ct1105_light_service.cpp - Android 16 ILights V2 AIDL HAL for Kaonmedia CT1105-SB
 *
 * Controls the built-in 15.6" FHD panel backlight via Realtek RTD2313E DDC/CI VCP 0x10
 * on /dev/i2c-3 (7-bit 0x37), with fail-open guarantees:
 *   - Awake brightness (1..255) always maps to >= 34 PWM (>= 1% duty) so slider minimum
 *     never blacks out the screen.
 *   - Default max PWM = 185 (matches stock rtk_ctl Default Max = 185, configurable via
 *     persist.ct1105.backlight.max up to 255).
 *   - Transient I2C errors log a warning and return OK so Android LightsService stays healthy.
 */

#define LOG_TAG "ct1105-lights-hal"

#include <chrono>
#include <mutex>
#include <thread>
#include <vector>

#include <aidl/android/hardware/light/BnLights.h>
#include <aidl/android/hardware/light/HwLight.h>
#include <aidl/android/hardware/light/HwLightState.h>
#include <aidl/android/hardware/light/LightType.h>
#include <android-base/logging.h>
#include <android-base/properties.h>
#include <android/binder_manager.h>
#include <android/binder_process.h>

#include "rtk_scaler.h"

namespace aidl::android::hardware::light {

namespace {

constexpr int32_t kBacklightLightId = 0;
constexpr auto kDdcCiMinSpacing = std::chrono::milliseconds(45);
constexpr auto kDdcCiRetryDelay = std::chrono::milliseconds(50);

uint8_t rgbToBrightness(int32_t color) {
    const uint32_t c = static_cast<uint32_t>(color);
    const uint32_t r = (c >> 16) & 0xffU;
    const uint32_t g = (c >> 8) & 0xffU;
    const uint32_t b = c & 0xffU;
    return static_cast<uint8_t>(((77U * r) + (150U * g) + (29U * b)) >> 8);
}

}  // namespace

class Ct1105Lights : public BnLights {
  public:
    Ct1105Lights() {
        HwLight bl;
        bl.id = kBacklightLightId;
        bl.ordinal = 0;
        bl.type = LightType::BACKLIGHT;
        lights_.push_back(bl);
    }

    ndk::ScopedAStatus setLightState(int32_t id, const HwLightState& state) override {
        if (id != kBacklightLightId) {
            return ndk::ScopedAStatus::fromExceptionCode(EX_UNSUPPORTED_OPERATION);
        }

        const uint8_t lum = rgbToBrightness(state.color);
        const int max_prop = ::android::base::GetIntProperty(
                "persist.ct1105.backlight.max", static_cast<int>(RTK_STOCK_DEFAULT_MAX_PWM), 64, 255);
        const bool sleep_off = ::android::base::GetBoolProperty(
                "persist.ct1105.backlight.sleep_off", true);
        const int bus = ::android::base::GetIntProperty(
                "persist.ct1105.backlight.i2c_bus", RTK_DEFAULT_I2C_BUS, 0, 15);

        const uint8_t target_pwm = rtk_scale_android_brightness(
                lum, static_cast<uint8_t>(max_prop), sleep_off ? 1 : 0);

        std::lock_guard<std::mutex> lock(mu_);
        if (target_pwm == last_pwm_) {
            return ndk::ScopedAStatus::ok();
        }

        /* On wake transition (0 -> >0), also ensure RTD2313E scaler & touch power are ON */
        if (last_pwm_ == 0 && target_pwm > 0) {
            (void)sendVcpSpacedWithRetryLocked(bus, RTK_VCP_LCD_POWER, 1U);
            (void)sendVcpSpacedWithRetryLocked(bus, RTK_VCP_TSP_POWER, 1U);
        }

        const int rc = sendVcpSpacedWithRetryLocked(bus, RTK_VCP_BACKLIGHT, target_pwm);
        if (rc != 0) {
            LOG(WARNING) << "RTD2313E I2C backlight update failed (lum=" << static_cast<unsigned>(lum)
                         << ", pwm=" << static_cast<unsigned>(target_pwm) << ", rc=" << rc
                         << "); continuing fail-open";
            return ndk::ScopedAStatus::ok();
        }

        last_pwm_ = target_pwm;
        ::android::base::SetProperty("sys.lcd.brightness.val", std::to_string(target_pwm));
        LOG(INFO) << "LCD backlight updated: lum=" << static_cast<unsigned>(lum)
                  << " -> pwm=" << static_cast<unsigned>(target_pwm)
                  << " (" << static_cast<unsigned>(rtk_pwm_to_percent(target_pwm)) << "%)";
        return ndk::ScopedAStatus::ok();
    }

    ndk::ScopedAStatus getLights(std::vector<HwLight>* out_lights) override {
        if (!out_lights) {
            return ndk::ScopedAStatus::fromExceptionCode(EX_ILLEGAL_ARGUMENT);
        }
        *out_lights = lights_;
        return ndk::ScopedAStatus::ok();
    }

  private:
    int sendVcpSpacedWithRetryLocked(int bus, uint8_t opcode, uint16_t val) {
        if (has_i2c_write_) {
            const auto elapsed = std::chrono::steady_clock::now() - last_i2c_write_;
            if (elapsed < kDdcCiMinSpacing) {
                std::this_thread::sleep_for(kDdcCiMinSpacing - elapsed);
            }
        }
        int rc = rtk_i2c_set_vcp_bus(bus, opcode, val, nullptr);
        last_i2c_write_ = std::chrono::steady_clock::now();
        has_i2c_write_ = true;
        if (rc != 0) {
            std::this_thread::sleep_for(kDdcCiRetryDelay);
            rc = rtk_i2c_set_vcp_bus(bus, opcode, val, nullptr);
            last_i2c_write_ = std::chrono::steady_clock::now();
        }
        return rc;
    }

    std::vector<HwLight> lights_;
    std::mutex mu_;
    int last_pwm_ = -1;
    bool has_i2c_write_ = false;
    std::chrono::steady_clock::time_point last_i2c_write_{};
};

}  // namespace aidl::android::hardware::light

int main() {
    ABinderProcess_setThreadPoolMaxThreadCount(2);
    auto service = ndk::SharedRefBase::make<aidl::android::hardware::light::Ct1105Lights>();
    const std::string instance =
            std::string(aidl::android::hardware::light::Ct1105Lights::descriptor) + "/default";
    binder_status_t status = AServiceManager_addService(service->asBinder().get(), instance.c_str());
    CHECK_EQ(status, STATUS_OK) << "Failed to register " << instance;
    LOG(INFO) << "Registered CT1105-SB ILights V2 service: " << instance;
    ABinderProcess_joinThreadPool();
    return 1;
}
