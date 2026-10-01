"""The load test (device/soak.py) and the fixes that came with its first report.

The card: hidden in Settings › System › Tests until 7 touches on the Armonico logo in About (each within 1.5 s),
its page and the three root actions (soak-start, -stop, -export) with what they accept. The report's
helpers: GPIO pins held low, the radio's country, the power source, the result line for the card.

The fixes: a key that chatters is pressed once (Device.bounced), the mixer gives the same silence without
work (Mixer.block), a title's emoji is left out instead of drawn as "?" (Canvas.drawable), and the bridge
sends each key through one mosquitto_pub that stays open (note_pub), not a new one per key.
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
try:
    from test_device_ui import load_screen, make_app, pygame
except Exception:                      # no pygame
    pygame = None


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@unittest.skipIf(pygame is None, "pygame is not installed")
class Card(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_screen()

    def apps(self):
        for lang in ("en", "he"):
            app = make_app(self.mod, lang=lang)
            app.SOAK_STATUS = Path(tempfile.mkdtemp()) / "status.json"     # no test on this machine
            yield app

    def test_seven_touches_on_the_armonico_logo_show_the_card_last_on_the_test_page(self):
        for app in self.apps():
            clock = [100.0]
            app.t = lambda: clock[0]
            self.assertFalse(app.soak_card_on())
            self.assertEqual(len(app.settings_cells()["test"]), 3)
            for _ in range(6):
                app.soak_tap()
                clock[0] += 0.5
            self.assertFalse(app.soak_card_on())
            clock[0] += 2                                # a pause: the count starts over
            for _ in range(7):
                app.soak_tap()
                clock[0] += 0.5
            self.assertTrue(app.soak_card_on())
            self.assertEqual(app.screen.toast[0], app.tr("soakShown"))
            cells = app.settings_cells()["test"]
            self.assertEqual(len(cells), 4)
            self.assertEqual(cells[3][0], app.tr("sk.t"))
            from ui.views_settings import SUB_PAGES
            self.assertEqual(SUB_PAGES["soak"], ("test", 3))

    def test_the_logo_is_a_touch_target_in_about(self):
        for app in self.apps():
            app.go("about")
            app.draw()
            from ui.canvas import W
            boxes = [h[:4] for h in app.hits if getattr(h[-1], "__name__", "") == "soak_tap"]
            want = (W - 24 - 92) if app.lang == "he" else 24          # on the logo, on the reading side
            self.assertEqual(boxes, [(want, 70, 92, 92)])

    def test_the_page_offers_lengths_switches_and_a_start_that_asks_first(self):
        for app in self.apps():
            app.soak_shown = True
            cells = app.settings_cells()["soak"]
            self.assertEqual(len(cells), 7)
            self.assertIsNone(cells[0][3])               # the state is shown, not touched
            seen = set()
            for _ in range(5):
                seen.add(app.soak_len_name())
                app.settings_cells()["soak"][1][3]()
            self.assertEqual(len(seen), 5)
            tg = app.soak_tg
            app.settings_cells()["soak"][2][3]()
            self.assertEqual(app.soak_tg, not tg)
            with mock.patch("ui.system.request") as req:
                app.settings_cells()["soak"][4][3]()
                self.assertIsNotNone(app.confirm)        # asked, nothing sent yet
                req.assert_not_called()
            self.assertIsNone(app.settings_cells()["soak"][5][3])   # nothing to stop
            self.assertIsNone(app.settings_cells()["soak"][6][3])   # no report yet

    def test_a_running_test_locks_the_choices_and_offers_stop(self):
        for app in self.apps():
            app.SOAK_STATUS.write_text(json.dumps({"state": "running", "t0": time.time() - 600, "total": 3600,
                                                   "phase": "שיעור", "phase_en": "lesson"}))
            app._soak_seen = (-1e9, {})
            self.assertTrue(app.soak_card_on())          # shown even without the touches
            cells = app.settings_cells()["soak"]
            for i in (1, 2, 3, 4, 6):
                self.assertIsNone(cells[i][3], i)
            self.assertIsNotNone(cells[5][3])
            self.assertIn("0:10", cells[0][1])

    def test_a_test_far_past_its_end_is_stale_and_hides_again(self):
        for app in self.apps():
            app.SOAK_STATUS.write_text(json.dumps({"state": "running", "t0": time.time() - 9000, "total": 900}))
            app._soak_seen = (-1e9, {})
            self.assertEqual(app.soak_state()["state"], "stale")
            self.assertFalse(app.soak_card_on())

    def test_the_last_result_and_its_report(self):
        for app in self.apps():
            app.soak_shown = True
            app.SOAK_STATUS.write_text(json.dumps({"state": "done", "zip": "soak-2026-11-10-193913.zip",
                                                   "result": {"level": 0, "he": "עברה", "en": "Passed"}}))
            app._soak_seen = (-1e9, {})
            cells = app.settings_cells()["soak"]
            self.assertIn("עברה" if app.lang == "he" else "Passed", cells[0][1])
            self.assertIsNotNone(cells[6][3])


@unittest.skipIf(pygame is None, "pygame is not installed")
class RestVideo(unittest.TestCase):
    """The test shows the rest screen as the video and as the animation in turn, never saving the setting."""
    @classmethod
    def setUpClass(cls):
        cls.mod = load_screen()

    def strip(self, app, **d):
        app.mqtt_event("piano/device/soak", json.dumps(dict({"state": "run", "beat": time.time()}, **d)))

    def test_the_strip_picks_the_rest_screen_while_the_test_runs(self):
        app = make_app(self.mod, settings={"rest": "animation"})
        self.strip(app, rest="video")
        self.assertEqual(app.rest_content, "video")
        self.assertEqual(app.screen.rest_mode(), "video")
        self.assertEqual(app.st["rest"], "animation")              # the setting itself is untouched
        app.view, app.last_input = "rest", -1e9
        self.assertFalse(app.asleep())                             # the video plays on, as with sleep off
        self.strip(app, rest="animation")
        self.assertEqual(app.rest_content, "animation")
        self.assertFalse(app.asleep(), "the animation's phase measures the rest screen, not the sleep screen")
        self.strip(app, state="end")
        self.assertTrue(app.asleep(), "after the test the sleep setting is back in force")

    def test_a_test_that_died_or_ended_leaves_the_setting(self):
        app = make_app(self.mod, settings={"rest": "animation"})
        app.mqtt_event("piano/device/soak", json.dumps({"state": "run", "beat": time.time() - 400, "rest": "video"}))
        self.assertEqual(app.rest_content, "animation")            # no beat for minutes
        self.strip(app, state="end", rest="video")
        self.assertEqual(app.rest_content, "animation")
        app.mqtt_event("piano/device/soak", "")
        self.assertEqual(app.screen.rest_mode(), "animation")


class RootActions(unittest.TestCase):
    def setUp(self):
        self.ra = load("ra_soak", "device/root_actions.py")
        self.p = mock.Mock()

    def test_the_actions_are_known(self):
        for a in ("soak-start", "soak-stop", "soak-export"):
            self.assertIn(a, self.ra.ACTIONS)

    def test_start_takes_only_the_lengths_the_screen_offers(self):
        for bad in (5, 30, 999, "60", None, 60.5):
            with mock.patch.object(self.ra, "soak_cmd") as cmd:
                with self.assertRaises(ValueError):
                    self.ra.do_soak_start(self.p, {"minutes": bad})
                cmd.assert_not_called()

    def test_start_arms_then_restarts(self):
        with mock.patch.object(self.ra, "soak_cmd", return_value=(0, "ok")) as cmd, \
                mock.patch.object(self.ra, "nap"), mock.patch.object(self.ra, "run") as run:
            self.ra.do_soak_start(self.p, {"minutes": 480, "telegram": False, "alarm": True})
        args = cmd.call_args[0]
        self.assertEqual(args[:3], ("start", "480m", "--reboot-later"))
        self.assertIn("--no-telegram", args)
        self.assertNotIn("--no-alarm", args)
        run.assert_called_once_with("systemctl", "reboot", "--no-wall")

    def test_start_that_fails_does_not_restart(self):
        with mock.patch.object(self.ra, "soak_cmd", return_value=(1, "שירותים לא פעילים")), \
                mock.patch.object(self.ra, "run") as run:
            with self.assertRaises(RuntimeError):
                self.ra.do_soak_start(self.p, {"minutes": 60})
        run.assert_not_called()

    def test_export_copies_the_newest_report_only(self):
        t = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, t, ignore_errors=True)
        src, stick = t / "soak", t / "stick" / "Armonico recordings"
        src.mkdir()
        stick.mkdir(parents=True)
        (src / "soak-2026-11-01-100000.zip").write_bytes(b"old")
        (src / "soak-2026-11-10-193913.zip").write_bytes(b"new" * 1000)
        (src / "status.json").write_text("{}")
        (src / "soak-x.zip").write_bytes(b"not a report")
        sr = mock.Mock(stick=lambda: stick, open_dir=lambda base, parts: os.open(base, os.O_RDONLY | os.O_DIRECTORY))
        with mock.patch.object(self.ra, "SOAK_DIR", src), mock.patch.object(self.ra, "screen_rec", return_value=sr):
            self.ra.do_soak_export(self.p, {})
        out = t / "stick" / self.ra.REPORTS_ON_STICK
        self.assertEqual([x.name for x in out.iterdir()], ["soak-2026-11-10-193913.zip"])
        self.assertEqual((out / "soak-2026-11-10-193913.zip").read_bytes(), b"new" * 1000)
        self.assertEqual(json.loads(self.p.call_args[0][2])["copied"], 1)

    def test_export_with_no_report_says_so(self):
        t = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, t, ignore_errors=True)
        with mock.patch.object(self.ra, "SOAK_DIR", t / "missing"):
            self.ra.do_soak_export(self.p, {})
        self.assertTrue(json.loads(self.p.call_args[0][2])["none"])


class Helpers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = load("soak_mod", "device/soak.py")

    def test_the_made_telegram_command_names_the_bot_home_assistant_kept(self):
        """18.11.2026: "sent" was never seen for /pianostatus and /pianostop. The package answers them through the
        bot of the command's own event, and the made event named none."""
        cls = next(c for c in vars(self.s).values() if isinstance(c, type) and hasattr(c, "phase_telegram"))
        for kept, want in (("abc123", {"config_entry_id": "abc123"}), ("unknown", None), ("", None)):
            calls = []

            class HA:
                def call(_s, method, path, body=None, timeout=10):
                    calls.append((method, path, body))
                    return (200, {"state": kept}, 1.0) if method == "GET" else (200, None, 1.0)
            o = cls.__new__(cls)
            o.ha, o.chat = HA(), "12345"
            o.mark, o.remote_row = (lambda: 0), (lambda *a, **k: None)
            o.tg("/pianostatus", ["device"])
            o.tg("/pianostop", ["device"])
            posts = [c for c in calls if c[0] == "POST"]
            self.assertEqual(len(posts), 2)
            self.assertEqual([c[2].get("bot") for c in posts], [want, want], kept)
            self.assertEqual(posts[0][2]["chat_id"], 12345)
            self.assertEqual(len([c for c in calls if c[0] == "GET"]), 1)        # asked once

    def test_the_key_a_lesson_waits_for_in_every_form(self):
        """18.12.2026: "a lesson, and nothing happens". A folded note comes as "67:-1"; it was read as no key at all."""
        k = self.s.expect_key
        self.assertEqual([k("60"), k("67:-1"), k("55:1"), k("60 55 67"), k("-1"), k(""), k("x")],
                         [60, 67, 55, 60, -1, None, None])

    def test_lengths(self):
        p = self.s.parse_duration
        self.assertEqual(p("15m"), 15)
        self.assertEqual(p("8h"), 480)
        self.assertEqual(p("1h30m"), 90)

    def test_a_pin_held_low_with_its_pull_up_is_found_on_the_header_only(self):
        out = textwrap.dedent("""\
             3: ip    pu | hi // GPIO3 = input
             4: ip    pu | lo // GPIO4 = input
            17: ip    pu | hi // GPIO17 = input
            30: ip    pu | lo // GPIO30 = input
            22: op dh pd | hi // GPIO22 = output
        """)
        self.assertEqual(self.s.gpio_held_low(out), [4])
        self.assertEqual(self.s.gpio_held_low(""), [])

    def test_the_telegram_summary_is_short_and_right_to_left(self):
        import tempfile, json as j
        d = Path(tempfile.mkdtemp())
        (d / "run.json").write_text(j.dumps({"elapsed": 900}))
        (d / "verdicts.json").write_text(j.dumps([
            [1, "מדינת הרדיו", "x", ""], [0, "עומס מעבד", "ממוצע 26% · 95% 47% · שיא 53%", ""],
            [0, "השהיית קליד (מגע עד הגשר)", "חציון 49 ms · 95% 60 ms · 99% 64 ms · אבדו 0 מתוך 481", ""]]))
        t = self.s.summary_text(d, "/home/pi/soak-a.zip")
        self.assertTrue(all(x.startswith("\u200f") for x in t.splitlines()))
        self.assertIn("15 דק'", t)
        self.assertIn("לבדוק: מדינת הרדיו", t)
        self.assertIn("מעבד: ממוצע 26% · שיא 53%", t)
        self.assertIn("קליד: 95% 60 ms · אבדו 0 מתוך 481", t)
        self.assertIn("soak-a.zip", t)
        self.assertFalse(self.s.send_summary(d, None, ""))          # בלי צ'אט: לא שולח כלום

    def test_the_radio_country_against_the_cmdline(self):
        reg = "global\ncountry DE: DFS-ETSI\n\t(2400 - 2483 @ 40)\n\nphy#0 (self-managed)\ncountry 99: DFS-UNSET\n"
        r = self.s.regdom("console=tty1 cfg80211.ieee80211_regdom=IL rootwait", reg)
        # הרדיו מנהל את המדינה בעצמו (phy 99): ה-DE הכללי לא משנה את השידור, ולכן זה תקין עם הסבר
        self.assertEqual((r["want"], r["global"], r["ok"], r["self"]), ("IL", "DE", True, True))
        self.assertIn("he", r)
        hard = self.s.regdom("cfg80211.ieee80211_regdom=IL", reg.replace("country 99", "country DE"))
        self.assertEqual((hard["ok"], hard["self"]), (False, False))
        self.assertIn("he", hard)
        self.assertTrue(self.s.regdom("console=tty1", reg)["ok"])
        self.assertTrue(self.s.regdom("cfg80211.ieee80211_regdom=DE", reg)["ok"])

    def test_a_key_home_assistant_lost_moves_no_other_key_time(self):
        k = self.s.HaKeys(wait=2)
        for i, note in enumerate(("60", "62", "64", "60")):
            k.add(note, 100.0 + i)                     # 4 keys a second apart
        # HA lost the first 60: its echoes come 70 ms after each of the others
        self.assertEqual(k.answer("62", 101.07), 70.0)
        self.assertEqual(k.answer("64", 102.07), 70.0)
        self.assertEqual(k.answer("60", 103.07), 70.0)     # the lost 60 (3 s old, past the wait) is out, not paired
        self.assertIsNone(k.answer("60", 103.2))          # nothing left waiting
        self.assertIsNone(k.answer("65", 103.2))          # a key nobody pressed

    def test_a_late_broker_on_the_network_is_not_the_device(self):
        from collections import deque
        fake = mock.Mock(env={"MQTT_HOST": "192.168.40.155"}, rtt_window=deque([(100.0, 9.0), (105.0, 2900.0)]))
        self.assertTrue(self.s.Soak.net_slow(fake, 120.0))
        self.assertTrue(self.s.Soak.net_slow(fake, 200.0), "the keys of the minute after it are still its own")
        self.assertFalse(self.s.Soak.net_slow(fake, 240.0), "2 minutes later it is old news")
        fake.rtt_window = deque([(100.0, 9.0), (105.0, -1)])
        self.assertTrue(self.s.Soak.net_slow(fake, 110.0), "a message that never came back")
        fake.env = {"MQTT_HOST": "localhost"}
        self.assertFalse(self.s.Soak.net_slow(fake, 110.0), "a broker on the Pi is the device itself")

    def test_a_pi_3s_own_hub_and_network_chip_are_not_usb_devices(self):
        t = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, t, ignore_errors=True)
        for port, cls, vid, pid in (("1-1", "09", "0424", "9514"), ("1-1.1", "ff", "0424", "ec00"),
                                    ("1-1.2", "00", "0951", "1666")):
            d = t / port
            d.mkdir()
            for n, v in (("bDeviceClass", cls), ("idVendor", vid), ("idProduct", pid), ("product", "x")):
                (d / n).write_text(v + "\n")
        ext = self.s.usb_external(t)
        self.assertEqual([e["id"] for e in ext], ["0951:1666"])

    def test_the_frames_line_gives_the_scene_its_theme_and_the_idle_share(self):
        m = self.s.Monitor.FRAMES.search("Frames: 8.1 a second, drawing 40.0 ms, flip 8.0 ms (songs, anime, 800x480, idle 92%)")
        self.assertEqual(m.groups(), ("8.1", "40.0", "8.0", "songs", "anime"))
        self.assertEqual(self.s.Monitor.IDLE.search(m.string).group(1), "92")
        self.assertIsNone(self.s.Monitor.IDLE.search("Frames: 30.0 a second, drawing 13.0 ms, flip 3.0 ms (free, anime, 800x480)"))
        v = self.s.Monitor.VIDEO.search("Frames: 23.7 a second, drawing 27.5 ms, flip 8.0 ms (rest, anime, 800x480, "
                                        "video 29.9 frames a second came, 23.6 shown)")
        self.assertEqual(v.groups(), ("29.9", "23.6"))
        st = self.s.Monitor.STEPS.search("Frames: 24.0 a second, drawing 33.0 ms, flip 7.5 ms (free, anime, 800x480, "
                                         "on time 52% late 46% very late 2%)")
        self.assertEqual(st.groups(), ("52", "46", "2"))
        sg = self.s.Monitor.STAGES.search("Stages: lesson, ms a frame: start 0.1, backdrop 9.0, view 18.2, overlays 1.0, "
                                          "test strip 0.4, finish 6.0, tick 3.1, flip 7.6; canvas: widgets.py:keys:546 "
                                          "6.10, app.py:finish_frame:1237 5.50; mode: fast on")
        self.assertEqual(sg.group(1), "lesson")
        self.assertIn("view 18.2", sg.group(2))
        self.assertEqual(sg.group(3), "widgets.py:keys:546 6.10, app.py:finish_frame:1237 5.50")
        self.assertEqual(sg.group(4), "fast on")
        k = self.s.Monitor.KEYSCREEN.search("(free, anime, 800x480, on time 52% late 46% very late 2%, "
                                            "key to screen 41 ms 95% 77 ms, fast on)")
        self.assertEqual(k.groups(), ("41", "77"))
        self.assertEqual(self.s.Monitor.FAST.search(k.string).group(1), "on")
        self.assertEqual(self.s.Monitor.IDLE.search("(songs, anime, 800x480, idle 92%, on time 90% late 9% "
                                                    "very late 1%)").group(1), "92")
        p = self.s.Monitor.PROFILE.search("Profile: lesson, 5990 samples, wait 22%; self: canvas.py:_polys:361 18%; "
                                          "total: app.py:draw 71%, canvas.py:_polys 30%")
        self.assertEqual(p.group(1, 2, 3), ("lesson", "5990", "22"))
        self.assertEqual(p.group(5), "app.py:draw 71%, canvas.py:_polys 30%")

    def test_the_power_source(self):
        with mock.patch.object(self.s, "poe_current", return_value=None), \
                mock.patch.object(self.s, "read", side_effect=lambda p, d="": "0" if "carrier" in str(p) else ""), \
                mock.patch.object(self.s, "POE_DIRS", ()):
            self.assertEqual(self.s.power_source({})["src"], "USB-C")
        with mock.patch.object(self.s, "poe_current", return_value=1250), mock.patch.object(self.s, "read", return_value=""):
            d = self.s.power_source({})
            self.assertEqual(d["src"], "PoE")
            self.assertIn("1250", d["he"])

    def test_the_result_line_for_the_card(self):
        t = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, t, ignore_errors=True)
        (t / "run.json").write_text(json.dumps({"elapsed": 7200}))
        (t / "verdicts.json").write_text(json.dumps([[0, "a", "", ""], [1, "b", "", ""]]))
        r = self.s.result_line(t)
        self.assertEqual((r["level"], r["hours"]), (1, 2.0))
        (t / "run.json").write_text(json.dumps({"elapsed": 60, "interrupted": True}))
        self.assertEqual(self.s.result_line(t)["level"], 2)

    def test_the_songs_it_plays_make_no_shortcut(self):
        import threading
        t = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, t, ignore_errors=True)
        fake = mock.Mock(env={"RUN_DIR": str(t)}, quit=threading.Event())
        th = threading.Thread(target=self.s.Soak.quiet_shortcuts, args=(fake,), daemon=True)
        th.start()
        time.sleep(1.3)
        fake.quit.set()
        th.join(3)
        flag = t / "piano_screen_keys"
        self.assertTrue(flag.exists())
        self.assertLess(time.time() - flag.stat().st_mtime, 3)
        flag.unlink()
        (t / "piano_screen_keys").symlink_to(t / "elsewhere")          # never written through a link
        fake.quit.clear()
        th = threading.Thread(target=self.s.Soak.quiet_shortcuts, args=(fake,), daemon=True)
        th.start()
        time.sleep(1.3)
        fake.quit.set()
        th.join(3)
        self.assertFalse((t / "elsewhere").exists())

    def test_the_card_wear_section(self):
        t = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, t, ignore_errors=True)
        (t / "writes.csv").write_text("t,pid,comm,group,kb\n60,1,journald,other,2048\n120,2,python3,device,512\n")
        (t / "system.csv").write_text("t,swap_used\n0,0\n")
        got = []
        h = self.s.wear_section(t, {"root_mount": "/dev/mmcblk0p2 ext4 rw,relatime", "swaps": "Filename\n/var/swap file 100 0 -2"},
                                [{"sd_w_mb": "10"}, {"sd_w_mb": "400"}], 3600, lambda *a: got.append(a))
        self.assertIn("journald", h)
        names = [g[1] for g in got]
        self.assertIn("כתיבה לכרטיס SD", names)
        self.assertIn("גישה לקבצים נכתבת לכרטיס", names)          # no noatime
        self.assertIn("swap על הכרטיס", names)
        self.assertEqual(dict((g[1], g[0]) for g in got)["כתיבה לכרטיס SD"], 1)   # 400 MB in an hour

    def test_the_rest_video_is_a_phase_of_its_own(self):
        self.assertIn("video", self.s.PHASE_HE)
        self.assertTrue(hasattr(self.s.Soak, "phase_video"))
        self.assertTrue(str(self.s.REST_VIDEO).endswith("device/media/armonico-japanese-800.mp4"))

    def test_the_live_view_stream_is_a_phase_read_as_obs_reads_it(self):
        """22.12.2026: the live view's stream in the load test: a line a second of what came, as OBS reads it."""
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from unittest import mock
        for d in (self.s.PHASE_HE, self.s.PHASE_EN, self.s.PHASE_COLOR):
            self.assertIn("live", d)
        seen = {}

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                seen["ua"] = self.headers.get("User-Agent")
                self.send_response(200)
                self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=b")
                self.end_headers()
                self.wfile.write(b"--b\r\n")
                now = time.monotonic()
                for i in range(6):
                    body = b"\xff\xd8" + b"x" * 2046
                    self.wfile.write(f"Content-Type: image/jpeg\r\nX-Quality: 97\r\nX-Encode: 9.5\r\n"
                                     f"X-Taken: {now - 0.03:.4f}\r\nX-Made: {now - 0.02:.4f}\r\nX-Sent: {now:.4f}\r\n"
                                     f"Content-Length: {len(body)}\r\n\r\n".encode() + body + b"\r\n--b\r\n")
                    self.wfile.flush()
                    time.sleep(0.25)

        srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        port = srv.server_address[1]
        try:
            soak = self.s.Soak.__new__(self.s.Soak)
            soak.quit = threading.Event()
            soak.t = lambda: 1.0
            soak.event = mock.Mock()
            soak.live_csv = mock.Mock()
            soak.live_reader("c0de" * 4, threading.Event(), ["video"], port)
        finally:
            srv.shutdown()
        self.assertIn("Lavf", seen["ua"], "read as OBS reads it: every picture once")
        rows = [c.args[0] for c in soak.live_csv.row.call_args_list]
        self.assertTrue(rows, "a line a second")
        self.assertEqual(rows[0]["quality"], "97")
        self.assertEqual(rows[0]["part"], "video")
        self.assertEqual(rows[0]["kb"], 2.0)

    def test_the_network_services_together_are_a_phase(self):
        """22.12.2026: the lesson screen in a phone, the status page, OBS and the archives at once, timed per answer."""
        for d in (self.s.PHASE_HE, self.s.PHASE_EN, self.s.PHASE_COLOR):
            self.assertIn("net", d)
        for name in ("phase_net", "net_page", "net_status", "net_call"):
            self.assertTrue(hasattr(self.s.Soak, name), name)
        self.assertEqual(self.s.Soak.NET_PAGE_EVERY, 0.1, "the lesson screen asks /state every 100 ms")

    def test_results_live_in_roots_own_folder_not_the_data_folder(self):
        self.assertEqual(str(self.s.OUT_ROOT), "/var/lib/armonico-soak")
        ra = load("ra_soak2", "device/root_actions.py")
        self.assertEqual(ra.SOAK_DIR, self.s.OUT_ROOT)
        self.assertIn('rm -rf "/var/lib/${APP:?}-soak"', (ROOT / "install.sh").read_text())


