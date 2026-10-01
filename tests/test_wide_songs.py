"""A song too wide for the 13 keys (21.11.2026): not added and not a lesson on the Armonico Pi, unless a USB keyboard
is connected and its range was measured; then it is played on that range with every step kept."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lessons"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import mido                        # noqa: E402
import piano_game as game          # noqa: E402

try:
    from test_device_ui import load_screen, make_app, pygame
except Exception:                  # pragma: no cover
    pygame = None

# a tune that jumps up and down two octaves: no height puts it on 13 keys
WIDE = [48, 72, 50, 74, 52, 76, 53, 77, 55, 79, 57, 81, 59, 83, 60, 84]
NARROW = [60, 62, 64, 65, 67, 69, 71, 72]


def song(path, notes):
    m = mido.MidiFile()
    tr = mido.MidiTrack()
    m.tracks.append(tr)
    for n in notes:
        tr.append(mido.Message("note_on", note=n, velocity=80, time=0))
        tr.append(mido.Message("note_off", note=n, velocity=0, time=240))
    m.save(str(path))


class Engine(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp())
        (self.t / "songs").mkdir()
        song(self.t / "songs" / "Wide.mid", WIDE)
        song(self.t / "songs" / "Narrow.mid", NARROW)
        self.settings = {}
        for p in (mock.patch.object(game, "MIDI_DIR", self.t / "songs"),
                  mock.patch.object(game, "_SONG_DISK", self.t / "songs_cache.json"),
                  mock.patch.object(game, "_SONG_CACHE", {}),
                  mock.patch.object(game, "_SONG_WARM", {"started": True, "done": True}),
                  mock.patch.object(game, "IS_DEVICE", True),
                  mock.patch.object(game, "device_settings", lambda: dict(self.settings))):
            p.start()
            self.addCleanup(p.stop)

    def test_the_rule_is_by_the_steps_that_change(self):
        change, span = game.song_width("Wide")
        self.assertGreater(change, game.WIDE_STEPS)
        self.assertEqual(span, 36)
        self.assertEqual(game.song_width("Narrow"), (0.0, 12))

    def test_a_wide_song_is_said_in_the_big_keyboard_s_numbers(self):
        """25.12.2026: the keyboard connected is numbered from its first white key to its last, as in the regular
        install; a song on it reads those numbers, one on the 13 keys reads 1 to 8."""
        src = Path(game.__file__).read_text(encoding="utf-8")
        self.assertIn("d.dataset.n = ++k", src)
        self.assertNotIn("FIRST + 12 ? 8", src)
        self.assertFalse(game.past_the_keys(NARROW))
        self.assertTrue(game.past_the_keys(WIDE))
        with mock.patch.object(game, "IS_DEVICE", False):
            self.assertFalse(game.past_the_keys(WIDE))

    def test_without_a_measured_keyboard_it_is_not_a_lesson(self):
        got = {s["name"]: s for s in game.song_list()}
        self.assertEqual(got["Wide"]["total"], 0)
        self.assertEqual(got["Wide"]["problem"], game.tr(game.WIDE_WHY))
        self.assertGreater(got["Narrow"]["total"], 0)
        self.assertFalse(game.song_check(self.t / "songs" / "Wide.mid")["ok"])
        self.assertTrue(game.song_check(self.t / "songs" / "Narrow.mid")["ok"])

    def test_a_measured_keyboard_takes_it_on_its_range_unchanged(self):
        self.settings["kb_range"] = [36, 96]                 # 61 keys, C2 to C7
        got = {s["name"]: s for s in game.song_list()}
        self.assertGreater(got["Wide"]["total"], 0)
        self.assertIsNone(got["Wide"]["problem"])
        _, notes, *_ = game.load_song("Wide")
        steps = [b - a for a, b in zip(notes, notes[1:])]
        self.assertEqual(steps, [b - a for a, b in zip(WIDE, WIDE[1:])], "every step kept")
        self.assertTrue(36 <= min(notes) and max(notes) <= 96)
        self.settings["kb_range"] = [48, 72]                 # two octaves: still too narrow for this one
        self.assertTrue(game.too_wide(*game.song_width("Wide")))

    def test_a_range_moves_by_octaves_first(self):
        self.assertEqual(game.range_shift([60, 84], 36, 96), 0)
        self.assertEqual(game.range_shift([30, 50], 36, 96), 12)
        self.assertIsNone(game.range_shift([30, 100], 36, 96))


@unittest.skipIf(pygame is None, "pygame is not installed")
class Measure(unittest.TestCase):
    def test_a_keyboard_found_is_offered_the_measuring_and_its_range_goes_to_the_engine(self):
        app = make_app(load_screen())
        app.keyboards = ["Digital Keyboard"]
        app.pick_keyboard("Digital Keyboard")
        app.go("rest")
        app.follow_input()
        self.assertIn("Digital Keyboard", app.confirm["text"])
        self.assertIsNone(app.st.get("kb_range"))
        app.answer(True)
        self.assertEqual((app.view, app.page), ("settings", "range"))
        app.follow_input()
        self.assertEqual(app._test_sent, "quiet", "the keys play nothing while it is measured")
        app.mqtt_event("piano/device/test/usb", '{"name": "Digital Keyboard", "note": 96}')
        app.mqtt_event("piano/device/test/usb", '{"name": "Digital Keyboard", "note": 36}')
        cells = app.settings_cells()["range"]
        self.assertEqual(cells[0][1], "C2")
        self.assertEqual(cells[1][1], "C7")
        cells[2][3]()
        self.assertEqual(app.st["kb_ranges"], {"Digital Keyboard": [36, 96]})
        self.assertEqual(app.page, "kbd")
        app.follow_input()
        self.assertEqual(app.st["kb_range"], [36, 96])
        app.keyboards = []                                   # unplugged: no range for the engine
        app.follow_input()
        self.assertIsNone(app.st["kb_range"])
        app.draw()



class OnTheScreen(unittest.TestCase):
    def test_an_added_song_with_no_lesson_here_is_listed_and_the_message_says_it_was_saved(self):
        """25.12.2026: it was kept in the folder and shown nowhere, after a message that read as a failure."""
        self.assertIn("const kept = o.songs.filter(s => !s.total && s.problem && !s.system);", game.PAGE)
        self.assertIn("concat(LV_FILTER === 'all' ? kept : [])", game.PAGE)
        self.assertIn("{name} is saved in your songs, to listen to.", game.PAGE)


@unittest.skipIf(pygame is None, "pygame is not installed")
class Unplugged(unittest.TestCase):
    def test_an_added_song_stays_in_the_devices_list_when_the_keyboard_is_unplugged(self):
        """25.12.2026: it was gone the moment the keyboard was unplugged, and looked deleted."""
        app = make_app(load_screen())
        sc = app.screen
        sc.engine.overview["songs"] += [
            {"name": "mine", "total": 0, "learned": 0, "problem": "Too wide", "wide": True, "system": False},
            {"name": "rondo", "total": 0, "learned": 0, "problem": "Too wide", "wide": True, "system": True},
            {"name": "new", "total": 0, "learned": 0, "problem": "", "system": False, "reading": True}]
        app.go("songs")
        self.assertEqual([s["name"] for s in sc.songs()], ["ode_to_joy", "fur_elise", "mine"])
        app.draw()
        sc.say = mock.Mock()
        sc.engine.post.reset_mock()
        sc.start_lesson("mine")
        sc.say.assert_called_once_with("Too wide", 5)
        self.assertFalse([c for c in sc.engine.post.call_args_list if c.args[0] == "/lesson"])
        app.go("rest")
        self.assertNotIn("mine", [s["name"] for s in sc.songs()], "never offered as a lesson elsewhere")


class ExternalKeyboard(unittest.TestCase):
    """25.12.2026: the lesson page drew the device's 13 keys only, also with a USB keyboard connected and measured."""

    def shown(self, st):
        game._KBX[0] = 0
        with mock.patch.object(game, "device_settings", return_value=st):
            return game.device_keyboard()

    def test_the_engine_gives_the_page_a_measured_keyboard_only(self):
        self.assertEqual(self.shown({"kb_shown": {"name": "K", "range": [48, 72]}}), {"name": "K", "low": 48, "high": 72})
        for bad in ({}, {"kb_shown": None}, {"kb_shown": []}, {"kb_shown": {"name": "K"}},
                    {"kb_shown": {"name": "K", "range": [72, 48]}}, {"kb_shown": {"range": ["a", 3]}}):
            self.assertIsNone(self.shown(bad), bad)

    @unittest.skipIf(pygame is None, "pygame is not installed")
    def test_the_device_says_which_keyboard_is_connected_and_measured(self):
        app = make_app(load_screen())
        app.st["kb_ranges"] = {"K": [48, 72]}
        app.keyboards = ["K"]
        app.pick_keyboard("K")
        app.follow_range()
        self.assertEqual(app.st["kb_shown"], {"name": "K", "range": [48, 72]})
        app.keyboards = ["never measured"]
        app.follow_range()
        self.assertIsNone(app.st["kb_shown"])
        app.keyboards = []
        app.follow_range()
        self.assertIsNone(app.st["kb_shown"])


class TwelveKeys(unittest.TestCase):
    """21.12.2026: the ESP32 key ring is one octave of 12 keys, C to B. The device's measuring took only 13 and up, so it
    could never be kept and was offered again at every connection."""

    def test_a_12_key_keyboard_is_kept_and_the_lessons_stay_on_the_13_keys(self):
        import sys
        sys.path.insert(0, str(ROOT / "device"))
        from ui import views_extra as V
        self.assertEqual(V.KB_MIN_SPAN, 11)

        class S(V.ExtraViews):
            st = {"kb_ranges": {"ring": [60, 71], "tiny": [60, 70]}}
        self.assertEqual(S().kb_ranges(), {"ring": [60, 71]})
        with mock.patch.object(game, "device_settings", return_value={"kb_range": [60, 71]}):
            self.assertIsNone(game.kb_range())          # narrower than the 13 keys: songs keep the device's places

if __name__ == "__main__":
    unittest.main()
