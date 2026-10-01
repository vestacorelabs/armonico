"""20.12.2026: the brightness chosen is set again at the start, also when the backlight comes up late."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "device"))
from ui import light as L                                    # noqa: E402


class LightAtBoot(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.clock = [1000.0]
        self.p = mock.patch.object(L.time, "monotonic", lambda: self.clock[0])
        self.p.start()
        self.asked = []
        self.t = mock.patch.object(L.threading, "Thread",
                                   lambda target, daemon=True: type("T", (), {"start": lambda s: target()})())
        self.t.start()

    def tearDown(self):
        self.p.stop()
        self.t.stop()

    def request(self, what, pct=None, timeout=None):
        self.asked.append(pct)
        return True, ""

    def panel(self):
        d = self.root / "panel"
        d.mkdir(exist_ok=True)
        (d / "max_brightness").write_text("255\n")
        (d / "brightness").write_text("255\n")

    def test_a_backlight_that_comes_up_late_is_set(self):
        lt = L.Light(self.request, root=str(self.root))
        lt.ext = False                                       # no monitor over the cable either
        self.assertFalse(lt.has)
        lt.want(50)
        self.panel()
        self.clock[0] += 6
        lt.want(50)
        self.assertTrue(lt.has)
        self.assertEqual(self.asked[-1], 50)

    def test_the_level_is_written_again_in_the_first_minute(self):
        self.panel()
        lt = L.Light(self.request, root=str(self.root))
        lt.want(50)
        n = len(self.asked)
        for at in (6, 21, 61):
            self.clock[0] = 1000.0 + at
            lt.want(50)
        self.assertEqual(len(self.asked), n + 3)
        self.clock[0] += 100
        lt.want(50)
        self.assertEqual(len(self.asked), n + 3, "and no more after that")


if __name__ == "__main__":
    unittest.main()
