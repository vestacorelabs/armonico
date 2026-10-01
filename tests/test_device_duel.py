"""The game's duel (device/ui/views_game.py): the song cut into phrases, the figure plays every other one on the
device's fx channel, the player answers, and each round goes to the more exact of the two."""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
try:
    from test_device_ui import load_screen, make_app, pygame
except Exception:
    pygame = None

# 24 notes: three breaths (a long step) after the 6th, the 12th and the 18th
STEPS = ([0.4] * 5 + [1.0]) * 4
SONG = {"ok": True, "name": "ode_to_joy", "why": "fading",
        "notes": [[60 + (i * 2) % 12, s] for i, s in enumerate(STEPS)]}


def vg():
    return next(m for n, m in sys.modules.items() if n.endswith("views_game") and hasattr(m, "duel_phrases"))


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


@unittest.skipIf(pygame is None, "pygame is not installed")
class Phrases(unittest.TestCase):
    def setUp(self):
        make_app(load_screen(), (800, 480), "en")

    def test_cut_at_the_breaths_even_and_the_last_is_the_players(self):
        V = vg()
        self.assertEqual(V.duel_phrases(STEPS), [0, 6, 12, 18])
        for n in range(8, 60):
            steps = [0.5] * n
            starts = V.duel_phrases(steps)
            self.assertEqual(len(starts) % 2, 0, n)
            ends = starts[1:] + [n]
            sizes = [b - a for a, b in zip(starts, ends)]
            self.assertTrue(all(s >= V.DUEL_MIN for s in sizes), (n, sizes))


