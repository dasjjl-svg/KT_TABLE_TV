import argparse
import importlib.util
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path


APP = Path(__file__).resolve().parent
ROOT = APP.parents[5]
SPEC = importlib.util.spec_from_file_location("panel_sdk_builder", APP.parent / "HomePanelTV/build.py")
SDK_BUILD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SDK_BUILD)
RUNTIME = ROOT / "runtime/lineage-23.2/apps/TvSettingsDietOverlay"
JDK, ANDROID, TOOLS = SDK_BUILD.JDK, SDK_BUILD.ANDROID, SDK_BUILD.TOOLS
run, digest = SDK_BUILD.run, SDK_BUILD.digest


def link_overlay(build, res_zip, manifest):
    unsigned = build / (manifest.stem + "-unsigned.apk")
    run([
        TOOLS / "aapt2", "link",
        "-o", unsigned,
        "-I", ANDROID,
        "--manifest", manifest,
        res_zip,
    ])
    aligned = build / (manifest.stem + "-aligned.apk")
    run([TOOLS / "zipalign", "-f", "4", unsigned, aligned])
    return aligned


def sign_with_android_key(aligned, output, key_prefix):
    temporary = aligned.parent / output.name
    run([
        JDK / "java", "-jar", TOOLS / "apksigner.jar", "sign",
        "--key", key_prefix.with_suffix(".pk8"), "--cert", key_prefix.with_suffix(".x509.pem"),
        "--v1-signing-enabled", "false", "--v2-signing-enabled", "true",
        "--v3-signing-enabled", "true", "--v4-signing-enabled", "false",
        "--out", temporary, aligned,
    ])
    run([JDK / "java", "-jar", TOOLS / "apksigner.jar", "verify", "--min-sdk-version", "28", temporary])
    temporary.replace(output)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runtime-overlay", action="store_true",
                        help="Also build the installable RRO with the target TvSettings platform signing key from ANDROID_SRC.")
    parser.add_argument("--panel-settings-apk", type=Path,
                        help="Build the runtime menu for a TvSettingsTwoPanel APK with TvSettingsPanel widgets.")
    args = parser.parse_args()
    if args.panel_settings_apk and not args.runtime_overlay:
        parser.error("--panel-settings-apk requires --runtime-overlay")
    android_src = os.environ.get("ANDROID_SRC")
    aosp_sec = Path(android_src) / "build/make/target/product/security" if android_src else None
    if args.runtime_overlay and (not aosp_sec or not all(
            (aosp_sec / name).is_file() for name in ("platform.pk8", "platform.x509.pem"))):
        parser.error("--runtime-overlay requires the target build's platform.pk8 and platform.x509.pem in ANDROID_SRC")

    run([sys.executable, APP / "tests/test_device_preferences.py"])
    os.umask(0o077)
    RUNTIME.mkdir(parents=True, exist_ok=True)
    build = Path(tempfile.mkdtemp(prefix="build-", dir=RUNTIME))
    res_zip = build / "res.zip"
    run([TOOLS / "aapt2", "compile", "--dir", APP / "res", "-o", res_zip])
    aligned = link_overlay(build, res_zip, APP / "AndroidManifest.xml")

    key, password = SDK_BUILD.signing_inputs()
    candidate = build / "Ct1105TvSettingsOverlay.apk"
    run([
        JDK / "java", "-jar", TOOLS / "apksigner.jar", "sign",
        "--ks", key, "--ks-key-alias", "home-panel-tv", "--ks-pass", "file:" + str(password),
        "--v1-signing-enabled", "false", "--v2-signing-enabled", "true",
        "--v3-signing-enabled", "true", "--v4-signing-enabled", "false",
        "--out", candidate, aligned,
    ])
    run([JDK / "java", "-jar", TOOLS / "apksigner.jar", "verify", "--min-sdk-version", "28", candidate])

    temporary = RUNTIME / "Ct1105TvSettingsOverlay.apk.temporary"
    shutil.copy2(candidate, temporary)
    temporary.replace(RUNTIME / "Ct1105TvSettingsOverlay.apk")

    if aosp_sec and (aosp_sec / "testkey.pk8").is_file() and (aosp_sec / "testkey.x509.pem").is_file():
        sign_with_android_key(aligned, RUNTIME / "Ct1105TvSettingsOverlay-system.apk", aosp_sec / "testkey")

    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "result": "passed",
        "package": "org.ct1105.tvsettings.overlay",
        "apk": str((RUNTIME / "Ct1105TvSettingsOverlay.apk").relative_to(ROOT)),
        "bytes": candidate.stat().st_size,
        "sha256": digest(candidate),
    }
    if args.runtime_overlay:
        runtime_apk = RUNTIME / "Ct1105TvSettingsDietRuntime.apk"
        if args.panel_settings_apk:
            import panel_layouts
            panel_layouts.check_host(args.panel_settings_apk)
            panel_layouts.prepare(APP / "res", build / "panel-res")
            res_zip = build / "panel-res.zip"
            run([TOOLS / "aapt2", "compile", "--dir", build / "panel-res", "-o", res_zip])
            record["panel_settings_sha256"] = digest(args.panel_settings_apk)
        runtime_aligned = link_overlay(build, res_zip, APP / "AndroidManifest.runtime.xml")
        sign_with_android_key(runtime_aligned, runtime_apk, aosp_sec / "platform")
        record["runtime_overlay"] = {"package": "org.ct1105.tvsettings.diet",
                                     "apk": str(runtime_apk.relative_to(ROOT)), "sha256": digest(runtime_apk)}
    (RUNTIME / "build-result.json").write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(record, ensure_ascii=False))


if __name__ == "__main__":
    main()
