#!/usr/bin/env python3
"""Build the CT1105 TV privacy indicator geometry overlay."""
import argparse
import importlib.util
import json
import os
import re
import stat
import tempfile
from datetime import datetime, timezone
from pathlib import Path

APP = Path(__file__).resolve().parent
ROOT = APP.parents[5]
SPEC = importlib.util.spec_from_file_location("panel_sdk_builder", APP.parent / "HomePanelTV/build.py")
SDK_BUILD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SDK_BUILD)
RUNTIME = ROOT / "runtime/lineage-23.2/apps/SystemUiVoiceOverlay"
JDK, ANDROID, TOOLS = SDK_BUILD.JDK, SDK_BUILD.ANDROID, SDK_BUILD.TOOLS
run, digest = SDK_BUILD.run, SDK_BUILD.digest
PACKAGE = "org.ct1105.systemui.miccorner"


def signer(apk):
    verified = run([JDK / "java", "-jar", TOOLS / "apksigner.jar",
                    "verify", "--print-certs", apk])
    matches = re.findall(r"^Signer #\d+ certificate SHA-256 digest: ([0-9a-f]{64})$",
                         verified, re.MULTILINE)
    if len(matches) != 1:
        raise ValueError("Expected a single verified signer")
    return matches[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=RUNTIME)
    parser.add_argument("--target", type=Path, help="Verify resources and signer against TvSystemUI.apk")
    args = parser.parse_args()
    android_src = os.environ.get("ANDROID_SRC", str(ROOT / "android"))
    aosp_sec = Path(android_src) / "build/make/target/product/security"
    if not aosp_sec.exists() and not os.environ.get("ANDROID_SRC") and args.target:
        # Same local signing directory as hardware/panel_recovery.py.
        aosp_sec = ROOT / "runtime/panel-signing-transition"
        for path in (aosp_sec, aosp_sec / "platform.pk8", aosp_sec / "platform.x509.pem"):
            if path.resolve() != path or path.stat().st_uid != os.getuid() or stat.S_IMODE(path.stat().st_mode) & 0o077:
                raise SystemExit("Invalid local signing file permissions")
    key_prefix = aosp_sec / "platform"
    if not key_prefix.with_suffix(".pk8").is_file() or not key_prefix.with_suffix(".x509.pem").is_file():
        raise SystemExit(f"Missing platform signing key in {aosp_sec}")

    os.umask(0o077)
    args.output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="build-", dir=args.output) as tmp:
        build = Path(tmp)
        res_zip = build / "res.zip"
        run([TOOLS / "aapt2", "compile", "--dir", APP / "res", "-o", res_zip])
        unsigned = build / "unsigned.apk"
        run([
            TOOLS / "aapt2", "link",
            "-o", unsigned,
            "-I", ANDROID,
            "--no-resource-deduping", "--no-resource-removal",
            "--manifest", APP / "AndroidManifest.xml",
            res_zip,
        ])
        aligned = build / "aligned.apk"
        run([TOOLS / "zipalign", "-f", "4", unsigned, aligned])
        output = args.output / "Ct1105MicCorner.apk"
        temp_out = build / "signed.apk"
        run([
            JDK / "java", "-jar", TOOLS / "apksigner.jar", "sign",
            "--key", key_prefix.with_suffix(".pk8"),
            "--cert", key_prefix.with_suffix(".x509.pem"),
            "--v1-signing-enabled", "false",
            "--v2-signing-enabled", "true",
            "--v3-signing-enabled", "true",
            "--v4-signing-enabled", "false",
            "--out", temp_out,
            aligned,
        ])
        run([JDK / "java", "-jar", TOOLS / "apksigner.jar", "verify", "--min-sdk-version", "28", temp_out])
        resources = run([TOOLS / "aapt2", "dump", "resources", temp_out])
        names = set(re.findall(r"resource 0x[0-9a-f]+ (\S+)", resources))
        expected = {"dimen/privacy_chip" + suffix for suffix in (
            "s_bar_padding", "_margin", "_height", "_radius", "_dot_bg_width",
            "_dot_bg_height", "_dot_bg_radius", "_icon_size",
            "_icon_margin_in_between", "_padding_horizontal", "_collapsed_icon_size",
        )}
        if names != expected:
            raise ValueError("Only privacy indicator dimensions may be changed")
        if args.target:
            badging = run([TOOLS / "aapt2", "dump", "badging", args.target])
            target = run([TOOLS / "aapt2", "dump", "resources", args.target])
            if "package: name='com.android.systemui'" not in badging or signer(args.target) != signer(temp_out):
                raise ValueError("SystemUI package or certificate mismatch")
            if not names.issubset(set(re.findall(r"resource 0x[0-9a-f]+ (\S+)", target))):
                raise ValueError("Target lacks required privacy indicator dimensions")
        temp_out.replace(output)

    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "result": "passed",
        "package": PACKAGE,
        "apk": os.path.relpath(output, ROOT),
        "target_sha256": digest(args.target) if args.target else None,
        "resources": sorted(names),
        "bytes": output.stat().st_size,
        "sha256": digest(output),
    }
    (args.output / "build-result.json").write_text(json.dumps(record, indent=2) + "\n")
    print(json.dumps(record))


if __name__ == "__main__":
    main()
