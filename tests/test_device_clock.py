"""The time picker as on Android (device/ui/views_clock.py, 24.12.2026): the setup's time step with no network,
the alarm's time and night mode's hours."""
import math
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
try:
    from test_device_ui import load_screen, make_app, pygame
except Exception:                      # no pygame
    pygame = None


@unittest.skipIf(pygame is None, "pygame is missing")
class Clock(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_screen()
        import ui.views_clock as C
        cls.C = C

    def test_the_rings_are_androids_24_hour_clock(self):
        C = self.C
        at = lambda i, r: (r * math.cos(C.angle_of(i, 12)), r * math.sin(C.angle_of(i, 12)))
        self.assertEqual(C.hour_at(*at(0, C.R_OUT)), 12)
        self.assertEqual(C.hour_at(*at(3, C.R_OUT)), 3)
        self.assertEqual(C.hour_at(*at(0, C.R_IN)), 0)
        self.assertEqual(C.hour_at(*at(3, C.R_IN)), 15)
        self.assertEqual(C.hour_at(*at(11, C.R_IN)), 23)
        self.assertEqual(C.minute_at(0, C.R_OUT), 30)
        self.assertEqual(C.minute_at(C.R_OUT, 0), 15)

    def touch(self, app, x, y, up=True):
        app.pointer_down(x, y)
        if up:
            app.pointer_up(x, y)

    def test_a_touch_picks_the_hour_then_the_minutes_and_never_mirrors(self):
        for lang in ("en", "he"):
            app = make_app(self.mod, lang=lang)
            got = []
            app.open_clock("Time", 7 * 60, got.append)
            app.draw()
            cx, cy, r = app.clk["box"]
            k = r / self.C.R_FACE
            self.touch(app, cx + self.C.R_IN * k, cy)         # the inner ring on the right: 15, in Hebrew too
            self.assertEqual(app.clk["h"], 15, lang)
            self.assertEqual(app.clk["mode"], "m", "the hour chosen: on to the minutes")
            app.draw()
            app.pointer_down(cx, cy - self.C.R_OUT * k)       # a drag round to the bottom: 30 minutes
            app.pointer_move(cx + self.C.R_OUT * k, cy)
            self.assertEqual(app.clk["m"], 15)
            app.pointer_move(cx, cy + self.C.R_OUT * k)
            app.pointer_up(cx, cy + self.C.R_OUT * k)
            self.assertEqual(app.clk["m"], 30)
            app.press("ok")
            self.assertEqual(got, [15 * 60 + 30])

    def test_the_alarm_opens_the_clock_and_saves_its_time(self):
        app = make_app(self.mod, lang="en")
        app.open_page("alarm")
        app.draw()
        cell = next(c for c in app.alarm_cells() if c[0] == app.tr("c.alarmTime"))
        before = app.alarm_minutes()
        cell[3]()
        self.assertEqual(app.view, "clock")
        app.draw()
        app.press("down")
        app.press("ok")
        app.draw()
        app.press("up")
        app.press("ok")
        h, m = (before // 60 - 1) % 24, (before % 60 + 1) % 60
        self.assertEqual(app.view, "settings")
        self.assertEqual(app.alarm()["time"], f"{h:02d}:{m:02d}")


if __name__ == "__main__":
    unittest.main()

