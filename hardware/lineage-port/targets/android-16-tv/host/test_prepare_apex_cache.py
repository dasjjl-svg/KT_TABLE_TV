#!/usr/bin/env python3
"""Tests for cache identity and the real AOSP AVB verification path."""
from __future__ import annotations

import io
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock
import zipfile

import prepare_apex_cache as cache


def vint(n):
    out = bytearray()
    while n >= 128:
        out.append((n & 127) | 128)
        n >>= 7
    out.append(n)
    return bytes(out)


def field(n, value):
    if isinstance(value, int):
        return vint(n << 3) + vint(value)
    return vint((n << 3) | 2) + vint(len(value)) + value


def pb(name=b"com.android.test", version=361099999, compressed=False):
    data = field(1, name) + field(2, version) + field(5, b"not-the-numeric-version")
    if compressed:
        data += field(12, field(1, b"1" * 64))
    return data


def zip_bytes(entries):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries:
            archive.writestr(name, data)
    return stream.getvalue()


class ManifestTests(unittest.TestCase):
    def test_numeric_int64_version_not_version_name(self):
        value = cache.manifest(pb(version=(1 << 40) + 9, compressed=True), True)
        self.assertEqual(value["version"], (1 << 40) + 9)
        self.assertEqual(value["root_digest"], "1" * 64)

    def test_rejects_truncation_overflow_duplicates_and_unsafe_name(self):
        invalid = [pb() + b"\x80", pb() + field(2, 9), pb(name=b"../test"),
                   field(1, b"com.android.test") + b"\x10" + b"\xff" * 10,
                   pb() + b"\x62\xff"]
        for data in invalid:
            with self.subTest(data=data), self.assertRaises(ValueError):
                cache.manifest(data)

    def test_requires_capex_root_digest(self):
        with self.assertRaises(ValueError):
            cache.manifest(pb(), True)


class ContainerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.out = self.root / "out"
        self.out.mkdir()

    def capex(self, *, key=b"key", nested_name=b"com.android.test", nested_version=361099999):
        original = zip_bytes([("apex_manifest.pb", pb(nested_name, nested_version)),
                              ("apex_pubkey", key), ("apex_payload.img", b"payload bytes")])
        capex = self.root / "test.capex"
        capex.write_bytes(zip_bytes([("apex_manifest.pb", pb(compressed=True)),
                                    ("apex_pubkey", b"key"), ("original_apex", original)]))
        return capex, original

    def test_preserves_entire_signed_original_apex_and_uses_numeric_name(self):
        source, original = self.capex()
        with mock.patch.object(cache, "verify_payload", return_value="test verifier") as verify:
            name, receipt = cache.prepare_capex(source, self.out, self.root, object())
        self.assertEqual(name, "com.android.test@361099999.decompressed.apex")
        self.assertEqual((self.out / name).read_bytes(), original)
        self.assertEqual(receipt["selinux"], "u:object_r:staging_data_file:s0")
        self.assertEqual(receipt["sha256"], cache.sha(self.out / name))
        verify.assert_called_once()
        with self.assertRaises(FileExistsError):
            cache.prepare_capex(source, self.out, self.root, object())
        self.assertEqual((self.out / name).read_bytes(), original)

    def test_rejects_mismatched_key_name_or_version_without_cache_file(self):
        for kwargs in [{"key": b"other"}, {"nested_name": b"com.android.other"}, {"nested_version": 2}]:
            with self.subTest(kwargs=kwargs):
                source, _ = self.capex(**kwargs)
                with mock.patch.object(cache, "verify_payload") as verify, self.assertRaises(ValueError):
                    cache.prepare_capex(source, self.out, self.root, object())
                verify.assert_not_called()
                self.assertEqual(list(self.out.iterdir()), [])

    def test_verifier_failure_removes_output(self):
        source, _ = self.capex()
        with mock.patch.object(cache, "verify_payload", side_effect=ValueError("invalid AVB")):
            with self.assertRaisesRegex(ValueError, "invalid AVB"):
                cache.prepare_capex(source, self.out, self.root, object())
        self.assertEqual(list(self.out.iterdir()), [])
        self.assertEqual(list(self.root.glob("*.payload.img")), [])

    def test_duplicate_and_symlink_zip_members_rejected(self):
        with self.assertWarns(UserWarning):
            raw = zip_bytes([("original_apex", b"a"), ("original_apex", b"b")])
        with zipfile.ZipFile(io.BytesIO(raw)) as archive, self.assertRaises(ValueError):
            cache.member(archive, "original_apex")
        raw = io.BytesIO()
        with zipfile.ZipFile(raw, "w") as archive:
            entry = zipfile.ZipInfo("original_apex")
            entry.external_attr = 0o120777 << 16
            archive.writestr(entry, b"/outside")
        with zipfile.ZipFile(raw) as archive, self.assertRaises(ValueError):
            cache.member(archive, "original_apex")

    def test_wrong_system_digest_creates_no_staging(self):
        source = self.root / "system.img"
        source.write_bytes(b"not the preserved image")
        destination = self.root / "never-created"
        with self.assertRaisesRegex(ValueError, "SHA256 mismatch"):
            cache.prepare(source, "0" * 64, destination, Path("missing"), Path("missing"), Path("missing"))
        self.assertFalse(destination.exists())


class RealAvbTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tool = cache.SOURCE / "external/avb/avbtool.py"
        cls.key = cache.SOURCE / "external/avb/test/data/testkey_rsa2048.pem"
        if not cls.tool.is_file() or not cls.key.is_file() or not shutil.which("openssl"):
            raise unittest.SkipTest("AOSP avbtool/test key and OpenSSL are required")
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.image = cls.root / "apex_payload.img"
        cls.image.write_bytes(b"A" * 8192)
        subprocess.run(["python3", str(cls.tool), "add_hashtree_footer", "--image", str(cls.image),
                        "--partition_size", "131072", "--partition_name", "apex",
                        "--algorithm", "SHA256_RSA2048", "--key", str(cls.key),
                        "--salt", "00112233", "--do_not_generate_fec"], check=True, capture_output=True)
        public = cls.root / "public.avbpubkey"
        subprocess.run(["python3", str(cls.tool), "extract_public_key", "--key", str(cls.key),
                        "--output", str(public)], check=True, capture_output=True)
        cls.public = public.read_bytes()
        cls.avb = cache.load_avbtool(cls.tool)
        image = cls.avb.ImageHandler(str(cls.image), read_only=True)
        _, _, descriptors, _ = cls.avb.Avb()._parse_image(image)
        cls.digest = next(d.root_digest.hex() for d in descriptors if isinstance(d, cls.avb.AvbHashtreeDescriptor))
        image._image.close()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_accepts_valid_signature_and_hash_tree(self):
        log = cache.verify_payload(self.avb, self.image, self.public, self.digest)
        self.assertIn("Successfully verified", log)

    def test_rejects_payload_corruption_even_when_signed_vbmeta_unchanged(self):
        image = self.root / "corrupt.img"
        raw = bytearray(self.image.read_bytes())
        raw[0] ^= 1
        image.write_bytes(raw)
        with self.assertRaises(Exception):
            cache.verify_payload(self.avb, image, self.public, self.digest)

    def test_rejects_corrupted_rsa_signature_with_unchanged_payload(self):
        source = self.avb.ImageHandler(str(self.image), read_only=True)
        footer, header, _, _ = self.avb.Avb()._parse_image(source)
        source._image.close()
        raw = bytearray(self.image.read_bytes())
        raw[footer.vbmeta_offset + header.SIZE + header.signature_offset] ^= 1
        image = self.root / "bad-signature.img"
        image.write_bytes(raw)
        with self.assertRaisesRegex(ValueError, "AVB signature mismatch"):
            cache.verify_payload(self.avb, image, self.public, self.digest)

    def test_rejects_other_key_and_digest(self):
        for key, digest in [(b"other key", self.digest), (self.public, "0" * 64)]:
            with self.subTest(key=key[:8], digest=digest), self.assertRaises(ValueError):
                cache.verify_payload(self.avb, self.image, key, digest)


if __name__ == "__main__":
    unittest.main()
