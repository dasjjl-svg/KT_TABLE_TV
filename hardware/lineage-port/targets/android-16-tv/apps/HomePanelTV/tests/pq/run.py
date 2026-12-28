"""Exercise PqTuner on a host JDK with deterministic Android substitutes."""
import os, subprocess, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODERN = HERE.parents[1] / "modern-src/org/ct1105/homepanel/tv"
JDK = Path(os.environ.get("JAVA_HOME", "/opt/homebrew/opt/openjdk")) / "bin"

def tool(name):
    return JDK / name if (JDK / name).is_file() else name

if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pq-test-") as out:
        subprocess.run([tool("javac"), "--release", "8", "-Xlint:-options", "-encoding", "UTF-8",
                        "-d", out, MODERN / "PqClient.java", MODERN / "PqTuner.java",
                        *sorted(HERE.rglob("*.java"))], check=True)
        subprocess.run([tool("java"), "-ea", "-cp", out, "org.ct1105.homepanel.tv.PqTunerTest"],
                       check=True)
