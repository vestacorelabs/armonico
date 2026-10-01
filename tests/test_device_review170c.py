"""Build 170, third round: the 4-hour load tests of a Pi 3 and a Pi 4, and what was asked after them.

The brightness as the eye sees it; a lesson counted down on the screen with no clicks, its stop a small pill in the
corner and the keys down in the bar's room; the anime's pictures still and its "next time" a quick sweep; the game's
windows a little wider; the game's figure, the songs' cards and the settings' cards kept as their own pixels; big
opaque shapes kept as an opaque inside and see-through edges; the screen shown through the GPU with only what changed
sent; the screen recording's picture on idle time; the load test matching a key heard in another octave.
"""
import ctypes
import os
import random
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
try:
    from test_device_ui import load_screen, make_app, pygame
except Exception:                                   # pragma: no cover
    pygame = None
from test_device_game import GAME, SONG, Clock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lessons"))


def frame(app):
    return pygame.surfarray.array3d(app.cv.surf).copy()


class CountIn(unittest.TestCase):
    """On the device the clicks are off unless chosen on its screen: the 4 saved with every setting before were
    never a choice. Elsewhere (the browser) there are none (the count-in went)."""

    def test_the_device_ignores_a_count_it_never_chose(self):
        import piano_game as game
        with mock.patch.object(game, "IS_DEVICE", True):
            out = {"count_in": 0}
            game.lesson_prefs({"count_in": 4}, out)
            self.assertEqual(out["count_in"], 0)
            out = {}
            game.lesson_prefs({"count_in": 3}, out, fresh=True)
            self.assertEqual(out, {"count_in": 3, "count_chosen": True})
            out = {"count_in": 0}
            game.lesson_prefs({"count_in": 3, "count_chosen": True}, out)
            self.assertEqual(out["count_in"], 3)
        out = {"count_in": 4}
        game.lesson_prefs({"count_in": 4}, out)
        self.assertEqual(out, {})                        # the browser has no clicks, also an old saved count

    def test_the_engine_waits_for_the_count_down_before_its_first_sound(self):
        text = (ROOT / "lessons" / "piano_game.py").read_text()
        self.assertIn('LESSON_READY_AT[0] = time.time() + ready if ready else 0.0', text)
        self.assertIn("while time.time() < LESSON_READY_AT[0] and not LESSON_CANCEL.is_set():", text)
        # the wait is before the lesson is on (its mode): the screen counts down over it until then
        self.assertLess(text.index("while time.time() < LESSON_READY_AT[0]"), text.index('self.status("lesson", song)'))


@unittest.skipIf(pygame is None, "pygame is not installed")
class LessonScreen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_screen()

    LESSON = dict(mode="wait", midi=[60, 62, 64, 65, 67], expect=1, show=True, total=6, pos=2, song="ode_to_joy")

    def test_the_count_down_shows_while_the_lesson_is_asked_for_and_its_stop_cancels(self):
        for lang in ("en", "he"):
            app = make_app(self.mod, lang=lang)
            s = app.screen
            s.lesson_request_pending, s.lesson_request_at, s.lesson_request_song = True, time.monotonic(), "ode_to_joy"
            with mock.patch.object(app, "view_countdown", wraps=app.view_countdown) as cd:
                app.draw()
                cd.assert_called_once()
            self.assertEqual([b[0] for b in app.bar_items], ["■"])
            app.bar_items[0][2]()
            s.engine.post.assert_any_call("/lessonstop")
            self.assertFalse(s.lesson_request_pending)

    def test_no_bar_in_a_lesson_the_stop_in_the_corner_and_the_keys_lower(self):
        from ui.widgets import BAR
        for lang in ("en", "he"):
            for theme in ("classic", "anime"):
                app = make_app(self.mod, lang=lang)
                app.screen.settings["theme"] = theme
                app.screen.engine.state.update(self.LESSON)
                app.draw()
                self.assertEqual(app.bar_items[0][0], "■")
                self.assertEqual(app.bar_rects, [])
                # the stop's touch area is in a top corner, the side it mirrors to
                stop = [h for h in app.hits if h[1] < 50 and h[4] == app.leave_lesson]
                self.assertEqual(len(stop), 1, (lang, theme))
                x = stop[0][0]
                self.assertTrue(x > 600 if lang == "en" else x < 200, (lang, theme, x))
                # the keys go down into the bar's room: they ended at 344 before
                low = max(r[2] + r[4] for r in app.key_rects)
                self.assertGreater(low, 344 + BAR - 10, (lang, theme))

    def test_the_stop_asks_first(self):
        app = make_app(self.mod)
        app.screen.engine.state.update(self.LESSON)
        app.draw()
        app.bar_items[0][2]()
        self.assertIsNotNone(app.confirm)


