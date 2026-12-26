import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest


SCRIPT = Path(__file__).with_name("voice_boot.sh")

# Models the Android 16 behaviour that the boot script relies on and logs every call.
ANDROID_MODEL = """#!/bin/sh
cd "$BOOT_TEST" || exit 1
name=${0##*/}
echo "$name $*" >> calls
case "$name $*" in
    "settings get "*)
        for key do :; done
        if [ -f "pref-$key" ]; then cat "pref-$key"; else echo null; fi ;;
    "settings put "*)
        [ ! -e settings-fail ] || exit 1
        prev=; for value do key=$prev; prev=$value; done
        echo "$value" > "pref-$key" ;;
    # Disallowing Bluetooth leaves a scheduled crash restart in place, and Android then stays
    # in BLE_TURNING_ON until the next reboot.
    "pm set-user-restriction --user 0 no_bluetooth 1")
        [ ! -e restart-pending ] || : > stuck
        : > disallowed ;;
    "pm set-user-restriction --user 0 no_bluetooth 0") rm -f disallowed ;;
    # Both toggles are refused while Bluetooth is disallowed; "disable" cancels a scheduled
    # restart, and "enable" stays refused for a moment after the restriction was lifted.
    "cmd package query-services --brief -a android.service.dreams.DreamService")
        [ ! -e clock ] || echo "    org.ct1105.homepanel.tv/.PanelClockDreamService" ;;
    "cmd bluetooth_manager disable")
        [ ! -e disallowed ] || exit 255
        rm -f restart-pending ;;
    "cmd bluetooth_manager wait-for-state:STATE_ON")
        [ ! -e radio-timeout ] || exit 1 ;;
    "cmd bluetooth_manager enable")
        [ ! -e disallowed ] || exit 255
        refusals=$(cat enable-refusals 2>/dev/null) || refusals=0
        [ "${refusals:-0}" -gt 0 ] || exit 0
        echo "$((refusals - 1))" > enable-refusals
        exit 255 ;;
    "pm enable com.android.tv.settings/.accessories.AddAccessoryActivity") echo enabled > pairing-screen ;;
    "pm disable"*" com.android.tv.settings/.accessories.AddAccessoryActivity") echo disabled > pairing-screen ;;
    "pm install "*) cat sys/block/sda/queue/read_ahead_kb >> read-ahead-at-install 2>/dev/null ;;
    # What the ART helper sees: properties, installed APKs, the top activity and ART Service.
    "getprop "*) cat "prop-$1" 2>/dev/null ;;
    "setprop "*) echo "$2" > "prop-$1" ;;
    "date +%s") cat now ;;
    "stat -c %s.%Y "*) cat apk-stat 2>/dev/null || echo 4096.1700000000 ;;
    "dumpsys activity activities") cat top-activity 2>/dev/null ;;
    "pm path "*)
        [ ! -e "missing-$2" ] || exit 1
        echo "package:/data/app/$2-$(cat "install-$2" 2>/dev/null || echo 1)/base.apk" ;;
    "cmd package compile "*)
        for package do :; done
        echo "$package $(cat prop-dalvik.vm.background-dex2oat-cpu-set) $(cat prop-dalvik.vm.background-dex2oat-threads)" >> compile-limits
        if [ -e compile-fails ]; then echo Failure; else echo Success; fi ;;
    "cmd package bg-dexopt-job --cancel") : > cancelled; echo "Background dexopt job cancelled" ;;
    "cmd package bg-dexopt-job")
        # Only a cancel sent while this job runs ends it (the helper's start-up cancel comes earlier).
        rm -f cancelled
        echo "$(cat prop-dalvik.vm.background-dex2oat-cpu-set) $(cat prop-dalvik.vm.background-dex2oat-threads)" >> job-limits
        echo "Job running...  To cancel it, run 'pm bg-dexopt-job --cancel'. in a separate shell."
        if [ -e job-leaves-home ]; then
            # The user opens another app while the job runs; the job ends once it is cancelled.
            echo "  ResumedActivity: ActivityRecord{52 u0 com.example.tv/.Main t9}" > top-activity
            tries=0
            while [ ! -e cancelled ] && [ "$tries" -lt 200 ]; do /bin/sleep 0.05; tries=$((tries + 1)); done
            echo "Job cancelled. See logs for details"
        elif [ -e job-fails ]; then
            echo "Error: dexopt failed"
            exit 1
        else
            echo "Job finished. See logs for details"
        fi ;;
    # The helper waits 900 s, then 600 s between checks and 30 s between job polls. hold-N blocks
    # that wait; sleep-budget is the number of checks before the helper is stopped (its pid file
    # removed), one when unset.
    "sleep 900"|"sleep 600"|"sleep 30")
        while [ -e "hold-$1" ]; do /bin/sleep 0.05; done
        if [ "$1" = 600 ]; then
            left=$(($(cat sleep-budget 2>/dev/null || echo 1) - 1))
            echo "$left" > sleep-budget
            [ "$left" -gt 0 ] || rm -f data/.artopt.pid
        fi ;;
esac
exit 0
"""

