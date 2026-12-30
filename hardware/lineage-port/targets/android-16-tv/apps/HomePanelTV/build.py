import argparse
import hashlib
import json
import os
import secrets
import stat
import subprocess
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path


APP = Path(__file__).resolve().parent
ROOT = APP.parents[5]
SDK = ROOT / "hardware/tooling/android"
TOOLS = SDK / "build36"
ANDROID = SDK / "platform36/android.jar"
JDK = Path("/opt/homebrew/opt/openjdk/bin")
RUNTIME = ROOT / "runtime/lineage-23.2"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(args):
    result = subprocess.run([str(arg) for arg in args], text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if result.returncode:
        raise RuntimeError(result.stdout)
    return result.stdout


def signing_inputs():
    directory = RUNTIME / "app-signing"
    directory.mkdir(mode=0o700, exist_ok=True)
    if directory.is_symlink() or directory.resolve() != directory:
        raise ValueError("Signing directory must not be a symlink")
    info = directory.stat()
    if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise ValueError("Signing directory must be owned by this user with mode 0700")
    password = directory / "password"
    key = directory / "home-panel-tv.p12"
    if not password.exists() and not key.exists():
        descriptor = os.open(password, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, "w") as stream:
            stream.write(secrets.token_urlsafe(40) + "\n")
        run([JDK / "keytool", "-genkeypair", "-alias", "home-panel-tv", "-keyalg", "RSA",
             "-keysize", "3072", "-validity", "3650", "-dname", "CN=Home Panel TV Development",
             "-keystore", key, "-storetype", "PKCS12", "-storepass:file", password,
             "-keypass:file", password])
    for path in (password, key):
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1):
            raise ValueError("Signing inputs must be private regular files")
    return key, password


def stock_compile_libraries(build):
    # javac needs bootstrap method symbols to emit Java lambdas. D8 desugars
    # them for API 22. These SDK stubs never become part of the application.
    stubs = TOOLS / "core-lambda-stubs.jar"
    if not stubs.is_file():
        with zipfile.ZipFile(SDK / "build-tools_r36_macosx.zip") as archive:
            stubs = build / "core-lambda-stubs.jar"
            stubs.write_bytes(archive.read("android-16/core-lambda-stubs.jar"))
    return os.pathsep.join((str(SDK / "platform22/android.jar"), str(stubs)))


