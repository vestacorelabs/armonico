"""The on-screen keyboard is a real keyboard's keys in their places (US ANSI, and on the same keys the Israeli
SI 1452), in every place that takes typing, with a key to change between the Hebrew letters and the English ones. A name opens in Hebrew on a Hebrew screen; a secret or a technical field in English.

A USB keyboard types on a screen that gets key presses but no TEXTINPUT (straight on KMS).
"""
import sys
import unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "device"))
try:
    from test_device_ui import load_screen, make_app, pygame
except Exception:                      # no pygame
    pygame = None


def key_at(app, label):
    """The middle of the on-screen key with this label (views_settings.view_edit keeps their boxes)."""
    x, y, w, h = app.kb_boxes[label]
    return x + w / 2, y + h / 2


def hit_at(app, x, y):
    for hx, hy, hw, hh, fn in reversed(app.hits):
        if hx <= x <= hx + hw and hy <= y <= hy + hh:
            return fn
    return None


@unittest.skipIf(pygame is None, "no pygame")
class HebrewKeys(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_screen()

    def test_the_key_changes_the_letters_and_back(self):
        app = make_app(self.mod, lang="en")
        app.edit_field("x", lambda: "", lambda v: None)
        self.assertEqual(app.edit["kb"], "en")
        app.draw()
        fn = hit_at(app, *key_at(app, "עב"))
        self.assertIsNotNone(fn, "the key sits beside the backspace")
        fn()
        self.assertEqual(app.edit["kb"], "he")
        app.draw()
        first = hit_at(app, *key_at(app, "א"))             # a letter of the second row
        self.assertIsNotNone(first)
        first()
        self.assertTrue(any("א" <= c <= "ת" for c in app.edit["val"]), app.edit["val"])
        hit_at(app, *key_at(app, "EN"))()
        self.assertEqual(app.edit["kb"], "en")

    def test_hebrew_has_all_22_letters_and_the_final_forms(self):
        rows = "".join(self.mod_rows())
        for ch in "אבגדהוזחטיכלמנסעפצקרשתךםןףץ":
            self.assertIn(ch, rows)

    def mod_rows(self):
        import ui.views_settings as vs
        return vs.KB_HEBREW.values()

    def test_a_name_opens_in_hebrew_on_a_hebrew_screen_and_a_secret_in_english(self):
        he = make_app(self.mod, lang="he")
        he.open_page("profiles")
        he.settings_cells()["profiles"][0][3]()               # add a profile: its name
        self.assertEqual(he.edit["kb"], "he")
        en = make_app(self.mod, lang="en")
        en.open_page("profiles")
        en.settings_cells()["profiles"][0][3]()
        self.assertEqual(en.edit["kb"], "en")
        he.edit_field("PIN", lambda: "", lambda v: None, secret=True, keep=True)
        self.assertEqual(he.edit["kb"], "en")

    def test_shift_in_hebrew_types_the_us_keys_upper_mark_once_and_the_language_key_drops_it(self):
        app = make_app(self.mod, lang="he")
        app.edit_field("x", lambda: "", lambda v: None, kb="he")
        app.draw()
        hit_at(app, *key_at(app, "ש"))()
        hit_at(app, *key_at(app, "⇧"))()                       # as on a real Hebrew keyboard: ⇧ and a key
        app.draw()
        self.assertNotIn("ש", app.kb_boxes)                    # the keys show what they type now
        hit_at(app, *key_at(app, "@"))()
        app.draw()
        hit_at(app, *key_at(app, "ק"))()                       # one key only, then Hebrew again
        self.assertEqual(app.edit["val"], "ש@ק")
        hit_at(app, *key_at(app, "⇧"))()
        app.draw()
        hit_at(app, *key_at(app, "EN"))()                      # the language key: plain letters again
        self.assertFalse(app.caps)
        self.assertEqual(app.edit["kb"], "en")

    def test_the_hebrew_keys_are_the_israeli_standard_on_the_us_keys(self):
        en = make_app(self.mod, lang="en")
        en.edit_field("x", lambda: "", lambda v: None)
        en.draw()
        he = make_app(self.mod, lang="he")
        he.edit_field("x", lambda: "", lambda v: None, kb="he")
        he.draw()
        for us, heb in zip("qweasdzxc;',./[]`", "/'קשדגזסבף,תץ.][;"):
            with self.subTest(key=us):
                self.assertEqual(en.kb_boxes[us], he.kb_boxes[heb])

    def test_enter_saves_as_the_check_button_does(self):
        got = []
        app = make_app(self.mod, lang="en")
        app.edit_field("x", lambda: "", got.append, keep=True)
        app.draw()
        hit_at(app, *key_at(app, "a"))()
        hit_at(app, *key_at(app, "⏎"))()
        self.assertEqual(got, ["a"])


    def test_shift_once_one_capital_twice_locked_again_off(self):
        app = make_app(self.mod, lang="en")
        app.edit_field("x", lambda: "", lambda v: None)
        app.draw()
        hit_at(app, *key_at(app, "⇧"))()
        app.draw()
        hit_at(app, *key_at(app, "Q"))()
        app.draw()
        hit_at(app, *key_at(app, "q"))()
        self.assertEqual(app.edit["val"], "Qq")                # once: one capital
        hit_at(app, *key_at(app, "⇧"))()
        hit_at(app, *key_at(app, "⇧"))()                       # twice at once: locked
        app.draw()
        hit_at(app, *key_at(app, "W"))()
        app.draw()
        hit_at(app, *key_at(app, "E"))()
        self.assertEqual(app.edit["val"], "QqWE")
        hit_at(app, *key_at(app, "⇧"))()                       # once more: off
        app.draw()
        hit_at(app, *key_at(app, "r"))()
        self.assertEqual(app.edit["val"], "QqWEr")

    def test_real_layout_language_key_at_the_left_no_at_sign_among_letters(self):
        """21.12.2026: the rows flush at both ends at a real keyboard's widths (15 keys), no empty tray before a row
        and no stretched key; every mark printed small in its key's corner."""
        app = make_app(self.mod, lang="en")
        app.edit_field("x", lambda: "", lambda v: None)
        app.draw()
        b = app.kb_boxes
        self.assertLess(b["עב"][0], b["space"][0])             # the language key at the left of the bottom row
        self.assertLess(b["עב"][0], 40)
        self.assertNotIn("@", b)                                # @ is ⇧ with 2, as on the real keys
        pitch = b["2"][0] - b["1"][0]
        left = b["`"][0]
        for key, off in (("q", 1.5), ("a", 1.75), ("z", 2.25), ("1", 1.0)):   # Tab, Caps and ⇧ before them, as real
            self.assertAlmostEqual((b[key][0] - left) / pitch, off, delta=0.01)
        for first in ("`", "Del", "⇪", "⇧", "עב"):              # every row starts at the same left edge
            self.assertAlmostEqual(b[first][0], left, delta=0.5)
        for last in ("⌫", "\\", "⏎", "→"):                     # and ends at the same right edge
            self.assertAlmostEqual(b[last][0] + b[last][2], b["⌫"][0] + b["⌫"][2], delta=0.5)
        self.assertEqual(b["⌫"][1], b["1"][1])                  # ⌫ ends the digits' row, ⏎ the A row
        self.assertEqual(b["⏎"][1], b["a"][1])
        self.assertEqual(b["\\"][1], b["q"][1])
        for x, y, w, h in b.values():
            self.assertTrue(0 <= x and x + w <= 800, (x, w))

    def test_every_printable_character_can_be_typed(self):
        """A password may hold any mark: all 95 printable ASCII characters are on the keys, plain or with ⇧."""
        app = make_app(self.mod, lang="en")
        app.edit_field("x", lambda: "", lambda v: None)
        app.draw()
        got = set(app.kb_boxes)
        hit_at(app, *key_at(app, "⇧"))()
        app.draw()
        got |= set(app.kb_boxes)
        for c in (chr(i) for i in range(33, 127)):
            self.assertIn(c, got)

    def test_caps_lock_gives_capital_letters_and_keeps_the_digits(self):
        app = make_app(self.mod, lang="en")
        app.edit_field("x", lambda: "", lambda v: None)
        app.draw()
        hit_at(app, *key_at(app, "⇪"))()
        app.draw()
        hit_at(app, *key_at(app, "A"))()
        app.draw()
        hit_at(app, *key_at(app, "1"))()
        app.draw()
        hit_at(app, *key_at(app, "B"))()
        self.assertEqual(app.edit["val"], "A1B")
        hit_at(app, *key_at(app, "⇪"))()
        app.draw()
        hit_at(app, *key_at(app, "c"))()
        self.assertEqual(app.edit["val"], "A1Bc")

    def test_del_removes_the_character_after_the_cursor(self):
        app = make_app(self.mod, lang="en")
        app.edit_field("x", lambda: "abc", lambda v: None)
        app.draw()
        app.edit["cur"] = 1
        hit_at(app, *key_at(app, "Del"))()
        self.assertEqual(app.edit["val"], "ac")

if __name__ == "__main__":
    unittest.main()


@unittest.skipIf(pygame is None, "no pygame")
class UsbKeyboard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_screen()

    def key(self, app, k, mod=0, text=None):
        pg = pygame
        app.event(pg.event.Event(pg.KEYDOWN, key=k, mod=mod, unicode=""))
        if text is not None:
            app.event(pg.event.Event(pg.TEXTINPUT, text=text))
        app.flush_typed()

    def app(self):
        app = make_app(self.mod, lang="en")
        app.edit_field("x", lambda: "", lambda v: None)
        return app

    def test_letters_are_typed_without_textinput(self):
        app = self.app()
        self.key(app, pygame.K_a)
        self.key(app, pygame.K_b, mod=pygame.KMOD_LSHIFT)
        self.key(app, pygame.K_1)
        self.key(app, pygame.K_1, mod=pygame.KMOD_LSHIFT)
        self.key(app, pygame.K_SPACE)
        self.key(app, pygame.K_KP5)
        self.assertEqual(app.edit["val"], "aB1! 5")

    def test_no_double_letter_when_textinput_comes(self):
        app = self.app()
        self.key(app, pygame.K_a, text="a")
        self.assertEqual(app.edit["val"], "a")

    def test_control_keys_type_nothing(self):
        app = self.app()
        self.key(app, pygame.K_c, mod=pygame.KMOD_LCTRL)
        self.assertEqual(app.edit["val"], "")

    def test_left_shift_alt_changes_language_and_types_hebrew(self):
        pg = pygame
        app = self.app()
        self.assertEqual(app.edit["kb"], "en")
        app.event(pg.event.Event(pg.KEYDOWN, key=pg.K_LALT, mod=pg.KMOD_LSHIFT | pg.KMOD_LALT, unicode=""))
        self.assertEqual(app.edit["kb"], "he")
        self.key(app, pg.K_a, text="a")            # a TEXTINPUT with it is not typed twice
        self.key(app, pg.K_e)
        self.key(app, pg.K_SPACE)
        self.assertEqual(app.edit["val"], "שק ")
        self.key(app, pg.K_a, mod=pg.KMOD_RSHIFT)   # ⇧ in Hebrew: the Latin capital, and the upper mark of a digit
        self.key(app, pg.K_2, mod=pg.KMOD_RSHIFT)
        self.assertEqual(app.edit["val"], "שק A@")
        app.event(pg.event.Event(pg.KEYDOWN, key=pg.K_LSHIFT, mod=pg.KMOD_LSHIFT | pg.KMOD_LALT, unicode=""))
        self.assertEqual(app.edit["kb"], "en")


if __name__ == "__main__":
    unittest.main()


class Cursor(unittest.TestCase):
    """20.11.2026: the space bar ran to the right edge; the bottom right now holds ← and →, which move the cursor."""
    @classmethod
    def setUpClass(cls):
        cls.mod = load_screen()

    def press(self, app, label):
        x, y, w, h = app.kb_boxes[label]
        fn = next(f for hx, hy, hw, hh, f in reversed(app.hits) if hx <= x + w / 2 <= hx + hw and hy <= y + h / 2 <= hy + hh)
        fn()
        app.draw()

    def test_arrows_move_the_cursor_and_typing_goes_in_there(self):
        app = make_app(self.mod, lang="en")
        app.edit_field("x", lambda: "abd", lambda v: None)
        app.draw()
        b = app.kb_boxes
        self.assertEqual(b["←"][1], b["space"][1])
        self.assertLess(b["space"][2], 8 * (b["2"][0] - b["1"][0]))     # about as long as a real space bar
        self.assertEqual(sum(1 for k in b if k == "⏎"), 1)
        self.press(app, "←")
        self.press(app, "c")
        self.assertEqual(app.edit["val"], "abcd")
        self.press(app, "⌫")
        self.assertEqual(app.edit["val"], "abd")
        self.press(app, "→")
        self.assertIsNone(app.edit.get("cur"))
        self.press(app, "e")
        self.assertEqual(app.edit["val"], "abde")
