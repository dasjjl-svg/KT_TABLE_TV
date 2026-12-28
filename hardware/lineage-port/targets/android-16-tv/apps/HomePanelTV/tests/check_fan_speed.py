"""Run the HomeActivity fan stepper on a host JDK 11+ with a recording control sink."""

from pathlib import Path
import subprocess
import tempfile

source = (Path(__file__).resolve().parents[1] /
          "src/org/ct1105/homepanel/tv/HomeActivity.java").read_text(encoding="utf-8")


def section(start, end):
    pos = source.index(start)
    return source[pos:source.index(end, pos)]


test = """
import java.util.*;
class FanCheck {
    static class Button {
        String text;
        void setTextColor(int value) {}
    }
    static class PanelApiClient {
        static class FanSnapshot {
            String state = "off";
            Integer percentage;
            boolean available = true;
            Boolean oscillating;
        }
        static class PanelSnapshot {
            boolean connected = true;
            FanSnapshot fan = new FanSnapshot();
        }
    }
    Button fanPowerBtn = new Button(), fanOscBtn = new Button(), fanSpeedStepperBtn = new Button();
    FanSpeedStepper fanSpeed = new FanSpeedStepper();
    PanelApiClient.PanelSnapshot latestSnapshot = new PanelApiClient.PanelSnapshot();
    String optimisticFanState;
    Integer optimisticFanPct;
    Boolean optimisticFanOscillating;
    boolean hasOptimisticFan() { return optimisticFanState != null; }
    int WHITE;
    int focusText(int color) { return color; }
    void setIfChanged(Button btn, String text) { btn.text = text; }
    List<String> sent = new ArrayList<>();
    void controlFan(String action, boolean coalesce) {
        assert coalesce;
        sent.add(action);
    }
""" + section("private interface StepperHandler", "private Button inlineControlButton") + section(
    "private boolean fanOn(", "private void toggleFanPower(") + """
    void run() {
        Button b = fanSpeedStepperBtn;
        assert fanSpeed.idleLabel().equals("풍속 ▲▼");
        fanSpeed.onStart(b);
        fanSpeed.onStep(-1, b);
        assert fanSpeed.activeLabel().equals("▲▼ 꺼짐");
        fanSpeed.onConfirm(b);
        assert sent.isEmpty();
        for (int level = 1; level <= 4; level++) {
            fanSpeed.onStart(b);
            fanSpeed.onStep(1, b);
            if (level == 4) fanSpeed.onStep(1, b);
            assert fanSpeed.activeLabel().equals("▲▼ " + level + "단");
            assert sent.isEmpty();
            fanSpeed.onConfirm(b);
            assert sent.equals(Collections.singletonList("speed:" + level * 25));
            sent.clear();
            optimisticFanState = "on";
            optimisticFanPct = level * 25;
            assert fanSpeed.idleLabel().equals(level + "단 ▲▼");
        }
        fanSpeed.onStart(b);
        fanSpeed.onStep(-1, b);
        b.text = fanSpeed.activeLabel();
        optimisticFanState = null;
        latestSnapshot.fan.state = "on";
        latestSnapshot.fan.percentage = 50;
        bindFan(latestSnapshot);
        assert b.text.equals("▲▼ 3단");
        fanSpeed.onCancel(b);
        bindFan(latestSnapshot);
        assert b.text.equals("2단 ▲▼");
        fanSpeed.onStart(b);
        fanSpeed.onStep(-1, b);
        fanSpeed.onStep(-1, b);
        assert fanSpeed.activeLabel().equals("▲▼ 1단");
        fanSpeed.onStep(1, b);
        fanSpeed.onConfirm(b);
        assert sent.isEmpty();
        fanSpeed.onStart(b);
        fanSpeed.onStep(-1, b);
        fanSpeed.onConfirm(b);
        assert sent.equals(Collections.singletonList("speed:25"));
        assert !fanSpeed.adjusting();
        System.out.println("Fan speed checks passed");
    }
    public static void main(String[] args) { new FanCheck().run(); }
}
"""

with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp) / "FanCheck.java"
    path.write_text(test, encoding="utf-8")
    jdk = Path("/opt/homebrew/opt/openjdk/bin/java")
    subprocess.run([jdk if jdk.is_file() else "java", "-ea", path], check=True)
