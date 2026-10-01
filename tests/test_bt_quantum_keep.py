"""20.12.2026: a Bluetooth output keeps its fixed block after PipeWire restarts (audio.keep_bt_quantum)."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "device"))
from ui import audio  # noqa: E402


class KeepBtQuantum(unittest.TestCase):
    def test_no_bluetooth_output_changes_nothing(self):
        with mock.patch.object(audio, "_signature", return_value=(("51", "alsa_output.platform-headphones"),)), \
                mock.patch.object(audio, "hold_quantum") as hold:
            self.assertFalse(audio.keep_bt_quantum())
            hold.assert_not_called()

    def test_lost_hold_is_set_again(self):
        with mock.patch.object(audio, "_signature", return_value=(("60", "bluez_output.AA_BB.1"),)), \
                mock.patch.object(audio, "force_quantum_now", return_value=0), \
                mock.patch.object(audio, "hold_quantum", return_value=True) as hold:
            self.assertTrue(audio.keep_bt_quantum())
            hold.assert_called_once_with(True)

    def test_hold_in_place_is_left(self):
        with mock.patch.object(audio, "_signature", return_value=(("60", "bluez_output.AA_BB.1"),)), \
                mock.patch.object(audio, "force_quantum_now", return_value=audio.QUANTUM), \
                mock.patch.object(audio, "hold_quantum") as hold:
            self.assertFalse(audio.keep_bt_quantum())
            hold.assert_not_called()

    def test_reads_the_setting(self):
        out = "Found \"settings\" metadata 31\nupdate: id:0 key:'clock.force-quantum' value:'512' type:''\n"
        with mock.patch.object(audio, "_run", return_value=mock.Mock(stdout=out, returncode=0)):
            self.assertEqual(audio.force_quantum_now(), 512)


if __name__ == "__main__":
    unittest.main()
