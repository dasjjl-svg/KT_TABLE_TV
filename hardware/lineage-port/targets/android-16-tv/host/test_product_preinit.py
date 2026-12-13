#!/usr/bin/env python3
"""Ramdisk /init, preinit receipt and companion-binary checks of the product and candidate builders."""
import gzip
import hashlib
import json
from pathlib import Path
import stat
import struct
import tempfile
import unittest
from unittest import mock

import build_homepanel_product as product
import build_product_liveusb_candidate as candidate
from build_liveusb_candidate import BOOTCONFIG_MAGIC, align, split_ramdisk, write_cpio

CONFIG = b'androidboot.hardware = "bigfish"\n'
V2_INIT = b"\x7fELF-v2-preinit"
V3_INIT = b"\x7fELF-v3-preinit-direct-io"


def entry(name, body=b"", mode=stat.S_IFREG | 0o755):
    return name, [1, mode, 0, 0, 1, 0, len(body), 0, 0, 0, 0, len(name.encode()) + 1, 0], body


def ramdisk(init=V2_INIT, extra=()):
    records = [entry("init", init, stat.S_IFREG | 0o750),
               entry("ct1105_boot_sync/voice_boot.sh", b"#!/system/bin/sh\nold\n"),
               entry("ct1105_boot_sync/display_prepare.sh", b"#!/system/bin/sh\nold display\n"),
               *extra,
               entry("TRAILER!!!", b"", 0)]
    body = gzip.compress(write_cpio(records), mtime=0)
    body += bytes(align(len(body)) - len(body))
    return body + CONFIG + struct.pack("<II", len(CONFIG), sum(CONFIG) & 0xffffffff) + BOOTCONFIG_MAGIC


def sha(data):
    return hashlib.sha256(data).hexdigest()


class UpdateRamdiskTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.base, self.out = root / "base", root / "out"
        self.base.mkdir()
        self.out.mkdir()
        (self.base / "default.ramdisk").write_bytes(ramdisk())
        self.script = root / "voice_boot.sh"
        self.script.write_bytes(b"#!/system/bin/sh\nnew\n")
        self.preinit = root / "liveusb_preinit"
        self.preinit.write_bytes(V3_INIT)
        self.variant = {"output_file": "default.ramdisk",
                        "output_ramdisk_sha256": sha((self.base / "default.ramdisk").read_bytes())}

    def tearDown(self):
        self.tmp.cleanup()

    def entries(self):
        return {name: (fields, body) for name, fields, body in
                split_ramdisk((self.out / "default.ramdisk").read_bytes())[0]}

    def test_installs_the_preinit_as_init_and_records_it(self):
        product.update_ramdisk(self.base, self.out, self.variant, {"voice_boot.sh": self.script}, self.preinit)
        entries = self.entries()
        self.assertEqual(entries["init"][1], V3_INIT)
        self.assertEqual(entries["init"][0][1], stat.S_IFREG | 0o750)
        self.assertEqual(entries["ct1105_boot_sync/voice_boot.sh"][1], b"#!/system/bin/sh\nnew\n")
        self.assertEqual(entries["ct1105_boot_sync/display_prepare.sh"][1], b"#!/system/bin/sh\nold display\n")
        self.assertEqual(self.variant["changed_files"], ["ct1105_boot_sync/voice_boot.sh", "init"])
        self.assertEqual(self.variant["preinit_sha256"], sha(V3_INIT))
        self.assertEqual(split_ramdisk((self.out / "default.ramdisk").read_bytes())[1], CONFIG)

    def test_without_a_preinit_keeps_and_records_the_parent_init(self):
        product.update_ramdisk(self.base, self.out, self.variant, {"voice_boot.sh": self.script})
        self.assertEqual(self.entries()["init"][1], V2_INIT)
        self.assertNotIn("init", self.variant["changed_files"])
        self.assertEqual(self.variant["preinit_sha256"], sha(V2_INIT))

    def test_early_wifi_preserves_product_calibration_and_existing_contents_on_rebuild(self):
        firmware = {name: ('product-' + name).encode() for name in product.ATH10K_FILES}
        product.update_ramdisk(self.base, self.out, self.variant, {}, wifi_firmware=firmware)
        entries = self.entries()
        prefix = 'lib/firmware/' + product.ATH10K_HW + '/'
        for name, body in firmware.items():
            fields, contents = entries[prefix + name]
            self.assertEqual((fields[1], contents), (stat.S_IFREG | 0o644, body))
        self.assertEqual(entries["init"][1], V2_INIT)
        self.assertEqual(sorted(prefix + name for name in firmware), self.variant['changed_files'])
        (self.base / 'default.ramdisk').write_bytes((self.out / 'default.ramdisk').read_bytes())
        previous = self.variant['output_ramdisk_sha256']
        product.update_ramdisk(self.base, self.out, self.variant, {}, wifi_firmware=firmware)
        self.assertEqual(self.variant['changed_files'], [])
        self.assertEqual(self.variant['output_ramdisk_sha256'], previous)

    def test_rejects_a_ramdisk_without_init(self):
        records = [entry("ct1105_boot_sync/voice_boot.sh", b"old"), entry("TRAILER!!!", b"", 0)]
        body = gzip.compress(write_cpio(records), mtime=0)
        body += bytes(align(len(body)) - len(body))
        raw = body + CONFIG + struct.pack("<II", len(CONFIG), sum(CONFIG) & 0xffffffff) + BOOTCONFIG_MAGIC
        (self.base / "default.ramdisk").write_bytes(raw)
        self.variant["output_ramdisk_sha256"] = sha(raw)
        # Without a preinit the boot-sync check passes, so only the /init count check can reject it.
        with self.assertRaisesRegex(ValueError, "Expected one /init"):
            product.update_ramdisk(self.base, self.out, self.variant, {"voice_boot.sh": self.script})
        with self.assertRaises(ValueError):
            product.update_ramdisk(self.base, self.out, self.variant, {"voice_boot.sh": self.script}, self.preinit)

    def test_rejects_a_changed_parent_ramdisk(self):
        self.variant["output_ramdisk_sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            product.update_ramdisk(self.base, self.out, self.variant, {}, self.preinit)


class CompiledPreinitTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name)
        self.source = self.ws / product.PREINIT_SOURCE_REL
        self.source.parent.mkdir(parents=True)
        self.source.write_text("int main_preinit(void) { return 0; }\n")
        self.compiled = self.ws / product.PREINIT_DIR
        self.compiled.mkdir(parents=True)
        (self.compiled / "liveusb_preinit").write_bytes(V3_INIT)

    def tearDown(self):
        self.tmp.cleanup()

    def report(self, source_sha=None, binary_sha=None):
        (self.compiled / "build-report.json").write_text(json.dumps({
            "source_inputs": {product.PREINIT_SOURCE_REL: source_sha or sha(self.source.read_bytes())},
            "liveusb_preinit": {"sha256": binary_sha or sha(V3_INIT)},
        }))

    def test_accepts_a_binary_built_from_the_current_source(self):
        self.report()
        self.assertEqual(product.compiled_preinit(self.ws), self.compiled / "liveusb_preinit")

    def test_rejects_a_build_report_older_than_the_source(self):
        self.report(source_sha="1" * 64)
        with self.assertRaises(ValueError):
            product.compiled_preinit(self.ws)

    def test_rejects_a_binary_that_differs_from_its_report(self):
        self.report(binary_sha="2" * 64)
        with self.assertRaises(ValueError):
            product.compiled_preinit(self.ws)


