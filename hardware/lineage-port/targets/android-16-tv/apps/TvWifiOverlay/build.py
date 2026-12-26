"""Build the CT1105-SB Wi-Fi retry RRO alongside the original TV overlay."""
import argparse
import hashlib
from pathlib import Path
import re
import subprocess
import tempfile
from zipfile import ZipFile


HERE = Path(__file__).resolve().parent
BASE = "1087364ba434f61e88ce80339e0dc9179ad38db730f5cf1e9b61b1e66ea0f59a"
SETTING = "integer/config_wifiBssidBlocklistMonitorApUnableToHandleNewStaThreshold"


def output(*args):
    return subprocess.check_output(args, text=True)


def resources(aapt, apk):
    table = output(aapt, "dump", "resources", apk)
    return dict(re.findall(r"resource 0x[0-9a-f]+ (\S+)\s+\(\) (\S+)", table))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("original", type=Path)
    parser.add_argument("sdk", type=Path, help="Android SDK root with platform 36 and build-tools 36.0.0")
    parser.add_argument("key", type=Path, help="local signing key prefix, without .pk8")
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    if hashlib.sha256(args.original.read_bytes()).hexdigest() != BASE:
        raise SystemExit("Review the TV's Wi-Fi defaults before targeting another build")
    if args.original.resolve() == args.out.resolve():
        raise SystemExit("Keep the original APK")
    tools = args.sdk / "build-tools/36.0.0"
    aapt = tools / "aapt2"
    signer = ["java", "-jar", tools / "lib/apksigner.jar"]

    def certificate(apk):
        details = output(*signer, "verify", "--print-certs", apk)
        return re.search(r"certificate SHA-256 digest: ([0-9a-f]{64})", details)[1]

    with tempfile.TemporaryDirectory(dir=args.out.resolve().parent) as work:
        root = Path(work)
        result = root / "signed.apk"
        subprocess.run([aapt, "compile", "--dir", HERE / "res", "-o", root / "res.zip"], check=True)
        subprocess.run([aapt, "link", "-I", args.sdk / "platforms/android-36/android.jar",
                        "--manifest", HERE / "AndroidManifest.xml", "-o", root / "raw.apk",
                        root / "res.zip"], check=True)
        subprocess.run([tools / "zipalign", "-p", "4", root / "raw.apk", root / "aligned.apk"], check=True)
        subprocess.run([*signer, "sign", "--key", args.key.with_suffix(".pk8"),
                        "--cert", args.key.with_suffix(".x509.pem"), "--v1-signing-enabled", "false",
                        "--v2-signing-enabled", "true", "--v3-signing-enabled", "true",
                        "--v4-signing-enabled", "false",
                        "--out", result, root / "aligned.apk"], check=True)
        if certificate(args.original) != certificate(result):
            raise SystemExit("Signing certificate mismatch")
        previous = resources(aapt, args.original)
        if len(previous) != 4 or SETTING in previous or resources(aapt, result) != {SETTING: "3"}:
            raise SystemExit("Unexpected Wi-Fi resource changes")
        with ZipFile(result) as apk:
            if set(apk.namelist()) != {"AndroidManifest.xml", "resources.arsc"}:
                raise SystemExit(f"Unexpected APK contents {apk.namelist()}")
        result.replace(args.out)
    print(hashlib.sha256(args.out.read_bytes()).hexdigest())


if __name__ == "__main__":
    main()
