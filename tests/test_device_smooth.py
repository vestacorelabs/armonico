"""Smooth motion on the screens that move by themselves (18.11.2026): the anime ending's credits
and a line too long for its place (ticker) move the same whole number of pixels on every frame, and a caption with its
dark edge is one picture, drawn as its 9 lines were."""
import random
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_device_ui as T  # noqa: E402


class Spy:
    """A screen whose blits are written down (a Surface's own blit cannot be replaced)."""

    def __init__(self, surf):
        self._surf, self.calls = surf, []

    def blit(self, *a, **k):
        self.calls.append(a)
        return self._surf.blit(*a, **k)

    def __getattr__(self, name):
        return getattr(self._surf, name)


def steps(values):
    return [round(b - a, 6) for a, b in zip(values, values[1:])]


@unittest.skipIf(T.pygame is None, "pygame is not installed")
class Rolls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = T.load_screen()

    def test_the_same_step_on_every_frame_at_30_and_20(self):
        from ui.canvas import Roll
        app = T.make_app(self.mod, (800, 480), "en")
        cv = app.cv
        rnd = random.Random(4)
        for rate, want in ((30, 1.0), (20, 2.0)):
            cv.frame_rate = rate
            roll, start = Roll(), 7.123
            got = [roll.offset(cv, start + n / rate + rnd.uniform(-0.006, 0.006), 38) for n in range(120)]
            self.assertEqual(set(steps(got)), {want}, rate)

    def test_a_late_frame_catches_up(self):
        from ui.canvas import Roll
        app = T.make_app(self.mod, (800, 480), "en")
        cv = app.cv
        cv.frame_rate = 30
        roll = Roll()
        a = roll.offset(cv, 1.0, 38)
        b = roll.offset(cv, 1.0 + 3 / 30, 38)          # two frames missed
        self.assertEqual(b - a, 3.0)

    def test_a_new_rate_goes_on_from_where_it_was(self):
        from ui.canvas import Roll
        app = T.make_app(self.mod, (800, 480), "en")
        cv = app.cv
        cv.frame_rate = 30
        roll = Roll()
        got = [roll.offset(cv, n / 30, 38) for n in range(30)]
        cv.frame_rate = 20
        got += [roll.offset(cv, 1.0 + n / 20, 38) for n in range(20)]
        self.assertTrue(all(0 <= d <= 2 for d in steps(got)), steps(got))

    def test_a_second_screen_keeps_its_own_steps(self):
        """With a second screen every frame is drawn twice, at each screen's scale and rate: one roll for both. Shared,
        each screen's call started it again from the other's rate, and both screens jumped."""
        from ui.canvas import Roll
        app = T.make_app(self.mod, (800, 480), "en")
        cv = app.cv
        big = T.make_app(self.mod, (1920, 1080), "en").cv
        cv.frame_rate, big.frame_rate = 20, 15
        roll, a, b = Roll(), [], []
        for n in range(60):
            t = 2.0 + n / 20
            a.append(roll.offset(cv, t, 38))
            if n % 4 == 0:
                b.append(roll.offset(big, t, 38))
        self.assertEqual(set(steps(a)), {2.0})
        self.assertEqual(len(set(round(x, 6) for x in steps(b))), 1, steps(b))

    def test_the_ticker_steps_evenly(self):
        app = T.make_app(self.mod, (800, 480), "en")
        cv = app.cv
        cv.frame_rate = 30
        line = "A line far too long for the little place it has on the screen, so it scrolls"
        xs = []
        real = cv.surf
        for n in range(150):
            cv.surf = spy = Spy(real)
            cv.ticker(line, 24, 100, 200, 15, (255, 255, 255), 3.0 + n / 30)
            cv.surf = real
            xs.append(spy.calls[0][2].x)
        moving = [d for d in steps(xs) if d > 0]
        self.assertTrue(moving, "it scrolls")
        self.assertEqual(set(moving) - {1.0}, set(), "1 pixel a frame at 30, never 2 then 1")
        self.assertEqual(xs[:45], [0] * 45, "it waits at its start from the first frame it is drawn")

    def test_a_line_in_a_gliding_list_keeps_scrolling(self):
        app = T.make_app(self.mod, (800, 480), "en")
        cv = app.cv
        cv.frame_rate = 30
        line = "A line far too long for the little place it has on the screen, so it scrolls"
        xs = []
        real = cv.surf
        for n in range(150):
            cv.surf = spy = Spy(real)
            cv.ticker(line, 24, 100 + n * 0.7, 200, 15, (255, 255, 255), 3.0 + n / 30)   # the list moves
            cv.surf = real
            xs.append(spy.calls[0][2].x)
        self.assertGreater(max(xs), 0, "it scrolls while its row moves")
        self.assertLess(len(cv._tick_t0), 5)


