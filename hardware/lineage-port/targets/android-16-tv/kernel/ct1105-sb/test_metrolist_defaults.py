"""Exercise only the Metrolist preference helper, never the rest of the boot script."""
from pathlib import Path
import subprocess
import tempfile
import unittest


BOOT = Path(__file__).with_name("voice_boot.sh").read_text()
START = BOOT.index("configure_metrolist_updates() {")
HELPER = BOOT[START:BOOT.index("\n}", START) + 2]
STOP_FALSE = bytes.fromhex("0a1a0a1473746f704d757369634f6e5461736b436c65617212020800")
STOP_TRUE = STOP_FALSE[:-1] + b"\x01"
UPDATES_OFF = (bytes.fromhex("0a150a0f636865636b466f725570646174657312020800")
               + bytes.fromhex("0a180a126175746f496e7374616c6c5570646174657312020800"))
OTHER = b"\x0a\x0b\x0a\x05other\x12\x02\x08\x01"


class MetrolistDefaultsTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.pb = self.root / "files/datastore/settings.preferences_pb"

    def configure(self, running="no"):
        sandbox = """
set -eu
CT1105_METROLIST_DATA_DIR="$1"
running="$2"
pidof() {
    [ "$1" = com.metrolist.music ] || return 1
    [ "$running" = yes ] || { [ "$running" = during ] && [ -f "$CT1105_METROLIST_DATA_DIR/files/datastore/settings.preferences_pb.ct1105.$$" ]; }
}
stat() { return 1; }
chown() { :; }
restorecon() { :; }
"""
        subprocess.run(["/bin/sh", "-c", sandbox + HELPER + "\nconfigure_metrolist_updates\n",
                        "test", str(self.root), running], check=True, timeout=10)

    def seed(self, data):
        self.pb.parent.mkdir(parents=True, exist_ok=True)
        self.pb.write_bytes(data)

    def test_new_preferences_are_seeded_once(self):
        self.configure()
        first = self.pb.read_bytes()
        self.assertTrue(first.endswith(STOP_FALSE))
        self.assertEqual(first.count(STOP_FALSE), 1)
        inode = self.pb.stat().st_ino
        self.configure()
        self.assertEqual(self.pb.read_bytes(), first)
        self.assertEqual(self.pb.stat().st_ino, inode)

    def test_upgraded_install_only_appends_the_missing_key(self):
        original = OTHER + UPDATES_OFF
        self.seed(original)
        self.configure()
        self.assertEqual(self.pb.read_bytes(), original + STOP_FALSE)

    def test_preserves_both_user_choices_even_when_seeding_update_defaults(self):
        for choice in (STOP_TRUE, STOP_FALSE):
            for prior in (UPDATES_OFF, b""):
                with self.subTest(choice=choice[-1], updates_seeded=bool(prior)):
                    original = OTHER + choice + prior
                    self.seed(original)
                    self.configure()
                    result = self.pb.read_bytes()
                    self.assertTrue(result.startswith(original))
                    self.assertEqual(result.count(b"stopMusicOnTaskClear"), 1)
                    if prior:
                        self.assertEqual(result, original)

    def test_running_app_is_not_touched(self):
        self.configure(running="yes")
        self.assertFalse(self.pb.parent.exists())
        self.seed(OTHER)
        for running in ("yes", "during"):
            with self.subTest(running=running):
                self.configure(running=running)
                self.assertEqual(self.pb.read_bytes(), OTHER)
                self.assertEqual(list(self.pb.parent.iterdir()), [self.pb])


if __name__ == "__main__":
    unittest.main()
