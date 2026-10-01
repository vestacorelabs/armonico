"""22.12.2026: the looped rest video goes smoothly to black at its end and comes up from black (Media.shade_level)."""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
try:
    from test_device_ui import load_screen
except Exception:
    load_screen = None


class _Fmt:
    TIME = 3


class _Player:
    def __init__(self):
        self.pos, self.dur = 0, 10 * 10 ** 9

    def query_position(self, f):
        return True, self.pos

    def query_duration(self, f):
        return True, self.dur


@unittest.skipIf(load_screen is None, "pygame is not installed")
class LoopFade(unittest.TestCase):
    def test_down_to_black_then_up(self):
        mod = load_screen()
        m = mod.Media.__new__(mod.Media)
        m.gst_player, m.gst_loop, m.seq = _Player(), True, 5
        m.gst = mock.Mock(Format=_Fmt)
        m.fade_eos = m.fade_in = m.fade_left = None
        self.assertEqual(m.shade_level(100.0), 0.0)                    # the middle: as it is
        m.gst_player.pos = m.gst_player.dur - int(mod.LOOP_FADE_OUT / 2 * 1e9)
        self.assertAlmostEqual(m.shade_level(100.0), 0.5, places=2)    # half way down before the end
        m.fade_eos = (100.0, 0.5)
        self.assertEqual(m.shade_level(101.0), 1.0)                    # ended: black through the pause
        m.fade_eos, m.fade_in = None, [5, None]
        self.assertEqual(m.shade_level(102.0), 1.0)                    # the old last frame: still black
        m.seq = 6
        self.assertEqual(m.shade_level(102.0), 1.0)
        self.assertAlmostEqual(m.shade_level(102.0 + mod.LOOP_FADE_IN / 2), 0.5, places=2)
        self.assertEqual(m.shade_level(103.0 + mod.LOOP_FADE_IN), 0.0)
        m.gst_loop = False
        self.assertEqual(m.shade_level(), 0.0)                         # not looped: never shaded


if __name__ == "__main__":
    unittest.main()