READELF_STATIC = """ELF Header:
  Class:                             ELF64
  Type:                              EXEC (Executable file)
  Machine:                           AArch64
Program Headers:
  PHDR           0x000040 0x0000000000200040
  LOAD           0x000000 0x0000000000200000
  GNU_STACK      0x000000 0x0000000000000000
There is no dynamic section in this file.
"""
READELF_ARM32 = """ELF Header:
  Class:                             ELF32
  Type:                              DYN (Shared object file)
  Machine:                           ARM
Program Headers:
  PHDR           0x000034 0x00000034
  INTERP         0x000154 0x00000154
      [Requesting program interpreter: /system/bin/linker]
  DYNAMIC        0x0012a8 0x000022a8
"""


class CompanionElfTest(unittest.TestCase):
    def check(self, verify, text):
        with mock.patch.object(product, "readelf", return_value=text):
            verify(Path("payload"), Path("/workspace"))

    def test_static_aarch64_check(self):
        self.check(product.verify_static_aarch64_elf, READELF_STATIC)
        for bad in (READELF_ARM32,
                    READELF_STATIC.replace("EXEC (Executable file)", "DYN (Position-Independent Executable file)"),
                    READELF_STATIC.replace("  GNU_STACK", "  INTERP         0x0\n  GNU_STACK"),
                    READELF_STATIC.replace("  GNU_STACK", "  DYNAMIC        0x0\n  GNU_STACK")):
            with self.subTest(bad=bad.splitlines()[1:4]), self.assertRaises(ValueError):
                self.check(product.verify_static_aarch64_elf, bad)

    def test_arm32_check_is_unchanged(self):
        self.check(product.verify_arm32_elf, READELF_ARM32)
        with self.assertRaises(ValueError):
            self.check(product.verify_arm32_elf, READELF_STATIC)

    def test_whisperd_is_synced_like_bt_hci(self):
        self.assertEqual(
            dict(product.COMPANION_BINARIES),
            {"bt_hci": "0755", "ct1105_whisperd": "0755", "ct1105_cx20921_ctl": "0755", "audio_hal": "0755"},
        )
        self.assertTrue(product.VOICE_ENGINE.endswith("/ct1105_whisperd"))
        self.assertTrue(product.AUDIO_HAL.endswith("/android.hardware.audio.service-aidl"))


class CandidatePreinitGuardTest(unittest.TestCase):
    def test_accepts_the_recorded_preinit(self):
        candidate.require_ramdisk_preinit("default", ramdisk(V3_INIT), sha(V3_INIT), split_ramdisk)

    def test_rejects_a_ramdisk_that_kept_an_older_init(self):
        with self.assertRaisesRegex(ValueError, "default ramdisk /init"):
            candidate.require_ramdisk_preinit("default", ramdisk(V2_INIT), sha(V3_INIT), split_ramdisk)

    def test_rejects_a_ramdisk_without_exactly_one_init(self):
        records = [entry("init.real", V3_INIT), entry("TRAILER!!!", b"", 0)]
        body = gzip.compress(write_cpio(records), mtime=0)
        body += bytes(align(len(body)) - len(body))
        raw = body + CONFIG + struct.pack("<II", len(CONFIG), sum(CONFIG) & 0xffffffff) + BOOTCONFIG_MAGIC
        with self.assertRaises(ValueError):
            candidate.require_ramdisk_preinit("panfrost", raw, sha(V3_INIT), split_ramdisk)


if __name__ == "__main__":
    unittest.main()
