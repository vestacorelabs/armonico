"""A Bluetooth MIDI keyboard (the Armonico keychain on its ESP32): known by its BLE MIDI service, listed as a MIDI
keyboard and not as sound, and left out of the look for silent sound devices (19.12.2026)."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "device"))
import root_actions as ra  # noqa: E402

INFO = """Device 24:6F:28:AA:BB:CC (public)
\tName: Armonico Keychain
\tAlias: Armonico Keychain
\tPaired: no
\tTrusted: yes
\tConnected: no
\tUUID: Generic Access Profile    (00001800-0000-1000-8000-00805f9b34fb)
\tUUID: Vendor specific           (03B80E5A-EDE8-4B33-A751-6CE34EC4C700)
"""


class BleMidi(unittest.TestCase):
    def test_known_by_its_service(self):
        i = ra.bt_info(INFO)
        self.assertTrue(i["midi"])
        self.assertFalse(i["audio"])
        self.assertEqual(ra.bt_kind(i), "midi")

    def test_a_speaker_is_not_midi(self):
        i = ra.bt_info("\tName: Box\n\tIcon: audio-card\n\tUUID: Audio Sink (0000110b-0000-1000-8000-00805f9b34fb)\n")
        self.assertFalse(i["midi"])
        self.assertEqual(ra.bt_kind(i), "audio")

    def test_sorted_with_sound_devices(self):
        self.assertEqual(ra.BT_KIND_ORDER["midi"], ra.BT_KIND_ORDER["audio"])

    def test_text_in_both_languages(self):
        sys.path.insert(0, os.path.join(ROOT, "device", "ui"))
        import texts
        self.assertEqual(texts.T["bt.midi"], ("MIDI keyboard", "מקלדת MIDI"))


if __name__ == "__main__":
    unittest.main()