@unittest.skipIf(pygame is None, "pygame is not installed")
class Duel(unittest.TestCase):
    def setUp(self):
        mod = load_screen()
        self.app = make_app(mod, (800, 480), "he")
        self.app.clock = Clock()
        self.app.t = self.app.clock
        self.app.screen.pub = mock.Mock()
        self.app.go("game")
        self.app.game_loading, self.app.game_song = False, dict(SONG)
        self.app.st["game_duel"] = True
        self.app.st["game_tempo"] = 1.0
        self.app.game_tempo = 1.0

    def run_for(self, secs, step=0.02, play=False):
        a = self.app
        end = a.clock.now + secs
        while a.clock.now < end:
            a.clock.now += step
            g = a.game
            if play and g and g["done"] is None and g["i"] < len(g["obs"]):
                o = g["obs"][g["i"]]
                if o.get("who") == "me" and abs(g["clock"] + step - o["at"]) < step / 2 + 1e-9:
                    a.game_tick(a.clock.now)
                    a.game_key(o["key"], a.clock.now, late=0.0)
                    continue
            a.game_tick(a.clock.now)

    def test_she_plays_her_phrase_on_the_fx_channel(self):
        a = self.app
        a.game_start(a.clock.now, song=a.game_song)
        g = a.game
        self.assertEqual([o["who"] for o in g["obs"][:7]], ["her"] * 6 + ["me"])
        g["duel"]["skill"] = 1.0
        g["duel"]["rng"].random = lambda: 0.0               # every note of hers perfect
        self.run_for(g["obs"][5]["at"] + 0.05)
        self.assertEqual(g["i"], 6)
        sent = [c.args[1] for c in a.screen.pub.call_args_list if c.args[0].endswith("/device/note")]
        self.assertEqual(len([s for s in sent if s.startswith("duelon")]), 6)
        self.assertFalse([s for s in sent if s.startswith("on ")], "never sent as a key played")
        self.assertEqual(g["lives"], 5)

    def test_a_key_in_her_phrase_is_only_heard(self):
        a = self.app
        a.game_start(a.clock.now, song=a.game_song)
        g = a.game
        self.run_for(g["obs"][1]["at"] - 0.1)
        a.game_key(7, a.clock.now)
        self.assertIsNone(g["wrong_key"])
        self.assertEqual(g["n"], 0)

    def test_a_round_to_the_more_exact_and_no_lives_lost(self):
        a = self.app
        a.game_start(a.clock.now, song=a.game_song)
        g = a.game
        d = g["duel"]
        d["rng"].random = lambda: 0.99                       # she misses every note
        self.run_for(g["obs"][11]["at"] + 0.05, play=True)
        self.run_for(1.0)
        self.assertEqual(d["wins"], [1, 0])
        self.assertEqual(d["banner"][0], a.tr("g.roundMe"))
        # now the player misses the second answer: hers were all misses too, so even; nothing costs a life
        d["rng"].random = lambda: 0.0
        self.run_for(g["obs"][-1]["at"] + 2.0)
        self.assertIsNotNone(g["done"])
        self.assertFalse(g["out"])
        self.assertEqual(g["lives"], 5)
        self.assertEqual(d["wins"], [1, 1])
        self.assertGreater(d["skill"], 0.0)
        self.assertIn("duel_skill", a.st)
        a.draw()                                             # the duel's card draws

    def test_the_chip_switches_it_before_a_song_only(self):
        a = self.app
        a.duel_toggle()
        self.assertFalse(a.duel_on())
        a.game_start(a.clock.now, song=a.game_song)
        self.assertIsNone(a.game["duel"])
        a.duel_toggle()                                      # in the middle of a song: nothing
        self.assertFalse(a.duel_on())

    def test_other_themes_say_armonico(self):
        a = self.app
        a.screen.settings["theme"] = "classic"
        a.st["theme"] = "classic"
        self.assertIn("Armonico", a.duel_tr("g.roundHer"))
        a.screen.settings["theme"] = "anime"
        a.st["theme"] = "anime"
        if getattr(a, "theme", None) == "anime":
            self.assertEqual(a.duel_tr("g.roundHer"), a.tr("g.roundHer"))

    def test_the_first_key_of_an_answer_played_early_is_judged(self):
        """Quick notes (0.25 s apart): the answer's first key, a little early, comes while her last note is still to
        come. Her note is played then and the key judged; before, the key was dropped and its note missed."""
        a = self.app
        a.game_start(a.clock.now, song=dict(SONG, notes=[[60 + (i * 2) % 12, 0.25] for i in range(16)]))
        g = a.game
        self.assertEqual([o["who"] for o in g["obs"][:5]], ["her"] * 4 + ["me"])
        g["duel"]["rng"].random = lambda: 0.0
        first = g["obs"][4]
        self.run_for(first["at"] - 0.28 - g["clock"], step=0.01)
        self.assertEqual(g["i"], 3, "her last note still to come")
        a.game_key(first["key"], a.clock.now, late=0.0)
        self.assertEqual(g["i"], 5, "her last note played and the key judged")
        self.assertEqual(g["duel"]["her"][0], 4.0)
        self.assertGreater(g["duel"]["me"].get(1, 0.0), 0.0)
        self.run_for(g["obs"][10]["at"] - g["clock"] + 0.01, step=0.01)     # in her second phrase
        self.assertEqual(g["obs"][g["i"]]["who"], "her")
        g["wrong_key"] = None
        a.game_key(11, a.clock.now, late=0.0)
        self.assertIsNone(g["wrong_key"], "any other key in her phrase is only heard")

    def test_her_notes_let_go_when_the_game_is_left(self):
        a = self.app
        a.game_start(a.clock.now, song=a.game_song)
        g = a.game
        g["duel"]["rng"].random = lambda: 0.0
        self.run_for(g["obs"][0]["at"] + 0.01)
        self.assertTrue(a.game_her_held)
        a.go("rest")
        a.game_band_sync()
        self.assertEqual(a.game_her_held, [])
        sent = [c.args[1] for c in a.screen.pub.call_args_list if c.args[0].endswith("/device/note")]
        self.assertTrue(any(s.startswith("dueloff") for s in sent))

    def test_the_corner_and_the_notes_draw(self):
        a = self.app
        a.game_start(a.clock.now, song=a.game_song)
        for _ in range(3):
            self.run_for(0.7)
            a.draw()


if __name__ == "__main__":
    unittest.main()
