"""The keys' GPIO setup tries again the pins it could not take (14.12.2026: Linux saw the presses,
Armonico none), writes what it took to gpio.json, and armonico check says so."""
import importlib.util
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Retry(unittest.TestCase):
    def setUp(self):
        self.mod = load("pi_gpio_retry", "device/armonico_pi.py")
        self.d = object.__new__(self.mod.Device)
        self.data = Path(tempfile.mkdtemp())
        p = mock.patch.object(self.mod, "DATA_DIR", self.data)
        p.start()
        self.addCleanup(p.stop)

    def fake(self, button):
        exc = types.ModuleType("gpiozero.exc")
        pkg = types.ModuleType("gpiozero")
        pkg.Button, pkg.exc = button, exc
        return mock.patch.dict(sys.modules, {"gpiozero": pkg, "gpiozero.exc": exc})

    def state(self):
        return json.loads((self.data / "device" / "gpio.json").read_text())

    def test_a_chip_not_ready_at_boot_is_taken_on_a_later_round(self):
        ready = {"now": False}

        def button(pin, **kw):
            if not ready["now"]:
                raise OSError("can not open gpiochip")
            return mock.Mock()
        with self.fake(button), mock.patch.object(self.mod, "log"), \
                mock.patch.object(self.mod.threading, "Thread") as th:
            self.d.start_gpio()
            self.assertEqual(self.d.keys, [])
            self.assertEqual(self.state()["keys"], 0)
            th.assert_called_once()                  # a retry is on its way
            ready["now"] = True
            with mock.patch.object(self.mod.time, "sleep"):
                self.d._gpio_retry()
        self.assertEqual(len(self.d.keys), 13)
        self.assertEqual(len(self.d.buttons), 4)
        st = self.state()
        self.assertEqual((st["keys"], st["buttons"], st["not_taken"]), (13, 4, {}))

    def test_all_taken_no_retry(self):
        with self.fake(lambda pin, **kw: mock.Mock()), mock.patch.object(self.mod, "log"), \
                mock.patch.object(self.mod.threading, "Thread") as th:
            self.d.start_gpio()
        th.assert_not_called()
        self.assertEqual(self.state()["keys"], 13)

    def test_a_taken_pin_is_not_taken_twice(self):
        calls = []

        def button(pin, **kw):
            calls.append(pin)
            if pin == 9 and calls.count(9) == 1:
                raise RuntimeError("GPIO busy")
            return mock.Mock()
        with self.fake(button), mock.patch.object(self.mod, "log"), mock.patch.object(self.mod.threading, "Thread"):
            self.d.start_gpio()
            self.d._gpio_round(again=True)
        self.assertEqual(calls.count(15), 1)
        self.assertEqual(len(self.d.keys), 13)


class CheckSays(unittest.TestCase):
    def test_check_names_what_the_service_did_not_take(self):
        diag = load("diag_gpio", "device/diag.py")
        data = Path(tempfile.mkdtemp())
        (data / "device").mkdir()
        (data / "device" / "gpio.json").write_text(json.dumps(
            {"keys": 0, "keys_all": 13, "buttons": 0, "buttons_all": 4, "error": "no pin factory: X"}))
        real = Path.exists
        with mock.patch.object(Path, "exists", lambda p: True if str(p) == "/dev/gpiochip0" else real(p)):
            c = diag.check_gpio({"DATA_DIR": str(data)})
        self.assertEqual(c.level, diag.PROBLEM)
        self.assertIn("0 of 13", c.detail_en)
        self.assertIn("0 מתוך 13", c.detail_he)

    def test_check_does_not_show_the_library_on_the_screen(self):
        """20.12.2026: the library and its versions are not shown in the full check's row."""
        diag = load("diag_gpio2", "device/diag.py")
        data = Path(tempfile.mkdtemp())
        (data / "device").mkdir()
        (data / "device" / "gpio.json").write_text(json.dumps(
            {"keys": 13, "keys_all": 13, "buttons": 4, "buttons_all": 4, "factory": "LGPIOFactory",
             "versions": {"gpiozero": "2.0.1", "lgpio": "0.2.2.0"}}))
        real = Path.exists
        with mock.patch.object(Path, "exists", lambda p: True if str(p) == "/dev/gpiochip0" else real(p)):
            c = diag.check_gpio({"DATA_DIR": str(data)})
        self.assertNotIn("gpiozero", c.detail_en + c.detail_he)
        self.assertNotIn("Factory", c.detail_en + c.detail_he)
        self.assertTrue(c.detail_he.startswith("עוד"))


if __name__ == "__main__":
    unittest.main()