@unittest.skipIf(pygame is None, "pygame is not installed")
class Anime(unittest.TestCase):
    def test_the_pictures_hold_still(self):
        from ui import anime
        self.assertEqual({anime.pan(u) for u in (0.0, 0.3, 1.0)}, {0.5})
        src = (ROOT / "device" / "ui" / "anime.py").read_text()
        self.assertNotIn("0.2 + 0.15 * u", src)

    def test_next_time_sweeps_in_then_holds(self):
        mod = load_screen()
        for lang in ("en", "he"):
            app = make_app(mod, lang=lang)
            app.screen.settings["theme"] = "anime"
            app.draw()
            an = app.anime
            an.start_ending({"song": "ode_to_joy", "learned": 3, "total": 8, "score": 72})
            sh = next(x for x in an.scene["shots"] if x["kind"] == "next")
            for lt in (0.1, 1.0, 2.5):
                with mock.patch.object(app.cv, "polygon", wraps=app.cv.polygon) as poly:
                    an.shot_next(app.cv, app.t(), lt, lt / sh["dur"], sh)
                    self.assertEqual(poly.call_count, 1)       # the band


@unittest.skipIf(pygame is None, "pygame is not installed")
class GameWindows(unittest.TestCase):
    def setUp(self):
        mod = load_screen()
        self.app = make_app(mod, (800, 480), "he")
        self.app.clock = Clock()
        self.app.t = self.app.clock
        self.app.screen.pub = mock.Mock()
        self.app.go("game")
        self.app.game_loading, self.app.game_song = False, dict(SONG)

    def test_a_key_a_tenth_of_a_second_out_is_perfect(self):
        a = self.app
        a.game_start(a.clock.now, song=a.game_song)
        g = a.game
        end = a.clock.now + g["obs"][0]["at"] - g["clock"] + GAME.SEEN_LATE - 0.11
        while a.clock.now < end:
            a.clock.now += 0.01
            a.game_tick(a.clock.now)
        a.game_key(4, a.clock.now)
        self.assertEqual(a.game["words"][-1][1], a.tr("g.perfect"))


