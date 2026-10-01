"""The lesson engine's review of 18.12.2026: each test is one finding, failing before its fix.

    python3 -m pytest -q tests/test_review_181218.py
"""
import json
import re
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lessons"))

import piano_game as game          # noqa: E402
import piano_lang                  # noqa: E402


class FakePort:
    """A keyboard input: each read gives the next batch of keys."""

    def __init__(self, batches):
        self.batches = list(batches)

    def iter_pending(self):
        out = self.batches.pop(0) if self.batches else []
        return [mock.Mock(type="note_on", velocity=90, note=n) for n in out]

    def close(self):
        pass


class Measure(unittest.TestCase):
    def tearDown(self):
        with game.MEASURE_LOCK:
            game.MEASURE.update(port=None, low=None, high=None, state="idle", why="")

    def test_a_measure_started_again_stops_the_one_before(self):
        """Measure pressed again while one ran: the first thread never saw its cancel ("low" came back at once) and
        went on writing keys into the same MEASURE as the second one."""
        first_started, release = threading.Event(), threading.Event()
        old = FakePort([])

        def first_iter():
            first_started.set()
            release.wait(2)
            return [mock.Mock(type="note_on", velocity=90, note=10)]   # a key that belongs to the old run
        old.iter_pending = first_iter
        ports = iter([old, FakePort([[40], [], [80]])])     # [] is read when the first key is let go
        with mock.patch.object(game, "keyboard_names", return_value=["Kb"]), \
                mock.patch.object(game.mido, "get_input_names", return_value=["Kb 20:0"]), \
                mock.patch.object(game.mido, "open_input", side_effect=lambda *a, **k: next(ports)), \
                mock.patch.object(game.time, "sleep", lambda s: None):
            self.assertTrue(game.measure_start("Kb"))
            self.assertTrue(first_started.wait(2))
            self.assertTrue(game.measure_start("Kb"))
            end = time.time() + 3
            while game.MEASURE["state"] != "done" and time.time() < end:
                time.sleep(0.01)
            release.set()
            time.sleep(0.1)                                   # the old thread wakes, and must write nothing
        self.assertEqual(game.MEASURE["state"], "done")
        self.assertEqual((game.MEASURE["low"], game.MEASURE["high"]), (40, 80))


class Files(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def test_progress_that_is_not_an_object_is_no_progress(self):
        f = self.dir / "lessons.json"
        f.write_text("[1, 2]")
        with mock.patch.object(game, "progress_file", return_value=f):
            self.assertEqual(game.load_progress(), {})

    def test_overrides_that_are_not_an_object_draw_the_page_all_the_same(self):
        f = self.dir / "text_overrides.json"
        f.write_text('["x"]')
        self.assertEqual(game._read_overrides(f), {"en": {}, "he": {}})


class Wording(unittest.TestCase):
    def test_the_page_finds_the_note_named_in_hebrew(self):
        """The lesson screen shows "Note 7 is 10" in the labels chosen (C D E...); it looked for the Hebrew "תו 7 הוא",
        while the engine writes "הצליל ה-7 הוא", so in Hebrew the key kept its number."""
        he = piano_lang.HE["Stuck. Note {i} is {key}"].format(i=7, key="10")
        m = re.search(r"const said = \(s\.msg \|\| ''\)\.replace\(/(.+?)/, \(all", game.PAGE)
        self.assertIsNotNone(m)
        pattern = m.group(1).replace("\\\\", "\\")
        got = re.search(pattern, he)
        self.assertIsNotNone(got, (pattern, he))
        self.assertEqual(got.groups(), ("7", "10"))
        self.assertIsNotNone(re.search(pattern, "Stuck. Note 7 is 10"))

    def test_lesson_refusal_reasons_have_hebrew(self):
        for text in ("No song named: {name}", "No melody was found in it", "The file could not be read: {e}",
                     game.WIDE_WHY):
            self.assertIn(text, piano_lang.HE)


if __name__ == "__main__":
    unittest.main()


class LessonRefusedAfterQueue(unittest.TestCase):
    """18.12.2026: a lesson turned away inside the engine (a song not worked out yet, too wide) was told only to
    Telegram; the screen waited 8 seconds and the load test 2 minutes. The reason goes on pianoDevice/lesson/refused."""

    def test_every_refusal_before_the_start_is_published(self):
        src = (ROOT / "lessons" / "piano_game.py").read_text(encoding="utf-8")
        body = src[src.index("    def _lesson(self, chat, args):"):]
        body = body[:body.index('self.status("lesson", song)')]
        self.assertGreaterEqual(body.count("self.lesson_refused("), 8)
        self.assertNotRegex(body, r"self\.reply\([^\n]*\)\n\s+return\n")
        self.assertIn('self.pub(TOPICS + "/lesson/refused"', src)

    def test_the_screen_and_the_load_test_follow_it(self):
        screen = (ROOT / "device" / "screen.py").read_text(encoding="utf-8")
        soak = (ROOT / "device" / "soak.py").read_text(encoding="utf-8")
        self.assertIn('(TOPICS + "/lesson/refused", 0)', screen)
        self.assertIn('topic == TOPICS + "/lesson/refused"', screen)
        self.assertIn('TOPICS + "/lesson/refused" in self.retained', soak)

    def test_the_published_reason_has_no_sign_before_it(self):
        sent = []
        fake = type("E", (), {"reply": lambda self, t: None, "pub": lambda self, t, m, retain=False: sent.append((t, m))})()
        game.Engine.lesson_refused(fake, "❌ The song is too wide")
        self.assertEqual(sent, [(game.TOPICS + "/lesson/refused", "The song is too wide")])
