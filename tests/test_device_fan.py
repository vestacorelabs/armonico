"""The Argon Fan HAT (device/fan.py): the temperature table, the setting, config.txt (I2C on and the power button read
by GPIO3's level on a Pi 3 or 4, the overlay on a Pi 5), the root action, the button by the pin's level, the checks,
and the screen's page."""
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "device"))


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


fan = load("armonico_fan_test", "device/fan.py")

STOCK = "dtparam=audio=on\n\n# Armonico Pi: the power button\ndtoverlay=gpio-shutdown,gpio_pin=3\n"


class Table(unittest.TestCase):
    def test_argons_own_steps(self):
        self.assertEqual([fan.auto_pct(t) for t in (40, 54.9, 55, 59, 60, 64, 65, 80)], [0, 0, 10, 10, 55, 55, 100, 100])

    def test_slows_only_three_degrees_under_the_step(self):
        self.assertEqual(fan.auto_pct(63, prev=100), 100)          # 65 - 3 = 62: still 100
        self.assertEqual(fan.auto_pct(62, prev=100), 55)
        self.assertEqual(fan.auto_pct(53, prev=10), 10)
        self.assertEqual(fan.auto_pct(51.9, prev=10), 0)

    def test_slows_only_after_holding(self):
        # 19.12.2026: auto flapped 0% / 10% every 20 to 45 s at 55°
        self.assertEqual(fan.hold(0, 10, since=100, now=150), 10)
        self.assertEqual(fan.hold(0, 10, since=100, now=100 + fan.MIN_HOLD), 0)
        self.assertEqual(fan.hold(55, 10, since=100, now=101), 55)       # faster: at once
        self.assertIsNone(fan.hold(None, 10, since=0, now=1))

    def test_fixed_goes_full_when_hot_and_auto_without_a_reading(self):
        self.assertEqual(fan.wanted("fixed", 25, 50), 25)
        self.assertEqual(fan.wanted("fixed", 25, 76), 100)
        self.assertEqual(fan.wanted("auto", 100, None), 100)
        self.assertIsNone(fan.wanted("none", 100, 70))

    def test_fixed_comes_down_from_full_only_a_little_under_hot(self):
        """18.12.2026: at 75° the fan went 100% and back to the speed chosen every 5 seconds."""
        self.assertEqual(fan.wanted("fixed", 25, 74.0, prev=100), 100)
        self.assertEqual(fan.wanted("fixed", 25, 71.5, prev=100), 25)
        self.assertEqual(fan.wanted("fixed", 25, 74.0, prev=25), 25)

    def test_custom_speeds(self):
        self.assertEqual([fan.clamp_pct(v) for v in (100, 25, 62, 10, 5, 104, "x", None)], [100, 25, 60, 10, None, None, None, None])


