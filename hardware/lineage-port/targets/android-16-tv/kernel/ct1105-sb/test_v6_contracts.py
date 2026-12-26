#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Unit tests for CT1105-SB v6 contracts (IR keylayout, audio policy XML, display_v6_prepare.sh, thermal/DVFS DTS)."""

from __future__ import annotations

from pathlib import Path
import re
import subprocess
import unittest
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent

# Exact Linux input-event-codes.h numbers for all 62 entries in drivers/rc-kt-ct1105.c
LINUX_RC_KEYCODES = {
    "KEY_POWER": 116,
    "KEY_SLEEP": 142,
    "KEY_UP": 103,
    "KEY_DOWN": 108,
    "KEY_LEFT": 105,
    "KEY_RIGHT": 106,
    "KEY_OK": 352,
    "KEY_BACK": 158,
    "KEY_EXIT": 174,
    "KEY_HOME": 102,
    "KEY_MENU": 139,
    "KEY_MUTE": 113,
    "KEY_VOLUMEUP": 115,
    "KEY_VOLUMEDOWN": 114,
    "KEY_CHANNELUP": 402,
    "KEY_CHANNELDOWN": 403,
    "KEY_1": 2,
    "KEY_2": 3,
    "KEY_3": 4,
    "KEY_4": 5,
    "KEY_5": 6,
    "KEY_6": 7,
    "KEY_7": 8,
    "KEY_8": 9,
    "KEY_9": 10,
    "KEY_0": 11,
    "KEY_NUMERIC_STAR": 522,
    "KEY_NUMERIC_POUND": 523,
    "KEY_BACKSPACE": 14,
    "KEY_HANGEUL": 122,
    "KEY_PLAYPAUSE": 164,
    "KEY_STOPCD": 166,
    "KEY_FASTFORWARD": 208,
    "KEY_REWIND": 168,
    "KEY_RED": 398,
    "KEY_GREEN": 399,
    "KEY_YELLOW": 400,
    "KEY_BLUE": 401,
    "KEY_EPG": 365,
    "KEY_SEARCH": 217,
    "KEY_VOICECOMMAND": 582,
    "KEY_VOICEMAIL": 428,
    "KEY_BLUETOOTH": 237,
    "KEY_F2": 60,
    "KEY_F3": 61,
    "KEY_F4": 62,
    "KEY_F5": 63,
    "KEY_F6": 64,
    "KEY_F7": 65,
    "KEY_F8": 66,
    "KEY_WWW": 150,
    "KEY_F11": 87,
    "KEY_PHONE": 169,
    "KEY_MEDIA": 226,
    "BTN_0": 256,
    "BTN_1": 257,
    "BTN_2": 258,
    "BTN_3": 259,
    "BTN_4": 260,
    "BTN_9": 265,
    "BTN_TR": 311,
    "BTN_TR2": 313,
}