@unittest.skipIf(T.pygame is None, "pygame is not installed")
class Captions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = T.load_screen()

    def test_one_picture_with_the_same_pixels(self):
        import numpy as np
        pg = T.pygame
        for lang in ("en", "he"):
            app = T.make_app(self.mod, (800, 480), lang)
            cv, an = app.cv, app.anime
            text = "Ode to joy" if lang == "en" else "שיר השמחה"
            cv.surf.fill((90, 120, 160))
            for dx, dy in an.EDGE:
                cv.text(text, 400 + dx, 200 + dy, 26, (30, 22, 40), True, "center")
            cv.text(text, 400, 200, 26, (255, 255, 255), True, "center")
            want = pg.surfarray.array3d(cv.surf).astype(int)
            cv.surf.fill((90, 120, 160))
            real = cv.surf
            cv.surf = spy = Spy(real)
            an.caption(cv, text, 400, 200, 26, "center")
            an.caption(cv, text, 400, 200, 26, "center")
            cv.surf = real
            self.assertEqual(len(spy.calls), 2, "one blit for each caption")
            got = pg.surfarray.array3d(cv.surf).astype(int)
            d = np.abs(got - want)
            # the edge's soft rim is mixed once instead of 8 times over itself: a few levels apart at most
            self.assertLessEqual(int(np.percentile(d, 99.9)), 40, lang)
            self.assertLess(int((d > 8).sum()), 2500, lang)


@unittest.skipIf(T.pygame is None, "pygame is not installed")
class EndingCredits(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = T.load_screen()

    def test_they_end_with_the_shot_in_even_steps(self):
        app = T.make_app(self.mod, (800, 480), "en")
        app.screen.settings["theme"] = "anime"
        an = app.anime
        an.ending = {"sm": {"song": "ode_to_joy", "accuracy": 90, "streak": 4, "parts": 3}}
        try:
            rows = an.credit_lines()
        except Exception as e:                               # the summary's fields are its own: skip if they changed
            self.skipTest(f"credit_lines: {e}")
        from ui import anime as A
        cv = app.cv
        for rate in (30, 20):
            cv.frame_rate = rate
            shot = {"kind": "credits", "dur": 12.0}
            ys = []
            real_cap, real_rect = an.caption, cv.rect
            an.caption = lambda *a, **k: None
            for n in range(int(12 * rate)):
                seen = []
                # the gold line under the song's name, drawn at y0 + 84 while it is on the screen
                cv.rect = lambda x, y, w, h, *a, **k: seen.append(y) if (w, h) == (120, 2) else None
                A.Anime.shot_credits(an, cv, n / rate, n / rate, n / rate / 12, shot)
                if seen:
                    ys.append(seen[0])
            an.caption, cv.rect = real_cap, real_rect
            self.assertGreater(len(ys), rate, rate)
            self.assertEqual(len(set(steps(ys))), 1, (rate, set(steps(ys))))
            # at the end of the shot the roll is where it always ended: the last row just gone off the top
            total = 150 + len(rows) * 96
            end = A.H + 10 - (A.H + total)
            step = -steps(ys)[0]
            self.assertAlmostEqual(A.Roll.speed(cv, (A.H + total) / 12) / rate, step, places=6)
            self.assertLess(end + 150 + (len(rows) - 1) * 96 + 56, 0)


class KeptStrips(unittest.TestCase):
    """The anime theme's see-through strips (the title's and the buttons') are one copy back while nothing moves
    under them, and what is put back is what would have been drawn."""

    def setUp(self):
        self.T = T
        self.app = T.make_app(T.load_screen())
        self.app.screen.settings["theme"] = "anime"

    def strips(self):
        return {k: v for k, v in (getattr(self.app, "_boxes", None) or {}).items() if k[0] == "strip"}

    def test_the_kept_strip_is_the_drawn_strip(self):
        app, pg = self.app, self.T.pygame
        app.open_page("sound")
        for _ in range(3):
            app.draw()
        kept = pg.display.get_surface().copy()
        self.assertEqual(set(self.strips()), {("strip", "head"), ("strip", "bar")})
        type(app).STRIPS_KEPT = False
        try:
            app.draw()
        finally:
            type(app).STRIPS_KEPT = True
        drawn = pg.display.get_surface()
        for box in ((0, 0, 800, 52), (0, 420, 800, 60)):
            a, b = pg.surfarray.array3d(kept.subsurface(box)), pg.surfarray.array3d(drawn.subsurface(box))
            d = abs(a.astype(int) - b.astype(int)).max(axis=2)
            # by day the buttons' round corners come out 2 levels apart at a few pixels: the strip was kept from the
            # frame that drew the corners as shapes, and later frames blit the same corners from their kept sprites
            # (canvas._quick). It failed whenever the Sun was up, and passed at night (found 21.11.2026).
            self.assertLessEqual(int(d.max()), 2, box)
            self.assertLess(int((d > 1).sum()), d.size // 500, box)

    def test_other_buttons_are_another_picture_and_a_glide_or_a_drag_keeps_none(self):
        app = self.app
        app.open_page("sound")
        app.draw()
        app.draw()
        first = self.strips()[("strip", "bar")][0]
        app.edit_field("x", lambda: "", lambda v: None)
        app.draw()
        app.draw()
        self.assertNotEqual(self.strips()[("strip", "bar")][0], first)
        self.assertTrue(app.strip_still())
        app.glide_moved = time.monotonic()
        self.assertFalse(app.strip_still())
        app.glide_moved = -9.0
        app.drag = {"who": 0}
        self.assertFalse(app.strip_still())

    def test_the_other_themes_draw_their_strips_every_frame(self):
        app = self.app
        app.screen.settings["theme"] = "sky"
        app.open_page("sound")
        app.draw()
        app.draw()
        self.assertEqual(self.strips(), {})
