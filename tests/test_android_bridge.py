"""The Android bridge (android/app/src/main/python/armonico_android/bridge.py), driven directly
with a stand-in for the keyboard and one for the broker: the same topics and replies as the shell
bridge for songs, the alarm, the stop key, pause, shortcuts, learning, the keyboard going away,
the guarded reset, and the parser of the keyboard's raw bytes."""
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "android" / "app" / "src" / "main" / "python"))
sys.path.insert(0, str(ROOT / "lessons"))

from armonico_android import bridge as B  # noqa: E402


class FakeLink:
    def __init__(self):
        self.conn = True
        self.sent = []

    def send(self, b):
        if not self.conn:
            raise IOError("gone")
        self.sent.append(bytes(b))
        return True

    def isConnected(self):
        return self.conn

    def deviceName(self):
        return "Test Piano"

    def reopen(self):
        pass

    def status(self, j):
        pass


class FakeMqtt:
    def __init__(self):
        self.out = []

    def publish(self, topic, payload, qos=0, retain=False):
        self.out.append((topic, payload, retain))

    def subscribe(self, *a):
        pass

    def reconnect(self):
        pass

    def last(self, topic):
        v = [p for t, p, r in self.out if t == topic]
        return v[-1] if v else None


class AndroidBridgeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        songs = self.tmp / "songs"
        songs.mkdir()
        for f in (ROOT / "setup" / "music").glob("*.mid"):
            shutil.copy(f, songs)
        self.link = FakeLink()
        cfg = dict(host="127.0.0.1", port=1883, data_dir=str(self.tmp), songs_dir=str(songs),
                   stop_key=36, lang="en", admin_secret="abc")
        self.b = B.Bridge(cfg, self.link)
        self.mq = FakeMqtt()
        self.b.mq = self.mq
        self.b.running = True
        self.b.connected = True

    def tearDown(self):
        self.b._end_player()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def key(self, n):
        self.b._midi_message((0x90, n, 100))

    def test_away_states_as_the_shell_bridge(self):
        """reconnecting, timeout, then stuck with one alert, and "The keyboard is back." on return."""
        self.b.broker_up = True
        self.link.conn = False
        self.b._device(False)
        self.assertEqual(self.mq.last("pianoAndroid/status"), "disconnected")
        t0 = self.b.away_since
        self.b._away(t0 + 1)
        self.assertEqual(self.mq.last("pianoAndroid/status"), "reconnecting")
        self.b._away(t0 + B.RECONNECT_TIMEOUT + 1)
        self.assertEqual(self.mq.last("pianoAndroid/status"), "timeout")
        self.assertIsNone(self.mq.last("pianoAndroid/alert"))
        stuck = t0 + B.RECONNECT_TIMEOUT + (B.STUCK_THRESHOLD - 1) * B.START_CYCLE
        self.b._away(stuck)
        self.b._away(stuck + 60)
        self.assertEqual(self.mq.last("pianoAndroid/status"), "stuck")
        alerts = [p for t, p, r in self.mq.out if t == "pianoAndroid/alert"]
        self.assertEqual(len(alerts), 1)
        self.assertIn("has not come back after 3 tries", alerts[0])
        self.assertFalse([r for t, p, r in self.mq.out if t == "pianoAndroid/alert" and r])
        self.link.conn = True
        self.b._device(True)
        self.assertEqual(self.mq.last("pianoAndroid/status"), "online")
        self.assertEqual(self.mq.last("pianoAndroid/alert"), "The keyboard is back.")

    def test_song_plays_and_stop_key_stops_it(self):
        self.b._command("pianoAndroid/play", "ode_to_joy|Test")
        self.assertEqual(self.mq.last("pianoAndroid/play/status"), "playing")
        self.assertEqual(self.mq.last("pianoAndroid/play/source"), "Test")
        time.sleep(0.6)
        self.assertTrue(self.link.sent)
        self.key(36)
        self.assertEqual(self.mq.last("pianoAndroid/play/stopped_by"), "Stop key (C2)")
        self.assertEqual(self.mq.last("pianoAndroid/play/status"), "idle")
        self.assertEqual(self.link.sent[-1], B.panic_bytes())

    def test_alarm_blocks_songs_and_stops_with_reason(self):
        self.b._command("pianoAndroid/alarm/set", "fur_elise|Morning")
        self.assertEqual(self.mq.last("pianoAndroid/alarm/status"), "on")
        self.b._command("pianoAndroid/play", "ode_to_joy")
        self.assertEqual(self.mq.last("pianoAndroid/play/current"), "fur_elise")
        self.b._command("pianoAndroid/stop", "Kitchen")
        self.assertEqual(self.mq.last("pianoAndroid/alarm/stopped_by"), "Kitchen")
        self.assertEqual(self.mq.last("pianoAndroid/alarm/last_song"), "fur_elise")

    def test_alarm_that_cannot_start_says_why(self):
        self.b._command("pianoAndroid/alarm/set", "nothing_here")
        self.assertEqual(self.mq.last("pianoAndroid/alarm/error"), "Song not found: nothing_here")
        self.assertEqual(self.mq.last("pianoAndroid/alarm/status"), "failed")
        self.link.conn = False
        self.b._command("pianoAndroid/alarm/set", "fur_elise")
        self.assertEqual(self.mq.last("pianoAndroid/alarm/error"), "Keyboard not connected")

    def test_pause_and_resume(self):
        self.b._command("pianoAndroid/play", "minuet_in_g")
        time.sleep(0.4)
        self.b._command("pianoAndroid/pause", "pause")
        self.assertEqual(self.mq.last("pianoAndroid/play/paused"), "on")
        time.sleep(0.2)
        n = len(self.link.sent)
        time.sleep(0.5)
        self.assertEqual(len(self.link.sent), n)
        self.b._command("pianoAndroid/pause", "toggle")
        self.assertEqual(self.mq.last("pianoAndroid/play/paused"), "off")
        time.sleep(0.5)
        self.assertGreater(len(self.link.sent), n)

    def test_long_and_short_shortcuts(self):
        self.b.handle_shortcut_cmd("add|1|night 60 62 64 65")
        self.b.handle_shortcut_cmd("add|1|lamp 70")
        for n in (60, 62, 64, 65):
            self.key(n)
        self.assertEqual(self.mq.last("pianoAndroid/shortcut"), "night")
        self.b.shortcut_lock_until = 0
        self.key(70)
        self.b._on_idle()
        self.assertEqual(self.mq.last("pianoAndroid/shortcut"), "night")      # not before the pause
        self.b.last_key_ms -= B.SHORT_IDLE_MS + 10
        self.b._on_idle()
        self.assertEqual(self.mq.last("pianoAndroid/shortcut"), "lamp")

    def test_a_long_shortcut_starts_after_a_pause(self):
        """A long shortcut is everything played since a pause (or the last shortcut), never a part in the middle
        of other keys: the end of a mistaken attempt and the start of the next made up a third shortcut."""
        self.b.handle_shortcut_cmd("add|1|night 60 62 64 65")
        for n in (50, 60, 62, 64, 65):                 # a stray key first, with no pause
            self.key(n)
        self.assertIsNone(self.mq.last("pianoAndroid/shortcut"))
        self.b.last_key_ms -= B.SHORT_IDLE_MS + 10     # a pause, and the keys again
        for n in (60, 62, 64, 65):
            self.key(n)
        self.assertEqual(self.mq.last("pianoAndroid/shortcut"), "night")

    def test_a_pause_still_closes_a_short_shortcut_before_the_next_key(self):
        """The next key after a pause starts a new sequence; the short shortcut of the keys before it is not lost
        when the idle check has not run yet."""
        self.b.handle_shortcut_cmd("add|1|lamp 70")
        self.key(70)
        self.b.last_key_ms -= B.SHORT_IDLE_MS + 10
        self.key(72)
        self.assertEqual(self.mq.last("pianoAndroid/shortcut"), "lamp")
        self.assertEqual(self.b.buffer, [72])

    def test_two_long_shortcuts_that_start_the_same_way_are_refused(self):
        self.b.handle_shortcut_cmd("add|1|night 60 62 64 65")
        self.b.handle_shortcut_cmd("add|2|late 60 62 64 65 67")
        self.assertIn("start the same way", self.mq.last("pianoAndroid/shortcut/reply"))
        self.b.handle_shortcut_cmd("add|3|early 60 62 64")         # short: matched only alone, after a pause
        self.assertIn("saved", self.mq.last("pianoAndroid/shortcut/reply"))
        self.b.handle_shortcut_cmd("add|4|other 60 62 64 67")      # the same start, then a different key
        self.assertIn("saved", self.mq.last("pianoAndroid/shortcut/reply"))

    def test_a_shortcut_is_found_in_any_octave(self):
        """The keys' octave moves all of them together, so a shortcut learned in one octave is the same shortcut
        in another; the same keys with a different distance between them are not."""
        self.b.handle_shortcut_cmd("add|1|night 60 62 64 65")
        for n in (72, 74, 76, 77):                     # one octave up
            self.key(n)
        self.assertEqual(self.mq.last("pianoAndroid/shortcut"), "night")
        self.b.shortcut_lock_until = 0
        self.mq.out.clear()
        for n in (48, 50, 52, 53):                     # two octaves down
            self.key(n)
        self.assertEqual(self.mq.last("pianoAndroid/shortcut"), "night")
        self.b.shortcut_lock_until = 0
        self.mq.out.clear()
        self.b.last_key_ms -= B.SHORT_IDLE_MS + 10
        for n in (60, 62, 64, 66):                     # not the same distances
            self.key(n)
        self.assertIsNone(self.mq.last("pianoAndroid/shortcut"))

    def test_the_same_keys_in_another_octave_are_the_same_shortcut(self):
        self.b.handle_shortcut_cmd("add|1|night 60 62 64 65")
        self.b.handle_shortcut_cmd("add|2|again 72 74 76 77")
        self.assertIn("already exists as night", self.mq.last("pianoAndroid/shortcut/reply"))
        self.b.handle_shortcut_cmd("add|3|late 72 74 76 77 79")    # starts as night does, in another octave
        self.assertIn("start the same way", self.mq.last("pianoAndroid/shortcut/reply"))

    def test_the_apps_alarm_clock_rings_as_an_alarm(self):
        """AlarmClock.kt goes off: alarm_local queues it for the bridge's own thread, which rings it as an alarm
        from Home Assistant rings, with its own source."""
        B._bridge = self.b
        try:
            B.alarm_local("ode_to_joy")
        finally:
            B._bridge = None
        ev = self.b.events.get_nowait()
        self.assertEqual(ev, ("alarm_local", "ode_to_joy"))
        self.b.start_alarm(f"{ev[1]}|Armonico app alarm clock")
        self.assertEqual(self.mq.last("pianoAndroid/alarm/status"), "on")
        self.assertEqual(self.mq.last("pianoAndroid/play/source"), "Armonico app alarm clock")

    def test_the_apps_screen_is_answered_in_the_apps_language(self):
        """The command screen and the app's dialogs follow the app's language (the file app_lang the app writes),
        Telegram follows its own setting."""
        (self.tmp / "app_lang").write_text("he")
        self.b.for_chat("app-console")
        self.assertEqual(self.b.L("en", "he"), "he")
        self.b.for_chat("12345")
        self.assertEqual(self.b.L("en", "he"), "en")

    def test_a_shortcut_runs_its_phone_action_too(self):
        """After the MQTT message, the link is asked for the shortcut's action on the phone (PhoneActions.kt),
        and what it did goes to the log. A link with no shortcut method, or one that fails, changes nothing else."""
        asked = []
        self.link.shortcut = lambda sid: asked.append(sid) or "📱 lamp: torch"
        self.b.handle_shortcut_cmd("add|1|lamp 60 62 64 65")
        for n in (60, 62, 64, 65):
            self.key(n)
        self.assertEqual(self.mq.last("pianoAndroid/shortcut"), "lamp")
        self.assertEqual(asked, ["lamp"])
        self.assertTrue(any(line.startswith("📱 lamp: torch") for line in self.b.logs))

        def broken(sid):
            raise RuntimeError("no camera")
        self.link.shortcut = broken
        self.b.shortcut_lock_until = 0
        for n in (60, 62, 64, 65):
            self.key(n)
        self.assertEqual(self.mq.last("pianoAndroid/shortcut"), "lamp")
        self.assertTrue(any("no camera" in line for line in self.b.logs))

    def test_learning_saves_after_silence(self):
        self.b.handle_shortcut_cmd("learn|7|wake")
        for n in (40, 41, 42, 43):
            self.key(n)
        self.b.last_key_ms -= B.LEARN_IDLE_MS + 10
        self.b._on_idle()
        self.assertTrue(self.mq.last("pianoAndroid/shortcut/reply").startswith("7|✅ Shortcut wake saved\n40 41 42 43"))
        self.assertIn("40 41 42 43|wake", (self.tmp / "shortcuts.conf").read_text())

    def test_stop_key_is_reserved(self):
        self.b.handle_shortcut_cmd("add|1|bad 36")
        self.assertIn("reserved", self.mq.last("pianoAndroid/shortcut/reply"))

    def test_unplugged_during_the_alarm(self):
        self.b._command("pianoAndroid/alarm/set", "fur_elise")
        self.link.conn = False
        self.b._device(False)
        self.assertEqual(self.mq.last("pianoAndroid/alarm/stopped_by"), "Keyboard disconnected")
        self.assertEqual(self.mq.last("pianoAndroid/status"), "disconnected")
        self.assertEqual(self.mq.last("pianoAndroid/game/event"), "disconnected")
        self.link.conn = True
        self.b._device(True)
        self.assertEqual(self.mq.last("pianoAndroid/status"), "online")
        self.assertIsNotNone(self.mq.last("pianoAndroid/reconnect/downtime"))

    def test_reset_needs_the_secret(self):
        self.b.handle_shortcut_cmd("reset|9|secret:abc")           # the secret itself: no more
        self.assertTrue(self.mq.last("pianoAndroid/shortcut/reply").startswith("9|🚫"))
        good = self.b.signed("reset")
        self.b.handle_shortcut_cmd("reset|9|" + good.replace(good[-5:], "00000"))
        self.assertTrue(self.mq.last("pianoAndroid/shortcut/reply").startswith("9|🚫"))
        self.b.handle_shortcut_cmd("reset|9|" + good)
        self.assertTrue(self.mq.last("pianoAndroid/shortcut/reply").startswith("9|✅ Full reset done"))

    def test_hebrew_replies_are_laid_out(self):
        self.b.lang = "he"
        self.b.handle_shortcut_cmd("cancel|5|")
        self.assertTrue(self.mq.last("pianoAndroid/shortcut/reply").startswith("5|‏"))

    def test_lessons_answer_plainly(self):
        self.b.handle_game_cmd("lesson|3|fur_elise")
        self.assertEqual(self.mq.last("pianoAndroid/shortcut/reply"), "3|⚠️ The lesson engine is not running: its files are missing")

    def test_a_measured_key_goes_nowhere_else(self):
        self.b.handle_shortcut_cmd("add|1|lamp 60")
        self.b.capture = True
        self.key(60)
        self.assertEqual(self.b.captured[0], 60)
        self.assertFalse(self.b.capture)
        self.assertIsNone(self.mq.last("pianoAndroid/notes"))
        self.b.last_key_ms -= B.SHORT_IDLE_MS + 10
        self.b._on_idle()
        self.assertIsNone(self.mq.last("pianoAndroid/shortcut"))

    def test_the_pedal_can_be_the_stop(self):
        # measured: the pedal comes back as -1 while the settings screen waits for the stop
        self.b.capture = True
        self.b._midi_message((0xB0, 64, 127))
        self.assertEqual(self.b.captured[0], -1)
        self.b._midi_message((0xB0, 64, 0))
        # chosen: the pedal stops a song, and the old key no longer does
        self.b.stop_pedal, self.b.stop_key, self.b.stop_key_name = True, 0, "sustain pedal"
        self.b._command("pianoAndroid/play", "ode_to_joy|Test")
        self.key(36)
        self.assertEqual(self.mq.last("pianoAndroid/play/status"), "playing")
        self.b._midi_message((0xB0, 64, 127))
        self.assertEqual(self.mq.last("pianoAndroid/play/stopped_by"), "Sustain pedal")
        self.assertEqual(self.mq.last("pianoAndroid/play/status"), "idle")

    def test_parser(self):
        p = B.MidiParser()
        msgs = p.feed(bytes([0xF8, 0x90, 60, 100, 62, 0, 0xFE, 0xF0, 1, 2, 0xF7, 0xB0, 64, 127, 0xC0, 5]))
        self.assertEqual(msgs, [(0x90, 60, 100), (0x90, 62, 0), (0xB0, 64, 127), (0xC0, 5)])
        self.assertEqual(p.feed(bytes([0x90, 60])) + p.feed(bytes([90])), [(0x90, 60, 90)])


