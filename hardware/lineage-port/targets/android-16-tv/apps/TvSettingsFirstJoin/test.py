"""Exercise the actual modified Java fragment with a deterministic host clock and mock services."""
from pathlib import Path
import tempfile
import subprocess
import fixtures

HERE = Path(__file__).resolve().parent
with tempfile.TemporaryDirectory(dir=HERE) as tmp:
    build = Path(tmp)
    fixtures.write(build)
    subprocess.run(['javac', '--release', '11', '-d', build, *sorted(build.rglob('*.java')),
                    HERE/'ConnectState.java', HERE/'WifiJoinTest.java'], check=True)
    subprocess.run(['java', '-cp', build, fixtures.P+'.WifiJoinTest'], check=True)