class V6ContractTests(unittest.TestCase):
    def test_ir_keylayout_covers_all_62_rc_scancodes(self) -> None:
        rc_txt = (HERE / "drivers/rc-kt-ct1105.c").read_text(encoding="utf-8")
        syms = re.findall(r"\{\s*0x[0-9a-fA-F]+,\s*((?:KEY|BTN)_[A-Z0-9_]+)\s*\}", rc_txt)
        self.assertEqual(len(syms), 62)

        kl_txt = (HERE / "keylayout/Vendor_0001_Product_0001_Version_0100.kl").read_text(encoding="utf-8")
        kl_map: dict[int, str] = {}
        for raw in kl_txt.splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            self.assertEqual(parts[0], "key")
            code = int(parts[1])
            self.assertNotIn(code, kl_map, f"Duplicate key {code} in .kl")
            kl_map[code] = parts[2]

        for sym in syms:
            self.assertIn(sym, LINUX_RC_KEYCODES)
            code = LINUX_RC_KEYCODES[sym]
            self.assertIn(code, kl_map, f"{sym} ({code}) missing from .kl")

        self.assertEqual(kl_map[352], "DPAD_CENTER")
        self.assertEqual(kl_map[174], "BACK")
        self.assertEqual(kl_map[102], "ASSIST")
        self.assertEqual(kl_map[61], "HOME")
        for line in kl_txt.splitlines():
            if line.startswith("key "):
                self.assertEqual(line.split()[3:], ["WAKE"])
        self.assertEqual(kl_map[122], "LANGUAGE_SWITCH")

    def test_product_remote_routes_genie_keys_through_the_global_receiver(self) -> None:
        target = HERE.parents[1]
        vendor = target / "device/kaon/ct1105_sb_android16/hw/hix5hd2-ir.kl"
        fallback = HERE / "keylayout/Vendor_0001_Product_0001_Version_0100.kl"

        def mapped_keys(path: Path) -> dict[int, list[str]]:
            return {int(parts[1]): parts[2:] for line in path.read_text().splitlines()
                    if (parts := line.split()) and parts[0] == "key"}

        baseline = mapped_keys(fallback)
        product = mapped_keys(vendor)
        self.assertEqual(product.keys(), baseline.keys())
        global_scans = {102, 116, 142, 428, 582}
        self.assertEqual({scan for scan in product if product[scan] != baseline[scan]}, global_scans)
        for scan in global_scans:
            self.assertEqual(product[scan], ["MACRO_4", "WAKE"])
        for scan in (116, 142, 265):
            self.assertEqual(baseline[scan], ["POWER", "WAKE"])
        self.assertEqual(product[265], ["POWER", "WAKE"])
        # Older images use Generic.kl for the front panel.
        front = vendor.with_name("ct1105-keys.kl")
        if front.is_file():
            self.assertEqual(mapped_keys(front)[116], ["POWER", "WAKE"])
        overlay = target / "apps/Ct1105RemoteKeyOverlay/res/xml/global_keys.xml"
        keys = ET.parse(overlay)
        for key, receiver in (("KEYCODE_MACRO_4", "org.ct1105.homepanel.tv/.GenieKeyReceiver"),
                              ("KEYCODE_PAIRING", "com.android.tv.settings/.GlobalKeyReceiver")):
            rule = keys.find(f"key[@keyCode='{key}']")
            self.assertIsNotNone(rule)
            self.assertEqual(rule.get("component"), receiver)
            self.assertEqual(rule.get("dispatchWhenNonInteractive"), "false")

    def test_physical_product_compiles_wake_bits_into_shared_framework_resources(self) -> None:
        device = HERE.parents[1] / "device/kaon/ct1105_sb_android16"
        overlay = "device/kaon/ct1105_sb_android16/hw/overlay"
        product = (device / "lineage_ct1105_sb_tv.mk").read_text()
        self.assertIn("ifeq ($(strip $(CT1105_SB_ANDROID16_HW_BRINGUP)),true)\n"
                      "$(call inherit-product, device/kaon/ct1105_sb_android16/hw/hw_bringup.mk)\nendif", product)
        hardware = (device / "hw/hw_bringup.mk").read_text().splitlines()
        self.assertIn(f"PRODUCT_PACKAGE_OVERLAYS += {overlay}", hardware)
        self.assertIn(f"PRODUCT_ENFORCE_RRO_EXCLUDED_OVERLAYS += {overlay}", hardware)
        resources = ET.parse(device / "hw/overlay/lineage-sdk/lineage/res/res/values/config.xml")
        wake = resources.find("integer[@name='config_deviceHardwareWakeKeys']")
        self.assertIsNotNone(wake)
        self.assertEqual(int(wake.text), 1 | 2 | 4 | 8 | 64)

    def test_audio_policy_xml_valid_and_complete(self) -> None:
        xml_path = HERE / "tools/audio_policy_configuration_v6.xml"
        root = ET.parse(xml_path).getroot()
        self.assertEqual(root.tag, "audioPolicyConfiguration")
        self.assertEqual(root.attrib.get("version"), "7.0")
        hrefs = [el.attrib.get("href") for el in root.findall(".//{http://www.w3.org/2001/XInclude}include")]
        for expected in (
            "primary_audio_policy_configuration.xml",
            "usb_audio_policy_configuration.xml",
            "r_submix_audio_policy_configuration.xml",
            "bluetooth_with_le_audio_policy_configuration_7_0.xml",
            "audio_policy_volumes.xml",
            "default_volume_tables.xml",
        ):
            self.assertIn(expected, hrefs)

    def test_display_v6_prepare_shell_syntax_and_safety(self) -> None:
        script = HERE / "display_v6_prepare.sh"
        proc = subprocess.run(["/bin/sh", "-n", str(script)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        txt = script.read_text(encoding="utf-8")
        # Never unmute speaker amplifier 0x3e
        self.assertNotIn("ct1105_amp_ctl", txt)
        # Powers on touch panel and sets safe awake backlight
        self.assertIn("tsppower 1", txt)
        self.assertIn("lcdpower 1", txt)
        self.assertIn("backlight 185", txt)
        # Dynamic Panfrost -> ANGLE fallback
        self.assertIn("/dev/dri/renderD128", txt)
        self.assertIn("persist.graphics.egl mesa", txt)
        self.assertIn("persist.graphics.egl angle", txt)

    def test_v6_dts_thermal_and_cpufreq_nodes(self) -> None:
        dts = (HERE / "hi3798cv200-ct1105-sb-v6-usb2hs.dts").read_text(encoding="utf-8")
        self.assertIn("hisilicon,hi3798cv200-tsensor", dts)
        self.assertIn("hisilicon,hi3798cv200-cpufreq", dts)
        self.assertIn("restricted-dma@37000000", dts)
        self.assertIn('compatible = "restricted-dma-pool";', dts)
        self.assertIn("memory-region = <&eth_dma_pool>;", dts)
        self.assertIn("temperature = <95000>;", dts)
        self.assertIn("temperature = <105000>;", dts)
        self.assertIn("temperature = <120000>;", dts)
        pan_dts = (HERE / "hi3798cv200-ct1105-sb-v6-panfrost-usb2hs.dts").read_text(encoding="utf-8")
        self.assertIn('compatible = "hisilicon,hi3798cv200-gpu-clk";', pan_dts)
        self.assertIn("clocks = <&gpu_clk>;", pan_dts)
        self.assertIn("operating-points-v2 = <&gpu_opp_table>;", pan_dts)
        self.assertIn('status = "okay";', pan_dts)

    def test_pm_thermal_never_fakes_42c_and_provides_gpu_crg_clock(self) -> None:
        drv = (HERE / "drivers/hisi_ct1105_pm_thermal.c").read_text(encoding="utf-8")
        # Defect 5 regression guard: never return fake 42.0 C on zero ADC samples
        self.assertNotIn("42000", drv)
        self.assertIn("if (avg == 0 || avg >= TSENSOR_ADC_MAX_RAW)", drv)
        self.assertIn("return -EIO;", drv)
        # Defect 2 regression guard: stock-verified GPU CRG clock provider + -ETIMEDOUT error propagation
        self.assertIn('CLK_OF_DECLARE(ct1105_gpu_clk, "hisilicon,hi3798cv200-gpu-clk"', drv)
        self.assertIn("#define PERI_CRG53_GPU_CTRL\t\t0x0d4U", drv)
        self.assertIn("#define PERI_CRG73_GPU_LP\t\t0x124U", drv)
        self.assertIn("static int ct1105_gpu_clk_set_mux_locked(", drv)
        self.assertIn("return -ETIMEDOUT;", drv)

    def test_wifi_and_audio_hal_build_scripts_match_android16_contracts(self) -> None:
        wifi_sh = (HERE / "build_ct1105_wifi_hal.sh").read_text(encoding="utf-8")
        # Defect 3 regression guard: must not link stub wifi_hal_fallback.cpp
        self.assertNotIn("wifi_hal_fallback.cpp", wifi_sh)
        self.assertIn("ct1105_wifi_vendor_hal.cpp", wifi_sh)
        self.assertIn("--export-dynamic-symbol=init_wifi_vendor_hal_func_table", wifi_sh)
        wifi_src = (HERE / "tools/ct1105_wifi_vendor_hal.cpp").read_text(encoding="utf-8")
        self.assertIn("init_wifi_vendor_hal_func_table", wifi_src)
        self.assertIn("NL80211_CMD_GET_WIPHY", wifi_src)
        # No fake WIFI_SUCCESS stubs for APF or periodic keepalive packet offload
        self.assertNotIn("fn->wifi_get_packet_filter_capabilities", wifi_src)
        self.assertNotIn("fn->wifi_set_packet_filter", wifi_src)
        self.assertNotIn("fn->wifi_read_packet_filter", wifi_src)
        self.assertNotIn("fn->wifi_start_sending_offloaded_packet", wifi_src)
        self.assertNotIn("fn->wifi_stop_sending_offloaded_packet", wifi_src)
        self.assertNotIn("fn->wifi_configure_nd_offload", wifi_src)

        v6_sh = (HERE / "build_ct1105_v6_hals.sh").read_text(encoding="utf-8")
        # Defect 4 regression guard: headers must be generated from audio.core/current (V4) matching audio.core-V4-ndk.so
        self.assertIn('AUDIO_CORE_V4="/source/hardware/interfaces/audio/aidl/aidl_api/android.hardware.audio.core/current"', v6_sh)
        self.assertIn('--previous_api_dir="$AUDIO_CORE_V3"', v6_sh)
        self.assertIn("android.hardware.audio.core-V4-ndk.so", v6_sh)

    def test_vdp_late_initcall_and_vintf_apex_deduplication(self) -> None:
        vdp_drv = (HERE / "drivers/drm_ct1105_vdp.c").read_text(encoding="utf-8")
        self.assertNotIn("module_platform_driver(ct1105_vdp_platform_driver);", vdp_drv)
        self.assertIn("late_initcall(ct1105_vdp_driver_init);", vdp_drv)

        host_dir = HERE.parents[1] / "host"
        for script_name in ("patch_system_full_v6.py", "patch_system_vdp_c2_v7.py"):
            src = (host_dir / script_name).read_text(encoding="utf-8")
            # Must not duplicate APEX-provided FqInstances in /vendor/etc/vintf/manifest/
            for apex_owned in (
                "<fqname>IBluetoothAudioProviderFactory/default</fqname>",
                "<fqname>IWifi/default</fqname>",
                "<fqname>IFactory/default</fqname>",
                "<fqname>IConfig/default</fqname>",
                "<fqname>IModule/default</fqname>",
                "<fqname>IModule/bluetooth</fqname>",
                "<fqname>IModule/r_submix</fqname>",
            ):
                self.assertNotIn(apex_owned, src, f"{apex_owned} duplicated in {script_name}")
            # USB audio module is not in com.android.hardware.audio APEX and must remain declared
            self.assertIn("<fqname>IModule/usb</fqname>", src)
            # Must not duplicate APEX-owned service definitions in /vendor/etc/init/
            self.assertNotIn("service vendor.audio-hal-aidl", src, f"duplicate audio-hal-aidl in {script_name}")
            self.assertNotIn("service vendor.wifi_hal_legacy", src, f"duplicate wifi_hal_legacy in {script_name}")
            self.assertNotIn("interface aidl android.hardware.wifi.IWifi/default", src, f"duplicate IWifi/default in {script_name}")

        audio_main = (HERE / "tools/ct1105_audio_main.cpp").read_text(encoding="utf-8")
        self.assertIn("android.hardware.audio.effect.service-aidl.example", audio_main)
        self.assertIn("::access(kApexEffectService, X_OK) == 0", audio_main)

        for prep_name in ("display_v6_prepare.sh", "display_v7_prepare.sh"):
            prep_txt = (HERE / prep_name).read_text(encoding="utf-8")
            self.assertIn("hal_audio_default_exec", prep_txt)
            self.assertIn("hal_wifi_default_exec", prep_txt)
            self.assertIn("/apex/com.android.hardware.audio/bin/hw/android.hardware.audio.service-aidl.example", prep_txt)
            self.assertIn("/apex/com.android.hardware.wifi/bin/hw/android.hardware.wifi-service", prep_txt)

        for kbuild_name in ("build_ct1105_v6_kernel.sh", "build_ct1105_v7_kernel.sh"):
            kb_txt = (HERE / kbuild_name).read_text(encoding="utf-8")
            self.assertIn("CONFIG_DMA_RESTRICTED_POOL=y", kb_txt)
            self.assertIn("drivers/net/phy/realtek.c", kb_txt)
            self.assertIn("drivers/net/ethernet/hisilicon/hix5hd2_gmac.c", kb_txt)
            self.assertIn("dma_set_mask_and_coherent(dev, DMA_BIT_MASK(32))", kb_txt)
            self.assertIn("dev->bus_dma_limit = DMA_BIT_MASK(30)", kb_txt)
            self.assertIn("drivers/media/rc/ir-hix5hd2.c", kb_txt)
            self.assertIn("(IR_CFG_SYMBOL_MAXWIDTH & IR_CFG_WIDTH_MASK) << IR_CFG_WIDTH_SHIFT", kb_txt)
            self.assertIn("!(readl_relaxed(priv->base + 0x44) & IR_ENABLE_EN)", kb_txt)
            self.assertNotIn('CLK_SET_RATE_PARENT, 0x6C, 0, 0', kb_txt)

        for script_name in ("patch_system_full_v6.py", "patch_system_vdp_c2_v7.py"):
            src = (host_dir / script_name).read_text(encoding="utf-8")
            self.assertIn("<fqname>IDrmFactory/clearkey</fqname>", src)
            self.assertIn("service vendor.drm-clearkey /data/local/tmp/clearkey_hal", src)
            self.assertIn("on property:sys.boot_completed=1", src)
            self.assertIn("service ct1105-voice /system/bin/sh /data/local/tmp/voice_boot.sh", src)

        for prep_name in ("display_v6_prepare.sh", "display_v7_prepare.sh"):
            prep_txt = (HERE / prep_name).read_text(encoding="utf-8")
            self.assertIn("hal_drm_clearkey_aidl_exec", prep_txt)
            self.assertIn("/system/product/app/HomeBrowserTV/HomeBrowserTV.apk", prep_txt)
            self.assertIn("/system/product/app/HomePanelTV/HomePanelTV.apk", prep_txt)
            self.assertIn("android.hardware.microphone.xml", prep_txt)

        voice_boot = HERE / "voice_boot.sh"
        vproc = subprocess.run(["/bin/sh", "-n", str(voice_boot)], capture_output=True, text=True)
        self.assertEqual(vproc.returncode, 0, vproc.stderr)
        vb_txt = voice_boot.read_text(encoding="utf-8")
        # Only allow removal of obsolete executables. Neither the amplifier
        # control tool nor the old voice daemon may run during startup.
        commands = vb_txt.replace("\\\n", " ").splitlines()
        for binary in ("ct1105_amp_ctl", "ct1105_whisperd"):
            for cmd in (line.strip() for line in commands if binary in line):
                self.assertTrue(cmd.startswith("rm -f "), cmd)
                self.assertIn(f'"$patches/{binary}"', cmd)
                self.assertNotRegex(cmd.removesuffix(" 2>/dev/null || true"), r"[;&|\x60]|\$\(")
        self.assertIn("org.smarttube.stable", vb_txt)
        self.assertIn("net.laftel.tvapp.gts", vb_txt)
        self.assertIn("com.metrolist.music", vb_txt)
        self.assertIn("android.hardware.drm-service.widevine", vb_txt)

        cx_src = (HERE / "tools/ct1105_cx20921_ctl.c").read_text(encoding="utf-8")
        self.assertIn('#define CX20921_I2C_BUS\t\t2', cx_src)
        self.assertIn('#define CX20921_I2C_ADDR\t0x41U', cx_src)
        self.assertNotIn("/dev/i2c-3", cx_src)
        self.assertNotIn("0x3e", cx_src.split("*/", 1)[1])  # never addresses speaker amp 0x3e in code

        aiao_src = (HERE / "drivers/snd_ct1105_aiao.c").read_text(encoding="utf-8")
        self.assertIn('#define AIAO_RX0_BASE\t\t0x1000U', aiao_src)
        self.assertIn('snd_pcm_new(card, "CT1105 AIAO PCM", 0, 1, 1, &chip->pcm)', aiao_src)
        self.assertIn('"Capture Switch"', aiao_src)
        self.assertIn('"Capture Volume"', aiao_src)

        usb_init_src = (HERE / "drivers/hisi_ct1105_usb_init.c").read_text(encoding="utf-8")
        self.assertIn("writel(readl(g3 + PL061_GPIO_DIR) | 0x15U, g3 + PL061_GPIO_DIR);", usb_init_src)
        self.assertIn("writel(0x04U, g3 + (0x04U << 2));", usb_init_src)

        whisperd_src = (HERE / "tools/ct1105_whisperd.cpp").read_text(encoding="utf-8")
        self.assertIn("htonl(INADDR_LOOPBACK)", whisperd_src)
        self.assertIn("whisper_init_from_file_with_params", whisperd_src)

        usb2hs_launcher = (HERE.parents[1] / "launcher/uart_usb_coldboot_usb2hs.py").read_text(encoding="utf-8")
        self.assertIn("RTK_TSP_STUB_03000600", usb2hs_launcher)
        self.assertIn('"go 0x03000600"', usb2hs_launcher)
        self.assertIn('"mw.l 0xf8a80010 0xfff9ffff"', usb2hs_launcher)
        self.assertIn('"md.l 0xf8a80010 1"', usb2hs_launcher)

        prep_hw_txt = (HERE / "prepare_hw_boot.py").read_text(encoding="utf-8")
        self.assertIn("def patch_bl31_unlock_ns_peripherals(", prep_hw_txt)
        self.assertIn("PATCHED_BL31_UNLOCK_NS_SHA256 =", prep_hw_txt)
        self.assertIn("0xF2BF1500", prep_hw_txt)
        self.assertIn("0x12A000C1", prep_hw_txt)
        self.assertIn('androidboot.audio.tinyalsa.simulate_input = "false"', prep_hw_txt)
        self.assertNotIn('androidboot.audio.tinyalsa.simulate_input = "true"', prep_hw_txt)

        for cand_builder in ("build_candidate_full_v6.py", "build_candidate_vdp_c2_v7.py"):
            cb_txt = (host_dir / cand_builder).read_text(encoding="utf-8")
            self.assertIn('"--unlock-ns-peripherals"', cb_txt)
            self.assertIn('"HomePanelTV.apk": ROOT / "runtime/lineage-23.2/apps/HomePanelTV-system.apk"', cb_txt)

        v7_hals = (HERE / "build_ct1105_v7_hals.sh").read_text(encoding="utf-8")
        self.assertIn("drmDropMaster(fd)", v7_hals)
        self.assertNotIn("-llog -lsync -lui -lutils -lyuv", v7_hals)

        disp_v7 = (HERE / "display_v7_prepare.sh").read_text(encoding="utf-8")
        proc = subprocess.run(["/bin/sh", "-n", str(HERE / "display_v7_prepare.sh")], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("hal_graphics_composer_default_exec", disp_v7)
        self.assertIn("same_process_hal_file", disp_v7)
        self.assertIn("*HDMI-A-1*)", disp_v7)
        self.assertNotIn("ct1105_amp_ctl", disp_v7)


if __name__ == "__main__":
    unittest.main()
