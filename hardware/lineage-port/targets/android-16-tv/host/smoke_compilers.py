#!/usr/bin/env python3
import argparse
import datetime
import hashlib
import json
import pathlib
import subprocess
import sys


ROOT = pathlib.Path(__file__).resolve().parents[5]
LIMA = ROOT / "hardware/lineage-port/targets/lineage-16.0/host/lima.py"
IMAGE = "ct1105-android16-host@sha256:d5140fd318439f7892c656060bb063bceddbcd3e83d71b4c7e106687a156c9c6"
PINS = {
    "prebuilts/go/linux-x86": "71c50d4d0da8b3dee5c70ee45789d001674ca5f6",
    "prebuilts/jdk/jdk21": "ef5bcc92586b839ae3dbacc154127092fa4002ec",
    "prebuilts/clang/host/linux-x86": "9916fb51ccb914d62d35ad9a7b9b21d2ef046928",
}
BINARIES = {
    "go": "prebuilts/go/linux-x86/bin/go",
    "java": "prebuilts/jdk/jdk21/linux-x86/bin/java",
    "javac": "prebuilts/jdk/jdk21/linux-x86/bin/javac",
    "clang": "prebuilts/clang/host/linux-x86/clang-r563880c/bin/clang",
}


def run(args, timeout=120):
    result = subprocess.run(args, text=True, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, timeout=timeout)
    if result.returncode:
        raise RuntimeError(f"exit={result.returncode}: {args!r}\n{result.stdout}")
    return result.stdout


def guest(*args, timeout=120):
    return run([sys.executable, str(LIMA), "shell", "ctpie", *args], timeout)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=pathlib.Path,
                        default=pathlib.Path("${LINEAGE_SOURCE_ROOT}/android"))
    parser.add_argument("--without-clang", action="store_true")
    parser.add_argument("--output", type=pathlib.Path,
                        default=ROOT / "runtime/lineage-23.2/host/compiler-smoke.json")
    args = parser.parse_args()
    receipt = {
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "platform_build_ready": False,
        "scope": "Pinned host compiler execution and small compilation only",
        "image": IMAGE,
        "runtime": "Linux amd64 container via Rosetta on Linux arm64 Lima VM",
        "source": str(args.source),
        "pins": {}, "binary_sha256": {}, "checks": {},
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    try:
        for path, expected in PINS.items():
            if args.without_clang and "clang" in path:
                continue
            checkout = args.source / path
            actual = run(["git", "-C", str(checkout), "rev-parse", "HEAD"]).strip()
            if actual != expected:
                raise RuntimeError(f"Wrong pinned HEAD: {path}: {actual}")
            run(["git", "-C", str(checkout), "diff", "--quiet", "HEAD", "--"])
            receipt["pins"][path] = actual
        for name, path in BINARIES.items():
            if args.without_clang and name == "clang":
                continue
            digest = hashlib.sha256()
            with (args.source / path).open("rb") as handle:
                for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                    digest.update(chunk)
            receipt["binary_sha256"][name] = digest.hexdigest()
        receipt["checks"]["guest"] = guest("sh", "-c", "uname -a; ldd --version | head -n 1; findmnt /mnt/android16-source; cat /proc/sys/fs/binfmt_misc/rosetta; free -h")
        guest("sudo", "-n", "install", "-d", "-o", "501", "-g", "1000", "-m", "0755",
              "/work/android16-host/smoke", "/work/android16-host/smoke/home")
        script = r'''set -eu
test "$HOME" = /home/user
test -w /home/user
printf 'default HOME=%s\n' "$HOME"
export JAVA_HOME=/src/android/prebuilts/jdk/jdk21/linux-x86
export GOROOT=/src/android/prebuilts/go/linux-x86
export GOCACHE=/out/go-cache
export GOMODCACHE=/out/go-mod-cache
export GOTOOLCHAIN=local
export GOPROXY=off
export GOSUMDB=off
export CGO_ENABLED=0
export GOMAXPROCS=1
cd /out
uname -m
ldd --version | head -n 1
"$JAVA_HOME/bin/java" --version
cat > Smoke.java <<'EOF'
public class Smoke {
    public static void main(String[] args) {
        System.out.println("android16-java21-ok:" + System.getProperty("os.arch"));
    }
}
EOF
"$JAVA_HOME/bin/javac" Smoke.java
"$JAVA_HOME/bin/java" -Xmx256m -cp /out Smoke
"$GOROOT/bin/go" version
cat > smoke.go <<'EOF'
package main
import ("fmt"; "runtime")
func main() { fmt.Println("android16-go-ok:" + runtime.GOARCH) }
EOF
"$GOROOT/bin/go" build -o smoke-go smoke.go
./smoke-go
'''
        if not args.without_clang:
            script += r'''
CLANG=/src/android/prebuilts/clang/host/linux-x86/clang-r563880c/bin/clang
"$CLANG" --version
cat > smoke.c <<'EOF'
int main(void) { return 0; }
EOF
"$CLANG" smoke.c -o smoke-clang
./smoke-clang
"$CLANG" --target=aarch64-linux-gnu -ffreestanding -c smoke.c -o smoke-aarch64.o
"$CLANG" --target=armv7a-linux-gnueabi -ffreestanding -c smoke.c -o smoke-armv7.o
readelf -h smoke-clang smoke-aarch64.o smoke-armv7.o
printf '%s\n' android16-clang21-ok
'''
        receipt["checks"]["compilers"] = guest(
            "sudo", "nerdctl", "run", "--rm", "--platform", "linux/amd64",
            "--network", "none", "--read-only", "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges", "--user", "501:1000",
            "--cpus", "1", "--memory", "2g", "--pids-limit", "256",
            "--tmpfs", "/tmp:rw,exec,size=256m",
            "-v", "/mnt/android16-source/android:/src/android:ro",
            "-v", "/work/android16-host/smoke:/out:rw",
            "-v", "/work/android16-host/smoke/home:/home/user/:rw",
            IMAGE, "sh", "-c", script, timeout=300)
        receipt["result"] = "passed"
        receipt["remaining"] = [
            "Complete source checkout and product graph evaluation",
            "Real Soong platform bootstrap and module build",
            "Native x86_64 Linux required by official build host guidance; this host uses translation",
            "Available RAM and disk are below the standard full Android build host guidance",
        ]
        if args.without_clang:
            receipt["remaining"].insert(0, "Pinned Clang checkout and smoke not yet completed")
    except Exception as error:
        receipt["result"] = "failed"
        receipt["error"] = str(error)
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")
    print(json.dumps({"result": receipt["result"], "receipt": str(args.output),
                      "error": receipt.get("error")}, indent=2))
    return 0 if receipt["result"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