class Sampler(unittest.TestCase):
    """device/ui/sampler.py: on only while the load test asks, a line a minute of where the screen's time went."""

    def test_a_line_a_minute_of_the_busy_samples(self):
        smp = load("sampler_mod", "device/ui/sampler.py")
        lines = []
        s = smp.Sampler(lambda: "lesson")
        s.main = __import__("threading").get_ident()
        with mock.patch.object(smp, "EVERY", 0.002), mock.patch.object(smp, "_ours", lambda path: True), \
                mock.patch("builtins.print", lambda *a, **k: lines.append(a[0])):
            self.assertIsNone(s.report("fast on"), "off: no line")
            s.set(True)
            s.set(True)                                  # already on: still one thread
            end = time.monotonic() + 0.4
            while time.monotonic() < end:
                sum(i * i for i in range(2000))
            text = s.report("fast on")
            s.set(False)
        self.assertFalse(s.on)
        self.assertEqual(lines, [text])
        self.assertRegex(text, r"^Profile: lesson, \d+ samples, wait \d+%; self: .+; total: .+; mode: fast on$")
        m = load("soak_mod2", "device/soak.py").Monitor.PROFILE.search(text)
        self.assertEqual((m.group(1), m.group(7)), ("lesson", "fast on"))

    def test_the_comparison_and_the_samplers_cost_in_the_report(self):
        t = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, t, ignore_errors=True)
        (t / "frames.csv").write_text(
            "t,fps,draw_ms,flip_ms,view,theme,idle,video_fps,video_came,on_time,late,very_late,fast,sampler\n"
            "60,28,26,7,free,anime,0,,,85,15,0,on,\n120,23,36,7,free,anime,0,,,40,58,2,off,\n"
            "180,28,27,7,free,anime,0,,,82,18,0,on,\n240,22,37,7,free,anime,0,,,38,60,2,off,\n"
            "300,28,26,7,free,anime,0,,,84,16,0,on,off\n")
        (t / "info.json").write_text(json.dumps({"model": "Raspberry Pi 3 Model B Rev 1.2", "minutes": 5}))
        (t / "run.json").write_text(json.dumps({"phases": [[0, 300, "free"]], "elapsed": 300}))
        s = load("soak_mod3", "device/soak.py")
        s.report(t)
        v = {x[1]: x[2] for x in json.loads((t / "verdicts.json").read_text())}
        self.assertIn("free 28/s, 26 ms, בזמן 84%", v["קצב ציור המסך"], "the plain minutes are left out")
        self.assertIn("free: 26 ms מול 36 ms, בזמן 84% מול 39%", v["הציור המהיר מול הרגיל (השוואה)"])
        self.assertIn("26.5 ms עם הדגימה, 26.0 ms בלעדיה", v["עלות הדגימה"])

    def test_a_screen_with_keys_in_a_few_minutes_does_not_color_the_row(self):
        t = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, t, ignore_errors=True)
        head = "t,fps,draw_ms,flip_ms,view,on_time,steady,fast,key_ms,key_p95\n"
        free = "".join(f"{60 * i},30,8,3,free,98,,on,27,37\n" for i in range(1, 7))
        (t / "frames.csv").write_text(head + free + "420,29,15,3,rest,95,40,on,51,490\n")
        (t / "info.json").write_text(json.dumps({"model": "Raspberry Pi 4 Model B Rev 1.4", "minutes": 7}))
        (t / "run.json").write_text(json.dumps({"phases": [[0, 420, "free"]], "elapsed": 420,
                                                "counts": {"notes": 1000, "lost": 2}}))
        (t / "latency.csv").write_text("t,note,ms\n10,60,4\n20,62,5\n")
        (t / "lost.csv").write_text("t,note,how\n99.6,60,wait\n250.2,64,next\n")
        (t / "net.csv").write_text("t,mqtt_ms,dns_ms,tg_ms,tg_code\n5,1,18,500,200\n305,1,-1,16,0\n605,1,17,4500,0\n")
        s = load("soak_mod4", "device/soak.py")
        s.report(t)
        v = {x[1]: x for x in json.loads((t / "verdicts.json").read_text())}
        self.assertEqual(v["מלחיצה עד שהמסך מראה אותה"][0], 0)
        self.assertIn("rest: חציון 51 ms, 95% 490 ms (1 דק' בלבד)", v["מלחיצה עד שהמסך מראה אותה"][2])
        self.assertIn("(בשנייה 100, 250 לבדיקה)", v["השהיית קליד (מגע עד הגשר)"][2])
        self.assertIn("1 מתוך 2 הכישלונות היו בלי תרגום שמות", v["הגעה ל-Telegram (getMe)"][2])
        self.assertIn("ב-1 דקות, עד 40% מהפריימים", v["קצב ציור המסך"][2])

    def test_a_lost_press_is_written_with_the_time_it_was_pressed(self):
        s = load("soak_mod5", "device/soak.py")
        fake = mock.Mock(counts={"lost": 0})
        fake.t.return_value = 103.0
        s.Soak.lost_key(fake, time.monotonic() - 3, 64, "wait")
        self.assertEqual(fake.counts["lost"], 1)
        row = fake.lost_csv.row.call_args[0][0]
        self.assertEqual((row["t"], row["note"], row["how"]), (100.0, 64, "wait"))

    def test_the_code_is_named_the_same_in_the_zip_and_installed(self):
        t = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, t, ignore_errors=True)
        s = load("soak_mod6", "device/soak.py")
        self.assertEqual(s.code_id(t), "")
        (t / "device" / "__pycache__").mkdir(parents=True)
        (t / "device" / "a.py").write_text("1")
        one = s.code_id(t)
        self.assertEqual(len(one), 8)
        (t / "device" / "__pycache__" / "a.py").write_text("x")
        self.assertEqual(s.code_id(t), one)
        (t / "device" / "a.py").write_text("2")
        self.assertNotEqual(s.code_id(t), one)

    def test_the_load_test_turns_it_on_only_while_its_beat_is_fresh(self):
        if pygame is None:
            self.skipTest("pygame is not installed")
        app = make_app(load_screen())
        now = time.time()
        app.soak = {"state": "run", "profile": True, "beat": now}
        self.assertTrue(app.soak_profile())
        app.soak["beat"] = now - 600
        self.assertFalse(app.soak_profile())
        app.soak = {"state": "end", "profile": True, "beat": now}
        self.assertFalse(app.soak_profile())
        app.soak = None
        self.assertFalse(app.soak_profile())

    def test_the_comparison_turns_the_quick_ways_off_every_other_minute_and_back_after(self):
        if pygame is None:
            self.skipTest("pygame is not installed")
        app = make_app(load_screen())
        from ui import canvas
        from ui.topics import TOPICS
        self.addCleanup(setattr, canvas.Canvas, "FAST", True)
        app.sampler.set = lambda want: setattr(app.sampler, "on", bool(want))
        app.soak = {"state": "run", "profile": True, "ab": True, "beat": time.time()}
        seen = []
        for _ in range(6):
            app.soak_minute()
            seen.append((canvas.Canvas.FAST, app.sampler.on))
        self.assertEqual([f for f, _ in seen], [True, False, True, False, True, False])
        self.assertEqual([o for _, o in seen], [True, True, True, False, True, True], "one minute in five without it")
        app.mqtt_event(TOPICS + "/device/soak", "")
        self.assertTrue(canvas.Canvas.FAST)
        self.assertFalse(app.sampler.on)
        self.assertIsNone(app._ab_minute)


