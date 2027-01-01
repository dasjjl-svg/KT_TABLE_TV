"""Verify the CT1105 TV's fixed privacy dot and original settings position.
Usage: python3 -B tests/check_mic_corner.py TvSystemUI.apk Ct1105MicCorner.apk
"""
import math
from pathlib import Path
import re
import subprocess
import sys

APP = Path(__file__).resolve().parents[1]
AAPT = APP.parents[5] / "hardware/tooling/android/build36/aapt2"
HOME = (APP / "src/org/ct1105/homepanel/tv/HomeActivity.java").read_text()
HEADER = HOME[HOME.index("private void buildHomeRoot()"):HOME.index("header.addView(settings, gearParams)")]


def sizes(apk):
    resources = subprocess.check_output([AAPT, "dump", "resources", apk], text=True)
    return {key: float(dp) for key, dp in re.findall(
        r"resource \w+ dimen/privacy_(chip\w+)\s+\(\) ([0-9.]+)dp", resources)}


def check(dim):
    # ongoing_privacy_chip.xml measures the row with minWidth=dot_bg_width.
    # PrivacyChipDrawable lerps from the row's bounds to the centred dot.
    outer, header = [int(re.search(v + r"\.setPadding\(dp\(\d+\), [^,]+, dp\((\d+)\)", HEADER)[1])
                     for v in ("outer", "header")]
    assert (outer, header) == (16, 4)
    assert "gearParams.setMarginEnd" not in HEADER
    assert "gearParams.setMarginStart(dp(6))" in HEADER
    width = int(re.search(r"gearParams = new LinearLayout.LayoutParams\(dp\((\d+)\)", HEADER)[1])
    button = HOME[HOME.index("private ImageView headerButton("):HOME.index("private View settingsButton()")]
    zoom = float(re.search(r"styleButton\(button, KEY, 17, ([.\d]+)f\)", button)[1])
    assert "ImageView gear = headerButton(" in HOME
    assert 'headerButton("앱 목록", grid, 8)' in HOME
    assert "grid.setTintList(focusText(WHITE))" in HOME
    assert "new SettingsGear(focusText(WHITE)), 7)" in HOME
    assert width == 34
    assert dim["chip_icon_size"] == 0 and dim["chip_dot_size"] == 8
    for density in (1, 1.25, 1.5, 1.75, 2, 2.625, 3, 4):
        def px(d): return math.floor(d * density + .5)
        def size(key): return px(dim[key])
        top = size("chips_bar_padding")
        end = top + size("chip_margin")
        dot = size("chip_dot_size")
        assert dot == size("chip_dot_bg_width") == size("chip_dot_bg_height") == size("chip_height")
        assert size("chip_radius") == size("chip_dot_radius") == size("chip_dot_bg_radius")
        assert 0 < size("chip_collapsed_icon_size") <= dot
        for active in (0, 1, 2):
            content = 2 * size("chip_padding_horizontal") + active * (
                size("chip_icon_size") + 2 * size("chip_icon_margin_in_between"))
            assert max(content, size("chip_dot_bg_width")) == dot
        clearance = px(outer) + px(header) - (end + dot) - math.ceil((zoom - 1) * px(width) / 2)
        assert clearance > 0, (density, clearance)
        print(f"{density:g}x  dot={dot}px  top={top}px  end={end}px  focused gap>={clearance}px")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    check({**sizes(sys.argv[1]), **sizes(sys.argv[2])})
