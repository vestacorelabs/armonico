"""device/ui/balcony.py: the girl's drawings stay put on the screen as she plays (18.12.2026: "she jumps up and down
with the piano and the chair, at a steady beat"). The play clip's drawings are cut two ways, a pixel apart at the top
and with the same bottom; scaled and placed each by its own size, they came out a pixel apart on the screen."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "device"))

from ui import balcony as B          # noqa: E402


class Place(unittest.TestCase):
    def test_every_drawing_of_a_clip_shares_its_edges_on_the_screen(self):
        info = json.loads((ROOT / "device" / "ui" / "data" / "anime" / "balcony.json").read_text(encoding="utf-8"))
        WW, WH = info["wide"]
        for sw, sh in ((800, 480), (1024, 600), (1280, 720), (480, 320)):
            k = sw / WW
            oy = max(0, sh - round(sw * WH / WW))
            for clip, frames in info["clips"].items():
                bottoms, lefts, rights = set(), set(), set()
                edge = {}
                for stem, box in frames.values():
                    x, y, w, h = box
                    edge.setdefault((x + w, y + h), set())
                    sw_, sh_ = B.scaled_size(box, w, h, k)
                    left, top = round(x * k), oy + round(y * k)
                    edge[(x + w, y + h)].add((left + sw_, top + sh_))
                    lefts.add((x, left))
                for k_, seen in edge.items():
                    self.assertEqual(len(seen), 1, (sw, clip, k_, seen))

    def test_the_two_cuts_of_the_play_clip_end_on_the_same_row(self):
        k, oy = 800 / 1679, 137
        out = set()
        for box in ([332, 295, 186, 383], [332, 296, 186, 382]):
            w, h = B.scaled_size(box, box[2], box[3], k)
            out.add(oy + round(box[1] * k) + h)
        self.assertEqual(len(out), 1)


if __name__ == "__main__":
    unittest.main()
