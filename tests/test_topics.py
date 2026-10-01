"""The roots of the topics (lessons/piano_topics.py): piano/ on a regular install, pianoDevice/ on the
Armonico Pi, pianoAndroid/ in the app and pianoWindows/ in Armonico for Windows, so the four are four pianos on one broker. Telegram has one
list of commands for all of them, and a word after a command names the piano."""
import contextlib
import importlib.util
import io
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lessons"))
import piano_topics as T  # noqa: E402


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Roots(unittest.TestCase):
    def test_each_install_has_its_root(self):
        self.assertEqual(T.root({}), "piano")
        self.assertEqual(T.root({"DEVICE": "no"}), "piano")
        self.assertEqual(T.root({"DEVICE": "yes"}), "pianoDevice")
        self.assertEqual(T.root({"ARMONICO_ANDROID": "yes"}), "pianoAndroid")
        self.assertEqual(T.root({"ARMONICO_WINDOWS": "yes"}), "pianoWindows")

    def test_one_list_of_commands_and_the_answers_name_the_piano(self):
        dev = {"DEVICE": "yes"}
        self.assertEqual(T.commands_in("Stop it first: /pianostop, then /lessons or /lessonstop", dev),
                         "Stop it first: /pianostop device, then /lessons device or /lessonstop device")
        self.assertEqual(T.commands_in("/seqadd name 60 62", {"ARMONICO_ANDROID": "yes"}), "/seqadd android name 60 62")
        self.assertEqual(T.commands_in("see /pianoplay and a/lesson path", {}), "see /pianoplay and a/lesson path")
        self.assertEqual(T.commands_in("/lessonsX /pianoplayer", dev), "/lessonsX /pianoplayer")
        self.assertEqual(T.split_target("Device ode_to_joy"), ("device", "ode_to_joy"))
        self.assertEqual(T.commands_in("/pianostatus", {"ARMONICO_WINDOWS": "yes"}), "/pianostatus windows")
        self.assertEqual(T.split_target("windows ode_to_joy"), ("windows", "ode_to_joy"))
        self.assertEqual(T.split_target("ode_to_joy"), ("", "ode_to_joy"))

    def test_the_bridge_names_the_device_the_same_way(self):
        src = (ROOT / "bridge" / "piano_bridge.sh").read_text()
        func = src[src.index("device_commands() {"):]
        func = func[:func.index("\n}\n") + 3]
        text = "Use /pianoplay x, /seqlearn a, /lessons, /lessonstop and /getmidi"
        out = subprocess.run(["bash", "-c", func + "device_commands"], input=text, capture_output=True, text=True).stdout
        self.assertEqual(out.strip(), T.commands_in(text, {"DEVICE": "yes"}))
        self.assertNotIn('"piano/', src, "every topic of the bridge starts with $TOPICS")
        self.assertIn('if [ "${DEVICE:-}" = "yes" ]; then TOPICS="pianoDevice"; else TOPICS="piano"; fi', src)


