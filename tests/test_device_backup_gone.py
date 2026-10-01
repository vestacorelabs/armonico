"""A backup whose unit stopped in the middle (device/ui/views_more.py backup_unit_gone, 24.12.2026)."""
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
class BackupUnitGone(unittest.TestCase):
    """24.12.2026: a backup whose unit stopped in the middle left its job screen turning for ever."""

    @classmethod
    def setUpClass(cls):
        cls.mod = load_screen()

    def test_a_job_quiet_for_a_minute_with_no_unit_running_fails(self):
        import time
        from unittest import mock
        app = make_app(self.mod, lang="en")
        st = {"state": "running", "updated": time.time() - 120}
        with mock.patch("subprocess.run", return_value=mock.Mock(stdout="failed\n")):
            self.assertTrue(app.backup_unit_gone(st))
        app._bk_unit_seen = (0.0, False)
        with mock.patch("subprocess.run", return_value=mock.Mock(stdout="active\n")):
            self.assertFalse(app.backup_unit_gone(st))
        app._bk_unit_seen = (0.0, False)
        fresh = {"state": "running", "updated": time.time()}
        with mock.patch("subprocess.run", side_effect=AssertionError("not asked while the job writes")):
            self.assertFalse(app.backup_unit_gone(fresh))

