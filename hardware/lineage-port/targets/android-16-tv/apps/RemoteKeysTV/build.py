"""Build the isolated platform remote service for the CT1105 Android 16 image."""
import argparse
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import zipfile

APP = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("overlay_builder", APP.parent / "TvSettingsDietOverlay/build.py")
sdk = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sdk)
run, jdk, android, tools = sdk.run, sdk.JDK, sdk.ANDROID, sdk.TOOLS


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--platform-key-prefix", type=Path)
    args = parser.parse_args()
    key = args.platform_key_prefix or Path(os.environ["ANDROID_SRC"]) / "build/make/target/product/security/platform"
    out = args.output_dir or APP.parents[5] / "runtime/lineage-23.2/apps/RemoteKeysTV"
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        build = Path(tmp)
        classes, dex, tests = build / "classes", build / "dex", build / "tests"
        for directory in (classes, dex, tests):
            directory.mkdir()
        javac = [jdk / "javac", "--release", "8", "-encoding", "UTF-8"]
        run([*javac, "-d", tests, *APP.glob("src/**/*Policy.java"),
             *APP.glob("src/**/NetflixTransport.java"), *APP.glob("tests/*.java")])
        print(run([jdk / "java", "-ea", "-cp", tests, "org.ct1105.remotekeys.tv.RemotePolicyTest"]).strip())
        print(run([jdk / "java", "-ea", "-cp", tests, "org.ct1105.remotekeys.tv.ShufflePolicyTest"]).strip())
        for case in ("NetflixTransportTest", "NetflixNavigationTest"):
            print(run([jdk / "java", "-ea", "-cp", tests, "org.ct1105.remotekeys.tv." + case]).strip())
        print(run([sys.executable, "-B", APP / "tests/check_netflix_remote.py"]).strip())
        print(run([sys.executable, "-B", APP / "tests/check_netflix_playback.py"]).strip())
        for check in ("panel_controls/run.py", "mini_player_keys/run.py", "vod_focus/run.py",
                      "vod_focus/integration.py", "live_panel/run.py"):
            print(run([sys.executable, "-B", APP / "tests" / check]).strip())
        run([*javac, "-classpath", android, "-d", classes, *sorted(APP.glob("src/**/*.java"))])
        run([jdk / "java", "-cp", tools / "d8.jar", "com.android.tools.r8.D8", "--release",
             "--min-api", "36", "--lib", android, "--output", dex, *sorted(classes.rglob("*.class"))])
        resources, unsigned = build / "res.zip", build / "unsigned.apk"
        run([tools / "aapt2", "compile", "--dir", APP / "res", "-o", resources])
        run([tools / "aapt2", "link", "-o", unsigned, "-I", android, "--manifest",
             APP / "AndroidManifest.xml", resources])
        with zipfile.ZipFile(unsigned, "a", zipfile.ZIP_DEFLATED) as apk:
            apk.write(dex / "classes.dex", "classes.dex")
        aligned = build / "aligned.apk"
        run([tools / "zipalign", "-f", "4", unsigned, aligned])
        sdk.sign_with_android_key(aligned, out / "RemoteKeysTV.apk", key)
        print(out / "RemoteKeysTV.apk")


if __name__ == "__main__":
    main()