class Fixes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pi = load("pi_soak_fixes", "device/armonico_pi.py")

    def test_a_key_that_chatters_is_one_press_and_one_release(self):
        d = object.__new__(self.pi.Device)
        now = [10.0]
        with mock.patch.object(self.pi.time, "monotonic", lambda: now[0]), mock.patch.object(self.pi, "log") as log:
            self.assertFalse(d.bounced(3, True))      # pressed
            now[0] += 0.12
            self.assertFalse(d.bounced(3, False))     # let go
            now[0] += 0.015
            self.assertTrue(d.bounced(3, True))       # 15 ms later: the contact bounced
            now[0] += 0.01
            self.assertTrue(d.bounced(3, False))      # its release is left out too
            now[0] += 0.2
            self.assertFalse(d.bounced(3, True))      # a real second press
            self.assertFalse(d.bounced(4, True))      # another key is not touched
        self.assertEqual(d.bounces, {3: 1})
        self.assertIn("Key bounce", log.call_args[0][0])

    def test_the_debounce_holds_long_enough_for_a_tact_switch(self):
        self.assertGreaterEqual(self.pi.BOUNCE, 0.015)
        self.assertGreater(self.pi.REPRESS, self.pi.BOUNCE)

    def test_the_midi_input_waits_about_a_second_not_a_millisecond(self):
        # alsa_midi hands its seconds to select.poll(), which counts milliseconds: timeout=1 was a busy loop
        import inspect
        src = inspect.getsource(self.pi.Device._input) if hasattr(self.pi.Device, "_input") else \
            next(inspect.getsource(c._input) for c in vars(self.pi).values() if isinstance(c, type) and hasattr(c, "_input"))
        self.assertIn("timeout=1000", src)

    def test_the_tempo_map_is_the_same_without_merging_the_whole_file(self):
        import random
        import mido
        sys.path.insert(0, str(ROOT / "lessons"))
        import piano_numbers as pn

        def merged(mid):                     # what it was: every message of the file merged and copied
            marks, tick, tempo = [(0, 500000)], 0, 500000
            for msg in mido.merge_tracks(mid.tracks):
                tick += msg.time
                if msg.type == "set_tempo" and msg.tempo != tempo:
                    tempo = msg.tempo
                    marks.append((tick, tempo))
            return marks
        rnd = random.Random(3)
        m = mido.MidiFile(ticks_per_beat=480)
        for _ in range(5):                   # tempo changes on several tracks, some at the same tick
            tr = mido.MidiTrack()
            m.tracks.append(tr)
            for _ in range(300):
                if rnd.random() < 0.1:
                    tr.append(mido.MetaMessage("set_tempo", tempo=rnd.choice([400000, 500000, 600000]),
                                               time=rnd.choice([0, 240])))
                tr.append(mido.Message("note_on", note=60, velocity=70, time=rnd.choice([0, 120])))
        files = [m] + [mido.MidiFile(f) for f in sorted((ROOT / "setup" / "music").glob("*.mid"))]
        for f in files:
            self.assertEqual(pn.tempo_map(f), merged(f))

    def test_silence_is_the_same_block_every_time(self):
        m = self.pi.Mixer(4)
        a, b = m.block(4096), m.block(4096)
        self.assertEqual(a, bytes(4096))
        self.assertIs(a, b)
        self.assertEqual(len(m.block(2048)), 2048)

    def test_threads_get_their_function_names(self):
        import threading
        if sys.version_info >= (3, 14) or not Path("/proc/self/task").exists():
            self.skipTest("Python names threads itself, or no /proc")
        got = []

        def watch_power():
            got.append(Path(f"/proc/self/task/{threading.get_native_id()}/comm").read_text().strip())
        th = threading.Thread(target=watch_power)
        th.start()
        th.join()
        self.assertEqual(got, ["watch_power"])

    @unittest.skipIf(pygame is None, "pygame is not installed")
    def test_a_character_no_font_has_is_left_out(self):
        app = make_app(load_screen())
        cv = app.cv
        missing = "\U0001F539"
        with mock.patch.object(cv.fonts, "route", side_effect=lambda ch: (None,) if ch == missing else object()):
            self.assertEqual(cv.drawable(missing + " Part 1 of 22"), "Part 1 of 22")


