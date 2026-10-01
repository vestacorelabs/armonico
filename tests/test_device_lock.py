"""20.12.2026: the screen lock (views_lock.py). Touches stop while it is on; holding the lock (or ☰) opens it, and
with a code set the pad asks for it. A touch as short as the panel's noise opens nothing."""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
try:
    from test_device_ui import load_screen, make_app, pygame
except Exception:
    pygame = None


@unittest.skipIf(pygame is None, "pygame is not installed")
class ScreenLock(unittest.TestCase):
    def setUp(self):
        self.app = make_app(load_screen(), (800, 480), "he")
        self.app.toast = mock.Mock()
        self.clock = [1000.0]
        self.mono = mock.patch("time.monotonic", lambda: self.clock[0])
        self.mono.start()
        self.sw, self.sh = self.app.cv.surf.get_size()
        self.app.woke = lambda: False

    def tearDown(self):
        self.mono.stop()

    def lockmod(self):
        return sys.modules[next(c for c in type(self.app).__mro__ if c.__name__ == "LockViews").__module__]

    def ev(self, kind, x, y):
        pg = pygame
        k = self.app.cv.scale if hasattr(self.app.cv, "scale") else 1
        return pg.event.Event(kind, x=x * k / self.sw, y=y * k / self.sh, finger_id=1)

    def touch(self, x, y, held):
        pg = pygame
        self.app.event(self.ev(pg.FINGERDOWN, x, y))
        self.clock[0] += held
        self.app.draw_lock()
        self.app.event(self.ev(pg.FINGERUP, x, y))
        self.app.draw_lock()

    def test_a_touch_does_nothing_while_locked(self):
        self.app.lock_now()
        with mock.patch.object(self.app, "pointer_down") as down:
            self.touch(100, 100, 0.2)
        down.assert_not_called()
        self.assertTrue(self.app.locked)

    def test_holding_the_lock_opens_it(self):
        L = self.lockmod()
        self.app.lock_now()
        self.touch(L.LOCK_X, L.LOCK_Y, 0.5)
        self.assertTrue(self.app.locked, "too short a hold")
        self.touch(L.LOCK_X, L.LOCK_Y, L.LOCK_HOLD + 0.1)
        self.assertFalse(self.app.locked)

    def test_menu_held_opens_it(self):
        self.app.lock_now()
        self.app.button("ok", False)
        self.assertTrue(self.app.locked)
        self.app.button("menu", True)
        self.assertFalse(self.app.locked)

    def test_power_held_while_locked_opens_it_and_no_menu(self):
        # 22.12.2026: held while locked it opens after LOCK_HOLD, the same as the lock on the screen, never the menu
        L = self.lockmod()
        self.app.lock_now()
        with mock.patch.object(self.app, "power_menu") as pm:
            self.app.power_button("down")
            self.clock[0] += 1.2
            self.app.power_button("hold")
            self.app.draw_lock()
            self.assertTrue(self.app.locked)
            self.clock[0] += L.LOCK_HOLD - 1.2 + 0.05
            self.app.draw_lock()
            self.app.power_button("up")
        pm.assert_not_called()
        self.assertFalse(self.app.locked)
        self.assertFalse(self.app.confirm)

    def test_a_code_is_set_twice_and_then_asked(self):
        L = self.lockmod()
        self.app.lock_set_code()
        for k in "1234" + "1234":
            self.app.lock_press(k)
        self.assertTrue(self.app.lock_has_code())
        self.assertNotIn("1234", str(self.app.st.get("lock_code")), "kept as a hash only")
        self.app.lock_now()
        self.app.button("menu", True)
        self.assertTrue(self.app.locked)
        self.assertEqual(self.app.lock_pad["mode"], "enter")
        for k in "9999":
            self.app.lock_press(k)
        self.assertTrue(self.app.locked)
        for k in "1234":
            self.app.lock_press(k)
        self.assertFalse(self.app.locked)
        self.assertIsNone(L.LockViews.lock_key_at(self.app, 0, 0))

    def test_the_power_button_locks_and_opens(self):
        """22.12.2026: a short press locks; locked, only holding it opens, timed as the lock's hold, never the menu."""
        with mock.patch.object(self.app, "root_power") as power:
            self.app.mqtt_event("piano/device/power", "press")
            self.assertTrue(self.app.locked)
            self.app.mqtt_event("piano/device/power", "down")
            self.app.mqtt_event("piano/device/power", "up")
            self.app.mqtt_event("piano/device/power", "press")         # a short press does not open it
            self.assertTrue(self.app.locked)
            self.assertIsNone(self.app.lock_pad)
            self.app.mqtt_event("piano/device/power", "down")
            self.assertEqual(self.app.lock_hold[0], "power")
            self.app.mqtt_event("piano/device/power", "hold")          # the service's 1.2 s: no menu over the lock
            self.assertIsNone(self.app.confirm)
            self.assertTrue(self.app.locked)
            self.clock[0] += self.lockmod().LOCK_HOLD + 0.05
            self.app.draw_lock()                                       # the ring closed: open
            self.assertFalse(self.app.locked)
            self.app.mqtt_event("piano/device/power", "up")
            self.app.mqtt_event("piano/device/power", "hold")          # unlocked: held, the power menu
            self.assertIsNotNone(self.app.confirm)
            self.app.mqtt_event("piano/device/power", "press")         # a press takes the question away
            self.assertIsNone(self.app.confirm)
            self.assertFalse(self.app.locked)
        power.assert_not_called()
        self.app.lock_set_code()
        for k in "12341234":
            self.app.lock_press(k)
        self.app.lock_now()
        self.app.mqtt_event("piano/device/power", "press")
        self.assertIsNone(self.app.lock_pad)                           # a short press: still nothing with a code
        self.app.mqtt_event("piano/device/power", "down")
        self.clock[0] += self.lockmod().LOCK_HOLD + 0.05
        self.app.draw_lock()
        self.assertEqual(self.app.lock_pad["mode"], "enter")

    def test_a_wrong_code_says_so_on_the_pad(self):
        """21.12.2026 ("a wrong code says nothing"): the line and the red dots on the pad, not a toast under the shade."""
        L = self.lockmod()
        self.app.lock_set_code()
        for k in "12341234":
            self.app.lock_press(k)
        self.app.lock_now()
        self.app.lock_passed()
        for k in "9999":
            self.app.lock_press(k)
        self.assertEqual(self.app.lock_pad["msg"][0], "lock.wrong")
        self.app.draw_lock()                                            # drawn with it, no error
        self.clock[0] += L.MSG_SECS + 0.1
        self.app.draw_lock()

    def test_two_different_codes_set_nothing(self):
        self.app.lock_set_code()
        for k in "1234" + "4321":
            self.app.lock_press(k)
        self.assertFalse(self.app.lock_has_code())

    def test_it_stays_locked_across_a_restart(self):
        self.app.lock_now()
        self.assertTrue(self.app.st.get("locked"))

    def test_one_card_asks_lock_or_code(self):
        cards = [c for c in self.app.settings_cells()["sys"] if c[0] == self.app.tr("lock.card")]
        self.assertEqual(len(cards), 1)
        cards[0][3]()
        self.app.answer(True)                        # ✓: lock
        self.assertTrue(self.app.locked)
        self.app.lock_open()
        cards[0][3]()
        self.app.answer(False)                       # ☰: the code
        self.assertEqual(self.app.lock_pad["mode"], "set1")


if __name__ == "__main__":
    unittest.main()
