"""Build 169 review: the faults found in the kept backgrounds and in the girl's drawings made ahead (anime.py)."""
import os
import sys
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))
import test_device_ui as T                           # noqa: E402  (sets the dummy SDL drivers)

pygame = T.pygame


@unittest.skipIf(pygame is None, "pygame is not installed")
class BackdropFollowsTheView(unittest.TestCase):
    """The sky theme draws the Sun, the Moon and the planets at full strength under a lesson started from the rest
    screen and faint under one started from any other screen (App.background, faint). Since 169 the backgrounds are
    kept per scene and go() no longer drops them, so the view must be in the key."""

    @classmethod
    def setUpClass(cls):
        cls.mod = T.load_screen()

    def test_a_lesson_from_songs_after_one_from_rest(self):
        import numpy as np
        app = T.make_app(self.mod, (800, 480), "en")
        app.screen.settings["theme"] = "sky"
        app.st["city"] = {"name": "Tel Aviv", "lat": 32.08, "lon": 34.78, "tz": "Asia/Jerusalem"}
        app.sky_st = app.compute_sky()
        if app.sky_st is None:
            self.skipTest("no sky here (astronomy-engine)")
        clock = {"t": 1_800_010_800.0, "m": 10_000.0}

        def lesson_from(view):
            app.go(view)
            with mock.patch.object(time, "time", lambda: clock["t"]), \
                    mock.patch.object(time, "monotonic", lambda: clock["m"]):
                app.draw()
                app.screen.engine.state = {"mode": "wait", "volume": 70, "midi": [60, 62, 64], "expect": 1,
                                           "show": True, "total": 3, "pos": 1}
                for _ in range(3):
                    clock["t"] += 0.03
                    clock["m"] += 0.03
                    app.draw()
                B = next(B for B in app._backdrops.values() if B["key"][0] == "lesson")
                app.screen.engine.state = {"mode": "idle", "volume": 70}
                app.draw()
            return pygame.surfarray.array3d(B["surf"]).astype(int)

        lesson_from("rest")
        kept = lesson_from("songs")                      # the same minute: kept from the rest screen's lesson?
        app._backdrops = {}
        fresh = lesson_from("songs")
        self.assertLessEqual(int(np.abs(kept - fresh).max()), 2)


@unittest.skipIf(pygame is None, "pygame is not installed")
class FieldLoadedOnce(unittest.TestCase):
    """Pics.field is asked by the main thread and by Pics.warm's thread: a caller while the other loads must wait for
    the light, not take the old tint (and keep it in the picture for the session)."""

    def test_two_threads_both_get_the_light(self):
        T.load_screen()
        sys.path.insert(0, str(T.ROOT / "device"))
        from ui import anime as A
        if not (A.DATA / "relight.npz").exists():
            self.skipTest("no relight.npz")
        import numpy as np
        real = np.load

        def slow(*a, **k):
            time.sleep(0.3)
            return real(*a, **k)

        pics = A.Pics(pygame)
        got = {}
        with mock.patch.object(np, "load", slow):
            t = threading.Thread(target=lambda: got.setdefault("thread", pics.field("night")))
            t.start()
            time.sleep(0.05)
            got["main"] = pics.field("night")
            t.join()
        self.assertIsNotNone(got["thread"])
        self.assertIsNotNone(got["main"], "the main thread took the old tint while the thread was loading")


@unittest.skipIf(pygame is None, "pygame is not installed")
class WarmStockFreed(unittest.TestCase):
    """What warm_lesson made ahead is let go when the lesson ends (about 40 MB at 800x480 on a 1 GB Pi)."""

    @classmethod
    def setUpClass(cls):
        cls.mod = T.load_screen()

    def test_freed_at_the_end_of_the_lesson(self):
        app = T.make_app(self.mod, (800, 480), "en")
        app.screen.settings["theme"] = "anime"
        an = app.anime
        if not an.drawn():
            self.skipTest("the anime pictures are not here")
        app.screen.engine.state = {"mode": "wait", "volume": 70, "midi": [60, 62, 64], "expect": 1, "show": True,
                                   "total": 3, "pos": 1}
        an.pics._warming = None
        an.warm_lesson()
        an.pics._warming.join()
        self.assertTrue(an._veiled_warm)
        self.assertFalse([k for k in an.pics.warmed if k[0].startswith("g08_")],
                         "her plain drawings were made into the veiled ones: not kept twice")
        an.lesson_ended()
        self.assertEqual(an._veiled_warm, {})
        self.assertEqual(an.pics.warmed, {})


@unittest.skipIf(pygame is None, "pygame is not installed")
class BigScreenBudget(unittest.TestCase):
    """At 1920x1080 a drawing over the whole screen is 8.3 MB: the girl's drawings kept and made ahead are bounded
    by bytes, not by count (all of them were some 370 MB more than build 168 on a 1 GB Pi with an HDMI screen)."""

    @classmethod
    def setUpClass(cls):
        cls.mod = T.load_screen()

    def test_few_at_1080p_all_at_800x480(self):
        for size, most in (((1920, 1080), 3), ((800, 480), 16)):
            with self.subTest(size=size):
                app = T.make_app(self.mod, size, "en")
                app.screen.settings["theme"] = "anime"
                an = app.anime
                if not an.drawn():
                    self.skipTest("the anime pictures are not here")
                app.screen.engine.state = {"mode": "wait", "volume": 70, "midi": [60, 62], "expect": 1, "show": True,
                                           "total": 2, "pos": 1}
                an.pics._warming = None
                an.warm_lesson()
                an.pics._warming.join()
                self.assertLessEqual(len(an._veiled_warm), most)
                if size == (800, 480):
                    self.assertEqual(len(an._veiled_warm), 16, "at 800x480 all of them, as in 169")
                for n in ("base", "half", "closed", "relaxed"):
                    an.veiled(app.cv, "g08_" + n, "day", (255, 248, 240, 104))
                self.assertLessEqual(len(an._veiled), an.fit(app.cv, an.VEILED_KEEP, an.VEILED_BYTES))


if __name__ == "__main__":
    unittest.main()