@unittest.skipIf(pygame is None, "pygame is not installed")
class KeptPixels(unittest.TestCase):
    """What is kept as its pixels draws the same as drawing it again."""

    @classmethod
    def setUpClass(cls):
        cls.mod = load_screen()

    def app(self, view, lang="he", theme="classic"):
        app = make_app(self.mod, lang=lang)
        app.screen.settings["theme"] = theme
        app.screen.settings["character"] = "grand"
        app.screen.pub = lambda *a, **k: None
        clock = Clock()
        app.t = clock
        app.now_ms = lambda: 1_700_000_000_000
        app.sky.twinkle = lambda *a, **k: None if hasattr(app.sky, "twinkle") else None
        if view == "game":
            app.go("game")
            app.game_loading, app.game_song = False, dict(SONG)
        elif view == "songs":
            app.screen.engine.overview["songs"] = [{"name": f"song_{i}", "total": 8, "learned": i % 8, "secs": 90 + i,
                                                    "last": 1} for i in range(9)]
            app.go("songs")
        elif view == "settings":
            app.open_page("top")
        return app, clock

    def test_kept_and_drawn_again_are_the_same_pixels(self):
        from ui import canvas
        for view in ("game", "songs", "settings"):
            for lang in ("en", "he"):
                app, clock = self.app(view, lang)
                for _ in range(6):                           # the kept background and the kept boxes are made
                    clock.now += 1 / 30
                    app.draw()
                kept = frame(app)
                app.__dict__.pop("_boxes", None)
                app._fig_kept = None
                app.draw()                                   # the same moment, everything drawn again
                again = frame(app)
                import numpy as np
                d = np.abs(kept.astype(int) - again.astype(int)).max(axis=2)
                # a star that twinkles under a kept box may differ: a few pixels at most
                self.assertLess(int((d > 2).sum()), 60, (view, lang))

    def test_the_figure_is_drawn_every_frame_while_it_turns(self):
        app, clock = self.app("game")
        app.char.spin_t = clock.now
        self.assertIsNone(app.char.still_key(clock.now + 0.2, "grand"))
        self.assertIsNotNone(app.char.still_key(clock.now + 5, "grand"))

    def test_a_big_opaque_shape_is_split_and_the_same(self):
        from ui import canvas
        app = make_app(self.mod)
        cv = app.cv
        scr = cv.surf
        rnd = random.Random(7)
        for _ in range(300):
            scr.fill((rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)),
                     (rnd.randrange(800), rnd.randrange(480), 13, 11))
        bg = scr.copy()
        import numpy as np
        for (x, y, w, h, r) in ((40.5, 60.25, 300, 120, 14), (400, 200, 200, 90, 9)):
            out = []
            for split in (False, True):
                cv._sprites.clear()
                cv._sprite_at.clear()
                cv._sprite_seen.clear()
                cv._sprites_px = 0
                with mock.patch.object(canvas.Canvas, "SPLIT", split):
                    for _ in range(3):                       # seen, made, blitted
                        scr.blit(bg, (0, 0))
                        cv.builds = 5
                        cv.rect(x, y, w, h, (230, 236, 248), r=r)
                    out.append(pygame.surfarray.array3d(scr).astype(int))
                if split:
                    self.assertTrue(any(type(v) is list for v in cv._sprites.values()))
            self.assertLessEqual(int(np.abs(out[0] - out[1]).max()), 0)


class Gpu(unittest.TestCase):
    """The screen through the GPU: what is sent makes the texture the frame, frame after frame, whatever changed."""

    @unittest.skipIf(pygame is None, "pygame is not installed")
    def test_what_is_sent_is_always_the_whole_frame(self):
        import numpy as np
        sys.path.insert(0, str(ROOT / "device"))
        from ui import gpu as G
        surf = pygame.Surface((800, 480), 0, 32)

        class Fake:
            def __init__(s):
                s.tex = np.zeros((480, 800), np.uint32)

            def SDL_UpdateTexture(s, tex, rect, ptr, pitch):
                if rect is None:
                    x, y, w, h = 0, 0, 800, 480
                else:
                    r = rect._obj
                    x, y, w, h = r.x, r.y, r.w, r.h
                for row in range(h):
                    buf = (ctypes.c_uint32 * w).from_address(ptr.value + row * pitch)
                    s.tex[y + row, x:x + w] = np.frombuffer(buf, np.uint32)
                return 0

            SDL_SetTextureColorMod = SDL_RenderCopy = lambda s, *a: 0
            SDL_RenderPresent = lambda s, *a: None
            SDL_GetError = lambda s: b""

        g = object.__new__(G.GpuScreen)
        g.np, g.sdl, g.tex, g.size, g.prev, g.rest, g.mod, g.sent, g.total, g.ren, g.log = \
            np, Fake(), 1, (800, 480), None, 0, None, 0, 0, 1, print
        g._follow = lambda: None
        rnd = random.Random(4)
        for n in range(160):
            for _ in range(rnd.choice([0, 1, 3, 10]) if n % 40 else 300):
                surf.fill((rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)),
                          (rnd.randrange(800), rnd.randrange(480), rnd.randrange(1, 90), rnd.randrange(1, 60)))
            g.present(surf, 1.0)
            want = pygame.surfarray.array2d(surf).T
            self.assertTrue(np.array_equal(g.sdl.tex, want), n)
        self.assertLess(g.share(), 80)                    # most frames sent only a part

    @unittest.skipIf(pygame is None, "pygame is not installed")
    def test_not_on_kms_the_usual_flip(self):
        mod = load_screen()
        app = make_app(mod)
        with mock.patch.object(app.pg.display, "flip") as flip:
            app.present_frame()
            flip.assert_called_once()
        self.assertIsNone(app.gpu_screen())
        with mock.patch.dict(os.environ, {"ARMONICO_GPU": "0"}):
            from ui import gpu
            self.assertFalse(gpu.wanted(app.pg))

    @unittest.skipIf(pygame is None, "pygame is not installed")
    def test_a_failure_goes_back_to_the_flip_for_good(self):
        mod = load_screen()
        app = make_app(mod)
        bad = mock.Mock()
        bad.present.side_effect = RuntimeError("no")
        app._gpu = bad
        with mock.patch.object(app.pg.display, "flip") as flip:
            app.present_frame()
            app.present_frame()
            self.assertEqual(flip.call_count, 2)
        self.assertIsNone(app.gpu_screen())
        bad.close.assert_called_once()

    @unittest.skipIf(pygame is None, "pygame is not installed")
    def test_the_darkening_is_the_gpus_when_it_shows_the_screen(self):
        mod = load_screen()
        app = make_app(mod)
        app.boot_at = -100
        app.dim = 0.5
        app._gpu = mock.Mock()
        with mock.patch.object(app, "gamma_dim") as gd:
            app.finish_frame()
            gd.assert_not_called()
        self.assertAlmostEqual(app.gpu_mult(), 0.5)