ART_PACKAGES = ("org.ct1105.homepanel.tv", "org.ct1105.homebrowser.tv", "org.ct1105.input.tv")
HOME_ON_TOP = ("    topResumedActivity=ActivityRecord{51 u0 org.ct1105.homepanel.tv/.HomeActivity t3}\n"
               "  ResumedActivity: ActivityRecord{51 u0 org.ct1105.homepanel.tv/.HomeActivity t3}\n")
# Another app is the top resumed activity while HomePanel's task still lists its resumed record.
APP_ON_TOP = ("    topResumedActivity=ActivityRecord{51 u0 org.ct1105.homepanel.tv/.HomeActivity t3}\n"
              "    topResumedActivity=ActivityRecord{52 u0 com.example.tv/.Main t9}\n"
              "  ResumedActivity: ActivityRecord{52 u0 com.example.tv/.Main t9}\n")


def boot_sandbox(root):
    """Stage voice_boot.sh below root with ANDROID_MODEL for every Android command."""
    commands = root / "bin"
    commands.mkdir()
    stub = commands / "android-command"
    stub.write_text(ANDROID_MODEL)
    stub.chmod(0o755)
    for command in ("am", "appops", "cmd", "date", "device_config", "dumpsys", "getprop", "ime",
                    "log", "pm", "renice", "setprop", "settings", "sleep", "stat", "svc", "wm"):
        (commands / command).symlink_to(stub.name)
    data = root / "data"
    (data / "media_apps").mkdir(parents=True)
    (data / "media_apps/SmartTube.apk").write_bytes(b"staged APK")
    script = SCRIPT.read_text().replace("PATH=/system/bin:/system/xbin:/vendor/bin",
                                        f'PATH="{commands}:/usr/bin:/bin"')
    script = script.replace("/data/local/tmp", str(data)).replace("/dev/kmsg", str(root / "kmsg"))
    script = script.replace("/system/product/app/", f"{root}/product/")
    script = script.replace("/data/system/", f"{root}/system/")
    # Before the /sys/ mapping, which would also rewrite these.
    script = script.replace("/proc/sys/kernel/printk", str(root / "printk"))
    script = script.replace("/proc/sys/kernel/random/boot_id", str(root / "boot_id"))
    script = script.replace("/sys/", f"{root}/sys/").replace("/dev/i2c-2", str(root / "no-i2c"))
    # /dev/kmsg keeps every record; a regular file needs append mode to do the same.
    script = script.replace('> "$kmsg"', '>> "$kmsg"')
    (root / "voice_boot.sh").write_text(script)