class UpdateLink(unittest.TestCase):
    """a release carries the watch's APK beside the phone's; the update answer links the phone's."""

    def answer(self, assets):
        import io
        import json
        from unittest import mock
        from armonico_android import console as C
        rel = {"tag_name": "v9.0", "html_url": "https://example.invalid/rel", "assets": assets}
        b = mock.Mock()
        b.cfg = {"engine_dir": ""}
        b.L = lambda en, he: en
        with mock.patch.object(C.urllib.request, "urlopen", return_value=io.BytesIO(json.dumps(rel).encode())):
            return C.update(b)

    def test_the_phone_apk_even_when_the_watch_apk_comes_first(self):
        got = self.answer([{"name": "armonico-watch-9.0.apk", "browser_download_url": "https://x/watch.apk"},
                           {"name": "armonico-android-9.0.apk", "browser_download_url": "https://x/android.apk"}])
        self.assertIn("https://x/android.apk", got)
        self.assertNotIn("watch.apk", got)

    def test_a_release_with_only_the_watch_apk_links_the_release(self):
        got = self.answer([{"name": "armonico-watch-9.0.apk", "browser_download_url": "https://x/watch.apk"}])
        self.assertNotIn("watch.apk", got)
        self.assertIn("https://example.invalid/rel", got)


