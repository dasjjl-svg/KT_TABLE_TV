# SPDX-License-Identifier: GPL-2.0-only
"""Compile the production sensor logic with local RAM and a dummy regulator."""
from pathlib import Path
import os
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
DRIVERS = HERE.parent / "drivers/soc/hisilicon"
FLAGS = ("CT1105_CPU_DVFS_DRY_RUN", "CT1105_CPU_PWM_DRY_RUN",
         "CT1105_CPU_DVFS_LINK_TEST", "CT1105_CPU_PMC_HW")


def test_sensor():
    with tempfile.TemporaryDirectory() as root:
        headers = Path(root) / "linux"
        (headers / "regulator").mkdir(parents=True)
        (headers / "regulator/consumer.h").write_text("struct regulator;\n")
        for name in ("io", "ktime", "mutex", "timekeeping", "delay", "types"):
            (headers / (name + ".h")).touch()
        out = Path(root) / "sensor_test"
        subprocess.run([os.getenv("CC", "cc"), "-std=gnu11", "-O1", "-Wall", "-Wextra",
                        "-Werror", "-Wno-unused-parameter", "-fsanitize=address,undefined",
                        "-fno-sanitize-recover=all", *["-D" + flag for flag in FLAGS],
                        "-I", root, "-I", DRIVERS, HERE / "sensor_test.c", "-o", out], check=True)
        subprocess.run([out], timeout=10, check=True)


if __name__ == "__main__":
    test_sensor()