STUB_PUB = r'''#!/bin/bash
case " $* " in
  *" -l "*) echo START >> "$T/pub.log"
            n=0; while IFS= read -r line; do echo "L $line" >> "$T/pub.log"; n=$((n+1))
            [ -e "$T/die" ] && [ "$n" -ge 1 ] && exit 1; done ;;
  *) echo "ONE $*" >> "$T/pub.log" ;;
esac
'''


class NotePub(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.t, ignore_errors=True)
        b = self.t / "bin"
        b.mkdir()
        (b / "mosquitto_pub").write_text(STUB_PUB)
        (b / "mosquitto_pub").chmod(0o755)
        for d in ("run", "data", "songs"):
            (self.t / d).mkdir()
        text = (ROOT / "bridge" / "piano_bridge.sh").read_text()
        (self.t / "lib.sh").write_text(text[:text.index("# Entry point")])
        self.env = dict(os.environ, T=str(self.t), PATH=f"{b}:{os.environ['PATH']}", MQTT_HOST="127.0.0.1",
                        MQTT_PORT="1", RUN_DIR=str(self.t / "run"), DATA_DIR=str(self.t / "data"),
                        SONGS_DIR=str(self.t / "songs"), STOP_KEY="36", UI_LANG="en", MIDI_DEVICE="x")

    def sh(self, code):
        script = f'source "$T/lib.sh"\ntrap - EXIT SIGTERM SIGINT\n{code}'
        subprocess.run(["setsid", "bash", "-c", script], env=self.env, capture_output=True, text=True, timeout=30)
        return (self.t / "pub.log").read_text() if (self.t / "pub.log").exists() else ""

    def test_keys_go_through_one_publisher(self):
        log = self.sh("note_pub 60; note_pub 62; note_pub 64; note_pub 65; sleep 0.3; note_pub_stop; wait")
        self.assertEqual(log.count("START"), 1)
        # the first key goes on its own while the publisher connects: a publisher that cannot connect exits and
        # would take the key with it; from then on all of them through the one publisher
        self.assertEqual(log.count("ONE"), 1)
        self.assertIn("-t piano/notes -m 60", log)
        self.assertEqual([x for x in log.splitlines() if x.startswith("L ")], ["L 62", "L 64", "L 65"])
        self.assertEqual(list((self.t / "run").glob("note-pub.*")), [])      # the fifo's name is gone

    def test_a_publisher_that_died_falls_back_to_one_per_key_and_comes_back(self):
        (self.t / "die").touch()
        log = self.sh("NOTE_PUB_RETRY=1; note_pub 59; note_pub 60; sleep 0.3; note_pub 61; rm -f \"$T/die\"; "
                      "sleep 1.1; note_pub 62; note_pub 63; sleep 0.3; note_pub_stop; wait")
        self.assertIn("L 60", log)                                          # then it died
        self.assertIn("-t piano/notes -m 61", log)                          # nothing lost while it was down
        self.assertEqual(log.count("START"), 2)                             # and it came back once
        self.assertIn("L 63", log)


