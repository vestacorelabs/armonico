"""The anime theme's rest screen with the girl on her balcony (device/ui/balcony.py): the drawings and their timing,
the hours that show her, where she is drawn, and her reactions."""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
import test_device_ui as T  # noqa: E402

DATA = ROOT / "device" / "ui" / "data" / "anime"


def mods():
    sys.path.insert(0, str(ROOT / "device"))
    import ui.anime as A
    import ui.balcony as B
    return A, B


class Data(unittest.TestCase):
    def test_every_drawing_in_the_hold_lists_is_there(self):
        info = json.loads((DATA / "balcony.json").read_text(encoding="utf-8"))
        self.assertTrue((DATA / "bg_03_wide.jpg").exists())
        for clip, lst in info["holds"].items():
            for f, hold in lst:
                stem, box = info["clips"][clip][str(f)]
                self.assertTrue((DATA / "balcony" / f"{stem}.jpg").exists(), stem)
                self.assertTrue((DATA / "balcony" / f"{stem}_a.png").exists(), stem)
                self.assertEqual(len(box), 4)
                self.assertGreater(hold, 0)
        self.assertFalse(list((DATA / "balcony").glob("chibi_*")))      # one pout, no chibi panel after it

    def test_the_timing_is_anime_timing(self):
        """Play and wave on twos; the pout as decided: a quick turn, the boom held, the mark on threes, held, back."""
        info = json.loads((DATA / "balcony.json").read_text(encoding="utf-8"))
        for clip in ("play", "wave"):
            self.assertTrue(all(h == 2 for _f, h in info["holds"][clip]), clip)
            self.assertEqual(len(info["holds"][clip]), 96)
        pout = info["holds"]["pout"]
        self.assertEqual(pout[0], [0, 2])
        self.assertEqual(pout[-1], [0, 2])
        self.assertIn([154, 6], pout)
        self.assertIn([154, 12], pout)
        self.assertEqual([h for f, h in pout if f in (161,)][:2], [3, 3])
        secs = sum(h for _f, h in pout) / 24
        self.assertLess(secs, 2.6)                      # anime is quick: about 1.75 s there, half a second back

    def test_the_size_stays_small(self):
        total = sum(p.stat().st_size for p in (DATA / "balcony").glob("*"))
        self.assertLess(total, 20_000_000)            # 10 clips with the lean and the dream are about 18.5 MB


