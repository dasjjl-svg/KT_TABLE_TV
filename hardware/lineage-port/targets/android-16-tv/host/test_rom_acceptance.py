import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location("acceptance", Path(__file__).with_name("parse_rom_acceptance.py"))
acceptance = importlib.util.module_from_spec(spec)
spec.loader.exec_module(acceptance)


def fixture():
    fields = {"sdk": "36", "release": "16", "abi": "armeabi-v7a,armeabi", "hardware": "bigfish",
              "boot_completed": "1", "bootanim": "stopped", "kernel": "6.12.96-4k", "kernel_arch": "aarch64",
              "selinux": "Permissive", "simulated_audio_input": "true", "uptime": "800.12"}
    sections = {"mounts": "/dev/block/loop12 /system erofs ro 0 0\n/dev/block/loop14 /data ext4 rw 0 0",
                "block_devices": "", "loop_backing": "loop12 /lineage/system.img",
                "network_interfaces": "lo\neth0", "bluetooth_devices": "", "audio_cards": "0 [CT1105AIAO]",
                "input_devices": "", "graphics": "GLES: ANGLE (SwiftShader Device)", "vendor_services": "",
                "drm_plugins": "libdrmclearkeyplugin.so", "apps": "org.ct1105.homepanel.tv"}
    return "\n".join(["CT1105_BEGIN test_01", *[f"CT1105_FIELD {k} {v}" for k, v in fields.items()],
                      *[f"CT1105_SECTION {k}\n{v}" for k, v in sections.items()], "CT1105_END test_01"])


class AcceptanceTests(unittest.TestCase):
    def test_configuration_is_not_functional_success(self):
        result = acceptance.parse(fixture(), "test_01")
        self.assertTrue(result["checks"]["boot_completed"])
        self.assertTrue(result["checks"]["ethernet_interface_enumerated"])
        self.assertFalse(result["checks"]["wifi_interface_enumerated"])
        self.assertTrue(result["checks"]["software_renderer_reported"])
        self.assertIn("audible audio", result["not_tested"])
        self.assertEqual(result["status"], "collected_not_functionally_certified")

    def test_echoed_shell_command_is_not_frame(self):
        with self.assertRaises(ValueError):
            acceptance.parse("root:/ # printf 'CT1105_BEGIN test_01\\n'\nroot:/ # printf 'CT1105_END test_01\\n'", "test_01")

    def test_truncated_or_other_run_rejected(self):
        for data in [fixture().replace("CT1105_END test_01", ""), fixture().replace("test_01", "older")]:
            with self.assertRaises(ValueError):
                acceptance.parse(data, "test_01")

    def test_conflicting_or_missing_fields_rejected(self):
        for data in [fixture().replace("CT1105_FIELD sdk 36", ""),
                     fixture().replace("CT1105_FIELD sdk 36", "CT1105_FIELD sdk 36\nCT1105_FIELD sdk 22")]:
            with self.assertRaises(ValueError):
                acceptance.parse(data, "test_01")

    def test_internal_mount_and_device_detected(self):
        text = fixture().replace("CT1105_SECTION block_devices\n", "CT1105_SECTION block_devices\nmmcblk0\n")
        text = text.replace("/dev/block/loop14 /data", "/dev/block/mmcblk0p22 /data")
        result = acceptance.parse(text, "test_01")["checks"]
        self.assertTrue(result["internal_mount_detected"])
        self.assertTrue(result["internal_block_device_enumerated"])

    def test_rw_system_and_running_bootanim_not_pass(self):
        text = fixture().replace("erofs ro", "erofs rw").replace("bootanim stopped", "bootanim running")
        result = acceptance.parse(text, "test_01")["checks"]
        self.assertFalse(result["system_readonly"])
        self.assertFalse(result["boot_completed"])

    def test_uart_crlf_supported(self):
        self.assertTrue(acceptance.parse(fixture().replace("\n", "\r\n"), "test_01")["checks"]["boot_completed"])
        self.assertTrue(acceptance.parse(fixture().replace("\n", "\r\r\n"), "test_01")["checks"]["boot_completed"])

    def test_data_must_remain_writable_after_display_binds(self):
        mounts = ("/dev/block/loop14 /system/vendor/lib/libminigbm_gralloc.so ext4 ro 0 0\n"
                  "/dev/block/loop14 /system/vendor/bin/hw/android.hardware.graphics.composer3-service.ranchu ext4 ro 0 0\n")
        text = fixture().replace("CT1105_SECTION block_devices", mounts + "CT1105_SECTION block_devices")
        good = acceptance.parse(text, "test_01")["checks"]
        self.assertTrue(good["data_writable"])
        self.assertTrue(good["display_bind_mounts_readonly"])
        broken = text.replace("/data ext4 rw", "/data ext4 ro")
        self.assertFalse(acceptance.parse(broken, "test_01")["checks"]["data_writable"])
        broken = text.replace("libminigbm_gralloc.so ext4 ro", "libminigbm_gralloc.so ext4 rw")
        self.assertFalse(acceptance.parse(broken, "test_01")["checks"]["display_bind_mounts_readonly"])

    def test_missing_mounts_are_not_success(self):
        text = fixture().replace("/dev/block/loop14 /data ext4 rw 0 0", "")
        checks = acceptance.parse(text, "test_01")["checks"]
        self.assertFalse(checks["data_writable"])
        self.assertFalse(checks["display_bind_mounts_readonly"])

    def test_arm32_compat_uname_armv8l_recognized_as_arm64_kernel(self):
        v8 = fixture().replace("kernel_arch aarch64", "kernel_arch armv8l")
        v7 = fixture().replace("kernel_arch aarch64", "kernel_arch armv7l")
        self.assertTrue(acceptance.parse(v8, "test_01")["checks"]["arm64_kernel"])
        self.assertFalse(acceptance.parse(v7, "test_01")["checks"]["arm64_kernel"])

    def test_real_system_as_root_erofs_is_readonly(self):
        # The preserved Nov27 UART records loop12 mounted on / after SwitchRoot.
        data = fixture().replace("/dev/block/loop12 /system erofs ro", "/dev/block/loop12 / erofs ro")
        self.assertTrue(acceptance.parse(data, "test_01")["checks"]["system_readonly"])

    def test_unrelated_readonly_root_is_not_android_system(self):
        data = fixture().replace("/dev/block/loop12 /system erofs ro", "rootfs / rootfs ro")
        self.assertFalse(acceptance.parse(data, "test_01")["checks"]["system_readonly"])

    def test_mixed_64_bit_abi_is_not_32_bit_userspace(self):
        data = fixture().replace("CT1105_FIELD abi armeabi-v7a,armeabi", "CT1105_FIELD abi arm64-v8a,armeabi-v7a,armeabi")
        self.assertFalse(acceptance.parse(data, "test_01")["checks"]["arm32_userspace"])

    def test_system_as_root_mount(self):
        text = fixture().replace("/system erofs", "/ erofs")
        self.assertTrue(acceptance.parse(text, "test_01")["checks"]["system_readonly"])

    def test_mixed_abi_is_not_arm32_only(self):
        text = fixture().replace("abi armeabi-v7a", "abi arm64-v8a,armeabi-v7a")
        self.assertFalse(acceptance.parse(text, "test_01")["checks"]["arm32_userspace"])


if __name__ == "__main__":
    unittest.main()