if __name__ == "__main__":
    unittest.main()


class Additions18Nov(unittest.TestCase):
    """18.11.2026: each core's share, the backlight followed and taken through its levels, and the game as a phase."""

    def setUp(self):
        import importlib.util, tempfile
        spec = importlib.util.spec_from_file_location("soak18", str(Path(__file__).resolve().parent.parent / "device" / "soak.py"))
        self.S = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.S)
        self.tmp = Path(tempfile.mkdtemp())

    def test_backlight_followed_and_stepped_then_left_as_it_was(self):
        d = self.tmp / "10-0045"
        d.mkdir()
        (d / "max_brightness").write_text("255\n")
        (d / "brightness").write_text("200\n")
        self.assertEqual(self.S.backlight_now(str(self.tmp)), "200/200/255")
        out = self.S.backlight_steps(str(self.tmp), pause=0)
        self.assertIn("50%→127/127", out)
        self.assertIn("10%→25/25", out)
        self.assertEqual((d / "brightness").read_text().strip(), "200")
        self.assertEqual(self.S.backlight_steps(str(self.tmp / "none"), pause=0), "אין תאורה אחורית במערכת")

    def test_the_game_is_a_phase_with_its_names(self):
        for table in (self.S.PHASE_HE, self.S.PHASE_EN, self.S.PHASE_COLOR):
            self.assertIn("game", table)
        self.assertTrue(hasattr(self.S.Soak, "phase_game") if hasattr(self.S, "Soak") else
                        any(hasattr(c, "phase_game") for c in vars(self.S).values() if isinstance(c, type)))


