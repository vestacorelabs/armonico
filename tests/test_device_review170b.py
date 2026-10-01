"""Build 170, second round: what was found playing the game on the device (18.11.2026), and the screens.

The tempo is chosen once for every song; a key of the device is judged at the time the device stamped; a lag
learned too far can no longer lock every key into "early" and "missed"; the keys show the song as the lesson fits
it while each key sounds at the song's own height; the band keeps to the notes at any tempo; a song is played to
its end; the game keeps time; About's page has no English word cut off its sentence; the lesson's rounds sit clear
of the label buttons and of the keys; a light swipe turns About's pages.
"""
import os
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


@unittest.skipIf(pygame is None, "pygame is not installed")
class GameKeys(unittest.TestCase):
    def setUp(self):
        mod = load_screen()
        self.app = make_app(mod, (800, 480), "he")
        self.app.clock = Clock()
        self.app.t = self.app.clock
        self.app.t0 = 0.0
        self.app.screen.pub = mock.Mock()
        self.app.go("game")
        self.app.game_loading, self.app.game_song = False, dict(SONG)

    def run_for(self, secs, step=0.02):
        end = self.app.clock.now + secs
        while self.app.clock.now < end:
            self.app.clock.now += step
            self.app.game_tick(self.app.clock.now)

    def to_due(self, plus=0.0):
        g = self.app.game
        self.run_for(g["obs"][g["i"]]["at"] - g["clock"] + plus)

    def test_the_keys_are_told_the_heights_of_the_notes_coming_one_for_each_key(self):
        a = self.app
        for tempo in (0.5, 1.0, 1.5):                 # the same heights whatever the tempo
            a.game_tempo = tempo
            a.game_start(a.clock.now, song=dict(SONG))
            hs = a.game_heights()
            self.assertEqual(hs[0], a.game_want())
            self.assertEqual(len({h % 12 for h in hs}), len(hs))
            want = []
            for o in a.game["obs"][:1 + a.AHEAD]:
                if o["note"] % 12 not in {w % 12 for w in want}:
                    want.append(o["note"])
            self.assertEqual(list(hs), want)
            sent = []
            a.screen.pub = lambda topic, payload, **k: sent.append((topic, payload))
            a.screen.sent_expect = None
            a.screen.follow_game(a.game_want(), hs)
            self.assertIn(("piano/device/expect", " ".join(str(h) for h in hs)), sent)

    def test_girl_reacts_now_and_then_not_at_every_streak(self):
        a = self.app
        calls = []
        girl = mock.Mock(cutin=None, react_happy=lambda **k: calls.append("happy"), react_oops=lambda: calls.append("oops"),
                            react_surprise=lambda: calls.append("proud"))
        q = mock.patch.object(type(a), "anime", new=property(lambda self: girl))
        q.start()
        self.addCleanup(q.stop)
        p = mock.patch.object(type(a), "theme", new=property(lambda self: "anime"))
        p.start()
        self.addCleanup(p.stop)
        for _ in range(5):
            a.game_girl("happy")
            a.game_girl("oops")
        self.assertEqual(len(calls), 1)
        a.game_girl("proud")                          # the end of a song is always hers
        self.assertEqual(calls[-1], "proud")

    def test_a_device_key_is_judged_at_its_own_time_and_its_copy_dropped(self):
        a = self.app
        a.game_start(a.clock.now, song=dict(SONG))
        self.to_due(GAME.SEEN_LATE)                   # the hand on the note, as the device stamped it
        pressed = a.clock.now
        self.run_for(0.3)                             # its message is late (a busy Pi), the frame later still
        a.game_device_key(f"4 {pressed:.4f}")
        self.assertEqual(a.game["i"], 1)
        self.assertEqual(a.game["words"][-1][1], a.tr("g.perfect"))
        a.game_note(f"64 {a.clock.now:.4f}")          # the same key through the bridge: dropped
        self.assertEqual(a.game["lives"], 5)
        self.assertEqual(a.game["i"], 1)

    def test_a_key_late_on_the_broker_is_not_called_a_miss_first(self):
        """The note waits DECIDE past its window before it is a miss, so a key on time whose message comes late is
        judged first."""
        a = self.app
        a.game_start(a.clock.now, song=dict(SONG))
        self.to_due(GAME.SEEN_LATE + 0.2)             # pressed 0.2 s late: still in the window
        pressed = a.clock.now
        self.run_for(GAME.ALMOST - 0.2 + GAME.DECIDE - 0.04)
        self.assertEqual(a.game["lives"], 5)          # not a miss yet
        a.game_device_key(f"4 {pressed:.4f}")
        self.assertEqual(a.game["i"], 1)
        self.assertEqual(a.game["lives"], 5)

    def test_a_saved_lag_is_left_and_a_key_on_time_is_judged(self):
        a = self.app
        a.st["game_latency"] = 0.3
        a.st[GAME.LAG_KEY] = 0.9
        self.assertEqual(a.game_latency(), 0.0)
        a.game_start(a.clock.now, song=dict(SONG))
        self.to_due()
        a.game_device_key(f"4 {a.clock.now:.4f}")
        self.assertEqual(a.game["i"], 1)
        self.assertEqual(a.game["lives"], 5)

    def test_the_keys_from_the_fitted_notes_the_sound_from_the_songs_height(self):
        a = self.app
        song = dict(SONG, name="frere", notes=[[60, 0.5, 60], [72, 0.5, 60], [67, 0.5, 55], [72, 0.5, 60]])
        a.game_start(a.clock.now, song=song)
        # a C heard as C4 goes on key 1, not on the high C: the high C never sounds under key 1
        self.assertEqual([o["key"] for o in a.game["obs"]], [0, 0, 7, 0])
        self.assertEqual([o["note"] for o in a.game["obs"]], [60, 60, 55, 60])
        self.assertEqual(a.game_want(), 60)

    def test_a_little_early_at_a_slow_tempo_is_played_not_missed(self):
        """18.11.2026: at a slow tempo a key a little early by feel was 'far too soon', let be, then a miss."""
        a = self.app
        a.st["game_tempo"] = 0.3
        a.game_tempo = a.game_saved_tempo()
        a.game_start(a.clock.now, song=dict(SONG))     # half a second apart: 1.67 s at 30%
        self.assertGreater(a.game["obs"][0]["w"], 0.6)
        self.to_due(GAME.SEEN_LATE - 0.5)             # half a second early
        a.game_device_key(f"4 {a.clock.now:.4f}")
        self.assertEqual((a.game["i"], a.game["lives"]), (1, 5))
        self.assertIn(a.tr("g.early"), a.game["words"][-1][3])

    def test_fast_notes_keep_the_least_window_and_take_the_nearest(self):
        a = self.app
        a.st["game_tempo"] = 1.5
        a.game_tempo = a.game_saved_tempo()
        song = dict(SONG, notes=[[60, 0.2], [62, 0.2], [64, 0.2], [65, 0.2], [67, 0.2]])
        a.game_start(a.clock.now, song=song)
        self.assertEqual(a.game["obs"][2]["w"], GAME.ALMOST)
        for o in list(a.game["obs"]):
            self.to_due(GAME.SEEN_LATE + 0.03)
            a.game_device_key(f"{o['key']} {a.clock.now:.4f}")
        self.assertEqual((a.game["hits"], a.game["lives"]), (5, 5))

    def test_the_pedal_switches_from_the_game(self):
        a = self.app
        a.screen.pedal = False
        a.draw()
        a.game_pedal()
        a.screen.pub.assert_called_with("piano/device/pedal/set", "on")
        a.screen.pedal = True
        a.game_start(a.clock.now, song=dict(SONG))
        a.draw()                                      # while a song plays too
        a.game_pedal()
        a.screen.pub.assert_called_with("piano/device/pedal/set", "off")

    def test_one_low_note_does_not_lift_the_rest_an_octave(self):
        self.assertEqual(GAME.game_base([60, 62, 64, 65, 67, 69, 55]), 60)
        self.assertEqual(GAME.game_base([48, 50, 52, 60]), 48)

    def test_the_count_in_is_never_seconds_a_beat(self):
        a = self.app
        self.assertEqual((GAME.TEMPOS[0], GAME.TEMPOS[-1], len(GAME.TEMPOS)), (0.1, 1.5, 15))
        a.st["game_tempo"] = 0.1
        a.game_tempo = a.game_saved_tempo()
        a.game_start(a.clock.now, song=dict(SONG, beat=0.5))
        self.assertLessEqual(a.game["obs"][0]["at"], GAME.COUNT_BEATS * GAME.COUNT_MAX + 0.6 + 1e-9)
        self.assertAlmostEqual(a.game["beat"], 5.0)        # the file's beat, at 10%
        self.assertAlmostEqual(a.game["obs"][1]["at"] - a.game["obs"][0]["at"], 5.0)

    def test_a_tempo_set_on_the_list_is_the_one_the_song_starts_at(self):
        a = self.app
        a.game_set_tempo(-1)
        a.game_set_tempo(-1)
        a.game_set_tempo(-1)
        a.game_play()                                 # the engine's pick: its notes are here, it starts at once
        a.game_tick(a.clock.now)
        self.assertIsNotNone(a.game)
        self.assertAlmostEqual(a.game_tempo, 0.7)
        self.assertAlmostEqual(a.game["obs"][1]["at"] - a.game["obs"][0]["at"], 0.5 / 0.7)

    def test_the_time_runs_from_the_first_note_and_stops_at_the_end(self):
        a = self.app
        a.game_start(a.clock.now, song=dict(SONG))
        self.assertEqual(a.game_played(a.game), 0.0)  # the count-in is not play
        self.to_due()
        a.game_device_key(f"{a.game['obs'][0]['key']} {a.clock.now:.4f}")   # the first note waits for its key
        self.to_due(1.5 - (a.game["obs"][1]["at"] - a.game["obs"][0]["at"]))
        self.assertAlmostEqual(a.game_played(a.game), 1.5, delta=0.05)
        a.game["done"] = a.clock.now
        kept = a.game_played(a.game)
        self.run_for(3)
        self.assertEqual(a.game_played(a.game), kept)
        self.assertIn("0:01", a.game_clock_text(a.game))
        a.draw()                                      # the corner and the card draw with it


