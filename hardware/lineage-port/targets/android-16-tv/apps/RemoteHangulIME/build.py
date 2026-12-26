import argparse
import importlib.util
import json
import os
import shutil
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path


APP = Path(__file__).resolve().parent
ROOT = APP.parents[5]
SPEC = importlib.util.spec_from_file_location("panel_sdk_builder", APP.parent / "HomePanelTV/build.py")
SDK_BUILD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SDK_BUILD)
RUNTIME = ROOT / "runtime/lineage-23.2/apps/RemoteHangulIME"
JDK, ANDROID, TOOLS = SDK_BUILD.JDK, SDK_BUILD.ANDROID, SDK_BUILD.TOOLS
run, digest = SDK_BUILD.run, SDK_BUILD.digest


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=RUNTIME)
    output = parser.parse_args().output.resolve()
    os.umask(0o077)
    output.mkdir(parents=True, exist_ok=True)
    build = Path(tempfile.mkdtemp(prefix="build-", dir=output))

    # Compile resources & link base APK + R.java
    res_zip = build / "res.zip"
    run([TOOLS / "aapt2", "compile", "--dir", APP / "res", "-o", res_zip])
    gen = build / "gen"
    gen.mkdir()
    unsigned = build / "unsigned.apk"
    run([
        TOOLS / "aapt2", "link",
        "-o", unsigned,
        "-I", ANDROID,
        "--manifest", APP / "AndroidManifest.xml",
        "--java", gen,
        "-A", APP / "assets",
        res_zip,
    ])

    # Compile Java and exercise the same classes before building DEX
    classes = build / "classes"
    classes.mkdir()
    sources = sorted((APP / "src").rglob("*.java")) + sorted(gen.rglob("*.java"))
    compile_output = run([
        JDK / "javac", "--release", "8", "-encoding", "UTF-8",
        "-classpath", ANDROID, "-d", classes, *sources,
    ])
    test_classes = build / "test-classes"
    test_classes.mkdir()
    test_classpath = os.pathsep.join(map(str, (test_classes, classes, ANDROID)))
    run([JDK / "javac", "--release", "8", "-encoding", "UTF-8", "-d", test_classes,
         "-classpath", test_classpath, *sorted((APP / "tests").glob("*.java"))])
    test_output = "\n".join(run([JDK / "java", "-cp", test_classpath, test]).strip() for test in
                            ("org.ct1105.input.tv.QwertyInputTest", "org.ct1105.input.tv.KeyRoutingTest"))
    dex = build / "dex"
    dex.mkdir()
    run([
        JDK / "java", "-cp", TOOLS / "d8.jar", "com.android.tools.r8.D8",
        "--release", "--min-api", "28", "--lib", ANDROID,
        "--output", dex, *sorted(classes.rglob("*.class")),
    ])
    with zipfile.ZipFile(unsigned, "a", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(dex.glob("*.dex")):
            archive.write(path, path.name)

    # 4. Align & sign
    aligned = build / "aligned.apk"
    run([TOOLS / "zipalign", "-f", "4", unsigned, aligned])
    key, password = SDK_BUILD.signing_inputs()
    candidate = build / "RemoteHangulIME.apk"
    run([
        JDK / "java", "-jar", TOOLS / "apksigner.jar", "sign",
        "--ks", key, "--ks-key-alias", "home-panel-tv", "--ks-pass", "file:" + str(password),
        "--v1-signing-enabled", "false", "--v2-signing-enabled", "true",
        "--v3-signing-enabled", "true", "--v4-signing-enabled", "false",
        "--out", candidate, aligned,
    ])
    signing = run([
        JDK / "java", "-jar", TOOLS / "apksigner.jar", "verify",
        "--verbose", "--print-certs", "--min-sdk-version", "28", candidate,
    ])
    run([TOOLS / "zipalign", "-c", "4", candidate])
    badging = run([TOOLS / "aapt2", "dump", "badging", candidate])
    for required in ("name='org.ct1105.input.tv'", "minSdkVersion:'28'", "targetSdkVersion:'36'"):
        if required not in badging:
            raise ValueError("APK identity or API level mismatch")

    temporary = output / "RemoteHangulIME.apk.temporary"
    shutil.copy2(candidate, temporary)
    temporary.replace(output / "RemoteHangulIME.apk")

    android_src = os.environ.get("ANDROID_SRC")
    aosp_sec = Path(android_src) / "build/make/target/product/security" if android_src else None
    if aosp_sec and (aosp_sec / "testkey.pk8").is_file() and (aosp_sec / "testkey.x509.pem").is_file():
        sys_tmp = output / "RemoteHangulIME-system.apk.temporary"
        run([
            JDK / "java", "-jar", TOOLS / "apksigner.jar", "sign",
            "--key", aosp_sec / "testkey.pk8", "--cert", aosp_sec / "testkey.x509.pem",
            "--v1-signing-enabled", "false", "--v2-signing-enabled", "true",
            "--v3-signing-enabled", "true", "--v4-signing-enabled", "false",
            "--out", sys_tmp, aligned,
        ])
        run([JDK / "java", "-jar", TOOLS / "apksigner.jar", "verify", "--min-sdk-version", "28", sys_tmp])
        sys_tmp.replace(output / "RemoteHangulIME-system.apk")

    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "result": "passed",
        "package": "org.ct1105.input.tv",
        "apk": os.path.relpath(output / "RemoteHangulIME.apk", ROOT) if output.is_relative_to(ROOT)
               else str(output / "RemoteHangulIME.apk"),
        "bytes": candidate.stat().st_size,
        "sha256": digest(candidate),
        "tests": test_output.strip(),
        "compiler_output": compile_output.strip(),
        "signature_verification": signing.strip(),
    }
    (output / "build-result.json").write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({k: record[k] for k in ("result", "apk", "bytes", "sha256", "tests")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
