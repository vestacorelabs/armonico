"""The drawing kept for speed on a slow Pi (device/ui/canvas.py, anime.py, app.py): every shortcut gives the pixels
the usual way gives, within SDL's rounding (2 of 255), and nothing that a frame needs is left out.

- canvas._sprite: a shape drawn again where it was is one blit of a kept picture
- anime.veiled: the girl's drawings with the room's veil already on them
- anime.fade_box: a blend between two of her drawings only where they differ
- app.layer_dirty(backdrop=False): a touch or a button does not draw the kept background again
- a slower Pi keeps the still layers a minute (layer_max_age)
"""
import os
import random
import sys
import unittest
from collections import OrderedDict
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))
import test_device_ui as T                           # noqa: E402  (sets the dummy SDL drivers)

pygame = T.pygame


def near(test, a, b, tol=2):
    import numpy as np
    a = np.asarray(a, dtype=int)
    b = np.asarray(b, dtype=int)
    test.assertEqual(a.shape, b.shape)
    d = np.abs(a - b)
    test.assertLessEqual(int(d.max()), tol, f"{int((d > tol).sum())} values differ by more than {tol}")


@unittest.skipIf(pygame is None, "pygame is not installed")
class Sprites(unittest.TestCase):
    """Each kind of shape, kept and drawn from its picture, over a busy background, against the usual way."""

    @classmethod
    def setUpClass(cls):
        T.load_screen()
        pygame.display.set_mode((240, 220))

    def cases(self):
        return [("circle", (50.3, 60.7, 1.6), (255, 240, 220, 140)), ("circle", (80.5, 90.5, 2.2), (255, 255, 255, 200)),
                ("circle", (40, 40, 6), (30, 200, 100)), ("rect", (10.5, 20.25, 30, 12, 4), (100, 120, 250, 90)),
                ("rect", (120, 20, 60, 30, 10), (240, 240, 240)), ("rectw", (130, 60, 60, 30, 8, 2), (200, 160, 40)),
                ("ellipse", (120.2, 130.6, 9, 5), (250, 90, 40, 170)), ("line", (20, 150, 90, 170, 2.5), (200, 200, 40, 150)),
                ("arc", (150, 50, 9, 0.6, 6.0, 2.5), (180, 180, 190)), ("poly", [(150.5, 150), (170, 160.3), (155, 185.7)],
                                                                        (60, 60, 200, 128)),
                ("rects", [(10, 190, 14, 14), (30.5, 190, 14, 14), (51, 190.5, 14, 14)], (90, 200, 120, 110))]

    def draw(self, cv, kind, a, col):
        if kind == "circle":
            cv.circle(a[0], a[1], a[2], col)
        elif kind == "rect":
            cv.rect(a[0], a[1], a[2], a[3], col, r=a[4])
        elif kind == "rectw":
            cv.rect(a[0], a[1], a[2], a[3], col, r=a[4], width=a[5])
        elif kind == "ellipse":
            cv.ellipse(a[0], a[1], a[2], a[3], col)
        elif kind == "line":
            cv.line(a[0], a[1], a[2], a[3], col, a[4])
        elif kind == "arc":
            cv.arc(a[0], a[1], a[2], a[3], a[4], col, a[5])
        elif kind == "poly":
            cv.polygon(a, col)
        elif kind == "rects":
            cv.rects(a, col, r=3)

    def test_the_same_pixels_as_the_usual_way(self):
        from ui import canvas
        scr = pygame.display.get_surface()
        rnd = random.Random(3)
        bg = pygame.Surface(scr.get_size(), 0, scr)
        for _ in range(500):
            bg.fill((rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)),
                    (rnd.randrange(240), rnd.randrange(220), 9, 9))
        for mirror in (False, True):
            for kind, a, col in self.cases():
                with self.subTest(kind=kind, args=a, mirror=mirror):
                    out = []
                    for fast in (False, True):
                        cv = canvas.Canvas(pygame, scr, canvas.Fonts(pygame, T.font_dir()))
                        cv.rtl = mirror
                        with mock.patch.object(canvas.Canvas, "FAST", fast):
                            for _ in range(3):              # kept from the second time, drawn from it the third
                                scr.blit(bg, (0, 0))
                                cv.builds = cv.BUILDS
                                self.draw(cv, kind, a, col)
                            if fast:
                                self.assertTrue(cv._sprites, "the shape was kept")
                        out.append(pygame.surfarray.array3d(scr))
                    near(self, out[0], out[1])

    def test_a_shape_on_half_pixels_in_batches_of_other_corners(self):
        """A rounded box on half pixels, one of a batch whose corner falls on an even pixel and then on an odd one:
        each time the same pixels as the usual way (round() to even counts from the corner)."""
        from ui import canvas
        scr = pygame.display.get_surface()
        bg = pygame.Surface(scr.get_size(), 0, scr)
        bg.fill((60, 70, 80))
        box = (60.25, 40, 14.75, 22)
        frames = [[(10, 100, 14, 14), box]] * 3 + [[(11, 101, 14, 14), box]] * 3 + [[(10, 100, 14, 14), box]] * 2
        out = []
        for kept in (False, True):
            cv = canvas.Canvas(pygame, scr, canvas.Fonts(pygame, T.font_dir()))
            if not kept:
                cv._sprite = lambda *a: False            # the usual way, for every shape
            shots = []
            if True:
                for batch in frames:
                    scr.blit(bg, (0, 0))
                    cv.builds = cv.BUILDS
                    cv.rects(batch, (128, 128, 128, 64), r=3)
                    shots.append(pygame.surfarray.array3d(scr))
            out.append(shots)
        for i, (a, b) in enumerate(zip(*out)):
            with self.subTest(frame=i):
                near(self, a, b)

    def test_a_shape_seen_once_is_not_kept(self):
        from ui import canvas
        scr = pygame.display.get_surface()
        cv = canvas.Canvas(pygame, scr, canvas.Fonts(pygame, T.font_dir()))
        cv.rect(10, 10, 40, 20, (200, 100, 50), r=6)
        self.assertFalse(cv._sprites)

    def test_few_made_in_one_frame(self):
        from ui import canvas
        scr = pygame.display.get_surface()
        cv = canvas.Canvas(pygame, scr, canvas.Fonts(pygame, T.font_dir()))
        boxes = [(5 + i * 11, 5, 4 + i, 9) for i in range(12)]      # all different shapes
        made = []
        real = cv._make_sprite
        with mock.patch.object(cv, "_make_sprite", side_effect=lambda *a: made.append(1) or real(*a)):
            for frame in range(2):
                cv.builds = cv.BUILDS
                for b in boxes:
                    cv.rect(*b, (200, 100, 50), r=3)
        self.assertEqual(len(made), canvas.Canvas.BUILDS, "seen once in the first frame, a few made in the second")

    def test_the_comparison_minutes_draw_the_usual_way(self):
        from ui import canvas
        scr = pygame.display.get_surface()
        cv = canvas.Canvas(pygame, scr, canvas.Fonts(pygame, T.font_dir()))
        for _ in range(3):
            cv.rect(10, 10, 40, 20, (200, 100, 50), r=6)
        self.assertTrue(cv._sprites)
        with mock.patch.object(canvas.Canvas, "FAST", False), mock.patch.object(cv, "_make_sprite") as make:
            key = cv._rect_pts(10, 10, 40, 20, 6, 0)[1]
            self.assertFalse(cv._quick(key, (200, 100, 50)))
            cv.rect(10, 10, 40, 20, (200, 100, 50), r=6)
            make.assert_not_called()

    def test_not_kept_while_a_layer_is_drawn(self):
        from ui import canvas
        scr = pygame.display.get_surface()
        cv = canvas.Canvas(pygame, scr, canvas.Fonts(pygame, T.font_dir()))
        cv.rec = []
        for _ in range(3):
            cv.rect(10, 10, 40, 20, (200, 100, 50, 120), r=6)
        self.assertFalse(cv._sprites)
        self.assertEqual(len(cv.rec), 3, "every shape is still recorded for the stars under it")