class EngineSide(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lessons"))
        import piano_game
        cls.pg = piano_game

    def test_a_song_is_played_to_its_end_or_to_the_end_of_a_phrase(self):
        pg = self.pg
        self.assertEqual(pg.game_cut([60] * 150, [(0.2, 0.05)] * 150), 150)
        rhythm = [(0.2, 0.05)] * 300
        for i in range(7, 300, 8):
            rhythm[i] = (0.4, 0.6)                    # a breath every 8 notes
        cut = pg.game_cut([60 + i % 5 for i in range(300)], rhythm)
        self.assertGreaterEqual(cut, pg.GAME_NOTES)
        self.assertEqual(cut % 8, 0)                  # where a phrase ends, not in the middle of one

    def test_the_game_keeps_the_files_own_speed(self):
        """100% is the file's own speed: from each note's start in the file to the next one's, even when a note is
        held into the next (legato), and the count-in at the file's own beat."""
        pg = self.pg
        root = Path(__file__).resolve().parent.parent / "setup" / "music"
        self.assertEqual(pg.file_beat(None), None)
        self.assertTrue(0.15 <= pg.file_beat(root / "ode_to_joy.mid") <= 2.0)
        with mock.patch.object(pg, "song_list", return_value=[{"name": "s", "total": 3}]), \
                mock.patch.object(pg, "load_progress", return_value={}), \
                mock.patch.object(pg, "find_midi", return_value=None), \
                mock.patch.object(pg, "load_song", side_effect=lambda n, **k: (
                    n, [60, 62, 64], [(0.9, 0.0), (0.3, 0.2), (0.4, 0.1)], [1.0, 1.5, 2.0], "", 0)):
            got = pg.game_song(song="s")
        self.assertEqual([r[1] for r in got["notes"]], [0.5, 0.5, 0.5])

    def test_a_song_that_fits_stays_as_the_lesson_has_it(self):
        """18.11.2026: Ode to Joy sat right on the keys and the game moved it. The keys and the sound are the lesson's
        placing. A folded note is heard where it is played (15.12.2026: at the song's height key 8 sounded key 1's
        C), so each key has one sound, in order."""
        pg = self.pg

        def load(n, fit=True):
            if fit:
                return n, [60, 62, 72, 67, 72], [(0.4, 0.1)] * 5, None, "MIDI file", 5
            return n, [55, 57, 55, 50, 55], [(0.4, 0.1)] * 5, None, "MIDI file", 0
        with mock.patch.object(pg, "IS_DEVICE", True), mock.patch.object(pg, "load_song", side_effect=load):
            self.assertEqual(pg.game_heights("s", [60, 62, 72, 67, 72], 5), [60, 62, 60, 55, 60])
            self.assertEqual(pg.game_heights("s", [61, 62, 72, 67, 72], 5), [61, 62, 72, 67, 72])

    def test_the_game_s_band_request_fits_a_whole_song(self):
        """/game/band carries every note's time: refused at 500 bytes before (413), the game then had no band."""
        import json
        body = json.dumps({"song": "eine_kleine_nachtmusik", "ats": [round(1000.0 + i * 9.87654, 4) for i in range(400)],
                           "zero": 123456.789012, "id": "12-123456.789"})
        src = (Path(self.pg.__file__)).read_text()
        self.assertIn('24000 if path == "/game/band"', src)
        self.assertLess(len(body), 24000)

    def test_ode_to_joy_and_frere_jacques_as_on_the_keys(self):
        pg = self.pg
        root = Path(__file__).resolve().parent.parent / "setup" / "music"
        with mock.patch.object(pg, "MIDI_DIR", root), mock.patch.object(pg, "load_shortcuts", return_value={}), \
                mock.patch.object(pg, "IS_DEVICE", True):
            getattr(pg, "_SONG_CACHE", {}).clear()
            out = {}
            raw = {}
            for name in ("ode_to_joy", "frere_jacques", "twinkle_twinkle"):
                _, notes, _r, _s, _src, shift = pg.load_song(name)
                out[name] = (notes, pg.game_heights(name, notes, shift))
                raw[name] = list(pg.load_song(name, fit=False)[1])
            getattr(pg, "_SONG_CACHE", {}).clear()
        # 20.12.2026, back as in 183: a white-key song moves as a whole to the white height with the most of it on
        # the keys (one move for every note); a note past the keys goes an octave, alone. Each key heard as the note it is
        for name in ("ode_to_joy", "frere_jacques", "twinkle_twinkle"):
            keys, sound = out[name]
            self.assertEqual(len({(a - b) % 12 for a, b in zip(keys, raw[name])}), 1, name)
            self.assertTrue(all(60 <= n <= 72 for n in keys), name)
            self.assertFalse(any(pg.is_black(n) for n in keys), name)
            # heard at the song's own height, its steps as the file has them; only the key folds (18.12.2026)
            self.assertEqual([n % 12 for n in sound], [n % 12 for n in keys], name)
            self.assertEqual([b - a for a, b in zip(sound, sound[1:])], [b - a for a, b in zip(raw[name], raw[name][1:])], name)
        self.assertEqual(out["ode_to_joy"][0][:4], [64, 64, 65, 67])          # E E F G: keys 3 3 4 5, as in 183
        self.assertEqual(out["twinkle_twinkle"][0][:4], [60, 60, 67, 67])     # C C G G: keys 1 1 5 5

    def test_a_preview_never_changes_the_players_piano(self):
        """A found song heard before its download: through the screen's output, without channel 1's voice changes."""
        import io
        import mido
        pg = self.pg
        mid = mido.MidiFile(ticks_per_beat=480)
        tr = mido.MidiTrack()
        tr += [mido.Message("program_change", channel=0, program=40, time=0),
               mido.Message("control_change", channel=0, control=0, value=1, time=0),
               mido.Message("program_change", channel=1, program=33, time=0),
               mido.Message("note_on", channel=0, note=60, velocity=80, time=0),
               mido.Message("note_off", channel=0, note=60, velocity=0, time=10)]
        mid.tracks.append(tr)
        buf = io.BytesIO()
        mid.save(file=buf)
        sent = []
        with mock.patch.object(pg, "LIVE_OUT", mock.Mock(raw=lambda d: sent.append(tuple(d)))), \
                mock.patch.object(pg, "keyboard_busy", return_value=False):
            pv = pg.Preview()
            pv.start(buf.getvalue(), ("t", 0))
            pv.thread.join(3)
        self.assertNotIn((0xC0, 40), sent)
        self.assertNotIn((0xB0, 0, 1), sent)
        self.assertIn((0xC1, 33), sent)                  # another channel's voice is the song's
        self.assertIn((0x90, 60, 80), sent)
        self.assertIn((0xB0, 123, 0), sent)              # and all its notes let go at the end

    def test_every_band_starts_from_its_own_files_instruments(self):
        """18.11.2026: every band sounded the same. A voice left on a channel by the song before played the next band."""
        pg = self.pg
        sent = []
        with mock.patch.object(pg, "LIVE_OUT", mock.Mock(raw=lambda d: sent.append(tuple(d)))), \
                mock.patch.object(pg, "keyboard_busy", return_value=False):
            band = pg.GameBand()
            now = time.monotonic()
            band._run([bytes([0xC2, 40])], [(now, bytes([0x91, 48, 80])), (now + 0.01, bytes([0x81, 48, 0])),
                                             (now + 0.01, bytes([0x92, 52, 80]))])
        first = sent.index((0xC2, 40))
        self.assertIn((0xB1, 121, 0), sent[:first])        # channel 2 (index 1) back to the file's voice first
        self.assertIn((0xB2, 121, 0), sent[:first])
        self.assertIn((0xB2, 121, 0), sent[first + 1:])    # and back again at the end, for what plays next
        self.assertGreater(sent.index((0x91, 48, 80)), first)
        # the instrument itself back to the grand piano first: CC 121 alone left the violins of the song before
        self.assertIn((0xC1, 0), sent[:first])
        self.assertIn((0xC2, 0), sent[:first])
        self.assertNotIn((0xC0, 0), sent)                   # the player's own channel is not touched

    def test_the_band_starts_each_stretch_on_its_note_at_any_tempo(self):
        band = self.pg.GameBand()
        plan = {"segs": [[(0.0, [0x91, 40, 90]), (0.25, [0x81, 40, 0])], [(0.0, [0x91, 43, 90])], [(0.0, [0x91, 45, 90])]],
                "gaps": [0.5, 0.48, 0.5]}
        for tempo in (1.0, 0.5, 0.1):
            ats = [2.0, 2.0 + 0.5 / tempo, 2.0 + 1.0 / tempo]   # the game's steps: 0.5 and 0.5 (the file had 0.48)
            out = band.timeline(plan, ats, 100.0)
            ons = [at for at, d in out if d[0] & 0xF0 == 0x90]
            self.assertEqual([round(x - 100.0, 6) for x in ons], [round(x, 6) for x in ats])
            off = next(at for at, d in out if d[0] & 0xF0 == 0x80)
            self.assertAlmostEqual(off - 100.0 - ats[0], 0.25 * (ats[2] - ats[0]) / 0.98, places=6)


@unittest.skipIf(pygame is None, "pygame is not installed")
class Screens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_screen()

    def test_no_english_word_alone_at_the_end_of_a_hebrew_paragraph(self):
        from ui.texts import ABOUT
        app = make_app(self.mod, lang="he")
        heb = lambda s: any("֐" <= c <= "׿" for c in s)
        for w in (300, 420, 560, 712):
            for title, paras in ABOUT["he"]:
                for p in paras:
                    if p.startswith("@link "):
                        continue
                    ls = app.cv.wrap(p.format(ip="192.168.10.25", port="8099"), w, 15)
                    if len(ls) > 1 and heb(p):
                        with self.subTest(w=w, page=title, line=ls[-1]):
                            self.assertTrue(heb(ls[-1]))

    def test_the_project_address_is_a_line_of_its_own(self):
        from ui.texts import ABOUT
        for lang in ("en", "he"):
            paras = dict(ABOUT[lang])["The system" if lang == "en" else "המערכת"]
            self.assertEqual(paras[-1], "@link github.com/vestacorelabs/armonico")
            self.assertNotIn("כתובת:", " ".join(paras))
        app = make_app(self.mod, lang="he")
        said = []
        real = app.cv.text
        app.cv.text = lambda s, *k, **kw: said.append(str(s)) or real(s, *k, **kw)
        app.open_about()
        app.about_page = [t for t, _ in ABOUT["he"]].index("המערכת")   # the system's page (5 pages since 22.12.2026)
        app.draw()
        self.assertIn("github.com/vestacorelabs/armonico", said)
        self.assertFalse(any("@link" in s for s in said))

    def test_the_rounds_sit_between_the_buttons_and_the_keys_at_every_size(self):
        for zoom in (80, 100, 130, 150):
            app = make_app(self.mod, lang="he")
            app.st["zoom"] = zoom
            app.screen.engine.state = {"mode": "wait", "volume": 70, "midi": [60, 62, 64], "expect": 1, "show": True,
                                       "total": 3, "pos": 1, "rounds": ["demo", "lead", "ear", "memory"],
                                       "round_now": "ear", "why": "שומעים ומנגנים בחזרה"}
            boxes = []
            real = app.cv.rect
            app.cv.rect = lambda x, y, w, h, *k, **kw: boxes.append((x, y, w, h)) or real(x, y, w, h, *k, **kw)
            app.draw()
            chips = [b for b in boxes if b[1] == 140]
            keys = [b for b in boxes if b[3] >= 100 and b[1] > 140]
            with self.subTest(zoom=zoom):
                self.assertTrue(chips and keys, [b for b in boxes if 100 < b[1] < 200])
                self.assertGreater(min(b[1] for b in keys), max(b[1] + b[3] for b in chips))

    def test_the_keyboard_is_big_centered_and_shows_the_key_pressed(self):
        for lang, kb in (("he", "he"), ("en", "en")):
            app = make_app(self.mod, lang=lang)
            app.edit_field("Token", lambda: "x", lambda v: None, secret=True, kb=kb)
            app.draw()
            boxes = app.kb_boxes
            row1 = [boxes[c] for c in "1234567890"]
            with self.subTest(lang=lang):
                self.assertGreaterEqual(row1[0][3], 48)                       # taller than the 38 it was
                # the digits' row starts with the key left of 1 (` in English, ; in Hebrew) and ends in ⌫ (21.12.2026)
                left, right = boxes[";" if kb == "he" else "`"][0], boxes["⌫"][0] + boxes["⌫"][2]
                self.assertAlmostEqual(left, 800 - right, delta=1)          # centered
                sp = boxes["רווח" if kb == "he" else "space"]
                bottom = [b for k, b in boxes.items() if b[1] == sp[1]]
                lo, hi = min(b[0] for b in bottom), max(b[0] + b[2] for b in bottom)
                self.assertAlmostEqual(lo, 800 - hi, delta=1)
                self.assertTrue(app.edit["reveal"])                          # every hidden field has Show
            x, y, w, h = boxes["5"]
            fn = next(f for hx, hy, hw, hh, f in reversed(app.hits) if hx <= x + w / 2 <= hx + hw and hy <= y + h / 2 <= hy + hh)
            fn()
            self.assertEqual(app.kb_pop[0], "5")
            said = []
            real = app.cv.text
            app.cv.text = lambda s, *k, **kw: said.append((str(s), k[2] if len(k) > 2 else None)) or real(s, *k, **kw)
            app.draw()
            self.assertIn(("5", 26), said)                                    # the letter pressed, a little bigger, over its key

    def test_tokens_are_hidden_whole(self):
        import ui.views_settings as vs
        import ui.views_setup as vu
        for m in (vs, vu):
            self.assertEqual(m.masked("abcdef123456"), "●●●●●●●●")
            self.assertNotIn("3456", m.masked("abcdef123456"))

    def test_the_kept_keyboard_of_the_game_is_the_drawn_one(self):
        """The game's keyboard is kept as one picture and drawn again only when a key changes: the same pixels as
        drawing it on every frame, through key presses, a wrong key and the notes coming."""
        import numpy as np

        def run(keep):
            clock = {"t": 1_800_010_800.0, "m": 10_000.0}
            with mock.patch.multiple(time, time=lambda: clock["t"], monotonic=lambda: clock["m"]):
                app = make_app(self.mod, (800, 480), "he")
                import random
                app.char.rnd = random.Random(1)
                app.screen.pub = mock.Mock()
                if not keep:
                    app.game_kb_key = lambda *a: None
                app.go("game")
                app.game_loading = False
                song = dict(SONG, notes=[[60 + (i * 5) % 13, 0.4] for i in range(40)])
                app.game_start(app.t(), song=song)
                shots = []
                for i in range(120):
                    clock["t"] += 1 / 30
                    clock["m"] += 1 / 30
                    if i % 9 == 0 and app.game and app.game["done"] is None:
                        o = app.game["obs"][min(app.game["i"], len(app.game["obs"]) - 1)]
                        app.screen.flash[o["key"] % 12] = clock["t"]
                        app.game_touched(o["key"] if i % 27 else (o["key"] + 3) % 12)
                    app.draw()
                    if i % 6 == 5:
                        shots.append(pygame.surfarray.array3d(app.cv.surf).astype(int))
            return shots, app
        kept, app = run(True)
        drawn, _ = run(False)
        self.assertIsNotNone(app.__dict__.get("_kb_cache"))
        for a, b in zip(kept, drawn):
            self.assertLessEqual(int((np.abs(a - b).max(axis=2) > 6).sum()), 0)

    def test_a_light_swipe_turns_about_s_page(self):
        app = make_app(self.mod, lang="en")
        app.open_about()
        app.draw()
        page = app.about_page
        app.pointer_down(500, 300)
        app.pointer_up(470, 310)                       # 30 across, leaning 10 down
        self.assertEqual(app.about_page, (page + 1) % 9)
        app.pointer_down(500, 300)
        app.swipe_at = time.monotonic()
        app.pointer_up(522, 305)                       # a quick flick of 22
        self.assertEqual(app.about_page, page)


if __name__ == "__main__":
    unittest.main()
