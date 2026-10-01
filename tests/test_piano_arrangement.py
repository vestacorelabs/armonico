"""Every song is a piano arrangement (21.11.2026, review section 5): a file with other instruments is kept, each
of them moved to the grand piano and the drums taken out, in the file itself."""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lessons"))
import mido                                          # noqa: E402
from piano_numbers import to_piano, DRUM_CHANNEL     # noqa: E402


def song(path):
    mid = mido.MidiFile(ticks_per_beat=480)
    tune = mido.MidiTrack([mido.Message("program_change", channel=0, program=40, time=0),
                           mido.Message("control_change", channel=0, control=0, value=8, time=0)])
    for n in (60, 62, 64):
        tune += [mido.Message("note_on", channel=0, note=n, velocity=80, time=0),
                 mido.Message("note_off", channel=0, note=n, velocity=0, time=480)]
    drums = mido.MidiTrack([mido.Message("note_on", channel=DRUM_CHANNEL, note=36, velocity=90, time=0),
                            mido.Message("note_off", channel=DRUM_CHANNEL, note=36, velocity=0, time=240),
                            mido.Message("program_change", channel=1, program=57, time=240),
                            mido.Message("note_on", channel=1, note=48, velocity=70, time=0),
                            mido.Message("note_off", channel=1, note=48, velocity=0, time=480)])
    mid.tracks += [tune, drums]
    mid.save(str(path))


def at(track):
    """(absolute tick, message) for every message of a track."""
    t, out = 0, []
    for m in track:
        t += m.time
        out.append((t, m))
    return out


class ToPiano(unittest.TestCase):
    def test_every_instrument_becomes_the_piano_and_the_drums_go(self):
        f = Path(tempfile.mkdtemp()) / "band.mid"
        song(f)
        self.assertTrue(to_piano(f))
        mid = mido.MidiFile(str(f))
        msgs = [m for tr in mid.tracks for m in tr if not m.is_meta]
        self.assertEqual({m.program for m in msgs if m.type == "program_change"}, {0})
        self.assertEqual({m.value for m in msgs if m.type == "control_change" and m.control in (0, 32)}, {0})
        self.assertFalse([m for m in msgs if m.channel == DRUM_CHANNEL])
        self.assertEqual(sorted(m.note for m in msgs if m.type == "note_on"), [48, 60, 62, 64])
        # the drums' time is carried on: the trombone's note still starts at tick 480
        starts = [t for t, m in at(mid.tracks[1]) if m.type == "note_on"]
        self.assertEqual(starts, [480])

    def test_a_piano_file_is_left_as_it_is(self):
        f = Path(tempfile.mkdtemp()) / "band.mid"
        song(f)
        to_piano(f)
        before = f.read_bytes()
        self.assertFalse(to_piano(f))
        self.assertEqual(f.read_bytes(), before)

    def test_the_shipped_songs_are_piano_arrangements(self):
        for f in sorted((ROOT / "setup" / "music").glob("*.mid")):
            mid = mido.MidiFile(str(f))
            msgs = [m for tr in mid.tracks for m in tr if not m.is_meta]
            self.assertFalse([m for m in msgs if m.type == "program_change" and m.program], f.name)
            self.assertFalse([m for m in msgs if m.channel == DRUM_CHANNEL], f.name)


if __name__ == "__main__":
    unittest.main()
