"""device/ui/gpu.py: the GPU's way of showing the screen, on the device's KMS screen where SDL gives no window
surface (18.12.2026, the load test: "no window surface", the GPU never used)."""
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "device"))

try:
    import pygame                              # noqa: E402
except ImportError:                            # pragma: no cover - no pygame here
    raise unittest.SkipTest("pygame is missing")
from ui import gpu                             # noqa: E402


class Format(unittest.TestCase):
    def test_the_screens_format_is_read_from_its_masks(self):
        pygame.init()
        for bits, masks, want in ((32, (0xFF0000, 0xFF00, 0xFF, 0), 0x16161804),
                                  (32, (0xFF0000, 0xFF00, 0xFF, 0xFF000000), 0x16362004),
                                  (32, (0xFF, 0xFF00, 0xFF0000, 0), 0x16561804),
                                  (16, (0xF800, 0x7E0, 0x1F, 0), 0x15151002)):
            surf = pygame.Surface((8, 8), 0, bits, masks)
            self.assertEqual(gpu.surface_format(surf), want, (bits, masks))

    def test_a_format_not_in_the_list_is_none(self):
        pygame.init()
        self.assertIsNone(gpu.surface_format(pygame.Surface((8, 8), 0, 8)))

    def test_no_window_surface_takes_the_screens_own_format(self):
        pygame.init()
        g = gpu.GpuScreen.__new__(gpu.GpuScreen)

        class Sdl:
            @staticmethod
            def SDL_GetWindowSurface(win):
                return None                    # what SDL gives on the KMS screen with a renderer
        g.sdl, g.win = Sdl, object()
        surf = pygame.Surface((800, 480), 0, 32, (0xFF0000, 0xFF00, 0xFF, 0))
        self.assertEqual(g._format(surf), 0x16161804)
        with self.assertRaises(RuntimeError):
            g._format(pygame.Surface((8, 8), 0, 8))


if __name__ == "__main__":
    unittest.main()
