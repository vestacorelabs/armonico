"""15.12.2026: the rules every song keeps on Armonico Pi's 13 keys, for the songs that come with it and for any song
that comes later (a download, a file of the player's own), checked on random tunes:
- every note on the 13 keys, C to the high C;
- a white-key tune as on the 61 keys: each note on the key of its own name, no black key, and a note that fits
  where it is stays there (only a note past the keys goes an octave);
- in the game each key has one sound, and the keys sound in order (key 8 is never key 1's C)."""
import os
import random
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lessons"))
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
import piano_game as game  # noqa: E402

WHITE = (0, 2, 4, 5, 7, 9, 11)


def tune_of(rnd, white):
    base, span = rnd.randint(40, 84), rnd.choice([5, 9, 12, 17, 24])
    cur, out = base, []
    for _ in range(rnd.randint(1, 60)):
        cur = max(base - span // 2, min(base + span // 2, cur + rnd.choice([-7, -4, -2, -1, 0, 1, 2, 4, 7, 12, -12])))
        x = cur
        while white and x % 12 not in WHITE:
            x += 1
        out.append(x)
    return out


class PlacementRules(unittest.TestCase):
    def test_random_tunes_keep_the_rules(self):
        rnd = random.Random(15122026)
        with mock.patch.object(game, "IS_DEVICE", True), mock.patch.object(game, "kb_range", return_value=None):
            for _ in range(400):
                tune = tune_of(rnd, rnd.random() < 0.6)
                rhythm = [(rnd.choice([0.25, 0.5, 1.0]), 0) for _ in tune]
                k, placed = game.fit_device(list(tune), rhythm)
                self.assertEqual(len(placed), len(tune))
                self.assertTrue(all(60 <= p <= 72 for p in placed), tune)
                game.lesson_change(tune, rhythm, placed)
                if game.all_white(tune):
                    self.assertFalse(any(game.is_black(p) for p in placed), tune)
                    # moved whole to a white height (18.12.2026: any one, the one with the most on the keys)
                    self.assertEqual([p % 12 for p in placed], [(x + k) % 12 for x in tune], tune)
                    self.assertTrue(all(p == x + k for p, x in zip(placed, tune) if 60 <= x + k <= 72), tune)

    def test_in_the_game_each_key_has_one_sound_in_order(self):
        import mido
        rnd = random.Random(1512)
        with tempfile.TemporaryDirectory() as d, mock.patch.object(game, "MIDI_DIR", Path(d)), \
                mock.patch.object(game, "IS_DEVICE", True), mock.patch.object(game, "kb_range", return_value=None), \
                mock.patch.object(game, "load_shortcuts", return_value={}):
            for i in range(25):
                tune = tune_of(rnd, i % 2 == 0)
                mid = mido.MidiFile(ticks_per_beat=480)
                tr = mido.MidiTrack()
                for x in tune:
                    tr.append(mido.Message("note_on", note=x, velocity=90, time=0))
                    tr.append(mido.Message("note_off", note=x, velocity=0, time=480))
                mid.tracks.append(tr)
                name = f"rule_{i}"
                mid.save(str(Path(d) / f"{name}.mid"))
                getattr(game, "_SONG_CACHE", {}).clear()
                _song, notes, _r, _s, _src, shift = game.load_song(name)
                heights = game.game_heights(name, notes, shift)
                # 18.12.2026: each note heard at the song's own height (its steps as the tune has them), on the key
                # of its own name; only the key folds
                self.assertEqual([h % 12 for h in heights], [n % 12 for n in notes], tune)
                self.assertEqual([b - a for a, b in zip(heights, heights[1:])], [b - a for a, b in zip(tune, tune[1:])], tune)
            getattr(game, "_SONG_CACHE", {}).clear()


if __name__ == "__main__":
    unittest.main()
