#!/usr/bin/env python3
"""Small offline fixtures: no Android services, mounts, or physical devices."""
import importlib.util
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("patch_display_init", HERE / "patch_display_init.py")
patcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(patcher)
KERNEL = HERE.parent / "kernel/ct1105-sb"
RC_SOURCE = HERE.parent / "device/kaon/ct1105_sb_android16/hw/init.bigfish.rc"
INODE = bytes.fromhex("05000200a4810000a104000000000000fffffffff71400000000000000000000"
                      "a524086b00000000000000000100000000000000000000000000000000000000"
                      "fff7ffff01000000000000004e020000")


class PatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="ct1105-rc-unit-")
        self.root = Path(self.tmp.name)
        self.raw_rc = RC_SOURCE.read_bytes()
        fstab = (b"# Synthetic fstab fixture with the production three-device layout.\n"
                 b"/dev/block/sda2 /system erofs ro wait,first_stage_mount\n"
                 b"/dev/block/sda3 /metadata ext4 noatime,nosuid,nodev wait,check,formattable\n"
                 b"/dev/block/sda4 /data ext4 noatime,nosuid,nodev,errors=panic wait,check,formattable\n")
        self.raw_fstab = fstab + b"#" + b" " * (1041 - len(fstab) - 2) + b"\n"
        fstab_inode = bytearray(INODE)
        fstab_inode[8:12] = (1041).to_bytes(4, "little")
        self.original = bytearray(b"\xed" * 4096)
        self.original[128:208] = INODE
        self.original[208:208 + len(self.raw_rc)] = self.raw_rc
        self.original[1968:2048] = fstab_inode
        self.original[2048:3089] = self.raw_fstab
        self.source = self.root / "source.img"
        self.source.write_bytes(self.original)
        self.out = self.root / "candidate"
        self.constants = mock.patch.multiple(patcher, INODE_OFFSET=128, RC_OFFSET=208,
                                             FSTAB_OFFSET=2048, FSTAB_BYTES=1041,
                                             FSTAB_SHA256=patcher.digest(self.raw_fstab),
                                             FSTAB_INODE_SHA256=patcher.digest(fstab_inode),
                                             IMAGE_BYTES=len(self.original),
                                             ORIGINAL_SHA256=patcher.digest(self.original),
                                             FSCK=Path(shutil.which("true")))
        self.constants.start()

    def tearDown(self):
        self.constants.stop()
        self.tmp.cleanup()

    def test_rc_preserves_every_original_command_in_order(self):
        result = patcher.patched_rc(self.raw_rc)
        self.assertEqual(len(result), 1185)
        lines = patcher.compact_lines(result)
        original = patcher.compact_lines(self.raw_rc)
        end = original.index("on boot")
        self.assertEqual(lines[:end], original[:end])
        self.assertEqual(lines[end:end + 3], patcher.INSERT)
        self.assertEqual(lines[end + 3:end + 3 + len(original[end:])], original[end:])
        self.assertEqual(lines[-len(patcher.SERVICE.splitlines()):], patcher.SERVICE.splitlines())
        self.assertFalse(any("zygote" in line or "surfaceflinger" in line for line in lines))
        self.assertIn("    oneshot", lines)

    def test_rc_rejects_same_size_modified_original(self):
        with self.assertRaisesRegex(ValueError, "pinned bytes"):
            patcher.patched_rc(b"!" + self.raw_rc[1:])

    def test_new_image_preserves_original_and_bytes_outside_both_extents(self):
        report = patcher.build(self.source, self.out)
        new = (self.out / "system.raw.img").read_bytes()
        self.assertEqual(self.source.read_bytes(), self.original)
        self.assertEqual(new[:208], self.original[:208])
        self.assertEqual(new[1393:2048], self.original[1393:2048])
        self.assertEqual(new[3089:], self.original[3089:])
        self.assertEqual(new[208:1393], patcher.patched_rc(self.raw_rc))
        self.assertEqual(new[2048:3089], patcher.patched_fstab(self.raw_fstab))
        self.assertEqual(report["schema"], 2)
        self.assertEqual(report["storage_mode"], "verified_mbr_loop12_13_14")
        self.assertEqual([(p["offset"], p["bytes"]) for p in report["patches"]],
                         [(208, 1185), (2048, 1041)])
        self.assertEqual(report["image"]["sha256"], patcher.digest(new))
        self.assertEqual(report["patch"]["old_sha256"], patcher.RC_SHA256)
        self.assertTrue(report["checks"]["outside_patch_byte_identical"])
        self.assertEqual(json.loads((self.out / "SYSTEM_PATCH_MANIFEST.json").read_text()), report)

    def test_fstab_changes_only_devices_preserving_mountpoints_and_flags(self):
        result = patcher.patched_fstab(self.raw_fstab)
        self.assertEqual(len(result), 1041)
        old = [line.split() for line in patcher.compact_lines(self.raw_fstab)]
        new = [line.split() for line in patcher.compact_lines(result)]
        self.assertEqual([line[0] for line in new], ["/dev/block/loop12", "/dev/block/loop13", "/dev/block/loop14"])
        self.assertEqual([line[1:] for line in new], [line[1:] for line in old])

    def test_fstab_rejects_same_length_modified_original(self):
        with self.assertRaisesRegex(ValueError, "fstab differs"):
            patcher.patched_fstab(b"!" + self.raw_fstab[1:])

    def test_fstab_inode_and_xattrs_are_pinned(self):
        for offset in (1968, 2047):
            changed = bytearray(self.original)
            changed[offset] ^= 1
            self.source.write_bytes(changed)
            with self.subTest(offset=offset), self.assertRaisesRegex(ValueError, "fstab inode/xattr"):
                patcher.build(self.source, self.out)
            self.assertFalse(self.out.exists())

    def test_rejects_changed_inode_or_xattr(self):
        changed = bytearray(self.original)
        changed[207] ^= 1
        self.source.write_bytes(changed)
        with self.assertRaisesRegex(ValueError, "inode/xattr"):
            patcher.build(self.source, self.out)
        self.assertFalse(self.out.exists())

    def test_rejects_compressed_layout_even_if_inode_digest_matches(self):
        changed = bytearray(self.original)
        changed[128] = 7  # Extended inode, compressed layout 3.
        self.source.write_bytes(changed)
        with mock.patch.object(patcher, "INODE_SHA256", patcher.digest(changed[128:208])):
            with self.assertRaisesRegex(ValueError, "plain-inline"):
                patcher.build(self.source, self.out)

    def test_rejects_truncated_image(self):
        self.source.write_bytes(self.original[:-1])
        with self.assertRaisesRegex(ValueError, "size differs"):
            patcher.build(self.source, self.out)
        self.assertFalse(self.out.exists())

    def test_rejects_wrong_whole_image_digest(self):
        changed = bytearray(self.original)
        changed[-1] ^= 1
        self.source.write_bytes(changed)
        with self.assertRaisesRegex(ValueError, "SHA-256 differs"):
            patcher.build(self.source, self.out)
        self.assertFalse((self.out / "system.raw.img").exists())
        self.assertFalse((self.out / "SYSTEM_PATCH_MANIFEST.json").exists())

    def test_rejects_existing_output_without_touching_it(self):
        self.out.mkdir()
        sentinel = self.out / "system.raw.img"
        sentinel.write_bytes(b"preserved evidence")
        with self.assertRaisesRegex(ValueError, "already exists"):
            patcher.build(self.source, self.out)
        self.assertEqual(sentinel.read_bytes(), b"preserved evidence")

    def test_rejects_dangling_output_symlink(self):
        self.out.symlink_to(self.root / "missing")
        with self.assertRaisesRegex(ValueError, "already exists"):
            patcher.build(self.source, self.out)
        self.assertTrue(self.out.is_symlink())
        self.assertFalse((self.root / "missing").exists())

    def test_rejects_symlink_input(self):
        linked = self.root / "linked.img"
        linked.symlink_to(self.source)
        with self.assertRaisesRegex(ValueError, "regular, non-symlink"):
            patcher.build(linked, self.out)

    def test_filesystem_failure_never_publishes_verified_image(self):
        failed = subprocess.CompletedProcess([], 1, "", "bad extents")
        with mock.patch.object(patcher.subprocess, "run", return_value=failed) as called:
            with self.assertRaisesRegex(ValueError, "EROFS validation failed"):
                patcher.build(self.source, self.out)
        self.assertEqual(called.call_args.args[0][1], "--extract")
        self.assertFalse((self.out / "system.raw.img").exists())
        self.assertFalse((self.out / "SYSTEM_PATCH_MANIFEST.json").exists())
        self.assertEqual(self.source.read_bytes(), self.original)

    def test_outside_extent_corruption_is_detected(self):
        other = self.root / "corrupted.img"
        for offset in (100, 207, 1393, 2047, 3089):
            corrupted = bytearray(self.original)
            corrupted[offset] ^= 1
            other.write_bytes(corrupted)
            with self.subTest(offset=offset), self.assertRaisesRegex(ValueError, "outside the allowed"):
                patcher.check_only_extent_changed(self.source, other)


class PrepareScriptTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="ct1105-prepare-unit-")
        self.root = Path(self.tmp.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.patches = self.root / "patches"
        self.patches.mkdir()
        for name in ("m.so", "hwc3"):
            (self.patches / name).write_bytes(b"fixture")
            (self.patches / name).chmod(0o755)
        for name in ("connector", "gralloc", "composer", "kmsg", "events"):
            (self.root / name).touch()
        tool = "#!" + sys.executable + "\n" + """
import os,pathlib,sys
r=pathlib.Path(os.environ['FIXTURE_ROOT']);name=pathlib.Path(sys.argv[0]).name
with (r/'events').open('a') as f:f.write(name+' '+' '.join(sys.argv[1:])+'\\n')
if name!='bind_ro':sys.exit(97)
if os.environ.get('FAIL_MOUNT'):sys.exit(1)
"""
        for name in ("mount", "start", "stop", "getprop", "sleep"):
            p = self.bin / name
            p.write_text(tool)
            p.chmod(0o755)
        bind = self.patches / "bind_ro"
        bind.write_text(tool)
        bind.chmod(0o755)
        crtc = self.patches / "drm_prime_crtc"
        crtc.write_text("#!" + sys.executable + "\n" + """
import os,pathlib,sys
r=pathlib.Path(os.environ['FIXTURE_ROOT'])
(r/'crtc-pid').write_text(str(os.getpid()))
with (r/'events').open('a') as f:f.write('crtc\\n')
sys.exit(int(os.environ.get('CRTC_STATUS','0')))
""")
        crtc.chmod(0o755)
        text = patcher.PREPARE.read_text()
        text = text.replace("PATH=/system/bin:/system/xbin:/vendor/bin", "PATH=" + shlex.quote(str(self.bin)))
        text = text.replace("patches=/data/local/tmp", "patches=" + shlex.quote(str(self.patches)))
        for key in ("connector", "gralloc", "composer", "kmsg"):
            old = next(line for line in text.splitlines() if line.startswith(key + "="))
            text = text.replace(old, key + "=" + shlex.quote(str(self.root / key)))
        self.script = self.root / "prepare.sh"
        self.script.write_text(text)

    def tearDown(self):
        self.tmp.cleanup()

    def run_script(self, **env):
        p = subprocess.Popen(["/bin/sh", str(self.script)], text=True, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, env={**os.environ, "FIXTURE_ROOT": str(self.root), **env})
        stdout, stderr = p.communicate(timeout=5)
        self.events = (self.root / "events").read_text().splitlines()
        return p.returncode, p.pid, stdout + stderr

    def test_readonly_binds_precede_exec_and_process_identity_is_retained(self):
        code, pid, output = self.run_script()
        self.assertEqual(code, 0, output)
        self.assertEqual(self.events[-1], "crtc")
        self.assertEqual(len(self.events), 3)
        self.assertEqual(sum(event.startswith("bind_ro ") for event in self.events), 2)
        self.assertEqual(int((self.root / "crtc-pid").read_text()), pid)
        self.assertEqual((self.root / "connector").read_text(), "on\n")

    def test_bind_failure_does_not_start_crtc_or_services(self):
        self.assertNotEqual(self.run_script(FAIL_MOUNT="1")[0], 0)
        self.assertEqual(len(self.events), 1)
        self.assertFalse((self.root / "crtc-pid").exists())

    def test_missing_payload_never_mounts(self):
        (self.patches / "hwc3").unlink()
        self.assertNotEqual(self.run_script()[0], 0)
        self.assertEqual(self.events, [])

    def test_init_mode_requires_native_bind_helper(self):
        (self.patches / "bind_ro").unlink()
        self.assertNotEqual(self.run_script()[0], 0)
        self.assertEqual(self.events, [])
        self.assertFalse((self.root / "crtc-pid").exists())

    def test_crtc_failure_propagates_without_fabricating_readiness(self):
        self.assertEqual(self.run_script(CRTC_STATUS="4")[0], 4)
        self.assertFalse((self.root / "ready").exists())


class InitModeTests(unittest.TestCase):
    def test_init_mode_requires_new_output_directory(self):
        p = subprocess.run([sys.executable, str(KERNEL / "build_preinit_overlay.py"),
                            "--display-via-init", "--write"], capture_output=True, text=True)
        self.assertEqual(p.returncode, 2)
        self.assertIn("requires --out-dir", p.stderr)

    def test_init_mode_header_and_helper_skip_the_old_display_flow(self):
        spec = importlib.util.spec_from_file_location("display_tests", KERNEL / "test_display_startup.py")
        tests = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tests)
        with tempfile.TemporaryDirectory(prefix="ct1105-init-mode-") as temp:
            directory = Path(temp)
            tests.builder.write_display_header(directory, display_via_init=True)
            c = tests.MOCK_C.replace("else start_display(1);", "else if (mode==77) { if(!setjmp(done)) dev_alias_helper(1); } else start_display(1);")
            c = c.replace("return 98;", 'if(mode==77) return !(forks==0 && strstr(logbuf,"delegated to Android init")); return 98;')
            source, executable = directory / "mock.c", directory / "mock"
            source.write_text(c)
            subprocess.run(["cc", "-std=c11", "-O0", "-fno-builtin", "-I", str(KERNEL),
                            "-I", str(directory), str(source), "-o", str(executable)], check=True)
            result = subprocess.run([str(executable), "77"], capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertNotIn("script completed", result.stdout)


if __name__ == "__main__":
    unittest.main()
