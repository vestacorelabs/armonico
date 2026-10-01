"""Fixes from the review of 21.11.2026 (review_report.md, section 1)."""
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from test_device_ui import load_screen, make_app, pygame
except Exception:                                   # pragma: no cover
    pygame = None


@unittest.skipIf(pygame is None, "pygame is not installed")
class BackToTheRightCard(unittest.TestCase):
    def test_each_sub_page_goes_back_to_the_card_that_opens_it(self):
        app = make_app(load_screen(), (800, 480), "he")
        from ui.views_settings import SUB_PAGES
        app.go("settings")
        for sub in ("outs", "alarm", "kbd", "less", "conn", "ha", "night", "profiles", "test", "quick"):
            parent, idx = SUB_PAGES[sub]
            cells = app.settings_cells()[parent]
            app.page = parent
            with mock.patch.object(app, "ask", lambda *a, **k: None):
                cells[idx][3]()
            self.assertEqual(app.page, sub, sub)


@unittest.skipIf(pygame is None, "pygame is not installed")
class SongCards(unittest.TestCase):
    def test_a_song_being_read_says_so(self):
        app = make_app(load_screen(), (800, 480), "he")
        self.assertTrue(app.tr("songReading"))
        src = (ROOT / "device" / "ui" / "views_main.py").read_text()
        self.assertIn('if song.get("reading"):', src)


class Upload(unittest.TestCase):
    def test_a_file_with_no_melody_is_not_kept(self):
        src = (ROOT / "lessons" / "piano_game.py").read_text()
        body = src[src.index('elif path == "/songs/upload":'):src.index('elif path == "/media-upload":')]
        self.assertIn("drop_song_file(saved)", body)


if __name__ == "__main__":
    unittest.main()


@unittest.skipIf(pygame is None, "pygame is not installed")
class BigScreen(unittest.TestCase):
    """21.11.2026: everything was slow on a 24" HDMI screen with no DSI screen: 1920x1080 drawn 1 to 1."""

    def test_a_big_screen_is_drawn_smaller_by_a_whole_number_and_the_5_inch_as_it_is(self):
        mod = load_screen()
        plan = mod.draw_plan
        for size, want in (((800, 480), (800, 480)), ((1024, 600), (1024, 600)), ((1280, 720), (1280, 720)),
                           ((1366, 768), (1366, 768)), ((1920, 1080), (960, 540)), ((1600, 900), (800, 450)),
                           ((2560, 1440), (1280, 720)), ((3840, 2160), (960, 540)), ((480, 800), (480, 800))):
            self.assertEqual(plan(size), want, size)
            self.assertEqual((size[0] % plan(size)[0], size[1] % plan(size)[1]), (0, 0), size)
        with mock.patch.dict(mod.ENV, {"ARMONICO_DRAW_FULL": "1"}):
            self.assertEqual(plan((1920, 1080)), (1920, 1080))

    def test_the_screens_draw_at_the_smaller_size(self):
        for lang in ("he", "en"):
            app = make_app(load_screen(), (960, 540), lang)
            for view in ("rest", "settings", "songs"):
                app.go(view)
                app.draw()
            self.assertEqual(app.cv.surf.get_size(), (960, 540))

    def test_set_display_asks_for_the_plan_stretched_on_kms(self):
        mod = load_screen()
        calls = []

        class Display:
            def get_desktop_sizes(self):
                return [(1920, 1080)]

            def get_driver(self):
                return "KMSDRM"

            def set_mode(self, size, flags=0, **kw):
                calls.append((tuple(size), flags, kw))
                return "surf"

        class PG:
            FULLSCREEN, SCALED, NOFRAME, error = 1, 2, 4, RuntimeError
            display = Display()
        with mock.patch.object(mod, "connected", return_value=[{"name": "HDMI-A-1", "connected": True,
                                                                  "mode": (1920, 1080)}]), \
                mock.patch.object(mod, "load_settings", return_value={}), mock.patch.object(mod, "log"):
            self.assertEqual(mod.set_display(PG), "surf")
            self.assertEqual(calls[-1][:2], ((960, 540), PG.FULLSCREEN | PG.SCALED))
            self.assertTrue(mod.KMS_STRETCHED)          # the screen then keeps off its own GPU way (app.gpu_screen)
            calls.clear()
            with mock.patch.object(mod, "connected", return_value=[{"name": "DSI-1", "connected": True,
                                                                      "mode": (800, 480)}]):
                PG.display.get_desktop_sizes = lambda: [(800, 480)]
                mod.set_display(PG)
            self.assertEqual(calls[-1][:2], ((800, 480), PG.FULLSCREEN))        # the 5" as before


@unittest.skipIf(pygame is None, "pygame is not installed")
class GammaStuck(unittest.TestCase):
    """21.11.2026: the gamma table was refused on its way back from a dark level, and the screen stayed dark with the
    brightness at 100% until a restart."""

    def test_a_table_refused_at_a_dark_level_is_asked_back_to_full_until_it_goes(self):
        import time as _t
        app = make_app(load_screen(), (800, 480), "he")
        sets, answer = [], [True]

        def gset(level):
            sets.append(level)
            return answer[0]
        app._gamma = {"ok": True, "at": None}
        with mock.patch.object(app, "_gamma_set", side_effect=gset):
            self.assertTrue(app.gamma_dim(0.85))                 # the table goes dark (asleep, the screen "off")
            answer[0] = False
            self.assertTrue(app.gamma_dim(0.0))                  # refused: still dark, so no layer over it
            self.assertIn("stuck", app._gamma)
            app._gamma["stuck"] = _t.monotonic() - 0.1
            self.assertTrue(app.gamma_dim(0.0))                  # asked again, refused again
            answer[0] = True
            app._gamma["stuck"] = _t.monotonic() - 0.1
            self.assertFalse(app.gamma_dim(0.0))                 # back at full: the layer's way from now on
            self.assertNotIn("stuck", app._gamma)
            self.assertEqual(sets[-1], 0.0)
            n = len(sets)
            self.assertFalse(app.gamma_dim(0.5))
            self.assertEqual(len(sets), n)                       # the table is not used again
        app._gamma = {"ok": True, "at": 0.0}
        with mock.patch.object(app, "_gamma_set", return_value=False):
            self.assertFalse(app.gamma_dim(0.5))                 # refused from full: nothing is stuck, the layer
            self.assertNotIn("stuck", app._gamma)


class BluetoothOnAPi3(unittest.TestCase):
    """21.11.2026: the sound on a Bluetooth speaker cut on a Pi 3, whose Wi-Fi and Bluetooth share 2.4 GHz."""

    def test_the_slower_pis_give_bluetooth_a_longer_buffer_after_the_usual_one(self):
        pw = ROOT / "device" / "pipewire"
        usual = (pw / "80-armonico-wireplumber.conf").read_text()
        low = (pw / "81-armonico-wireplumber-lowpower.conf").read_text()
        code = lambda s: "\n".join(x for x in s.splitlines() if not x.lstrip().startswith("#"))
        self.assertIn('node.latency = "2048/48000"', code(usual))
        self.assertIn("monitor.bluez.rules", code(low))
        self.assertIn('node.latency = "4096/48000"', code(low))
        self.assertIn('node.name = "~bluez_output.*"', code(low))
        self.assertEqual(code(low).count("["), code(low).count("]"))
        self.assertEqual(code(low).count("{"), code(low).count("}"))
        inst = (ROOT / "install.sh").read_text()
        self.assertIn("81-$APP-lowpower.conf", inst)                # installed on those Pis only, read after 80-
