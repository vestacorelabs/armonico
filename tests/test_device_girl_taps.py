"""22.12.2026: touches on the anime girl are counted until none comes for a moment, and she answers once for how many
there were (1 a wave, 2 to 4 the quick touches' line, 5 or more the pout). One answer: the teacher's line when the
add-on speaks, the screen's bubble only when it does not, and the echo game in its turn without the teacher."""
import os
import sys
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
class GirlTaps(unittest.TestCase):
    def setUp(self):
        self.app = app = make_app(load_screen(), (800, 480), "he")
        self.clock = [100.0]
        app.t = lambda: self.clock[0]
        app.st["theme"] = "anime"
        app.balcony_on = lambda: True
        bal = mock.Mock()
        bal.here.return_value = True
        bal.body_hit.return_value = True
        app.__dict__["_anime"] = mock.Mock(balcony=bal)
        app.star_touch = lambda px, py, t: False
        app.char.box_hit = lambda x, y: True
        self.events = []
        self.speak = True

        def call(name, *a):
            if name == "addon_event":
                self.events.append(a[0])
                return [{"face": None, "secs": 1.0}] if self.speak else [None]
            return []
        app.addon_call = call

    def taps(self, n):
        for _ in range(n):
            self.app.rest_touch(400, 300, 400, 300)
            self.clock[0] += 0.2
        self.app.talk_tick()
        self.assertEqual(self.events, [], "no answer while the touches go on")
        self.clock[0] += 0.8
        self.app.talk_tick()

    def test_five_touches_are_one_pout(self):
        self.taps(5)
        self.assertEqual(self.events, ["pout"])
        self.app.anime.balcony.touch.assert_called_once_with("spin")

    def test_one_and_a_few(self):
        self.taps(1)
        self.assertEqual(self.events, ["touch"])
        self.events.clear()
        self.clock[0] += 30
        self.taps(3)
        self.assertEqual(self.events, ["touch_quick"])

    def test_the_teacher_speaks_so_no_bubble(self):
        self.app.talk_n = 0
        self.taps(1)
        self.assertIsNone(self.app.talk_due)
        self.speak = False
        self.events.clear()
        self.clock[0] += 30
        self.taps(1)
        self.assertIsNotNone(self.app.talk_due, "no voice: the screen's own line comes")

    def test_the_echo_games_turn_has_no_teacher(self):
        self.app.talk_n = 2
        self.app.echo_last = -1e9
        self.taps(1)
        self.assertEqual(self.events, [])
        self.assertEqual(self.app.talk_due[1], "line")


if __name__ == "__main__":
    unittest.main()
