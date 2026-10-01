"""device/lowpower.py: which Pi gets the light settings, and what they change."""
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "device"))

import lowpower  # noqa: E402


class Detect(unittest.TestCase):
    def d(self, model, mb, env=None):
        return lowpower.detect(env or {}, model, mb)

    def test_older_pis_are_low(self):
        self.assertTrue(self.d("Raspberry Pi 3 Model B Rev 1.2", 905))
        self.assertTrue(self.d("Raspberry Pi 3 Model B Plus Rev 1.3", 905))
        self.assertTrue(self.d("Raspberry Pi 2 Model B Rev 1.1", 925))
        self.assertTrue(self.d("Raspberry Pi Zero 2 W Rev 1.0", 416))
        self.assertTrue(self.d("Raspberry Pi Model B Plus Rev 1.2", 430))

    def test_pi4_and_newer_are_not(self):
        self.assertFalse(self.d("Raspberry Pi 4 Model B Rev 1.5", 7800))
        self.assertFalse(self.d("Raspberry Pi 4 Model B Rev 1.4", 1850))
        self.assertFalse(self.d("Raspberry Pi 5 Model B Rev 1.0", 4000))

    def test_small_memory_alone_is_low(self):
        self.assertTrue(self.d("", 900))
        self.assertFalse(self.d("", 0), "an unknown memory is not judged")
        self.assertFalse(self.d("", 16000))

    def test_env_wins(self):
        self.assertTrue(self.d("Raspberry Pi 5 Model B Rev 1.0", 8000, {"ARMONICO_LOWPOWER": "1"}))
        self.assertFalse(self.d("Raspberry Pi 3 Model B Rev 1.2", 905, {"ARMONICO_LOWPOWER": "0"}))


class Used(unittest.TestCase):
    def run_py(self, code, **env):
        out = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, %r); %s" % (str(ROOT / "device"), code)],
                             env={**os.environ, **env}, capture_output=True, text=True, timeout=120)
        return out.stdout.strip()

    def test_one_video_for_every_pi_at_the_screen_size(self):
        video = ROOT / "device" / "media" / "armonico-japanese-800.mp4"
        self.assertTrue(video.exists())
        self.assertEqual(sorted(p.name for p in (ROOT / "device" / "media").iterdir()),
                         ["armonico-japanese-1280.mp4", "armonico-japanese-800.mp4"])
        if subprocess.call(["which", "ffprobe"], stdout=subprocess.DEVNULL) == 0:
            out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height,codec_name",
                                  "-of", "csv=p=0", str(video)], capture_output=True, text=True)
            self.assertIn("h264,800,480", out.stdout)
        for low in ("1", "0"):
            self.assertEqual(self.run_py("import soak; print(soak.REST_VIDEO.name)", ARMONICO_LOWPOWER=low),
                             "armonico-japanese-800.mp4")

    def test_a_big_screen_plays_the_original_1280(self):
        big = ROOT / "device" / "media" / "armonico-japanese-1280.mp4"
        self.assertTrue(big.exists())
        if subprocess.call(["which", "ffprobe"], stdout=subprocess.DEVNULL) == 0:
            out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height,codec_name",
                                  "-of", "csv=p=0", str(big)], capture_output=True, text=True)
            self.assertIn("h264,1280,720", out.stdout)
        code = ("import screen; m = object.__new__(screen.Media); "
                "out = []\nfor w in (800, 1024, 1280, 1920):\n m.size = (w, 480)\n out.append(m.files('video')[0].name)\n"
                "print(','.join(out))")
        self.assertEqual(self.run_py(code), "armonico-japanese-800.mp4,armonico-japanese-800.mp4,"
                                            "armonico-japanese-1280.mp4,armonico-japanese-1280.mp4")

    def test_frames_and_live_view_rates(self):
        low = self.run_py("from ui import app, live; print(app.FPS, live.FPS)", ARMONICO_LOWPOWER="1")
        full = self.run_py("from ui import app, live; print(app.FPS, live.FPS)", ARMONICO_LOWPOWER="0")
        # 21.12.2026: the live view at 30, as the screen ("15 is very slow")
        self.assertEqual(low.split()[-2:], ["30", "30"], "the screen stays at 30 (the video's rate), and so does the live view")
        self.assertEqual(full.split()[-2:], ["30", "30"])

    def test_a_screen_recording_is_30_frames_on_every_pi(self):
        # 22.12.2026 ("everything for the Pi 3: comments only"): the Pi 3's 15 frames and 2 threads are comments now
        code = "from ui import recorder as r; c = r.video_cmd((800, 480), 'x'); print(r.FPS, c[c.index('-framerate') + 1], " \
               "c[c.index('-threads') + 1] if '-threads' in c else '-')"
        self.assertEqual(self.run_py(code, ARMONICO_LOWPOWER="1").split()[-3:], ["30", "30", "-"])
        self.assertEqual(self.run_py(code, ARMONICO_LOWPOWER="0").split()[-3:], ["30", "30", "-"])


class SoakWatches(unittest.TestCase):
    def test_frames_line_is_read(self):
        import soak
        m = soak.Monitor.FRAMES.search("Frames: 22.4 a second, drawing 31.0 ms, flip 2.5 ms (rest, anime, video 24.0")
        self.assertEqual(m.groups(), ("22.4", "31.0", "2.5", "rest", "anime"))


if __name__ == "__main__":
    unittest.main()