class Recording(unittest.TestCase):
    @unittest.skipUnless(sys.platform.startswith("linux") and hasattr(os, "SCHED_IDLE"), "Linux SCHED_IDLE")
    def test_the_pictures_ffmpeg_runs_on_idle_time(self):
        sys.path.insert(0, str(ROOT / "device"))
        from ui import recorder as R
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(5)"], preexec_fn=R._child(10, idle=True))
        try:
            self.assertEqual(os.sched_getscheduler(p.pid), os.SCHED_IDLE)
        finally:
            p.kill()
            p.wait()


class Soak(unittest.TestCase):
    def test_a_key_heard_in_another_octave_is_not_lost(self):
        text = (ROOT / "device" / "soak.py").read_text()
        self.assertIn("same = [n for n, qq in self.pending.items() if qq and n % 12 == note % 12]", text)

    def test_the_minute_line_says_the_gpu_and_the_caches(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("soak170c", str(ROOT / "device" / "soak.py"))
        S = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(S)
        line = ("Frames: 28.0 a second, drawing 20.1 ms, flip 3.2 ms (lesson, anime, 800x480, on time 90% late 9% "
                "very late 1%, kept text 812 sprites 4.2 MB stamps 1.0 MB boxes 6 anime 16, gpu 23%)")
        self.assertEqual(S.Monitor.GPU.search(line)[1], "23%")
        self.assertEqual(S.Monitor.KEPT.search(line).groups(), ("812", "4.2", "1.0", "6", "16"))


class Power(unittest.TestCase):
    """The load test's electricity: by component from the model, by program from its time on the processor."""

    def soak(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("soak170p", str(ROOT / "device" / "soak.py"))
        S = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(S)
        return S

    def test_by_component_and_by_program(self):
        S = self.soak()
        info = {"model": "Raspberry Pi 3 Model B Rev 1.2"}
        sysr = [{"t": str(5 * i), "cpu": "50"} for i in range(13)]            # 1 minute at 50% of the 4 cores
        procs = [dict({"t": str(5 * i), "kind": "cpu"}, **dict({g: "0" for g in S.GROUPS}, screen="100", device="100"))
                 for i in range(13)]
        slow = [{"t": "0", "backlight": "255/255/255", "poe_ma": ""}]
        net = [{"t": "0", "tx_kbs": "0", "rx_kbs": "0", "wifi_tx": "58.5"}]
        pw, progs, hours, measured, known = S.power_estimate(info, sysr, procs, slow, net, 4)
        self.assertTrue(known)
        r = pw[-1]
        self.assertAlmostEqual(r["board"], 1.4)
        self.assertAlmostEqual(r["cpu"], (3.7 - 1.4) * 0.5)                   # half of the way from rest to 400%
        self.assertAlmostEqual(r["screen"], S.PANEL_W + S.BACKLIGHT_W)        # the backlight full
        self.assertAlmostEqual(hours, 60 / 3600)
        # each program: its share of one core times what a core adds, over the minute
        self.assertAlmostEqual(progs["screen"], (3.7 - 1.4) / 4 * 60 / 3600)
        self.assertEqual(progs["screen"], progs["device"])
        self.assertEqual(measured, [])
        self.assertEqual(S.power_model("Raspberry Pi 3 Model B Plus Rev 1.3")[:2], (1.9, 5.1))
        self.assertFalse(S.power_model("Something else")[2])

    def test_the_report_has_the_lines_and_the_csv(self):
        text = (ROOT / "device" / "soak.py").read_text()
        for name in ("צריכת חשמל (הערכה)", "חשמל לפי רכיב", "חשמל של המעבד לפי תוכנה", "power.csv"):
            self.assertIn(name, text)


class GameBandSound(unittest.TestCase):
    """The game's band under the player: softer than the file's full touch, with the tune's second voice."""

    def test_softer_and_with_the_alto_and_never_the_tune(self):
        import importlib
        os.environ.setdefault("SONGS_DIR", str(ROOT / "setup" / "music"))
        game = importlib.import_module("piano_game")
        with mock.patch.object(game, "MIDI_DIR", ROOT / "setup" / "music"):
            song, notes, _r, starts, _s, shift = game.load_song("ode_to_joy")
            plan = game.GAME_BAND.plan("ode_to_joy", len(notes))
        self.assertTrue(plan)
        ons = [d for seg in plan["segs"] for _, d in seg if d[0] & 0xF0 == 0x90 and d[2]]
        self.assertGreater(len({d[0] & 15 for d in ons}), 1, "the bass and the alto")
        # the tune itself is never in the band: no note-on of a tune note's name at its start
        firsts = [d for _, d in plan["segs"][0] if d[0] & 0xF0 == 0x90 and d[2]]
        self.assertFalse(any((d[1] - notes[0]) % 12 == 0 and d[0] & 15 == 1 for d in firsts))
        self.assertEqual(game.GAME_BAND.soft(bytes([0x91, 60, 127]))[2], round(127 * game.GameBand.LEVEL))
        self.assertEqual(game.GAME_BAND.soft(bytes([0x81, 60, 0])), bytes([0x81, 60, 0]))

    def test_the_figure_moves_less(self):
        sys.path.insert(0, str(ROOT / "device"))
        from ui.characters import Character
        c = Character()
        c.move, c.move_t = "jump", 0.0
        o = c.pose(0.35, None)
        self.assertAlmostEqual(o["dy"], -34 * Character.MOTION, places=1)


class NextTeaser(unittest.TestCase):
    def test_what_the_next_part_brings(self):
        import importlib
        game = importlib.import_module("piano_game")
        notes = [60, 62, 64, 60, 67, 69, 72, 60]
        rhythm = [(0.4, 0.1)] * 4 + [(0.2, 0.05)] * 4
        groups = [[0, 1, 2, 3], [4, 5, 6, 7]]
        t = game.next_part_teaser(notes, rhythm, groups, 1)
        self.assertEqual((t["n"], t["notes"], t["leap"], t["quick"]), (2, [67, 69, 72, 60], 12, True))
        self.assertEqual(t["new"], [7, 9])                  # G and A: no part before had them (C again is not new)
        self.assertIsNone(game.next_part_teaser(notes, rhythm, groups, 2))

    @unittest.skipIf(pygame is None, "pygame is not installed")
    def test_the_preview_plays_and_shows_it(self):
        app = make_app(load_screen(), lang="he")
        app.screen.settings["theme"] = "anime"
        app.draw()
        an = app.anime
        an.start_ending({"song": "ode_to_joy", "learned": 3, "total": 11, "score": 80,
                         "next_part": {"n": 4, "notes": [64, 64, 65, 67, 67, 65], "steps": [0.5] * 6, "new": [5],
                                       "leap": 2, "quick": False, "count": 6}})
        sh = next(x for x in an.scene["shots"] if x["kind"] == "next")
        self.assertEqual(sh["dur"], 6.0)
        an.shot_next(app.cv, 0, 4.0, 0.7, sh)
        self.assertEqual(len([m for _, m in an.fx_due if m.startswith("fxon")]), an.TEASE)


if __name__ == "__main__":
    unittest.main()
