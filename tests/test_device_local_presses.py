"""The device's presses reach the screen on this machine, not only through the broker (14.12.2026: Linux saw
every press and the power button, the screen none), and each press is taken once though it comes both ways."""
import importlib.util
import socket
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Twins(unittest.TestCase):
    def setUp(self):
        self.mod = load("screen_local_presses", "device/screen.py")
        self.sc = object.__new__(self.mod.Screen)
        self.sc.events, self.sc.ev_lock = [], threading.Lock()
        self.T = self.mod.TOPICS

    def test_one_press_both_ways_is_one(self):
        self.sc.device_event(self.T + "/device/button", "menu", "local")
        self.sc.device_event(self.T + "/device/button", "menu", "mqtt")
        self.assertEqual(self.sc.events, [(self.T + "/device/button", "menu")])

    def test_two_presses_both_ways_are_two(self):
        for way in ("local", "local", "mqtt", "mqtt"):
            self.sc.device_event(self.T + "/device/power", "press", way)
        self.assertEqual(len(self.sc.events), 2)

    def test_the_broker_away_still_brings_the_press(self):
        self.sc.device_event(self.T + "/device/power", "press", "local")
        self.assertEqual(self.sc.events, [(self.T + "/device/power", "press")])

    def test_a_late_twin_is_a_new_press(self):
        self.sc.device_event(self.T + "/device/button", "ok", "local")
        with mock.patch.object(self.mod.time, "monotonic", return_value=time.monotonic() + 40):
            self.sc.device_event(self.T + "/device/button", "ok", "mqtt")
        self.assertEqual(len(self.sc.events), 2)

    def test_other_topics_are_not_held_back(self):
        for way in ("mqtt", "mqtt"):
            self.sc.device_event(self.T + "/notes", "on 60 100", way)
        self.assertEqual(len(self.sc.events), 2)


class FromTheDevice(unittest.TestCase):
    def test_pub_sends_the_press_on_this_machine_and_to_the_broker(self):
        mod = load("pi_local_presses", "device/armonico_pi.py")
        rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        rx.bind(("127.0.0.1", 0))
        rx.settimeout(2)
        d = object.__new__(mod.Device)
        d.mqtt = mock.Mock()
        d.mqtt.is_connected.return_value = False
        with mock.patch.object(mod, "EVENT_PORT", rx.getsockname()[1]), mock.patch.object(mod, "log"):
            d.pub(mod.TOPICS + "/device/button", "menu")
            d.pub(mod.TOPICS + "/device/octave", "4", retain=True)   # not a press: the broker only
        data, _ = rx.recvfrom(512)
        self.assertEqual(data.decode(), mod.TOPICS + "/device/button\tmenu")
        rx.settimeout(0.2)
        with self.assertRaises(socket.timeout):
            rx.recvfrom(512)
        self.assertEqual(d.mqtt.publish.call_count, 2)

    def test_a_broken_broker_client_does_not_lose_the_press(self):
        mod = load("pi_local_presses2", "device/armonico_pi.py")
        d = object.__new__(mod.Device)
        d.mqtt = mock.Mock()
        d.mqtt.publish.side_effect = RuntimeError("boom")
        d.mqtt.is_connected.return_value = False
        with mock.patch.object(mod, "log"), mock.patch.object(d, "local_event", create=True) as le:
            d.pub(mod.TOPICS + "/device/power", "press")       # no exception
        le.assert_called_once()


class ScreenToDevice(unittest.TestCase):
    """The screen's messages to the daemon go on this machine too, and a step of the octave is taken once."""

    def setUp(self):
        self.mod = load("pi_ctl", "device/armonico_pi.py")
        self.d = object.__new__(self.mod.Device)
        self.got = []
        self.d.control_handle = lambda msg: self.got.append((msg.topic, msg.payload))
        self.T = self.mod.TOPICS

    def test_a_state_comes_on_this_machine(self):
        self.d.control_local(f"T\t{self.T}/device/keys/set\toff".encode())
        self.assertEqual(self.got, [(self.T + "/device/keys/set", b"off")])

    def test_only_its_own_topics(self):
        self.d.control_local(f"T\t{self.T}/stop\tx".encode())
        self.d.control_local(b"T\tother/device/keys/set\toff")
        self.assertEqual(self.got, [])

    def test_an_octave_step_both_ways_is_one_step(self):
        self.d.control_local(f"T\t{self.T}/device/octave/set\t+1".encode())
        self.assertTrue(self.d.control_twin(self.T + "/device/octave/set", b"+1", "mqtt"))
        self.assertFalse(self.d.control_twin(self.T + "/device/octave/set", b"+1", "mqtt"))   # a second real step
        self.assertEqual(len(self.got), 1)

    def test_a_late_broker_copy_does_not_set_the_note_back(self):
        T = self.T + "/device/expect"
        self.d.control_local(f"T\t{T}\t60".encode())
        self.d.control_local(f"T\t{T}\t62".encode())
        self.assertTrue(self.d.control_twin(T, b"60", "mqtt"))      # the copy of the note before: dropped
        self.assertTrue(self.d.control_twin(T, b"62", "mqtt"))
        self.assertFalse(self.d.control_twin(T, b"64", "mqtt"))     # a note only the broker brought: applied
        self.assertEqual([p for _t, p in self.got], [b"60", b"62"])

    def test_the_real_handler_takes_a_local_message(self):
        d = object.__new__(self.mod.Device)
        d.keys_on, d.testing, d.test_quiet = True, False, False
        d.mqtt = None
        # the handler is made inside start_mqtt; paho is there in the tests' environment
        fake = mock.Mock()
        with mock.patch("paho.mqtt.client.Client", return_value=fake):
            d.start_mqtt()
        d.control_local(f"T\t{self.T}/device/keys/set\toff".encode())
        d.control_local(f"T\t{self.T}/device/test\tquiet".encode())
        self.assertEqual((d.keys_on, d.testing, d.test_quiet), (False, True, True))

    def test_the_screen_sends_its_messages_locally(self):
        sc_mod = load("screen_ctl", "device/screen.py")
        rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        rx.bind(("127.0.0.1", 0))
        rx.settimeout(2)
        sc = object.__new__(sc_mod.Screen)
        sc.mqtt = mock.Mock()
        with mock.patch.object(sc_mod, "TOUCH_PORT", rx.getsockname()[1]):
            sc.pub(sc_mod.TOPICS + "/device/keys/set", "off", retain=True)
        self.assertEqual(rx.recvfrom(512)[0], f"T\t{sc_mod.TOPICS}/device/keys/set\toff".encode())
        self.assertEqual(sc._ctl_state, {sc_mod.TOPICS + "/device/keys/set": "off"})
        sc.mqtt.publish.assert_called_once()


