"""Inspect HomePanel tile APKs offline. All relative paths use the workspace root.

python3 hardware/lineage-port/targets/android-16-tv/apps/HomePanelTV/tests/check_media_windows.py \
    --bundle runtime/lineage-23.2/media-bundle-20261206 \
    --metrolist runtime/lineage-23.2/remote-fix-20261225/metro-build/MetrolistTV.apk \
    --browser runtime/lineage-23.2/apps/HomeBrowserTV/HomeBrowserTV-system.apk \
    --aapt2 hardware/tooling/android/build36/aapt2 \
    --out runtime/media-windows.json

Omit --out to print the report to stdout. No device access.
"""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[7]
RUNTIME = Path("runtime/lineage-23.2")
MODES = ("standard", "singleTop", "singleTask", "singleInstance", "singleInstancePerTask")


def manifest(aapt2, apk):
    dump = subprocess.check_output(
        [aapt2, "dump", "xmltree", apk, "--file", "AndroidManifest.xml"], text=True)
    stack = [(-1, ET.Element("document"))]
    for line in dump.splitlines():
        element = re.match(r"( *)E: ([\w.-]+)", line)
        if element:
            depth = len(element[1])
            while stack[-1][0] >= depth:
                stack.pop()
            stack.append((depth, ET.SubElement(stack[-1][1], element[2])))
        elif line.lstrip().startswith("A: "):
            attr, value = line.strip()[3:].split("=", 1)
            key = attr.rsplit(":", 1)[-1].split("(")[0]
            stack[-1][1].set(key, value.split(" (Raw: ", 1)[0].strip('"'))
    return stack[0][1].find("manifest")


def launcher_categories(node):
    categories = set()
    for intent in node.findall("intent-filter"):
        if intent.find("action[@name='android.intent.action.MAIN']") is not None:
            categories.update(c.get("name") for c in intent.findall("category"))
    return sorted(categories & {"android.intent.category.LEANBACK_LAUNCHER",
                                "android.intent.category.LAUNCHER"})


def inspect(aapt2, tile, apk):
    root = manifest(aapt2, apk)
    app = root.find("application")
    package = root.attrib["package"]

    def full(name):
        if name.startswith("."):
            return package + name
        return name if "." in name else package + "." + name

    def resize(node):
        value = node.get("resizeableActivity", app.get("resizeableActivity"))
        return {"true": True, "false": False}.get(value, value)

    activities = {}
    modes = {}
    overrides = {}
    for node in app.findall("activity"):
        name = full(node.attrib["name"])
        mode = MODES[int(node.get("launchMode", "0"), 0)]
        activities[name] = {"activity": name, "launchMode": mode, "resizeableActivity": resize(node)}
        if mode in MODES[2:]:
            modes.setdefault(mode, []).append(name)
        if "resizeableActivity" in node.attrib:
            overrides[name] = resize(node)

    launchers = []
    for node in app.findall("activity") + app.findall("activity-alias"):
        categories = launcher_categories(node)
        if not categories or node.get("enabled") == "false" or node.get("exported") == "false":
            continue
        name = full(node.attrib["name"])
        target = full(node.get("targetActivity", name))
        launchers.append({"component": name, "categories": categories, **activities[target]})

    return {
        "tile": tile, "apk": os.path.relpath(apk, ROOT), "package": package,
        "versionName": root.get("versionName"), "versionCode": root.get("versionCode"),
        "targetSdk": root.find("uses-sdk").get("targetSdkVersion"),
        "applicationResizeableActivity": resize(app), "activityOverrides": overrides,
        "launchers": launchers, "taskModes": modes,
        "playbackCandidates": [item for name, item in activities.items()
                               if re.search("Player|Playback|Video", name.rsplit(".", 1)[-1], re.I)],
    }


def main():
    parser = argparse.ArgumentParser(description="Inspect local APK manifests only.",
                                     formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    parser.add_argument("--bundle", type=Path, default=RUNTIME / "media-bundle-20261206",
                        help="Directory containing SmartTube.apk and the three *_tv/base.apk files")
    parser.add_argument("--metrolist", type=Path, help="Music APK",
                        default=RUNTIME / "remote-fix-20261225/metro-build/MetrolistTV.apk")
    parser.add_argument("--browser", type=Path, help="Browser APK",
                        default=RUNTIME / "apps/HomeBrowserTV/HomeBrowserTV-system.apk")
    parser.add_argument("--aapt2", type=Path, default="hardware/tooling/android/build36/aapt2",
                        help="Path to aapt2")
    parser.add_argument("--out", type=Path, help="Output JSON path, default stdout")
    args = parser.parse_args()
    bundle = ROOT / args.bundle
    tiles = [("유튜브", bundle / "SmartTube.apk"), ("라프텔", bundle / "laftel_tv/base.apk"),
             ("치지직", bundle / "chzzk_tv/base.apk"), ("SOOP", bundle / "soop_tv/base.apk"),
             ("유튜브 뮤직", ROOT / args.metrolist), ("인터넷", ROOT / args.browser)]
    for tile, apk in tiles:
        if not apk.is_file():
            parser.error(f"{tile} local APK missing: {apk}")
    report = {
        "scope": "로컬 APK 매니페스트만 검사함. 기기 설치, 실행, 재생, 창 유지 여부는 미확인.",
        "notes": [
            "launchers는 MAIN 필터에 선언된 진입점이며 비활성 또는 비공개로 명시된 항목은 제외함.",
            "resizeableActivity는 액티비티 선언 우선, 앱 선언 상속, 둘 다 생략 시 null.",
            "singleInstance는 전용 태스크를 사용하며 singleTask와 singleInstancePerTask도 태스크를 생성하거나 재사용할 수 있음.",
            "taskModes에는 로그인 등 보조 화면도 포함됨. 실제 전환은 앱의 실행 방식과 시스템 설정에 따라 달라짐.",
            "playbackCandidates는 클래스 이름에 Player, Playback, Video가 있는 후보만 표시함.",
        ],
        "apps": [inspect(ROOT / args.aapt2, tile, apk) for tile, apk in tiles],
    }
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        (ROOT / args.out).write_text(text + "\n", encoding="utf-8")
    else:
        print(text)


if __name__ == "__main__":
    main()
