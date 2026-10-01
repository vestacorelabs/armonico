"""The game's band and the search's preview, asked of a real lesson screen server on a real socket.

/game/band carries the time of every note of the song (a whole song now): a body of more than 500 bytes was refused
with 413 before, and the game played on with no band. /songs/preview plays a song found online from memory, without
saving it among the songs.
"""
import http.client
import io
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent

TMP = Path(tempfile.mkdtemp(prefix="armonico-test-"))
os.environ.setdefault("DATA_DIR", str(TMP / "data"))
os.environ.setdefault("SONGS_DIR", str(TMP / "songs"))
os.environ.setdefault("RUN_DIR", str(TMP / "run"))
os.environ["SCREEN_CODE"] = "on"
os.environ["MQTT_ADMIN_SECRET"] = "secret-for-the-test"

import sys                                      # noqa: E402
sys.path.insert(0, str(ROOT / "lessons"))
import piano_game as game                       # noqa: E402

from http.server import ThreadingHTTPServer     # noqa: E402


def free_port():
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def tune():
    import mido
    mid = mido.MidiFile(ticks_per_beat=480)
    tr = mido.MidiTrack()
    for n in (60, 62, 64):
        tr.append(mido.Message("note_on", channel=0, note=n, velocity=80, time=0))
        tr.append(mido.Message("note_off", channel=0, note=n, velocity=0, time=60))
    mid.tracks.append(tr)
    buf = io.BytesIO()
    mid.save(file=buf)
    return buf.getvalue()


