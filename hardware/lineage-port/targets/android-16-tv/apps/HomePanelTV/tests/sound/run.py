"""Exercise the real SoundTuner on a host JDK with deterministic Android substitutes."""

import os
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ENGINE = HERE.parents[1] / "modern-src/org/ct1105/homepanel/tv/SoundTuner.java"
JDK = Path(os.environ.get("JAVA_HOME", "/opt/homebrew/opt/openjdk")) / "bin"


def tool(name):
    return JDK / name if (JDK / name).is_file() else name


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="sound-test-") as out:
        subprocess.run([tool("javac"), "--release", "8", "-Xlint:-options", "-encoding", "UTF-8",
                        "-d", out, ENGINE, *sorted(HERE.rglob("*.java"))], check=True)
        subprocess.run([tool("java"), "-ea", "-cp", out, "org.ct1105.homepanel.tv.SoundTunerTest"],
                       check=True)
