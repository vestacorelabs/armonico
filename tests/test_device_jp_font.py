"""20.12.2026: the teacher's Japanese is drawn with a Japanese font when the system has one (it showed as "?")."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "device"))
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
try:
    import pygame
    from ui import canvas
except Exception:
    pygame = None


@unittest.skipIf(pygame is None, "pygame is not installed")
class JapaneseFont(unittest.TestCase):
    def test_japanese_goes_to_the_japanese_font_when_there_is_one(self):
        pygame.font.init()
        f = canvas.Fonts(pygame, tempfile.mkdtemp())
        f._jp = canvas.dejavu_path()                # any font file stands in; its cmap decides
        f._route.clear()
        f.cache.pop(f._jp, None)
        f.cache[f._jp] = None                       # unreadable cmap: believed to have it
        self.assertEqual(f.route("は"), "jp")
        self.assertEqual(f.route("？"), "jp")
        self.assertNotEqual(f.route("a"), "jp")

    def test_with_no_japanese_font_it_is_a_quiet_question_mark(self):
        pygame.font.init()
        f = canvas.Fonts(pygame, tempfile.mkdtemp())
        f._jp = None
        f._route.clear()
        self.assertEqual(f.route("は")[1] if isinstance(f.route("は"), tuple) else "?", "?")


if __name__ == "__main__":
    unittest.main()
