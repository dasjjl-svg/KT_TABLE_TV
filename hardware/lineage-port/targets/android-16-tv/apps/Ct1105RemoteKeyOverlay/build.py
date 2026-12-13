"""Build the CT1105 product RRO using the target platform signer."""
import argparse
import importlib.util
import os
import tempfile
from pathlib import Path


APP = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("overlay_sdk_build", APP.parent / "TvSettingsDietOverlay/build.py")
SDK = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SDK)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    source = os.environ.get("ANDROID_SRC")
    if not source:
        parser.error("Set ANDROID_SRC to the Android source used for this product")
    key = Path(source) / "build/make/target/product/security/platform"
    if not all(key.with_suffix(suffix).is_file() for suffix in (".pk8", ".x509.pem")):
        parser.error("The target platform signing pair is missing")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output) as temporary:
        build = Path(temporary)
        resources = build / "res.zip"
        SDK.run([SDK.TOOLS / "aapt2", "compile", "--dir", APP / "res", "-o", resources])
        aligned = SDK.link_overlay(build, resources, APP / "AndroidManifest.xml")
        apk = output / "Ct1105RemoteKeyOverlay.apk"
        SDK.sign_with_android_key(aligned, apk, key)
        print(apk)


if __name__ == "__main__":
    main()