def build_app(build, output, stock):
    platform = SDK / "platform22/android.jar" if stock else ANDROID
    minimum = 22 if stock else 28
    target = 22 if stock else 36
    package = "org.ct1105.homepanel.stock" if stock else "org.ct1105.homepanel.tv"
    basename = "HomePanelTV-stock" if stock else "HomePanelTV"
    manifest = APP / ("AndroidManifest.stock.xml" if stock else "AndroidManifest.xml")
    classes = build / "classes"
    classes.mkdir()
    common = APP / "src/org/ct1105/homepanel/tv"
    if stock:
        # Stock installs as an ordinary application; only compile the launcher
        # and its shared policies. No system integration classes enter the DEX.
        sources = [common / (name + ".java") for name in (
            "HomeActivity", "PanelBackdrop", "HomeLayoutEditor", "LivingAirView", "PanelActivity", "StandbyClockView", "HomeRemotePolicy", "PanelApiClient", "PanelUrlPolicy", "GenieCommandPolicy",
            "SettingsPane", "QuickSlots", "VolumePolicy", "VolumePersistence")]
    else:
        sources = sorted((APP / "src").rglob("*.java"))
        # Share the view with VoiceServiceTV. Capture and AI credentials stay in its process.
        voice = APP.parent / "VoiceServiceTV/src/org/ct1105/voice/tv"
        sources.extend(voice / (name + ".java") for name in
                       ("VoicePopup", "VoiceOrb", "VoiceUi", "VoiceCommands"))
    sources += sorted((APP / ("stock-src" if stock else "modern-src")).rglob("*.java"))
    tests = sorted((APP / "tests").glob("*.java"))
    test_classes = build / "test-classes"
    test_classes.mkdir()
    policies = [common / (name + ".java") for name in (
        "PanelUrlPolicy", "PanelApiClient", "GenieCommandPolicy", "GenieKeyPolicy", "HomeRemotePolicy", "QuickSlots", "VolumePolicy")]
    policies.append(APP / "modern-src/org/ct1105/homepanel/tv/UsbPlaylist.java")
    run([JDK / "javac", "--release", "8", "-encoding", "UTF-8", "-d", test_classes,
         "-classpath", ANDROID, *policies, *tests])
    test_output = run([JDK / "java", "-cp", os.pathsep.join((str(test_classes), str(ANDROID))),
                       "PanelUrlPolicyTest"])
    if stock:
        compile_flags = ["-source", "8", "-target", "8", "-bootclasspath", stock_compile_libraries(build)]
    else:
        compile_flags = ["--release", "8", "-classpath", platform]
    compile_output = run([JDK / "javac", *compile_flags, "-encoding", "UTF-8", "-d", classes, *sources])
    dex = build / "dex"
    dex.mkdir()
    run([JDK / "java", "-cp", TOOLS / "d8.jar", "com.android.tools.r8.D8", "--release",
         "--min-api", str(minimum), "--lib", platform, "--output", dex, *sorted(classes.rglob("*.class"))])
    resources = build / "resources.zip"
    run([TOOLS / "aapt2", "compile", "--dir", APP / "res", "-o", resources])
    unsigned = build / "unsigned.apk"
    run([TOOLS / "aapt2", "link", "-o", unsigned, "-I", platform, "--manifest", manifest, resources])
    with zipfile.ZipFile(unsigned, "a", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(dex.glob("*.dex")):
            archive.write(path, path.name)
    aligned = build / "aligned.apk"
    run([TOOLS / "zipalign", "-f", "4", unsigned, aligned])
    key, password = signing_inputs()
    apk = output / (basename + ".apk")
    candidate = build / apk.name
    run([JDK / "java", "-jar", TOOLS / "apksigner.jar", "sign", "--ks", key,
         "--ks-key-alias", "home-panel-tv", "--ks-pass", "file:" + str(password),
         "--v1-signing-enabled", str(stock).lower(), "--v2-signing-enabled", "true",
         "--v3-signing-enabled", "true", "--v4-signing-enabled", "false", "--out", candidate, aligned])
    signing = run([JDK / "java", "-jar", TOOLS / "apksigner.jar", "verify", "--verbose",
                   "--print-certs", "--min-sdk-version", str(minimum), candidate])
    if stock:
        api22_signing = run([JDK / "java", "-jar", TOOLS / "apksigner.jar", "verify", "--verbose",
                             "--min-sdk-version", "22", "--max-sdk-version", "22", candidate])
        if "Verified using v1 scheme (JAR signing): true" not in api22_signing:
            raise ValueError("Stock APK requires a valid API 22 JAR signature")
    badging = run([TOOLS / "aapt2", "dump", "badging", candidate])
    if (f"name='{package}'" not in badging or f"targetSdkVersion:'{target}'" not in badging
            or f"minSdkVersion:'{minimum}'" not in badging):
        raise ValueError("Unexpected APK identity or SDK")
    candidate.replace(apk)
    android_src = os.environ.get("ANDROID_SRC")
    aosp_sec = Path(android_src) / "build/make/target/product/security" if android_src else None
    if not stock and aosp_sec and (aosp_sec / "testkey.pk8").is_file() and (aosp_sec / "testkey.x509.pem").is_file():
        sys_tmp = build / "HomePanelTV-system.apk"
        run([JDK / "java", "-jar", TOOLS / "apksigner.jar", "sign",
             "--key", aosp_sec / "testkey.pk8", "--cert", aosp_sec / "testkey.x509.pem",
             "--v1-signing-enabled", "false", "--v2-signing-enabled", "true",
             "--v3-signing-enabled", "true", "--v4-signing-enabled", "false",
             "--out", sys_tmp, aligned])
        run([JDK / "java", "-jar", TOOLS / "apksigner.jar", "verify", "--min-sdk-version", "28", sys_tmp])
        sys_tmp.replace(output / sys_tmp.name)
    inputs = [manifest, APP / "Android.bp", APP / "build.py",
              *sources, *tests, *sorted((APP / "res").rglob("*.xml"))]
    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(), "result": "passed",
        "package": package, "compile_sdk": target, "target_sdk": target, "min_sdk": minimum,
        "apk": str(apk.relative_to(ROOT) if apk.is_relative_to(ROOT) else apk),
        "bytes": apk.stat().st_size, "sha256": digest(apk),
        "tests": test_output.strip(), "compiler_output": compile_output.strip(),
        "signature_verification": signing.strip(), "manifest_badging": badging.strip(),
        "source_sha256": {str(path.relative_to(ROOT)): digest(path) for path in inputs},
        "tool_sha256": {str(path.relative_to(ROOT)): digest(path) for path in
                        (platform, TOOLS / "aapt2", TOOLS / "zipalign", TOOLS / "d8.jar", TOOLS / "apksigner.jar")},
        "runtime_verified": False, "installed_on_device": False, "firmware_image_built": False,
        "speech_provider_bundled": False, "browser_bundled": False, "media_clients_bundled": False,
        "scope": ("Standalone stock Android 5.1 launcher; ordinary app signing, physical verification pending"
                  if stock else "Standalone SDK36 TV home prototype; provider integration and device runtime validation pending"),
    }
    (output / (basename + "-build.json")).write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({key: record[key] for key in ("result", "apk", "bytes", "sha256", "tests", "runtime_verified")}, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description="Build the native HomePanelTV APK")
    parser.add_argument("--flavor", choices=("modern", "stock"), default="modern")
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args()
    stock = args.flavor == "stock"
    os.umask(0o077)
    output = (args.output_dir or (RUNTIME / ("apps-stock" if stock else "apps"))).resolve()
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".homepanel-build-", dir=output) as tmp:
        build_app(Path(tmp), output, stock)


if __name__ == "__main__":
    main()