class Phases18Dec(unittest.TestCase):
    """18.12.2026: phases of the load test that could stand still: a lesson for a song the engine had not read, the
    ear step's question on the buttons, and the game's keys at random while its song waits for the first key."""

    @classmethod
    def setUpClass(cls):
        cls.s = load("soak_mod_18dec", "device/soak.py")

    def fake(self):
        import random
        from collections import defaultdict
        o = self.s.Soak.__new__(self.s.Soak)
        o.rng = random.Random(1)
        o.counts = defaultdict(int)
        o.pressed, o.buttons, o.acts = [], [], []
        o.press = lambda n, d: o.pressed.append(n)
        o.button = lambda name, hold=False: o.buttons.append(name)
        o.act = lambda phase, what: o.acts.append(what)
        o.retained = {self.s.TOPICS + "/device/octave": "4"}
        return o

    def test_a_song_still_being_read_is_no_lesson(self):
        ov = {"songs": [{"name": "a", "total": 3}, {"name": "b", "total": 1, "reading": True},
                        {"name": "c", "total": 0, "problem": "wide"}, {"name": "d", "total": 2, "problem": "x"}]}
        self.assertEqual(self.s.lesson_choices(ov), ["a"])
        self.assertEqual(self.s.lesson_choices({}), [])

    def test_the_ear_question_is_answered_on_the_buttons(self):
        o = self.fake()
        st = {"midi": [60, 64, 62], "hear": {"q": "dir", "i": 1, "btn": {"down": "Lower", "up": "Higher", "ok": "Same"}}}
        o.api_json = lambda m, p, b=None: (200, st)
        import time as _t
        ok = [o.ear_answer(_t.monotonic() - 1000) for _ in range(20)]
        self.assertTrue(all(ok))
        self.assertGreater(o.buttons.count("up"), 15)            # the way up, right most of the time
        self.assertEqual(o.counts["lesson_answers"], 20)
        o.buttons.clear()
        for q in ({"q": "find", "btn": {"up": "Hear again"}}, None, {"q": "dir", "btn": {}}):
            o.api_json = lambda m, p, b=None, q=q: (200, {"hear": q})
            self.assertFalse(o.ear_answer(0))
        self.assertEqual(o.buttons, [])

    def test_by_how_much_is_answered_as_the_engine_counts_it(self):
        # 18.12.2026: step, skip or leap right most of the time, counted like piano_game.move_size
        sys.path.insert(0, str(ROOT / "lessons"))
        try:
            import piano_game as G
        finally:
            sys.path.remove(str(ROOT / "lessons"))
        midi = [60, 62, 64, 65, 67, 69, 71, 72, 61]
        for a, b in ((60, 62), (60, 64), (60, 67), (72, 60), (64, 62), (60, 61)):
            self.assertEqual(self.s.ear_move_size(a, b, midi), G.move_size(a, b, G.scale_pcs(midi)), (a, b))
        import time as _t
        btn = {"down": "Step", "ok": "Skip", "up": "Leap"}
        for seg, want in (([60, 64], "ok"), ([60, 62], "down"), ([72, 60], "up")):
            o = self.fake()
            st = {"midi": seg + [60, 62, 64, 65, 67, 69, 71], "hear": {"q": "size", "i": 1, "btn": btn}}
            o.api_json = lambda m, p, b=None, st=st: (200, st)
            for _ in range(20):
                self.assertTrue(o.ear_answer(_t.monotonic() - 1000))
            self.assertGreater(o.buttons.count(want), 15, seg)

    def lesson_fake(self, moves):
        """phase_lesson on a clock of its own: a lesson that waits for key 60, with no fresh message from the
        screen, so each wait of 8 s presses the key again. moves: True when that press moves the lesson on."""
        import types
        o = self.fake()
        clock = [1000.0]

        def mono():
            clock[0] += 0.25
            return clock[0]
        o.retained[self.s.TOPICS + "/game/status"] = "lesson"
        o.retained[self.s.TOPICS + "/device/expect"] = "60"
        o.expect = (60, 0.0)                              # old: no fresh message, no ordinary key press
        presses = iter(moves)

        def press(n, d):
            o.pressed.append(n)
            if next(presses, False):
                o.retained[self.s.TOPICS + "/device/expect"] = "60 " + str(len(o.pressed))
        o.press = press
        o.api_json = lambda m, p, b=None: (200, {"songs": [{"name": "a", "total": 2}]}) if p == "/api/overview" else (200, {})
        o.wait = lambda sec: True
        o.left = lambda: 100
        o.quit = __import__("threading").Event()
        o.remote_row = o.event = lambda *a, **k: None
        o.home = lambda: None
        o.keys = lambda: [60]
        fake_time = types.SimpleNamespace(monotonic=mono, sleep=lambda s: None, time=time.time)
        with mock.patch.object(self.s, "time", fake_time):
            o.phase_lesson(120)
        return o

    def test_a_lesson_stops_after_3_presses_again_in_a_row(self):
        # 18.12.2026: the count starts again when the lesson moves on; before, 3 in the whole lesson stopped it
        o = self.lesson_fake([True] * 50)
        self.assertGreater(len(o.pressed), 5)
        self.assertEqual(o.counts["lesson_stalls"], 0)
        o = self.lesson_fake([False] * 50)
        self.assertEqual(len(o.pressed), 2)              # pressed again twice, the third wait stops it
        self.assertEqual(o.counts["lesson_stalls"], 1)
        o = self.lesson_fake([False, True, False, True, False, False, False])
        self.assertEqual(o.counts["lesson_stalls"], 1)
        self.assertEqual(len(o.pressed), 6)

    def test_the_game_keys_follow_the_note_it_waits_for(self):
        import time as _t
        o = self.fake()
        o.home = lambda: None
        o.wait = lambda sec: (_t.sleep(min(sec, 0.01)), True)[1]
        o.left = lambda: 100
        o.quit = __import__("threading").Event()
        o.retained[self.s.TOPICS + "/device/expect"] = "48 50 52"
        o.expect = (48, _t.monotonic() + 100)          # stays fresh through the phase
        o.phase_game(1.5)
        self.assertGreaterEqual(len(o.pressed), 2)
        right = [n for n in o.pressed if n == 60]       # 48 at its own height, on key 1 (C4 keys)
        self.assertGreaterEqual(len(right), len(o.pressed) - 1)

    def test_a_white_key_song_is_played_through_the_keys_map(self):
        import time as _t
        o = self.fake()
        o.home = lambda: None
        o.wait = lambda sec: (_t.sleep(min(sec, 0.01)), True)[1]
        o.left = lambda: 100
        o.quit = __import__("threading").Event()
        # Hatikva from A on key 1: key 0 sounds 57 (A3), key 2 sounds 59 ...
        o.retained[self.s.TOPICS + "/game/keymap"] = "57 58 59 60 61 62 63 64 65 66 67 68 69"
        o.retained[self.s.TOPICS + "/device/expect"] = "59"
        o.expect = (59, _t.monotonic() + 100)
        o.phase_game(1.2)
        self.assertGreaterEqual(o.pressed.count(62), len(o.pressed) - 1)   # key 2 (D4 on the C4 keys)

    def test_a_folded_note_of_a_white_key_song_is_its_key_already(self):
        import time as _t
        o = self.fake()
        o.home = lambda: None
        o.wait = lambda sec: (_t.sleep(min(sec, 0.01)), True)[1]
        o.left = lambda: 100
        o.quit = __import__("threading").Event()
        o.retained[self.s.TOPICS + "/game/keymap"] = "57 58 59 60 61 62 63 64 65 66 67 68 69"
        o.retained[self.s.TOPICS + "/device/expect"] = "65:-1"
        o.expect = (65, _t.monotonic() + 100)
        o.phase_game(1.2)
        self.assertGreaterEqual(o.pressed.count(65), len(o.pressed) - 1)