class EngineToDevice(unittest.TestCase):
    """On the device the lesson engine's keys' map and octave reach the keys on this machine too."""

    def test_keymap_goes_locally_on_the_device_only(self):
        import sys
        sys.path.insert(0, str(ROOT / "lessons"))
        import piano_game as game
        rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        rx.bind(("127.0.0.1", 0))
        rx.settimeout(2)
        eng = object.__new__(game.Engine)
        eng.mq = mock.Mock()
        eng.mq.publish.return_value = mock.Mock(rc=game.mqtt.MQTT_ERR_SUCCESS)
        with mock.patch.object(game, "IS_DEVICE", True), mock.patch.object(game, "DEVICE_TOUCH_PORT", rx.getsockname()[1]):
            eng.pub(game.TOPICS + "/game/keymap", "60 62 64 65 67 69 71 72 74 76 77 79 81", retain=True)
            eng.pub(game.TOPICS + "/game/score", "90")
        self.assertTrue(rx.recvfrom(512)[0].startswith(f"T\t{game.TOPICS}/game/keymap\t60 62".encode()))
        rx.settimeout(0.2)
        with self.assertRaises(socket.timeout):
            rx.recvfrom(512)
        self.assertEqual(eng.mq.publish.call_count, 2)
        with mock.patch.object(game, "IS_DEVICE", False), mock.patch.object(game, "DEVICE_TOUCH_PORT", rx.getsockname()[1]):
            eng.pub(game.TOPICS + "/game/keymap", "")
        with self.assertRaises(socket.timeout):
            rx.recvfrom(512)


class KeymapNotTwice(unittest.TestCase):
    """14.12.2026: in the game, a white-key song's map and the coming notes' heights moved a key twice."""

    def test_a_key_with_a_map_is_heard_through_the_map_only(self):
        mod = load("pi_keymap", "device/armonico_pi.py")
        d = object.__new__(mod.Device)
        d.octave = 4
        port = object.__new__(mod.Port)
        port.here, port.there = True, False
        port.keymap = (57, 58, 59, 60, 61, 62, 63, 64, 65, 66, 67, 68, 69)   # Hatikva: key 1 is the A below
        port.send = mock.Mock()
        d.port, d.sampler, d.pub = port, mock.Mock(), mock.Mock()
        d.held, d.alarm, d.song, d.testing, d.test_quiet, d.keys_on = {}, False, False, False, False, True
        d.kb = {"mode": "internal", "name": "", "out": "auto"}
        d.mqtt = None
        d.expect, d.expect_at, d.expect_oct = 57, time.monotonic(), 0     # the game's next note: A3, the song's height
        d.expect_more = (71, 72)
        with mock.patch.object(mod, "load_settings", return_value={}):
            d.key(9, True)                       # key 10 (A): the map's sound for it, not moved to the song's A3 first
        heard = d.sampler.note_on.call_args[0][1]
        self.assertEqual(heard, port.keymap[9])


class GameNoPhantomKeys(unittest.TestCase):
    """14.12.2026: the game took a late second copy of a key for another key: a hit never played."""

    def setUp(self):
        sys.path.insert(0, str(ROOT / "device"))
        from ui import views_game
        self.vg = views_game
        g = self.g = object.__new__(type("G", (views_game.GameViews,), {}))
        g.t0, g.game_touch, g.game_heard = 0.0, [], []
        g.game = None                                 # no song in play (init_game_state sets it on the App)
        self.now = time.monotonic()
        g.t = lambda: self.now
        g.game_key = mock.Mock()

    def test_the_same_press_twice_is_one_key(self):
        stamp = f"{self.now - 0.2:.4f}"
        self.g.game_device_key(f"4 {stamp}")
        self.g.game_device_key(f"4 {stamp}")         # its copy, come late through the broker
        self.assertEqual(self.g.game_key.call_count, 1)

    def test_two_presses_of_one_key_are_two(self):
        self.g.game_device_key(f"4 {self.now - 0.4:.4f}")
        self.g.game_device_key(f"4 {self.now - 0.1:.4f}")
        self.assertEqual(self.g.game_key.call_count, 2)

    def test_a_slow_brokers_copy_is_still_one_press_on_the_screen(self):
        mod = load("screen_twin30", "device/screen.py")
        sc = object.__new__(mod.Screen)
        sc.events, sc.ev_lock = [], threading.Lock()
        sc.device_event(mod.TOPICS + "/device/button", "menu", "local")
        with mock.patch.object(mod.time, "monotonic", return_value=time.monotonic() + 8):
            sc.device_event(mod.TOPICS + "/device/button", "menu", "mqtt")     # 8 s late
        self.assertEqual(len(sc.events), 1)


if __name__ == "__main__":
    unittest.main()