@unittest.skipIf(pygame is None, "pygame is not installed")
class Lesson(unittest.TestCase):
    """The anime theme's lesson: the girl over the room with its veil and the page, made once."""

    @classmethod
    def setUpClass(cls):
        cls.mod = T.load_screen()

    def setUp(self):
        self.app = T.make_app(self.mod, (800, 480), "he")
        self.app.screen.settings["theme"] = "anime"
        if hasattr(self.app, "set_theme"):
            self.app.set_theme("anime")
        self.an = self.app.anime
        if not self.an.drawn():
            self.skipTest("the anime pictures are not here")
        self.app.go("free")
        self.app.screen.engine.state.update(mode="wait", midi=[60, 62, 64, 65, 67], expect=1, show=True, total=5, pos=1)
        self.app._scene = "lesson"

    def usual(self, when, n0, n1, a):
        from ui import anime as A
        cv, an = self.app.cv, self.an
        sw, sh = cv.surf.get_size()
        tint = None if when == "day" else when
        veil = (8, 10, 24, 132) if when != "day" else (255, 248, 240, 104)
        cv.surf.fill((50, 60, 70))
        A.blit_cover(cv, an.pics.cover("g08_" + (n0 if a < 1 else n1), sw, sh, 1.0, tint=tint), 0.6, 0.35)
        if a < 1 and n0 != n1:
            A.blit_cover(cv, an.pics.cover("g08_" + n1, sw, sh, 1.0, tint=tint), 0.6, 0.35, a)
        with cv.physical():
            cv.rect(cv.vx, cv.vy, cv.vw, cv.vh, veil)
        return pygame.surfarray.array3d(cv.surf)

    def test_her_drawings_the_same_pixels(self):
        from ui import anime as A
        cv, an = self.app.cv, self.an
        names = [n for n in ("base",) + an.GIRL_DRAWINGS if an.pics.path("g08_" + n)]
        pairs = [(a, b, f) for a, b, f in (("base", "half", 0.5), ("relaxed", "closed", 1.0), ("half", "down", 0.3))
                 if a in names and b in names]
        for when in ("day", "night"):
            with mock.patch.object(A, "period", lambda *a, w=when: w):
                an._veiled, an._veiled_warm = OrderedDict(), {}
                for warm in (False, True):
                    if warm:                                    # the fades measured: only the face is blended
                        an.pics._warming = None
                        an.warm_lesson()
                        an.pics._warming.join()
                    for n0, n1, f in pairs:
                        with self.subTest(when=when, warm=warm, pair=(n0, n1, f)):
                            want = self.usual(when, n0, n1, f)
                            cv.surf.fill((0, 0, 0))
                            kept = {k[0] for k in an._veiled}
                            drawn = an.live_room(cv, "lesson", (n0, n1, f))
                            if not warm and (not drawn or (f < 1 and "g08_" + n1 not in kept)):
                                # not made ahead yet: nothing is made in the middle of a frame (veiled, wait=False,
                                # build 170): the kept room shows until warm_lesson has her drawings, and a fade
                                # whose second drawing is not made yet shows the first alone (the manga page hid
                                # that on her face before it was removed, 18.11.2026)
                                continue
                            self.assertTrue(drawn)
                            near(self, pygame.surfarray.array3d(cv.surf), want, tol=1)

    def test_nothing_made_ahead_in_another_theme(self):
        """The reactions are followed after a switch away from the anime theme too: nothing is made ahead there."""
        self.app.screen.settings["theme"] = "sky"
        self.app.st["theme"] = "sky"
        self.an.pics._warming = None
        self.an.warm_lesson()
        self.assertIsNone(self.an.pics._warming)

    def test_warm_makes_her_drawings_ahead(self):
        self.an.pics._warming = None
        self.an.warm_lesson()
        self.an.pics._warming.join()
        self.assertTrue(self.an._veiled_warm, "her drawings over the room are ready before she shows them")
        self.assertTrue(any(k[0] == "g08_half" for k in self.an.pics.diff))


