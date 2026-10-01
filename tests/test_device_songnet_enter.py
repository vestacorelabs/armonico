"""✓ on the online search's keyboard goes to the results (14.12.2026).

The first search went back to Songs, where the keyboard came from (back is where cancel goes), and the results
showed only after the search was opened again. Cancel still goes back to Songs when nothing was searched.
"""
import os
import sys
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
try:
    from test_device_ui import load_screen, make_app, pygame
except Exception:
    pygame = None


@unittest.skipIf(pygame is None, "pygame is not installed")
class EnterGoesToTheResults(unittest.TestCase):
    def setUp(self):
        self.app = make_app(load_screen(), (800, 480), "en")
        self.app.go("songs")

    def test_first_search(self):
        a = self.app
        with mock.patch.object(type(a), "sn_spawn", lambda self, fn: None), \
                mock.patch.object(type(a), "online", lambda self: True, create=True):
            a.open_songnet()
            self.assertEqual(a.view, "edit")
            a.edit["val"] = "hatikva"
            a.edit_done()
        self.assertEqual(a.view, "songnet")
        self.assertEqual(a.sn_state()["query"], "hatikva")

    def test_cancel_still_goes_to_songs(self):
        a = self.app
        a.open_songnet()
        a.edit_cancel()
        self.assertEqual(a.view, "songs")

    def test_empty_ok_goes_to_songs(self):
        a = self.app
        a.open_songnet()
        a.edit["val"] = "  "
        a.edit_done()
        self.assertEqual(a.view, "songs")


if __name__ == "__main__":
    unittest.main()
