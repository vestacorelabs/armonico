"""Two Bluetooth sound devices (14.12.2026): a second pair of headphones took the Pi's chip down, Wi-Fi with it,
and the screen fell and came back.

- The combine sink is never taken away under the streams playing into it: they are moved to AUX first.
"""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))
import test_device_ui as T                           # noqa: E402  (sets the dummy SDL drivers)
from test_device_usb_rec import audio, DUMP          # noqa: E402

pygame = T.pygame
A = "bt:bluez_output.5A_7D_32_56_71_6C.1"
B = "bt:bluez_output.11_22_33_44_55_66.1"


def fake_pactl(calls, inputs_on_mix=("7", "8"), json_inputs="[]"):
    state = {"looks": 0}

    def fake(*cmd, timeout=5):
        calls.append(cmd)
        if cmd[:4] == ("pactl", "list", "short", "sinks"):
            return mock.Mock(returncode=0, stdout="3\tarmonico_mix\tx\n1\talsa_output.platform-bcm2835_audio.stereo-fallback\tx\n")
        if cmd[:4] == ("pactl", "list", "short", "sink-inputs"):
            state["looks"] += 1                      # the streams follow the new default after the first look
            on = inputs_on_mix if state["looks"] == 1 else ()
            return mock.Mock(returncode=0, stdout="".join(f"{i}\t3\tx\n" for i in on) + "9\t1\tx\n")
        if cmd[:4] == ("pactl", "list", "short", "modules"):
            return mock.Mock(returncode=0, stdout="12\tmodule-combine-sink\tsink_name=armonico_mix sinks=a,b\n")
        if cmd[:3] == ("pactl", "-f", "json"):
            return mock.Mock(returncode=0, stdout=json_inputs)
        return mock.Mock(returncode=0, stdout="")
    return fake


class TheMixGoesOnlyAfterItsStreamsLeft(unittest.TestCase):
    def test_new_mix(self):
        calls = []
        with mock.patch.object(audio, "_run", fake_pactl(calls)), \
                mock.patch.object(audio, "sinks", return_value=audio.sinks(DUMP)), mock.patch("time.sleep"):
            audio.mix_load(["alsa_output.platform-bcm2835_audio.stereo-fallback", "bluez_output.11_22_33_44_55_66.1"])
        self.assertFalse([c for c in calls if c[:2] == ("pactl", "move-sink-input")], "never moved by hand: that ties them")
        unload = next(i for i, c in enumerate(calls) if c[:2] == ("pactl", "unload-module"))
        dflt = next(i for i, c in enumerate(calls) if c[:2] == ("wpctl", "set-default"))
        looks = [i for i, c in enumerate(calls) if c[:4] == ("pactl", "list", "short", "sink-inputs")]
        self.assertLess(dflt, looks[0])
        self.assertGreaterEqual(len(looks), 2, "waited until they left")
        self.assertLess(looks[-1], unload)

    def test_back_to_one_output(self):
        calls = []
        with mock.patch.object(audio, "_run", fake_pactl(calls)), \
                mock.patch.object(audio, "sinks", return_value=audio.sinks(DUMP)), mock.patch("time.sleep"):
            ok, _ = audio.apply("aux")
        self.assertTrue(ok)
        self.assertFalse([c for c in calls if c[:2] == ("pactl", "move-sink-input")])
        unload = next(i for i, c in enumerate(calls) if c[:2] == ("pactl", "unload-module"))
        looks = [i for i, c in enumerate(calls) if c[:4] == ("pactl", "list", "short", "sink-inputs")]
        self.assertLess(looks[-1], unload)


class TiedStreamsSetFree(unittest.TestCase):
    def test_unpin(self):
        calls = []
        js = json.dumps([
            {"properties": {"object.id": "83", "node.name": "PipeWire ALSA [python3.13]"}},
            {"properties": {"object.id": "104", "node.name": "output.armonico_mix_alsa_output.platform-x"}},
        ])
        with mock.patch.object(audio, "_run", fake_pactl(calls, json_inputs=js)):
            self.assertEqual(audio.unpin_streams(), 1)
        dels = [c for c in calls if c[0] == "pw-metadata"]
        self.assertEqual(dels, [("pw-metadata", "-n", "default", "-d", "83", "target.object"),
                                ("pw-metadata", "-n", "default", "-d", "83", "target.node")])

    def test_apply_sets_them_free_first(self):
        calls = []
        with mock.patch.object(audio, "_run", fake_pactl(calls)), \
                mock.patch.object(audio, "sinks", return_value=audio.sinks(DUMP)), mock.patch("time.sleep"):
            audio.apply("aux")
        self.assertEqual(calls[0][:3], ("pactl", "-f", "json"))


if __name__ == "__main__":
    unittest.main()
