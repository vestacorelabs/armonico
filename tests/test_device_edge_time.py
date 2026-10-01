"""20.12.2026: a key of the device is stamped with the time its edge was seen by the kernel (lgpio, through
gpiozero's _last_changed), not the time its callback ran: the callback can be held back a varying while."""
import importlib.util
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "device"))


def load():
    spec = importlib.util.spec_from_file_location("pi_edge", ROOT / "device" / "armonico_pi.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class EdgeTime(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pi = load()

    def test_the_edge_of_the_key_is_its_time(self):
        b = types.SimpleNamespace(_last_changed=99.97)
        self.assertAlmostEqual(self.pi.edge_time(b, now=100.0), 99.97)

    def test_a_time_that_is_not_a_recent_past_one_is_not_believed(self):
        for edge in (1.7e9, 100.2, 98.0, None, "x"):
            b = types.SimpleNamespace(_last_changed=edge)
            self.assertEqual(self.pi.edge_time(b, now=100.0), 100.0, edge)
        self.assertEqual(self.pi.edge_time(None, now=100.0), 100.0)


if __name__ == "__main__":
    unittest.main()
