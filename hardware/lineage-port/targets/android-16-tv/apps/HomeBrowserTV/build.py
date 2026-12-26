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
RUNTIME = ROOT / "runtime/lineage-23.2/apps/HomeBrowserTV"
JDK, ANDROID, TOOLS = SDK_BUILD.JDK, SDK_BUILD.ANDROID, SDK_BUILD.TOOLS
run, digest = SDK_BUILD.run, SDK_BUILD.digest


def main():
    os.umask(0o077)
    RUNTIME.mkdir(parents=True, exist_ok=True)
    build = Path(tempfile.mkdtemp(prefix="build-", dir=RUNTIME))
    sources = sorted((APP / "src").rglob("*.java"))
    tests = sorted((APP / "tests").glob("*.java"))
    classes = build / "classes"; classes.mkdir()
    test_classes = build / "test-classes"; test_classes.mkdir()
    policies = [APP / "src/org/ct1105/homebrowser/tv" / (name + ".java") for name in (
        "BrowserUrlPolicy", "BrowserKeyPolicy")]
    run([JDK / "javac", "--release", "8", "-encoding", "UTF-8", "-d", test_classes, *policies, *tests])
    test_output = "\n".join(run([JDK / "java", "-cp", test_classes, test]).strip() for test in
                            ("BrowserUrlPolicyTest", "BrowserKeyPolicyTest"))
    compile_output = run([JDK / "javac", "--release", "8", "-encoding", "UTF-8", "-classpath", ANDROID,
                          "-d", classes, *sources])
    dex = build / "dex"; dex.mkdir()
    run([JDK / "java", "-cp", TOOLS / "d8.jar", "com.android.tools.r8.D8", "--release", "--min-api", "28",
         "--lib", ANDROID, "--output", dex, *sorted(classes.rglob("*.class"))])
    resources = build / "resources.zip"
    run([TOOLS / "aapt2", "compile", "--dir", APP / "res", "-o", resources])
    unsigned = build / "unsigned.apk"
    run([TOOLS / "aapt2", "link", "-o", unsigned, "-I", ANDROID, "--manifest", APP / "AndroidManifest.xml",
         "-A", APP / "assets", resources])
    with zipfile.ZipFile(unsigned, "a", zipfile.ZIP_DEFLATED) as archive:
        if archive.read("assets/spatial-navigation.js") != (APP / "assets/spatial-navigation.js").read_bytes():
            raise ValueError("Spatial navigation script mismatch")
        for path in sorted(dex.glob("*.dex")): archive.write(path, path.name)
    aligned = build / "aligned.apk"
    run([TOOLS / "zipalign", "-f", "4", unsigned, aligned])
    key, password = SDK_BUILD.signing_inputs()
    candidate = build / "HomeBrowserTV.apk"
    run([JDK / "java", "-jar", TOOLS / "apksigner.jar", "sign", "--ks", key,
         "--ks-key-alias", "home-panel-tv", "--ks-pass", "file:" + str(password),
         "--v1-signing-enabled", "false", "--v2-signing-enabled", "true", "--v3-signing-enabled", "true",
         "--v4-signing-enabled", "false", "--out", candidate, aligned])
    signing = run([JDK / "java", "-jar", TOOLS / "apksigner.jar", "verify", "--verbose", "--print-certs",
                   "--min-sdk-version", "28", candidate])
    run([TOOLS / "zipalign", "-c", "4", candidate])
    badging = run([TOOLS / "aapt2", "dump", "badging", candidate])
    for required in ("name='org.ct1105.homebrowser.tv'", "minSdkVersion:'28'", "targetSdkVersion:'36'"):
        if required not in badging: raise ValueError("APK identity or API level mismatch")
    manifest = ET.parse(APP / "AndroidManifest.xml").getroot()
    name = "{http://schemas.android.com/apk/res/android}name"
    permissions = [item.attrib[name] for item in manifest.findall("uses-permission")]
    if permissions != ["android.permission.INTERNET"]: raise ValueError("Unexpected browser permission")
    inputs = [APP / "AndroidManifest.xml", APP / "Android.bp", APP / "build.py",
              *sources, *tests, *sorted((APP / "res").rglob("*.xml")), APP / "assets/spatial-navigation.js"]
    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(), "result": "passed",
        "package": "org.ct1105.homebrowser.tv", "compile_sdk": 36, "target_sdk": 36, "min_sdk": 28,
        "apk": str(candidate.relative_to(ROOT)), "bytes": candidate.stat().st_size, "sha256": digest(candidate),
        "tests": test_output.strip(), "compiler_output": compile_output.strip(),
        "signature_verification": signing.strip(), "manifest_badging": badging.strip(),
        "permissions": permissions, "max_logical_tabs": 4, "max_live_webviews": 1,
        "source_sha256": {str(path.relative_to(ROOT)): digest(path) for path in inputs},
        "shared_builder_sha256": digest(APP.parent / "HomePanelTV/build.py"),
        "tool_sha256": {str(path.relative_to(ROOT)): digest(path) for path in
                        (ANDROID, TOOLS / "aapt2", TOOLS / "zipalign", TOOLS / "d8.jar", TOOLS / "apksigner.jar")},
        "runtime_verified": False, "remote_navigation_device_verified": False, "installed_on_device": False,
        "firmware_image_built": False, "korean_IME_bundled": False, "DRM_playback_verified": False,
        "scope": "Standalone SDK36 WebView TV browser; no product integration or device operation",
    }
    (build / "build-result.json").write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n")
    temporary = RUNTIME / "HomeBrowserTV.apk.temporary"
    shutil.copy2(candidate, temporary); temporary.replace(RUNTIME / "HomeBrowserTV.apk")
    android_src = os.environ.get("ANDROID_SRC")
    aosp_sec = Path(android_src) / "build/make/target/product/security" if android_src else None
    if aosp_sec and (aosp_sec / "testkey.pk8").is_file() and (aosp_sec / "testkey.x509.pem").is_file():
        sys_tmp = RUNTIME / "HomeBrowserTV-system.apk.temporary"
        run([JDK / "java", "-jar", TOOLS / "apksigner.jar", "sign",
             "--key", aosp_sec / "testkey.pk8", "--cert", aosp_sec / "testkey.x509.pem",
             "--v1-signing-enabled", "false", "--v2-signing-enabled", "true", "--v3-signing-enabled", "true",
             "--v4-signing-enabled", "false", "--out", sys_tmp, aligned])
        run([JDK / "java", "-jar", TOOLS / "apksigner.jar", "verify", "--min-sdk-version", "28", sys_tmp])
        sys_tmp.replace(RUNTIME / "HomeBrowserTV-system.apk")
    (RUNTIME / "build-result.json").write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({key: record[key] for key in ("result", "apk", "bytes", "sha256", "tests", "runtime_verified")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