class HomeAssistant(unittest.TestCase):
    def setUp(self):
        self.ha = load("ha_setup_topics", ROOT / "setup" / "ha_setup.py")
        self.base = (ROOT / "home-assistant" / "piano.yaml").read_text()

    def test_the_regular_package_is_piano_yaml_itself(self):
        self.assertEqual(self.ha.variant_text(self.base, "piano"), self.base)
        self.assertIn("mine: \"{{ target == 'piano' or (target == '' and ((own != '' and via == own) or via not in claimed)) }}\"",
                      self.base)

    def test_the_own_bot_is_kept_in_its_helper(self):
        calls = []

        class FakeHA:
            def __init__(self, have):
                self.have = have

            def rest(self, method, path, data=None, timeout=None):
                calls.append((method, path, data))
                return [{"entity_id": e} for e in self.have] if method == "GET" else {}
        from unittest import mock
        with mock.patch.object(self.ha.piano_topics, "root", return_value="pianoDevice"):
            said = []
            self.assertTrue(self.ha.set_own_bot(FakeHA({"input_text.armonico_pi_own_bot"}), "@ArmonicoBot",
                                                report=lambda k, t: said.append(k)))
            self.assertIn(("POST", "/api/services/input_text/set_value",
                           {"entity_id": "input_text.armonico_pi_own_bot", "value": "@ArmonicoBot"}), calls)
            calls.clear()
            self.assertFalse(self.ha.set_own_bot(FakeHA(set()), "ArmonicoBot", report=lambda k, t: None))   # no helper yet
            self.assertFalse([c for c in calls if c[0] == "POST"])
            self.assertFalse(self.ha.set_own_bot(FakeHA({"input_text.armonico_pi_own_bot"}), "", report=lambda k, t: None))

    def test_the_device_package_is_its_own(self):
        text = self.ha.variant_text(self.base, "pianoDevice")
        self.assertNotIn("piano/", text)
        # the big piano's sensors only where it asks whether the big piano is there (who answers a command)
        self.assertEqual([l.strip()[:5] for l in text.splitlines() if "sensor.piano_" in l], ["mine:"])
        self.assertIn("'/pianostatus'", text)            # the same commands as the big piano's
        self.assertIn('state_topic: "pianoDevice/status"', text)
        self.assertIn("unique_id: armonico_pi_status", text)
        self.assertIn("!secret armonico_device_admin_secret", text)
        try:
            import yaml  # noqa: F401  (the CI installs only requirements.txt: no PyYAML there)
        except ImportError:
            self.skipTest("PyYAML is missing")
        pkg = self.ha.load_package("s", top="pianoDevice")
        self.assertTrue(all(a["id"].startswith("armonico_pi_") for a in pkg["automation"]))
        self.assertTrue(all(a["alias"].startswith("Armonico Pi: ") for a in pkg["automation"]))
        cmds = next(a for a in pkg["automation"] if a["id"].endswith("telegram_commands"))
        self.assertEqual(cmds["conditions"], ["{{ mine }}"])

    def test_a_named_command_reaches_only_its_piano(self):
        """The packages' templates, rendered with jinja2 as Home Assistant renders them."""
        try:
            import jinja2
        except ImportError:
            self.skipTest("jinja2 is missing")
        from jinja2.nativetypes import NativeEnvironment
        env = NativeEnvironment()

        def mine(top, words, have):
            text = self.ha.variant_text(self.base, top)
            env.globals["states"] = lambda e: "on" if e in have else "unknown"
            v = {"words": words, "trigger": {"event": {"data": {}}}}      # one bot, no own bots kept: the word decides
            for key in ("target", "args", "via", "own", "claimed", "mine"):
                expr = re.search(rf'^      {key}: "(.*)"$', text, re.M).group(1)
                v[key] = env.from_string(expr).render(**v)
            return bool(v["mine"]), v["args"]

        both = {"sensor.piano_status", "sensor.armonico_pi_status"}   # a piano is there when its status sensor is
        self.assertEqual(mine("piano", ["ode"], both), (True, "ode"))
        self.assertEqual(mine("pianoDevice", ["ode"], both), (False, "ode"))
        self.assertEqual(mine("piano", ["device", "ode"], both), (False, "ode"))
        self.assertEqual(mine("pianoDevice", ["device", "ode"], both), (True, "ode"))
        only_device = {"sensor.armonico_pi_status"}
        self.assertEqual(mine("pianoDevice", ["ode"], only_device), (True, "ode"))
        self.assertEqual(mine("pianoAndroid", ["ode"], only_device), (False, "ode"))
        self.assertEqual(mine("pianoAndroid", ["android"], both), (True, ""))
        self.assertEqual(mine("pianoWindows", ["windows", "ode"], both), (True, "ode"))
        self.assertEqual(mine("piano", ["windows", "ode"], both), (False, "ode"))
        self.assertEqual(mine("pianoWindows", ["ode"], both), (False, "ode"))
        self.assertEqual(mine("pianoWindows", ["ode"], set()), (True, "ode"))

    def test_each_bot_to_its_own_piano(self):
        """A bot for each piano: a command with no piano named goes to the piano whose own bot got it,
        and the Armonico Pi's bot never stops the big piano. A word still sends it to another piano. A bot no piano
        has as its own (one bot for all) keeps the old way: the big piano first."""
        try:
            from jinja2.nativetypes import NativeEnvironment
        except ImportError:
            self.skipTest("jinja2 is missing")
        env = NativeEnvironment()

        def mine(top, words, via, have, own):
            text = self.ha.variant_text(self.base, top)
            env.globals["states"] = lambda e: own.get(e, "on" if e in have else "unknown")
            v = {"words": words, "trigger": {"event": {"data": {"bot": {"username": via}}}}}
            for key in ("target", "args", "via", "own", "claimed", "mine"):
                expr = re.search(rf'^      {key}: "(.*)"$', text, re.M).group(1)
                v[key] = env.from_string(expr).render(**v)
            return bool(v["mine"])

        both = {"sensor.piano_status", "sensor.armonico_pi_status"}
        own = {"input_text.armonico_pi_own_bot": "@ArmonicoBot"}         # the big piano's bot: no helper (by hand)
        # the device's bot, no word: the device only
        self.assertFalse(mine("piano", ["ode"], "armonicobot", both, own))
        self.assertTrue(mine("pianoDevice", ["ode"], "armonicobot", both, own))
        # the big piano's bot, no word: the big piano only
        self.assertTrue(mine("piano", ["ode"], "myroom_bot", both, own))
        self.assertFalse(mine("pianoDevice", ["ode"], "myroom_bot", both, own))
        # a word still sends it across, from either bot
        self.assertTrue(mine("piano", ["piano", "ode"], "armonicobot", both, own))
        self.assertFalse(mine("pianoDevice", ["piano", "ode"], "armonicobot", both, own))
        self.assertTrue(mine("pianoDevice", ["device"], "myroom_bot", both, own))
        self.assertFalse(mine("piano", ["device"], "myroom_bot", both, own))
        # no own bots kept (one bot for all): as before
        self.assertTrue(mine("piano", ["ode"], "anybot", both, {}))
        self.assertFalse(mine("pianoDevice", ["ode"], "anybot", both, {}))
        # an old Home Assistant with no bot in the event: as before
        self.assertTrue(mine("piano", ["ode"], "", both, own))
        self.assertFalse(mine("pianoDevice", ["ode"], "", both, own))

    def test_the_files_for_a_copy_by_hand_are_made_on_request_not_kept(self):
        """One package in the project (piano.yaml); the other two pianos' are written from it when asked for."""
        for v in self.ha.VARIANTS.values():
            self.assertFalse((ROOT / "home-assistant" / v["file"]).exists(), v["file"])
            self.assertFalse((ROOT / "home-assistant" / v["blueprints"]).exists(), v["blueprints"])
        with tempfile.TemporaryDirectory() as d:
            for f in (ROOT / "home-assistant").glob("*.yaml"):
                (Path(d) / f.name).write_text(f.read_text(encoding="utf-8"), encoding="utf-8")
            with mock.patch.object(self.ha, "HA_DIR", Path(d)), mock.patch.object(sys, "argv", ["ha_setup.py", "variants"]), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(self.ha.main(), 0)
            for top, v in self.ha.VARIANTS.items():
                self.assertEqual((Path(d) / v["file"]).read_text(encoding="utf-8"), self.ha.variant_text(self.base, top))
                for f in sorted((ROOT / "home-assistant").glob("blueprint_*.yaml")):
                    self.assertEqual((Path(d) / v["blueprints"] / f.name).read_text(encoding="utf-8"),
                                     self.ha.variant_text(f.read_text(encoding="utf-8"), top), f.name)


