"""20.12.2026: the Armonico Pi's alarm clock from the lesson page in a browser on the device itself (/device/alarm),
read back by the device's screen from settings.json (views_extra.alarm_from_file)."""
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lessons"))
import piano_game as game  # noqa: E402


def post(path, data):
    h = object.__new__(game.UIHandler)
    body = json.dumps(data).encode()
    h.path, h.headers, h.rfile = path, {"Content-Length": str(len(body))}, io.BytesIO(body)
    got = {}
    h.answer = lambda code=204, *a, **k: got.setdefault("code", code)
    h.json = lambda obj, code=200: got.setdefault("code", code)
    with mock.patch.object(h, "refused", return_value=False, create=True), \
            mock.patch.object(h, "cross_site", return_value=False, create=True), \
            mock.patch.object(h, "authed", return_value=True, create=True):
        h._post()
    return got.get("code", 204)


class DeviceAlarmWeb(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.file = Path(self.tmp.name) / "settings.json"
        self.file.write_text(json.dumps({"stop_button": "up", "alarm": {"on": False, "time": "07:00", "days": "sun-thu", "song": "ode_to_joy"}}))
        songs = [{"name": "ode_to_joy", "total": 5}, {"name": "twinkle_twinkle", "total": 4}, {"name": "wide", "total": 0}]
        self.p = [mock.patch.object(game, "DEVICE_SETTINGS", self.file), mock.patch.object(game, "IS_DEVICE", True),
                  mock.patch.object(game, "song_list", return_value=songs),
                  mock.patch.object(game, "LIVE_OUT", mock.Mock()), mock.patch.object(game, "ENGINE", mock.Mock())]
        for x in self.p:
            x.start()

    def tearDown(self):
        for x in self.p:
            x.stop()
        self.tmp.cleanup()

    def test_shown_only_on_the_device(self):
        self.assertEqual(game.device_info()["alarm"]["song"], "ode_to_joy")
        with mock.patch.object(game, "IS_DEVICE", False):
            self.assertIsNone(game.device_info())
            self.assertEqual(post("/device/alarm", {"on": True}), 400)

    def test_changes_are_written_and_the_rest_kept(self):
        self.assertIn(post("/device/alarm", {"on": True, "time": "6:45", "days": "all", "song": "twinkle_twinkle"}), (200, 204))
        info = json.loads(self.file.read_text())
        self.assertEqual(info["alarm"], {"on": True, "time": "06:45", "days": "all", "song": "twinkle_twinkle"})
        self.assertEqual(info["stop_button"], "up")

    def test_bad_values_are_refused(self):
        for bad in ({"time": "25:00"}, {"days": "mon"}, {"song": "wide"}, {"song": "nope"}, {}):
            self.assertEqual(post("/device/alarm", bad), 400, bad)
        self.assertFalse(json.loads(self.file.read_text())["alarm"]["on"])


class ScreenReadsIt(unittest.TestCase):
    def test_the_screen_takes_the_file_s_alarm(self):
        sys.path.insert(0, str(ROOT / "device"))
        from ui import views_extra
        v = object.__new__(views_extra.ExtraViews)
        v.st = {"alarm": {"on": False, "time": "07:00", "days": "sun-thu", "song": ""}}
        mod = type(sys)("fake_screen_mod")
        mod.load_settings = lambda: {"alarm": {"on": True, "time": "06:30", "days": "all", "song": ""}}
        sys.modules["fake_screen_mod"] = mod
        Fake = type("Fake", (), {"__module__": "fake_screen_mod"})
        v.screen = Fake()
        v.alarm_from_file()
        self.assertTrue(v.st["alarm"]["on"])
        self.assertEqual(v.st["alarm"]["time"], "06:30")


if __name__ == "__main__":
    unittest.main()