@unittest.skipIf(pygame is None, "pygame is not installed")
class Backdrop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = T.load_screen()

    def setUp(self):
        self.app = T.make_app(self.mod, (800, 480), "en")

    def test_a_touch_keeps_the_background(self):
        app = self.app
        app.go("free")
        for _ in range(3):
            app.draw()
        before = dict(app._backdrops)
        self.assertTrue(before)
        app.layer_dirty(backdrop=False)
        self.assertEqual(app._backdrops, before)
        self.assertEqual(app._layers, {})
        app.layer_dirty()
        self.assertEqual(app._backdrops, {})

    def test_backgrounds_kept_per_screen_and_bounded(self):
        app = self.app
        for v in ("free", "songs", "settings", "free", "songs"):
            app.go(v)
            app.draw()
        self.assertLessEqual(len(app._backdrops), app.BACKDROPS_KEPT)
        scenes = {k[2] for k in app._backdrops}
        self.assertIn("free", scenes)
        self.assertIn("songs", scenes)

    def test_the_rest_layer_follows_what_it_shows(self):
        """What the rest screen's still layer shows is in its key: a change is drawn on the next frame, without
        waiting for the layer's age (a minute on a slower Pi) or for a touch."""
        app = self.app
        app.go("rest")
        app.st["sleep"] = 0
        for _ in range(2):
            app.draw()
        layer = dict(app._layers)
        self.assertTrue(layer, "the rest screen draws its still layer")
        app.draw()
        self.assertEqual(app._layers, layer, "nothing changed: the same layer")
        changes = [lambda: app.screen.engine.overview.setdefault("stats", {}).update(streak=7),
                   lambda: app.screen.engine.overview["stats"].update(week_minutes=42),
                   lambda: setattr(app, "checks", [mock.Mock(level=2, detail_he="בעיה", detail_en="problem")]),
                   lambda: setattr(app, "update", ("1.0.1",))]
        for change in changes:
            with self.subTest(change=change):
                before = list(app._layers.values())[0]["key"]
                change()
                app.draw()
                self.assertNotEqual(list(app._layers.values())[0]["key"], before)

    def test_a_new_sky_of_the_same_city_keeps_the_layers(self):
        """The sky is worked out again every 2 s (loop_sky), a new object each time: the kept layers stay."""
        import copy
        app = self.app
        app.go("rest")
        app.st["sleep"] = 0
        for _ in range(2):
            app.draw()
        if app.sky_st is None:
            self.skipTest("no sky here")
        layer = dict(app._layers)
        app.sky_st = copy.copy(app.sky_st)
        app.draw()
        self.assertEqual(app._layers, layer)

    def test_the_stars_move_with_the_sky_over_the_kept_layer(self):
        """Every new sky (every 2 s) places the stars again without drawing the layer again: the same sky gives the
        same stars as drawing the layer did, a sky a few minutes on moves them, and the layer itself stays."""
        import copy
        app = self.app
        for theme in ("sky", "anime"):
            with self.subTest(theme=theme):
                app.screen.settings["theme"] = theme
                app.st["theme"] = theme
                if hasattr(app, "set_theme"):
                    app.set_theme(theme)
                app.go("rest")
                app.st["sleep"] = 0
                app.now_ms = lambda: 1_800_000_000_000 + 18 * 3600 * 1000      # 04:00 in Israel: stars out
                app.sky_st = app.compute_sky()
                for _ in range(2):
                    app.draw()
                L = list(app._layers.values())[0]
                built = list(L["stars"])
                if not built:
                    self.skipTest("no stars at this hour here")
                surf = L["surf"]
                app.sky_st = copy.copy(app.sky_st)          # the same sky, worked out again
                app.draw()
                self.assertEqual(app.live_stars(L), built, "the same sky: the same stars")
                app.now_ms = lambda: 1_800_000_000_000 + 18 * 3600 * 1000 + 20 * 60 * 1000
                app.sky_st = app.compute_sky()
                app.live_stars(L)
                self.assertIs(list(app._layers.values())[0]["surf"], surf)
                self.assertNotEqual(L["stars"], built, "twenty minutes on, the stars have moved")
                del app.now_ms

    def test_a_slow_pi_keeps_the_layers_a_minute(self):
        app = self.app
        app._low = True
        self.assertEqual(app.layer_max_age(), app.LAYER_MAX_AGE_LOW)
        app._low = False
        self.assertEqual(app.layer_max_age(), app.LAYER_MAX_AGE)


if __name__ == "__main__":
    unittest.main()
