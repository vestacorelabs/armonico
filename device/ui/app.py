"""app.py - the whole Armonico Pi screen, drawn on one Canvas at the display's own resolution.

screen.py keeps what it always did: the lesson engine over HTTP, the rest video, MQTT and the
lesson requests. This App takes the drawing and the input: touches, a mouse, a USB keyboard and
the 4 buttons (over MQTT from armonico_pi.py). Every view is a method view_<name>
in one of the views_*.py mixins; each draws itself and declares its bar, the 4 buttons under the
screen, so a touch on the bar and a press of the real button do the same thing.

Background threads keep slow things off the drawing: the sky (once a minute), the address
(every 10 s), the full diagnosis (every 5 minutes, for the note on the rest screen) and the
update check (diag caches it 6 hours).
"""
import json
import math
import os
import re
import sys
import threading
import time
from datetime import timedelta
from collections import deque
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEVICE_DIR = HERE.parent
APP_DIR = DEVICE_DIR.parent
if str(DEVICE_DIR) not in sys.path:                # diag.py and backup.py sit next to screen.py
    sys.path.insert(0, str(DEVICE_DIR))

from . import canvas as canvas_mod                 # noqa: E402
from .canvas import Canvas, Fonts                  # noqa: E402
from .topics import TOPICS   # noqa: E402
from .texts import tr as _tr, SCREEN_SAYS, T, ROOT_ERRORS   # noqa: E402
from . import screensize                          # noqa: E402
from .widgets import Widgets, NOTE_NAMES          # noqa: E402
from .views_main import MainViews                  # noqa: E402
from .views_settings import KB_HEBREW, KB_SHIFT, SettingsViews          # noqa: E402
from .views_setup import SetupViews                # noqa: E402
from .views_more import MoreViews                  # noqa: E402
from .views_extra import ExtraViews                # noqa: E402
from .tour import TourViews                        # noqa: E402
from .talk import TalkViews                        # noqa: E402
from .views_wifi import WifiViews                  # noqa: E402
from .views_bt import BtViews                      # noqa: E402
from .views_check import CheckViews                # noqa: E402
from .views_whatsnew import WhatsNewViews          # noqa: E402
from .views_songnet import SongNetViews            # noqa: E402
from .views_power import PowerViews                # noqa: E402
from .views_game import GameViews                  # noqa: E402
from .views_lock import LockViews                  # noqa: E402
from .views_clock import ClockViews                # noqa: E402
from . import sky as sky_mod                       # noqa: E402
from .anime import Anime, alpha_back               # noqa: E402
from .characters import Character                  # noqa: E402
from .sleep import SleepScreen                     # noqa: E402
from .light import DAY_LEVELS, NIGHT_AUTO, NIGHT_STRENGTH, NIGHT_WHEN, night_volume  # noqa: E402

try:
    import diag                                    # device/diag.py
except Exception:                                  # pragma: no cover - the screen still runs without it
    diag = None

canvas_mod.SYMBOLS.update("⇧⌫▸›✔")                 # Heebo has no glyphs for these; DejaVu does

FPS = 30                # the rest video's own rate too (1512 frames in 50.4 s)
VIDEO_FPS = 60          # how often the loop looks for a new video frame (see run)
# The screen waits for its refresh (60 Hz), so a frame stays up 2 refreshes (30 a second) or 3 (20 a second). A
# screen that cannot draw in time for 2 alternates 33 and 50 ms, which the eye sees as a stutter; drawn at a steady
# 3 it is smooth. So when the drawing takes longer than PACE_SLOW (the median of the last frames), the loop goes
# to PACE_FPS until it is quicker than PACE_FAST again. On a Pi 4 the drawing is 8 to 18 ms: always 30
PACE_FPS = 20
BALCONY_FPS = 12       # the anime rest screen with her on the balcony and nothing else moving: her drawings change on
                       # twos (12 a second), so more frames drew the same picture again; on a Pi 3 it was slow (20.11.2026)
PACE_SLOW = 0.028       # seconds of drawing, the median of the last PACE_N frames
PACE_FAST = 0.022
PACE_N = 15
SLEEP_FPS = 15          # the sleep screen is drawn 15 times a second (see run): the breath, the z's and the stars move smoothly ...
SLEEP_POLL = 30         # ... and the input looked at 30 times a second (every second look draws), so a touch wakes it at once
IDLE_FPS = 8            # a still list/settings page nobody touches is drawn only this often (None: always FPS) ...
IDLE_AFTER = 1.0        # ... after this many quiet seconds (no input, event, change of what is drawn)
IDLE_POLL = 60          # ... while the input and the engine are looked at this often, so a touch is answered at once
MEASURE_FPS = 4         # the full check's screen while it measures: drawn at 30 a second it was itself most of what it measured
IDLE_VIEWS = frozenset(("settings", "about", "whatsnew", "songs", "bk", "imp", "net", "wifi", "bt"))
if os.environ.get("ARMONICO_IDLE_FPS") is not None:     # for tests and trials: a number, or 0/off/none for no drop
    _v = os.environ["ARMONICO_IDLE_FPS"].strip().lower()
    IDLE_FPS = int(_v) if _v.isdigit() and int(_v) > 0 else None
REST_BACK = 8         # seconds after the last key, touch or button: the rest screen's video and music come back
BAR_SHOW = 5          # seconds the buttons stay up over the video or the picture after a touch
DEFAULT_CITY = {"name": "Tel Aviv", "country": "Israel", "admin": "", "lat": 32.0809, "lon": 34.7806,
                "tz": "Asia/Jerusalem"}
THEMES = ("classic", "classicLight", "auto", "sky", "anime")
CHARS = ("house", "keys", "grand")   # a saved kind that is not one of these shows the house
RESTS = ("video", "animation", "nasa")
SLEEPS = (0, 1, 5, 15)
OUTPUTS = ("aux", "off")    # the device plays on its jack (and USB, Bluetooth); the Pi's HDMI sound is off (DSI only)
STOPS = ("ok", "up", "down", "menu", "key:0")
NEXT = {"rest": "songs", "songs": "free", "free": "game", "game": "settings", "settings": "rest", "place": "settings",
        "about": "settings", "setup": "rest", "job": "settings",
        "edit": "settings", "upd": "rest", "bk": "settings",
        "test": "settings", "imp": "songs", "wifi": "settings", "check": "settings", "bt": "settings",
        "qr": "settings"}
LIST_VIEWS = ("settings", "setup", "bk", "about", "place", "edit", "job", "upd", "imp", "wifi",
              "check", "whatsnew", "bt", "qr", "songnet", "clock")
DIAG_EVERY = 300


def _load_addons():
    """The add-ons' screens (lessons/piano_addons.py, 18.12.2026): device_ui.py of each folder in private/, loaded
    inside this package. It may hold VIEWS, mixin classes added after the screen's own (their views, view_<name>,
    and the hooks addon_init(), addon_page_open(page), addon_rows(page) -> rows of that settings page, and
    addon_about_name, the touch on the name in About); NEXT, the view after each of its views; TEXTS, its words
    (key -> (English, Hebrew)). With no private/ folder, or one that fails to load (logged), there is none of it."""
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("piano_addons", APP_DIR / "lessons" / "piano_addons.py")
        addons = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(addons)
        mods = addons.load("device_ui", package=__package__, log=log)
        views = tuple(v for v in addons.joined(mods, "VIEWS") if isinstance(v, type))
        for k, v in addons.merged(mods, "NEXT").items():
            NEXT.setdefault(k, v)
        for k, v in addons.merged(mods, "TEXTS").items():
            T.setdefault(k, v)
        return views
    except Exception as e:                         # the screen runs on without them
        log(f"Add-ons not loaded: {type(e).__name__}: {e}")
        return ()
DOWN_STALE = 5.0      # seconds: a button held longer than this with no release is taken as released


def log(msg):
    print(msg, flush=True)


STALE_DRAG = 0.8     # seconds: a drag whose finger has not moved this long no longer blocks a new finger

