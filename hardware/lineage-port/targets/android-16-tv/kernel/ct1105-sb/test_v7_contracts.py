#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Unit tests for CT1105-SB v7 contracts (Native Hi3798CV200 VDP KMS, Codec2 V1 XML/HAL, display_v7_prepare.sh, system patcher extents)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
TARGET_ROOT = HERE.parent.parent


class V7ContractTests(unittest.TestCase):
    def test_v7_bt2_preserves_panel_and_delays_one_request_until_display_ready(self) -> None:
        recipe = (HERE / "build_ct1105_v7_kernel.sh").read_text()
        name = "hisi_ct1105_usb_init.c"
        original = (HERE / "drivers" / name).read_text()
        self.assertIn('cp "$SB_K/ct1105-bt2.dtsi" "$WORK_HOST/inputs/"', recipe)
        self.assertLess(recipe.index('cp "$SB_K/drivers/' + name), recipe.index("ct1105-bt2.patch"))
        with tempfile.TemporaryDirectory() as tmp:
            staged = Path(tmp) / name
            staged.write_text(original)
            subprocess.run(["patch", "-s", "-f", "-F", "0", "-p2", "-d", tmp],
                           input=(HERE / "drivers/ct1105-bt2.patch").read_bytes(), check=True)
            driver = staged.read_text()
        panel = " * The front panel uses BOTH"
        self.assertEqual(driver[driver.index(panel):], original[original.index(panel):])
        self.assertIn("writel(readl(g3 + PL061_GPIO_DIR) | 0x11U,", driver)
        self.assertNotIn("writel(0x04U, g3 +", driver)
        self.assertIn("atomic_cmpxchg(&bt2_attempted, 0, 1)", driver)
        self.assertIn("!bus.root || bus.attached", driver)
        dts = (HERE / "hi3798cv200-ct1105-sb-v7-usb2hs.dts").read_text()
        self.assertTrue(dts.rstrip().endswith('#include "ct1105-bt2.dtsi"'))
        pins = " ".join((HERE / "ct1105-bt2.dtsi").read_text().split())
        self.assertIn("&range 24 2 1 &range 26 1 2 &range 27 1 1", pins)
        script = (HERE / "display_v7_prepare.sh").read_text()
        self.assertLess(script.index("v7 native VDP KMS ready"), script.index("bt2_main()"))
        self.assertEqual(script.count("bt2_main || :"), 1)
        self.assertIn('while [ "$bt2_i" -lt 100 ]', script)
        self.assertIn('getprop init.svc.mediaextractor', script)
        self.assertIn('for bt2_hci in /sys/class/bluetooth/hci*', script)

    def test_codec_wrapper_dependencies_reject_the_avc_abi_for_hevc(self) -> None:
        recipe = (HERE / "build_ct1105_v7_hals.sh").read_text()
        guard = recipe.split("# Check the actual dependencies emitted", 1)[1].split("\n", 1)[1]
        guard = guard.split('\n"$CLANG_DIR/bin/clang++"', 1)[0]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            obj = root / "obj/c2"
            obj.mkdir(parents=True)
            for codec, headers in (("libavc", "decoder"), ("libhevc", "common")):
                includes = root / "src" / codec / headers
                (obj / f"{codec}-wrapper.d").write_text(
                    f"wrapper.o: {includes}/iv.h {includes}/ivd.h\n")
            command = ["bash", "-ec", 'T="$1"\n' + guard, "check", str(root)]
            subprocess.run(command, check=True)
            good = obj / "libhevc-wrapper.d"
            good.write_text(good.read_text().replace("libhevc/common", "libavc/decoder"))
            rejected = subprocess.run(command, capture_output=True, text=True)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn("Missing libhevc/common/iv.h", rejected.stderr)

    def test_vsync_worker_sets_normal_policy_and_thread_nice(self) -> None:
        recipe = (HERE / "build_ct1105_v7_hals.sh").read_text()
        worker = recipe.split('s = s.replace(worker, worker + """', 1)[1].split('""")', 1)[0]
        # Both calls target the calling worker on Linux. A failed policy change must
        # skip the nice adjustment, leaving any inherited real-time policy alone.
        self.assertIn("const struct sched_param normal = {};", worker)
        self.assertIn("if (sched_setscheduler(0, SCHED_OTHER, &normal) == -1)", worker)
        self.assertIn("} else if (setpriority(PRIO_PROCESS, 0, ANDROID_PRIORITY_DISPLAY) == -1)", worker)
        self.assertNotIn("SCHED_FIFO", worker)
        self.assertIn('worker = "void VsyncThread::threadLoop() {"', recipe)

    def test_v7_packages_current_manual_speaker_cli_and_verifies_ext4_readback(self) -> None:
        recipe = HERE / "build_ct1105_amp_ctl.sh"
        subprocess.run(["bash", "-n", str(recipe)], check=True)
        source = recipe.read_text()
        for part in ("aarch64-linux-android36-clang", "-static", "tools/ct1105_amp_ctl.c",
                     "experimental-aiao-amp/amp_core.c"):
            self.assertIn(part, source)
        producer = (TARGET_ROOT / "host/build_candidate_vdp_c2_v7.py").read_text()
        self.assertIn('SB_K / "build_ct1105_amp_ctl.sh", amp_ctl', producer)
        self.assertIn('"ct1105_amp_ctl": amp_ctl', producer)
        self.assertIn("verify_preinit(amp_ctl.read_bytes())", producer)
        self.assertIn("verify_ext4_payload(userdata, {**patches", producer)
        self.assertNotIn("ct1105_amp_ctl", (HERE / "display_v7_prepare.sh").read_text())
        for line in (HERE / "voice_boot.sh").read_text().splitlines():
            if "ct1105_amp_ctl" in line:
                self.assertTrue(line.strip().startswith('"$patches/ct1105_amp_ctl" \\') or "rm -f" in line, line)

    def test_vdp_kms_driver_hardware_invariants(self) -> None:
        drv = (HERE / "drivers/drm_ct1105_vdp.c").read_text(encoding="utf-8")
        # Verified G0 pixel format encodings from stock OPTM_GfxSetLayerDataFmt
        self.assertIn("#define G0_CTRL_IFMT_RGB565\t\t0x00000042U", drv)
        self.assertIn("#define G0_CTRL_IFMT_ARGB8888\t\t0x00000068U", drv)
        self.assertIn("#define G0_CTRL_IFMT_ABGR8888\t\t0x000000efU", drv)
        # Verified V0 NV12/NV21 control bits & raw byte stride
        self.assertIn("#define V0_CTRL_IFMT_SP420\t\t0x00000003U", drv)
        self.assertIn("#define V0_CTRL_NOSEC_FLAG\t\tBIT(10)", drv)
        self.assertIn("#define V0_CTRL_UVORDER_NV12\t\tBIT(11)", drv)
        self.assertIn("((fb->pitches[1] & 0xffffU) << 16) | (fb->pitches[0] & 0xffffU)", drv)
        # Verified CBM_MIX1 layer composition modes (VP0 under GP0, VP0 fullscreen, GP0 only)
        self.assertIn("#define CBM_MIX1_GP0_ONLY\t\t0x00000002U", drv)
        self.assertIn("#define CBM_MIX1_VP0_UNDER_GP0\t\t0x00000021U", drv)
        self.assertIn("#define VDP_MAX_DDR_END\t\t\t0x7bf00000ULL", drv)
        self.assertIn('.compatible = "hisilicon,hi3798cv200-vdp"', drv)
        self.assertIn('#define DRIVER_NAME\t\t\t"hisi-vdp"', drv)

    def test_v7_dts_vdp_and_cma_contracts(self) -> None:
        dts = (HERE / "hi3798cv200-ct1105-sb-v7-usb2hs.dts").read_text(encoding="utf-8")
        self.assertIn("/delete-node/ framebuffer@3e000000;", dts)
        self.assertIn("linux,cma@20000000", dts)
        self.assertIn("reg = <0x0 0x20000000 0x0 0x14000000>;", dts)
        self.assertIn("reusable;", dts)
        self.assertIn("linux,cma-default;", dts)
        self.assertIn('compatible = "hisilicon,hi3798cv200-vdp";', dts)
        self.assertIn("interrupts = <GIC_SPI 90 IRQ_TYPE_LEVEL_HIGH>;", dts)
        self.assertIn('compatible = "hisilicon,hi3798cv200-vdec";', dts)
        self.assertIn("interrupts = <GIC_SPI 95 IRQ_TYPE_LEVEL_HIGH>;", dts)

        pan_dts = (HERE / "hi3798cv200-ct1105-sb-v7-panfrost-usb2hs.dts").read_text(encoding="utf-8")
        self.assertIn('#include "hi3798cv200-ct1105-sb-v7-usb2hs.dts"', pan_dts)
        self.assertIn('compatible = "hisilicon,hi3798cv200-gpu-clk";', pan_dts)
        self.assertIn("clocks = <&gpu_clk>;", pan_dts)
        self.assertIn("operating-points-v2 = <&gpu_opp_table>;", pan_dts)
        self.assertIn('status = "okay";', pan_dts)

    def test_media_codecs_v7_xml_software_class_and_ranks(self) -> None:
        codecs_xml = HERE / "tools/media_codecs_v7.xml"
        root = ET.parse(codecs_xml).getroot()
        self.assertEqual(root.tag, "MediaCodecs")
        decoders = {
            el.attrib["name"]: el
            for el in root.findall("./Decoders/MediaCodec")
        }
        expected = {
            "c2.ct1105.avc.decoder": "video/avc",
            "c2.ct1105.hevc.decoder": "video/hevc",
            "c2.ct1105.vp8.decoder": "video/x-vnd.on2.vp8",
            "c2.ct1105.vp9.decoder": "video/x-vnd.on2.vp9",
            "c2.ct1105.av1.decoder": "video/av01",
        }
        for name, mime in expected.items():
            self.assertIn(name, decoders)
            el = decoders[name]
            self.assertEqual(el.attrib.get("type"), mime)
            self.assertEqual(el.attrib.get("rank"), "6" if name == "c2.ct1105.av1.decoder" else "8")
            self.assertIsNotNone(el.find('Attribute[@name="software-codec"]'))

        perf_xml = HERE / "tools/media_codecs_performance_v7.xml"
        perf_root = ET.parse(perf_xml).getroot()
        self.assertEqual(perf_root.tag, "MediaCodecs")
        # Keep historical measurements attached to their original decoders.
        # VP8 has no published measurement set in this XML yet.
        perf_expected = dict(expected)
        del perf_expected["c2.ct1105.vp8.decoder"]
        perf_expected["c2.android.av1-dav1d.decoder"] = perf_expected.pop("c2.ct1105.av1.decoder")
        entries = perf_root.findall("./Decoders/MediaCodec")
        self.assertEqual({el.attrib["name"]: el.attrib["type"] for el in entries}, perf_expected)
        self.assertEqual(len(entries), len(perf_expected))
        for entry in entries:
            self.assertEqual(entry.get("update"), "true")
            self.assertIsNotNone(entry.find('Limit[@name="measured-frame-rate-1280x720"]'))

    def test_c2_service_source_contracts(self) -> None:
        src = (HERE / "tools/ct1105_c2_service.cpp").read_text(encoding="utf-8")
        for dec in (
            "c2.ct1105.avc.decoder",
            "c2.ct1105.hevc.decoder",
            "c2.ct1105.vp8.decoder",
            "c2.ct1105.vp9.decoder",
            "c2.ct1105.av1.decoder",
        ):
            self.assertIn(dec, src)
        self.assertIn("SetPreferredCodec2ComponentStore", src)
        self.assertIn('IComponentStore::descriptor) + "/default"', src)

    def test_display_v7_prepare_shell_syntax_and_safety(self) -> None:
        script = HERE / "display_v7_prepare.sh"
        proc = subprocess.run(["/bin/sh", "-n", str(script)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        txt = script.read_text(encoding="utf-8")
        # Speaker amp 0x3e must NEVER be unmuted automatically
        self.assertNotIn("ct1105_amp_ctl", txt)
        #Overlays both audio_policy and media_codecs via read-only /system/vendor/etc overlayfs
        self.assertIn("media_codecs.xml", txt)
        self.assertIn("media_codecs_performance.xml", txt)
        self.assertIn("audio_policy_configuration.xml", txt)
        self.assertIn("android.hardware.microphone.xml", txt)
        # Prefers HDMI-A-1 (hisi-vdp) before Unknown-1 (simpledrm fallback)
        self.assertLess(txt.index("card0-HDMI-A-1/status"), txt.index("card0-Unknown-1/status"))

    def test_vdp_v0_overlay_defaults_on_unless_explicitly_disabled(self) -> None:
        for name in ("display_v7_prepare.sh", "voice_boot.sh"):
            txt = (HERE / name).read_text(encoding="utf-8")
            self.assertNotIn("ct1105_v0_unmap_filter", txt, name)
            self.assertIn('if [ "$(getprop persist.ct1105.vdp.overlay.force)" = "false" ]; then', txt, name)
            self.assertIn("setprop persist.ct1105.vdp.overlay true", txt, name)

    def test_display_v7_prepare_raises_usb_read_ahead_before_android_starts(self) -> None:
        txt = (HERE / "display_v7_prepare.sh").read_text(encoding="utf-8")
        self.assertIn("for ra in /sys/block/", txt)
        start = txt.index("for ra in /sys/block/")
        loop = txt[start:txt.index("\ndone\n", start) + len("\ndone\n")]
        # Same place as before 7d69aa9: after zram setup, before the display hand-off can exit.
        self.assertLess(txt.index("\nconfigure_zram\n"), start)
        self.assertLess(start, txt.index('found_conn=""'))
        with tempfile.TemporaryDirectory() as directory:
            nodes = [Path(directory) / f"sys/block/{disk}/queue/read_ahead_kb" for disk in ("sda", "sdb")]
            command = loop.replace("/sys/", f"{directory}/sys/")
            nodes[0].parent.mkdir(parents=True)
            nodes[0].write_text("128\n")
            # A missing second disk must not stop the script (set -eu).
            subprocess.run(["/bin/sh", "-eu", "-c", command], check=True)
            self.assertEqual(nodes[0].read_text(), "256\n")
            nodes[1].parent.mkdir(parents=True)
            nodes[1].write_text("128\n")
            subprocess.run(["/bin/sh", "-eu", "-c", command], check=True)
            self.assertEqual([node.read_text() for node in nodes], ["256\n"] * 2)

    def test_display_v7_prepare_sets_the_dalvik_heap_before_anything_can_fail(self) -> None:
        txt = (HERE / "display_v7_prepare.sh").read_text(encoding="utf-8")
        heap = {"heapstartsize": "8m", "heapgrowthlimit": "192m", "heapsize": "384m",
                "heaptargetutilization": "0.75", "heapminfree": "2m", "heapmaxfree": "8m"}
        lines = [f"setprop dalvik.vm.{key} {value} 2>/dev/null || true\n" for key, value in heap.items()]
        # Zygote falls back to a 16 MiB heap if a set -eu abort skips these lines.
        first_command = txt.index("\nif ")
        for line in lines:
            self.assertEqual(txt.count(line), 1, line)
            self.assertLess(txt.index(line), first_command)
        self.assertEqual(txt.count("setprop dalvik.vm.heap"), len(lines))

    def test_patch_system_v7_inline_slots_fit_and_parse(self) -> None:
        patcher_path = TARGET_ROOT / "host/patch_system_vdp_c2_v7.py"
        spec = importlib.util.spec_from_file_location("patch_system_vdp_c2_v7", patcher_path)
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        xml_slots = [
            (mod.NEW_MANIFEST_BODY, mod.MANIFEST_BYTES),
            (mod.NEW_CAS_VINTF_BODY, mod.CAS_VINTF_BYTES),
            (mod.NEW_SUPP_VINTF_BODY, mod.SUPP_VINTF_BYTES),
            (mod.NEW_HEALTH_VINTF_BODY, mod.HEALTH_VINTF_BYTES),
            (mod.NEW_SECURECLOCK_VINTF_BODY, mod.SECURECLOCK_VINTF_BYTES),
            (mod.NEW_KEYMINT_VINTF_BODY, mod.KEYMINT_VINTF_BYTES),
        ]
        for body, size in xml_slots:
            padded = mod.pad_xml(body, size)
            self.assertEqual(len(padded), size)
            ET.fromstring(padded.decode("utf-8"))

        self.assertIn("android.hardware.media.c2", mod.NEW_SUPP_VINTF_BODY)
        self.assertIn("IComponentStore/default", mod.NEW_SUPP_VINTF_BODY)

        rc_padded = mod.pad_rc(mod.HEALTH_AND_C2_RC, mod.HEALTH_RC_BYTES)
        self.assertEqual(len(rc_padded), mod.HEALTH_RC_BYTES)
        self.assertIn("service vendor.media.c2-ct1105 /data/local/tmp/c2_hal", mod.HEALTH_AND_C2_RC)
        self.assertIn("service vendor.health-default", mod.HEALTH_AND_C2_RC)


if __name__ == "__main__":
    unittest.main()