class GpuWhy(unittest.TestCase):
    """18.12.2026: the report said only "the reason is in the log"; the reason itself, said once when the screen
    starts (mostly before the test), now goes into the report."""

    def test_the_last_reason_is_kept_for_the_report(self):
        soak = load("soak_gpu_why", "device/soak.py")
        with tempfile.TemporaryDirectory() as d:
            fake = type("S", (), {"out": Path(d), "GPU_WHY": soak.Monitor.GPU_WHY})()
            soak.Monitor.gpu_why_line(fake, "Frames: 30 a second\n"
                                         "Screen: not through the GPU (ImportError: x): the usual flip\n"
                                         "Screen: the GPU's way failed (RuntimeError: no window surface): the usual "
                                         "flip from now on\n")
            self.assertEqual((Path(d) / "gpu_why.txt").read_text(), "RuntimeError: no window surface")


class CutOffTest(unittest.TestCase):
    """24.12.2026: a load test stopped in the middle stayed half there: start refused (or did nothing), the card kept
    "running", and stop said "no test". Now start and stop clear what a cut-off test left, when nothing of it runs."""

    def setUp(self):
        self.s = load("soak_cut", "device/soak.py")
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        s = self.s
        for name, val in (("OUT_ROOT", self.dir), ("ACTIVE", self.dir / "active.json"),
                          ("BOOT_FLAG", self.dir / "start-after-boot.json"),
                          ("BOOT_UNIT", self.dir / "armonico-soak-boot.service"),
                          ("RECOVER_UNIT", self.dir / "armonico-soak-recover.service")):
            p = mock.patch.object(s, name, val)
            p.start()
            self.addCleanup(p.stop)
        self.busy = set()
        for name, fn in (("unit_busy", lambda n: n in self.busy), ("out_root", lambda: self.dir),
                         ("run", lambda cmd, timeout=10: (0, "", "")), ("log", lambda m: None)):
            p = mock.patch.object(s, name, fn)
            p.start()
            self.addCleanup(p.stop)
        self.recovered = []

        def fake_recover():
            self.recovered.append(1)
            s.ACTIVE.unlink()
            s.write_status(state="done", result={"level": 2, "he": "נקטעה באמצע", "en": "Cut off in the middle"})
        p = mock.patch.object(s, "recover", fake_recover)
        p.start()
        self.addCleanup(p.stop)

    def state(self):
        return json.loads((self.dir / "status.json").read_text()).get("state")

    def cut_off(self):
        self.s.ACTIVE.write_text(json.dumps({"out": str(self.dir / "soak-x"), "t0": time.time() - 600}))
        self.s.write_status(state="running", t0=time.time() - 600, total=8 * 3600)

    def test_nothing_running_the_marks_are_cleared_and_the_device_put_back(self):
        self.cut_off()
        self.assertTrue(self.s.clear_leftovers())
        self.assertEqual(self.recovered, [1])
        self.assertFalse(self.s.ACTIVE.exists())
        self.assertEqual(self.state(), "done")                       # the card shows the cut-off result, not "running"

    def test_a_status_left_on_running_with_no_marker_goes_back_to_idle(self):
        self.s.write_status(state="booting", t0=0, total=3600)
        self.assertTrue(self.s.clear_leftovers())
        self.assertEqual(self.state(), "idle")

    def test_while_the_test_or_a_recovery_runs_nothing_is_touched(self):
        for unit in (self.s.UNIT, self.s.RECOVER_UNIT.name, self.s.BOOT_UNIT.name):
            self.cut_off()
            self.busy = {unit}
            self.assertFalse(self.s.clear_leftovers())
            self.assertTrue(self.s.ACTIVE.exists())
            self.assertEqual(self.state(), "running")
        self.assertEqual(self.recovered, [])

    def test_from_inside_its_own_unit_it_cleans_and_leaves_its_own_state(self):
        self.cut_off()
        self.busy = {self.s.UNIT}
        self.assertTrue(self.s.clear_leftovers(inside=self.s.UNIT))
        self.assertEqual(self.recovered, [1])

    def test_a_failed_recovery_still_clears_the_marker(self):
        self.cut_off()

        def broken():
            raise RuntimeError("the broker is gone")
        with mock.patch.object(self.s, "recover", broken), \
                mock.patch.object(self.s.Soak, "disarm_recovery", staticmethod(lambda: self.s.ACTIVE.unlink())):
            self.assertTrue(self.s.clear_leftovers())
        self.assertFalse(self.s.ACTIVE.exists())
        self.assertEqual(self.state(), "done")

    def test_an_old_start_after_boot_flag_is_removed(self):
        self.s.BOOT_FLAG.write_text(json.dumps({"minutes": 60, "at": time.time() - 2 * 3600}))
        self.s.write_status(state="waiting")
        self.assertTrue(self.s.clear_leftovers())
        self.assertFalse(self.s.BOOT_FLAG.exists())
        self.assertEqual(self.state(), "idle")

    def test_a_fresh_flag_waiting_for_the_reboot_stays(self):
        self.s.BOOT_FLAG.write_text(json.dumps({"minutes": 60, "at": time.time()}))
        self.s.write_status(state="waiting")
        self.assertTrue(self.s.clear_leftovers())
        self.assertTrue(self.s.BOOT_FLAG.exists())
        self.assertEqual(self.state(), "waiting")

    def test_stop_with_nothing_running_cleans_a_cut_off_test(self):
        self.cut_off()
        with mock.patch.object(self.s, "status", lambda: None), mock.patch("builtins.print") as out:
            self.s.stop_cmd()
        self.assertEqual(self.recovered, [1])
        self.assertIn("נוקתה בדיקה שנקטעה", " ".join(str(c) for c in out.call_args_list))

    def test_stop_also_stops_a_boot_unit_that_already_runs(self):
        calls = []
        self.busy = {self.s.BOOT_UNIT.name}

        def run(cmd, timeout=10):
            calls.append(cmd)
            if cmd[:2] == ["systemctl", "stop"]:
                self.busy.discard(cmd[2])
            return 0, "", ""
        with mock.patch.object(self.s, "run", run), mock.patch.object(self.s, "status", lambda: None), \
                mock.patch("builtins.print"):
            self.s.stop_cmd()
        self.assertIn(["systemctl", "stop", self.s.BOOT_UNIT.name], calls)

    def test_start_after_a_cut_off_test_cleans_and_starts(self):
        self.cut_off()
        a = mock.Mock(duration="15m", no_reboot=True, reboot_later=False)
        launched = []
        with mock.patch.object(self.s, "ETC", self.dir), \
                mock.patch.object(self.s.Path, "is_dir", lambda p: True), \
                mock.patch.object(self.s, "sh", lambda cmd, timeout=8: "active"), \
                mock.patch.object(self.s, "launch", lambda m, r, *x, **k: launched.append(m)), \
                mock.patch("builtins.print"):
            self.s.start(a, [])
        self.assertEqual(self.recovered, [1])
        self.assertEqual(launched, [15.0])