class Installer(unittest.TestCase):
    def test_the_broker_rule_and_the_clearing_follow_the_root(self):
        text = (ROOT / "install.sh").read_text()
        self.assertIn('echo "topic readwrite $TOPICS/#"', text)
        self.assertIn("ensure_acl_root", text)
        self.assertNotIn("'piano/#'", text)
        self.assertIn('HA_UID="armonico_pi_"', text)


if __name__ == "__main__":
    unittest.main()


class ClearExternalBroker(unittest.TestCase):
    """From the external broker to the local one (cli.clear_broker): everything of the device goes from the external
    broker, its retained topics and its sensors in Home Assistant, and nothing of a big piano on the same broker."""

    def test_only_the_device_is_cleared(self):
        import socket
        import time
        sys.path.insert(0, str(ROOT / "android" / "app" / "src" / "main" / "python"))
        from armonico_android.broker import Broker
        import paho.mqtt.client as mqtt
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        b = Broker(port=port, log=lambda *a: None)
        b.start()
        try:
            c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="t-pub")
            c.connect("127.0.0.1", port)
            c.loop_start()
            for t in ("pianoDevice/status", "pianoDevice/device/octave", "piano/status",
                      "homeassistant/sensor/armonico_pi_status/config", "homeassistant/sensor/piano_status/config"):
                c.publish(t, "x", qos=1, retain=True).wait_for_publish(5)
            c.loop_stop()
            c.disconnect()
            cli = load("armonico_cli_clear", ROOT / "cli" / "armonico.py")
            n = cli.clear_broker({"MQTT_HOST": "127.0.0.1", "MQTT_PORT": str(port), "DEVICE": "yes"}, wait=1.0)
            self.assertEqual(n, 3)
            time.sleep(0.3)
            self.assertEqual(sorted(b.retained), ["homeassistant/sensor/piano_status/config", "piano/status"])
        finally:
            b.stop()


class OldDeviceTopics(unittest.TestCase):
    def test_a_branch_clears_only_what_is_under_it(self):
        """The update's one-time clearing of piano/device/ (install.sh clear_old_device_topics): the big piano's
        piano/ and every sensor stay."""
        import socket
        import time
        sys.path.insert(0, str(ROOT / "android" / "app" / "src" / "main" / "python"))
        from armonico_android.broker import Broker
        import paho.mqtt.client as mqtt
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        b = Broker(port=port, log=lambda *a: None)
        b.start()
        try:
            c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="t-pub2")
            c.connect("127.0.0.1", port)
            c.loop_start()
            for t in ("piano/device/octave", "piano/device/keyboards", "piano/status", "piano/devices",
                      "homeassistant/sensor/piano_status/config"):
                c.publish(t, "x", qos=1, retain=True).wait_for_publish(5)
            c.loop_stop()
            c.disconnect()
            cli = load("armonico_cli_branch", ROOT / "cli" / "armonico.py")
            self.assertEqual(cli.clear_broker({"MQTT_HOST": "127.0.0.1", "MQTT_PORT": str(port)}, wait=1.0,
                                              branch="piano/device"), 2)
            time.sleep(0.3)
            self.assertEqual(sorted(b.retained), ["homeassistant/sensor/piano_status/config", "piano/devices", "piano/status"])
        finally:
            b.stop()

    def test_the_installer_clears_through_the_command(self):
        text = (ROOT / "install.sh").read_text()
        self.assertIn('cli/armonico.py" clear-broker "$f" piano/device', text)
        self.assertIn('cli/armonico.py" clear-broker "$cfg"', text)
        self.assertNotIn('client_id="piano-purge"', text, "one clearing, in the CLI")