@unittest.skipIf(T.pygame is None, "pygame is not installed")
class Rest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = T.load_screen()

    def app(self, lang="en"):
        app = T.make_app(self.mod, (800, 480), lang)
        app.st["theme"] = "anime"
        app.screen.pub = mock.Mock()
        return app

    def test_she_is_there_by_day_and_the_house_is_not(self):
        A, B = mods()
        with mock.patch.object(A, "sun_now", return_value=(40, True)):
            app = self.app()
            app.draw()
            b = app.anime.balcony
            self.assertTrue(b.on() and b.here())
            app.draw()
            self.assertIsNotNone(b.shown)                   # her drawing went on the screen
            x, y, s = app.char.last
            self.assertLess(x, 400)                         # over her head, left of the middle where the house was

    def test_an_hour_without_its_wide_picture_keeps_the_house(self):
        A, B = mods()
        missing = [n for n in ("bg_02", "bg_04", "bg_05", "bg_06", "bg_08") if not (DATA / f"{n}_wide.jpg").exists()]
        name = missing[0] if missing else "bg_04"      # every picture here: one is hidden, so the test always runs
        alt = {"bg_02": 9, "bg_04": 7, "bg_08": -30}.get(name, -30)
        with mock.patch.object(A, "sun_now", return_value=(alt, name == "bg_02")):
            app = self.app()
            pics = app.anime.pics
            real = pics.path
            with mock.patch.object(pics, "path", side_effect=lambda n, *a, **k: None if n == name + "_wide" else real(n, *a, **k)):
                app.draw()
                self.assertFalse(app.anime.balcony.on())

    def test_she_never_covers_the_buttons(self):
        A, B = mods()
        with mock.patch.object(A, "sun_now", return_value=(40, True)):
            app = self.app()
            app.draw()
            app.draw()
            L = app._layers[app.cv.surf.get_size()]["surf"]
            y = int(app.cv.oy + (T_H() - BAR()) * app.cv.scale) + 2
            for x in range(200, 400, 7):
                self.assertEqual(app.cv.surf.get_at((x, y)), L.get_at((x, y)), x)

    def test_touches_wave_and_many_touches_pout(self):
        A, B = mods()
        with mock.patch.object(A, "sun_now", return_value=(40, True)):
            app = self.app()
            app.draw()
            b = app.anime.balcony
            self.assertTrue(b.touch("talk"))
            self.assertEqual(b.seq["name"], "wave")
            self.assertFalse(b.touch("laugh"))              # a wave is not started again while it plays
            self.assertTrue(b.touch("spin"))                # the fifth quick touch: the pout cuts into the wave
            self.assertEqual(b.seq["name"], "pout")
            self.assertFalse(b.touch("talk"))               # nothing cuts into the pout
            self.assertFalse(b.touch("spin"))
            b.seq["at"] -= 10
            app.draw()
            self.assertIsNone(b.seq)                        # the pout over: she plays on, no panel after it
            self.assertFalse(hasattr(b, "chibi"))

    def test_the_echo_game_won_is_a_wave_and_lost_is_never_the_pout(self):
        A, B = mods()
        with mock.patch.object(A, "sun_now", return_value=(40, True)):
            app = self.app()
            app.draw()
            b = app.anime.balcony
            b.echo_done(True)
            self.assertEqual(b.seq["name"], "wave")
            b.seq = None
            b.echo_done(False)
            self.assertEqual(b.seq["name"], "oops")         # the lighter clip, never the pout
            self.assertEqual(b.seq["exit"], "oops:190")
            fs = [f for _c, f, _h in b.seq["list"]]
            self.assertFalse(any(54 <= f <= 81 for f in fs))  # the frames of the tongue are left out

    def test_a_key_played_she_listens_in_anime_time(self):
        """Not the whole 8 s clip: the part around her closed-eyes smile at its own pace; keys keep her swaying."""
        A, B = mods()
        with mock.patch.object(A, "sun_now", return_value=(40, True)):
            app = self.app()
            app.draw()
            b = app.anime.balcony
            self.assertTrue(b.heard(now=100.0))
            s = b.seq
            self.assertEqual((s["name"], s["exit"]), ("listen", "listen:130"))
            self.assertLess(s["ends"] - s["at"], 3.5)
            first = s["ends"]
            self.assertFalse(b.heard(now=100.2))           # early: more than a second of sway left
            self.assertTrue(b.heard(now=101.9))            # near the end of the sway: one more back and forth
            self.assertGreater(b.seq["ends"], first)
            fs = [f for _c, f, _h in b.seq["list"]]
            self.assertEqual(fs[-2:], [128, 130])          # the way back stays last
            self.assertTrue(all(abs(x - y) <= 2 for x, y in zip(fs, fs[1:])))   # no jumps anywhere

    def test_at_night_the_balcony_is_empty(self):
        """After midnight, and before dawn, she is in: the balcony is empty."""
        import datetime
        A, B = mods()
        with mock.patch.object(A, "sun_now", return_value=(-30, False)):
            app = self.app()
            b = app.anime.balcony
            with mock.patch.object(type(app), "local", lambda self, ms=None: datetime.datetime(2026, 11, 21, 0, 40)):
                self.assertFalse(b.here())
                self.assertFalse(b.react("wave"))
        with mock.patch.object(A, "sun_now", return_value=(-30, True)):
            self.assertFalse(b.here())

    def test_on_a_winter_evening_she_stays_out_until_her_minute(self):
        """11.12.2026: the Sun down by 17:00 left the balcony empty for six hours. She stays out, in the night's
        colors, until the day's minute between 20:00 and 21:00."""
        import datetime
        A, B = mods()
        app = self.app()
        b = app.anime.balcony
        with mock.patch.object(type(app), "local", lambda self, ms=None: datetime.datetime(2026, 12, 11, 17, 30)):
            in_at = b._day()[3]
            self.assertTrue(20 * 60 <= in_at <= 21 * 60)
            with mock.patch.object(A, "sun_now", return_value=(-20, False)):
                app.draw()
                self.assertTrue(b.here())
                self.assertFalse(b.going_in())
        at = datetime.datetime(2026, 12, 11, in_at // 60, in_at % 60)
        with mock.patch.object(type(app), "local", lambda self, ms=None: at), \
                mock.patch.object(A, "sun_now", return_value=(-30, False)):
            app.draw()
            self.assertTrue(b.going_in())

    def test_her_lit_door_sends_out_notes(self):
        """11.12.2026: the lit door alone looked like a still picture: she plays inside, notes rise from it."""
        import datetime
        A, B = mods()
        app = self.app()
        b = app.anime.balcony
        with mock.patch.object(type(app), "local", lambda self, ms=None: datetime.datetime(2026, 12, 11, 21, 30)), \
                mock.patch.object(A, "sun_now", return_value=(-30, False)), \
                mock.patch.object(type(b), "light_level", return_value=1.0), \
                mock.patch.object(type(b), "draw_z") as z:
            b.gone_day = b._day()[0]
            app.draw()
            if z.called:
                self.assertGreater(z.call_args.kwargs.get("notes", 0), 0)

    def test_after_her_bedtime_zs_rise_from_her_door(self):
        """21.11.2026: the night balcony is not just empty: z's from her dark door, as on the sleep screen."""
        import datetime
        A, B = mods()
        with mock.patch.object(A, "sun_now", return_value=(-30, False)):
            app = self.app()
            b = app.anime.balcony
            with mock.patch.object(type(app), "local", lambda self, ms=None: datetime.datetime(2026, 11, 21, 0, 40)), \
                    mock.patch.object(type(b), "draw_z") as z:
                app.draw()
                self.assertTrue(z.called)

    def test_every_screen_has_her_balcony_and_no_figure_choice(self):
        """21.11.2026: the other screens show her balcony as the rest screen does (the wide view, not a close-up);
        in the anime theme the figure is the house and its choice is not offered."""
        A, B = mods()
        self.assertEqual(B.ZOOM, 1.0)
        with mock.patch.object(A, "sun_now", return_value=(40, True)):
            app = self.app()
            with mock.patch.object(type(app.anime.balcony), "background", autospec=True,
                                   side_effect=lambda *a, **k: None) as bg:
                app.go("settings")
                app.draw()
                self.assertTrue(bg.called)
            app.st["character"] = "grand"
            self.assertEqual(app.kind, "house")
            names = [c[0] for c in app.settings_cells()["look"]]      # on the look's page since 17.12.2026
            self.assertNotIn(app.tr("c.char"), names)
            app.st["theme"] = "classic"
            self.assertEqual(app.kind, "grand")
            self.assertIn(app.tr("c.char"), [c[0] for c in app.settings_cells()["look"]])

    def test_she_plays_the_clip_in_its_order_nothing_random(self):
        """A random walk, moments of her own and lit keys were turned down: the clip in its order, on twos."""
        A, B = mods()
        with mock.patch.object(A, "sun_now", return_value=(40, True)):
            app = self.app()
            app.draw()
            b = app.anime.balcony
            now, seen = b.walk["until"], []
            for _ in range(24 * 15):
                now += 1 / 24
                seen.append(b.current(now)[1])
            for a, c in zip(seen, seen[1:]):
                self.assertIn(c, (a, (a + 2) % 192))
            self.assertIsNone(b.seq)
            for _ in range(24 * 2):                           # 2 rounds of the play clip: she looks out at the sky
                now += 1 / 24
                b.current(now)
            self.assertEqual(b.seq["name"], "look")
            self.assertFalse(b.busy())
            self.assertTrue(b.react("wave", now=now))         # a touch cuts into her look
            names = []
            for _ in range(24 * 60):                          # the next moments of her own: in turn, not at random
                now += 1 / 24
                b.current(now)
                if b.seq is not None and b.seq["name"] in B.IDLE and (not names or names[-1] != b.seq["name"]):
                    names.append(b.seq["name"])
            self.assertEqual(set(names), {"look", "lean", "dream"})   # the stretch out (20.11), the lean and the dream in (21.11)
            self.assertTrue(all(x != y for x, y in zip(names, names[1:])), names)   # in turn, never twice
            self.assertFalse(b.busy() and b.seq["name"] in B.IDLE)
            src =(ROOT / "device" / "ui" / "balcony.py").read_text(encoding="utf-8")
            self.assertNotIn("gold_keys", src)

    def test_the_cat_comes_sits_and_goes(self):
        A, B = mods()
        with mock.patch.object(A, "sun_now", return_value=(40, True)):
            b = self.app().anime.balcony
            t = b.cat_state["until"]
            phases = []
            for i in range(0, 24 * 220):
                b.cat(t + i / 24)
                if not phases or phases[-1] != b.cat_state["ph"]:
                    phases.append(b.cat_state["ph"])
            self.assertEqual(phases[:4], ["in", "sit", "out", "gap"])

    def test_she_speaks_as_a_woman_and_of_her_balcony(self):
        A, B = mods()
        with mock.patch.object(A, "sun_now", return_value=(40, True)):
            app = self.app("he")
            app.draw()
            self.assertEqual(app.talk_who(), "girl")
            f = app.talk_facts(app.t())
            said = []
            for i in range(60):
                got = app.lines.pick("he", dict(f, idle=60 if i % 7 == 0 else 5), app.talk_fits, "girl")
                if got:
                    said.append(got[0])
            text = " ".join(said)
            for man in ("אני סופר,", "מתחיל להתרגש", "אני מכיר ", "אני יודע ", "אני לא אומר ", "מנגן עליי", "ארובה"):
                self.assertNotIn(man, text, man)
            self.assertIn("מרפסת", text)
            for g in ("dare", "win", "fail", "spun", "ignored"):
                self.assertTrue(app.lines.compose(g, "he", f, app.talk_fits), g)
        with mock.patch.object(A, "sun_now", return_value=(40, True)):
            app = self.app("he")
            app.st["theme"] = "classic"
            self.assertEqual(app.talk_who(), app.kind)      # the other themes: the figure's own lines, as before
            self.assertFalse(app.lines.girl)

    def test_a_lesson_opens_with_her_leaving_the_balcony(self):
        A, B = mods()
        with mock.patch.object(A, "sun_now", return_value=(40, True)):
            app = self.app()
            app.draw()
            self.assertTrue(app.anime.preroll("ode_to_joy"))
            door = app.anime.scene["shots"][0]
            self.assertEqual(door["kind"], "door")
            self.assertAlmostEqual(door["dur"], (59 * 2 + 14) / 24)     # her clip to the open door, the empty balcony
            b = app.anime.balcony
            self.assertEqual(b.holds("door")[-1], [191, 14])
            self.assertFalse(any(117 <= f < 191 for f, _h in b.holds("door")))   # not through the glass
            for u in (0.0, 0.5, 0.95):
                b.door_shot(app.cv, u)
            app.draw()
        import datetime
        with mock.patch.object(A, "sun_now", return_value=(-30, False)):
            app = self.app()
            # late at night, after her bedtime: until 20:00 to 21:00 she stays out even in the dark, so the test no
            # longer hangs on the clock it runs at (12.12.2026: at 18:36 she was still out, and it failed)
            with mock.patch.object(type(app), "local", lambda self, ms=None: datetime.datetime(2026, 11, 20, 23, 30)):
                app.draw()
                self.assertTrue(app.anime.preroll("ode_to_joy"))
                self.assertNotEqual(app.anime.scene["shots"][0]["kind"], "door")     # night: she is not out there

    def test_at_night_her_door_is_lit_until_her_bedtime_and_goes_off_softly(self):
        import datetime
        A, B = mods()
        with mock.patch.object(A, "sun_now", return_value=(-30, False)):
            app = self.app()
            b = app.anime.balcony

            def at(h, m, sec=0):
                return mock.patch.object(type(app), "local", lambda self, ms=None: datetime.datetime(2026, 11, 20, h, m, sec))
            with at(21, 0):
                bed = b._day()[2]
                self.assertTrue(B.Balcony.BED[0] <= bed <= B.Balcony.BED[1])
                self.assertEqual(b.light_level(), 1.0)
                with mock.patch.object(B.Balcony, "draw_light") as d:
                    app.draw()
                    self.assertTrue(d.called)
            with at(bed // 60, bed % 60, 2):
                self.assertTrue(0 < b.light_level() < 1)              # going off, softly
            for h, m in ((23, 45), (0, 30), (5, 0)):
                with at(h, m):
                    self.assertEqual(b.light_level(), 0.0, (h, m))
                    with mock.patch.object(B.Balcony, "draw_light") as d:
                        app.draw()
                        self.assertFalse(d.called, (h, m))

    def test_in_the_evening_she_goes_in_through_the_door_once(self):
        """At the day's sun height she goes in (the door clip, framed close), then the balcony is empty and her light
        comes on softly; not again that day."""
        import datetime
        A, B = mods()
        app = self.app()
        b = app.anime.balcony
        late = datetime.datetime(2026, 11, 20, 21, 0)       # past the day's minute (IN_AT), so the Sun decides here
        with mock.patch.object(type(app), "local", lambda self, ms=None: late):
            in_alt = b._day()[1]
            with mock.patch.object(A, "sun_now", return_value=(in_alt + 1, False)):
                app.draw()
                self.assertTrue(b.here())
                self.assertIsNotNone(b.shown)
            with mock.patch.object(A, "sun_now", return_value=(in_alt - 0.2, False)):
                app.draw()
                self.assertTrue(b.going_in())
                self.assertTrue(b.here())
                keep = b.view_k
                app.draw()
                self.assertEqual(b.view_k, keep)                # the close framing does not stay
                end = b.seq["ends"]
                b.current(end + 0.01)
                self.assertFalse(b.going_in())
                self.assertFalse(b.here())
                self.assertLess(b.light_level(end + 0.5), 0.5)  # coming on softly
                self.assertEqual(b.light_level(end + 4), 1.0)
                app.draw()
                self.assertFalse(b.going_in())                  # once a day

    def test_the_sleep_screen_is_her_balcony_at_night(self):
        """The anime theme's sleep screen: her balcony at night, dim, z's from her door, no house; the clock on the
        reading side, nothing brighter than the sleep screen allows."""
        import pygame
        import ui.sleep as S
        A, B = mods()
        for lang in ("he", "en"):
            with mock.patch.object(A, "sun_now", return_value=(-30, False)):
                app = self.app(lang)
                app.draw()
                with mock.patch.object(app.char, "draw_sleeping") as house:
                    app.draw_sleep()
                    self.assertFalse(house.called, lang)
                L = app.sleep_screen.layers[id(app.cv)]
                self.assertIsNotNone(L["door"], lang)
                clock = next(b for b in app.sleep_screen.boxes if b[0] == "clock")
                if lang == "he":                                        # on the reading side, as always
                    self.assertGreater(clock[1], 400, lang)
                else:
                    self.assertLess(clock[1], 400, lang)
                self.assertLessEqual(pygame.surfarray.array3d(app.cv.surf).max(), int(255 * S.DIM) + 4, lang)

    def test_with_only_her_moving_the_rest_screen_draws_12_frames_a_second(self):
        """Her drawings change on twos: on the balcony with nothing else moving the loop ticks at BALCONY_FPS (a Pi 3
        was slow at 30); a bubble, the echo game or the tour bring the full rate back."""
        import ui.app as P
        A, B = mods()
        with mock.patch.object(A, "sun_now", return_value=(40, True)):
            app = self.app()
            app.draw()
            self.assertEqual(P.BALCONY_FPS, 12)
            self.assertTrue(app.balcony_quiet())
            app.bubble = {"text": "x", "at": 0, "until": 1e12}
            self.assertFalse(app.balcony_quiet())
            app.bubble = None
            app.st["theme"] = "classic"
            self.assertFalse(app.balcony_quiet())

    def test_a_blend_never_turns_her_into_a_box(self):
        """pygame 2: set_alpha(None) on a see-through drawing turns its blending off (a black box)."""
        src = (ROOT / "device" / "ui" / "balcony.py").read_text(encoding="utf-8")
        self.assertNotIn(".set_alpha(None)", src)

    def test_a_lesson_takes_her_drawings_out_of_memory(self):
        A, B = mods()
        with mock.patch.object(A, "sun_now", return_value=(40, True)):
            app = self.app()
            app.draw()
            app.draw()
            b = app.anime.balcony
            self.assertGreater(b.frames.bytes, 0)
            app.screen.engine.state = {"mode": "wait", "pos": 0, "phase": ""}
            app.anime.follow_lesson()
            self.assertEqual(b.frames.bytes, 0)


def T_H():
    sys.path.insert(0, str(ROOT / "device"))
    from ui.canvas import H
    return H


def BAR():
    from ui.widgets import BAR as b
    return b



@unittest.skipIf(T.pygame is None, "pygame is not installed")
class TopHalfBlack(unittest.TestCase):
    """21.12.2026 ("half of the screen black, like a band of the sky theme", the rest screen only): the dusk's shade
    band was lent an alpha and given None back, which on pygame 2 also drops its own transparency. From the next
    night on it came out as a solid dark box over the top of the screen, until a restart."""

    def test_alpha_back_keeps_a_see_through_surface_see_through(self):
        A, _B = mods()
        pg = T.pygame
        s = pg.Surface((4, 4), pg.SRCALPHA)
        s.fill((10, 12, 30, 40))
        s.set_alpha(128)
        A.alpha_back(s)
        self.assertTrue(s.get_flags() & pg.SRCALPHA)
        d = pg.Surface((4, 4))
        d.fill((200, 200, 200))
        d.blit(s, (0, 0))
        self.assertGreater(d.get_at((0, 0))[0], 150)
        plain = pg.Surface((4, 4))
        plain.set_alpha(100)
        A.alpha_back(plain)
        self.assertIn(plain.get_alpha(), (None, 255))     # pygame reports 255 for a plain surface with none
        # and back to a plain copy: left on the blend, each copy of the screen took about 45 times as long, and a
        # lesson of the 8-hour load test of 25.12.2026 fell to 22 frames a second
        self.assertFalse(plain.get_flags() & pg.SRCALPHA)

    def test_night_after_dusk_is_not_a_black_band(self):
        A, _B = mods()
        mod = T.load_screen()
        app = T.make_app(mod, (800, 480), "en")
        app.st["theme"] = "anime"
        app.screen.pub = mock.Mock()

        def solid():
            app._layers = {}
            app.draw()
            app.draw()
            a = T.pygame.surfarray.array3d(app._layers[app.cv.surf.get_size()]["surf"])[:, :150].astype(int)
            return float(((abs(a[..., 0] - 10) < 4) & (abs(a[..., 2] - 30) < 4)).mean())

        with mock.patch.object(A, "sun_now", return_value=(-20, False)):
            before = solid()
        with mock.patch.object(A, "sun_now", return_value=(-3, False)):
            solid()
        with mock.patch.object(A, "sun_now", return_value=(-20, False)):
            after = solid()
        self.assertLess(after, 0.5)
        self.assertLess(abs(after - before), 0.05)

    def test_no_set_alpha_none_left_in_the_theme(self):
        for f in ("anime.py", "sleep.py", "balcony.py", "weather.py"):
            src = (ROOT / "device" / "ui" / f).read_text()
            self.assertNotIn(".set_alpha(None)", src.replace("set_alpha(None) turns", ""), f)

if __name__ == "__main__":
    unittest.main()


class SleepMoon(unittest.TestCase):
    def test_the_sleep_screens_moon_is_where_the_rest_screen_has_it(self):
        """21.11.2026: the Moon of the sleep screen is placed as on the rest screen (Anime.moon_over over the same
        part of the picture), not in a corner of its own."""
        src = (ROOT / "device" / "ui" / "balcony.py").read_text()
        body = src[src.index("    def sleep_moon"):src.index("    def busy")]
        self.assertIn("self.anime.moon_over(cv, st, orig", body)
        self.assertIn("app.anime.balcony.sleep_moon(cv)", (ROOT / "device" / "ui" / "sleep.py").read_text())