class VoiceBootTests(unittest.TestCase):
    def run_boot(self, root, *options):
        """Run the staged script once (one APK install per run) and return its calls."""
        for log in ("calls", "kmsg"):
            (root / log).write_text("")
        (root / "data/.smarttube_v1").unlink(missing_ok=True)
        subprocess.run(["/bin/sh", str(root / "voice_boot.sh"), *options], check=not options,
                       timeout=60, env={**os.environ, "BOOT_TEST": str(root)})
        return (root / "calls").read_text().splitlines()

    def wait_for(self, condition, what, timeout=30):
        deadline = time.monotonic() + timeout
        while not condition():
            if time.monotonic() > deadline:
                self.fail(f"Timed out waiting for {what}")
            time.sleep(0.05)

    @staticmethod
    def process_gone(pid):
        state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True,
                               text=True).stdout.strip()
        return not state or state.startswith("Z")

    @staticmethod
    def helper_pids(root):
        listing = subprocess.run(["ps", "-A", "-ww", "-o", "pid=", "-o", "args="], capture_output=True,
                                 text=True, check=True).stdout
        marker = f"{root / 'voice_boot.sh'} --artopt"
        return [int(line.split(None, 1)[0]) for line in listing.splitlines() if marker in line]

    def stop_helpers(self, root):
        """Release and stop every ART helper of the sandbox (its stub calls fail once root is gone)."""
        for hold in root.glob("hold-*"):
            hold.unlink()
        (root / "data/.artopt.pid").unlink(missing_ok=True)
        self.wait_for(lambda: not self.helper_pids(root), "the ART helpers to stop")

    def booted_sandbox(self, root):
        """boot_sandbox after sys.boot_completed=1, so a service start launches the ART helper."""
        boot_sandbox(root)
        (root / "sys/devices/system/cpu/cpu3").mkdir(parents=True)
        (root / "prop-sys.boot_completed").write_text("1\n")
        (root / "prop-ro.build.fingerprint").write_text("ct1105/build:1\n")
        (root / "boot_id").write_text("boot-a\n")
        (root / "now").write_text("1800000000\n")
        (root / "top-activity").write_text(HOME_ON_TOP)

    def start_service(self, root, checks=1):
        """One service start; returns its calls after its ART helper made `checks` checks and stopped."""
        (root / "sleep-budget").write_text(f"{checks}\n")
        rows = self.run_boot(root)
        self.assertFalse(any(row.startswith("ct1105_whisperd ") for row in rows))

        def started():
            return [row for row in (root / "calls").read_text().splitlines()
                    if row.startswith("renice -n 19 ")]
        self.wait_for(started, "the ART helper to start")
        pid = int(started()[0].split()[-1])
        self.wait_for(lambda: self.process_gone(pid), "the ART helper to stop")
        return (root / "calls").read_text().splitlines()

    def test_package_updates_retry_without_running_compilation_on_startup(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            commands = root / "bin"
            commands.mkdir()
            stub = commands / "android-command"
            stub.write_text("""#!/bin/sh
name=${0##*/}
echo "$name $*" >> "$BOOT_TEST/calls"
case "$name $1" in
    "pm install") [ ! -e "$BOOT_TEST/install-fails" ] ;;
    "pm path") [ ! -e "$BOOT_TEST/package-missing" ] ;;
    *) exit 0 ;;
esac
""")
            stub.chmod(0o755)
            for command in ("am", "appops", "cmd", "device_config", "ime", "pm",
                            "renice", "settings", "svc", "wm"):
                (commands / command).symlink_to(stub.name)
            data = root / "data"
            data.mkdir()
            model = data / "whisper/ggml-base-q5_1.bin"
            model.parent.mkdir()
            model.touch()
            daemon = data / "ct1105_whisperd"
            daemon.symlink_to(stub)
            apk = data / "HomePanelTV.apk"
            apk.write_bytes(b"staged APK v1")
            stamp = data / ".homepanel_tv_v1"
            script = SCRIPT.read_text().replace("PATH=/system/bin:/system/xbin:/vendor/bin",
                                                f'PATH="{commands}:/usr/bin:/bin"')
            script = script.replace("/data/local/tmp", str(data)).replace("/dev/kmsg", str(root / "kmsg"))
            product = root / "product-home.apk"
            script = script.replace("/system/product/app/HomePanelTV/HomePanelTV.apk", str(product))
            script = script.replace("/data/system/", f"{root}/system/")
            script = script.replace("/sys/", f"{root}/sys/").replace("/dev/i2c-2", str(root / "no-i2c"))
            boot = root / "voice_boot.sh"
            boot.write_text(script)
            calls = root / "calls"

            def run_boot():
                calls.write_text("")
                subprocess.run(["/bin/sh", str(boot)], check=True, env={**os.environ, "BOOT_TEST": directory})
                entries = calls.read_text().splitlines()
                self.assertFalse(any(row.startswith("ct1105_whisperd ") for row in entries))
                self.assertFalse(any(row.startswith(("cmd package compile", "pm bg-dexopt-job",
                                                    "pm list packages -3")) for row in entries))
                return sum(row.startswith("pm install ") for row in entries)

            failure = root / "install-fails"
            failure.touch()
            self.assertEqual(run_boot(), 1)
            self.assertFalse(stamp.exists())
            failure.unlink()
            self.assertEqual(run_boot(), 1)
            crc, size, _ = subprocess.check_output(["cksum", str(apk)], text=True).split(maxsplit=2)
            self.assertEqual(stamp.read_text().strip(), f"{crc}-{size}")
            self.assertEqual(run_boot(), 0)
            apk.write_bytes(b"staged APK v2")
            self.assertEqual(run_boot(), 1)
            (root / "package-missing").touch()
            self.assertEqual(run_boot(), 1)
            stamp.unlink()
            product.write_bytes(apk.read_bytes())
            self.assertEqual(run_boot(), 0, "Bundled launcher must not become a redundant /data/app install")
            self.assertFalse(stamp.exists())

    def test_remote_defaults_read_back_retry_and_preserve_other_assignments(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            stub = root / "android-command"
            stub.write_text("""#!/bin/sh
cd "$BOOT_TEST" || exit 1
echo "${0##*/} $*" >> calls
case "${0##*/} $1 $2" in
    "cmd overlay lookup") [ "$5" = android ] && cat policy-mask ;;
    "cmd role get-role-holders") cat holder ;;
    "cmd role add-role-holder") echo "$6" > holder ;;
    "settings get "*)
        for key do :; done
        if [ -f "pref-$key" ]; then cat "pref-$key"; else echo null; fi ;;
    "settings put "*)
        [ ! -f fail-setting ] || exit 1
        prev=; for value do key=$prev; prev=$value; done
        echo "$value" > "pref-$key" ;;
    *) exit 1 ;;
esac
""")
            stub.chmod(0o755)
            for name in ("cmd", "settings"):
                (root / name).symlink_to(stub.name)
            script = SCRIPT.read_text().replace("PATH=/system/bin:/system/xbin:/vendor/bin",
                                                f'PATH="{root}:/usr/bin:/bin"')
            stamp = root / "ct1105-remote-defaults-v1"
            script = script.replace("/data/system/ct1105-remote-defaults-v1", str(stamp))
            script = script.replace("/dev/kmsg", str(root / "kmsg"))
            boot = root / "voice_boot.sh"
            boot.write_text(script)
            env = {**os.environ, "BOOT_TEST": directory}
            def apply(option="--configure-remote"):
                return subprocess.run(["/bin/sh", str(boot), option], env=env).returncode

            policy = root / "policy-mask"
            policy.write_text("64\n")
            (root / "holder").write_text("org.example.assistant\n")
            (root / "fail-setting").touch()
            self.assertNotEqual(apply(), 0)
            self.assertFalse(stamp.exists())
            (root / "fail-setting").unlink()
            self.assertNotEqual(apply(), 0)
            self.assertTrue(stamp.is_file())
            self.assertIn("policy mask is 64", (root / "kmsg").read_text())
            policy.write_text("0x5f\n")  # additional app-switch wake bit remains valid
            self.assertEqual(apply(), 0)
            self.assertEqual((root / "pref-power_button_short_press").read_text().strip(), "3")
            for key in ("home", "back", "menu", "assist", "volume"):
                self.assertEqual((root / f"pref-{key}_wake_screen").read_text().strip(), "1")
            (root / "calls").write_text("")
            self.assertEqual(apply(), 0)
            self.assertEqual(len((root / "calls").read_text().splitlines()), 1)
            (root / "pref-home_wake_screen").write_text("0\n")
            policy.write_text("64\n")
            self.assertNotEqual(apply("-r"), 0)
            policy.write_text("unknown\n")
            self.assertNotEqual(apply("-r"), 0)
            policy.write_text("79\n")
            self.assertEqual(apply("-r"), 0)
            self.assertEqual((root / "pref-home_wake_screen").read_text().strip(), "0")
            stamp.unlink()
            self.assertEqual(apply(), 0)

    def test_panel_clock_uses_idle_timeout_and_allows_network_in_standby(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            boot_sandbox(root)
            fallback = "svc power stayon true"
            (root / "pref-screensaver_enabled").write_text("1")
            (root / "pref-stay_on_while_plugged_in").write_text("15")
            self.assertIn(fallback, self.run_boot(root))
            (root / "clock").touch()
            rows = self.run_boot(root)
            self.assertNotIn(fallback, rows)
            self.assertEqual((root / "pref-low_power_standby_enabled").read_text().strip(), "0")
            self.assertEqual((root / "pref-screensaver_components").read_text().strip(),
                             "org.ct1105.homepanel.tv/org.ct1105.homepanel.tv.PanelClockDreamService")
            self.assertIn("settings put secure screensaver_activate_on_sleep 1", rows)
            self.assertIn("settings put global stay_on_while_plugged_in 0", rows)
            self.assertFalse(any("screen_off_timeout" in row for row in rows))
            (root / "pref-stay_on_while_plugged_in").write_text("3")
            self.assertNotIn(fallback, self.run_boot(root))
            self.assertEqual((root / "pref-stay_on_while_plugged_in").read_text(), "3")
            (root / "pref-screensaver_enabled").write_text("0")
            self.assertIn(fallback, self.run_boot(root))
            (root / "pref-screensaver_enabled").write_text("1")
            (root / "pref-screensaver_components").write_text("other/.Service")
            self.assertIn(fallback, self.run_boot(root))
            self.assertEqual((root / "pref-screensaver_components").read_text(), "other/.Service")

    def test_setup_complete_flags_are_the_first_action_of_the_service_run_only(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            boot_sandbox(root)
            flags = ("global device_provisioned", "--user 0 secure user_setup_complete",
                     "--user 0 secure tv_user_setup_complete")

            def flag_writes(rows):
                return [row for row in rows if row.startswith("settings put ")
                        and row.split()[-2].endswith(("device_provisioned", "setup_complete"))]

            def stored():
                prefs = [root / f"pref-{flag.split()[-1]}" for flag in flags]
                return [pref.read_text().strip() if pref.exists() else None for pref in prefs]

            # Init's kt-wake service (-r) and the remote helper leave setup alone.
            for option in ("-r", "--configure-remote"):
                self.assertEqual(flag_writes(self.run_boot(root, option)), [], option)
            self.assertEqual(stored(), [None] * 3)

            # A failing settings provider costs a warning, not the boot.
            (root / "settings-fail").touch()
            rows = self.run_boot(root)
            self.assertEqual(flag_writes(rows), ["settings put global device_provisioned 1"])
            self.assertFalse(any(row.startswith("ct1105_whisperd ") for row in rows))
            self.assertIn("Setup-complete flags not applied", (root / "kmsg").read_text())
            (root / "settings-fail").unlink()

            # The wizard's three flags in its order, before any package work, without a broadcast.
            rows = self.run_boot(root)
            writes = flag_writes(rows)
            self.assertEqual(writes, [f"settings put {flag} 1" for flag in flags])
            self.assertEqual(stored(), ["1"] * 3)
            package_work = next(index for index, row in enumerate(rows)
                                if row.startswith(("cmd package ", "pm ")))
            self.assertLess(rows.index(writes[-1]), package_work)
            self.assertFalse(any("broadcast" in row or "POST_SETUP" in row for row in rows))
            script = SCRIPT.read_text()
            self.assertLess(script.index("\nmark_setup_complete ||"), script.index("/sys/power/wake_lock 2>"))
            self.assertNotIn("Setup-complete flags not applied", (root / "kmsg").read_text())

            # Checked on every run without a stamp: nothing is written while the flags hold, and
            # a flag lost before it reached the disk is set again.
            rows = self.run_boot(root)
            self.assertEqual(flag_writes(rows), [])
            self.assertEqual(rows[:3], [f"settings get {flag}" for flag in flags])
            (root / "pref-tv_user_setup_complete").write_text("0\n")
            self.assertEqual(flag_writes(self.run_boot(root)), [f"settings put {flags[2]} 1"])
            self.assertEqual(stored(), ["1"] * 3)

    def test_bluetooth_follows_the_controller_and_keeps_the_pairing_screen(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            boot_sandbox(root)
            controllers = root / "sys/class/bluetooth"
            controllers.mkdir(parents=True)
            disallowed, restart = root / "disallowed", root / "restart-pending"
            pairing = "pm enable com.android.tv.settings/.accessories.AddAccessoryActivity"
            enable, disable = "cmd bluetooth_manager enable", "cmd bluetooth_manager disable"
            wait_off = "cmd bluetooth_manager wait-for-state:STATE_OFF"
            allow = "pm set-user-restriction --user 0 no_bluetooth 0"
            forbid = "pm set-user-restriction --user 0 no_bluetooth 1"
            bt_off, bt_on = "settings put global bluetooth_on 0", "settings put global bluetooth_on 1"

            def boot(refusals=0):
                (root / "enable-refusals").write_text(f"{refusals}\n")
                rows = self.run_boot(root)
                self.assertFalse(any(row.startswith("ct1105_whisperd ") for row in rows))
                self.assertIn(pairing, rows)
                self.assertEqual((root / "pairing-screen").read_text().strip(), "enabled")
                self.assertFalse([row for row in rows if row.startswith("pm disable")
                                  and "com.android.tv.settings" in row],
                                 "TV Settings components must stay enabled")
                # b041b92: system_server needs the Bluetooth package enabled on every boot.
                self.assertIn("pm enable com.android.bluetooth", rows)
                self.assertFalse([row for row in rows if row.startswith("pm disable")
                                  and "com.android.bluetooth" in row.split()])
                self.assertFalse((root / "stuck").exists(),
                                 "Bluetooth was disallowed while a crash restart was pending")
                return rows, next(index for index, row in enumerate(rows) if row.startswith("pm install "))

            # Upgrade without a controller: Android waits between crash restarts and the old
            # script left the pairing screen disabled. Bluetooth is stopped and then disallowed,
            # without sleeping, before the APK installs and before the pairing screen returns.
            (root / "pairing-screen").write_text("disabled\n")
            restart.touch()
            rows, install = boot()
            self.assertTrue(disallowed.exists())
            self.assertFalse(restart.exists())
            self.assertEqual((root / "pref-bluetooth_on").read_text().strip(), "0")
            order = [rows.index(row) for row in (bt_off, disable, wait_off, forbid)]
            self.assertEqual(order, sorted(order))
            self.assertLess(order[-1], install)
            self.assertLess(order[-1], rows.index(pairing))
            self.assertFalse(any(row.startswith("sleep ") for row in rows[:install]))
            for row in (enable, allow, bt_on):
                self.assertNotIn(row, rows)
            self.assertFalse(any(row.startswith("setprop bluetooth.profile.") for row in rows))
            # Next boot without a controller: Android refuses "disable"; nothing enables Bluetooth.
            rows, _ = boot()
            self.assertNotIn(enable, rows)
            self.assertTrue(disallowed.exists())

            # bt_hci takes the first controller under any hci index. The restriction is lifted
            # after the APK installs, and enable is retried until Android has noticed.
            (controllers / "hci1").mkdir()
            rows, install = boot(refusals=2)
            self.assertFalse(disallowed.exists())
            self.assertEqual((root / "pref-bluetooth_on").read_text().strip(), "1")
            self.assertLess(rows.index(allow), rows.index(enable))
            for profile in ("gatt", "hid.host", "bas.client", "a2dp.source", "avrcp.target"):
                self.assertLess(rows.index(f"setprop bluetooth.profile.{profile}.enabled true"),
                                rows.index(allow))
            self.assertEqual(rows.count(enable), 3)
            self.assertFalse(any(row.startswith("cmd bluetooth_manager ") for row in rows[:install]))
            for row in (disable, wait_off, forbid, bt_off):
                self.assertNotIn(row, rows)
            self.assertEqual(boot()[0].count(enable), 1)
            # Enable stays refused: the retries are bounded and the voice daemon still starts.
            rows, _ = boot(refusals=99)
            self.assertEqual(rows.count(enable), 5)
            self.assertEqual(rows.count("sleep 1"), 4)
            self.assertIn("Bluetooth enable refused", (root / "kmsg").read_text())

            # Controller removed before the next boot: disallowed again.
            (controllers / "hci1").rmdir()
            rows, _ = boot()
            self.assertNotIn(enable, rows)
            self.assertTrue(disallowed.exists())

    def test_bluetooth_late_start_checks_hci_and_waits_for_on(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            boot_sandbox(root)
            controllers = root / "sys/class/bluetooth"
            controllers.mkdir(parents=True)
            (controllers / "hci0:12").mkdir()
            (root / "disallowed").touch()
            def start():
                return subprocess.run(["/bin/sh", str(root / "voice_boot.sh"), "--enable-bluetooth"],
                                      capture_output=True, timeout=10, text=True,
                                      env={**os.environ, "BOOT_TEST": str(root)})

            self.assertEqual(start().returncode, 2)
            self.assertFalse((root / "calls").exists())
            self.assertTrue((root / "disallowed").exists())
            (controllers / "hci0").mkdir()
            (root / "prop-bluetooth.profile.a2dp.sink.enabled").write_text("true\n")
            (root / "prop-bluetooth.profile.bas.client.enabled").write_text("false\n")
            (root / "radio-timeout").touch()
            self.assertEqual(start().returncode, 1)
            (root / "radio-timeout").unlink()
            self.assertEqual(start().returncode, 0)
            calls = (root / "calls").read_text().splitlines()
            self.assertEqual(calls[-1], "cmd bluetooth_manager wait-for-state:STATE_ON")
            self.assertEqual(calls.count("setprop bluetooth.profile.avrcp.controller.enabled true"), 1)
            for key in ("a2dp.source", "avrcp.target", "bas.client"):
                self.assertNotIn(f"setprop bluetooth.profile.{key}.enabled true", calls)
            self.assertFalse(any(row.startswith("pm install") for row in calls))

    def test_usb_read_ahead_is_raised_before_the_apk_installs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            boot_sandbox(root)
            nodes = [root / f"sys/block/{disk}/queue/read_ahead_kb" for disk in ("sda", "sdb")]
            for node in nodes:
                node.parent.mkdir(parents=True)
                node.write_text("128\n")
            self.run_boot(root)
            self.assertEqual((root / "read-ahead-at-install").read_text().split()[:1], ["256"])
            self.assertEqual([node.read_text() for node in nodes], ["256\n"] * 2)

    def test_console_loglevel_drops_after_boot_unless_uart_debug(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            boot_sandbox(root)
            printk = root / "printk"
            printk.write_text("5 4 1 7\n")
            self.run_boot(root)
            self.assertEqual(printk.read_text(), "3 4 1 7\n")
            printk.write_text("7 4 1 7\n")
            (root / "prop-persist.ct1105.uart_debug").write_text("1\n")
            self.run_boot(root)
            self.assertEqual(printk.read_text(), "7 4 1 7\n")

    def test_identical_ime_is_not_reinstalled_and_the_cached_process_cap_is_removed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            boot_sandbox(root)
            staged = root / "data/RemoteHangulIME.apk"
            bundled = root / "product/RemoteHangulIME/RemoteHangulIME.apk"
            bundled.parent.mkdir(parents=True)
            staged.write_bytes(b"IME v1")
            bundled.write_bytes(b"IME v1")

            def ime_installs(rows):
                return [row for row in rows if row.startswith("pm install ")
                        and row.endswith("/RemoteHangulIME.apk")]

            rows = self.run_boot(root)
            self.assertEqual(ime_installs(rows), [])
            self.assertFalse((root / "data/.remotehangul_ime_v1").exists())
            # Max cached processes is tuned to 4 for 2 GiB DDR4 & CMA GraphicBuffer hygiene.
            self.assertIn("device_config put activity_manager max_cached_processes 4", rows)
            bundled.write_bytes(b"IME v0")
            self.assertEqual(len(ime_installs(self.run_boot(root))), 1)

    def test_artopt_removed_and_zero_resident_shell_widevine_handoff(self):
        txt = SCRIPT.read_text()
        self.assertNotIn("bg-dexopt-job", txt)
        self.assertNotIn("--artopt", txt)
        self.assertNotIn("sleep 86400", txt)
        self.assertIn('"$patches/ct1105_bootd" --steady', txt)
        self.assertIn('exec "$wv_apex_bin" </dev/null >/dev/null 2>&1', txt)
        self.assertIn("setprop ctl.stop ct1105-voice", txt)


if __name__ == "__main__":
    unittest.main()
