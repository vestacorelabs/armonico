"""14.12.2026: a quiet moment to hear the part again in your head before your turn (the lesson engine), and the
time from a press to its sound (the Armonico Pi's mixer), kept for the load test."""
import importlib.util
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lessons"))
import piano_game as game          # noqa: E402
import piano_lang                  # noqa: E402


def load_pi():
    spec = importlib.util.spec_from_file_location("pi_to_sound", ROOT / "device" / "armonico_pi.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class HearInside(unittest.TestCase):
    def setUp(self):
        self.e = object.__new__(game.Engine)
        self.calls = []
        self.e.pause = lambda s: self.calls.append(("pause", s))
        self.e.drain = lambda: self.calls.append(("drain",))
        self.e.count_in = lambda: None
        self.e.play = lambda *a, **k: self.calls.append(("play",))
        self.e.echo = lambda *a, **k: (self.calls.append(("echo",)), True)[1]

    def test_the_quiet_moment_comes_between_the_part_and_your_turn(self):
        with mock.patch.object(game, "ui"):
            self.e.lead([60, 62], 0, "Part 1")
        order = [c[0] for c in self.calls]
        i = order.index("play")
        self.assertEqual(self.calls[i + 1], ("pause", game.HEAR_INSIDE))
        self.assertLess(order.index("drain"), order.index("echo"))

    def test_after_the_demo_too(self):
        with mock.patch.object(game, "ui"):
            self.e.demo([60, 62], 0, "Part 1")
        self.assertIn(("pause", game.HEAR_INSIDE), self.calls)
        self.assertLess(self.calls.index(("pause", game.HEAR_INSIDE)), [c[0] for c in self.calls].index("echo"))

    def test_its_line_has_hebrew(self):
        self.assertIn("Hear it again in your head", piano_lang.HE if hasattr(piano_lang, "HE") else
                      next(v for v in vars(piano_lang).values() if isinstance(v, dict) and "Watch and listen" in v))


class ToSound(unittest.TestCase):
    def test_a_press_is_measured_to_its_first_block(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest("numpy is missing")
        m = load_pi()
        mx = m.Mixer(2)
        mx.voices[0].play(np.zeros(4800, np.int16), asked=time.monotonic() - 0.004)
        mx.voices[1].play(np.zeros(4800, np.int16))          # no press time (a song's note): not measured
        mx.render(512)
        mx.render(512)
        self.assertEqual(len(mx.to_sound), 1)
        block = 512 * 1000 / m.MIX_RATE
        self.assertGreaterEqual(mx.to_sound[0], 4 + block - 0.5)
        self.assertLess(mx.to_sound[0], 4 + block + 50)

    def test_the_figures_go_to_a_file(self):
        m = load_pi()
        mx = m.Mixer(1)
        mx.to_sound.extend([10.0, 12.0, 30.0])
        d = object.__new__(m.Device)
        d.sampler = type("S", (), {"mixer": mx})()
        with mock.patch.object(m, "DATA_DIR", Path(tempfile.mkdtemp())):
            d._sound_figures(rounds=1)
            got = json.loads((m.DATA_DIR / "device" / "to_sound.json").read_text())
        self.assertEqual((got["n"], got["median"], got["max"]), (3, 12.0, 30.0))


if __name__ == "__main__":
    unittest.main()