class App(Widgets, MainViews, SettingsViews, SetupViews, MoreViews, ExtraViews, TourViews, TalkViews, WifiViews, BtViews, CheckViews, WhatsNewViews, SongNetViews, PowerViews, GameViews, LockViews, ClockViews):
    def __init__(self, screen, pg, save_settings, font_dir, background=True):
        self.screen, self.pg, self.save_settings = screen, pg, save_settings
        self.cv = Canvas(pg, pg.display.get_surface(), Fonts(pg, font_dir))
        self.screen_inch = screensize.detect(*pg.display.get_surface().get_size())   # 3.5, 4.3, 5.0, 7.0 or 10.0
        self.t0 = time.monotonic()
        self.st = screen.settings                  # the same dict screen.py reads
        self.locked = bool(self.st.get("locked"))  # the screen lock stays on across a restart (views_lock.py)
        self.lock_pad = self.lock_hold = None
        screen.mixer_lock = threading.Lock()       # the test tone and the player opened again (follow_jobs)
        self.hits, self.bar_items = [], []
        self.P = sky_mod.palette("classic", True, None)
        self.confirm = None
        self.view = "rest"
        self.down = {}                             # buttons held now: name -> when
        self.last_input = time.monotonic()
        self.last_tap = (0.0, None)
        self.swipe = None
        self.mouse_at = 0.0
        self.off_until = 0.0                       # the screen dark: restart or shutdown asked
        self.boot_at = -9.0
        self.oct_at = -9.0
        self.owl_night = ""
        self.free_notes = []
        self.free_lit = (None, 0.0)
        self.seen_flash = {}
        self.ver_taps = []
        self.vcl_taps = []
        self.rec_shown = False                     # the screen recording's card, shown until the next restart (rec_card_on)
        self.soak_taps = []
        self.soak_shown = False                    # the load test's card, shown until the next restart (soak_card_on)
        self._key_came = []
        from .sampler import Sampler
        self.sampler = Sampler(lambda: getattr(self, "_scene", None) or self.view)   # on only in a load test
        from .live import LiveView
        self.live = LiveView(pg)                   # the screen live in a phone's browser, off unless turned on (live.py)
        self.ip = ""
        self.mdns = (diag.mdns_name() if diag else "") or "armonico-pi.local"
        self.checks = []
        self.update = None                         # (version, notes) when a newer release is out
        self.time_adj = 0.0                        # the clock moved by hand in the setup, before it is applied
        self.night_on_now = False
        self.night_cap_now = None
        from . import system
        from .light import Light
        self.light, self.dim, self.shift = Light(system.request), 0.0, (0, 0)
        self.background_on = background            # tests run with no threads and no network (sleep.py's weather)
        self.char = Character()
        self.sky = sky_mod.Sky(HERE / "data")
        self.cities = sky_mod.CityFinder(HERE / "data")
        self.apod = sky_mod.Apod(Path(os.environ.get("DATA_DIR", "/var/lib/armonico")) / "device")
        from .recorder import Recorder
        self.srec = Recorder(Path(os.environ.get("DATA_DIR", "/var/lib/armonico")) / "device" / "recordings")
        # a screen program that ended during a recording left the longer sound blocks behind (audio.rec_quantum)
        from . import audio
        threading.Thread(target=audio.rec_quantum, args=(False,), daemon=True).start()
        self.sky_st = None
        self.card_cache = (0.0, None)
        self.init_settings_state()
        self.init_setup_state()
        self.init_extra_state()
        self.init_more_state()
        self.init_tour_state()
        self.init_talk_state()
        self.init_game_state()
        self.addon_call("addon_init")
        self.init_check_state()
        self.init_power_state()
        self.init_whatsnew_state()
        self.init_clock_state()
        if background:
            self.chk_offer_load()                  # the full check offered once after an update (views_check.py)
            self.wn_load()                         # What's new once after an update, before that offer (views_whatsnew.py)
        screen.say = self.say                      # its messages come out in the screen's language
        self.size_media()
        self.renew_sound_conf()
        if diag:
            try:
                self.ip = diag.ipv4()
            except Exception:
                self.ip = ""
        self.sky_st = self.compute_sky()
        if background:
            for fn in (self.loop_sky, self.loop_net, self.loop_diag, self.loop_bt_quantum):
                threading.Thread(target=fn, daemon=True).start()
        self.first_view()

    # ------------------------------------------------------------------ basics
    @property
    def lang(self):
        return "he" if self.st.get("lang") == "he" else "en"

    def tr(self, key, **kw):
        return _tr(self.lang, key, **kw)

    def L(self, en, he):
        return he if self.lang == "he" else en

    def t(self):
        return time.monotonic() - self.t0

    def save(self, **kw):
        self.st.update(kw)
        self.save_settings(**kw)
        if "lang" in kw:
            # the lesson engine writes the lesson's own lines (part N of M, from memory...):
            # it speaks the device's language too, so a Hebrew screen has no English in it
            try:
                self.screen.engine.post("/settings", {"lang": kw["lang"]})
            except Exception:
                pass

    def setting(self, key, choices, default):
        v = self.st.get(key, default)
        return v if v in choices else default

    @property
    def theme(self):
        return self.setting("theme", THEMES, "classic")

    @property
    def anime(self):
        """The anime theme's pictures, scenes and reactions (anime.py), made on first use."""
        a = self.__dict__.get("_anime")
        if a is None:
            a = self._anime = Anime(self)
        return a

    def anime_preroll(self, song):
        """Screen.start_lesson asks first: with the anime theme, the episode's opening plays before the lesson."""
        return self.theme == "anime" and self.anime.preroll(song)

    @property
    def kind(self):
        # the anime theme's rest screen is always her balcony: the house stands in the game, the tour and the wizard,
        # and the choice of a figure is not offered (21.11.2026); the saved choice stays for the other themes
        if self.theme == "anime":
            return "house"
        return self.setting("character", CHARS, "house")

    @property
    def rest_content(self):
        if getattr(self, "tour_step", None) is not None and self.tour_on():
            return "animation"                      # the tour explains the rest screen as the animation shows it
        o = getattr(self.screen, "soak_rest_now", lambda: None)()
        if o:
            return o                                # the load test measures the video and the animation in turn
        v = self.st.get("rest", "animation")
        return "animation" if v == "none" else v if v in RESTS else "animation"

    @property
    def output(self):
        """The sound setting: aux, hdmi, both, off, "usb:<name>" (one USB sound device), "bt:<name>" (a
        Bluetooth one) or "mix" (the
        outputs in sound_mix together)."""
        v = self.st.get("sound_out", "aux")
        if v in OUTPUTS or (isinstance(v, str) and v.startswith(("usb:", "bt:")) and len(v) > 4):
            return v
        return "mix" if v == "mix" and len(self.output_mix) >= 2 else "aux"

    @property
    def output_mix(self):
        m = self.st.get("sound_mix")
        return [k for k in m if isinstance(k, str) and k] if isinstance(m, list) else []

    def output_keys(self):
        """The chosen outputs as a list of keys (aux, hdmi, usb:<name>); off is none. AUX is always one of them:
        it is not a choice in the settings (the speakers are on it, and a cable pulled out is how it goes quiet),
        so a USB or Bluetooth device plays beside it. A setting kept from before with a device alone gets it too."""
        out = self.output
        keys = {"both": ["aux"], "off": [], "mix": self.output_mix}.get(out, [out])
        return keys if not keys or "aux" in keys else ["aux"] + keys

    @staticmethod
    def keys_setting(keys):
        """The setting for a list of chosen outputs: (sound_out, sound_mix). AUX is always in it (output_keys)."""
        keys = list(dict.fromkeys(keys))
        if not keys:
            return "off", None
        if "aux" not in keys:
            keys = ["aux"] + keys
        if len(keys) == 1:
            return keys[0], None
        return "mix", keys

    def output_label(self):
        """The outputs that play now, by name: "USB Headset", "Speaker + USB Headset", Sound on (the jack
        alone: it always plays, so it is never named), or off."""
        if self.output == "off":
            return self.tr("off")
        names = dict(getattr(self, "snd_list", None) or [])
        keys = [k for k in self.output_keys() if k != "hdmi" or self.hdmi_here()] or ["aux"]
        known = self.st.get("snd_names") or {}

        def label(k):
            if k in ("aux", "hdmi"):
                return {"aux": "AUX", "hdmi": "HDMI"}[k]
            if k in names:
                return names[k]
            # chosen but not connected now (Bluetooth headphones switched off, a USB device unplugged): its
            # own kind and the name it had, never "USB" for a Bluetooth device
            from . import audio
            kind = "Bluetooth" if k.startswith(audio.BT) else "USB"
            return self.tr("snd.away", n=known.get(k) or kind)
        named = [label(k) for k in keys if k != "aux"]
        return " + ".join(named) if named else self.tr("snd.on")

    def hdmi_here(self):
        """HDMI sound is off on the device (DSI only): always False, so nothing about HDMI shows or plays anywhere."""
        return False

    def outputs_here(self):
        """The sound outputs offered: with no HDMI screen connected, nothing about HDMI shows anywhere."""
        return ("aux", "off")

    @property
    def city(self):
        """The kept city, checked: a place with no usable lat, lon or zone is the default one, and one
        with no name gets its zone's city as a name (city['name'] is shown on every settings, place and
        setup frame, and a city kept without one broke them all)."""
        c = self.st.get("city")
        if not isinstance(c, dict) or not isinstance(c.get("tz"), str) or not c["tz"]:
            return DEFAULT_CITY
        try:
            float(c["lat"]), float(c["lon"])
        except (KeyError, TypeError, ValueError):
            return DEFAULT_CITY
        if not isinstance(c.get("name"), str) or not c["name"].strip():
            c = dict(c, name=c["tz"].rsplit("/", 1)[-1].replace("_", " "))
        return c

    def online(self):
        return bool(self.ip)

    def now_ms(self):
        return (time.time() + self.time_adj) * 1000

    def local(self, ms=None):
        return sky_mod.local_dt(self.now_ms() if ms is None else ms, self.city.get("tz") or "UTC")

    def hm(self, ms=None):
        return self.local(ms).strftime("%H:%M")

    def say(self, msg, secs=2.5):
        """Messages from screen.py come in English; in Hebrew the known ones are put in Hebrew."""
        if self.lang == "he":
            for pat, he in SCREEN_SAYS:
                m = re.match(pat, msg)
                if m:
                    msg = he.format(*m.groups())
                    break
        self.screen.toast = (msg, time.time() + secs)

    def toast(self, msg, secs=2.2):
        self.screen.toast = (msg, time.time() + secs)

    def root_msg(self, msg):
        """A failure the root unit or a job answered (English, a few known words) in the screen's language;
        one it does not know stays as it came."""
        msg = str(msg or "")
        if msg == "no-root":
            return self.tr("noRoot")
        key = ROOT_ERRORS.get(msg)
        return self.tr(key) if key else msg

    def fail_toast(self, msg, secs=5):
        """A failure from below (a root action, PipeWire) in the screen's language only: its own words come
        in English, so in Hebrew the screen says it in Hebrew and the English detail goes to the log."""
        if msg == "no-root" or msg in ROOT_ERRORS:
            return self.toast(self.root_msg(msg), secs)
        if msg in T:
            return self.toast(self.tr(msg), secs)
        if self.lang == "he" and re.search(r"[A-Za-z]{3}", str(msg or "")):
            log(f"Failed: {msg}")
            return self.toast(self.tr("failed"), secs)
        self.toast(str(msg) if msg else self.tr("failed"), secs)

    # ------------------------------------------------------------------ background
    def compute_sky(self):
        try:
            return self.sky.compute(self.now_ms(), self.city)
        except Exception as e:
            log(f"Sky: {e}")
            return self.sky_st

    def loop_sky(self):
        while True:
            st = self.compute_sky()
            if st is not None:
                self.sky_st = st
            time.sleep(2)

    NET_POLL_OFFLINE = 2       # seconds between two looks for an address while there is none
    NET_POLL_ONLINE = 10

    def loop_net(self):
        """The address, looked up again and again. Without one it is looked for every 2 seconds, so that the weather,
        the date, the picture of the day and the update check start right after the connection came up
        and not up to 10 seconds later (10 is enough once there is an address)."""
        while True:
            time.sleep(self.NET_POLL_ONLINE if self.ip else self.NET_POLL_OFFLINE)
            if diag:
                was = self.ip
                try:
                    self.ip = diag.ipv4()
                except Exception:
                    self.ip = ""
                if self.ip and not was:
                    self.net_back()

    def net_back(self):
        """The network came (21.12.2026: "from connecting to the network to the update takes long, the time and
        everything"): the clock is set from the time servers now, and what is asked of the internet is asked at once,
        not at its next turn (the weather waited up to half an hour, the date and the picture of the day too)."""
        log("Network: came up, the time and the weather are asked now")
        from . import system

        def sync():
            ok, msg = system.request("time-sync", timeout=60)
            if not ok:
                log(f"Network: time-sync: {msg}")
        threading.Thread(target=sync, daemon=True).start()
        for w in (getattr(getattr(self, "sleep_screen", None), "weather", None),
                  getattr(self.__dict__.get("_anime") and self.anime.__dict__.get("_weather"), "_src", None)):
            if w is not None:
                w._asked = (None, 0.0)
        self.apod._checked = 0
        sky_mod._HEB_ASKED.clear()
        self.layer_dirty()

    def loop_diag(self):
        time.sleep(20)                             # after the start, when the services had time to come up
        while True:
            if diag:
                try:
                    new = diag.run_checks()
                    # the red note on the rest screen only for a problem found twice in a row, 5 minutes apart: one
                    # look that came at a busy moment showed a problem the check then never found (12.12.2026)
                    was = {c.key for c in self.checks if c.level == 2}
                    self.checks_confirmed = {c.key for c in new if c.level == 2 and c.key in was}
                    self.checks = new
                except Exception as e:
                    log(f"Diagnosis: {e}")
                if self.online():
                    try:
                        self.update = diag.update_available()
                    except Exception:
                        pass
            time.sleep(DIAG_EVERY)

    def loop_bt_quantum(self):
        """A Bluetooth output keeps its fixed sound block even after PipeWire restarts (audio.keep_bt_quantum)."""
        from . import audio
        time.sleep(15)
        while True:
            try:
                if audio.keep_bt_quantum():
                    log("Sound: the Bluetooth output's block was lost (PipeWire restarted?), set again")
            except Exception as e:
                log(f"Sound: {e}")
            time.sleep(5)

    # ------------------------------------------------------------------ views
    def first_view(self):
        """The setup on the first start after the install."""
        self.view = "rest"
        if self.st.get("setup_step") or not self.st.get("setup_done"):
            self.open_setup(self.st.get("setup_step") or "lang", start=True)
        if self.view == "rest":
            self.pl_start()                          # after a power loss: the recovery screen first (views_power.py)

    def next_view(self):
        nxt = NEXT.get(self.view, "rest")
        return nxt if hasattr(self, "view_" + nxt) else NEXT.get(nxt, "rest")

    TRIM_EVERY = 300.0     # seconds: the heap handed back to the system at most this often, on the way to the rest screen

    def trim_on_rest(self):
        """21.12.2026, the 8-hour load test: the screen's memory rose in steps (lessons, the game, the lists) and came
        down only after a video (screen.trim_heap), about 15 MB an hour in all. The kept pictures stay within their
        limits; what grew was glibc's heap, freed but not given back. Going to the rest screen gives it back, as a
        video's end does: a few ms, at most once every TRIM_EVERY seconds."""
        now = time.monotonic()
        if now - getattr(self, "_trimmed_at", -1e9) < self.TRIM_EVERY:
            return
        self._trimmed_at = now
        try:
            import ctypes
            ctypes.CDLL("libc.so.6").malloc_trim(0)
        except (OSError, AttributeError):
            pass

    def go(self, view):
        self.layer_dirty(backdrop=False)
        if view == "rest" and self.view != "rest":
            self.trim_on_rest()
        if self.view == "check" and view != "check":
            self.chk_leave()                         # test mode, brightness: back as they were (views_check.py)
        if self.view == "songs" and view != "songs":
            self.songs_leave()                       # a song heard from the list stops with the list (views_main.py)
        elif view != self.view and getattr(self.screen, "song", False) and not getattr(self.screen, "alarm", False) \
                and time.monotonic() - getattr(self, "last_input", 0) < 2:
            # no song goes on behind another screen the player opened, wherever it was started from (the alarm is
            # never stopped here). A change the screen made by itself stops nothing: a lesson that closed after 2
            # minutes with no key stopped a song Home Assistant had started 4 seconds before (load test)
            self.screen.pub(TOPICS + "/stop", "Armonico Pi: another screen")
        if view != "free" and hasattr(self, "rec"):
            self.rec_leave()                         # the recording and its playback belong to free play
        if self.view == "songnet" and view != "songnet" and "sn" in self.__dict__:
            self.sn_stop_preview()                   # a song heard from the search stops when the search is left
        if view == "settings" and self.view not in ("settings",):
            self.sel = max(0, self.sel)
        self.view = view
        self.sync_screen()

    def screen_view(self):
        """What screen.py should think is in view: the rest video plays only on the rest screen."""
        if self.view == "rest":
            ok = self.rest_content == "video" and self.output != "off" and not self.asleep()
            return "rest" if ok else "free"
        if self.view in ("test", "songs", "free"):
            return self.view
        return "settings" if self.view in LIST_VIEWS else "free"

    def sync_screen(self):
        want = self.screen_view()
        if getattr(self.screen, "view", None) != want:
            self.screen.view = want

    def asleep(self):
        if getattr(self, "slept", False) and not self.confirm:
            return True                              # the power menu's Screen off, until the next input (woke)
        if getattr(self.screen, "soak_rest_now", lambda: None)() in ("video", "animation"):
            # the load test's rest phases measure the rest screen, the video or the animation, as with sleep off.
            # Only the animation's phase used to sleep after the setting's minutes, and then measured the sleep
            # screen under the rest screen's name. Never saved: the setting is as it was after the test
            return False
        mins = self.st.get("sleep", 5)
        mins = mins if mins in SLEEPS else 5
        return (mins > 0 and self.view == "rest" and not self.screen.lesson_on() and not self.confirm
                and time.monotonic() - self.last_input > mins * 60)

    def bar_hidden(self):
        """The buttons under the screen are hidden by the setting (Settings › Look and screen), and no touch has
        brought them up in the last BAR_SHOW seconds. Never in the tour, and only on BAR_HIDE_VIEWS. A question keeps them hidden too (21.12.2026,
        "hidden buttons are hidden"): its answers are drawn in its own box (draw_confirm)."""
        return bool(self.st.get("bar_hide")) and time.time() >= getattr(self, "bar_until", 0) \
            and not self.tour_on() and self.view in self.BAR_HIDE_VIEWS

    # 22.12.2026 ("the buttons are hidden but the screen says higher and lower: with the buttons hidden there are many
    # places with no way to press, or even to know what to press"): the setting hides the buttons only where the
    # screen itself is played on and a touch brings them up: the rest screen, free play, the game and the lesson.
    # Every other screen (the songs, the settings and their lists, typing, Wi-Fi, Bluetooth, the checks, About) shows
    # them, since there they are the way to act. A question's answers in a lesson show too (views_main.hear_bar)
    BAR_HIDE_VIEWS = frozenset({"rest", "free", "game", "lesson", "countdown", "summary"})

    def press_bar(self, fn):
        fn()

    def ask(self, text, yes, no=None, labels=None):
        """A question with Yes and Cancel. no: called on Cancel (the full check's power button step). labels: the
        words on ☰ and ✓ in place of Cancel and Yes (the screen lock's card: Code and Lock, 20.12.2026)."""
        self.confirm = {"text": text, "yes": yes, "no": no, "labels": labels}     # no timer: it stays until it is answered

    def answer(self, yes):
        c, self.confirm = self.confirm, None
        self.layer_dirty()
        if c and yes:
            c["yes"]()
        elif c and c.get("no"):
            c["no"]()
        # Cancel: the card simply goes (21.12.2026: a "Cancelled" note stood where the card was, its words without
        # the buttons, and read as the card left behind)

    # ------------------------------------------------------------------ input
    def woke(self):
        """Any input: the first one only wakes a sleeping screen."""
        was = self.asleep()
        self.slept = False
        self.last_input = time.monotonic()
        self.bump()
        return was

    def pointer_down(self, px, py):
        now = time.monotonic()
        src = "mouse" if getattr(self, "pointer_id", "mouse") == "mouse" else "finger"
        t0, pos, was = (self.last_tap + ("",))[:3]
        if pos and src != was and now - t0 < 0.3 and abs(px - pos[0]) <= 18 and abs(py - pos[1]) <= 18:
            return                                 # the same touch, reported twice (as a finger and as a mouse)
        # Only a finger and a mouse event of one touch are the same press. Two presses from the same
        # source are two presses: the second click on a key within 0.3 s used to be dropped, so quick
        # repeats on a key waited about half a second between notes.
        self.last_tap = (now, (px, py), src)
        # the stars as they are on the screen now, for rest_touch: the layer they are kept with is let go right here, so
        # a star touched was never found and never rang (25.12.2026)
        L = (self.__dict__.get("_layers") or {}).get(self.cv.surf.get_size())
        self.stars_shown = list(L.get("stars") or ()) if L and self.view == "rest" else []
        self.layer_dirty(backdrop=False)
        self.screen.key_hold = False
        if self.woke() or time.time() < self.off_until:
            return
        if "_anime" in self.__dict__ and self.anime.scene_on():
            self.anime.skip()                      # an episode's opening or ending: a touch skips it
            return
        x, y = self.cv.to_plan(px, py)
        self.swipe = (x, y)
        self.swipe_at = time.monotonic()
        if self.view == "rest" or self.st.get("bar_hide"):
            self.bar_until = time.time() + BAR_SHOW   # over the video or the picture, or hidden by the setting, a touch brings the buttons up
        if time.time() < self.screen.summary_until:
            self.screen.summary_until = 0
            return
        if self.view == "check" and not self.screen.lesson_on() and self.chk_touch(x, y):
            return                                 # the full check's touch step, as the hardware test's rings
        if self.view == "test" and not self.screen.lesson_on():
            # the touch test: a ring in each corner of the screen, found before any button under it
            for i, (cx, cy) in enumerate(self.touch_targets()):
                if (x - cx) ** 2 + (y - cy) ** 2 <= 34 ** 2:
                    self.screen.test.setdefault("corners", set()).add(i)
                    return
        if not self.confirm and self.tour_on():
            self.tour_tap(x, y)                    # the tour takes every touch: nothing under it is pressed
            return
        if not self.confirm and self.tip_tap(x, y):
            return
        who = getattr(self, "pointer_id", "mouse")
        cur = getattr(self, "drag", None)
        if cur and (time.monotonic() - cur["at"] > 5 or cur.get("view") != self.view
                    or (cur["who"] != who and time.monotonic() - cur.get("moved_at", cur["at"]) > STALE_DRAG)):
            # its finger never reported lifting (a lost FINGERUP), the screen changed under it, or it has not moved
            # for a while: forgotten. Before, every new touch was a "second finger" and pressed nothing for up to
            # 5 s, which read as the touch screen not taking presses (each touch has a finger id of its own)
            cur = self.drag = None
        if cur and cur["who"] != who:
            cur["dead"] = True                       # a second finger during a drag: nothing is pressed, by either
            return
        z = getattr(self, "zone", None)
        if z and not self.confirm and z[0] <= x <= z[0] + z[2] and z[1] <= y <= z[1] + z[3]:
            # in a scrolling area the press waits for the finger to lift: a drag scrolls, a short touch presses
            self.drag = {"who": who, "x": x, "y": y, "hit": self.hit_at(x, y), "z": z, "far": 0.0, "dead": False, "at": time.monotonic(),
                         "view": self.view}
            return
        for hx, hy, hw, hh, fn in reversed(self.hits):
            if hx <= x <= hx + hw and hy <= y <= hy + hh:
                fn()
                break
        if self.view == "rest" and not self.confirm:      # About shows the logos now, not the figure
            self.rest_touch(x, y, px, py)            # the figure talks, laughs or spins; a star rings (talk.py)

    def hit_at(self, x, y):
        """The touch area under a plan point as (rectangle, action), or None. The areas are rebuilt every frame, so
        a press is identified by its rectangle, never by the action object."""
        return next((((hx, hy, hw, hh), fn) for hx, hy, hw, hh, fn in reversed(self.hits)
                     if hx <= x <= hx + hw and hy <= y <= hy + hh), None)

    def drag_track(self, px, py):
        """A finger or the mouse moving with the button down: how far a press in a scrolling area has traveled,
        so one that moved and came back is still a scroll, never a press."""
        d = getattr(self, "drag", None)
        if d and d["who"] == getattr(self, "pointer_id", "mouse"):
            x, y = self.cv.to_plan(px, py)
            d["far"] = max(d["far"], abs(x - d["x"]), abs(y - d["y"]))
            d["dy"] = y - d["y"]
            d["moved_at"] = time.monotonic()
            d.setdefault("track", []).append((d["moved_at"], y))       # for the fling when it lifts (fling_start)
            d["track"] = d["track"][-8:]
            if d["dead"] or self.sideways(x - d["x"], y - d["y"]):
                return                               # a second finger, or a sideways swipe: no scroll
            # the list follows the finger while it moves, a row each time the finger passes one, instead of
            # one jump of many rows when it lifts
            want = int(-(y - d["y"]) / d["z"][4]) if abs(y - d["y"]) >= 8 else 0
            if want != d.get("moved", 0):
                d["z"][5](want - d.get("moved", 0))
                d["moved"] = want
                self.bump()

    # A sideways swipe turns About's pages. It took 50 plan units straight across, and a finger that drifted up or
    # down as much as across was a scroll: a light swipe in the middle of the page did nothing, it had to be pressed
    # and dragged. Now 30, or 20 in a quick flick, and on About a swipe may lean (across at least 3/4 of up or down).
    SWIPE_MIN, FLICK_MIN, FLICK_TIME, SWIPE_START = 30, 20, 0.35, 10

    def sideways(self, dx, dy):
        """A move that is a sideways swipe, not a scroll: on About (its pages turn sideways) a leaning one counts;
        elsewhere only one more across than up or down, so a list's scroll that drifts stays a scroll."""
        if self.view == "about":
            return abs(dx) > max(self.SWIPE_START, 0.75 * abs(dy))
        return abs(dx) > max(14, abs(dy))

    def touch_targets(self):
        """The touch test's 4 rings, in the screen's real corners (the plan may not reach them on a wide screen)."""
        cv, m = self.cv, 30
        return [(cv.vx + m, cv.vy + m), (cv.vx + cv.vw - m, cv.vy + m),
                (cv.vx + m, cv.vy + cv.vh - m), (cv.vx + cv.vw - m, cv.vy + cv.vh - m)]

    BACK_LABELS = ("back", "cancel", "w.prev", "exit", "later")

    def mouse_back(self):
        """The right mouse button: the screen's own back (Back, Cancel, Previous...), or nothing."""
        if self.woke() or time.time() < self.off_until:
            return
        if self.confirm:
            self.answer(False)
            return
        if self.tour_on():
            self.tour_end()                        # the right button is Back: on the tour, Skip
            return
        labels = {self.tr(k) for k in self.BACK_LABELS}
        for _, label, fn in self.bar_items:
            if fn and label in labels:
                self.press_bar(fn)
                return

    WHEEL_GAP = 0.09      # seconds: at most one step of the list for each notch, however many events it sends
    WHEEL_IDLE = 0.35     # a pause this long starts the count of a notch again

    def mouse_wheel(self, d):
        """The wheel moves like ▼ and ▲ where they move through a list or pages (settings, songs,
        About). On the rest screen and in free play ▼▲ change the octave, so the wheel does nothing there.
        d: the turn as SDL gives it, positive down; a fraction of a notch on a fine wheel or a touchpad.
        One step for each whole notch, and at most one every WHEEL_GAP: a wheel that sends a notch as several
        events (a fine wheel, a touchpad, the screen's driver reading it twice) moved the list two or three
        rows at once, jumping."""
        now = time.monotonic()
        acc = getattr(self, "_wheel_acc", 0.0)
        if now - getattr(self, "_wheel_at", 0.0) > self.WHEEL_IDLE or (acc and (acc > 0) != (d > 0)):
            acc = 0.0                               # a new turn, or the other way: counted from 0
        self._wheel_at = now
        acc += d
        if abs(acc) < 1 - 1e-6:
            self._wheel_acc = acc
            return
        self._wheel_acc = 0.0                       # what is left of a fast turn is not kept for later
        if now - getattr(self, "_wheel_step", 0.0) < self.WHEEL_GAP:
            return
        self._wheel_step = now
        if self.woke() or self.confirm or self.screen.lesson_on() or self.view in ("rest", "free", "test"):
            return
        self.press("down" if acc > 0 else "up")

    def pointer_up(self, px, py):
        self.clock_up()                              # a finger lifted from the clock's dial (views_clock.py)
        who = getattr(self, "pointer_id", "mouse")
        getattr(self, "_sliding", set()).discard(who)
        self.release_touch_key(who)
        drag = getattr(self, "drag", None)
        if drag and drag["who"] != who:
            return                                   # another finger lifting: the drag goes on
        self.drag = None
        if drag:
            x, y = self.cv.to_plan(px, py)
            dx, dy = x - drag["x"], y - drag["y"]
            far = max(drag["far"], abs(dx), abs(dy))
            if drag["dead"]:
                self.swipe = None
                return
            if self.sideways(dx, dy) and far >= self.SWIPE_START:
                drag = None                          # a sideways swipe: the screen's own (About's pages); nothing pressed
            else:
                if far < 14:                         # a tap with a little jitter, lifted over the card it began on
                    now = self.hit_at(x, y)             # looked up again: the frames in between made new actions
                    if drag["hit"] and now and now[0] == drag["hit"][0]:
                        now[1]()
                elif abs(dy) >= 14:
                    # what the finger moved past half a row more than the rows already followed it (drag_track)
                    z, moved = drag["z"], drag.get("moved", 0)
                    rest = int(round(-dy / z[4])) - moved
                    if not moved and not rest:
                        rest = 1 if dy < 0 else -1      # a short drag still moves one row
                    if rest:
                        z[5](rest)
                    self.fling_start(drag)
                self.swipe = None                    # moved far, or back where it began: only a scroll, never a press
                return
        if self.swipe is None:
            return
        x0, _ = self.swipe
        self.swipe = None
        x, _ = self.cv.to_plan(px, py)
        dx = x - x0
        quick = time.monotonic() - getattr(self, "swipe_at", 0.0) < self.FLICK_TIME
        if self.view == "about" and abs(dx) >= (self.FLICK_MIN if quick else self.SWIPE_MIN) and not self.confirm:
            # in Hebrew the next page comes from the left, as the dots run
            nxt = dx > 0 if self.lang == "he" else dx < 0
            self.about_turn(1 if nxt else -1)

    def type_text(self, s):
        self.woke()
        if self.view == "edit" and self.edit:
            if self.edit.get("digits"):
                s = "".join(c for c in s if c.isdigit())[:max(0, self.pad_max(self.edit) - len(self.edit["val"]))]
                self.edit["val"] += s
            else:
                self.edit_insert(self.edit, s)
        elif self.view == "place":
            self.place_type(s)

    def type_key(self, key):
        pg = self.pg
        self.woke()
        if self.view == "edit" and self.edit:
            if key == pg.K_BACKSPACE:
                self.edit_back(self.edit)
            elif key in (pg.K_LEFT, pg.K_RIGHT) and not self.edit.get("digits"):
                step = -1 if key == pg.K_LEFT else 1
                self.edit_move(self.edit, -step if self.edit_rtl(self.edit) else step)
            elif key in (pg.K_RETURN, pg.K_KP_ENTER):
                self.edit_done()
            elif key == pg.K_ESCAPE:
                self.edit_cancel()
        elif self.view == "place":
            if key == pg.K_BACKSPACE:
                self.place_type(None)
            elif key in (pg.K_RETURN, pg.K_KP_ENTER):
                if self.cities.results:
                    self.place_pick(self.cities.results[0])
            elif key == pg.K_ESCAPE:
                self.query = ""
                self.cities.search("", self.lang, self.online())

    # the Israeli standard layout: what each US key types in Hebrew; the one table the on-screen keyboard draws from
    HEBREW = KB_HEBREW

    def kb_lang(self):
        """The language of the typing keyboard now: "he" or "en", the same one the on-screen keyboard shows."""
        if self.view == "edit" and self.edit:
            return "he" if self.edit.get("kb") == "he" else "en"
        if self.view == "place":
            return "he" if self.kb == "he" else "en"
        return "en"

    def kb_toggle(self):
        """Left Shift + left Alt: the keyboard changes between Hebrew and English, the physical one and the
        one on the screen together (their letters, and the EN / עב key)."""
        if self.view == "edit" and self.edit:
            self.edit["kb"] = "en" if self.edit.get("kb") == "he" else "he"
            self.caps, self.caps_lock = False, False
        elif self.view == "place":
            self.kb = "en" if self.kb == "he" else "he"
        else:
            return
        self.woke()

    SHIFTED = dict(zip("1234567890-=[];'\\,./`", '!@#$%^&*()_+{}:"|<>?~'))

    def key_fallback(self, e):
        """A USB keyboard on a screen with no desktop (straight on KMS) sends key presses but, with no
        console to translate them, no text: SDL's TEXTINPUT never comes and nothing could be typed. The
        letter is made from the key here (a US layout) and typed by flush_typed only when no TEXTINPUT came
        with it, so a system that does send text types each letter once."""
        pg = self.pg
        if self.view not in ("edit", "place"):
            return
        if e.mod & (pg.KMOD_CTRL | pg.KMOD_ALT | pg.KMOD_META):
            return
        if self.kb_lang() == "he":
            name = pg.key.name(e.key)
            ch = self.HEBREW.get(name, name if len(name) == 1 and not name.isalpha() else
                                 name[1] if len(name) == 3 and name[0] == "[" else "")
            if e.mod & pg.KMOD_SHIFT and len(name) == 1:     # ⇧ in Hebrew: the US key's capital or upper mark,
                ch = KB_SHIFT.get(name, name.upper())        # as on the on-screen keys and on a real keyboard
            if name == "space":
                ch = " "
            if ch:
                self.type_text(ch)
            return
        ch = getattr(e, "unicode", "") or ""
        if not (len(ch) == 1 and ch.isprintable()):
            name = pg.key.name(e.key)
            ch = " " if name == "space" else name[1] if len(name) == 3 and name[0] == "[" else \
                name if len(name) == 1 else ""
            if ch.isalpha():
                ch = ch.upper() if bool(e.mod & pg.KMOD_SHIFT) != bool(e.mod & pg.KMOD_CAPS) else ch
            elif ch and e.mod & pg.KMOD_SHIFT and not name.startswith("["):
                ch = self.SHIFTED.get(ch, ch)
        if ch:
            self._pending_text = getattr(self, "_pending_text", []) + [ch]

    def flush_typed(self):
        """After a batch of events: the letters made from key presses are typed when the batch had no
        TEXTINPUT of its own."""
        pending, got = getattr(self, "_pending_text", []), getattr(self, "_batch_text", False)
        self._pending_text, self._batch_text = [], False
        if pending and not got:
            for ch in pending:
                self.type_text(ch)

    def button(self, name, hold):
        """One of the 4 buttons, from MQTT: press, or hold after 0.8 s."""
        # each in session.log with the screen it came on (18.12.2026: a lesson started by itself on an idle screen,
        # and nothing said whether a button, a touch or a message from outside started it)
        log(f"Button: {name[:24]}{' held' if hold else ''} on {self.view}")    # cut: a name of any length came from the broker
        if self.lock_active():
            self.lock_button(name, hold)           # locked: only ☰ held opens it (views_lock.py)
            return
        self.screen.key_hold = False
        self.layer_dirty(backdrop=False)
        if not hold:
            self.down[name] = time.monotonic()
        if self.woke() or time.time() < self.off_until:
            return
        if "_anime" in self.__dict__ and self.anime.scene_on():
            if not hold:
                self.anime.skip()                  # an episode's opening or ending: any button skips it
            return
        if time.time() < self.screen.summary_until:
            self.screen.summary_until = 0
            return
        if self.confirm:
            if not hold:                           # the hold of the press that asked is not an answer
                if self.confirm.get("menu"):
                    # the power menu: ▼ ▲ move, ✓ picks, ☰ closes it
                    c = self.confirm
                    if name in ("down", "up"):
                        c["sel"] = (c["sel"] + (1 if name == "down" else -1)) % len(c["menu"])
                        self.layer_dirty()
                    elif name == "ok":
                        self.menu_pick(c["sel"])
                    else:
                        self.answer(False)
                    return
                # ✓ answers yes; any other button takes the question away (21.12.2026: ▼ and ▲ did nothing, and the
                # shutdown question stayed up whatever was pressed)
                self.answer(name == "ok")
            return
        if self.screen.lesson_on():
            if name == "menu" and hold:
                self.leave_lesson()
            elif not hold and isinstance(self.screen.engine.state.get("hear"), dict):
                self.press(name)                   # the ear step is answered on the buttons (views_main.hear_bar)
            return
        if self.tour_on():
            self.tour_button(name, hold)           # ✓ next, ☰ skip; nothing under the tour is pressed
            return
        self.tip = None
        if self.view == "check" and self.chk_button(name, hold):
            return                                 # the full check's buttons step counts the press
        if self.view == "test":
            self.screen.button(name, hold)
            if self.screen.view != "test":
                self.go("settings")
            return
        if hold:
            # the settings' page counts only in the settings: left on a sub-page by the setup or the update,
            # it kept ☰ held from working in Songs and Free play
            if name == "menu" and (self.view in ("songs", "free", "game") or (self.view == "settings" and self.page == "top")):
                self.go("rest")
            elif name == "ok" and self.view == "songs" and not getattr(self, "sn_entry", False) \
                    and not getattr(self, "imp_entry", False):
                self.songs_play()                  # not on Search online (views_songnet.py)
            elif name == "ok" and self.view == "free":
                self.rec_toggle()
            return
        self.press(name)

    def press(self, name):
        icon = {"menu": "☰", "down": "▼", "up": "▲", "ok": "✓"}.get(name)
        for ic, _, fn in self.bar_items:
            if ic == icon and fn:
                fn()
                return

    def button_up(self, name):
        self.down.pop(name, None)

    def follow_buttons(self):
        """A press whose release never came (QoS 0 drops one now and then) is forgotten after a while."""
        now = time.monotonic()
        for name, at in list(self.down.items()):
            if now - at > DOWN_STALE:
                self.down.pop(name, None)

    def soak_rest_from(self, d):
        """The rest screen the load test asks for now (its strip's "rest", while it runs), for 3 minutes past its
        last beat. A change stops what plays, so the rest screen starts again with the other one."""
        sc = self.screen
        want, until = None, 0
        if isinstance(d, dict) and d.get("state") in ("start", "run") and d.get("rest") in ("video", "animation"):
            try:
                want, until = d["rest"], float(d.get("beat", 0)) + 180
            except (TypeError, ValueError):
                want = None
        if want != getattr(sc, "soak_rest", None):
            media = getattr(sc, "media", None)
            if media is not None and getattr(media, "playing", None) is not None:
                media.stop()
        sc.soak_rest, sc.soak_rest_until = want, until

    _ab_minute = None      # the load test's comparison: the count of its minutes, None when it does not run
    _key_came = []         # (replaced per App in __init__) when each key's message came, until its frame is shown

    def soak_minute(self):
        """At each "Frames:" minute, the next minute's way of drawing and sampling while the load test asks
        (soak_ab, soak_profile): the canvas's quicker ways off every other minute, so the report compares the two
        on the device itself with the same screens, and the sampler off one minute in five, so it shows what the
        sampler costs. Without the test: the quicker ways on, the sampler off."""
        prof, ab = self.soak_profile(), self.soak_ab()
        if not ab:
            self._ab_minute = None
            canvas_mod.Canvas.FAST = True
        else:
            self._ab_minute = (self._ab_minute or 0) + 1
            canvas_mod.Canvas.FAST = self._ab_minute % 2 == 1
        self.sampler.set(prof and (self._ab_minute or 0) % 5 != 4)
        # the exact times by part of the frame and by the line that drew (canvas.TIMING): the same minutes as the
        # sampler, and off with it, so the minute without it still shows what measuring costs
        on = self.sampler.on
        self._stages = {} if on else None
        canvas_mod.Canvas.TIMING = {} if on else None

    def stages_report(self, frames, drawing, flip, mode=""):
        """One line for the minute: ms a frame in each part of the frame (the input and the engine's messages,
        tick, are the rest of the drawing time), and the canvas's time by the line that asked for it (the 8
        longest)."""
        n = max(1, frames)
        rest = drawing - sum(self._stages.values())
        parts = ", ".join(f"{k} {v / n * 1000:.1f}" for k, v in self._stages.items()) + f", tick {max(0, rest) / n * 1000:.1f}"
        timing = canvas_mod.Canvas.TIMING or {}
        top = sorted(timing.items(), key=lambda kv: -kv[1])[:8]
        lines = ", ".join(f"{f}:{fn}:{ln} {v / n * 1000:.2f}" for (f, fn, ln), v in top)
        print(f"Stages: {getattr(self, '_scene', None) or self.view}, ms a frame: {parts}, flip {flip / n * 1000:.1f}; "
              f"canvas: {lines}" + (f"; mode: {mode}" if mode else ""), flush=True)
        self._stages = {}
        canvas_mod.Canvas.TIMING = {}

    def soak_ab(self):
        """The load test asks the canvas to draw every other minute without its quicker ways (Canvas.FAST)."""
        return self.soak_profile() and bool((getattr(self, "soak", None) or {}).get("ab"))

    def soak_profile(self):
        """The load test asks the screen to count where its time goes (ui/sampler.py), while its beat is fresh."""
        d = getattr(self, "soak", None)
        if not (isinstance(d, dict) and d.get("profile") and d.get("state") in ("start", "run")):
            return False
        try:
            return time.time() < float(d.get("beat", 0)) + 180
        except (TypeError, ValueError):
            return False

    def mqtt_event(self, topic, payload):
        if topic == TOPICS + "/device/soak":           # armonico-soak.py, the load test: its strip at the top
            try:
                self.soak = json.loads(payload) if payload else None
            except ValueError:
                self.soak = None
            self.soak_rest_from(self.soak)
            if not self.soak_profile():                 # the test ended: back at once, not at the next minute
                self.sampler.set(False)
                self._ab_minute = None
                self._stages = None
                canvas_mod.Canvas.FAST = True
                canvas_mod.Canvas.TIMING = None
            elif not self.sampler.on and self._ab_minute is None:
                self.soak_minute()                      # it started: the first minute is the usual way
            self.layer_dirty()
            return
        if topic == TOPICS + "/device/live":           # the load test's live view phase (armonico-soak.py): on|CODE, off
            # 22.12.2026: the view on with the test's own code, good from this Pi only (live.py test_code). On already
            # (a phone or OBS looking), it stays on with its own code too; the test turns off only what it turned on
            cmd, _, code = payload.partition("|")
            if cmd == "on" and len(code) >= 12:
                self.live.test_code = code
                if not self.live.on:
                    self._live_by_test = bool(self.live.start())
            elif cmd == "off":
                self.live.test_code = None
                if getattr(self, "_live_by_test", False):
                    self.live.stop()
                    self._live_by_test = False
            return
        if topic == TOPICS + "/device/rec":            # armonico screen-rec on|off, from a terminal
            if payload == "on" and not self.srec.on:
                self.screen_rec_toggle()
            elif payload == "off" and self.srec.on:
                self.screen_rec_stop()
            return
        if topic == TOPICS + "/device/button":
            name, _, action = payload.partition(":")
            if name == "power":
                self.power_button("hold" if action == "hold" else "press")
            else:
                self.button(name, action == "hold")
        elif topic == TOPICS + "/device/button/up":
            self.button_up(payload)
        elif topic == TOPICS + "/device/power":
            self.power_button(payload or "press")
        elif topic == TOPICS + "/notes":
            self.rec_note(payload)
            if self.view == "game":
                self.game_note(payload)               # judged at the time it came (views_game.py)
        elif topic == TOPICS + "/device/key":
            if self.view == "game":
                self.game_device_key(payload)         # judged at the time the device stamped (views_game.py)
            else:
                self.key_pop(payload)                 # a screen without the keys on it: the note rises from its key
            self.screen.handle(topic, payload)
        elif topic == TOPICS + "/device/usbnote":
            if self.view == "game":
                self.game_usb_note(payload)           # a USB keyboard's note, at the time the device stamped
        elif topic == TOPICS + "/device/test/key":
            if self.view == "test" and payload.isdigit() and int(payload) < 13:
                self.screen.test["keys"].add(int(payload))
                self.screen.test.setdefault("at", {})[int(payload)] = time.time()   # which key, 12 being the high C
            elif self.view == "check" and payload.isdigit() and int(payload) < 13:
                self.chk_key(int(payload))
        elif topic == TOPICS + "/device/test/usb":
            try:
                u = json.loads(payload)
                note = int(u.get("note"))
            except (ValueError, TypeError, AttributeError):
                return
            if self.view == "settings" and self.page == "range" and getattr(self, "kb_meas", None):
                self.measure_note(note)
            elif self.view == "test" and 0 <= note <= 127:
                cur = self.screen.test.setdefault("usb", {"name": "", "note": None, "n": 0})
                cur.update(name=str(u.get("name") or ""), note=note, n=cur.get("n", 0) + 1)
            elif self.view == "check" and 0 <= note <= 127:
                self.chk_usb(str(u.get("name") or ""), note)
        elif topic == TOPICS + "/device/keyboards":
            try:
                found = json.loads(payload)
            except ValueError:
                found = []
            self.keyboards = [str(x) for x in found] if isinstance(found, list) else []
        else:
            if topic == "connected":
                self._keys_sent = self._kb_sent = self._test_sent = None   # sent again on the new connection
            self.screen.handle(topic, payload)

    def power_button(self, kind="press"):
        """The power button. Unlocked: a press locks the screen, held 1.2 seconds ("hold") the power menu. Locked
        (22.12.2026, "not a press to the code but a long press, as long as the long press on the touch, exactly the
        same, and no menu"): only holding it opens, the same hold as the lock on the screen, timed from "down" to "up"
        with the same ring and LOCK_HOLD seconds (the pad first with a code); a short press and "hold" do nothing
        there. Held 4 seconds the device shuts down by itself (armonico_pi.py power_held)."""
        if kind in ("down", "up"):
            if kind == "down":
                self.woke()
                if getattr(self, "locked", False) and getattr(self, "lock_pad", None) is None:
                    self.lock_hold = ("power", time.monotonic())
            elif getattr(self, "lock_hold", None) and self.lock_hold[0] == "power":
                self.lock_hold = None              # let go before the ring closed: the lock stands
            return
        if self.view == "check" and kind == "press" and self.chk_power():
            return                                 # the full check's step: the question, with a Yes that shuts nothing down
        self.woke()
        if self.lock_active():
            return                                 # locked: a press and "hold" do nothing, never the menu
        if kind == "hold":
            self.power_menu()
            return
        if self.confirm:
            self.answer(False)                     # a question was up: the press takes it away, nothing more
            return
        self.lock_now()

    def power_menu(self):
        """The power button held (22.12.2026, "a menu like an Android phone's, with a restart"): Turn off, Restart and
        Screen off, as three big tiles (the lock is the short press, as before). A touch picks one; ▼ ▲ move between them, ✓ picks, ☰ or a press of the power button
        closes it. Held on to 4 seconds the device still turns off by itself (armonico_pi.py power_held)."""
        self.confirm = {"text": self.tr("pw.menu"), "sel": 0, "yes": lambda: None, "no": None, "labels": None,
                        "menu": [("off", self.tr("pw.offT"), lambda: self.root_power("shutdown")),
                                 ("reboot", self.tr("pw.rebootT"), lambda: self.root_power("reboot")),
                                 ("sleep", self.tr("pw.sleepT"), self.sleep_now)]}

    def sleep_now(self):
        """The power menu's Screen off (22.12.2026: the lock stays on the short press): the sleep screen at once, its
        small clock dimmed, until a touch or a button. From a lesson, the lesson goes on under it."""
        self.slept = True
        self.layer_dirty()

    def menu_pick(self, i):
        c, self.confirm = self.confirm, None
        self.layer_dirty()
        if c and c.get("menu") and 0 <= i < len(c["menu"]):
            c["menu"][i][2]()

    def root_power(self, action):
        from . import system
        self.off_until = time.time() + 120
        self.screen.media.stop()

        def go():
            ok, msg = system.request(action, timeout=30)
            if not ok:
                self.off_until = 0
                self.boot_at = self.t()
                self.fail_toast(msg)
        threading.Thread(target=go, daemon=True).start()

    def leave_lesson(self):
        self.ask(self.tr("leaveQ"), lambda: (self.screen.engine.post("/lessonstop"), self.say("Leaving the lesson")))

    # ------------------------------------------------------------------ keys, night, owl
    def follow_keys_ui(self):
        t = self.t()
        for pc, at in self.screen.flash.items():
            if at > self.seen_flash.get(pc, 0):
                self.seen_flash[pc] = at
                self.woke()
                self.char.key(pc, t)
                if self.view == "rest":
                    self.talk_key(pc, t)
                elif self.view == "game" and self.screen.mqtt is None:
                    self.game_key(pc, t)                # no broker: the key as /state lists it, a little late
                self.free_lit = (pc, t)
                self.free_notes = (self.free_notes + [(pc, self.screen.octave)])[-8:]      # named when drawn: see free_line
                # playing late, once a night: "still not asleep?". From 23:00 to 5:00 (25.12.2026: it was 3:00 to 4:00)
                now = self.local()
                night = (now - timedelta(hours=12)).strftime("%Y-%m-%d")      # one night on both sides of midnight
                if (now.hour >= 23 or now.hour < 5) and self.owl_night != night and self.view == "rest":
                    self.owl_night = night
                    if self.balcony_on():
                        self.door_line(t)              # the girl is in her room by then: said from her door
                    else:
                        self.char.start_owl(t)

    def free_label(self, pc, octave=None):
        """A key played in free play, named as the lessons name keys (1 2 3, C D E or Do Re Mi, chosen on
        the lesson screen; the lesson engine works the names out). With no labels chosen, or before
        the engine ever answered, the note's name with its octave, as before (G4). The last answer of the engine
        is kept, so a poll that came back empty does not turn the names into G4 for a moment."""
        st = self.screen.engine.state or {}
        if isinstance(st.get("device_key_labels"), list):
            self._free_names = (st.get("device_labels"), st["device_key_labels"])
        mode, names = getattr(self, "_free_names", (None, None))
        if mode != "none" and isinstance(names, list) and pc % 12 < len(names) and names[pc % 12]:
            return "8" if pc == 12 and mode == "num" else str(names[pc % 12])
        return NOTE_NAMES[pc % 12] + str((self.screen.octave if octave is None else octave) + pc // 12)

    def free_line(self):
        """The notes played in free play as one line, every one named in the way the lessons name keys now, so a change
        of that choice (on the lesson screen, in the browser, or with another profile) changes the whole line
        and it never mixes numbers, letters and Do Re Mi."""
        return "  ".join(self.free_label(pc, octave) for pc, octave in self.free_notes)

    def night_on(self):
        """The night mode switch. From before it existed, the one choice (night_when, or on and off before that)
        said it: anything but off was on."""
        v = self.st.get("night_on")
        if isinstance(v, bool):
            return v
        w = self.st.get("night_when")
        if w in NIGHT_WHEN:
            return w != "off"
        return bool(self.st.get("night", False))

    def night_auto(self):
        """What turns it on while the switch is on: "sun" (sunset to sunrise), "hours" (between 2 chosen times) or
        "manual" (until the switch is turned off). From before it, the old choice said it, and off kept sunset."""
        v = self.st.get("night_auto")
        if v in NIGHT_AUTO:
            return v
        return "hours" if self.st.get("night_when") == "hours" else "sun"

    def night_when(self):
        """The two together: "off" while the switch is off, else "sun", "hours" or "manual"."""
        return self.night_auto() if self.night_on() else "off"

    def night_level(self):
        """The strength, 1 to 3 (NIGHT_STRENGTH). From before it, the nearest one to the old Screen at night."""
        v = self.st.get("night_level")
        if v in (1, 2, 3):
            return v
        return {25: 3, 10: 3, 0: 3}.get(self.st.get("night_screen", 100), 2)

    def night_hours(self):
        """The chosen hours as minutes since midnight: (from, to)."""
        def minutes(key, default):
            v = self.st.get(key, default)
            return v if isinstance(v, int) and 0 <= v < 1440 else default
        return minutes("night_from", 22 * 60 + 30), minutes("night_to", 6 * 60 + 30)

    def follow_alarm_volume(self):
        """The alarm always rings at 100%, day or night. The volume before it is kept in the settings (so a power cut
        while it rings does not leave the device at 100%) and comes back when the alarm stops."""
        ringing = bool(getattr(self.screen, "alarm", False))
        vol = self.screen.engine.state.get("volume")
        if ringing:
            if not getattr(self, "alarm_loud", False) and vol is not None:
                self.alarm_loud = True
                if not isinstance(self.st.get("alarm_volume_before"), int):
                    self.save(alarm_volume_before=vol)
                if vol != 100:
                    self.set_volume(100)
            return
        before = self.st.get("alarm_volume_before")
        if getattr(self, "alarm_loud", False) or isinstance(before, int):
            self.alarm_loud = False
            if isinstance(before, int):
                self.save(alarm_volume_before=None)
                self.set_volume(before)

    def follow_night(self):
        """Night mode: while it is active the volume is the strength's fixed volume (never above the day volume); the day volume
        comes back when it ends, and follows a new strength chosen meanwhile. A day volume still kept when night
        mode is not active (the power was cut at night, and the device started in the day) comes back too: the
        night volume was left in the engine and stayed for the whole day. While the alarm rings, the alarm's own
        volume (follow_alarm_volume) holds, and night mode waits."""
        if self.night_when() == "sun" and self.sky_st is None:
            return
        night = self.is_night()
        vol = self.screen.engine.state.get("volume")
        fixed = NIGHT_STRENGTH[self.night_level() - 1][1]
        if getattr(self, "alarm_loud", False):
            return
        if night:
            if vol is not None and (not self.night_on_now or self.night_cap_now != fixed):
                self.night_on_now, self.night_cap_now = True, fixed
                saved = self.st.get("night_day_volume")
                if not isinstance(saved, int):
                    self.save(night_day_volume=vol)
                    saved = vol
                target = night_volume(saved, fixed)
                if target != vol:
                    self.set_volume(target)
        elif self.night_on_now or isinstance(self.st.get("night_day_volume"), int):
            self.night_on_now, self.night_cap_now = False, None
            back = self.st.get("night_day_volume")
            if isinstance(back, int):
                self.save(night_day_volume=None)
                self.set_volume(back)

    def follow_input(self):
        """The keys on or off for armonico_pi.py (retained, so it holds after a restart of either).
        On the hardware test they always play: the test is how the keys are checked. And which keyboard
        plays: the device's keys, a USB MIDI keyboard or both (pianoDevice/device/keyboard/set)."""
        mode = self.play_input()
        want = "off" if mode in ("touch", "off") and self.view != "test" else "on"
        if want != getattr(self, "_keys_sent", None):
            self._keys_sent = want
            self.screen.pub(TOPICS + "/device/keys/set", want, retain=True)
        # the hardware test: the keys say which key, and a USB keyboard is heard by the test alone;
        # the full check's guided steps: the same, and the keys play nothing (quiet)
        measuring = self.view == "settings" and self.page == "range" and getattr(self, "kb_meas", None)
        test = "on" if self.view == "test" else "quiet" if self.chk_testing() or measuring else "off"
        if test != getattr(self, "_test_sent", None):
            self._test_sent = test
            self.screen.pub(TOPICS + "/device/test", test, retain=True)
        kb = json.dumps(self.keyboard_choice(), sort_keys=True)
        if kb != getattr(self, "_kb_sent", None):
            self._kb_sent = kb
            self.screen.pub(TOPICS + "/device/keyboard/set", kb, retain=True)
        self.follow_range()

    def is_night(self):
        when = self.night_when()
        if when == "sun":
            st = self.sky_st
            return st is not None and st.sun.altitude < -0.833
        if when == "hours":
            a, b = self.night_hours()
            now = self.local()
            m = now.hour * 60 + now.minute
            return a <= m < b if a < b else (a != b and (m >= a or m < b))
        return when == "manual"

    def light_level(self):
        """The screen's level now: the day level, or while night mode is active the strength's
        brightness when it is lower."""
        if getattr(self, "chk_light", None) is not None:
            return self.chk_light                    # the full check's brightness step, never saved
        day = self.st.get("brightness", 100)
        day = day if day in DAY_LEVELS else 100
        if not self.is_night():
            return day
        return min(day, NIGHT_STRENGTH[self.night_level() - 1][0])

    def follow_light(self):
        self.dim = self.light.want(self.light_level())

    def follow_shift(self):
        """Against a picture left in the LCD (image retention) when the screen never sleeps: the rest
        screen moves by 1 pixel every 3 minutes around a small square, so the clock, the hills and the
        buttons do not sit on the same pixels for days. The sleep screen drifts too, a few pixels
        around a slow loop of 10 minutes, a step at most every half minute."""
        if self.asleep():
            a = 2 * math.pi * (int(time.time() // 30) * 30 % 600) / 600
            self.shift = (int(round(4 * math.cos(a))), int(round(3 * math.sin(2 * a))))
            return
        if self.st.get("sleep", 5) != 0 or self.view != "rest" or self.screen.lesson_on():
            self.shift = (0, 0)
            return
        steps = ((0, 0), (1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1))
        self.shift = steps[int(time.time() // 180) % len(steps)]

    def finish_frame(self):
        """The last touches on a frame: the move against retention, then the darkening when the
        brightness cannot be set on the screen itself."""
        cv = self.cv
        self.follow_shift()
        dx, dy = self.shift
        if dx or dy:
            k = max(1, round(cv.scale))
            cv.surf.scroll(dx * k, dy * k)
        if self.__dict__.get("_gpu") is not None:
            return                                   # darkened by the GPU as it shows the frame (gpu_mult)
        if self.gamma_dim(self.dim):
            return                                   # darkened by the screen's own gamma table, at no cost a frame
        if self.dim > 0:
            with cv.physical():
                cv.rect(cv.vx, cv.vy, cv.vw, cv.vh, (0, 0, 0, int(255 * self.dim)))

    def gamma_dim(self, dim):
        """The darkening through the display's gamma table (KMS only), instead of a dark layer drawn over every frame.
        The layer is a blend over the whole screen: on a Pi 3 about 6.5 ms of every frame at night (flipbench,
        18.11.2026), a fifth of the time a frame has. The table is set only when the level changes, and the hardware
        does the rest. True when the table holds this level; False draws the layer as before: not on KMS (a desktop's
        window would darken the whole monitor), a driver that refuses the table, or ARMONICO_GAMMA_DIM=0."""
        st = self.__dict__.get("_gamma")
        if st is None:
            ok = os.environ.get("ARMONICO_GAMMA_DIM", "1") != "0"
            try:
                ok = ok and self.pg.display.get_driver() == "KMSDRM" and hasattr(self.pg.display, "set_gamma_ramp")
            except Exception:
                ok = False
            st = self._gamma = {"ok": ok, "at": None}
            if ok:
                import atexit
                atexit.register(self._gamma_set, 0.0)    # the screen as it was, when the program ends
        if not st["ok"]:
            if st.get("stuck"):
                # the table was refused while it held a darker level (below): asked again each second to go back to
                # full. Until it does the screen is as dark as that level, so no layer is drawn over it as well
                now = time.monotonic()
                if now >= st["stuck"]:
                    if self._gamma_set(0.0):
                        st.pop("stuck")
                        st["at"] = 0.0
                        log("Screen: the gamma table is back at full")
                        return False
                    st["stuck"] = now + 1.0
                return True
            return False
        level = round(max(0.0, min(0.95, dim)), 3)
        if st["at"] == level:
            return True
        if st["at"] is None and level == 0.0:
            # 18.12.2026: the screen's own backlight takes the brightness (dim stays 0), and the table was still set to
            # "full" once at the start. The driver refused it, and the log said "brightness drawn as a dark layer",
            # though nothing was drawn. At full nothing needs the table: it is asked only when a darkening comes
            st["at"] = 0.0
            return True
        if not self._gamma_set(level):
            st["ok"] = False                          # refused: the layer from now on
            if st["at"]:
                # it still holds the level before: the whole screen stayed that dark with the brightness at 100%
                # (a 24" HDMI monitor, dark at every setting until a restart, 21.11.2026)
                st["stuck"] = time.monotonic() + 1.0
            log("Screen: the gamma table was refused, brightness drawn as a dark layer")
            return bool(st.get("stuck"))
        if st["at"] is None:
            log("Screen: brightness through the display's gamma table")
        st["at"] = level
        return True

    def _gamma_set(self, level):
        k = 1.0 - level
        ramp = [min(65535, int(round(i * 257 * k))) for i in range(256)]
        try:
            import warnings
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                return bool(self.pg.display.set_gamma_ramp(ramp, ramp, ramp))
        except Exception:
            return False

    def renew_sound_conf(self):
        """A start after a screen change: the sound is set again with the screen (ARMONICO_REPLUG)."""
        replug = os.environ.pop("ARMONICO_REPLUG", "")
        if not replug:                               # in the device's session: a file (screen.replug_mark)
            try:
                replug = (Path(os.environ.get("XDG_RUNTIME_DIR") or "/tmp") / "armonico-replug").read_text()
            except OSError:
                replug = ""
        try:
            self._restarted_at = float(replug)       # when the last start for a screen change was
        except ValueError:
            self._restarted_at = 0.0

    def follow_plugs(self):
        """A screen plugged in or out. KMS does not set a returning screen up again by itself, and
        the Pi's HDMI sound only plays while its screen is lit, so the screen program starts again
        (it lights the screens as they are now) and the HDMI sound with it. Seen twice in a row,
        2 seconds apart, so a cable that is still going in counts once."""
        now = time.monotonic()
        if not diag or now - getattr(self, "_plug_at", 0.0) < 2:
            return
        self._plug_at = now
        try:
            seen = tuple(sorted(d["name"] for d in diag.displays() if d.get("connected")))
        except Exception:
            return
        first = getattr(self, "_plugs", None)
        if first is None:
            self._plugs, self._plug_new = seen, None
            return
        if seen == first:
            self._plug_new = None
            return
        if self._plug_new != seen:
            self._plug_new = seen
            return
        if time.time() - getattr(self, "_restarted_at", 0.0) < 10:
            return                                   # once in 10 seconds at most; the change is acted on after
        log_ = getattr(sys.modules.get(type(self.screen).__module__), "log", print)
        log_(f"Screens changed: {', '.join(first) or 'none'} → {', '.join(seen) or 'none'}. Starting again")
        restart = getattr(self.screen, "restart_self", None)
        if restart:
            restart()
        self._plugs = seen

    def mixer_ready(self):
        """The test tone's player, opened now when it was not (the output was busy or just changed)."""
        if self.pg.mixer.get_init():
            return True
        try:
            self.pg.mixer.init()
            return True
        except self.pg.error:
            return False

    def volume_now(self):
        """The volume as last set here for 3 seconds, then as the engine reports it. The engine's
        state comes every 0.1 s and still holds the old value for a moment after a press, which
        made the number jump back and the next press start from the wrong place."""
        v, at = getattr(self, "vol_set", (None, 0.0))
        if v is not None and time.time() - at < 3:
            return v
        vol = self.screen.engine.state.get("volume")
        return 80 if vol is None else vol

    def set_volume(self, vol):
        vol = max(0, min(100, int(vol)))
        self.vol_set = (vol, time.time())
        self.screen.engine.state["volume"] = vol
        self.screen.engine.post("/volume", {"value": vol})
        self.screen.media.set_volume(vol)

    def octave_move(self, d):
        s = self.screen
        s.pub(TOPICS + "/device/octave/set", f"{d:+d}")
        s.octave = max(1, min(7, s.octave + d))
        self.oct_at = self.t()
        self.char.octave(d, self.t())

    def present_frame(self):
        """The frame just drawn, on the screen: through the GPU with only what changed sent (gpu.py, the device's
        own screen), else the usual flip."""
        g = self.gpu_screen()
        if g is not None:
            try:
                g.present(self.cv.surf, self.gpu_mult())
                return
            except Exception as e:
                print(f"Screen: the GPU's way failed ({type(e).__name__}: {e}): the usual flip from now on", flush=True)
                self.gpu_drop()
        rect = getattr(self, "_frame_rect", None)
        if rect is not None:
            self.pg.display.update(rect)             # a game frame that changed only in its band (game_band)
        else:
            self.pg.display.flip()

    GAME_FULL_EVERY = 1.0   # seconds: a game frame drawn whole at least this often, whatever the band leaves out

    def recording_shown(self):
        """A screen recording on (its dot at the top) or being saved (its box at the top, draw_saving): whole frames."""
        rec = getattr(self, "srec", None)
        if rec is None:
            return False
        try:
            return bool(getattr(rec, "on", False)) or (hasattr(rec, "save_progress") and rec.save_progress() is not None)
        except Exception:
            return True

    def game_band(self, scene):
        """While a song plays in the game, most frames change only in the band of the falling notes, the keys and the
        figure; the corner, the clock and the buttons stay. Such a frame is drawn and shown in that band alone (a
        clip on the screen, and only the band sent to it): on a Pi 3 the whole screen's copy from the kept background
        and the flip were most of a game frame (19 to 26 ms, 20.11.2026). Everything is still drawn, so the touch
        areas are as always; only the pixels outside the band are not written again. A frame is whole when anything
        outside the band may have changed (the corner's texts, the minute, a message, a question, the girl's
        reaction, the buttons, the darkening or the move against retention), and at least every GAME_FULL_EVERY s.
        Returns the band in screen pixels, or None for a whole frame."""
        cv = self.cv
        if scene == "game" and self.view == "game":
            try:
                self.game_tick(self.t())                 # the song's end or a life lost shows in this very frame
            except Exception:
                pass
        if scene != "game" or not self.game_playing() or cv.surf is not self.pg.display.get_surface():
            self._gb = None
            return None
        sw, sh = cv.surf.get_size()
        B = (getattr(self, "_backdrops", None) or {}).get((sw, sh, "game"))
        msg, until = self.screen.toast
        cut = getattr(self.__dict__.get("_anime"), "cutin", None) if self.theme == "anime" else None
        if (B is None or self.confirm or (msg and until > time.time()) or self.shift != (0, 0) or self.dim > 0
                or getattr(self, "tip", None) or getattr(self, "soak", None) or self.__dict__.get("_gpu") is not None
                or self.recording_shown()):
            self._gb = None
            return None
        # the corner's upper rows (the song, the tempo, the pedal), outside the band; its line of hearts, time and
        # accuracy (y 118) is inside it and is drawn there on every frame
        try:
            from .views_main import song_title
            g = self.game
            corner = (song_title(g["name"]), round(self.game_tempo * 100), bool(getattr(self.screen, "pedal", False)),
                      len(self.game_list()), self.duel_on())
            if self.cv.measure(corner[0], 15, True) > 255:
                corner = None                            # the song's name scrolls in the corner (ticker)
        except Exception:
            corner = None
        sig = (sw, sh, id(B["surf"]), B["at"], self.lang, self.theme, int(self.now_ms() // 60000), corner,
               self.bar_hidden(), bool(cut))
        now = time.monotonic()
        gb = getattr(self, "_gb", None)
        if corner is None or gb is None or gb["sig"] != sig or now - gb["at"] >= self.GAME_FULL_EVERY:
            self._gb = {"sig": sig, "at": now}
            return None
        from .views_game import KEYS_Y
        # from the octave's chip under the date (y 104, with the arrow from it to the key) to under the keys
        # while her face is in the corner (a reaction in the game), the band goes up to the screen's top
        with cv.physical():
            y0, y1 = cv.P(cv.vx, cv.vy if cut else 98)[1], cv.P(cv.vx + cv.vw, KEYS_Y + 22)[1]
        # the keyboard under it is left out while its keys look the same (game_keys widens the band when they change),
        # all but its top rows, where a falling note goes on 20 past the top of its key (game_falling)
        return self.pg.Rect(0, int(min(y0, y1)), sw, int(abs(y1 - y0)) + 1).clip(cv.surf.get_rect())

    def kept_line(self):
        """What the screen keeps in memory to draw quicker, for the minute's line: the rendered lines of text, the
        kept shapes and stamps (MB), the kept boxes of cards and the anime's veiled drawings. The load test of
        18.11.2026 saw the screen grow about 28 MB an hour on a Pi 4: these say whether a cache filling up is it."""
        cv = self.cv
        try:
            # an anime already made only (self.__dict__): self.anime here made one in the classic and sky themes too,
            # at the first minute's line
            veiled = len(getattr(self.__dict__.get("_anime"), "_veiled", None) or ())
            line = (f", kept text {len(cv._cache)} sprites {cv._sprites_px * 4 / 1048576:.1f} MB "
                    f"stamps {cv._stamps_px * 4 / 1048576:.1f} MB boxes {len(self.__dict__.get('_boxes') or ())} "
                    f"anime {veiled}")
        except Exception:
            return ""
        # the anime's two large stores, which the line did not count (the 8-hour load test of 24.12.2026: the screen
        # rose 55 MB in one step around sunrise, when the pictures change with the hour, and nothing in the line
        # said what filled): the pictures scaled to the screen (anime.Pics, KEEP of them) and her drawings on the
        # balcony (balcony.Frames, BUDGET). Only an anime already made is read: asking for it here would make it
        try:
            a = self.__dict__.get("_anime")
            if a is None:
                return line + self.kept_other()
            px = lambda img: img.get_width() * img.get_height() * 4 if hasattr(img, "get_width") else 0
            pics = sum(px(v) for d in (a.pics.sized, a.pics.warmed) for v in list(d.values()))
            b = a.__dict__.get("_balcony")
            line += f" pictures {pics / 1048576:.1f} MB balcony {(b.frames.bytes if b else 0) / 1048576:.1f} MB"
        except Exception:
            return line                # the two new numbers could not be read: the line as it was before them, not nothing
        return line + self.kept_other(a)

    def kept_other(self, a=None):
        """The rest of what the screen keeps, as one number for the minute's line: the veiled drawings made ahead, the
        sky's layers, the weather's pictures, the sleep screen's layer and poses, the kept backdrops and the rest
        screen's layer. Each is bounded where it is kept; summed here so a screen that grows can be told from a
        store that filled (the load test of 24.12.2026 could not say which of them rose). "" when it cannot be read."""
        try:
            sl = self.__dict__.get("sleep_screen")
            roots = [self.__dict__.get("_backdrops"), self.__dict__.get("_layers"), getattr(sky_mod, "_LAYERS", None),
                     getattr(sl, "layers", None), getattr(sl, "poses", None),
                     getattr(getattr(sl, "weather", None), "_surf", None)]
            if a is not None:
                roots += [a.__dict__.get("_veiled_warm"), getattr(a.__dict__.get("_weather"), "_surf", None)]
            seen, total, todo = set(), 0, [(r, 0) for r in roots if r]
            while todo:
                v, depth = todo.pop()
                if hasattr(v, "get_width") and hasattr(v, "get_height"):
                    if id(v) not in seen:
                        seen.add(id(v))
                        total += v.get_width() * v.get_height() * 4
                elif depth < 4 and isinstance(v, dict):
                    todo += [(x, depth + 1) for x in list(v.values())]
                elif depth < 4 and isinstance(v, (list, tuple)):
                    todo += [(x, depth + 1) for x in v]
            return f" other {total / 1048576:.1f} MB"
        except Exception:
            return ""

    def gpu_screen(self):
        """The GPU's way of showing the screen (gpu.GpuScreen), opened at the first frame on the device's own screen;
        None elsewhere, after a failure, or while the video has the GPU's window."""
        g = self.__dict__.get("_gpu")
        if g is not None or self.__dict__.get("_gpu_off"):
            return g
        self._gpu_off = True                         # one try: a failure is said once and the flip stays
        try:
            from . import gpu
            if not gpu.wanted(self.pg):
                return None
            if getattr(sys.modules.get(type(self.screen).__module__), "KMS_STRETCHED", False):
                return None                          # a big screen drawn smaller: pygame's own renderer shows it
            g = self._gpu = gpu.GpuScreen(self.pg, self.cv.surf, log=lambda m: print(m, flush=True))
            self._gpu_off = False
            self._gamma_reset()                      # the darkening is the GPU's from now on, not the gamma table's
            return g
        except Exception as e:
            print(f"Screen: not through the GPU ({type(e).__name__}: {e}): the usual flip", flush=True)
            self._gpu = None
            return None

    def gpu_drop(self):
        g = self.__dict__.pop("_gpu", None)
        self._gpu_off = True
        if g is not None:
            g.close()
        self.layer_dirty()

    def gpu_mult(self):
        """What the GPU multiplies the frame by: the brightness drawn as a darkening (dim) and the fade in at the start."""
        k = 1.0 - max(0.0, min(0.95, self.dim)) if self.dim > 0 else 1.0
        b = self.t() - self.boot_at
        if b < 1.6:
            k *= max(0.0, b / 1.6)
        return k

    def _gamma_reset(self):
        st = self.__dict__.get("_gamma")
        if st and st.get("ok") and st.get("at"):
            self._gamma_set(0.0)
            st["at"] = 0.0

    def size_media(self):
        """The video comes out of GStreamer at the screen's own size (to 1920 wide at most), so each
        frame is only copied to the screen, never scaled on the drawing loop."""
        sw, sh = self.cv.surf.get_size()
        k = min(1.0, 1920 / max(1, sw))
        w = max(4, int(sw * k) // 4 * 4)
        h = max(2, int(sh * k) // 2 * 2)
        if hasattr(self.screen.media, "size"):
            self.screen.media.size = (w, h)

    def resize(self):
        self.cv.set_surface(self.pg.display.get_surface())
        g = self.__dict__.get("_gpu")
        if g is not None:
            g.forget()                               # the next frame is sent whole to the screen as it is now
        self.cv._cache.clear()
        media = self.screen.media
        before = getattr(media, "size", None)
        self.size_media()
        if before != getattr(media, "size", None) and getattr(media, "playing", None) is not None:
            # GStreamer was set up for frames of the old size, which no longer fit the screen's: the
            # video went blank after a screen change. It starts again at once
            # at the new size (follow_music, which waits 2 seconds between tries otherwise).
            media.stop()
            self.screen.media_try = 0.0

    # ------------------------------------------------------------------ the loop
    FLING_MIN = 1.5       # rows a second: a slower lift just stops (it was 2: a light flick often just stopped)
    FLING_DRAG = 2.6      # how fast a fling slows: its speed falls to a third in about 0.4 s (a little longer glide)
    FLING_LOOK = 0.2      # seconds of the finger's track the speed is taken from: the moves come with the frames, and
                          # at 0.12 a flick on a busy Pi often had a single frame's moves in it, and no glide at all

    def fling_start(self, drag):
        """A list let go while the finger still moved goes on by itself and slows down, row by row, as a phone's
        list does. The speed is the finger's over its last tenth of a second."""
        tr = [p for p in drag.get("track", []) if time.monotonic() - p[0] < self.FLING_LOOK]
        if len(tr) < 2 or tr[-1][0] - tr[0][0] < 0.01:
            return
        z = drag["z"]
        rows = -(tr[-1][1] - tr[0][1]) / (tr[-1][0] - tr[0][0]) / z[4]    # rows a second, down the list positive
        if abs(rows) >= self.FLING_MIN:
            self.fling = {"z": z, "v": max(-40.0, min(40.0, rows)), "pos": 0.0, "at": time.monotonic(), "view": self.view}

    def fling_tick(self):
        f = getattr(self, "fling", None)
        if not f:
            return
        now = time.monotonic()
        dt, f["at"] = now - f["at"], now
        if f["view"] != self.view or getattr(self, "drag", None):
            self.fling = None                        # another screen, or a finger down again: it stops at once
            return
        f["pos"] += f["v"] * dt
        f["v"] *= math.exp(-self.FLING_DRAG * dt)
        step = int(f["pos"])
        if step:
            f["pos"] -= step
            f["z"][5](step)
            self.bump()
        if abs(f["v"]) < self.FLING_MIN:
            self.fling = None

    def frame_events(self):
        """This frame's events; False when one ends the program."""
        for e in self.pg.event.get():
            if not self.event(e):
                return False
        return True

    GHOST_MS = 25               # a touch shorter than this is the panel's noise, not a finger (event)

    @property
    def _pending(self):
        return self.__dict__.setdefault("_pending_touches", {})

    @property
    def _ghosts(self):
        return self.__dict__.get("_ghost_count", 0)

    @_ghosts.setter
    def _ghosts(self, v):
        self.__dict__["_ghost_count"] = v

    def commit_touches(self):
        """A finger that has stayed GHOST_MS on the glass becomes the touch it is, at the place it went down."""
        now = time.monotonic()
        for fid, (at, x, y, pid) in list(self._pending.items()):
            if now - at >= self.GHOST_MS / 1000:
                del self._pending[fid]
                self.pointer_id = pid
                self.touch_down_at(at, x, y)

    def touch_down_at(self, at, x, y):
        """A touch that waited (GHOST_MS), with the time its finger was read: the game judges it by that (game_touched)."""
        self._touch_read = at
        try:
            self.pointer_down(x, y)
        finally:
            self._touch_read = None

    def quick_touches(self, until):
        """The rest of a frame's time while keys are on the screen, spent looking for touches every few ms (25.12.2026:
        "the touch is not at the exact time of the finger"). They were read once a frame, and a finger that held still
        was taken only on the frame after (GHOST_MS): 33 to 67 ms, against 0 to 33 for one that moved a little. False
        when an event ends the program."""
        for _ in range(20):                           # at most 100 ms, whatever the clock says
            if time.monotonic() >= until:
                break
            self.pg.time.wait(5)
            try:
                if self.frame_events() is False:
                    return False
                self.commit_touches()
            except Exception as e:
                print(f"Touch failed: {type(e).__name__}: {e}", flush=True)
                return True
        return True

    def tick(self):
        self.commit_touches()
        s = self.screen
        self.fling_tick()
        self.flush_typed()
        with s.ev_lock:
            events, s.events = s.events, []
        if events:
            self.bump()                            # a message from the engine or a button: the full rate for a while
            for topic, payload in events:          # when each key came: run measures until its frame is shown
                if topic == TOPICS + "/notes":
                    try:
                        self._key_came.append(float(payload.rsplit(" ", 1)[1]))
                    except (IndexError, ValueError):
                        pass
        for topic, payload in events:
            self.mqtt_event(topic, payload)
        s.follow_keys()
        self.follow_keys_ui()
        self.follow_buttons()
        self.follow_touch_keys()
        self.talk_tick()                           # the figure's line, its notes and the echo game (talk.py)
        if self.theme == "anime" or "_anime" in self.__dict__:
            self.anime.tick()                      # the girl's reactions and feeling sounds (anime.py)
        self.sync_screen()
        self.pl_track()                            # where the screen is, for the next boot after a power loss (views_power.py)
        s.follow_music()
        lesson = s.lesson_on()
        s.follow_request()
        if lesson:
            s.follow_lesson()
        elif self.view == "game" and self.game_want() is not None:
            km = self.game_keymap()                                # a white-key song: each key the note it stands for
            folded = self.game_expect_folded(km)
            if folded:                                             # its next note folded onto a key: heard where the song has it
                s.send_expect(folded)
            else:
                s.follow_game(self.game_want(), self.game_heights())  # a song of the game plays: its notes at their own height
            s.send_keymap(km)
        elif getattr(s, "sent_expect", None) is not None:
            s.send_expect(None)          # the lesson is over: every key plays its own octave again
        if not lesson and getattr(s, "sent_keymap", None) and not (self.view == "game" and self.game_want() is not None):
            s.send_keymap(None)          # the game's song is over: the keys as they are
        self.game_band_sync()            # the band behind the game starts and stops with its song (views_game.py)
        s.follow_ghost()
        if lesson != getattr(self, "was_lesson", False):
            self.was_lesson = lesson
        self.follow_alarm_volume()
        self.follow_night()
        self.follow_light()
        self.follow_alarm()
        self.follow_input()
        self.follow_plugs()
        self.follow_jobs()
        self.follow_broker()
        self.follow_away()
        self.follow_home()
        if self.view == "rest" and self.rest_content == "nasa":
            self.apod.start(self.online())
        if self.mouse_at and time.monotonic() - self.mouse_at > 3:     # the pointer goes after 3 still seconds
            self.mouse_at = 0
            self.pg.mouse.set_visible(False)
        self.follow_size()
        self.follow_upd()
        s.media.tick()

    def follow_upd(self):
        """A new version found by "check for update": its screen opens, from the loop and only if the
        settings are still in front. It was opened from the checking thread, in the middle of a frame,
        and wherever the player had gone meanwhile."""
        if getattr(self, "upd_due", False):
            self.upd_due = False
            if self.view == "settings":
                self.open_upd("settings")

    def follow_size(self):
        """The video's frame size checked against the screen's on every loop, not only on a resize
        event: after a change of screens the window could get its size with no event this program saw,
        and GStreamer went on making frames of the old size, which never fit and never showed."""
        media = self.screen.media
        if not hasattr(media, "size"):
            return
        sw, sh = self.cv.surf.get_size()
        k = min(1.0, 1920 / max(1, sw))
        want = (max(4, int(sw * k) // 4 * 4), max(2, int(sh * k) // 2 * 2))
        if want != media.size:
            log_ = getattr(sys.modules.get(type(self.screen).__module__), "log", print)
            log_(f"Video size {media.size[0]}x{media.size[1]} → {want[0]}x{want[1]}: the video starts again at the new size")
            self.resize()

    TOUCH_LOG_MAX = 40          # touches written to the log in a minute; the rest only counted

    def log_touch(self, e, sw, sh):
        """Each touch in the screen's log (session.log): where, how hard, which finger, and how long it was held
        (18.12.2026: "many presses on the screen by themselves"). Touches nobody made show here by their pattern
        (a place, a length, a pressure), to be told apart from a finger before anything is filtered."""
        now = time.monotonic()
        st = self.__dict__.setdefault("_touches_logged", {"min": now, "n": 0, "down": {}})
        if now - st["min"] >= 60:
            if st["n"] > self.TOUCH_LOG_MAX:
                log(f"Touch: {st['n']} touches in the last minute, {st['n'] - self.TOUCH_LOG_MAX} not written")
            st["min"], st["n"] = now, 0
        fid = getattr(e, "finger_id", "?")
        if e.type == self.pg.FINGERDOWN:
            st["n"] += 1
            st["down"][fid] = now
            if st["n"] <= self.TOUCH_LOG_MAX:
                log(f"Touch: down at {e.x * sw:.0f},{e.y * sh:.0f} pressure {getattr(e, 'pressure', 0):.2f} "
                    f"finger {fid} device {getattr(e, 'touch_id', '?')} on {self.view}")
        else:
            at = st["down"].pop(fid, None)
            if at is not None and st["n"] <= self.TOUCH_LOG_MAX:
                log(f"Touch: up at {e.x * sw:.0f},{e.y * sh:.0f} finger {fid}, held {1000 * (now - at):.0f} ms")

    def event(self, e):
        pg = self.pg
        self.bump()                                # any pointer, key, touch or window event
        sw, sh = self.cv.surf.get_size()
        if e.type == pg.QUIT:
            return False
        if self.lock_active() and self.lock_event(e, sw, sh):
            return True                            # the screen lock takes its touches first (views_lock.py)
        self.pointer_id = getattr(e, "finger_id", "mouse")     # which finger holds which key (free_key)
        if e.type in (pg.FINGERDOWN, pg.FINGERUP):
            self.log_touch(e, sw, sh)
        if e.type == pg.FINGERDOWN:
            # 20.12.2026 ("since the fan script, touches by themselves in all kinds of places"): a touch counts only
            # once its finger has stayed GHOST_MS on the glass (or moved). Noise on the touch panel (the fan's motor
            # on the 5 V the screen shares) makes touches a few milliseconds long; a finger is never that quick.
            self._pending[getattr(e, "finger_id", 0)] = (time.monotonic(), e.x * sw, e.y * sh, self.pointer_id)
        elif e.type == pg.FINGERUP:
            fid = getattr(e, "finger_id", 0)
            p = self._pending.pop(fid, None)
            if p is not None:
                if time.monotonic() - p[0] < self.GHOST_MS / 1000:
                    self._ghosts += 1
                    log(f"Touch: {1000 * (time.monotonic() - p[0]):.0f} ms at {p[1]:.0f},{p[2]:.0f}: not a finger, ignored "
                        f"({self._ghosts} since the start)")
                    return True
                self.touch_down_at(*p[:3])
            self.pointer_up(e.x * sw, e.y * sh)
        elif e.type == getattr(pg, "FINGERMOTION", -4):
            p = self._pending.pop(getattr(e, "finger_id", 0), None)
            if p is not None:
                self.touch_down_at(*p[:3])
            self.drag_track(e.x * sw, e.y * sh)
            self.pointer_move(e.x * sw, e.y * sh)
        elif e.type == pg.MOUSEBUTTONDOWN and e.button == 1 and not getattr(e, "touch", False):
            self.pointer_down(*e.pos)
        elif e.type == pg.MOUSEBUTTONDOWN and e.button == 3 and not getattr(e, "touch", False):
            self.mouse_back()
        elif e.type == getattr(pg, "MOUSEWHEEL", -3) and not getattr(e, "touch", False):
            y = getattr(e, "precise_y", None)
            y = float(e.y if y is None else y)
            if getattr(e, "flipped", False):
                y = -y
            if y:
                self.mouse_wheel(-y)
        elif e.type == pg.MOUSEBUTTONUP and e.button == 1 and not getattr(e, "touch", False):
            self.pointer_up(*e.pos)
        elif e.type == pg.MOUSEMOTION and not getattr(e, "touch", False):
            if not self.mouse_at:
                pg.mouse.set_visible(True)
            self.mouse_at = time.monotonic()
            if e.buttons and e.buttons[0]:
                self.drag_track(*e.pos)
                self.pointer_move(*e.pos)            # dragged with the button down: a slide over the keys
        elif e.type == pg.TEXTINPUT:
            if self.kb_lang() == "he":
                return True                          # a Hebrew keyboard types from the keys (key_fallback), not from SDL's text
            self._batch_text = True
            self.type_text(e.text)
        elif e.type == pg.KEYDOWN:
            if e.key in (pg.K_LSHIFT, pg.K_LALT) and e.mod & pg.KMOD_LSHIFT and e.mod & pg.KMOD_LALT:
                self.kb_toggle()                     # left Shift + left Alt, as in Windows
                return True
            self.type_key(e.key)
            self.key_fallback(e)
        elif e.type in (getattr(pg, "VIDEORESIZE", -1), getattr(pg, "WINDOWSIZECHANGED", -2)):
            self.resize()
        return True

    def big_cursor(self):
        """The usual Linux mouse pointer (a black arrow with a white edge, as the system's own), larger than SDL's
        small default (shown only while a mouse is moving): about 24 px on the 5" and 50 px on a 1080p screen, at
        most 64 (what the Pi's cursor plane takes). Only the size is changed, not the look."""
        pg = self.pg
        try:
            sw, sh = self.cv.surf.get_size()
            n = max(24, min(64, int(round(22 * sh / 480))))
            big = 8 * n
            edge = max(4, big // 14)                  # the white edge, before the picture is brought down to n
            pad = edge // 2 + 2
            surf = pg.Surface((big, big), pg.SRCALPHA)
            # the shape of X's left_ptr, the arrow Linux desktops show
            pts = [(0, 0), (0, .84), (.21, .63), (.37, .95), (.47, .89), (.32, .58), (.58, .58)]
            k = (big - 2 * pad) * .97
            pts = [(int(x * k) + pad, int(y * k) + pad) for x, y in pts]
            pg.draw.polygon(surf, (0, 0, 0), pts)
            pg.draw.polygon(surf, (255, 255, 255), pts, edge)
            surf = pg.transform.smoothscale(surf, (n, n))
            hot = int(round(pad * n / big))
            pg.mouse.set_cursor(pg.cursors.Cursor((hot, hot), surf))
        except Exception:
            pass

    def run(self):
        pg, clock = self.pg, self.pg.time.Clock()
        self.big_cursor()
        try:
            pg.key.start_text_input()
        except Exception:
            pass
        perf = [time.monotonic(), 0, 0.0, 0.0, 0]  # since, frames, drawing seconds, flip seconds, frames before an idle wait
        scene_n = {}                               # frames of each scene this minute: the line names the one most drawn
        if self.st.get("live_view") and not self.live.start():
            print(f"Live view: port {self.live.port} is taken", flush=True)
        drawn_at, drawn_seq = 0.0, -1
        # how long each frame stayed on the screen, in steps of the 60 Hz refresh (vsync): one step pair is 30 a
        # second; a frame that took a third step is a frame the screen missed (on a Pi 3, half of them)
        periods, shown_at, frame_due = [0, 0, 0], None, 1 / FPS
        key_ms = []                          # ms from a key's message to the frame that shows it, this minute
        vid = [0.0, 0, 0, None, None]        # the rest video this minute: seconds played, frames came, shown; last t, seq
        pace, paced, recent = FPS, 0, deque(maxlen=PACE_N)   # the frame rate now (FPS or PACE_FPS), frames at the slow one
        idle_next, last_sig = 0.0, None      # the idle frame rate (IDLE_FPS): when the next frame is due; what the last one drew
        self.bump()
        while True:
            t0 = time.monotonic()
            if self.asleep() and t0 - drawn_at < 1 / SLEEP_FPS:
                # asleep: drawn SLEEP_FPS times a second, the input and the rest looked at more often,
                # so a touch or a key wakes the screen as quickly as before
                try:
                    for e in pg.event.get():
                        if not self.event(e):
                            return
                    self.tick()
                except Exception as e:
                    print(f"Tick failed: {type(e).__name__}: {e}", flush=True)
                if self.asleep():
                    clock.tick(SLEEP_POLL)
                    continue
                t0 = time.monotonic()
            if self.measuring() and t0 - drawn_at < 1 / MEASURE_FPS:
                # the full check is measuring the processor: its spinner and bar drawn 4 times a second, the input
                # still looked at IDLE_POLL times a second (☰ stops it at once)
                try:
                    for e in pg.event.get():
                        if not self.event(e):
                            return
                    self.tick()
                except Exception as e:
                    print(f"Tick failed: {type(e).__name__}: {e}", flush=True)
                clock.tick(IDLE_POLL)
                continue
            if idle_next and t0 < idle_next:
                # a still page nobody touches: drawn IDLE_FPS times a second, the input and the engine looked at
                # IDLE_POLL times a second. Anything that bumps (an event, a touch, a key, a message) ends the wait
                # and the frame is drawn at once; so does a change of screen or state (idle_view_ok / the busy time).
                seen = self._busy_until
                try:
                    for e in pg.event.get():
                        if not self.event(e):
                            return
                    self.tick()
                except Exception as e:
                    print(f"Tick failed: {type(e).__name__}: {e}", flush=True)
                if self._busy_until == seen and self.idle_now():
                    clock.tick(IDLE_POLL)
                    continue
                idle_next = 0.0
                t0 = time.monotonic()
            # Over the video the screen is drawn when a new frame of it came (30 a second, the rest video's rate),
            # checked 60 times a second, so each frame is shown on the screen's next refresh. Drawn at a steady 30
            # a second, an earlier 24 frame video showed some frames twice as long as others: a fine stutter.
            media = self.screen.media
            video = getattr(self, "covered", False) and self.rest_content == "video"
            seq = getattr(media, "seq", 0)
            if video and seq == drawn_seq and t0 - drawn_at < 1 / FPS:
                try:
                    for e in pg.event.get():
                        if not self.event(e):
                            return
                    self.tick()
                except Exception as e:
                    print(f"Tick failed: {type(e).__name__}: {e}", flush=True)
                clock.tick(VIDEO_FPS)
                continue
            drawn_at, drawn_seq = t0, seq
            # the rest video as it really came and was shown: frames from the decoder (its seq) and frames drawn
            # with a new one, over the time it played
            if video:
                if vid[3] is not None and t0 - vid[3] < 0.2:
                    vid[0] += t0 - vid[3]
                    if vid[4] is not None and seq > vid[4]:
                        vid[1] += seq - vid[4]
                        vid[2] += 1
                vid[3], vid[4] = t0, seq
            else:
                vid[3] = vid[4] = None
            self.cv.sig, self.cv.sig_on = 0, bool(IDLE_FPS) and self.view in IDLE_VIEWS
            # events, tick and drawing each in their own guard (18.12.2026, "the game froze, only stop answered"): one
            # step that failed on every frame stopped the others, the picture stood still and only the buttons of
            # the last frame drawn still answered. Each failure is written to session.log
            for step, name in ((self.frame_events, "events"), (self.tick, "tick"), (self.draw, "draw"),
                               (self.draw_lock, "lock")):
                try:
                    if step() is False:
                        return
                except Exception as e:
                    key = f"{name} {type(e).__name__}: {e}"
                    if key != getattr(self, "_err_key", None) or t0 - getattr(self, "_err_at", 0.0) > 30:
                        import traceback
                        self._err_key, self._err_at = key, t0
                        text = f"Frame failed ({self.view}, {name}): {type(e).__name__}: {e}\n{traceback.format_exc()}"
                        print(text, flush=True)
            t1 = time.monotonic()
            self.splash_fade(t0)
            self.present_frame()
            if self.srec.on:
                try:
                    self.srec.feed(pg.display.get_surface(), pg)    # the frame just shown, to the recording
                except Exception as e:             # a frame the recording could not take never ends the program
                    print(f"Recording frame failed: {type(e).__name__}: {e}", flush=True)
            if self.live.on:
                try:
                    self.live.feed(pg.display.get_surface())        # the frame just shown, to a phone that looks
                except Exception as e:             # a frame the live view could not take never ends the program
                    print(f"Live view frame failed: {type(e).__name__}: {e}", flush=True)
            t2 = time.monotonic()
            perf[1] += 1
            sc = getattr(self, '_scene', None) or self.view
            scene_n[sc] = scene_n.get(sc, 0) + 1
            perf[2] += t1 - t0
            perf[3] += t2 - t1
            if self._key_came:                     # a key from the bridge to the frame that shows it
                key_ms.extend((t2 - a) * 1000 for a in self._key_came)
                self._key_came.clear()
            gap = t2 - shown_at if shown_at is not None else 1.0
            if gap < 0.2:                          # longer: the loop paused on purpose (idle, asleep), not a late frame
                # the rate this frame was asked for: 2 refreshes at 30 a second, 3 at the steady 20 (PACE_FPS), and the
                # balcony's slow rate when it is quiet (BALCONY_FPS). 18.12.2026: it was the pace alone, so the rest
                # and sleep screens at their slow 12 a second read "very late 100%" in every minute's line
                due = frame_due
                periods[0 if gap <= due + 0.004 else 1 if gap <= due + 0.021 else 2] += 1
            shown_at = t2
            if t2 - perf[0] >= 60:                 # once a minute in session.log, for armonico-pi-report
                n = max(1, perf[1])
                video = ""
                if vid[0] >= 5:                    # the video played 5 s or more of this minute
                    video = f", video {vid[1] / vid[0]:.1f} frames a second came, {vid[2] / vid[0]:.1f} shown"
                vid[0], vid[1], vid[2] = 0.0, 0, 0
                # the scene drawn (a lesson or its summary over any view), and how many of the frames came at the
                # idle rate (IDLE_FPS): a still list drawn 8 times a second on purpose is not a slow screen
                idle = f", idle {100 * perf[4] / n:.0f}%" if perf[4] else ""
                pn = sum(periods)
                steps = f", on time {100 * periods[0] / pn:.0f}% late {100 * periods[1] / pn:.0f}% " \
                    f"very late {100 * periods[2] / pn:.0f}%" if pn else ""
                # the load test's comparison (soak_ab): which way the canvas drew this minute, and whether the
                # sampler ran in it
                keys = ""
                if key_ms:
                    ks = sorted(key_ms)
                    keys = f", key to screen {ks[len(ks) // 2]:.0f} ms 95% {ks[min(len(ks) - 1, len(ks) * 95 // 100)]:.0f} ms"
                    key_ms.clear()
                if paced:
                    keys += f", steady {PACE_FPS} {100 * paced / n:.0f}%"
                    paced = 0
                keys += self.kept_line()
                g = self.__dict__.get("_gpu")
                share = g.share() if g is not None else None
                # through the GPU (gpu.py): the share of the frames' pixels that had to be sent to it this minute
                keys += f", gpu {share:.0f}%" if share is not None else ", gpu off" if self.__dict__.get("_gpu_off") else ""
                mode = keys + (f", fast {'on' if canvas_mod.Canvas.FAST else 'off'}" if self._ab_minute is not None else "") + \
                    (", sampler off" if self.soak_profile() and not self.sampler.on else "")
                # 18.12.2026, the load test: the songs' screen read "21 a second, 56% on time", though its own minutes
                # were 28 and 97%. A minute that was mostly the rest screen (12 a second on purpose) and ended on the
                # songs was named by the screen at its end. The scene drawn in most of the minute's frames names it
                most = max(scene_n, key=scene_n.get) if scene_n else (getattr(self, '_scene', None) or self.view)
                scene_n.clear()
                print(f"Frames: {n / (t2 - perf[0]):.1f} a second, drawing {perf[2] / n * 1000:.1f} ms, "
                      f"flip {perf[3] / n * 1000:.1f} ms ({most}, {self.theme}, "
                      f"{self.cv.surf.get_width()}x{self.cv.surf.get_height()}{video}{idle}{steps}{mode})", flush=True)
                self.sampler.report(mode[len(keys):].strip(", ").replace(", ", "; "))
                if self._stages is not None:
                    self.stages_report(n, perf[2], perf[3], mode[len(keys):].strip(", ").replace(", ", "; "))
                perf[:] = [t2, 0, 0.0, 0.0, 0]
                periods[:] = [0, 0, 0]
                self.soak_minute()
            if self.cv.sig_on:                     # the frame drew something other than the last one: not quiet yet
                sig = hash((self.cv.sig, self.dim, self.shift))
                if sig != last_sig:
                    last_sig = sig
                    self.bump()
            else:
                last_sig = None
            if not video and self.idle_now():
                perf[4] += 1
                shown_at = None                    # the wait that follows is the idle rate, not a late frame
                idle_next = t0 + 1 / IDLE_FPS
                clock.tick(IDLE_POLL)
                continue
            idle_next = 0.0
            if video:
                recent.clear()
            else:
                recent.append(t1 - t0)
                if len(recent) == PACE_N:
                    mid = sorted(recent)[PACE_N // 2]
                    if pace == FPS and mid > PACE_SLOW:
                        pace = PACE_FPS
                    elif pace == PACE_FPS and mid < PACE_FAST and not self.game_playing():
                        # a song in the game stays at the steady 20 once it went there: on a Pi 3 its drawing was
                        # around the line (19 to 26 ms), and the switch back and forth was a third of its frames
                        # late (20.11.2026); the next song starts at 30 again
                        pace = FPS
                if pace != FPS:
                    paced += 1
            rate = pace
            if not video and self.balcony_quiet() and self.is_low():
                # only on a slower Pi (21.12.2026, "the animation is slow, not smooth"): on a Pi 4 the rain, the snow,
                # the birds, the leaves and the light moved 12 times a second with her. Her drawings still change on
                # twos at any rate (anime.STEP), so the look is the same; what moves with them moves smoothly
                rate = min(pace, BALCONY_FPS)
            self.cv.frame_rate = rate              # what the rolls step by (canvas.Roll, ticker)
            # over the video a frame is drawn when the video's next one came, 30 a second (FPS), though the loop looks
            # for it 60 times a second: measured against the look's 16.7 ms, every good frame read "late" (the 8-hour
            # load test of 24.12.2026: "rest, on time 1%" at 29.6 frames a second)
            frame_due = 1 / (FPS if video else rate)
            if not video and time.monotonic() - getattr(self, "_keys_at", 0.0) < 0.2 and \
                    not self.quick_touches(t0 + 1 / rate - 0.006):
                return
            clock.tick(VIDEO_FPS if video else rate)

    def game_playing(self):
        g = getattr(self, "game", None)
        return self.view == "game" and g is not None and g.get("done") is None

    def balcony_quiet(self):
        """The rest screen is her balcony and only she moves (on twos): no bubble typing, no echo game, no tour."""
        try:
            return (self.view == "rest" and not self.screen.lesson_on() and self.balcony_on() and not self.pops_on()
                    and getattr(self, "bubble", None) is None and not getattr(self, "echo", None)
                    and not self.tour_on())
        except Exception:
            return False

    def splash_fade(self, now):
        """The start-up picture (screen.py splash) fades out over the first frames of the screens, so the
        opening is one movement and not a cut. It is dropped after 0.6 s, or when the size changed."""
        sp = getattr(sys.modules.get(type(self.screen).__module__), "SPLASH", None)
        img = sp.get("surf") if sp else None
        if img is None:
            return
        surf = self.pg.display.get_surface()
        if "t0" not in sp:
            sp["t0"] = now
        k = (now - sp["t0"]) / 0.6
        if k >= 1 or img.get_size() != surf.get_size():
            sp["surf"] = None
            return
        img.set_alpha(int(255 * (1 - k)))
        surf.blit(img, (0, 0))


    # ------------------------------------------------------------------ drawing
    def background(self, t, live=None):
        """The sky or the classic background. live: a list, when it is drawn into the rest screen's
        still layer: the stars go into the list instead (see draw_rest_layer)."""
        st = self.sky_st
        dark = sky_mod.is_dark(self.theme, st) if st else True
        if self.theme == "anime":
            from .anime import sun_now
            dark = sun_now(self)[0] <= 1           # the pictures go dark from the blue hour, with or without a city
        self.dark, self.zen, self.hor = dark, (13, 20, 36), (34, 49, 79)
        # only the rest screen itself: a lesson or its summary started from it keeps the view "rest",
        # and with the NASA picture kept their background came out black
        covered = self.view == "rest" and not self.screen.lesson_on() and time.time() >= self.screen.summary_until and (
            (self.rest_content == "video" and getattr(self.screen.media, "frame", None) is not None)
            or (self.rest_content == "nasa" and self.apod.image is not None))
        self.covered = covered
        if covered:
            pass                                   # the video or the picture fills the screen: no sky under it
        elif self.theme == "sky" and st is not None:
            self.zen, self.hor = self.sky.draw(self.cv, st, t, faint=1.0 if self.view == "rest" else 0.22,
                                               lang=self.lang, live=live)
        elif self.theme == "anime":
            self.anime.background(self.cv, getattr(self, "_scene", self.view), live=live)
            self.zen = (20, 24, 48) if dark else (245, 238, 228)
        else:
            sky_mod.classic(self.cv, t, dark, live=live)
        if self.theme == "anime":
            from .anime import sun_now
            self.P = sky_mod.palette("anime", dark, sun_now(self)[0])
        else:
            self.P = sky_mod.palette(self.theme, dark, st.sun.altitude if st else None)

    def hills(self, strength):
        self._hill_call = strength
        if strength == getattr(self, "_hill_done", None):
            return                                  # already in the backdrop under this frame (draw_backdrop)
        if self.theme == "sky":
            sky_mod.hills(self.cv, self.hor, strength)

    def draw_backdrop(self, t, scene):
        """The background behind every screen but the rest screen, kept as a layer: the sky (or the
        classic look) with the hills the screen draws over it, made again only when the minute, the
        theme, the screen or the size changes, or after LAYER_MAX_AGE seconds. Each frame copies it and
        twinkles the faint stars over it. Drawn anew on every frame, the sky and its hills (a whole-width
        layer with alpha) were half the time of a frame at 1920x1080, and the lists, the free play and
        the settings came out slow on the HDMI screen, the keys answering late."""
        cv = self.cv
        sw, sh = cv.surf.get_size()
        st = self.sky_st
        seen = getattr(self, "_hill_seen", None)
        if seen is None:
            seen = self._hill_seen = {}
        if scene not in seen:                       # a screen not seen yet: drawn plainly once, to learn its hills
            self._hill_done = None
            self.background(t)
            return
        hill = seen[scene]
        # the view too: the sky's Sun, Moon and planets are drawn at full strength under a lesson started from the
        # rest screen and faint under one started from any other (background), and the backdrops are now kept per
        # scene across go()
        key = (scene, hill, self.theme, self.lang, int(self.now_ms() // 60000), id(cv), self.sky_place(st), self.view == "rest",
               round(st.sun.altitude, 1) if st else None,
               self.anime.look_key(scene) if self.theme == "anime" else None)
        drops = getattr(self, "_backdrops", None)
        if drops is None:
            drops = self._backdrops = {}
        B = drops.get((sw, sh, scene))
        now = time.monotonic()
        if B is None or B["key"] != key or now - B["at"] > self.layer_max_age():
            surf = B["surf"] if B is not None and B["surf"].get_size() == (sw, sh) else \
                self.pg.Surface((sw, sh), 0, cv.surf)
            stars = []
            screen_surf, cv.surf, cv.rec = cv.surf, surf, []
            mirrored, sig_on = cv.rtl, cv.sig_on
            cv.sig_on = False                       # the kept background is made again every 10 s, the same: not a change
            try:
                self.background(t, live=stars)
                if hill is not None and self.theme == "sky":
                    sky_mod.hills(cv, self.hor, hill)
            finally:
                rects, cv.surf, cv.rec, cv.rtl, cv.sig_on = cv.rec, screen_surf, None, mirrored, sig_on
            if scene == "game":
                # the game's keyboard is kept as one picture (views_game.game_keys): no star twinkles between its keys
                kb = self.game_kb_box()
                if kb is not None:
                    rects.append((kb[0], kb[1], kb[0] + kb[2], kb[1] + kb[3]))
            stars = [q for q in stars if not any(x0 <= q[0] <= x1 and y0 <= q[1] <= y1 for x0, y0, x1, y1 in rects)]
            drops.pop((sw, sh, scene), None)
            while len(drops) >= self.BACKDROPS_KEPT:      # the screens seen last keep theirs: going back is quick
                drops.pop(next(iter(drops)))
            B = drops[(sw, sh, scene)] = {"key": key, "at": now, "surf": surf, "stars": stars, "rects": rects,
                                          "look": (self.P, self.zen, self.hor, self.dark), "sky": st}
        else:
            self.P, self.zen, self.hor, self.dark = B["look"]
        self.covered = False
        # the girl alive over the kept room covers the whole screen (anime.py): the room is not copied under her
        fr = self.anime.live_room_frame(scene) if self.theme == "anime" else None
        if fr is None or not self.anime.live_room(cv, scene, fr):
            cv.surf.blit(B["surf"], (0, 0))
        if self.theme == "sky" and st is not None:
            self.sky.draw_live(cv, st, t, self.live_stars(B), 0.22, B["rects"])
        elif self.theme == "anime":
            self.anime.stars_live(cv, self.live_stars(B), t)
        else:
            sky_mod.classic_live(cv, B["stars"], t, self.dark)
        self._hill_done = hill

    _stages = None         # while the load test measures: seconds this minute in each part of the frame

    def _mark(self, name):
        """The time since the last mark goes to this part of the frame (only while the load test measures)."""
        st = self._stages
        if st is not None:
            now = time.perf_counter()
            st[name] = st.get(name, 0.0) + now - self._mark_t
            self._mark_t = now

    def draw(self):
        if self._stages is not None:
            self._mark_t = time.perf_counter()
        cv, t, s = self.cv, self.t(), self.screen
        cv.builds = cv.BUILDS
        self.hits, self.bar_items, self.zone = [], [], None
        cv.rtl = self.lang == "he"
        cv.zoom = min(1.5, self.zoom_pct() / 100 * screensize.layout(self.screen_inch)[2])
        self.char.update(t)
        # 21.12.2026 ("a key or a button stops the rest video, and it stays there"): after a key played, the video and
        # its music come back by themselves REST_BACK seconds after the last key, touch or button
        if getattr(s, "key_hold", False) and time.monotonic() - self.last_input > REST_BACK \
                and time.time() - getattr(s, "key_at", 0) > REST_BACK:
            s.key_hold = False
        if time.time() < self.off_until:          # shutting down or restarting: dark, only the question
            cv.fill((0, 0, 0))
            self.P = sky_mod.palette("classic", True, None)
            self.draw_confirm()
            return
        if self.asleep():                          # dimmed to a small clock: nothing else is drawn
            self._scene = "sleep"
            self.draw_sleep()
            self.finish_frame()
            self._mark("scene")
            return
        hid = self.bar_hidden()
        if hid != getattr(self, "_bar_hid", hid):
            self.layer_dirty(backdrop=False)                     # the buttons came up or went down: the kept picture is stale
        self._bar_hid = hid
        if self.tour_draw(t):                      # the opening tour over the rest screen (tour.py)
            self._scene = "tour"
            return
        if self.anime.scene_on() and self.anime.draw_scene(cv, t):
            self._scene = "episode"
            self.hits, self.bar_items = [], [("☰", "", self.anime.skip), ("✓", "", self.anime.skip)]
            self.draw_toast()
            self.finish_frame()
            self._mark("scene")
            return                                 # an episode's opening or ending (anime.py): a touch skips it
        if self.wn_due and self.wn_ready():        # What's new, once after an update (views_whatsnew.py)
            self.open_whatsnew()
        # no black fill first: the background, the video or the picture covers the whole screen, and
        # a fill of the 24" screen on every frame was 8 MB written for nothing
        summary = s.engine.state.get("summary")
        if summary and summary.get("id") != s.summary_id:
            s.summary_id = summary.get("id")
            s.summary_until = time.time() + 12 if s.summary_worth(summary) else 0   # nothing played: no card
            if s.summary_until and self.theme == "anime":
                self.anime.start_ending(summary)  # the credits instead of the card (anime.py)
                s.summary_until = 0
        layered = self.layer_ok()
        # a lesson asked for and not on yet: the count down over the lesson's own background (view_countdown)
        counting = not s.lesson_on() and bool(getattr(s, "lesson_request_pending", False))
        scene = "lesson" if s.lesson_on() or counting else "summary" if time.time() < s.summary_until else self.view
        self._scene = scene
        self._hill_call = self._hill_done = None
        band = self.game_band(scene)
        self._frame_rect = band
        if band is not None:
            cv.surf.set_clip(band)
        self._mark("start")
        if layered:
            self.draw_rest_layer(t)
        elif scene == "rest":
            self.background(t)                      # the video or the picture: no sky under it
        else:
            self.draw_backdrop(t, scene)
        self._mark("rest layer" if layered else "backdrop")
        if layered:
            pass
        elif counting:
            self.view_countdown(t)
        elif s.lesson_on():
            self.view_lesson(t)
        elif time.time() < s.summary_until:
            self.view_summary(summary or {}, t)
        else:
            getattr(self, "view_" + self.view, self.view_rest)(t)
        if not layered and scene != "rest":
            self._hill_seen[scene] = self._hill_call      # which hills this screen draws: the next backdrop has them
        self._mark("view")
        self.tip_draw(t)                            # a one-time tip in a corner (tour.py)
        self.draw_saving()                          # a stopped screen recording being saved: how far it is
        self._mark("overlays")
        self.draw_soak()                            # the load test is running: a strip at the top
        self._mark("test strip")
        self.draw_key_pops()                        # a key pressed on a screen without the keys: its note rises
        self._mark("overlays")
        self.draw_toast()
        if t - self.boot_at < 1.6 and self.__dict__.get("_gpu") is None:     # through the GPU: gpu_mult
            cv.rect(cv.vx, cv.vy, cv.vw, cv.vh, (0, 0, 0, int(255 * (1 - (t - self.boot_at) / 1.6))))
        self.draw_confirm()
        self._mark("overlays")
        self.finish_frame()
        if band is not None:
            cv.surf.set_clip(None)
        self._mark("finish")

    # ------------------------------------------------------------------ the rest screen's still layer
    LAYER_MAX_AGE = 10.0      # seconds: drawn again at least this often, whatever changed
    LAYER_FADE = 1.2          # seconds a layer made again for the minute or the Sun fades in over the one before
    LAYER_MAX_AGE_LOW = 10.0  # ... on a slower Pi too: the stars of the kept layers move with the sky (about a pixel a
                              # minute), placed again every 10 s as before 169; 60 s held them and moved them in jumps
    BACKDROPS_KEPT = 4        # kept backgrounds, one for each of the screens seen last (about 1.5 MB each at 800x480)

    def is_low(self):
        """A slower Pi (lowpower.py: a Pi 3 or about 1 GB). 22.12.2026 ("everything for the Pi 3: comments only, not fitted to it"): the device is for a Pi 4 or 5: never, the
        lighter ways stay in the code as comments only."""
        # if getattr(self, "_low", None) is None:
        #     try:
        #         import lowpower
        #         self._low = bool(lowpower.is_low())
        #     except Exception:
        #         self._low = False
        # return self._low
        return False

    def layer_max_age(self):
        return self.LAYER_MAX_AGE_LOW if self.is_low() else self.LAYER_MAX_AGE

    def layer_ok(self):
        """The rest screen with its animation (not the video or the picture): drawn as a still layer
        plus the few things that move."""
        s = self.screen
        if self.view != "rest" or s.lesson_on() or time.time() < s.summary_until or getattr(s, "lesson_request_pending", False):
            return False
        return not ((self.rest_content == "video" and getattr(s.media, "frame", None) is not None)
                    or (self.rest_content == "nasa" and self.apod.image is not None))

    def layer_dirty(self, backdrop=True):
        """Something may have changed what the still layer shows: it is drawn again on the next frame.
        backdrop=False: a touch, a button, the girl's reactions: only the rest screen's still layer (its buttons
        and texts) is drawn again, not the kept background behind the other screens. The background is drawn again
        by itself when anything in its key changes (the screen, its hills, the theme, the minute, the Sun, the
        room's pose); drawing it again on every touch made the frame of each press on the keys several times
        slower than the others on a Pi 3, the stutter just when the keys should answer."""
        self._layers = {}
        if backdrop:
            self._backdrops = {}
        self.bump()

    # ------------------------------------------------------------------ the idle frame rate
    def bump(self, secs=None):
        """Something happened (input, an event, a change): the screen is drawn at the full rate until IDLE_AFTER
        seconds of quiet have passed. The one place every input and change path reports to."""
        until = time.monotonic() + (IDLE_AFTER if secs is None else secs)
        if until > getattr(self, "_busy_until", 0.0):
            self._busy_until = until

    def idle_view_ok(self):
        """The screen is one of the still ones (IDLE_VIEWS) and nothing on it is timed, held, asked or shown over it.
        Whatever else moves on its own (a spinner, a blinking cursor, a clock, a progress bar) changes what is drawn,
        which the loop sees (canvas sig) and keeps the full rate for."""
        s = self.screen
        now = time.time()
        msg, until = getattr(s, "toast", ("", 0.0))
        return bool(IDLE_FPS and self.view in IDLE_VIEWS and not self.asleep() and not self.confirm
                    and not s.lesson_on() and not getattr(s, "lesson_request_pending", False)
                    and now >= s.summary_until and now >= self.off_until
                    and not (msg and until > now) and not self.tour_on() and not self.srec.on
                    and getattr(self, "drag", None) is None and not self.down and not self.wn_due
                    and not getattr(self, "covered", False) and not self.sky.meteors
                    and self.t() - self.boot_at > 2.0)

    def measuring(self):
        """The full check's 30 seconds of measuring are on (views_check.py, its "live" step)."""
        c = getattr(self, "chk", None)
        return bool(self.view == "check" and c and c.get("phase") == "deep" and c.get("dend") is None
                    and c.get("dstep") == "live")

    def idle_now(self):
        """Quiet long enough on a still screen: the next frame may wait."""
        return bool(self.idle_view_ok() and time.monotonic() >= getattr(self, "_busy_until", 0.0))

    def live_stars(self, layer):
        """The stars over a kept layer where they are now. The sky is worked out anew every 2 s (loop_sky): the stars
        are placed again from it then, without drawing the layer again (that is a frame several times slower on a
        Pi 3), so they move with the sky as it turns. A star under something drawn in the layer (a hill, a line of
        text, the Moon) stays hidden, as when the layer was drawn. The classic theme's stars stand still."""
        st = self.sky_st
        if st is None or layer.get("sky") is st or self.theme not in ("sky", "anime"):
            return layer["stars"]
        layer["sky"] = st
        cv = self.cv
        try:
            if self.theme == "sky":
                with cv.physical():
                    fresh = self.sky.star_list(cv, st, getattr(self.sky, "live_face", None))
            else:
                box = getattr(self.anime, "_sky_box", None)
                if box is None:
                    return layer["stars"]
                from .anime import sun_now
                fresh = self.anime.star_list(cv, st, box, sun_now(self)[0])
        except Exception:
            return layer["stars"]
        rects = layer["rects"]
        if fresh and rects:
            import numpy as np
            xy = np.array([(q[0], q[1]) for q in fresh], dtype=np.float64)
            r = np.array(rects, dtype=np.float64)
            under = ((xy[:, :1] >= r[:, 0]) & (xy[:, :1] <= r[:, 2]) & (xy[:, 1:] >= r[:, 1]) & (xy[:, 1:] <= r[:, 3])).any(axis=1)
            fresh = [q for q, u in zip(fresh, under) if not u]
        layer["stars"] = fresh
        return fresh

    @staticmethod
    def sky_place(st):
        """The city the sky was worked out for, for the kept layers' keys: the sky is worked out again every 2 s
        (loop_sky), a new object each time, so the object itself in a key drew the layers again every 2 s."""
        return (getattr(st, "tz", None), getattr(st, "lat", None), getattr(st, "lon", None)) if st is not None else None

    def rest_still_says(self):
        """Everything else the rest screen's still layer shows that can change between two minutes (views_main
        rest_animation, top_notes): part of its key, so a change shows on the next frame, not when the layer's
        age runs out."""
        s = self.screen
        stats = s.engine.overview.get("stats") or {}
        bad = next((c for c in getattr(self, "checks", []) if c.level == 2), None)
        night = self.is_night() if self.sky_st is not None else None
        return (stats.get("streak"), stats.get("week_minutes"), bad and (bad.detail_he, bad.detail_en),
                self.update and tuple(self.update[:1]), self.rest_content,
                getattr(s.media, "status", None) if self.rest_content == "video" else None,
                getattr(self.apod, "status", None) if self.rest_content == "nasa" else None,
                night, night and (self.night_when(), tuple(self.night_hours()), self.light_level(),
                                  self.st.get("brightness", 100)))

    def draw_rest_layer(self, t):
        """The rest screen in two parts. What stays the same for minutes (the sky's colors, the Moon,
        the hills, the clock, the texts, the buttons) is drawn once into a layer and copied onto every
        frame; only what moves is drawn each frame: the stars twinkling, the meteors, the figure, the
        song card and the octave note. Drawing everything on every frame at 1920x1080 was too slow for
        the Pi 4, and the animation on the HDMI screen came out slow and jerky.
        The layer is drawn again when the minute, the theme, the language, the network or the screen
        changes, after any touch or button, and every LAYER_MAX_AGE seconds. When only the minute, the Sun
        or the age made it again, the new layer comes in over LAYER_FADE seconds instead of at once: the
        hour's pictures blend and the city's windows light by the minute, and a layer changed in one frame
        read as a jump of the whole picture (22.11.2026, "a minute passed and boom, a picture")."""
        cv = self.cv
        sw, sh = cv.surf.get_size()
        st = self.sky_st
        # a question open greys out ☰ in the bar: the layer is drawn again when it opens and closes
        key = (self.theme, self.lang, self.kind, int(self.now_ms() // 60000), self.online(),
               bool(self.update), bool(self.confirm), id(cv), round(st.sun.altitude, 1) if st else None,
               bool(getattr(self, "chk_offer", False)), self.sky_place(st), self.rest_still_says())
        layers = getattr(self, "_layers", None)
        if layers is None:
            layers = self._layers = {}
        L = layers.get((sw, sh))
        now = time.monotonic()
        if L is None or L["key"] != key or now - L["at"] > self.layer_max_age():
            # soft: only the minute (3) or the Sun (8) changed, or the layer is only old: the new one fades in
            soft = L is not None and len(L["key"]) == len(key) and \
                all(a == b for i, (a, b) in enumerate(zip(L["key"], key)) if i not in (3, 8))
            old_surf = L["surf"] if L is not None else None
            if soft and old_surf is not None and old_surf.get_size() == (sw, sh):
                # draw into the spare surface and keep the one on the screen to fade out
                spare = L.get("spare")
                surf = spare if spare is not None and spare.get_size() == (sw, sh) else self.pg.Surface((sw, sh), 0, cv.surf)
                fade = {"surf": old_surf, "at": now}
            else:
                surf = old_surf if old_surf is not None and old_surf.get_size() == (sw, sh) else \
                    self.pg.Surface((sw, sh), 0, cv.surf)
                fade = None
            stars = []
            screen_surf, cv.surf, cv.rec = cv.surf, surf, []
            try:
                self.background(t, live=stars)
                self.view_rest(t, part="still")
            finally:
                rects, cv.surf, cv.rec = cv.rec, screen_surf, None
            # a star under a hill, a line of text or the Moon stays hidden, as when it was drawn first
            stars = [q for q in stars if not any(x0 <= q[0] <= x1 and y0 <= q[1] <= y1 for x0, y0, x1, y1 in rects)]
            L = layers[(sw, sh)] = {"key": key, "at": now, "surf": surf, "stars": stars, "rects": rects, "sky": st,
                                    "hits": list(self.hits), "bar": list(self.bar_items),
                                    "look": (self.P, self.zen, self.hor, self.dark), "fade": fade,
                                    "spare": fade["surf"] if fade else (L or {}).get("spare")}
        else:
            self.hits, self.bar_items = list(L["hits"]), list(L["bar"])
            self.P, self.zen, self.hor, self.dark = L["look"]
        self.covered = False
        cv.surf.blit(L["surf"], (0, 0))
        fade = L.get("fade")
        if fade is not None:
            k = (now - fade["at"]) / self.LAYER_FADE
            if k >= 1:
                L["fade"] = None
            else:
                old = fade["surf"]
                old.set_alpha(int(255 * (1 - k * k * (3 - 2 * k))))
                cv.surf.blit(old, (0, 0))
                alpha_back(old)                   # a plain surface, used again as the next layer: back to a plain copy
        if self.theme == "sky" and st is not None:
            self.sky.draw_live(cv, st, t, self.live_stars(L), 1.0, L["rects"])
        elif self.theme == "anime":
            self.anime.stars_live(cv, self.live_stars(L), t)     # the city's stars, twinkling (anime.py)
        else:
            sky_mod.classic_live(cv, L["stars"], t, self.dark)
        self.view_rest(t, part="live")

    # ---- the add-ons' hooks (_load_addons): each mixin's own method of that name, in their order; one that
    # raises is written to the log and skipped, so an add-on never stops the screen
    def addon_call(self, name, *args):
        out = []
        for cls in ADDON_VIEWS:
            f = cls.__dict__.get(name)
            if f is None:
                continue
            try:
                out.append(f(self, *args))
            except Exception as e:
                log(f"Add-on {cls.__name__}.{name}: {type(e).__name__}: {e}")
        return out

    def addon_hook(self, name):
        """The first add-on's bound method of that name, or None."""
        for cls in ADDON_VIEWS:
            f = cls.__dict__.get(name)
            if f is not None:
                return f.__get__(self)
        return None

    def addon_rows(self, page):
        """The rows the add-ons add to a settings page, after its own."""
        return [r for got in self.addon_call("addon_rows", page) if isinstance(got, list) for r in got]

    def draw_sleep(self):
        """The sleep screen: the clock, the next alarm and the weather, the Moon, and the figure asleep
        (sleep.py), all dim."""
        self.hits = []
        self.covered = False                       # the second screen draws it sharp, as any screen
        if getattr(self, "sleep_screen", None) is None:
            self.sleep_screen = SleepScreen()
        self.sleep_screen.draw(self)


def with_addons(cls, views):
    """The screen with the add-ons' mixins after its own, and the mixins that went in; mixins that cannot sit
    together with it (a TypeError of the class) leave the screen as it is, said in the log."""
    if not views:
        return cls, ()
    try:
        return type(cls.__name__, (cls,) + views, {"__module__": __name__, "__doc__": cls.__doc__}), views
    except TypeError as e:
        log(f"Add-on screens not added: {e}")
        return cls, ()


App, ADDON_VIEWS = with_addons(App, _load_addons())
