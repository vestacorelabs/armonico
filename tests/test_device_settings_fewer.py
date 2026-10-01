"""Fewer cards and fewer pages in the device's settings (17.12.2026): the rest screen and the figure on the look's page,
the 3 helps of the ear step follow how much help, the stop button with the alarm, the broker's 4 fields from one
card, Home Assistant and Telegram on one page."""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
import test_device_ui as T  # noqa: E402


class Fewer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = T.load_screen()

    def app(self, **settings):
        return T.make_app(self.mod, settings=settings)

    def test_the_rest_screen_and_the_figure_sit_on_the_look_page(self):
        app = self.app()                                     # the classic theme: a figure to choose
        self.assertNotIn("rest", app.settings_cells())
        titles = [c[0] for c in app.settings_cells()["look"]]
        # 20.12.2026: the button bar went onto the size's card, one card less before them
        self.assertEqual(titles[3:6], [app.tr("c.night"), app.tr("c.rest"), app.tr("c.char")])
        before = app.rest_content
        with mock.patch.object(app.screen.media, "stop"):
            app.settings_cells()["look"][4][3]()
        self.assertNotEqual(app.rest_content, before)
        app.screen.settings["theme"] = "anime"               # she has no choice of figure
        self.assertNotIn(app.tr("c.char"), [c[0] for c in app.settings_cells()["look"]])

    def test_how_much_help_carries_the_three_hints(self):
        app = self.app()
        sent = []
        app.screen.engine.post = lambda path, kw: sent.append(kw)
        app.screen.engine.overview["settings"] = {"level": "beginner"}
        cells = app.lesson_cells()
        self.assertEqual(len(cells), 5, "the clicks, the pace, how much help, the names, the race")
        cells[2][3]()                                        # a lot of help → some help
        self.assertEqual(sent[-1], {"level": "intermediate", "ear_first_gold": False, "ear_direction": True, "ear_gold": True})
        app.lesson_cells()[2][3]()                           # → no help
        self.assertEqual(sent[-1]["level"], "advanced")
        self.assertFalse(any(sent[-1][k] for k in ("ear_first_gold", "ear_direction", "ear_gold")))

    def test_the_stop_button_is_on_the_alarm_page(self):
        app = self.app()
        self.assertNotIn(app.tr("c.stop"), [c[0] for c in app.settings_cells()["place"]])
        alarm = [c[0] for c in app.settings_cells()["alarm"]]
        self.assertEqual(alarm[-2:], [app.tr("c.stop"), app.tr("c.alarmTest")])

    def test_the_broker_asks_its_4_fields_from_one_card(self):
        app = self.app()
        app.broker.update(type="external", host="", user="", port=1883)
        app.open_page("conn")
        cells = app.settings_cells()["conn"]
        details = [c for c in cells if c[0] == app.tr("c.details")]
        self.assertEqual(len(details), 1)
        for gone in ("c.addr", "c.user", "c.port"):
            self.assertNotIn(app.tr(gone), [c[0] for c in cells])
        details[0][3]()
        labels = []
        for val in ("10.0.0.9", "piano", "pw", "1884"):
            self.assertEqual(app.view, "edit")
            labels.append(app.edit["label"])
            app.edit["val"] = val
            app.edit_done()
        self.assertEqual(labels, [app.tr("c.addrE"), app.tr("c.userE"), app.tr("c.pass"), app.tr("c.port")])
        self.assertEqual((app.broker["host"], app.broker["user"], app.broker["pass"]), ("10.0.0.9", "piano", "pw"))
        self.assertEqual(str(app.broker["port"]), "1884")
        self.assertEqual(app.view, "settings")

    def test_cancel_in_the_middle_goes_back_to_settings(self):
        app = self.app()
        app.broker.update(type="external")
        app.open_page("conn")
        [c for c in app.settings_cells()["conn"] if c[0] == app.tr("c.details")][0][3]()
        app.edit["val"] = "10.0.0.9"
        app.edit_done()
        app.edit_cancel()                                    # on the user's field
        self.assertEqual((app.view, app.page), ("settings", "conn"))
        self.assertEqual(app.broker["host"], "10.0.0.9")

    def test_home_assistant_and_telegram_share_one_page(self):
        app = self.app(ha_done=True)
        with mock.patch.object(type(app), "local_now", lambda self: False):
            titles = [c[0] for c in app.settings_cells()["ha"]]
        self.assertEqual(titles[:4], [app.tr("c.ha"), app.tr("c.token"), app.tr("c.tg"), app.tr("c.bot")])
        self.assertNotIn("tg", app.settings_cells())

    def test_a_device_key_rises_on_a_screen_without_the_keys(self):
        """18.12.2026: a key of the device pressed on the home screen, the settings and the like: its note rises from
        the key as on the lesson screen in a browser, at the full frame rate. Not in a lesson, the game or free play,
        which show the keys themselves."""
        from ui.topics import TOPICS
        app = self.app()
        app.screen.engine.state.update(device_labels="num", device_key_labels=list("1a2b34c5d6e7"),
                                       device_key_colours=[[200, 40, 40]] * 12)
        app.go("rest")
        app.mqtt_event(TOPICS + "/device/key", "4 12.5")
        self.assertEqual([k for k, _ in app.pops], [4])
        self.assertTrue(app.pops_on())
        app.draw()
        self.assertGreater(app.key_place(12)[0], app.key_place(0)[0])

    def test_the_pressed_key_shoots_a_column_of_light(self):
        """18.12.2026, design 4 of the first demo: a column of light the width of the key from the key toward the top,
        a bright edge on the key, and the key's name big at the top once the column has reached it."""
        import time as _t
        from ui.widgets import BAR, H
        app = self.app()
        app.screen.engine.state.update(device_labels="num", device_key_labels=list("1a2b34c5d6e7"),
                                       device_key_colours=[[200, 40, 40]] * 12)
        app.go("rest")
        app.pops = [(4, _t.monotonic() - 0.2)]            # grown, at full strength
        with mock.patch.object(app.cv, "rect", wraps=app.cv.rect) as rect, \
                mock.patch.object(app.cv, "text", wraps=app.cv.text) as text, \
                mock.patch.object(app, "pop_trail", wraps=app.pop_trail) as light:
            app.draw_key_pops()
        x, w = app.key_place(4)
        edge = [c.args for c in rect.call_args_list if tuple(c.args[4][:3]) == (200, 40, 40)]
        self.assertEqual(len(edge), 1)
        self.assertAlmostEqual(edge[0][1], H - BAR - 5)
        args = light.call_args
        self.assertTrue(args.kwargs["from_bottom"])
        self.assertAlmostEqual(args.args[2] + args.args[4], H - BAR)          # from the key
        self.assertAlmostEqual(args.args[4], H - BAR - app.POP_TOP)           # up to the top
        self.assertIn("3", [c.args[0] for c in text.call_args_list])          # its name, big
        app.pops = [(4, _t.monotonic() - 0.05)]           # still growing: no name yet
        with mock.patch.object(app.cv, "text", wraps=app.cv.text) as text:
            app.draw_key_pops()
        self.assertEqual(text.call_count, 0)

    def test_an_alarm_time_that_is_not_hh_mm_is_the_default(self):
        """18.12.2026: a broken alarm time made follow_alarm raise on every tick, and the rest of the tick never ran."""
        app = self.app(alarm={"on": True, "time": "7h", "days": "all", "song": "x"})
        self.assertEqual(app.alarm()["time"], "07:00")
        app.follow_alarm()                                  # no error
        app.st["alarm"]["time"] = "6:30"
        self.assertEqual(app.alarm()["time"], "6:30")       # a valid one is left as it is


if __name__ == "__main__":
    unittest.main()
