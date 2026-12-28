import importlib.util
import json
import os
import shutil
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timezone
from pathlib import Path


APP = Path(__file__).resolve().parent
ROOT = APP.parents[5]
SPEC = importlib.util.spec_from_file_location("panel_sdk_builder", APP.parent / "HomePanelTV/build.py")
SDK_BUILD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SDK_BUILD)
RUNTIME = ROOT / "runtime/lineage-23.2/apps/VoiceServiceTV"
JDK, ANDROID, TOOLS = SDK_BUILD.JDK, SDK_BUILD.ANDROID, SDK_BUILD.TOOLS
run, digest = SDK_BUILD.run, SDK_BUILD.digest


def main():
    os.umask(0o077)
    RUNTIME.mkdir(parents=True, exist_ok=True)
    build = Path(tempfile.mkdtemp(prefix="build-", dir=RUNTIME))
    sources = sorted((APP / "src").rglob("*.java"))
    tests = sorted((APP / "tests").glob("*.java"))
    classes = build / "classes"
    classes.mkdir()
    test_classes = build / "test-classes"
    test_classes.mkdir()
    policy = APP / "src/org/ct1105/voice/tv/VoicePolicy.java"
    run([JDK / "javac", "--release", "8", "-encoding", "UTF-8", "-d", test_classes, policy, *tests])
    test_output = run([JDK / "java", "-cp", test_classes, "VoicePolicyTest"])
    compile_output = run([JDK / "javac", "--release", "8", "-encoding", "UTF-8", "-classpath", ANDROID,
                          "-d", classes, *sources])
    dex = build / "dex"
    dex.mkdir()
    run([JDK / "java", "-cp", TOOLS / "d8.jar", "com.android.tools.r8.D8", "--release", "--min-api", "28",
         "--lib", ANDROID, "--output", dex, *sorted(classes.rglob("*.class"))])
    resources = build / "resources.zip"
    run([TOOLS / "aapt2", "compile", "--dir", APP / "res", "-o", resources])
    unsigned = build / "unsigned.apk"
    run([TOOLS / "aapt2", "link", "-o", unsigned, "-I", ANDROID, "--manifest", APP / "AndroidManifest.xml", resources])
    with zipfile.ZipFile(unsigned, "a", zipfile.ZIP_DEFLATED) as archive:
        archive.write(APP/"assets/genie.gtw", "assets/genie.gtw")
        for path in sorted(dex.glob("*.dex")):
            archive.write(path, path.name)
    aligned = build / "aligned.apk"
    run([TOOLS / "zipalign", "-f", "4", unsigned, aligned])
    key, password = SDK_BUILD.signing_inputs()
    candidate = build / "VoiceServiceTV.apk"
    run([JDK / "java", "-jar", TOOLS / "apksigner.jar", "sign", "--ks", key,
         "--ks-key-alias", "home-panel-tv", "--ks-pass", "file:" + str(password),
         "--v1-signing-enabled", "false", "--v2-signing-enabled", "true", "--v3-signing-enabled", "true",
         "--v4-signing-enabled", "false", "--out", candidate, aligned])
    signing = run([JDK / "java", "-jar", TOOLS / "apksigner.jar", "verify", "--verbose", "--print-certs",
                   "--min-sdk-version", "28", candidate])
    run([TOOLS / "zipalign", "-c", "4", candidate])
    badging = run([TOOLS / "aapt2", "dump", "badging", candidate])
    for required in ("name='org.ct1105.voice.tv'", "minSdkVersion:'28'", "targetSdkVersion:'36'"):
        if required not in badging:
            raise ValueError("APK identity or API level mismatch")
    manifest = ET.parse(APP / "AndroidManifest.xml").getroot()
    attr = "{http://schemas.android.com/apk/res/android}"
    if manifest.attrib.get(attr + "forceQueryable") != "true":
        raise ValueError("VoiceServiceTV must set android:forceQueryable=true for SDK30+ SpeechRecognizer callers")
    permissions = sorted(item.attrib[attr + "name"] for item in manifest.findall("uses-permission"))
    expected_permissions = [
        "android.permission.BLUETOOTH",
        "android.permission.BLUETOOTH_CONNECT",
        "android.permission.FOREGROUND_SERVICE",
        "android.permission.FOREGROUND_SERVICE_MEDIA_PLAYBACK",
        "android.permission.FOREGROUND_SERVICE_MICROPHONE",
        "android.permission.INTERNET",
        "android.permission.MODIFY_AUDIO_SETTINGS",
        "android.permission.POST_NOTIFICATIONS",
        "android.permission.RECORD_AUDIO",
    ]
    if permissions != expected_permissions:
        raise ValueError("Unexpected VoiceServiceTV permissions")
    inputs = [APP / "AndroidManifest.xml", APP / "Android.bp", APP / "build.py",
              *sources, *tests, APP/"assets/genie.gtw", *sorted((APP / "res").rglob("*.xml"))]
    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "result": "passed",
        "package": "org.ct1105.voice.tv",
        "compile_sdk": 36,
        "target_sdk": 36,
        "min_sdk": 28,
        "apk": str(candidate.relative_to(ROOT)),
        "bytes": candidate.stat().st_size,
        "sha256": digest(candidate),
        "tests": test_output.strip(),
        "compiler_output": compile_output.strip(),
        "signature_verification": signing.strip(),
        "manifest_badging": badging.strip(),
        "permissions": permissions,
        "source_sha256": {str(path.relative_to(ROOT)): digest(path) for path in inputs},
    }
    (build / "build-result.json").write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n")
    temporary = RUNTIME / "VoiceServiceTV.apk.temporary"
    shutil.copy2(candidate, temporary)
    temporary.replace(RUNTIME / "VoiceServiceTV.apk")
    android_src = os.environ.get("ANDROID_SRC")
    aosp_sec = Path(android_src) / "build/make/target/product/security" if android_src else None
    if aosp_sec and (aosp_sec / "testkey.pk8").is_file() and (aosp_sec / "testkey.x509.pem").is_file():
        sys_tmp = RUNTIME / "VoiceServiceTV-system.apk.temporary"
        run([JDK / "java", "-jar", TOOLS / "apksigner.jar", "sign",
             "--key", aosp_sec / "testkey.pk8", "--cert", aosp_sec / "testkey.x509.pem",
             "--v1-signing-enabled", "false", "--v2-signing-enabled", "true",
             "--v3-signing-enabled", "true", "--v4-signing-enabled", "false",
             "--out", sys_tmp, aligned])
        run([JDK / "java", "-jar", TOOLS / "apksigner.jar", "verify", "--min-sdk-version", "28", sys_tmp])
        sys_tmp.replace(RUNTIME / "VoiceServiceTV-system.apk")
    (RUNTIME / "build-result.json").write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({k: record[k] for k in ("result", "apk", "bytes", "sha256", "tests")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
