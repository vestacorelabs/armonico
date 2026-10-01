"""Add-ons (lessons/piano_addons.py, 18.12.2026): optional folders in private/, ignored by git. With none the program
is the public one, every mark in the lesson screen goes away; with one, its pieces come in; and nothing an add-on
does, at loading or in a hook, stops the engine, the screen or the root actions."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lessons"))
import piano_addons                              # noqa: E402
import piano_game as game                        # noqa: E402


def folder(files):
    """A private/ folder: {"name/file.py": text}."""
    base = Path(tempfile.mkdtemp())
    for rel, text in files.items():
        (base / rel).parent.mkdir(parents=True, exist_ok=True)
        (base / rel).write_text(text)
    return base


class Loader(unittest.TestCase):
    def load(self, files, part="engine"):
        said = []
        with mock.patch.dict(os.environ, {"ARMONICO_ADDONS": str(folder(files))}):
            mods = piano_addons.load(part, log=said.append)
        return mods, said

    def test_none_at_all(self):
        with mock.patch.dict(os.environ, {"ARMONICO_ADDONS": ""}):
            self.assertEqual(piano_addons.load("engine"), [])
        with mock.patch.dict(os.environ, {"ARMONICO_ADDONS": "/nonexistent/private"}):
            self.assertEqual(piano_addons.load("engine"), [])

    def test_a_good_one_and_a_broken_one(self):
        mods, said = self.load({"good/engine.py": "GUARDED = ('x',)\nHE = {'a': 'b'}\ndef hi(n): return n + 1\n",
                                "broken/engine.py": "raise RuntimeError('boom')\n",
                                "other/cli.py": "COMMANDS = {}\n", "Bad-Name/engine.py": "X = 1\n"})
        self.assertEqual([m.ADDON_NAME for m in mods], ["good"])
        self.assertIn("broken/engine.py not loaded: RuntimeError: boom", said[0])
        self.assertEqual(piano_addons.joined(mods, "GUARDED"), ("x",))
        self.assertEqual(piano_addons.merged(mods, "HE"), {"a": "b"})
        self.assertEqual(piano_addons.call(mods, "hi", 1), [2])

    def test_a_hook_that_raises_is_said_and_skipped(self):
        mods, _ = self.load({"a/engine.py": "def f(): raise ValueError('no')\n", "b/engine.py": "def f(): return 7\n"})
        said = []
        self.assertEqual(piano_addons.call(mods, "f", log=said.append), [None, 7])
        self.assertIn("a.f: ValueError: no", said[0])

    def test_a_part_sees_names_as_they_are_now(self):
        names = {"x": 1}
        view = piano_addons.live(names)
        names["x"] = 2
        self.assertEqual(view.x, 2)
        with self.assertRaises(AttributeError):
            view.nothing


class EnginePage(unittest.TestCase):
    def test_no_add_on_leaves_no_mark(self):
        with mock.patch.object(game, "ADDONS", []):
            page = game.render_page()
        self.assertNotIn("addon:", page)

    def test_the_pieces_go_to_their_marks(self):
        good = SimpleNamespace(ADDON_NAME="good", page=lambda: {"modals": "<div id=addonBox></div>\n",
                                                               "replace": [("The screen code and the status screen",
                                                                            "The screen code, the status screen and more")]})
        bad = SimpleNamespace(ADDON_NAME="bad", page=lambda: 1 / 0)
        with mock.patch.object(game, "ADDONS", [bad, good]):
            page = game.render_page()
        self.assertIn("<div id=addonBox></div>\n<div id=\"edBar\">", page)
        self.assertIn("The screen code, the status screen and more", page)
        self.assertNotIn("addon:", page)

    def test_routes_of_an_add_on_that_fails_are_not_found(self):
        bad = SimpleNamespace(ADDON_NAME="bad", get=lambda h, p: 1 / 0, post=lambda h, p, d: 1 / 0, POST_CAPS={"/x/": 9})
        with mock.patch.object(game, "ADDONS", [bad]):
            self.assertIsNone(game.addon_get(None, "/api/x"))
            self.assertFalse(game.addon_post(None, "/x/y", {}))
            self.assertEqual(game.addon_cap("/x/y", 500), 9)
            self.assertEqual(game.addon_cap("/other", 500), 500)


class Screen(unittest.TestCase):
    def test_a_broken_screen_add_on_leaves_the_screen_as_it_is(self):
        os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
        os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
        try:
            import pygame  # noqa: F401
        except ImportError:
            self.skipTest("pygame is not installed")
        sys.path.insert(0, str(ROOT / "device"))
        import ui.app as app
        base = folder({"broken/device_ui.py": "raise RuntimeError('boom')\n",
                       "clash/device_ui.py": "class Base:\n    pass\nclass Sub(Base):\n    pass\nVIEWS = (Base, Sub)\n"})
        with mock.patch.dict(os.environ, {"ARMONICO_ADDONS": str(base)}), mock.patch.object(app, "log"):
            views = app._load_addons()
            self.assertEqual([v.__name__ for v in views], ["Base", "Sub"])   # the broken one skipped
            cls, went = app.with_addons(app.App, views)    # mixins in an order no class can have
        self.assertIs(cls, app.App)
        self.assertEqual(went, ())


class RootActions(unittest.TestCase):
    def test_an_add_on_never_replaces_an_action(self):
        import importlib.util
        base = folder({"a/root.py": "ROOT_ACTIONS = {'reboot': lambda p, a: None, 'a-thing': lambda p, a: None}\n"})
        with mock.patch.dict(os.environ, {"ARMONICO_ADDONS": str(base)}):
            spec = importlib.util.spec_from_file_location("ra_addons", ROOT / "device" / "root_actions.py")
            ra = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(ra)
        self.assertIn("a-thing", ra.ACTIONS)
        self.assertNotEqual(ra.ACTIONS["reboot"].__module__, "armonico_addon_a_root")


if __name__ == "__main__":
    unittest.main()