class Conf(unittest.TestCase):
    def test_round_trip_and_bad_files(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "fan.conf"
            self.assertEqual(fan.read_conf(p), ("none", 100))
            p.write_text(fan.conf_text("fixed", 75))
            self.assertEqual(fan.read_conf(p), ("fixed", 75))
            p.write_text("FAN_MODE='loud'\nFAN_PCT='7'\n")
            self.assertEqual(fan.read_conf(p), ("none", 100))


class Off(unittest.TestCase):
    def test_off_is_0_at_any_temperature_and_is_kept(self):
        for t in (None, 30, 70, 95):
            self.assertEqual(fan.wanted("off", 100, t, 50), 0)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "fan.conf"
            p.write_text(fan.conf_text("off", 100))
            self.assertEqual(fan.read_conf(p), ("off", 100))

    def test_the_first_write_is_at_once_after_the_power_comes_on(self):
        """The HAT starts at 50% by itself, and the service said 0 only a minute after the start."""
        wrote = []

        class Stop(Exception):
            pass

        def leave(_s):
            raise Stop
        with mock.patch.object(fan, "read_conf", return_value=("off", 100)), \
                mock.patch.object(fan, "read_temp", return_value=40.0), mock.patch.object(fan, "put_status"), \
                mock.patch.object(fan, "under_voltage", return_value=False), \
                mock.patch.object(fan, "write_speed", wrote.append), \
                mock.patch.object(fan.time, "monotonic", return_value=9.0), mock.patch.object(fan.time, "sleep", leave):
            self.assertRaises(Stop, fan.run)
        self.assertEqual(wrote, [0])


class BootConfig(unittest.TestCase):
    def test_a_pi_3_or_4_takes_the_overlay_out_and_turns_i2c_on(self):
        t = fan.boot_text(STOCK, True)
        self.assertNotIn("gpio-shutdown", t)
        self.assertIn("[all]\ndtparam=i2c_arm=on\n" + fan.END, t)
        self.assertTrue(t.startswith("dtparam=audio=on\n"))
        self.assertEqual(fan.boot_text(t, True), t)                 # the same again changes nothing

    def test_178s_block_is_renamed(self):
        old = STOCK.split("\n# Armonico Pi")[0] + "\n\n# >>> Armonico: Argon fan on I2C\n[all]\ndtparam=i2c_arm=on\n# <<< Armonico: Argon fan\n"
        t = fan.boot_text(old, True)
        self.assertNotIn("Armonico: Argon fan", t)
        self.assertEqual(t.count("dtparam=i2c_arm=on"), 1)

    def test_a_pi_5_keeps_the_overlay_with_i2c_off(self):
        t = fan.boot_text(fan.boot_text(STOCK, True), False)
        self.assertNotIn(fan.BEGIN, t)
        self.assertIn(fan.POWER_LINE, t)
        self.assertEqual(fan.boot_text(STOCK, False), STOCK)
        self.assertIn("#dtparam=i2c_arm=on", fan.boot_text("dtparam=i2c_arm=on\n", False))

    def test_a_line_of_its_own_is_kept(self):
        own = "dtoverlay=gpio-shutdown,gpio_pin=3,active_low=1\n"
        self.assertEqual(fan.boot_text(own, False), own)

    def test_the_board(self):
        with tempfile.TemporaryDirectory() as d:
            m = Path(d) / "model"
            for model, want in (("Raspberry Pi 4 Model B Rev 1.5", True), ("Raspberry Pi 3 Model B Rev 1.2", True),
                                ("Raspberry Pi 5 Model B Rev 1.0", False), ("", False)):
                m.write_text(model + "\0")
                self.assertEqual(fan.level_board(m), want, model)
            self.assertFalse(fan.level_board(Path(d) / "none"))

    def test_apply_says_whether_it_changed(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "config.txt"
            p.write_text(STOCK)
            self.assertTrue(fan.apply_boot(True, p))
            self.assertFalse(fan.apply_boot(True, p))
            self.assertTrue(fan.apply_boot(False, p))


class RootAction(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        base = Path(self.d.name)
        (base / "data").mkdir()
        self.cfg = base / "config.txt"
        self.cfg.write_text(STOCK)
        self.conf = base / "fan.conf"
        env = {"DATA_DIR": str(base / "data"), "ARMONICO_BOOT_CONFIG": str(self.cfg),
               "ARMONICO_FAN_CONF": str(self.conf), "ARMONICO_FAN_STATUS": str(base / "fan.json"),
               "ARMONICO_FAN_I2C": str(base / "no-i2c")}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        self.ra = load("ra_fan_test", "device/root_actions.py")
        self.calls = []
        self.ra.run = lambda *c, timeout=0: self.calls.append(c) or mock.Mock(returncode=0, stdout="", stderr="")
        self.out = []

    def act(self, **a):
        self.ra.do_fan_set(lambda *x: self.out.append(x), a)
        return json.loads(self.out[-1][2])

    def test_fixed_then_none(self):
        r = self.act(mode="fixed", pct=100)
        self.assertEqual((r["mode"], r["pct"]), ("fixed", 100))
        self.assertIn("FAN_MODE='fixed'", self.conf.read_text())
        self.assertEqual(self.cfg.read_text(), STOCK)              # config.txt is the install's, never touched here
        self.assertIn(("systemctl", "enable", "--now", "armonico-fan"), self.calls)
        with mock.patch("subprocess.run"):
            self.act(mode="none")
        self.assertIn(("systemctl", "disable", "armonico-fan"), self.calls)
        self.assertIn("FAN_MODE='none'", self.conf.read_text())

    def test_bad_values_are_refused(self):
        with self.assertRaises(ValueError):
            self.ra.do_fan_set(lambda *x: None, {"mode": "turbo"})
        with self.assertRaises(ValueError):
            self.ra.do_fan_set(lambda *x: None, {"mode": "fixed", "pct": 3})
        self.assertIn("fan-set", self.ra.ACTIONS)


class PowerByLevel(unittest.TestCase):
    def setUp(self):
        self.dev = load("armonico_pi_fan_test", "device/armonico_pi.py")

    def test_debounce_ignores_a_short_low(self):
        # one low reading (I2C's clock caught by chance) is nothing; two in a row are a press, then a release
        got = list(self.dev.debounce([1, 0, 1, 1, 0, 0, 0, 1, 1, 1]))
        self.assertEqual(got, [1, 0])

    def test_no_reader_on_a_pi_5_or_without_gpiomem(self):
        with tempfile.TemporaryDirectory() as d:
            m = Path(d) / "model"
            m.write_text("Raspberry Pi 5 Model B Rev 1.0\0")
            self.assertIsNone(self.dev.level_reader(model_path=m, path=str(Path(d) / "gpiomem")))
            m.write_text("Raspberry Pi 4 Model B Rev 1.4\0")
            self.assertIsNone(self.dev.level_reader(model_path=m, path=str(Path(d) / "gpiomem")))

    def test_level_reads_bit_3_of_gplev0(self):
        with tempfile.TemporaryDirectory() as d:
            mem = Path(d) / "gpiomem"
            data = bytearray(4096)
            data[0x34] = 0b1000                                      # GPIO3 high
            mem.write_bytes(bytes(data))
            m = Path(d) / "model"
            m.write_text("Raspberry Pi 4 Model B\0")
            read = self.dev.level_reader(model_path=m, path=str(mem))
            self.assertEqual(read(), 1)


class Checks(unittest.TestCase):
    def test_i2c_on_and_no_overlay_are_right_on_a_pi_4(self):
        with tempfile.TemporaryDirectory() as d:
            cfgp, model = Path(d) / "config.txt", Path(d) / "model"
            cfgp.write_text(fan.boot_text(STOCK, True))
            model.write_text("Raspberry Pi 4 Model B Rev 1.5\0")
            with mock.patch.dict(os.environ, {"ARMONICO_PI_MODEL": str(model)}):
                diag = load("diag_fan_test", "device/diag.py")
            self.assertEqual(diag.check_config_txt({}, cfgp).level, diag.OK)
            self.assertEqual(diag.check_power_button({}, cfgp).level, diag.OK)
            model.write_text("Raspberry Pi 5 Model B\0")
            self.assertNotEqual(diag.check_config_txt({}, cfgp).level, diag.OK)
            self.assertNotEqual(diag.check_power_button({}, cfgp).level, diag.OK)


try:
    from test_device_ui import load_screen, make_app, pygame
except Exception:
    pygame = None


@unittest.skipIf(pygame is None, "no pygame")
class Page(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_screen()

    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        base = Path(self.d.name)
        self.model, self.conf, self.st = base / "model", base / "fan.conf", base / "fan.json"
        self.model.write_text("Raspberry Pi 4 Model B Rev 1.5\0")
        for name, val in (("PI_MODEL", self.model), ("FAN_CONF", self.conf), ("FAN_STATUS", self.st),
                          ("FAN_I2C", base)):                       # a path that is there: I2C on
            p = mock.patch(f"ui.views_settings.{name}", str(val))
            p.start()
            self.addCleanup(p.stop)

    def app(self, lang="he"):
        return make_app(self.mod, lang=lang)

    def test_two_cards_on_the_system_page(self):
        app = self.app()
        titles = [c[0] for c in app.settings_cells()["sys"]]
        self.assertEqual(titles[-2:], [app.tr("c.fan"), app.tr("fan.speed")])
        self.assertNotIn("fan", app.settings_cells(), "no page of its own (17.12.2026)")

    def test_a_speed_kept_after_the_pi_cooled_says_when_it_slows(self):
        """20.12.2026: "10% at 40°": by temperature the fan keeps its speed MIN_HOLD after the heat; the card says so."""
        app = self.app()
        app._fan_conf = (10 ** 12, ("auto", 100))
        app._fan_st = {"state": "ok", "mode": "auto", "pct": 10, "temp": 40.2, "slow_in": 400}
        with mock.patch("os.path.exists", return_value=True):
            now, line = app.fan_now()
        self.assertEqual(now, "10% · 40°")
        self.assertEqual(line, app.tr("fan.heldD", m=7))

    def test_a_saved_speed_shows_at_once(self):
        """20.12.2026: the speed saved went back to 100 on the card until root had written fan.conf."""
        import threading
        app = self.app()
        gate = threading.Event()
        sysmod = sys.modules[type(app).fan_apply.__module__.rsplit(".", 1)[0] + ".system"]
        with mock.patch.object(sysmod, "request", side_effect=lambda *a, **k: (gate.wait(5), (True, ""))[1]):
            app.fan_apply("fixed", 60)
            self.assertEqual(app.fan_conf(), ("fixed", 60))
            self.assertEqual(app.settings_cells()["sys"][-1][1], "60%")
            gate.set()

    def test_a_press_moves_the_mode_on(self):
        app = self.app()
        sent = []
        app.fan_apply = lambda mode, pct=100: sent.append((mode, pct))
        app.settings_cells()["sys"][-2][3]()
        self.assertEqual(sent, [("auto", 100)])                   # no fan.conf: not controlled, then by the temperature
        self.conf.write_text(fan.conf_text("auto", 100))
        app._fan_conf = (-1e9, ("none", 100))
        app.settings_cells()["sys"][-2][3]()
        self.assertEqual(sent[-1], ("fixed", 100))

    def test_the_speed_only_at_a_fixed_speed(self):
        app = self.app()
        self.assertIsNone(app.settings_cells()["sys"][-1][3], "not at a fixed speed: a line to read")
        self.conf.write_text(fan.conf_text("fixed", 60))
        app._fan_conf = (-1e9, ("none", 100))
        speed = app.settings_cells()["sys"][-1]
        self.assertEqual(speed[1], "60%")
        speed[3]()
        self.assertTrue(app.fan_adjust)
        self.assertEqual(app.fan_custom, 60)

    def test_what_it_shows_now(self):
        self.conf.write_text(fan.conf_text("fixed", 100))
        self.st.write_text(json.dumps({"mode": "fixed", "state": "ok", "pct": 100, "temp": 47.4}))
        app = self.app("en")
        cells = app.settings_cells()["sys"]
        self.assertEqual(cells[-2][1], app.tr("fan.fixed") + " · 100% · 47°")
        self.assertEqual(cells[-1][1], "100%")

    def test_no_card_off_a_pi_3_or_4(self):
        self.model.write_text("Raspberry Pi 5 Model B\0")
        self.assertNotIn(self.app().tr("c.fan"), [c[0] for c in self.app().settings_cells()["sys"]])

    def test_every_text_in_both_languages(self):
        from ui.texts import T
        for k, v in T.items():
            if k.startswith(("fan.", "c.fan", "g.fan")):
                self.assertEqual(len(v), 2, k)
                self.assertTrue(v[0] and v[1], k)


class LostSpeed(unittest.TestCase):
    def test_a_hat_that_lost_its_speed_has_it_back_within_seconds(self):
        """25.12.2026: the fan at a fixed 100% stopped, and stood until the next write a minute later."""
        clock, writes = [1000.0], []

        class End(Exception):
            pass

        def sleep(s):
            clock[0] += s
            if clock[0] > 1120:
                raise End
        with mock.patch.object(fan, "read_conf", lambda: ("fixed", 100)), mock.patch.object(fan, "put_status", lambda **k: None), \
                mock.patch.object(fan, "write_speed", lambda p: writes.append((clock[0], p))), \
                mock.patch.object(fan, "read_temp", lambda: 50.0), mock.patch.object(fan, "under_voltage", lambda: False), \
                mock.patch.object(fan.time, "monotonic", lambda: clock[0]), mock.patch.object(fan.time, "sleep", sleep), \
                mock.patch("builtins.print"):
            with self.assertRaises(End):
                fan.run()
        self.assertEqual({p for _, p in writes}, {100})
        self.assertLessEqual(max(b[0] - a[0] for a, b in zip(writes, writes[1:])), 5)


if __name__ == "__main__":
    unittest.main()


class UnderVoltage(unittest.TestCase):
    """20.12.2026: the screen takes its 5 V from the Pi; while the 5 V is low the fan stays at most at LOW_CAP%."""

    def test_reads_the_firmware_alarm(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            hw = Path(d) / "hwmon1"; hw.mkdir()
            (hw / "name").write_text("rpi_volt\n"); (hw / "in0_lcrit_alarm").write_text("1\n")
            self.assertTrue(fan.under_voltage(d))
            (hw / "in0_lcrit_alarm").write_text("0\n")
            self.assertFalse(fan.under_voltage(d))
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(fan.under_voltage(d))

    def test_the_cap_and_when_it_ends(self):
        self.assertEqual(fan.low_cap(100, low_at=10, now=20, temp=60), fan.LOW_CAP)
        self.assertEqual(fan.low_cap(100, low_at=10, now=10 + fan.LOW_KEEP + 1, temp=60), 100)
        self.assertEqual(fan.low_cap(100, low_at=10, now=20, temp=fan.HOT), 100)      # hot: cooling comes first
        self.assertEqual(fan.low_cap(25, low_at=10, now=20, temp=60), 25)
        self.assertEqual(fan.low_cap(100, low_at=None, now=20, temp=60), 100)
