"""No connected device. Exercise APK selection, install failures and retries."""
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
ROLES = ROOT / "hardware/usb-installer/roles"
SPEC = importlib.util.spec_from_file_location("addon", ROOT / "tools/usb-oneclick/extra/install.py")
ADDON = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ADDON)


class MediaTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.files = self.root / "media_apps/netflix"
        self.files.mkdir(parents=True)
        self.stamp = self.root / "done"
        self.calls = self.root / "calls"
        self.calls.touch()
        script = (ROLES / "ct1105_voice_boot.sh").read_text()
        start = script.index("provision_netflix()")
        script = script[start:script.index("# Install curated TV media apps:", start)]
        script = script.replace("/data/system/ct1105-usb-117-netflix", '"$provision/done"')
        for name, digest in ADDON.FILES.items():
            data = name.encode()
            (self.files / name).write_bytes(data)
            self.assertIn(digest + "  " + name, script)
            script = script.replace(digest, sha256(data).hexdigest())
        self.script = r'''
provision=$PWD
log_warn() { echo warning >> "$provision/calls"; }
stat() { wc -c < "$3" | tr -d ' '; }
sha256sum() { python3 -c '
import hashlib, pathlib, sys
for line in sys.stdin:
    h, f = line.strip().split()
    if hashlib.sha256(pathlib.Path(f).read_bytes()).hexdigest() != h:
        sys.exit(1)
'; }
pm() {
    echo "$*" >> "$provision/calls"
    case "$1" in
        path) if [ -e "$provision/installed" ]; then echo 'package:base.apk'; fi ;;
        install-create) echo 'Success: created install session [42]' ;;
        install-write)
            [ "$4" = 42 ] && [ "$6" = - ] && [ "$3" = "$(wc -c < "$5" | tr -d ' ')" ] || return 1
            cmp "$5" - && [ ! -e "$provision/fail" ] ;;
        install-commit) [ "$2" = 42 ] && [ ! -e "$provision/fail_commit" ] ;;
        install-abandon) [ "$2" = 42 ] ;;
        *) exit 99 ;;
    esac
}
''' + script

    def boot(self):
        self.calls.write_text("")
        subprocess.run(["sh", "-eu"], cwd=self.root, input=self.script, text=True, check=True)
        return self.calls.read_text()

    def test_inventory(self):
        apps = json.loads((ROLES / "media-apps.json").read_text())
        self.assertEqual(len(apps), 7)
        self.assertEqual(sum(len(m["files"]) for m in apps.values()), 22)
        self.assertEqual(ADDON.FILES, {name: m["sha256"] for name, m in
                                      apps[ADDON.PACKAGE]["files"].items()})

    def test_only_original_splits_once(self):
        (self.files / "other.apk").write_bytes(b"unrelated")
        result = self.boot()
        self.assertNotIn("other.apk", result)
        self.assertEqual(result.count("install-write"), 5)
        self.assertIn("install-commit 42", result)
        self.assertTrue(self.stamp.is_file())
        self.assertEqual(self.boot(), "")

    def test_corruption_or_missing_file(self):
        part = self.files / "config.ko.apk"
        part.write_bytes(b"wrong")
        self.assertNotIn("install-create", self.boot())
        part.unlink()
        self.assertNotIn("install-create", self.boot())
        self.assertFalse(self.stamp.exists())

    def test_existing_install_or_preserved_userdata(self):
        (self.root / "installed").touch()
        self.assertNotIn("install-create", self.boot())
        self.assertTrue(self.stamp.exists())
        self.stamp.unlink()
        self.files.rename(self.root / "away")
        self.assertEqual(self.boot(), "")

    def test_failure_retries(self):
        for kind in ("fail", "fail_commit"):
            fail = self.root / kind
            fail.touch()
            self.assertIn("install-abandon 42", self.boot())
            self.assertFalse(self.stamp.exists())
            fail.unlink()
        self.assertIn("install-commit 42", self.boot())

    def test_addon_adb(self):
        def call(model, device, packages):
            with patch.object(ADDON.subprocess, "run", side_effect=[
                subprocess.CompletedProcess([], 0, text) for text in
                (model, device, packages, "Success\n")
            ]) as run:
                ADDON.install("adb")
                return run.call_args_list
        device = "ct1105_sb_android16"
        with self.assertRaises(ValueError):
            call("CT1104", device, "")
        with self.assertRaises(ValueError):
            call("CT1105", "other", "")
        self.assertEqual(len(call("CT1105_SB", device, "package:" + ADDON.PACKAGE)), 3)
        for model in ("CT1105", "CT1105-LW", "CT1105-SB", "CT1105-BW", "CT1105_BB"):
            args = call(model, device, "")[-1].args[0]
            self.assertEqual(args, ["adb", "install-multiple", "--user", "0", *ADDON.FILES])