class GameAndPreview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.port = free_port()
        cls.server = ThreadingHTTPServer(("127.0.0.1", cls.port), game.UIHandler)
        cls.server.daemon_threads = True
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.code = game.screen_code()
        # the engine running, as it is when the screen asks (without it every action is 503)
        cls.was = (game.LIVE_OUT, game.ENGINE)
        game.LIVE_OUT, game.ENGINE = mock.Mock(), mock.Mock()
        game.ENGINE.unplugged = threading.Event()      # the keyboard in (lesson_blocked reads it, 18.12.2026)

    @classmethod
    def tearDownClass(cls):
        game.LIVE_OUT, game.ENGINE = cls.was
        cls.server.shutdown()
        game.PREVIEW.stop()
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        game.set_code_on(True)
        game.FAILS.clear()

    def ask(self, method, path, body=None, cookie=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        headers = {"Host": f"127.0.0.1:{self.port}"}
        if cookie:
            headers["Cookie"] = cookie
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        conn.request(method, path, data, headers)
        answer = conn.getresponse()
        return answer.status, answer.getheader("Set-Cookie"), answer.read()

    def unlock(self):
        status, set_cookie, _ = self.ask("POST", "/code", {"code": self.code})
        self.assertEqual(status, 200)
        return "armonico_pass=" + set_cookie.split("armonico_pass=")[1].split(";")[0]

    def test_the_band_of_a_whole_song_is_taken(self):
        cookie = self.unlock()
        body = {"song": "eine_kleine_nachtmusik", "ats": [round(3.0 + i * 0.4567, 4) for i in range(150)],
                "zero": time.monotonic(), "id": "3-12345.678"}
        self.assertGreater(len(json.dumps(body)), 500)
        with mock.patch.object(game.GAME_BAND, "start", return_value=False) as start:
            status, _, raw = self.ask("POST", "/game/band", body, cookie)
        self.assertEqual(status, 200, raw)
        self.assertEqual(len(start.call_args.args[1]), 150)
        too_big = dict(body, ats=[123456.7891] * 3000)
        self.assertEqual(self.ask("POST", "/game/band", too_big, cookie)[0], 413)   # still a cap, only a bigger one

    def test_the_band_is_built_ahead_and_used_when_it_starts(self):
        """18.12.2026: /game/band/prepare builds the band's plan while the song waits for its first key; /game/band
        then starts on it without reading the file again (built at that key, it took the Pi's time as the song began)."""
        cookie = self.unlock()
        band = game.GameBand()
        plan = {"segs": [[]] * 4, "gaps": [0.5] * 4, "setup": []}
        with mock.patch.object(game, "GAME_BAND", band), mock.patch.object(band, "plan", return_value=plan) as built:
            status, _, raw = self.ask("POST", "/game/band/prepare", {"song": "ode_to_joy", "count": 4}, cookie)
            self.assertEqual(status, 200, raw)
            end = time.monotonic() + 2
            while band.ready is None and time.monotonic() < end:
                time.sleep(0.01)
            self.assertIs(band.ready_plan("ode_to_joy", 4), plan)
            self.assertIsNone(band.ready_plan("ode_to_joy", 5))       # another length: built again at the start
            self.assertTrue(band.start("ode_to_joy", [1.0, 1.5, 2.0, 2.5], time.monotonic() + 5, "1-1"))
            band.stop()
        self.assertEqual(built.call_count, 1)                          # once, ahead, not again at the start

    def test_a_lesson_from_the_screen_waits_for_its_count_down(self):
        """The device's screen counts down 3 seconds (ready): the engine makes the lesson ready and its first sound
        waits for the end of the count. Clamped to 5 s; nothing asked, no wait."""
        cookie = self.unlock()
        for ready, want in ((3, 3.0), (60, 5.0), (None, 0.0)):
            body = {"song": "ode_to_joy"} if ready is None else {"song": "ode_to_joy", "ready": ready}
            with mock.patch.object(game, "claim_lesson", return_value=True), mock.patch.object(game, "REPLAY"), \
                    mock.patch.object(game, "lesson_refusal", return_value=None):
                before = time.time()
                status, _, raw = self.ask("POST", "/lesson", body, cookie)
            self.assertIn(status, (200, 204), raw)
            at = game.LESSON_READY_AT[0]
            if want:
                self.assertAlmostEqual(at - before, want, delta=0.5)
            else:
                self.assertEqual(at, 0.0)
        game.LESSON_READY_AT[0] = 0.0

    def test_a_lesson_is_refused_at_once_while_the_alarm_rings_or_the_keyboard_is_out(self):
        """18.12.2026: 409 {"why", "error"} at once, nothing queued; before, it was queued and failed in the engine.
        The Armonico Pi's own keys are never unplugged: there only the alarm refuses."""
        cookie = self.unlock()
        queued = mock.Mock()
        alarm = Path(tempfile.mkdtemp()) / "alarm_flag"
        try:
            with mock.patch.object(game.ENGINE, "cmds", queued), mock.patch.object(game, "REPLAY"), \
                    mock.patch.object(game, "lesson_refusal", return_value=None), \
                    mock.patch.object(game, "FLAG_ALARM", alarm), \
                    mock.patch.object(game, "tr", lambda t, **kw: game.translate("he", t, **kw)):
                alarm.write_text("1")
                status, _, raw = self.ask("POST", "/lesson", {"song": "ode_to_joy"}, cookie)
                self.assertEqual(status, 409, raw)
                self.assertEqual(json.loads(raw)["why"], "alarm")
                self.assertEqual(json.loads(raw)["error"], "השעון המעורר מנגן, השיעור לא התחיל")
                alarm.unlink()
                game.ENGINE.unplugged.set()
                for device, want in ((False, 409), (True, None)):
                    with mock.patch.object(game, "IS_DEVICE", device):
                        self.assertEqual((game.lesson_blocked() or (None,))[0], "keyboard" if want else None)
                with mock.patch.object(game, "IS_DEVICE", False):
                    status, _, raw = self.ask("POST", "/lesson", {"song": "ode_to_joy"}, cookie)
                self.assertEqual(status, 409, raw)
                self.assertEqual(json.loads(raw)["why"], "keyboard")
                self.assertEqual(json.loads(raw)["error"], "המקלדת לא מחוברת, השיעור לא התחיל")
                self.assertFalse(queued.put.called)
                self.assertFalse(game.LESSON_PENDING.is_set())
        finally:
            alarm.unlink(missing_ok=True)
            game.ENGINE.unplugged.clear()
            game.LESSON_PENDING.clear()

    def test_a_song_that_cannot_be_a_lesson_is_refused_before_it_is_queued(self):
        """18.12.2026: /lesson answered 204 for a song too wide for the 13 keys, one with no melody or no song at all;
        the engine then told only Telegram, and the device's screen and the load test waited for a lesson that never
        came. Now the screen hears why at once, and nothing is queued. A song not worked out yet still goes through."""
        cookie = self.unlock()
        game.MIDI_DIR.mkdir(parents=True, exist_ok=True)
        f = game.MIDI_DIR / "wide_tune.mid"
        f.write_bytes(tune())
        key = (f.stem, f.stat().st_mtime)
        queued = mock.Mock()
        try:
            with mock.patch.object(game.ENGINE, "cmds", queued), mock.patch.object(game, "REPLAY"):
                status, _, raw = self.ask("POST", "/lesson", {"song": "no_such_song"}, cookie)
                self.assertEqual(status, 404, raw)
                self.assertEqual(json.loads(raw)["why"], "no_song")
                for info, why in (((0, False, "no melody notes in the file", None, 0.0, 0), "no_melody"),
                                  ((5, False, None, "beginner", 0.3, 30), "wide")):
                    game._SONG_CACHE[key] = info
                    with mock.patch.object(game, "kb_range", return_value=None):
                        status, _, raw = self.ask("POST", "/lesson", {"song": "wide_tune"}, cookie)
                    self.assertEqual(status, 422, raw)
                    self.assertEqual(json.loads(raw)["why"], why)
                    self.assertFalse(game.LESSON_PENDING.is_set())      # nothing claimed: the next start is free
                self.assertFalse(queued.put.called)
                # a measured keyboard that takes the wide tune whole: a lesson again
                with mock.patch.object(game, "kb_range", return_value=(36, 96)):
                    self.assertIsNone(game.lesson_refusal("wide_tune"))
                game._SONG_CACHE.pop(key, None)                         # not worked out yet: the engine decides
                with mock.patch.object(game, "_song_disk_load", return_value={}):
                    self.assertIsNone(game.lesson_refusal("wide_tune"))
                game._SONG_CACHE[key] = (3, False, None, "beginner", 0.0, 7)
                status, _, raw = self.ask("POST", "/lesson", {"song": "wide_tune"}, cookie)
                self.assertIn(status, (200, 204), raw)
                self.assertTrue(queued.put.called)
        finally:
            game._SONG_CACHE.pop(key, None)
            game.LESSON_PENDING.clear()
            game.LESSON_READY_AT[0] = 0.0
            f.unlink(missing_ok=True)

    def test_a_found_song_is_heard_and_not_saved(self):
        cookie = self.unlock()
        url = game.DOWNLOAD_PREFIXES[0] + "x/tune.mid"
        with game.FOUND_LOCK:
            game.FOUND["tok"] = [("Tune", url, {"source": "Mutopia Project", "license": "Public Domain"})]
        sent = []
        with mock.patch.object(game, "_get", return_value=tune()), \
                mock.patch.object(game, "LIVE_OUT", mock.Mock(raw=lambda d: sent.append(tuple(d)))), \
                mock.patch.object(game, "keyboard_busy", return_value=False):
            status, _, raw = self.ask("POST", "/songs/preview", {"search": "tok", "id": 0}, cookie)
            self.assertEqual(status, 200, raw)
            self.assertTrue(json.loads(raw)["ok"])
            deadline = time.monotonic() + 3
            while not any(d[0] == 0x90 for d in sent) and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertTrue(any(d[0] == 0x90 for d in sent))
            self.assertEqual(self.ask("POST", "/songs/preview/stop", {}, cookie)[0] // 100, 2)
            self.assertIsNone(game.PREVIEW.playing())
            # Sound on this device: the screen gets the same 30 seconds as notes, to play them itself
            status, _, raw = self.ask("POST", "/songs/preview", {"search": "tok", "id": 0, "notes": True}, cookie)
            self.assertEqual([n[1] for n in json.loads(raw)["notes"]], [60, 62, 64])
            self.ask("POST", "/songs/preview/stop", {}, cookie)
        self.assertFalse(list(Path(os.environ["SONGS_DIR"]).glob("*.mid")) if Path(os.environ["SONGS_DIR"]).exists() else [])
        self.assertEqual(self.ask("POST", "/songs/preview", {"search": "gone", "id": 0}, cookie)[0], 404)
        self.assertEqual(self.ask("POST", "/songs/preview", {"search": "tok", "id": 0})[0], 401)   # never without a pass

    def test_a_song_of_this_piano_is_heard_on_the_screen_too(self):
        """Sound on this device: /songs/listen with notes gives the screen the song's notes, so a computer hears it
        (it played only on the keyboard before, and a computer heard nothing). Drums stay out, as on the keyboard."""
        import mido
        mid = mido.MidiFile(ticks_per_beat=480)
        tr = mido.MidiTrack()
        tr.append(mido.Message("note_on", channel=9, note=36, velocity=100, time=0))   # a drum
        for n in (60, 64):
            tr.append(mido.Message("note_on", channel=0, note=n, velocity=127, time=0))
            tr.append(mido.Message("note_off", channel=0, note=n, velocity=0, time=480))
        mid.tracks.append(tr)
        buf = io.BytesIO()
        mid.save(file=buf)
        notes = game.song_notes(buf.getvalue())
        self.assertEqual([n[1] for n in notes], [60, 64])
        self.assertAlmostEqual(notes[0][3], 0.5, delta=0.01)     # 480 ticks at 120 bpm
        self.assertAlmostEqual(notes[1][0], 0.5, delta=0.01)
        self.assertEqual(notes[0][2], 1.0)
        cookie = self.unlock()
        f = Path(os.environ["SONGS_DIR"]) / "heard_here.mid"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(buf.getvalue())
        with mock.patch.object(game, "find_midi", return_value=str(f)), \
                mock.patch.object(game, "keyboard_busy", return_value=False):
            status, _, raw = self.ask("POST", "/songs/listen", {"name": "heard_here", "notes": True}, cookie)
            self.assertEqual(status, 200, raw)
            self.assertEqual([n[1] for n in json.loads(raw)["notes"]], [60, 64])
            status, _, raw = self.ask("POST", "/songs/listen", {"name": "heard_here"}, cookie)
            self.assertNotIn("notes", json.loads(raw))         # sound off on the screen: the keyboard only
            self.ask("POST", "/songs/preview/stop", {}, cookie)
        f.unlink()


if __name__ == "__main__":
    unittest.main()
