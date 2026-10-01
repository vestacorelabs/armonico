"""The Android app where something is missing or comes at the wrong moment: the bridge turned off while the lessons
load, no broker, a port in use, Telegram refusing a flood, a pedal held while the keyboard is unplugged."""
import json
import sys
import tempfile
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "android" / "app" / "src" / "main" / "python"))
sys.path.insert(0, str(ROOT / "lessons"))

from armonico_android import bridge as B  # noqa: E402
from armonico_android import console as C  # noqa: E402
from armonico_android import lessons as LS  # noqa: E402
from armonico_android import telegram as T  # noqa: E402


class Link:
    def isConnected(self):
        return True

    def deviceName(self):
        return "Test"

    def send(self, data):
        return True

    def status(self, s):
        pass


class Edges(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.b = B.Bridge({"data_dir": self.tmp.name, "songs_dir": self.tmp.name + "/songs", "lang": "en",
                           "mode": "external", "host": "h", "engine_dir": str(ROOT)}, Link())
        self.b.running = True
        self.said = []
        self.sent = []
        self.b.pub = lambda t, p, retain=False: self.sent.append((t, p))

    def answers(self):
        return [x["t"] for x in self.b.console]

    def test_a_bridge_turned_off_while_the_lessons_load_leaves_no_screen_open(self):
        def slow(bridge, cfg):
            bridge.running = False                      # turned off in the middle
            return True
        with mock.patch.object(LS, "_start", slow), mock.patch.object(LS, "stop") as stop:
            self.assertFalse(LS.start(self.b, self.b.cfg))
            stop.assert_called_once()
        with mock.patch.object(LS, "_start") as begin:      # and one already off starts nothing
            self.assertFalse(LS.start(self.b, self.b.cfg))
            begin.assert_not_called()

    def test_with_no_broker_a_song_plays_and_a_lesson_command_is_answered(self):
        self.b.broker_up = False
        with mock.patch.object(self.b, "find_midi", lambda n: "/x/abc.mid"), \
                mock.patch.object(self.b, "start_song") as play:
            self.b.telegram_play(C.CHAT, "abc")
            play.assert_called_once_with("abc|Terminal")
        with mock.patch.object(LS, "running", lambda: True):
            self.b.game_cmd("lessons", C.CHAT, "")
            self.assertIn("No connection to the broker", self.answers()[-1])
            self.assertFalse([t for t, _ in self.sent if t.endswith("/game/cmd")])
            self.b.broker_up = True
            self.b.game_cmd("lessons", C.CHAT, "")
            self.assertEqual(self.sent[-1], (B.TOPICS + "/game/cmd", f"lessons|{C.CHAT}|"))

    def test_the_reason_the_built_in_broker_did_not_start_is_kept(self):
        self.b.mode, self.b.broker, self.b.broker_error = "local", None, "the built-in broker did not start on port 1883"
        self.b._on_connect_fail(None, None)
        self.assertIn("did not start", self.b.broker_error)

    def test_a_pedal_held_while_unplugged_is_let_go(self):
        self.b._midi_message((0xB0, 64, 127))
        self.b._lost_keyboard("unplugged", "test")
        self.assertEqual(self.b.pedal_down, 0.0)
        self.assertIn((B.TOPICS + "/pedal", "up"), self.sent)

    def test_the_app_alarm_that_rang_before_the_broker_answered_is_not_told_off(self):
        self.b.player, self.b.alarm = mock.Mock(), True
        Path(self.b.alarm_mark).touch()
        self.b._after_connect()
        said = dict(self.sent)
        for topic in ("/alarm/status", "/alarm/stopped_by", "/play/status", "/play/current"):
            self.assertNotIn(B.TOPICS + topic, said)
        self.assertIn(B.TOPICS + "/range", said)            # the rest of the greeting goes out
        self.assertTrue(Path(self.b.alarm_mark).exists())

    def test_a_first_connection_with_nothing_playing_still_says_off(self):
        self.b._after_connect()
        self.assertIn((B.TOPICS + "/alarm/status", "off"), self.sent)
        self.assertIn((B.TOPICS + "/play/status", "idle"), self.sent)

    def test_a_telegram_bot_back_after_a_cut_shows_no_old_error(self):
        bot = T.Bot(self.b, "1:x", self.tmp.name + "/tg.json")
        bot.running, bot._profile_done = True, True
        states = []

        def call(token, method, data=None, timeout=0):
            if method == "getMe":
                return {"username": "u"}
            states.append((bot.connected, bot.last_error))
            if len(states) == 1:
                raise T.TgError("No answer from Telegram")
            if len(states) == 3:
                bot.running = False
            return []
        with mock.patch.object(T, "call", call), mock.patch.object(T.time, "sleep"):
            bot._run()
        self.assertEqual(states[1], (False, "No answer from Telegram"))
        self.assertEqual(states[2], (True, ""))

    def test_a_pause_waits_without_spinning_after_an_earlier_resume(self):
        player = B.Player(self.b, "x", "x", False)
        player.resume_evt.set()                             # left from the last resume
        player.pause_evt.set()
        waits = []

        def wait(secs):
            waits.append(player.resume_evt.is_set())
            player.stop_evt.set()
        with mock.patch.object(player.resume_evt, "wait", wait):
            player._play_once([(0.0, b"", None)])
        self.assertEqual(waits, [False])

    def test_a_song_asked_for_as_the_bridge_turns_off_does_not_play(self):
        self.b.running = False
        self.b.events.put(("play_local", "abc"))
        self.b.events.put(("quit",))
        with mock.patch.object(self.b, "start_song") as play:
            self.b._logic()
            play.assert_not_called()
        self.b.player = player = mock.Mock()                # and one that began a moment before is ended
        self.b.events.put(("quit",))
        self.b._logic()
        player.stop_evt.set.assert_called_once()
        self.assertIsNone(self.b.player)

    def test_a_lesson_screen_that_never_began_to_answer_does_not_hold_the_app(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
        with mock.patch.object(LS, "_servers", [server]), mock.patch.object(LS, "_engine", None):
            began = time.monotonic()
            LS.stop()
        self.assertLess(time.monotonic() - began, 4)

    def test_yesterdays_recording_is_not_shown_as_today(self):
        folder = Path(self.b.recorder.folder)
        folder.mkdir(parents=True)
        (folder / "2020-01-01.log").write_text("old\n")
        self.assertEqual(self.b.recorder.tail(), [])
        (folder / (time.strftime("%Y-%m-%d") + ".log")).write_text("new\n")
        self.assertEqual(self.b.recorder.tail(), ["new"])

    def bot(self):
        bot = T.Bot(self.b, "1:abcdef", self.tmp.name + "/telegram.json")
        bot.owner = 5
        self.b.bot = bot
        return bot

    def wait(self, ok):
        end = time.time() + 5
        while not ok() and time.time() < end:
            time.sleep(0.01)

    def test_telegram_messages_leave_in_order(self):
        got = []

        def call(token, method, data=None, timeout=40):
            time.sleep(0.004 if int(data["text"]) % 2 else 0)
            got.append(data["text"])
        with mock.patch.object(T, "call", call):
            bot = self.bot()
            for i in range(30):
                bot.send_async(5, str(i))
            self.wait(lambda: len(got) == 30)
        self.assertEqual(got, [str(i) for i in range(30)])

    def test_a_refused_live_log_line_is_not_logged_into_the_same_chat(self):
        calls = []

        def call(token, method, data=None, timeout=40):
            calls.append(data["text"])
            err = T.TgError(f"Too Many Requests: retry after {len(calls)}")
            err.code, err.wait = 429, 0.01
            raise err
        with mock.patch.object(T, "call", call):
            self.bot()
            self.b.live_log = self.b.live_log_bot = True
            self.b.log("one line")
            self.wait(lambda: any("was not sent" in x for x in self.b.logs))
            time.sleep(0.2)
        self.assertEqual(len(calls), 2)                     # the line, and once more after the wait
        self.assertTrue(json.loads(self.b.status_json())["live"])


if __name__ == "__main__":
    unittest.main()
