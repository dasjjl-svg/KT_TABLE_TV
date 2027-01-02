"""Verify the five original APKs, then optionally install them on one paired CT1105."""
import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys

BASE = Path(__file__).resolve().parent
PACKAGE = "com.netflix.mediaclient"
# The name only keeps other products out. The device name below proves that our system is running.
MODELS = ("CT1105", "CT1105_SB", "CT1105_LW", "CT1105_BW", "CT1105_BB",
          "CT1105-SB", "CT1105-LW", "CT1105-BW", "CT1105-BB")
FILES = {
    "base.apk": "9aa81ec19eecce8a35f776e8a8b006d85d5101186acda1c70e689f6d23edf34f",
    "config.armeabi_v7a.apk": "1217e4ad661fe1e522cfc6eacb01baf9e45e3b590c16e518715328613eaf0579",
    "config.en.apk": "bd0f30cb209973e03e9cf98e816bc04622a7f23b3e4abe8bfdedcb00d1707d7e",
    "config.ko.apk": "4cc7e8891aaf280946b3c95d3181982b251f05a55d04dea0d471aef4381a515a",
    "config.xhdpi.apk": "aec95fb33f246a0ce31e486e75502dd3038f04182d5f0f34ce926fb1f1bc1962",
}


def verify(folder):
    if {f.name for f in folder.glob("*.apk")} != FILES.keys():
        raise ValueError("기본 APK와 분할 APK 4개가 모두 있는지 확인하세요.")
    for name, expected in FILES.items():
        apk = folder / name
        if apk.is_symlink() or not apk.is_file() or apk.stat().st_size > 40 << 20:
            raise ValueError(name)
        if hashlib.sha256(apk.read_bytes()).hexdigest() != expected:
            raise ValueError("파일 검증 실패 " + name)


def install(adb):
    # ADB will stop if the user has not selected a single authorized device.
    def call(*args):
        return subprocess.run([adb, *args], cwd=BASE, check=True, text=True,
                              stdout=subprocess.PIPE).stdout.strip()

    model = call("shell", "getprop", "ro.product.model")
    device = call("shell", "getprop", "ro.product.device")
    if model not in MODELS or device != "ct1105_sb_android16":
        raise ValueError("이 프로젝트의 Android 16 TV 기기인지 확인하세요.")
    if "package:" + PACKAGE in call("shell", "pm", "list", "packages", "--user", "0", PACKAGE).splitlines():
        print("이미 설치되어 있어 기존 앱과 설정을 유지합니다.")
        return
    result = call("install-multiple", "--user", "0", *FILES)
    if "Success" not in result.splitlines():
        raise ValueError("설치 결과를 확인하지 못했습니다.")
    print("설치했습니다. TV의 앱 목록에서 열고 본인 계정으로 로그인하세요.")


def main():
    parser = argparse.ArgumentParser(description="CT1105 넷플릭스 모바일 9.93.0 추가 설치")
    parser.add_argument("--install", action="store_true", help="연결을 승인한 TV에 설치")
    args = parser.parse_args()
    verify(BASE)
    print("설치 파일 5개 검증 완료")
    if args.install:
        adb = shutil.which("adb")
        if not adb:
            raise ValueError("Android SDK Platform-Tools의 adb를 찾을 수 없습니다.")
        install(adb)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print("중단했습니다.", exc, file=sys.stderr)
        sys.exit(1)
