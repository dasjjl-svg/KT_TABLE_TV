"""Check the files that must agree before publishing a USB release."""
import csv
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "hardware/panel-app"
JAVA = HELPER / "src/net/quber/afactorymode"
INSTALLER = ROOT / "hardware/usb-installer"
PAYLOAD = json.loads((ROOT / "tools/usb-oneclick/payload.json").read_text(encoding="utf-8"))


class UsbReleaseTests(unittest.TestCase):
    def test_desktop_and_tv_agree(self):
        models = ROOT / "hardware/lineage-port/targets/android-16-tv/supported-models.json"
        self.assertEqual(PAYLOAD["models"], json.loads(models.read_text())["supported_models"])
        self.assertEqual(set(PAYLOAD["models"]), {"CT1105", "CT1105-SB", "CT1105-LW"})
        version = PAYLOAD["version"]
        self.assertEqual(PAYLOAD["archive"], f"CT1105-USB-Installer-v{version}.zip")
        layout = json.loads((INSTALLER / "roles/layout.json").read_text())
        self.assertEqual(layout["version"], version)
        files = PAYLOAD["files"]
        self.assertEqual(len(files), 11)
        for key in ("bytes", "sha256"):
            self.assertEqual(files["ct1105/system.img"][key], layout[key])
            self.assertEqual(layout[key], layout["layout"][key])
        helper = (JAVA / "UsbInstallerRelease.java").read_text(encoding="utf-8")
        manifest = files["ct1105/manifest.txt"]["sha256"]
        self.assertIn(f'MANIFEST = "{manifest}"', helper)
        self.assertIn(f'INSTALLER = "{files["ct1105.img"]["sha256"]}"', helper)
        self.assertIn(f'installer.length() != {files["ct1105.img"]["bytes"]}L', helper)
        installer = (INSTALLER / "installer.c").read_text(encoding="utf-8")
        self.assertIn(f'#define CT1105_MANIFEST_SHA256 "{manifest}"', installer)
        for name in ("KT-TableTV.sh", "KT-TableTV.ps1", "tools/usb-oneclick/changes-ko.txt"):
            with self.subTest(name=name):
                self.assertIn(f"v{version}", (ROOT / name).read_text(encoding="utf-8"))

    @unittest.skipUnless(shutil.which("javac") and shutil.which("java"), "requires JDK")
    def test_stock_usb_model_rules(self):
        with tempfile.TemporaryDirectory() as classes:
            subprocess.run(["javac", "-encoding", "UTF-8", "-d", classes,
                            JAVA / "UsbInstallerModels.java",
                            HELPER / "tests/UsbInstallerModelsTest.java"], check=True)
            subprocess.run(["java", "-cp", classes, "net.quber.afactorymode.UsbInstallerModelsTest"],
                           check=True)

    def test_progress_matches_feature_table(self):
        status = ROOT / "docs/port-status"
        with (status / "features.csv").open(encoding="utf-8") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual([row["id"] for row in rows], [f"KT{i:02}" for i in range(1, 21)])
        points = [int(row["점수"]) for row in rows]
        self.assertLessEqual(set(points), {0, 25, 50, 75, 100})
        count = len(points)
        done = points.count(100)
        for path in (ROOT / "README.md", status / "progress.md"):
            with self.subTest(path=path):
                doc = path.read_text(encoding="utf-8")
                for term in (f"{done * 100 / count:g}%", f"{sum(points) / count:g}%",
                             f"{sum(points):,}", f"{count - done}개"):
                    self.assertIn(term, doc)
                for row, score in zip(rows, points):
                    if score < 100:
                        line = next(s for s in doc.splitlines() if s.startswith(f'| {row["id"]} |'))
                        self.assertEqual(line.split("|")[3].strip(), str(score))
