"""The anime theme's weather and seasons on the rest screen (device/ui/weather.py, 18.12.2026): the weather by the
date, eased; the rainy picture; she goes in when it rains and is back after; it all draws."""
import datetime as dt
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
import test_device_ui as T  # noqa: E402

DATA = ROOT / "device" / "ui" / "data" / "anime"


def mods():
    sys.path.insert(0, str(ROOT / "device"))
    import ui.anime as A
    import ui.weather as W
    return A, W


class Plan(unittest.TestCase):
    def test_no_trees_no_petals_or_leaves(self):
        _A, W = mods()
        for m, p in W.PLAN.items():
            self.assertNotIn("flake", p, m)
            self.assertNotIn("wx", p, m)                  # what falls is the city's, never the month's (20.12.2026)
        self.assertTrue(W.PLAN[4].get("haze"))

    def test_the_data_is_there(self):
        self.assertTrue((DATA / "rain_wide.jpg").exists())
        self.assertTrue((DATA / "weather.json").exists())


class Weather(unittest.TestCase):
    """20.12.2026: rain and snow come from the weather the chosen city really has (Open-Meteo, as the sleep screen),
    not from Tokyo's months."""
    def make(self, when, falls=None, city=True):
        _A, W = mods()
        app = mock.Mock()
        app.local = lambda ms=None: when
        app.city = {"name": "Jerusalem", "lat": 31.77, "lon": 35.22} if city else None
        app.online = lambda: True
        w = W.Weather(mock.Mock(app=app))
        src = mock.Mock()
        src.now = lambda c: falls
        w._src = src
        return w

    def test_what_falls_is_the_citys_weather(self):
        when = dt.datetime(2026, 6, 15, 13, 0, tzinfo=dt.timezone.utc)      # June: Tokyo's rainy month
        with mock.patch.dict(os.environ, {"ARMONICO_WEATHER": ""}):
            self.assertEqual(self.make(when, (28, "w.clear")).now(), ("", 0.0))
            self.assertEqual(self.make(when, (12, "w.rain")).now(), ("rain", 0.7))
            self.assertEqual(self.make(dt.datetime(2026, 10, 1, 9, 0), (0, "w.snow")).now(), ("snow", 0.7))

    def test_offline_or_no_city_nothing_falls(self):
        when = dt.datetime(2026, 1, 15, 13, 0, tzinfo=dt.timezone.utc)
        with mock.patch.dict(os.environ, {"ARMONICO_WEATHER": ""}):
            self.assertEqual(self.make(when, None).now(), ("", 0.0))
            self.assertEqual(self.make(when, (3, "w.snow"), city=False).now(), ("", 0.0))

    def test_a_change_takes_half_an_hour(self):
        """No cut from sun to rain: when the city starts raining, minute by minute the amount moves only a little."""
        with mock.patch.dict(os.environ, {"ARMONICO_WEATHER": ""}):
            start = dt.datetime(2026, 6, 1, 0, 0, tzinfo=dt.timezone.utc)
            w = self.make(start, (25, "w.clear"))
            self.assertEqual(w.now(), ("", 0.0))
            w._src.now = lambda c: (20, "w.rain")
            prev = 0.0
            for minute in range(1, 60):
                w.app.local = lambda ms=None, m=minute: start + dt.timedelta(minutes=m)
                a = w.now()[1]
                self.assertLess(abs(a - prev), 0.06, minute)
                prev = a
            self.assertAlmostEqual(prev, 0.7, places=2)

    def test_fixed_from_the_environment(self):
        w = self.make(dt.datetime(2026, 10, 1, 12, 0))
        with mock.patch.dict(os.environ, {"ARMONICO_WEATHER": "snow:0.5"}):
            self.assertEqual(w.now(), ("snow", 0.5))
        with mock.patch.dict(os.environ, {"ARMONICO_WEATHER": "clear"}):
            self.assertEqual(w.now(), ("", 0.0))


@unittest.skipIf(T.pygame is None, "pygame is not installed")
class Screen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = T.load_screen()

    def app(self, when):
        app = T.make_app(self.mod, (800, 480), "en")
        app.st["theme"] = "anime"
        app.screen.pub = mock.Mock()
        app.local = lambda ms=None: when
        return app

    def test_rain_and_snow_draw_and_she_goes_in(self):
        A, _W = mods()
        for wx in ("rain:1", "snow:1"):
            with mock.patch.dict(os.environ, {"ARMONICO_WEATHER": wx}), \
                    mock.patch.object(A, "sun_now", return_value=(40, True)):
                app = self.app(dt.datetime(2026, 1, 15, 13, 0))
                for _ in range(6):
                    app.draw()
                self.assertFalse(app.anime.balcony.here(), wx)

    def test_she_is_back_when_it_clears(self):
        A, _W = mods()
        with mock.patch.object(A, "sun_now", return_value=(40, True)):
            app = self.app(dt.datetime(2026, 6, 15, 13, 0))
            with mock.patch.dict(os.environ, {"ARMONICO_WEATHER": "rain:1"}):
                for _ in range(4):
                    app.draw()
            self.assertFalse(app.anime.balcony.here())
            with mock.patch.dict(os.environ, {"ARMONICO_WEATHER": "clear"}):
                for _ in range(4):
                    app.draw()
            self.assertTrue(app.anime.balcony.here())

    def test_a_rainy_night_is_dark(self):
        """The rainy picture is painted by day: at night it takes the night's light."""
        A, _W = mods()
        shots = {}
        for alt, morning in ((40, True), (-30, False)):
            with mock.patch.dict(os.environ, {"ARMONICO_WEATHER": "rain:1"}), \
                    mock.patch.object(A, "sun_now", return_value=(alt, morning)):
                app = self.app(dt.datetime(2026, 6, 15, 13 if alt > 0 else 21, 0))
                for _ in range(3):
                    app.draw()
                s = T.pygame.display.get_surface()
                shots[alt] = sum(sum(s.get_at((x, 60))[:3]) for x in range(300, 780, 20))
        self.assertLess(shots[-30], shots[40] * 0.5)

    def test_the_seasons_light_keeps_the_shadows(self):
        """November's golden light is graded by light: the picture's darkest pixels stay dark (not a flat layer)."""
        A, _W = mods()
        out = {}
        for month in (10, 11):
            with mock.patch.dict(os.environ, {"ARMONICO_WEATHER": "clear"}), \
                    mock.patch.object(A, "sun_now", return_value=(30, True)):
                app = self.app(dt.datetime(2026, month, 15, 12, 0))
                for _ in range(3):
                    app.draw()
                s = T.pygame.display.get_surface()
                px = [s.get_at((x, y))[:3] for x in range(200, 800, 7) for y in range(150, 380, 7)]
                out[month] = (min(sum(p) for p in px), sum(p[0] - p[2] for p in px) / len(px))
        self.assertLess(abs(out[11][0] - out[10][0]), 40)            # the darks hold
        self.assertGreater(out[11][1], out[10][1])                     # warmer


if __name__ == "__main__":
    unittest.main()
