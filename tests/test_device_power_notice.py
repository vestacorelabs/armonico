"""14.12.2026: under-voltage on a battery is said on the screen while it happens (follow_power), from the kernel's
rpi_volt sensor, which any user can read. Once in POWER_AGAIN seconds at most, and nothing where there is no sensor."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
try:
    from test_device_ui import load_screen, make_app, pygame
except Exception:
    pygame = None


@unittest.skipIf(pygame is None, "pygame is not installed")
class PowerNotice(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        (root / "hwmon0").mkdir()
        (root / "hwmon0" / "name").write_text("cpu_thermal\n")
        (root / "hwmon1").mkdir()
        (root / "hwmon1" / "name").write_text("rpi_volt\n")
        self.alarm = root / "hwmon1" / "in0_lcrit_alarm"
        self.alarm.write_text("0\n")
        mod = load_screen()
        self.app = make_app(mod, (800, 480), "he")
        self.app.POWER_GLOB = str(root / "hwmon*")
        self.app.toast = mock.Mock()
        self.clock = [1000.0]
        self.mono = mock.patch("time.monotonic", lambda: self.clock[0])
        self.mono.start()

    def tearDown(self):
        self.mono.stop()
        self.tmp.cleanup()

    def look(self, after):
        self.clock[0] += after
        self.app.follow_power()

    def test_said_when_low_and_not_again_soon(self):
        self.look(0)
        self.app.toast.assert_not_called()
        self.alarm.write_text("1\n")
        self.look(6)
        self.assertEqual(self.app.toast.call_count, 1)
        self.assertEqual(self.app.toast.call_args[0][0], self.app.tr("pwr.low"))
        self.look(30)
        self.assertEqual(self.app.toast.call_count, 1, "not again within POWER_AGAIN")
        self.look(self.app.POWER_AGAIN)
        self.assertEqual(self.app.toast.call_count, 2)

    def test_no_sensor_no_notice(self):
        self.app.POWER_GLOB = str(Path(self.tmp.name) / "none*")
        self.app._power_file = ""
        self.look(10)
        self.assertIsNone(self.app.power_low())
        self.app.toast.assert_not_called()


@unittest.skipIf(pygame is None, "pygame is not installed")
class PowerChip(unittest.TestCase):
    """20.12.2026: the supply beside the CPU's temperature in the header, no card: volts where the Pi measures them
    (a Pi 5), else a warning only while it is or was low."""
    def setUp(self):
        self.app = make_app(load_screen(), (800, 480), "he")
        self.app._pwr_at = 10 ** 12                     # no reading started by the test

    def test_volts_where_measured(self):
        self.app._pwr_st = (5.08, False, False)
        self.assertEqual(self.app.power_chip(), "5.08V")
        self.app._pwr_st = (4.61, True, True)
        self.assertEqual(self.app.power_chip(), "4.61V ⚡")

    def test_a_pi_4_says_only_a_low_supply(self):
        self.app._pwr_st = (None, False, False)
        self.assertEqual(self.app.power_chip(), "")
        self.app._pwr_st = (None, False, True)
        self.assertEqual(self.app.power_chip(), self.app.tr("pwr.lowSince"))
        self.app._pwr_st = (None, True, True)
        self.assertEqual(self.app.power_chip(), self.app.tr("pwr.lowNow"))

    def test_no_card_of_its_own(self):
        self.assertNotIn("חשמל", [c[0] for c in self.app.settings_cells()["sys"]])


if __name__ == "__main__":
    unittest.main()
