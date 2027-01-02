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
MODELS = json.loads((ROOT / "hardware/lineage-port/targets/android-16-tv/supported-models.json")
                    .read_text(encoding="utf-8"))


class UsbReleaseTests(unittest.TestCase):
    def test_model_status(self):
        models = MODELS["models"]
        self.assertEqual({name: (m["status"], m["board"]) for name, m in models.items()}, {
            "CT1105-SB": ("supported", "sb"), "CT1105-LW": ("supported", "sb"), "CT1105": ("supported", "sb"),
            "CT1105-BW": ("experimental", "bw"), "CT1105-BB": ("recognised", None)})
        self.assertEqual(MODELS["supported_models"],
                         [name for name, m in models.items() if m["status"] == "supported"])
        self.assertEqual([name for name, m in models.items() if m["hardware_checked"]], ["CT1105-SB"])
        self.assertEqual({m["status"] for m in models.values()}, MODELS["statuses"].keys())
        self.assertLessEqual(set(MODELS["aliases"].values()), models.keys())

    def test_desktop_and_tv_agree(self):
        # A release serves CT1105-BW and CT1105-BB only when it carries both BW images.
        bw = {"kttvboot.img", "ct1105/boot-bw.img"} & PAYLOAD["files"].keys()
        self.assertIn(len(bw), (0, 2))
        self.assertEqual(PAYLOAD["models"], [name for name, model in MODELS["models"].items()
                                             if bw or model["status"] == "supported"])
        version = PAYLOAD["version"]
        self.assertEqual(PAYLOAD["archive"], f"CT1105-USB-Installer-v{version}.zip")
        layout = json.loads((INSTALLER / "roles/layout.json").read_text())
        self.assertEqual(layout["version"], version)
        files = PAYLOAD["files"]
        self.assertEqual(len(files), 11 + len(bw))
        for key in ("bytes", "sha256"):
            self.assertEqual(files["ct1105/system.img"][key], layout[key])
            self.assertEqual(layout[key], layout["layout"][key])
        helper = (JAVA / "UsbInstallerRelease.java").read_text(encoding="utf-8")
        manifest = files["ct1105/manifest.txt"]["sha256"]
        self.assertIn(f'MANIFEST = "{manifest}"', helper)
        self.assertIn(f'INSTALLER = "{files["ct1105.img"]["sha256"]}"', helper)
        self.assertIn(f'installer.length() != {files["ct1105.img"]["bytes"]}L', helper)
        if bw:
            # Here the helper knows the image with the place for BL31 empty, and that is how the archive has it.
            self.assertIn(f'BW_INSTALLER = "{files["kttvboot.img"]["sha256"]}"', helper)
            self.assertIn(f'BW_INSTALLER_BYTES = {files["kttvboot.img"]["bytes"]}L', helper)
        installer = (INSTALLER / "installer.c").read_text(encoding="utf-8")
        self.assertIn(f'#define CT1105_MANIFEST_SHA256 "{manifest}"', installer)
        for name in ("KT-TableTV.sh", "KT-TableTV.ps1", "tools/usb-oneclick/changes-ko.txt"):
            with self.subTest(name=name):
                self.assertIn(f"v{version}", (ROOT / name).read_text(encoding="utf-8"))

    def test_no_placeholder_left(self):
        # Not the whole folder: a working copy also holds downloads and builds with files of others.
        pages = [ROOT / "README.md", *(p for p in (ROOT / "docs").rglob("*") if p.is_file() and p.suffix != ".png")]
        port = "hardware/lineage-port/targets/android-16-tv"
        for folder in ("tools/usb-oneclick", "hardware/usb-installer", f"{port}/apps", f"{port}/host", f"{port}/kernel"):
            pages += (ROOT / folder).rglob("README.md")
        for path in pages:
            with self.subTest(path=path.relative_to(ROOT)):
                self.assertFalse(b"@@" in path.read_bytes(), "a placeholder was not filled in")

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