class SongsSeeded18Dec(unittest.TestCase):
    """the app's songs are copied at each start when missing, except one deleted by hand, kept in
    songs_removed.txt in the engine's DATA_DIR as on Linux. The Kotlin cannot run here: its source is read."""

    def test_missing_songs_come_in_and_deleted_ones_stay_out(self):
        kt = (ROOT / "android/app/src/main/java/labs/vestacore/armonico/Settings.kt").read_text(encoding="utf-8")
        seed = kt[kt.index("fun seedSongs"):kt.index("fun songNames")]
        self.assertNotIn('getBoolean("seeded"', seed)                      # not once only
        self.assertIn("f.exists() || name in removed", seed)
        self.assertIn('File(ctx.filesDir, "songs_removed.txt")', seed)
        self.assertIn('put("data_dir", ctx.filesDir.absolutePath)', kt)    # the folder the engine writes it in
        engine = (ROOT / "lessons/piano_game.py").read_text(encoding="utf-8")
        self.assertIn('DATA_DIR / "songs_removed.txt"', engine)
        self.assertIn('"$VAR_DIR/songs_removed.txt"', (ROOT / "install.sh").read_text(encoding="utf-8"))
        main = (ROOT / "android/app/src/main/java/labs/vestacore/armonico/MainActivity.kt").read_text(encoding="utf-8")
        self.assertIn("Settings.noteRemoved(this, file)", main)


if __name__ == "__main__":
    unittest.main()
