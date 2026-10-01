"""anime.py - the anime theme of the Armonico Pi device: limited animation over pictures made in Gemini.

The pictures (device/ui/data/anime, made once by device/tools/anime_prep.py) are stills. What moves is done
here, the way limited anime is made: a camera that pans slowly across a still, held frames, hard cuts, an
impact frame, manpu symbols as a layer, and emotional backgrounds (focus lines, golden streaks, black).
The camera moves on twos and threes (12 steps a second), not on every frame: it is the look, and it keeps
the Pi's load low.

  * The rooftops follow the real hour: the Sun's height over the city chosen (sky.py) picks the picture, and
    two pictures blend slowly while the Sun moves between them. Over them the sky of the city chosen, as in the
    sky theme: its stars where they really are (anime sparkles, twinkling), the Sun and the Moon in its phase.
  * The room: pose 7 has its own morning, evening and night pictures; poses 8 to 11 get the evening or night
    color and a lamp's light here.
  * A lesson is an episode (the song is the season, the part is the episode): before it, "previously", a
    cold open and the opening; in the breath before the last run with the band, the eyecatch; after it, the
    credits with the lesson's numbers, a short scene after them and "next time". The full episode is shown
    the first time a part is learned; again, the lesson starts at once.
  * The girl has no voice: each feeling is a short motif on the device's own piano (armonico_pi.py fx_note),
    heard only, never sent to the lesson.

Nothing here loads or scales a picture on every frame: each picture is scaled once to the screen and kept.
"""
import json
import math
import os
import random
import threading
import time
import zlib
from collections import OrderedDict
from pathlib import Path

from .canvas import W, H, Roll
from .topics import TOPICS


DATA = Path(__file__).resolve().parent / "data" / "anime"
EPISODES_FILE = "anime_episodes.json"      # in DATA_DIR: the episodes already shown in full
# her hands on the keys, playing: the drawing at rest and two of it with keys pressed (close_hands_p1, _p2), in turn
# a beat apart, and her hands lifted (close_hands_lift) as they come down and as they leave. One drawing, so the
# hands keep their place and only the fingers move; without the files the one at rest holds, as before
MOON_TINT = (228, 246, 244)                # the painted Moon a little cool and pale, as anime's night Moons are
HANDS_PLAY = ("close_hands_day", "close_hands_p1", "close_hands_day", "close_hands_p2")
HANDS_LIFT = "close_hands_lift"
# the whole-room drawings that are the day's drawing relit in the evening and at night: pose 7's window goes over them
WINDOW_ON = ("room_08", "room_09", "room_10", "room_11", "g08_")
HANDS_BEAT = 0.25                          # seconds a drawing of her fingers holds: eighths at 120 a minute
STEP = 1 / 12                              # drawings change on twos: the cat's frames
KEEP = 32                                  # pictures and layers kept scaled to the screen (a picture is about 2 MB at 800x480)

# The rooftops by the Sun's height: (altitude in degrees, picture), morning and evening apart. Between two
# pictures the screen blends them, eased, over 5 to 12 degrees of the Sun (25 to 70 minutes), so the light
# changes as the real one does. bg_01 (the sunrise) had a lens flare drawn in it, a trail of blue and orange
# rings over the house: it is not used. The pink of bg_05 is the dawn too. The golden pictures come only near
# the horizon: by height alone (bg_02 below 28 degrees) a November afternoon looked like the evening.
MORNING = [(-90, "bg_08"), (-14, "bg_08"), (-7, "bg_06"), (-2, "bg_05"), (6, "bg_02"), (12, "bg_02"),
           (24, "bg_03"), (90, "bg_03")]
EVENING = [(-90, "bg_08"), (-14, "bg_08"), (-7, "bg_06"), (-1, "bg_05"), (5, "bg_04"), (10, "bg_04"),
           (20, "bg_03"), (90, "bg_03")]
# The sky over the rooftops, as the sky theme has it (sky.py) but drawn the anime way: the stars of the city
# chosen at their real place, the Sun and the Moon. Looking south, 180 degrees across the picture. Height:
# the horizon is behind the roofs (HORIZON of the picture's height); above CLEAR the sky is open everywhere.
HORIZON, ZENITH_AT, CLEAR = 0.34, 0.01, 0.29
ZENITH_ALT = 62.0                          # the height at the picture's top: as the sky theme (sky.py)
# The share of the city's windows lit, by the hour (local): (hour, share). Each window keeps its own rhythm and habit
# (Anime.window_level), so the share is reached one window at a time.
WINDOW_SHARE = [(0, 0.3), (1.5, 0.16), (4, 0.08), (5.5, 0.2), (6.5, 0.32), (8, 0.15), (16, 0.2), (17.5, 0.55),
                (20, 0.78), (22, 0.66), (24, 0.3)]
WINDOW_FADE = 40.0                         # seconds a window takes to light or to go dark
LAMP = (0.80, 0.42)                        # where the room's lamp light comes from, as fractions of the picture
LAYER_TINT = {"evening": (255, 206, 186, 255), "night": (96, 108, 160, 255)}   # the cat after day
HEAD = {8: (0.60, 0.22), 9: (0.59, 0.20), 10: (0.60, 0.22), 11: (0.60, 0.22)}   # the girl's face in poses 8 to 11
# Where the corner faces were cut from the room's picture (tools/anime_prep.py FACE and FACE_G08): their evening
# and night are that part of the room relit
FACE_BOX = {"g08face": (0.46, 0.07, 0.76, 0.406), "face_08": (0.47, 0.11, 0.71, 0.39),
            "face_09": (0.47, 0.09, 0.71, 0.37), "face_10": (0.47, 0.11, 0.71, 0.39), "face_11": (0.47, 0.11, 0.71, 0.39)}
HAPPY_GAP = 30.0            # seconds between two of her laughs in a lesson (a part learned comes in any time)
CUTIN_SIZE = (200, 125)                    # the card in the corner: her face
HANDS_SIZE = (248, 155)                    # and her hands on the keys, larger: the fingers were too small to follow
CUTIN_IN, CUTIN_OUT = 0.28, 0.22           # seconds the corner face slides and fades in, and out

# The girl's feelings: (seconds from the start, MIDI note), on the device's piano
MOTIFS = {"happy": [(0, 76), (0.09, 79), (0.18, 84)],
          "sparkle": [(0, 96), (0.07, 100), (0.14, 103)],
          "surprised": [(0, 84), (0.06, 91)],
          "oops": [(0, 77), (0.17, 76)],
          "think": [(0, 74), (0.2, 79)],
          "dots": [(0, 72), (0.24, 72), (0.48, 72)],
          "sting": [(0, 72), (0, 79), (0, 84), (0.26, 88)],
          "start": [(0, 60), (0, 67), (0.13, 72), (0.26, 76)]}
FX_HOLD = 0.32

TEXT = {
    "prev": ("Previously", "בפרקים הקודמים"),
    "parts": ("Parts 1 to {n}", "חלקים 1 עד {n}"),
    "part1": ("Part 1", "חלק 1"),
    "episode": ("Episode {n}", "פרק {n}"),
    "season": ("Season: {s}", "עונה: {s}"),
    "partOf": ("Part {k} of {n}", "חלק {k} מתוך {n}"),
    "next": ("Next time", "בפרק הבא"),
    "nextEp": ("Episode {n}: part {n} of {t}", "פרק {n}: חלק {n} מתוך {t}"),
    "nextNew1": ("A new note: {k}", "צליל חדש: {k}"), "nextNewN": ("New notes: {k}", "צלילים חדשים: {k}"),
    "nextLeap": ("A big leap", "קפיצה גדולה"), "nextQuick": ("Quicker notes", "תווים מהירים יותר"),
    "nextLong": ("{n} notes", "{n} צלילים"),
    "end": ("The season is over", "סוף העונה"),
    "endSub": ("Every part of {s} is learned", "כל החלקים של {s} נלמדו"),
    "cSeason": ("Season", "עונה"), "cEpisode": ("Episode", "פרק"), "cLearned": ("Parts learned", "חלקים שנלמדו"),
    "cScore": ("Last run", "הריצה האחרונה"), "cTime": ("Time", "זמן"), "cMiss": ("Wrong keys", "קלידים שגויים"),
    "cFixed": ("Parts practiced again", "חלקים שתורגלו שוב"),
    "cDuet": ("Duet", "דואט"), "cDuetV": ("with the band", "עם הליווי"),
    "cKnown": ("Parts you know", "חלקים שאתה כבר יודע"), "cKnownV": ("{k} of {n}", "{k} מתוך {n}"),
    "cKnownH": ("of the whole song", "מכל השיר"),
    "cToday": ("This lesson", "בשיעור הזה"), "cTodayOne": ("Part {k}, new", "חלק {k}, חדש"),
    "cTodayMany": ("Parts {a} to {b}, new", "חלקים {a} עד {b}, חדשים"),
    "cTodayReview": ("Practice of what you know", "תרגול של מה שכבר למדת"),
    "cTodayH": ("tomorrow they come back to be sure they hold", "מחר הם חוזרים, כדי לוודא שהם נשארים בזיכרון"),   # 18.12.2026: "נשמרים" read as "saved"
    "cScoreH": ("of the song played right, all of it at once", "מהשיר נוגן נכון, כולו ברצף"),
    "cMissH": ("keys pressed that were not the next note", "קלידים שנלחצו ולא היו התו הבא"),
    "cFixedH": ("parts that began to fade, played again", "חלקים שהתחילו להישכח ונוגנו שוב"),
    "cEnd": ("End of the episode", "סוף הפרק"),
    "duet": ("Duet", "דואט"),
    "thinkHi": ("That went well", "זה הלך טוב"), "thinkMid": ("Once more tomorrow", "עוד פעם מחר"),
    "thinkLo": ("Slowly, it's coming", "לאט לאט, זה מגיע"),
}


def tr(lang, key, **kw):
    pair = TEXT.get(key, (key, key))
    s = pair[1] if lang == "he" else pair[0]
    return s.format(**kw) if kw else s


def _hex(s):
    return tuple(int(s[i:i + 2], 16) for i in (1, 3, 5))


def _rgba(r, g, b, a):
    return (r, g, b, int(round(255 * a)))


def palette(sun_alt):
    """The colors of the screens over the anime pictures: dark letters on the day's pale pictures, light ones
    from the blue hour on. Panels are see-through, so the picture stays behind every screen."""
    day = sun_alt is None or sun_alt > 1
    if day:
        return {"ink": _hex("#2a2238"), "dim": _rgba(42, 34, 56, 0.8), "panel": _rgba(255, 250, 244, 0.74),
                "sel": _hex("#d0682c"), "gold": _hex("#b8661a"), "bar": _rgba(255, 248, 240, 0.6),
                "key": _rgba(255, 255, 255, 0.96), "black": _hex("#2d2a3a"), "onkey": _hex("#4a4458"),
                "lit": _hex("#e58a3c"), "ok": _hex("#2e8b62"), "line": None}
    return {"ink": (255, 255, 255), "dim": _rgba(255, 255, 255, 0.84), "panel": _rgba(20, 22, 46, 0.64),
            "sel": _hex("#ffc27a"), "gold": _hex("#ffcf8a"), "bar": _rgba(14, 16, 36, 0.5),
            "key": _rgba(255, 255, 255, 0.95), "black": _hex("#26304f"), "onkey": _hex("#3b4766"),
            "lit": _hex("#ffcf8a"), "ok": _hex("#a6f0c6"), "line": None}


# ---------------------------------------------------------------- the hour

def sun_now(app):
    """(altitude, morning) of the Sun over the city chosen; without a city, from the clock (6 to 18 as day)."""
    st = getattr(app, "sky_st", None)
    if st is not None:
        return st.sun.altitude, st.sun.azimuth < 180
    d = app.local()
    h = d.hour + d.minute / 60
    return 60 * math.sin(math.pi * (h - 6) / 12), h < 12


def sky_mix(alt, morning):
    """[(picture, weight)]: one picture, or two blending."""
    keys = MORNING if morning else EVENING
    for (a0, p0), (a1, p1) in zip(keys, keys[1:]):
        if a0 <= alt <= a1:
            if p0 == p1:
                return [(p0, 1.0)]
            w = ease((alt - a0) / (a1 - a0))  # eased: no sudden start or stop of the change
            return [(p0, 1 - w), (p1, w)]
    return [(keys[-1][1] if alt > 0 else keys[0][1], 1.0)]


def period(alt, morning):
    """day, evening or night: the room's pictures and colors."""
    if alt < -6 or (morning and alt < -1):
        return "night"
    if not morning and alt < 10:
        return "evening"
    return "day"


# ---------------------------------------------------------------- the pictures

_FIELDS_LOCK = threading.Lock()      # Pics.field: loaded once, from the main thread or the warm thread


class Pics:
    """The pictures, each scaled once to the screen (and tinted once for an hour) and kept."""

    def __init__(self, pg):
        self.pg = pg
        self.small = {}                   # the layers (cat, manpu, logo): small, kept as loaded
        self.sized = OrderedDict()
        self.paths = {}                   # name -> its file or None, looked up once
        self.warmed = {}                  # made ahead by warm() in its own thread, taken by cover and sized_layer
        self.diff = {}                    # cover key -> (the box where that drawing differs from its pose's base, its
                                          # size) (warm)
        self._warming = None

    def path(self, name):
        """The picture's file, or None. Asked many times a frame (the girl's poses): on a Pi 3 the
        look on the card each time was a sixth of a lesson's frame, so each name is looked up once. The pictures
        come with the install, which restarts the screen."""
        if name in self.paths:
            return self.paths[name]
        found = None
        for ext in (".jpg", ".png"):
            p = DATA / (name + ext)
            if p.exists():
                found = p
                break
        self.paths[name] = found
        return found

    def load(self, name, alpha=False):
        p = self.path(name)
        if p is None:
            return None
        try:
            img = self.pg.image.load(str(p))
        except Exception:
            return None
        try:
            return img.convert_alpha() if alpha else img.convert()
        except Exception:                 # no display mode yet (the tests set one)
            return img

    def layer(self, name):
        if name not in self.small:
            self.small[name] = self.load(name, alpha=True)
        return self.small[name]

    def sized_layer(self, name, w, h, when=None, box=None):
        """A layer scaled to w x h real pixels, kept; in the evening or at night in the room's color. box: the
        part of the room the layer was cut from (a face): then it is relit as the room is, not tinted."""
        key = ("L", name, int(w), int(h), when, box)
        img = self.sized.get(key)
        if img is None:
            img = self.warmed.pop(key, None)
            if img is None:
                img = self._make_layer(name, w, h, when, box)
                if img is None:
                    return None
            self._keep(key, img)
        else:
            self.sized.move_to_end(key)
        return img

    def _make_layer(self, name, w, h, when=None, box=None):
        src = self.layer(name)
        if src is None:
            return None
        img = self.pg.transform.smoothscale(src, (max(1, int(w)), max(1, int(h))))
        lit = self.relit(img, when, box) if box and when in LAYER_TINT else None
        if lit is not None:
            img = lit
        elif when in LAYER_TINT:
            img.fill(LAYER_TINT[when], special_flags=self.pg.BLEND_RGBA_MULT)
        return img

    def cover(self, name, sw, sh, zoom=1.0, tint=None):
        """The picture scaled to cover sw x sh, zoom times more (room for the camera), tinted for an hour."""
        key = (name, sw, sh, round(zoom, 3), tint)
        img = self.sized.get(key)
        if img is not None:
            self.sized.move_to_end(key)
            return img
        img = self.warmed.pop(key, None)
        if img is None:
            img = self._make_cover(name, sw, sh, zoom, tint)
            if img is None:
                return None
        self._keep(key, img)
        return img

    @staticmethod
    def _diff_box(base, img):
        """The box (x0, y0, x1, y1) where img differs from base, both one pose's drawings at the same size; None when
        they are the same or cannot be compared."""
        try:
            import numpy as np
            import pygame
            if base.get_size() != img.get_size():
                return None
            d = np.any(pygame.surfarray.array3d(base) != pygame.surfarray.array3d(img), axis=2)
            xs, ys = np.flatnonzero(d.any(axis=1)), np.flatnonzero(d.any(axis=0))
            if not len(xs):
                return (0, 0, 0, 0)
            return int(xs[0]), int(ys[0]), int(xs[-1]) + 1, int(ys[-1]) + 1
        except Exception:
            return None

    def _make_cover(self, name, sw, sh, zoom=1.0, tint=None):
        src = self.load(name)
        if src is None:
            return None
        iw, ih = src.get_size()
        k = max(sw / iw, sh / ih) * zoom
        img = self.pg.transform.smoothscale(src, (max(sw, int(math.ceil(iw * k))), max(sh, int(math.ceil(ih * k)))))
        if tint:
            img = self.tinted(img, tint)
            if name.startswith(WINDOW_ON):
                self.window(img, tint, sw, sh, zoom)
        return img

    def window(self, img, when, sw, sh, zoom):
        """Pose 7's own evening or night window laid over another pose's relit day drawing (room_window.png,
        tools/anime_prep.py room_window): the sharp sunset and the stars stay in the window in every pose, where
        the relit day window was pale and blurred and jumped between poses (21.11.2026). Nothing without the
        pictures."""
        try:
            pg = self.pg
            src, mask = self.load(f"room_07_{when}"), self.layer("room_window")
            if src is None or mask is None or src.get_size() != mask.get_size():
                return
            size = img.get_size()
            mask = pg.transform.smoothscale(mask, size)
            box = mask.get_bounding_rect()
            if not box.w or not box.h:
                return
            part = pg.Surface(box.size, pg.SRCALPHA)
            part.blit(pg.transform.smoothscale(src, size), (0, 0), box)
            part.blit(mask, (0, 0), box, special_flags=pg.BLEND_RGBA_MULT)
            img.blit(part, box.topleft)
        except Exception:
            pass

    def warm(self, covers=(), layers=(), then=None):
        """The pictures a lesson will need, made ahead in a thread of their own: each of the girl's drawings is
        loaded, scaled and relit for the hour the first time it shows, and on a Pi 3 that first time stopped the
        screen for about half a second, in the middle of the lesson (her first look down, her first laugh). The
        loading, the scaling and the light's arrays run mostly outside Python's lock, on another core; what is made
        waits in `warmed` until cover or sized_layer asks for it. Each drawing over the room is also measured
        against the pose's base drawing (diff), so a blend between two of them covers only where they differ.
        covers: (name, sw, sh, zoom, tint), the base drawing among them; layers: (name, w, h, when, box). then: called
        in the thread at the end with {cover key: picture}."""
        if self._warming is not None and self._warming.is_alive():
            return
        if len(self.warmed) > KEEP:
            self.warmed.clear()

        def ckey(a):
            return a[0], a[1], a[2], round(a[3], 3), a[4]

        def run():
            base = None
            for a in sorted(covers, key=lambda a: not a[0].endswith("_base")):     # the base first, then in order
                key = ckey(a)
                img = self.sized.get(key) or self.warmed.get(key)
                if img is None:
                    try:
                        img = self._make_cover(*a)
                    except Exception:
                        img = None
                    if img is not None and key not in self.sized:
                        self.warmed[key] = img
                if img is None:
                    continue
                if key[0].endswith("_base"):
                    base = img
                if base is not None and key not in self.diff:
                    self.diff[key] = (self._diff_box(base, img), img.get_size())
                if then is not None:
                    try:
                        then(key, img)            # each one ready as soon as it is made: her first blink comes early
                    except Exception:
                        pass
            for a in layers:
                key = ("L", a[0], int(a[1]), int(a[2]), a[3], a[4])
                if key in self.sized or key in self.warmed:
                    continue
                try:
                    img = self._make_layer(*a)
                except Exception:
                    continue
                if img is not None and key not in self.sized:
                    self.warmed[key] = img
        self._warming = threading.Thread(target=run, name="anime_warm", daemon=True)
        self._warming.start()

    def _keep(self, key, img):
        self.sized[key] = img
        while len(self.sized) > KEEP:
            self.sized.popitem(last=False)

    def field(self, when):
        """The evening's or the night's light, learned from pose 7 (tools/relight_fields.py), or None."""
        if not hasattr(self, "_fields"):
            # also asked from Pics.warm's thread: set only once loaded, under a lock, or a second caller meanwhile
            # found it empty and its picture kept the old tint for the session
            with _FIELDS_LOCK:
                if not hasattr(self, "_fields"):
                    fields = {}
                    try:
                        import numpy as np
                        with np.load(DATA / "relight.npz") as f:
                            fields = {k: f[k].astype(np.float32) for k in f.files}
                    except Exception:
                        pass                       # no file or no numpy: the old tint
                    self._fields = fields
        g, o = self._fields.get(f"{when}_gain"), self._fields.get(f"{when}_off")
        return (g, o) if g is not None and o is not None else None

    def relit(self, img, when, box=(0.0, 0.0, 1.0, 1.0)):
        """A day picture of the room as it looks in the evening or at night: each part of it changed the way the
        same part of pose 7 changes between its day and its night (the window goes dark, the lamp lights the bed).
        box: the part of the room the picture is (a face cut from it). None when there is no field."""
        f = self.field(when)
        if f is None:
            return None
        try:
            import numpy as np
            pg = self.pg
            w, h = img.get_size()

            def axis(n, a0, a1, cells):
                g = np.clip((a0 + (np.arange(n) + 0.5) / n * (a1 - a0)) * cells - 0.5, 0, cells - 1)
                i0 = np.floor(g).astype(int)
                return i0, np.minimum(i0 + 1, cells - 1), (g - i0).astype(np.float32)

            def up(F):
                y0, y1, fy = axis(h, box[1], box[3], F.shape[0])
                x0, x1, fx = axis(w, box[0], box[2], F.shape[1])
                rows = F[y0] * (1 - fy)[:, None, None] + F[y1] * fy[:, None, None]
                return rows[:, x0] * (1 - fx)[None, :, None] + rows[:, x1] * fx[None, :, None]

            arr = pg.surfarray.array3d(img).transpose(1, 0, 2).astype(np.float32) / 255.0
            out = np.clip(arr * up(f[0]) + up(f[1]), 0.0, 1.0)
            res = img.copy()
            pg.surfarray.blit_array(res, (out * 255 + 0.5).astype(np.uint8).transpose(1, 0, 2))
            return res
        except Exception:
            return None

    def tinted(self, img, when):
        """Poses 8 to 11 in the evening or at night: relit as pose 7 is (relit), or, without the learned light,
        the room's color and the lamp's warm light on it."""
        pg = self.pg
        lit = self.relit(img, when)
        if lit is not None:
            return lit
        img = img.copy()
        if when == "evening":
            img.fill((255, 214, 192), special_flags=pg.BLEND_RGB_MULT)
            glow = (70, 38, 10)
        else:
            img.fill((112, 122, 178), special_flags=pg.BLEND_RGB_MULT)
            glow = (120, 70, 24)
        try:
            import numpy as np
            w, h = img.get_size()
            ys, xs = np.ogrid[0:h, 0:w]
            d = np.sqrt((xs - LAMP[0] * w) ** 2 + (ys - LAMP[1] * h) ** 2) / (0.6 * w)
            f = np.clip(1 - d, 0, 1) ** 2
            arr = np.dstack([f * c for c in glow]).astype(np.uint8).transpose(1, 0, 2)
            img.blit(pg.surfarray.make_surface(arr), (0, 0), special_flags=pg.BLEND_RGB_ADD)
        except Exception:
            pass                          # no numpy: the color alone
        return img


def alpha_back(img):
    """A surface lent an alpha for one blit gets its own back (21.12.2026, the rest screen's top half black at night):
    on pygame 2 set_alpha(None) also drops a see-through surface's own transparency, so the dusk's shade band, once
    faded in, came out as a solid dark box over the top of the screen from then on, and a glow as a square. A
    see-through surface gets 255 back, a plain one None, as before.
    Told apart by the surface's own alpha channel (25.12.2026): once a plain surface was lent an alpha, pygame 2 puts
    SRCALPHA in its flags too, so it got 255 as well and stayed on SDL's blend, the same pixels at about 45 times the
    time of a copy. The girl's whole-screen drawings were left so after their first blend, and a lesson of the
    8-hour load test fell to 22 frames a second."""
    img.set_alpha(255 if img.get_masks()[3] else None)


def blit_cover(cv, img, fx=0.5, fy=0.5, alpha=None):
    """A covering picture on the whole screen, the part shown chosen by fx, fy (0 left/top to 1 right/bottom)."""
    if img is None:
        return
    sw, sh = cv.surf.get_size()
    iw, ih = img.get_size()
    x, y = -int(round((iw - sw) * fx)), -int(round((ih - sh) * fy))
    if alpha is not None:
        img.set_alpha(int(alpha * 255))
    cv.surf.blit(img, (x, y))
    if alpha is not None:
        alpha_back(img)
    return x, y, iw, ih


def stepped(t):
    """The camera's time: the frame's own. Held to a 1/30 s grid it beat against frames that come a
    little early or late, and the credits rolled in uneven steps (18.11.2026); on twos (1/12 s) every move stepped."""
    return t


def pan(u):
    """Where the scenes' pictures sit: the middle, still. They drifted sideways (0.35 to 0.65 of the picture over a
    shot) and up and down: a few pixels a second moves in steps of a whole pixel, which read as a slow stutter and
    added nothing (18.11.2026). A still picture is also one kept texture on the GPU. u is kept for the callers."""
    return 0.5

TAG_FY = 0.275            # the girl's ending pictures (shot_tag): where the drift up and down used to be halfway


def ease(u):
    u = max(0.0, min(1.0, u))
    return u * u * (3 - 2 * u)


# ---------------------------------------------------------------- the girl, drawn frame by frame

# Pose 8 has its own drawings (g08_* from anime_prep.py): looks, blinks and the happy reaction, each drawn from
# the same picture, so only what moves changes. Timing is counted in frames at 24 fps, as anime is timed.
# A real blink closes in about 75 ms, stays shut 50 to 100 ms and opens over about 150 ms; the drawings are blended
# into each other (Girl.frame), so a blink reads as a lid moving, not as three pictures in a row.
BLINKS = {"normal": [("half", 1), ("closed", 2), ("half", 3)],      # closes fast, opens slower
          "quick": [("half", 1), ("closed", 1), ("half", 2)],
          "long": [("half", 2), ("closed", 6), ("half", 4)],         # after a laugh, or a change of thought
          "soft": [("half", 4)]}                                     # a half blink that does not close
# Her reactions, in frames of 1/24 s. Slower than before (18.11.2026): the laugh, the nod and the joy were over in a
# moment and came straight back to her plain look. Now each comes in, is held long enough to be felt, goes back
# through its in-between, and ends in an afterglow (her soft smile, "relaxed"), not on the plain drawing: she comes
# back to it later, through a blink, as she would.
HAPPY = [("in", 4), ("peak", 5), ("s1", 3), ("s2", 5), ("s3", 4), ("s2", 4), ("s3", 4), ("s2", 4), ("s3", 4),
         ("s1", 3), ("peak", 8), ("in", 8)]        # the laugh lands, the sparkles twinkle (2.3 s), it eases back
HAPPY_PEAK = 4 / 24                        # where the laugh lands: the motif plays here
FADE, FADE_LID = 0.2, 0.035                # seconds a drawing blends into the next: a reaction, a lid
FADE_LOOK = 0.4                            # ... and from one of her quiet looks to another (base, relaxed, down)
QUIET = {"base", "relaxed", "down"}
# a small nod with an encouraging smile, "almost, again", held long enough to be seen, then a soft smile
OOPS = [("oops_in", 6), ("oops_peak", 42), ("oops_in", 8)]
OOPS_PEAK = 6 / 24
# a part learned: joy, her hands clasped in front of her (in-between, held, back)
SURPRISE = [("proud_in", 5), ("proud", 54), ("proud_in", 8)]
THINK = [("think_in", 6), ("think", 36)]   # the finger goes to her chin, her eyes up to the side; held
SURPRISE_PEAK = 5 / 24                     # the motif as her hands meet
AFTERGLOW = 4.5                            # seconds her soft smile stays after a reaction, before her own looks again
# (look, how often, how long it is held in seconds). Mostly her plain look, now and then a soft smile or a look
# down at the keys; the wide eyes and the look aside came for no reason and read as reactions to nothing
LOOKS = [("base", 8, (5.0, 11.0)), ("relaxed", 3, (3.0, 6.0)), ("down", 1, (1.5, 3.0))]


class Girl:
    """Which drawing of pose 8 shows now: she holds a look, blinks at uneven times in four kinds, now and then
    twice, changes her look mostly through a blink and sometimes on a plain cut, and plays the happy reaction.
    No two blinks are timed the same: each hold moves by a frame."""

    def __init__(self, seed=None):
        self.rnd = random.Random(seed)
        self.look, self.look_until = "base", 0.0
        self.seq, self.seq_at = [], 0.0
        self.next_blink = 0.0
        self.shown, self.prev, self.changed = "base", "base", 0.0

    def gap(self):
        """Seconds to the next blink: mostly 2 to 5, now and then a quick one or a long stare (a log-normal, as
        people blink), never two the same."""
        return max(1.2, min(9.0, self.rnd.lognormvariate(math.log(3.4), 0.45)))

    def frame(self, now):
        """(the drawing before, the drawing now, how far the change is from 0 to 1): a change is blended over a
        moment instead of cut, quicker for the lids (FADE_LID) than for a look or a reaction (FADE)."""
        cur = self.drawing(now)
        if cur != self.shown:
            self.prev, self.shown, self.changed = self.shown, cur, now
        lid = {"half", "closed"} & {cur, self.prev}
        quiet = cur in QUIET and self.prev in QUIET
        u = (now - self.changed) / (FADE_LID if lid else FADE_LOOK if quiet else FADE)
        return self.prev, cur, max(0.0, min(1.0, u))

    def _play(self, seq, now, jitter=True):
        self.seq = [(d, (n + (self.rnd.choice((0, 0, 1)) if jitter else 0)) / 24) for d, n in seq]
        self.seq_at = now

    def busy(self, now):
        return bool(self.seq) and now - self.seq_at < sum(d for _, d in self.seq)

    def happy(self, now):
        """The laugh: in-between, peak, the sparkles in and twinkling, back; then a long blink and calm eyes.
        Returns how long it lasts."""
        self._play(HAPPY + [("relaxed", 12)] + BLINKS["long"], now, jitter=False)
        self.look, self.look_until = "relaxed", now + sum(d for _, d in self.seq) + AFTERGLOW
        self.next_blink = self.look_until
        return sum(d for _, d in self.seq)

    def oops(self, now):
        """The small nod, "almost, again": in-between, held, back; then a quick blink and a soft smile."""
        self._play(OOPS + [("relaxed", 10)] + BLINKS["soft"], now, jitter=False)
        self.look, self.look_until = "relaxed", now + sum(d for _, d in self.seq) + AFTERGLOW
        self.next_blink = self.look_until
        return sum(d for _, d in self.seq)

    def surprise(self, now):
        self._play(SURPRISE + [("relaxed", 12)] + BLINKS["long"], now, jitter=False)
        self.look, self.look_until = "relaxed", now + sum(d for _, d in self.seq) + AFTERGLOW
        self.next_blink = self.look_until
        return sum(d for _, d in self.seq)

    def think(self, now, hold=2.0):
        """Thinking: the finger to her chin, her eyes up to the side; held."""
        self._play(THINK, now, jitter=False)
        self.look, self.look_until = "think", now + sum(d for _, d in self.seq) + hold
        self.next_blink = self.look_until
        return sum(d for _, d in self.seq) + hold

    def drawing(self, now):
        if self.seq:
            t = now - self.seq_at
            for d, dur in self.seq:
                if t < dur:
                    return d
                t -= dur
            self.seq = []
        if now >= self.look_until:
            looks = [x for x in LOOKS if x[0] != self.look]
            look, _, (lo, hi) = self.rnd.choices(looks, [w for _, w, _ in looks])[0]
            self.look, self.look_until = look, now + self.rnd.uniform(lo, hi)
            if look != "side" and self.rnd.random() < 0.7:          # most looks change through a blink
                self._play(BLINKS["normal"], now)
                self.next_blink = now + self.gap()
                return self.drawing(now)
        if now >= self.next_blink:
            if self.next_blink:
                kind = self.rnd.choices(["normal", "quick", "long", "soft"], [5, 2, 1, 2])[0]
                seq = list(BLINKS[kind])
                if kind == "normal" and self.rnd.random() < 0.25:   # now and then a double blink
                    seq += [(self.look, 5)] + BLINKS["quick"]
                self._play(seq, now)
            self.next_blink = now + self.gap()
            if self.seq:
                return self.drawing(now)
        return self.look


# ---------------------------------------------------------------- the theme

class Anime:
    def __init__(self, app):
        self.app = app
        self.pics = Pics(app.pg)
        self.fx_due = []                  # (when, "fxon 72") still to send
        self.scene = None                 # a full-screen sequence playing: {"shots", "at", "then"}
        self.cutin = None                 # the face in the corner: {"face", "manpu", "at", "until"}
        self.seen = {"mode": None, "pos": None, "live": 0, "phase": "", "counting": False}
        self.eyecatch = None              # None, "on" or "done" in this lesson
        self.last_oops = 0.0
        self.last_happy = -1e9
        self.ending = None                # the episode's ending: started when the lesson's summary arrives
        self.girl = Girl()
        self.sky_left = 0                 # screen pixels left of this are not sky (her building's wall: balcony.py)
        self.cloud_now = 0.0              # how overcast the sky over her balcony is (weather.py): stars, Moon and Sun fade

    @property
    def balcony(self):
        """Her balcony on the rest screen (balcony.py), made on first use."""
        b = self.__dict__.get("_balcony")
        if b is None:
            from .balcony import Balcony
            b = self._balcony = Balcony(self)
        return b

    @property
    def weather(self):
        """The rest screen's weather and seasons (weather.py), made on first use."""
        w = self.__dict__.get("_weather")
        if w is None:
            from .weather import Weather
            w = self._weather = Weather(self)
        return w

    # ---- the look of a screen
    def look_key(self, scene):
        """What the kept background depends on, apart from the minute and the Sun (App.draw_backdrop)."""
        if scene in ("lesson", "summary"):
            return ("room", self.room_pose(), self.duet())
        return ("roofs",)

    def background(self, cv, scene, live=None):
        """The theme's background for a screen: the room in a lesson, the rooftops anywhere else."""
        alt, morning = sun_now(self.app)
        if scene in ("lesson", "summary"):
            when = period(alt, morning)
            pose = self.room_pose()
            img = self.room(pose, when)
            sw, sh = cv.surf.get_size()
            blit_cover(cv, img, 0.6, 0.35)
            veil = (8, 10, 24, 96 if self.duet() else 132) if when != "day" else (255, 248, 240, 70 if self.duet() else 104)
            with cv.physical():
                cv.rect(cv.vx, cv.vy, cv.vw, cv.vh, veil)
            return
        if self.balcony.usable(alt, morning):
            # her balcony behind every screen, as the rest screen shows it (21.11.2026: the other screens kept the
            # old rooftops); she is on it on the rest screen only
            self.balcony.background(cv, alt, morning, live)
        else:
            self.roofs(cv, alt, morning, live)
        if scene == "rest":
            self.top_shade(cv, alt)
        else:
            dark = alt <= 1
            with cv.physical():
                cv.rect(cv.vx, cv.vy, cv.vw, cv.vh, (8, 10, 24, 120) if dark else (255, 250, 244, 96))

    def room(self, pose, when):
        sw, sh = self.app.cv.surf.get_size()
        if pose == 7:
            return self.pics.cover(f"room_07_{when}", sw, sh)
        return self.pics.cover(f"room_{pose:02d}", sw, sh, tint=None if when == "day" else when)

    def roofs(self, cv, alt, morning, live=None, fx=0.5, zoom=1.0):
        sw, sh = cv.surf.get_size()
        mix = sky_mix(alt, morning)
        box = None
        for i, (name, w) in enumerate(mix):
            img = self.pics.cover(name, sw, sh, zoom)
            box = blit_cover(cv, img, fx, 0.5, None if i == 0 else w) or box
        if box:
            self.windows(cv, box, alt)
            self.sky_over(cv, box, alt, live)
        return box

    # ---- the windows of the city: each lights and goes dark in its own time
    def _windows_data(self):
        """windows.json and the lit windows' pack (tools/anime_prep.py windows), loaded once; None without them."""
        if not hasattr(self, "_win"):
            self._win = None
            try:
                data = json.loads((DATA / "windows.json").read_text(encoding="utf-8"))
                pack = self.pics.layer("windows_lit")
                if pack is not None and data.get("windows"):
                    self._win = (data, pack)
            except Exception:
                pass
        return self._win

    @staticmethod
    def lit_share(hour):
        """How many of the windows are lit at an hour of the night: most in the evening, fewer after midnight, the
        fewest before dawn, some again as people wake."""
        pts = WINDOW_SHARE
        h = hour % 24
        for (h0, v0), (h1, v1) in zip(pts, pts[1:]):
            if h0 <= h <= h1:
                return v0 + (v1 - v0) * (h - h0) / (h1 - h0)
        return pts[0][1]

    def window_level(self, i, secs):
        """0 (dark) to 1 (lit) for window i at secs (local seconds): every window has its own rhythm (a time of 25
        to 75 minutes between two chances to change) and its own habit (lit more or less than the others); when it
        changes it fades over WINDOW_FADE seconds, so the city lights one window at a time, never all at once."""
        h = zlib.crc32(f"win{i}".encode())
        period = 1500 + (h % 3000)
        phase = (h >> 12) % period
        habit = ((h >> 20) % 300) / 1000 - 0.15

        def lit(slot):
            u = zlib.crc32(f"{i}:{slot}".encode()) / 0xFFFFFFFF
            hour = ((slot * period - phase) % 86400) / 3600
            return 1.0 if u < self.lit_share(hour) + habit else 0.0
        slot = int((secs + phase) // period)
        since = (secs + phase) - slot * period
        a, b = lit(slot - 1), lit(slot)
        return b if a == b else a + (b - a) * min(1.0, since / WINDOW_FADE)

    def windows(self, cv, box, alt):
        """The lit windows over the rooftops from the blue hour to the morning (the pictures have every window dark)."""
        vis = max(0.0, min(1.0, (4 - alt) / 8))
        if vis <= 0:
            return
        got = self._windows_data()
        if got is None:
            return
        data, pack = got
        x0, y0, iw, ih = box
        k = iw / data["size"][0]
        key = ("winpack", round(k, 4))
        img = self.pics.sized.get(key)
        if img is None:
            pw, ph = pack.get_size()
            img = self.app.pg.transform.smoothscale(pack, (max(1, round(pw * k)), max(1, round(ph * k))))
            self.pics._keep(key, img)
        try:
            d = self.app.local()
            secs = d.timestamp() + (d.utcoffset().total_seconds() if d.utcoffset() else 0)
        except Exception:
            secs = time.time()
        Rect = self.app.pg.Rect
        for i, (x, y, w, h, px, py, _n) in enumerate(data["windows"]):
            a = vis * self.window_level(i, secs)
            if a <= 0.02:
                continue
            img.set_alpha(int(255 * a))
            cv.surf.blit(img, (int(x0 + x * k), int(y0 + y * k)),
                         Rect(int(px * k), int(py * k), max(1, round(w * k)), max(1, round(h * k))))
        alpha_back(img)

    # ---- the sky over the rooftops: the city's stars, the Sun and the Moon, drawn the anime way
    def proj(self, cv, st, az, alt, box):
        """Where a body at (azimuth, altitude) is over the rooftops, in screen pixels, matching the sky theme
        (sky.Sky.proj): across, the very same place on the screen (looking south, north south of the equator,
        180 degrees from edge to edge); up, the same share of the sky's height (0 to 62 degrees), here from the
        horizon behind the roofs (HORIZON of the picture's height) to the top of the picture."""
        from . import sky as sky_mod
        f = 180 if st.lat >= 0 else 0
        a = ((az - f + 540) % 360) - 180
        x = cv.ox + (sky_mod.W / 2 + a / 180 * sky_mod.W) * cv.scale
        x0, y0, iw, ih = box
        hy, top = y0 + ih * HORIZON, y0 + ih * ZENITH_AT
        return x, hy - (hy - top) * max(-10.0, min(90.0, alt)) / ZENITH_ALT

    def star_list(self, cv, st, box, sun_alt):
        """The stars and planets bright enough for the twilight over the rooftops at box, where they are in sky st:
        (x, y, magnitude, brightness, index, scale) each. Worked out when the rooftops are drawn, and again every
        time the sky is worked out anew (every 2 s), so the stars move with it over the kept layer."""
        x0, y0, iw, ih = box
        sw, _ = cv.surf.get_size()
        clear = y0 + ih * CLEAR
        # left of her building's wall there is no sky (balcony.py); asked again later (App.live_stars) with the box
        # kept, the wall's edge kept with it
        left = self.sky_left or (self.__dict__.get("_sky_box_left", 0) if box == self.__dict__.get("_sky_box") else 0)
        dark = max(0.0, min(1.0, (-3 - sun_alt) / 9))         # the stars come out as the blue hour deepens
        stars = []
        if dark > 0:
            lim = 4 if sun_alt < -18 else 3 if sun_alt < -12 else 2 if sun_alt < -8 else 0.8
            k = max(1.0, cv.scale)
            for az, sa, mag, _name, i in st.stars:
                if mag > lim:
                    continue
                px, py = self.proj(cv, st, az, sa, box)
                if px < left or px > sw or py > clear:
                    continue
                low = min(1.0, (clear - py) / (0.05 * ih))     # fainter just over the roofs, in the city's haze
                b = max(0.15, min(1.0, (lim - mag + 0.6) / 3)) * dark * low * (1 - self.cloud_now)   # behind the clouds
                stars.append((px, py, mag, b, i, k))
            for j, (_pname, paz, pa) in enumerate(getattr(st, "planets", ()) or ()):
                px, py = self.proj(cv, st, paz, pa, box)     # the planets the sky theme shows, as its brightest sparks
                if left <= px <= sw and py <= clear:
                    low = min(1.0, (clear - py) / (0.05 * ih))
                    stars.append((px, py, -1.0, dark * low * (1 - self.cloud_now), 9000 + j, k))
        return stars

    def sky_over(self, cv, box, sun_alt, live):
        """The stars bright enough for the twilight (the sky theme's limits), then the Sun and the Moon. The stars
        go into live (twinkled on every frame by stars_live) when the rooftops are a still layer."""
        st = getattr(self.app, "sky_st", None)
        if st is None:
            return
        x0, y0, iw, ih = box
        sw, _ = cv.surf.get_size()
        clear = y0 + ih * CLEAR
        stars = self.star_list(cv, st, box, sun_alt)
        if stars:
            if live is not None:
                live.extend(stars)
                self._sky_box = box                # for star_list again, as the sky turns (App.live_stars)
                self._sky_box_left = self.sky_left
            else:
                self.stars_live(cv, stars, self.app.t())
        self.sun_draw(cv, st, box, clear)
        self.moon_over(cv, st, box, clear)

    def _sprite(self, kind, r, rgb):
        """A soft round glow or a four-pointed sparkle, r pixels from its middle, made once and kept."""
        key = ("spr", kind, int(r), rgb)
        img = self.pics.small.get(key)
        if img is not None:
            return img
        pg = self.app.pg
        n = int(r) * 2 + 1
        img = pg.Surface((n, n), pg.SRCALPHA)
        try:
            import numpy as np
            ys, xs = np.mgrid[0:n, 0:n] - int(r)
            d = np.sqrt(xs ** 2 + ys ** 2) / max(1.0, r)
            if kind == "spark":                  # a thin cross of light that fades to its tips, round in the middle
                a = np.maximum(np.clip(1 - np.abs(xs) / 1.2, 0, 1) * np.clip(1 - d, 0, 1) ** 1.6,
                               np.clip(1 - np.abs(ys) / 1.2, 0, 1) * np.clip(1 - d, 0, 1) ** 1.6)
                a = np.maximum(a, np.clip(1 - d * 4, 0, 1))
            else:
                a = np.clip(1 - d, 0, 1) ** 2
            arr = pg.surfarray.pixels_alpha(img)
            img.fill(rgb + (0,))
            arr[:] = (a.T * 255).astype(np.uint8)
            del arr
        except Exception:
            pg.draw.circle(img, rgb + (200,), (int(r), int(r)), max(1, int(r // 2)))
        self.pics.small[key] = img
        return img

    # How much a star's light comes and goes: none. The twinkling (30% of its light, a few seconds a beat, the sparkles
    # a pixel bigger and smaller) read as flicker on the screen and wore on the eyes (18.11.2026): the stars hold still,
    # at what was their mean light
    TWINKLE = 0.0
    STEADY = 0.85

    def stars_live(self, cv, stars, t):
        """The stars over the still layer, still (TWINKLE): the bright ones as larger soft points of light,
        the faint ones as small round dots, a little blue or warm by their color."""
        # what does not change from frame to frame is worked out once for the list (a kept layer's stars): each star's
        # rate and phase, its color and, for a dot, its picture and place. The same numbers from the same expressions;
        # on the rest screen this loop was the largest part of the frame's Python
        pre = self.__dict__.get("_stars_pre")
        if pre is None or pre[0] is not stars or pre[1] != len(stars):
            rows = []
            for px, py, mag, b, i, k in stars:
                rgb = (210, 228, 255) if i % 3 == 0 else (255, 244, 222) if i % 3 == 1 else (255, 255, 250)
                rows.append((px, py, mag < 1.6, b, 1.3 + (i % 7) * 0.17, i * 1.7, rgb, (7 - mag * 1.6) * k,
                             round(max(1.5, 2.8 - mag * 0.35) * k)))
            pre = self._stars_pre = (stars, len(stars), rows)
        # Each star's picture at its alpha of this frame is kept (_faded), and all of them go to the screen in one
        # blits() call. Before, every star was 4 calls (set_alpha, get_size, blit, set_alpha again) for some 90 stars
        # a frame at night: on a Pi 3 that loop alone was about a third of the rest screen's frame
        sprite, faded, sin = self._sprite, self._faded, math.sin
        out = []
        for px, py, spark, b, rate, phase, rgb, size, dot in pre[2]:
            tw = self.STEADY + self.TWINKLE * sin(t * rate + phase)
            a = int(255 * max(0.0, min(1.0, b * tw)))
            if a < 8:
                continue
            if spark:
                # a bright star as a larger soft dot, not a cross of light: anime's night skies paint their
                # stars as plain points of light, the bright ones a little bigger (18.11.2026)
                key = ("dot", max(dot + 1, round(size * 0.45)), rgb)
            else:
                key = ("dot", dot, rgb)
            img = faded(key, a)
            if img is None:
                img = sprite(*key)
                img.set_alpha(a)
                w, h = img.get_size()
                cv.surf.blit(img, (int(px - w // 2), int(py - h // 2)))
                alpha_back(img)
                continue
            w, h = img.get_size()
            out.append((img, (int(px - w // 2), int(py - h // 2))))
        if out:
            cv.surf.blits(out, False)

    FADED_MAX = 6000            # pictures of a star at one alpha kept at most (a few hundred bytes each)

    def _faded(self, key, a):
        """The star's picture (_sprite's key) at alpha a, as set_alpha(a) draws it: made once, from then on a plain
        picture with that alpha in its pixels. None when it cannot be made (the usual way is drawn then)."""
        cache = self.__dict__.get("_faded_pics")
        if cache is None:
            cache = self._faded_pics = {}
        k = key + (a,)
        img = cache.get(k)
        if img is not None:
            return img
        src = self._sprite(*key)
        try:
            pg = self.app.pg
            img = src.copy()
            al = pg.surfarray.pixels_alpha(img)
            # SDL blends a per-pixel alpha p under set_alpha(a) as p * a / 255, rounded as (p * a + 255) >> 8
            al[:] = ((al.astype("uint16") * a + 255) >> 8).astype("uint8")
            del al
        except Exception:
            return None
        if len(cache) >= self.FADED_MAX:
            cache.clear()
        cache[k] = img
        return img

    def sun_draw(self, cv, st, box, clear):
        """The Sun where it really is: a wide warm glow and a white core, the way anime paints it. Under the roofs'
        line it is hidden and only its glow shows in the sky over them, warmer and redder as it nears the horizon."""
        alt = st.sun.altitude
        if alt < -4:
            return
        x, y = self.proj(cv, st, st.sun.azimuth, alt, box)
        sw, sh = cv.surf.get_size()
        if x < -200 or x > sw + 200:
            return
        k = max(1.0, cv.scale)
        low = max(0.0, min(1.0, alt / 12))
        warm = (255, int(196 + 40 * low), int(130 + 90 * low))
        fade = max(0.0, min(1.0, (alt + 4) / 4)) * (1 - self.cloud_now)    # behind the clouds (weather.py)
        if fade <= 0.01:
            return
        # 18.12.2026: hidden behind the real skyline of her balcony's picture (weather.json), not cut by a straight line:
        # near sunset the core and the glow were cut flat at the roofs' line and read as half a Sun
        mask = self.skyline_mask(cv)
        if mask is not None:
            pg = cv.pg
            lay = pg.Surface((sw, sh), pg.SRCALPHA)
            lay.fill((0, 0, 0, 0))
            self._sun_parts(lay, x, y, k, warm, fade, True)
            lay.blit(mask, (0, 0), special_flags=pg.BLEND_RGBA_MULT)
            cv.surf.blit(lay, (0, 0))
            return
        left = int(self.sky_left)
        cv.surf.set_clip(cv.pg.Rect(left, 0, sw - left, int(clear + box[3] * 0.04)))
        try:
            self._sun_parts(cv.surf, x, y, k, warm, fade, y < clear)
        finally:
            cv.surf.set_clip(None)

    def _sun_parts(self, surf, x, y, k, warm, fade, core_too):
        """The Sun's glows and core, as they always were."""
        for r, a in ((150, 0.42), (70, 0.55)):
            g = self._sprite("dot", int(r * k), warm)
            g.set_alpha(int(255 * a * fade))
            surf.blit(g, (int(x - g.get_width() // 2), int(y - g.get_height() // 2)))
            alpha_back(g)
        if core_too:
            core = self._sprite("dot", int(20 * k), (255, 252, 240))
            core.set_alpha(int(255 * fade))
            surf.blit(core, (int(x - core.get_width() // 2), int(y - core.get_height() // 2)))
            alpha_back(core)
            self.app.pg.draw.circle(surf, (255, 253, 245, int(255 * min(1.0, fade * 1.2))), (int(x), int(y)), int(9 * k))

    def skyline_mask(self, cv):
        """The sky of her balcony's picture as an alpha mask at the screen's size (weather.py), or None off the balcony."""
        b = self.__dict__.get("_balcony")
        if b is None or getattr(b, "view_k", None) is None or not self.sky_left or not self.weather.ready():
            return None
        w = self.weather
        s, ox, oy = w.frame(b.view_k)
        try:
            return w.masks(cv, s, ox, oy)[1]
        except Exception:
            return None

    MOON_R = 20                 # the Moon's radius on the plan when it is a picture (moon.png)

    def moon_pic(self, cv, phase, r, north):
        """The painted Moon (data/anime/moon.png, a full Moon on a clear ground) in its phase: the lit part as painted,
        the dark part clear (the night sky through it), the terminator soft. Made once for each 2 degrees of phase; None without
        the picture."""
        src = self.pics.layer("moon")
        if src is None:
            return None
        n = int(round(r * 2))
        key = ("moonpic", n, int(phase // 2), north)
        img = self.pics.small.get(key)
        if img is not None:
            return img
        pg = cv.pg
        disc = pg.transform.smoothscale(src, (n, n))
        try:
            import numpy as np
            ys, xs = (np.mgrid[0:n, 0:n] + 0.5 - n / 2) / (n / 2)
            waxing = phase < 180
            side = (1 if waxing else -1) * (-1 if north else 1)
            k = math.cos(math.radians(phase))                  # the terminator's half-width, as moon_draw has it
            half = np.sqrt(np.clip(1 - ys ** 2, 0, 1))
            # lit where the limb's side is past the terminator: a crescent (k > 0) from inside the limb's half, a
            # gibbous Moon (k < 0) from the far half; soft over 4% of the disc
            lit = np.clip((xs * side - k * half) / 0.08 + 0.5, 0, 1)
            light = lit                                        # the dark part is the night sky, as anime paints it
            a = pg.surfarray.pixels_alpha(disc)
            a[:] = (a * light.T).astype(np.uint8)
            del a
            disc.fill(MOON_TINT, special_flags=pg.BLEND_RGB_MULT)
        except Exception:
            pass
        self.pics.small[key] = disc
        return disc

    def moon_over(self, cv, st, box, clear):
        """The Moon in its real phase and place, with a soft blue glow; pale by day, when it is up. Painted
        (moon_pic) when the theme has its picture, drawn as the sky theme's otherwise."""
        from . import sky as sky_mod
        alt = st.moon.altitude
        if alt <= 0:
            return
        x, y = self.proj(cv, st, st.moon.azimuth, alt, box)
        sw, _ = cv.surf.get_size()
        if y > clear or x < self.sky_left + 20 * max(1.0, cv.scale) or x > sw:
            return
        sun = st.sun.altitude
        faint = (0.45 if sun > 6 else 0.45 + 0.55 * min(1.0, (6 - sun) / 10)) * (1 - self.cloud_now)
        if faint <= 0.02:
            return                                         # behind the clouds (weather.py)
        k = max(1.0, cv.scale)
        g = self._sprite("dot", int(46 * k), (200, 215, 255))
        g.set_alpha(int(255 * 0.35 * faint * (st.illum if hasattr(st, "illum") else 1.0)))
        cv.surf.blit(g, (int(x - g.get_width() // 2), int(y - g.get_height() // 2)))
        alpha_back(g)
        pic = self.moon_pic(cv, st.phase, self.MOON_R * k, st.lat < 0)
        if pic is not None:
            pic.set_alpha(int(255 * faint))
            cv.surf.blit(pic, (int(x - pic.get_width() / 2), int(y - pic.get_height() / 2)))
            alpha_back(pic)
            return
        with cv.physical():
            sky_mod.moon_draw(cv, (x - cv.ox) / cv.scale, (y - cv.oy) / cv.scale, 13, st.phase, sun,
                              faint=faint, north=st.lat < 0)


    def top_shade(self, cv, alt):
        """A soft dark band behind the clock and the lines on the rest screen at night; none by day."""
        sw, sh = cv.surf.get_size()
        dark = alt <= 1
        if not dark:
            # by day no band: a white haze over the top of the painted sky (18.12.2026); the dark text reads on the day sky
            return
        # 18.12.2026: it came in at full strength the moment the Sun was down to 1 degree, over a sky still lit: now it
        # deepens with the dusk, from nothing at 1 degree to full at -8
        depth = max(0.0, min(1.0, (1 - alt) / 9))
        if depth < 0.03:
            return
        key = ("shade", sw, sh, dark)
        img = self.pics.sized.get(key)
        if img is None:
            pg = cv.pg
            h = int(sh * 0.42)
            img = pg.Surface((sw, h), pg.SRCALPHA)
            col = (10, 12, 30) if dark else (255, 250, 244)
            top = 150 if dark else 170
            for y in range(h):
                img.fill(col + (int(top * (1 - y / h) ** 1.6),), pg.Rect(0, y, sw, 1))
            self.pics._keep(key, img)
        if depth < 0.97:
            img.set_alpha(int(255 * depth))
            cv.surf.blit(img, (0, 0))
            alpha_back(img)
        else:
            cv.surf.blit(img, (0, 0))

    # ---- the lesson as it goes
    def room_pose(self):
        c = self.cutin
        if c and time.monotonic() < c["until"] and c.get("pose"):
            return c["pose"]
        st = self.app.screen.engine.state if self.app.screen.lesson_on() else {}
        return 7 if (st.get("mode") == "demo" or self.duet()) else 8

    def duet(self):
        st = self.app.screen.engine.state
        return bool(self.app.screen.lesson_on() and str(st.get("phase", "")).endswith("_band"))

    def follow_lesson(self):
        """From App.tick in a lesson: what the engine did since the last look, into the girl's reactions."""
        s = self.app.screen
        st = s.engine.state
        seen = self.seen
        now = time.monotonic()
        mode, pos, phase, counting = st.get("mode"), st.get("pos", 0), str(st.get("phase") or ""), bool(st.get("counting"))
        if seen["mode"] is None:                      # the lesson's first look
            seen.update(mode=mode, pos=pos, phase=phase, counting=counting)
            self.eyecatch = None
            if "_balcony" in self.__dict__:
                self.balcony.release()                # her balcony's drawings: the lesson needs the memory
            self.warm_lesson()
            said = self.addon_event("hello")
            if said:
                self.show_face(said, "happy")
        # she comes in for a part learned, and for a round right at most once in HAPPY_GAP seconds: on every
        # round (5 to a part) she was in the corner all the lesson long
        # 22.12.2026 ("her remarks are random, no fixed rule, the sound and the words apart"): every event goes to the
        # teacher (addon_event), each round and each wrong key, and her rules decide (private/teacher/teacher.py).
        # When she speaks, the face that goes with her line comes with it, and the piano motif is left out under her
        # voice; when she keeps quiet, the faces come as before (a round right at most once in HAPPY_GAP)
        if isinstance(pos, int) and isinstance(seen["pos"], int) and pos > seen["pos"]:
            said = self.addon_event("part")
            self.show_face(said, "surprise")
            self.last_happy = now
        elif mode == "ok" and seen["mode"] != "ok":
            said = self.addon_event("ok")
            if said or now - self.last_happy > HAPPY_GAP:
                self.last_happy = now
                self.show_face(said, "happy")
        # a wrong key: one that is neither the note waited for nor the one just played
        live = st.get("live") or []
        new = [n for i, n in live if i > seen["live"]]
        if live:
            seen["live"] = max(i for i, _ in live)
        midi = st.get("midi") or []
        at = st.get("expect", -1)
        if new and mode == "wait" and isinstance(at, int) and 0 <= at < len(midi):
            ok = {midi[j] % 12 for j in (at - 1, at) if 0 <= j < len(midi) and isinstance(midi[j], int)}
            for _ in range(sum(n % 12 not in ok for n in new)):
                said = self.addon_event("slip")      # each wrong key counts for her rules
                if said or now - self.last_oops > 15:
                    self.last_oops = now
                    self.show_face(said, "oops")     # no motif in the middle of playing: it would cover the keys
        if phase.endswith("_band") and not seen["phase"].endswith("_band"):
            self.react(None, None, None, 1.8, face="hands", label="duet")   # silent: the count-in is sounding
            self.warm_lesson()                         # the room's veil is lighter in the duet: her drawings with it
        # the eyecatch: the breath before the last run with the band, and its count-in; no band, the count-in
        # of the last run
        if self.eyecatch is None and (phase == "final_breath" or (phase == "final" and counting and not st.get("band"))):
            self.eyecatch, self.eyecatch_at = "on", self.app.t()
            self.sound("sting")
        elif self.eyecatch == "on" and not (phase == "final_breath" or counting or self.app.t() - self.eyecatch_at < 1.2):
            self.eyecatch = "done"
        seen.update(mode=mode, pos=pos, phase=phase, counting=counting)

    def lesson_ended(self):
        self.addon_event("bye")
        self.seen = {"mode": None, "pos": None, "live": 0, "phase": "", "counting": False}
        self.cutin = None
        # what warm_lesson made ahead for this lesson and was not shown: about 40 MB at 800x480, kept until the
        # next lesson and through every other screen and theme before (on a 1 GB Pi)
        stock = self.__dict__.get("_veiled_warm") or self.pics.warmed
        self.__dict__.get("_veiled_warm", {}).clear()
        self.pics.warmed.clear()
        if stock:
            try:                      # glibc keeps freed pictures in its heap unless asked (as screen.trim_heap)
                import ctypes
                ctypes.CDLL("libc.so.6").malloc_trim(0)
            except (OSError, AttributeError):
                pass

    def drawn(self):
        """Pose 8 drawn frame by frame is in the data (anime_prep.py with the kit's girl08)."""
        return self.pics.path("g08face_base") is not None

    def addon_event(self, event):
        """What just happened, for the add-ons (20.12.2026: the teacher in private/teacher answers it in Japanese).
        No add-on, nothing: App.addon_call goes over an empty list. Returns what an add-on said ({"face", "secs"}),
        or None when none spoke."""
        call = getattr(self.app, "addon_call", None)
        if call is None:
            return None
        return next((got for got in call("addon_event", event) or [] if isinstance(got, dict)), None)

    def show_face(self, said, face):
        """Her face for an event in the lesson. said: the teacher's line ({"face"}), whose face goes with it and whose
        voice takes the place of the motif; None: the face of the event, with its motif."""
        face = (said or {}).get("face") or face
        quiet = bool(said)
        if face == "surprise":
            self.react_surprise(tell=False, quiet=quiet)
        elif face == "oops":
            self.react_oops(tell=False)
        else:
            self.react_happy(quiet=quiet, tell=False)

    def react_happy(self, quiet=False, tell=True):
        """A round played right: the laugh drawn frame by frame, the motif on the laugh, in the corner.
        quiet: no motif (the game, where the song is playing, or her voice). tell: the add-ons hear of it (the game;
        in a lesson follow_lesson tells them first)."""
        if tell:
            self.addon_event("good")
        if not self.drawn():
            return self.react(10, "sparkle", None if quiet else "happy", 1.4)
        now = time.monotonic()
        secs = self.girl.happy(now)
        self.cutin = {"pose": None, "face": "girl", "manpu": None, "at": now, "until": now + secs + 0.6,
                      "impact": False, "label": None}
        if not quiet:
            self.sound("happy", HAPPY_PEAK)
        self.app.layer_dirty(backdrop=False)

    def react_oops(self, tell=True):
        """A wrong key: the oops drawn frame by frame, in the corner, silent (she does not cover the keys' sound)."""
        if tell:
            self.addon_event("slip")
        if not self.pics.path("g08face_oops_peak"):
            return self.react(11, "drop", None, 1.3)
        now = time.monotonic()
        secs = self.girl.oops(now)
        self.cutin = {"pose": None, "face": "girl", "manpu": None, "at": now, "until": now + secs + 0.4,
                      "impact": False, "label": None}
        self.app.layer_dirty(backdrop=False)

    def react_surprise(self, tell=True, quiet=False):
        """A part learned: the surprise drawn frame by frame, the motif as her eyes open (none under her voice)."""
        if tell:
            self.addon_event("part")
        if not self.pics.path("g08face_proud"):
            return self.react(9, "surprise", None if quiet else "surprised", 1.6, impact=True)
        now = time.monotonic()
        secs = self.girl.surprise(now)
        self.cutin = {"pose": None, "face": "girl", "manpu": None, "at": now, "until": now + secs + 0.4,
                      "impact": False, "label": None}
        if not quiet:
            self.sound("surprised", SURPRISE_PEAK)
        self.app.layer_dirty(backdrop=False)

    def react(self, pose, manpu, motif, secs, impact=False, face=None, label=None):
        now = time.monotonic()
        self.cutin = {"pose": pose, "face": face or (f"face_{pose:02d}" if pose else None), "manpu": manpu,
                      "at": now, "until": now + secs, "impact": impact, "label": label}
        if motif:
            self.sound(motif)
        self.app.layer_dirty(backdrop=False)

    def eyecatch_on(self):
        return self.eyecatch == "on" and self.app.screen.lesson_on()

    # her drawings of pose 8 in the order a lesson usually first needs them: her lids, her looks, her reactions
    GIRL_DRAWINGS = ("half", "closed", "relaxed", "down", "in", "peak", "s1", "s2", "s3", "oops_in", "oops_peak",
                     "proud_in", "proud", "think_in", "think")

    def warm_lesson(self):
        """The girl's drawings of pose 8 for this hour, over the room and in the corner, made ahead (Pics.warm). Only
        in the anime theme: the reactions are followed after a switch to another theme too (App.tick), and the
        drawings made ahead there were about 60 MB for nothing."""
        if not self.drawn() or self.app.theme != "anime":
            return
        cv = self.app.cv
        sw, sh = cv.surf.get_size()
        when = period(*sun_now(self.app))
        tint = None if when == "day" else when
        covers = [("g08_" + n, sw, sh, 1.0, tint) for n in ("base",) + self.GIRL_DRAWINGS if self.pics.path("g08_" + n)]
        covers = covers[:self.fit(cv, len(covers), self.WARM_BYTES)]     # a big screen: the first few only
        (w, h), (hw, hh) = CUTIN_SIZE, HANDS_SIZE
        pw, ph = int(w * cv.scale), int(h * cv.scale)
        box = FACE_BOX["g08face"]
        layers = [("g08face_" + n, pw, ph, when, box) for n in ("base",) + self.GIRL_DRAWINGS
                  if self.pics.path("g08face_" + n)]
        layers += [(n, int(hw * cv.scale), int(hh * cv.scale), tint, None)
                   for n in dict.fromkeys(HANDS_PLAY + (HANDS_LIFT,)) if self.pics.path(n)]
        # her drawings over the room with its veil, as live_room shows them (veiled)
        veil = (8, 10, 24, 96 if self.duet() else 132) if when != "day" else (255, 248, 240, 70 if self.duet() else 104)
        keys = {("g08_" + n, sw, sh, 1.0, tint): self._veiled_key(cv, "g08_" + n, when, veil)
                for n in ("base",) + self.GIRL_DRAWINGS}
        pg, like = self.pics.pg, cv.surf
        ready = self.__dict__.setdefault("_veiled_warm", {})
        have = self.__dict__.setdefault("_veiled", OrderedDict())
        ready.clear()

        def veil_one(ck, img):
            vk = keys.get(ck)
            if vk is not None and vk not in have:
                ready[vk] = self._veil_build(pg, like, img, 0.6, 0.35, veil)
            if vk is not None:
                # her drawing is now kept with the veil (ready, or _veiled): its plain cover need not wait in
                # warmed as well (1.6 MB each); veiled() makes it again from the file only if both are gone
                self.pics.warmed.pop(ck, None)
        self.pics.warm(covers, layers, then=veil_one)

    def cutin_waits(self):
        """A game frame drawn in its band only (App.game_band) when her face comes in: the face waits for the next
        frame, which is drawn whole (the band was worked out before the reaction began), so it is never cut in half
        by the band, and nothing outside the band is put back over the clock or the corner."""
        band = self.app.__dict__.get("_frame_rect")
        return band is not None and band.top > 0

    def draw_cutin(self, cv, left=False):
        """The girl's face in the corner, sliding and fading in, with a symbol popping beside it.
        left: in the corner of the time (the game keeps the song, the tempo and the lives in the other one); on the
        screen that is the left in English and the right in Hebrew."""
        c = self.cutin
        if not c:
            return
        now = time.monotonic()
        if now >= c["until"]:
            self.cutin = None
            self.app.layer_dirty(backdrop=False)
            return
        lang = self.app.lang
        age, rest = now - c["at"], c["until"] - now
        # in and out smoothly: a slide that slows as it lands, and a fade with it (on two steps it jumped)
        come = ease(age / CUTIN_IN) if age < CUTIN_IN else 1.0
        go = ease(rest / CUTIN_OUT) if rest < CUTIN_OUT else 1.0
        show = min(come, go)
        slide = 70 * (1 - show)
        (w, h), y = (HANDS_SIZE if c["face"] == "hands" else CUTIN_SIZE), 8
        # the corner of the time, in a lesson as in the game: the left in English, the right in Hebrew, where the
        # plan mirrors it (as the face has always been placed)
        left = not cv.rtl
        # held, it breathes: a slow rise and fall of a pixel or two, so a reaction held long is never a still
        y += 1.5 * math.sin(age * 2.4)
        x = 8 - slide if left else W - 8 - w + slide
        pw, ph = int(w * cv.scale), int(h * cv.scale)
        when = period(*sun_now(self.app))
        pg = self.app.pg
        prev, a = None, 1.0
        if c["face"] == "hands":
            # one drawing of her hands at every hour, in the room's color for the evening and the night: the three
            # pictures (day, evening, night) were three different drawings, so the hands changed with the hour.
            # Her fingers play, a beat a drawing (hands_frame)
            name, box = self.hands_frame(age, c["until"] - c["at"]), None
        elif c["face"] == "girl":
            p0, p1, a = self.girl.frame(now)              # the drawing of this moment, blended from the one before
            name, prev, box = "g08face_" + p1, "g08face_" + p0, FACE_BOX["g08face"]
        else:
            name, box = c["face"], FACE_BOX.get(c["face"] or "")
        lit = when if box else None                        # her face relit for the hour, as the room is
        if self.cutin_waits():
            return
        with cv.physical():
            px, py = cv.P(x, y)
            if c.get("impact") and age < 2 * STEP:
                img = self.pics.sized_layer("fx_lines", pw, ph)
            elif c["face"] == "hands":
                # her hands on the keys: the picture a little larger than the frame, the frame moving slowly over it,
                # so the still drawing is alive while it is held
                # (it drifted inside its frame before, which read as the page moving, not as playing: still now)
                img = self.pics.sized_layer(name, pw, ph, None if when == "day" else when)
            else:
                img = self.pics.sized_layer(name, pw, ph, lit, box) if name else None
                if img is not None and prev and prev != name and a < 1.0:
                    under = self.pics.sized_layer(prev, pw, ph, lit, box)
                    if under is not None:
                        mix = under.copy()
                        img.set_alpha(int(255 * a))
                        mix.blit(img, (0, 0))
                        alpha_back(img)
                        img = mix
            b = int(4 * cv.scale)
            card = pg.Surface((pw + 2 * b, ph + 2 * b), pg.SRCALPHA)
            card.fill((255, 255, 255))
            if img is not None:
                card.blit(img, (b, b))
            if show < 1.0:
                card.set_alpha(int(255 * show))
            cx, cy = px + pw / 2, py + ph / 2
            cv.surf.blit(card, (int(cx - card.get_width() / 2), int(cy - card.get_height() / 2)))
            if c.get("label"):
                label = tr(lang, c["label"])
                lw = cv.measure(label, 14, True) + 20
                cv.rect(x + w - lw - 6, y + h - 30, lw, 24, (40, 30, 52, 220), r=4)
                cv.text(label, x + w - lw / 2 - 6, y + h - 13, 14, (255, 255, 255), True, "center")
            if c.get("manpu") and age >= STEP:
                big = 1.0 if age >= 3 * STEP else 0.8
                mw, mh = 54 * big, 54 * big
                mx, my = x - mw * 0.55, y + 4
                m = self.pics.sized_layer("manpu_" + c["manpu"], mw * cv.scale, mh * cv.scale)
                if m is not None:
                    ix, iy = cv.P(mx, my)
                    cv.surf.blit(m, (int(ix), int(iy)))

    def draw_eyecatch(self, cv, t):
        """The eyecatch: the still card with the real logo on its empty left side, and lights rising."""
        sw, sh = cv.surf.get_size()
        blit_cover(cv, self.pics.cover("eyecatch", sw, sh), 0.5, 0.5)
        self.logo(cv, 60, 170, 330, 93)
        self.lights(cv, t - getattr(self, "eyecatch_at", t), 18, (255, 236, 200))

    def logo(self, cv, x, y, w, h):
        img = self.pics.layer("logo_light")
        with cv.physical():
            if img is None:
                cv.text("Armonico", x + w / 2, y + h * 0.6, 40, (20, 36, 64), True, "center")
                return
            iw, ih = img.get_size()
            k = min(w / iw, h / ih)
            m = self.pics.sized_layer("logo_light", iw * k * cv.scale, ih * k * cv.scale)
            px, py = cv.P(x + (w - iw * k) / 2, y + (h - ih * k) / 2)
            cv.surf.blit(m, (int(px), int(py)))

    def lights(self, cv, t, n, rgb, top=0.0):
        """Soft points of light drifting up, on twos."""
        t = stepped(max(0.0, t))
        rnd = random.Random(31)
        with cv.physical():
            for i in range(n):
                x0, sp, r, ph = rnd.uniform(0, W), rnd.uniform(14, 34), rnd.uniform(2.5, 6), rnd.uniform(0, 6.28)
                y = H - ((t * sp + rnd.uniform(0, H)) % (H * (1 - top)))
                x = x0 + 10 * math.sin(t * 0.8 + ph)
                a = 0.35 + 0.3 * math.sin(t * 1.7 + ph)
                cv.circle(x, y, r * 2.2, rgb + (int(255 * a * 0.25),))
                cv.circle(x, y, r, rgb + (int(255 * a),))

    # ---- the sound of a feeling
    def sound(self, name, delay=0.0):
        t = time.monotonic() + delay
        for dt, note in MOTIFS.get(name, []):
            self.fx_due += [(t + dt, f"fxon {note}"), (t + dt + FX_HOLD, f"fxoff {note}")]
        self.fx_due.sort()

    def tick(self):
        if self.fx_due:
            now = time.monotonic()
            while self.fx_due and self.fx_due[0][0] <= now:
                _, msg = self.fx_due.pop(0)
                self.app.screen.pub(TOPICS + "/device/note", msg)
        s = self.app.screen
        if s.lesson_on():
            self.follow_lesson()
        elif self.seen["mode"] is not None:
            self.lesson_ended()

    # ---- the episodes
    def episode_of(self, song):
        """(learned, total) of a song, from the engine's overview."""
        for x in self.app.screen.songs() or []:
            if x.get("name") == song:
                return int(x.get("learned", 0) or 0), int(x.get("total", 0) or 0)
        return 0, 0

    def _seen_file(self):
        return Path(os.environ.get("DATA_DIR", "/var/lib/armonico")) / EPISODES_FILE

    def shown(self, song, ep):
        try:
            data = json.loads(self._seen_file().read_text())
        except (OSError, ValueError):
            return False
        return ep in (data.get(song) or [])

    def mark_shown(self, song, ep):
        f = self._seen_file()
        try:
            data = json.loads(f.read_text())
        except (OSError, ValueError):
            data = {}
        eps = set(data.get(song) or [])
        if eps and max(eps) > ep:
            eps = set()                   # the song's progress was reset: its episodes are new again
        eps.add(ep)
        data[song] = sorted(eps)
        try:
            f.write_text(json.dumps(data))
        except OSError:
            pass

    def preroll(self, song):
        """Before every lesson: "previously", the cold open and the opening.
        True when it started (the lesson starts when it ends or is skipped)."""
        if getattr(self, "bypass", False) or self.scene is not None:
            return False
        learned, total = self.episode_of(song)
        if not total:
            return False
        # every lesson opens with it, the same lesson again too, and a song learned to its end (its last episode):
        # it played only the first time a part was learned, so most lessons started without it (18.11.2026).
        # Any key or ✓ skips it, as before
        ep = min(learned + 1, total)
        self.mark_shown(song, ep)
        self.ep_info = {"song": song, "ep": ep, "learned": learned, "total": total}
        shots = []
        b = self.balcony
        if self.app.theme == "anime" and b.usable(*sun_now(self.app)) and b.here():
            # she was playing on her balcony: she goes in to the lesson. A beat of her there, a hard cut to the
            # balcony without her, and the lesson opens in her room (balcony.py door_shot). With the clip of her
            # walking to the door the shot is its length (door_len)
            shots.append({"kind": "door", "dur": b.door_len()})
        if learned:
            shots.append({"kind": "prev", "dur": 3.4})
        shots += [{"kind": "cold_face", "dur": 1.5, "motif": "dots", "manpu": "dots"},
                  {"kind": "impact", "dur": 0.17},
                  {"kind": "cold_hands", "dur": 1.4, "motif": "start"},
                  {"kind": "op_roofs", "dur": 1.9},
                  {"kind": "op_title", "dur": 2.6, "motif": "sparkle"}]
        # her face with its dots (cold_face) and her playing hands (cold_hands) made ahead while "previously" and
        # the cold open show: each drawing scaled the first time it shows stopped a Pi 3's screen for a moment
        sw, sh = self.app.cv.surf.get_size()
        when = self._when()
        tint = None if when == "day" else when
        self.pics.warm([(n, sw, sh, 1.1, tint) for n in dict.fromkeys(HANDS_PLAY + (HANDS_LIFT,))
                        if self.pics.path(n)]
                       + [(n, sw, sh, 1.08, tint) for n in ("close_face_day", "close_face_dots1", "close_face_dots2",
                                                            "close_face_dots3") if self.pics.path(n)])
        self.play(shots, then=lambda: self.start(song))
        return True

    def start(self, song):
        self.bypass = True
        try:
            self.app.screen.start_lesson(song)
        finally:
            self.bypass = False

    def play(self, shots, then=None):
        at = self.app.t()
        for sh in shots:
            sh["at"] = at
            at += sh["dur"]
        self.scene = {"shots": shots, "end": at, "then": then, "fired": set()}
        self.app.layer_dirty()

    def scene_on(self):
        return self.scene is not None

    def skip(self):
        sc, self.scene = self.scene, None
        self.fx_due = [x for x in self.fx_due if x[1].startswith("fxoff")]
        self.app.layer_dirty()
        if sc and sc.get("then"):
            sc["then"]()

    def draw_scene(self, cv, t):
        sc = self.scene
        if t >= sc["end"]:
            self.skip()
            return False
        shot = next(s for s in sc["shots"] if s["at"] <= t < s["at"] + s["dur"]) if any(
            s["at"] <= t < s["at"] + s["dur"] for s in sc["shots"]) else sc["shots"][-1]
        i = sc["shots"].index(shot)
        if i not in sc["fired"]:
            sc["fired"].add(i)
            if shot.get("motif"):
                self.sound(shot["motif"])
        u = (t - shot["at"]) / shot["dur"]
        getattr(self, "shot_" + shot["kind"])(cv, t, stepped(t - shot["at"]), u, shot)
        return True

    # each shot: (cv, t, local time on twos, 0..1 through the shot, the shot)
    def _when(self):
        alt, morning = sun_now(self.app)
        return period(alt, morning)

    EDGE = ((-2, 0), (2, 0), (0, -2), (0, 2), (-1.5, -1.5), (1.5, 1.5), (-1.5, 1.5), (1.5, -1.5))

    def caption(self, cv, text, x, y, size, align="left", color=(255, 255, 255), edge=(30, 22, 40)):
        """A line with a dark edge around it, made once into one picture (canvas.outlined): it was the line drawn 9
        times on every frame, over scenes that move."""
        cv.outlined(text, x, y, size, color, edge, self.EDGE, True, align)

    def shot_door(self, cv, t, lt, u, shot):
        self.balcony.door_shot(cv, u)

    def shot_prev(self, cv, t, lt, u, shot):
        sw, sh = cv.surf.get_size()
        img = self.pics.cover(f"room_07_{self._when()}", sw, sh, 1.18)
        blit_cover(cv, img, pan(u), 0.4)
        with cv.physical():
            cv.rect(cv.vx, cv.vy, cv.vw, cv.vh, (20, 14, 30, 70))
        lang, info = self.app.lang, self.ep_info
        self.caption(cv, tr(lang, "prev") + "…", 40, 92, 34)
        n = info["learned"]
        sub = tr(lang, "parts", n=n) if n > 1 else tr(lang, "part1")
        self.caption(cv, sub, 42, 128, 18)
        for k in range(min(info["total"], 16)):
            cv.rect(42 + k * 26, 146, 20, 7, (255, 207, 138) if k < n else (255, 255, 255, 90), r=3)

    DOTS_AT, DOTS_STEP = 0.5, 0.25      # her thinking dots in the cold open: the first at 0.5 s, then one a beat

    def shot_cold_face(self, cv, t, lt, u, shot):
        sw, sh = cv.surf.get_size()
        # one drawing of her face at every hour, in the room's color for the evening and the night: the day's
        # picture and the evening's and the night's were different drawings (her face in another place), as the
        # hands were. Her thinking dots are drawn in the picture (close_face_dots1 to 3, from one drawing of all
        # three), one more each beat; the dots laid over her from the symbols' sheet were not clean (18.11.2026)
        when = self._when()
        tint = None if when == "day" else when
        n = 0 if lt < self.DOTS_AT else min(3, 1 + int((lt - self.DOTS_AT) / self.DOTS_STEP))
        name = f"close_face_dots{n}" if n and self.pics.path(f"close_face_dots{n}") else "close_face_day"
        blit_cover(cv, self.pics.cover(name, sw, sh, 1.08, tint=tint), 0.5, 0.5)
        if n and name == "close_face_day":
            big = 1.0 if lt >= self.DOTS_AT + 2 * STEP else 0.8
            m = self.pics.sized_layer("manpu_dots", 150 * big * cv.scale, 40 * big * cv.scale)
            with cv.physical():
                px, py = cv.P(W - 250, 70)
                cv.surf.blit(m, (int(px), int(py))) if m is not None else None

    def shot_impact(self, cv, t, lt, u, shot):
        sw, sh = cv.surf.get_size()
        blit_cover(cv, self.pics.cover("fx_lines", sw, sh), 0.5, 0.5)
        if lt < STEP:
            with cv.physical():
                cv.rect(cv.vx, cv.vy, cv.vw, cv.vh, (255, 255, 255, 200))

    def hands_frame(self, age, dur):
        """The drawing of her hands age seconds into a shot of dur seconds: lifted in the first and the last beat,
        and in between a key pressed, at rest, another pressed, at rest (HANDS_PLAY). A drawing that is not there
        is the one at rest."""
        if age < HANDS_BEAT or dur - age < HANDS_BEAT:
            name = HANDS_LIFT
        else:
            name = HANDS_PLAY[int((age - HANDS_BEAT) / HANDS_BEAT) % len(HANDS_PLAY)]
        return name if self.pics.path(name) else "close_hands_day"

    def shot_cold_hands(self, cv, t, lt, u, shot):
        sw, sh = cv.surf.get_size()
        when = self._when()
        name = self.hands_frame(lt, shot["dur"])
        blit_cover(cv, self.pics.cover(name, sw, sh, 1.1, tint=None if when == "day" else when), pan(u), 0.5)

    # the cat's walk in the rooftops' pictures (1280 x 720, all edits of one frame, so the rail is in the same place
    # in each): along the top of the balcony's far rail on the left, from x0 to x1 at y, its feet on the rail; its
    # height there in the picture's pixels
    CAT_RAIL = (40, 280, 421)
    CAT_H = 46

    def shot_op_roofs(self, cv, t, lt, u, shot):
        alt, morning = sun_now(self.app)
        box = self.roofs(cv, alt, morning, fx=pan(u), zoom=1.2)
        # The cat walks along the balcony's rail, a part of the picture: it moves with the picture as the camera
        # pans, at the rail's size. Before, it crossed the screen at a fixed height, over the wires and the houses,
        # far too big; and a curtain hung from the top of the screen, from no door in the picture: it is left out
        # (18.11.2026)
        if not box:
            return
        when = period(alt, morning)
        x, y, iw, ih = box
        k = iw / 1280.0
        x0, x1, ry = self.CAT_RAIL
        name = f"cat_{int(lt / (2 * STEP)) % 2}"
        cat = self.pics.layer(name)
        if cat is None:
            return
        cw, chh = cat.get_size()
        h = self.CAT_H * k
        m = self.pics.sized_layer(name, cw * h / chh, h, None if when == "day" else when)
        if m is None:
            return
        cx = x + (x0 + (x1 - x0) * u) * k
        cv.surf.blit(m, (int(cx - m.get_width() / 2), int(y + ry * k - m.get_height())))

    def shot_op_title(self, cv, t, lt, u, shot):
        sw, sh = cv.surf.get_size()
        blit_cover(cv, self.pics.cover("fx_golden", sw, sh, 1.1), 0.5, pan(u))
        self.lights(cv, lt, 22, (255, 240, 205))
        self.logo(cv, W / 2 - 170, 70, 340, 96)
        info, lang = self.ep_info, self.app.lang
        name = info["song"].replace("_", " ").strip().capitalize()
        if lt >= 3 * STEP:                                    # the title comes in on a cut, not a fade
            self.caption(cv, tr(lang, "episode", n=info["ep"]), W / 2, 248, 46, "center", (255, 255, 255), (120, 60, 20))
            self.caption(cv, tr(lang, "season", s=name), W / 2, 292, 20, "center", (255, 255, 255), (120, 60, 20))
            self.caption(cv, tr(lang, "partOf", k=info["ep"], n=info["total"]), W / 2, 322, 16, "center",
                         (255, 255, 255), (120, 60, 20))

    # ---- the ending: credits, the scene after them, next time
    def start_ending(self, sm):
        """When the lesson's summary arrives: the credits with its numbers, then a short scene, then next time.
        Returns its length in seconds."""
        self.ending = {"sm": dict(sm or {})}
        learned, total = int(sm.get("learned", 0) or 0), int(sm.get("total", 0) or 0)
        shots = [{"kind": "credits", "dur": 12.0}, {"kind": "tag", "dur": 3.0}]   # slow enough to read
        if total:
            # with what the next part brings (the engine's next_part): a preview of it, heard and shown
            shots.append({"kind": "next", "dur": 6.0 if (sm or {}).get("next_part") else 3.0})
        score = sm.get("score")
        good = sm.get("complete") or (score is not None and score >= 85)
        low = score is not None and score < 60
        shots[1]["mood"] = "hi" if good else "lo" if low else "mid"
        shots[1]["motif"] = ((None if self.drawn() else "happy") if good   # drawn: the motif lands on the reaction
                             else (None if self.pics.path("g08_oops_peak") else "oops") if low else "think")
        self.ending.update(learned=learned, total=total, complete=bool(sm.get("complete")))
        self.play(shots, then=None)
        return sum(s["dur"] for s in shots)

    def credit_lines(self):
        """The lesson in numbers, each with a line that says what it means: (label, value, explanation)."""
        sm, lang = self.ending["sm"], self.app.lang
        rows = []
        learned, total = int(sm.get("learned", 0) or 0), int(sm.get("total", 0) or 0)
        new = int(sm.get("new", 0) or 0)
        if total:
            rows.append((tr(lang, "cKnown"), tr(lang, "cKnownV", k=learned, n=total), tr(lang, "cKnownH")))
            if new and learned:
                a, b = learned - new + 1, learned
                today = tr(lang, "cTodayOne", k=b) if a >= b else tr(lang, "cTodayMany", a=a, b=b)
                rows.append((tr(lang, "cToday"), today, tr(lang, "cTodayH")))
            else:
                rows.append((tr(lang, "cToday"), tr(lang, "cTodayReview"), ""))
        if sm.get("score") is not None:
            rows.append((tr(lang, "cScore"), f"{sm['score']}%", tr(lang, "cScoreH")))
        secs = int(sm.get("secs", 0) or 0)
        if secs:
            rows.append((tr(lang, "cTime"), f"{secs // 60}:{secs % 60:02d}", ""))
        miss = sum((sm.get("mistakes") or {}).values() or [0]) if isinstance(sm.get("mistakes"), dict) else 0
        rows.append((tr(lang, "cMiss"), str(miss), tr(lang, "cMissH")))
        if sm.get("fixed"):
            rows.append((tr(lang, "cFixed"), ", ".join(str(x) for x in sm["fixed"]), tr(lang, "cFixedH")))
        if sm.get("band"):
            rows.append((tr(lang, "cDuet"), tr(lang, "cDuetV"), ""))
        return rows

    def shot_credits(self, cv, t, lt, u, shot):
        """The credits: the song's name, then each number in the middle of the screen with what it means under it,
        rolling up slowly over the rooftops."""
        alt, morning = sun_now(self.app)
        self.roofs(cv, alt, morning, fx=pan(1 - u), zoom=1.15)
        with cv.physical():
            cv.rect(cv.vx, cv.vy, cv.vw, cv.vh, (10, 8, 20, 150))
        lang, sm = self.app.lang, self.ending["sm"]
        name = str(sm.get("song", "")).replace("_", " ").strip().capitalize()
        rows = self.credit_lines()
        head, pitch = 150, 96
        total = head + len(rows) * pitch
        # the same whole pixels on every frame (canvas.Roll), near the speed that rolls them all through in the shot.
        # That speed in whole pixels is a little quicker or slower: the roll starts that much lower or higher, so it
        # still ends as the shot does, the last line just gone off the top
        roll = shot.setdefault("roll", Roll())
        want = (H + total) / shot["dur"]
        short = (H + total) - Roll.speed(cv, want) * shot["dur"]
        y0 = H + 10 - short - roll.offset(cv, lt, want)
        cx = W / 2
        gold, white, soft = (255, 214, 150), (255, 255, 255), (226, 222, 240)
        if -60 < y0 < H + 60:
            self.caption(cv, tr(lang, "cEnd"), cx, y0, 16, "center", gold)
        if -60 < y0 + 52 < H + 60:
            self.caption(cv, name, cx, y0 + 52, 36, "center", white)
        with cv.physical():
            if -10 < y0 + 84 < H + 10:
                cv.rect(cx - 60, y0 + 84, 120, 2, gold + (200,))
        for i, (k, v, hint) in enumerate(rows):
            y = y0 + head + i * pitch
            if -80 < y < H + 80:
                self.caption(cv, k, cx, y, 15, "center", gold)
                self.caption(cv, v, cx, y + 32, 26, "center", white)
                if hint:
                    self.caption(cv, hint, cx, y + 56, 13, "center", soft)

    def girl_cover(self, cv, when, zoom, fx, fy, prefix="g08_"):
        """Pose 8 drawn frame by frame over the whole screen, each drawing blended into the next (Girl.frame).
        Returns blit_cover's box."""
        sw, sh = cv.surf.get_size()
        tint = None if when == "day" else when
        p0, p1, a = self.girl.frame(time.monotonic())
        box = blit_cover(cv, self.pics.cover(prefix + (p0 if a < 1.0 else p1), sw, sh, zoom, tint=tint), fx, fy)
        if a < 1.0 and p0 != p1:
            blit_cover(cv, self.pics.cover(prefix + p1, sw, sh, zoom, tint=tint), fx, fy, a)
        return box

    VEILED_BYTES = 26_000_000   # ... and at most this many bytes of them: all 16 at 800x480, 3 at 1920x1080 (8.3 MB each).
    WARM_BYTES = 26_000_000     # her drawings made ahead by warm_lesson, each kept twice (plain and veiled): all 16 at
                                # 800x480, 3 at 1920x1080, where all of them were some 370 MB more than build 168
    VEILED_KEEP = 16       # drawings of pose 8 kept with the room's veil already over them (about 1.5 MB each at 800x480):
                           # her looks, her lids and her reactions in a lesson: all of them (the base and the 15 of
                           # GIRL_DRAWINGS). It was 14 for 16 drawings, so going round her looks always dropped one
                           # that was needed again, and each was made again on the drawing thread, half a second on a
                           # Pi 3: the lesson's drawings stuttered (18.11.2026)

    @staticmethod
    def fit(cv, n, budget):
        """n pictures of the whole screen, or as many as fit in budget bytes (2 at least)."""
        sw, sh = cv.surf.get_size()
        return max(2, min(n, budget // max(1, sw * sh * 4)))

    def _veiled_key(self, cv, name, when, veil, zoom=1.0, fx=0.6, fy=0.35):
        sw, sh = cv.surf.get_size()
        return (name, sw, sh, round(zoom, 3), fx, fy, None if when == "day" else when, tuple(veil),
                cv.surf.get_bitsize(), cv.surf.get_masks(), cv.vx, cv.vy, cv.vw, cv.vh)

    @staticmethod
    def _veil_build(pg, like, img, fx, fy, veil):
        """A drawing over the whole screen and the room's veil over it: blit_cover and the veil as canvas.rect
        blends it over the whole screen (_solid_rect: one color at one alpha), onto a picture of its own. Only
        surfaces: also run in Pics.warm's thread."""
        sw, sh = like.get_size()
        surf = pg.Surface((sw, sh), 0, like)
        iw, ih = img.get_size()
        surf.blit(img, (-int(round((iw - sw) * fx)), -int(round((ih - sh) * fy))))
        v = pg.Surface((sw, sh), 0, like)
        v.fill(tuple(veil[:3]))
        v.set_alpha(veil[3])
        surf.blit(v, (0, 0))
        return surf

    def veiled(self, cv, name, when, veil, zoom=1.0, fx=0.6, fy=0.35, wait=True):
        """A drawing of the girl over the whole screen with the room's veil already on it, made once and kept, or made ahead by warm_lesson. The veil is the same blend of the same color as
        drawn over her before, so the pixels are the same, and each frame of her looks and blinks is one copy of
        the screen instead of a copy, a blend of the whole screen and the room under her for nothing. On a Pi 3 those
        two extra passes over the whole screen were a large part of a lesson's frame."""
        key = self._veiled_key(cv, name, when, veil, zoom, fx, fy)
        kept = self.__dict__.setdefault("_veiled", OrderedDict())
        surf = kept.get(key)
        if surf is not None:
            kept.move_to_end(key)
            return surf
        surf = self.__dict__.setdefault("_veiled_warm", {}).pop(key, None)
        if surf is None and not wait:
            # not made yet: never made on the drawing thread in the middle of a lesson (a frame of half a second on a
            # Pi 3), but made ahead (warm_lesson) and shown from the frame it is ready; until then her plain look
            if time.monotonic() - self.__dict__.get("_warm_asked", -1e9) > 20:     # asked again now and then: an hour
                self._warm_asked = time.monotonic()                                # or the veil may have changed
                try:
                    self.warm_lesson()
                except Exception:
                    pass
            return None
        if surf is None:
            sw, sh = cv.surf.get_size()
            img = self.pics.cover(name, sw, sh, zoom, tint=None if when == "day" else when)
            if img is None:
                return None
            surf = self._veil_build(self.pics.pg, cv.surf, img, fx, fy, veil)
        kept[key] = surf
        while len(kept) > self.fit(cv, self.VEILED_KEEP, self.VEILED_BYTES):
            kept.popitem(last=False)
        return surf

    def live_room_frame(self, scene):
        """The girl's drawings now (Girl.frame) when she is alive over the kept room in this frame, else None."""
        if scene not in ("lesson", "summary") or self.room_pose() != 8 or not self.drawn():
            return None
        p0, p1, a = self.girl.frame(time.monotonic())
        if p1 == "base" and (a >= 1.0 or p0 == "base"):
            return None
        return p0, p1, a

    def live_room(self, cv, scene, fr=None):
        """In a lesson in pose 8, the girl is alive over the kept room: her looks and blinks, and her reactions,
        drawn frame by frame and blended (the room under her was one still picture). Drawn only while she is not on
        her plain look, so most frames add nothing; the veil of the room goes over her as over it. She covers the
        whole screen, so the kept room under her is not copied first (App.draw_backdrop). True when she was drawn."""
        fr = fr or self.live_room_frame(scene)
        if fr is None:
            return False
        p0, p1, a = fr
        when = period(*sun_now(self.app))
        veil = (8, 10, 24, 96 if self.duet() else 132) if when != "day" else (255, 248, 240, 70 if self.duet() else 104)
        first = self.veiled(cv, "g08_" + (p0 if a < 1.0 else p1), when, veil, wait=False)
        if first is None:
            return False
        cv.surf.blit(first, (0, 0))
        if a < 1.0 and p0 != p1:
            second = self.veiled(cv, "g08_" + p1, when, veil, wait=False)
            if second is not None:
                second.set_alpha(int(a * 255))
                box = self.fade_box(cv, when, p0, p1)
                cv.surf.blit(second, box.topleft if box is not None else (0, 0), box)
                alpha_back(second)
        return True

    def fade_box(self, cv, when, p0, p1, zoom=1.0, fx=0.6, fy=0.35):
        """Where two of the girl's drawings over the whole screen can differ (her face, her hands): the blend between
        them is done there alone, the rest of the two pictures being the same pixels. The whole screen when that is
        not known yet (Pics.warm measures it)."""
        sw, sh = cv.surf.get_size()
        tint = None if when == "day" else when
        boxes = []
        for p in (p0, p1):
            key = ("g08_" + p, sw, sh, round(zoom, 3), tint)
            if p == "base":
                continue
            b, size = self.pics.diff.get(key) or (None, None)
            if b is None:
                return None
            boxes.append((b, size))
        if not boxes:
            return None
        iw, ih = boxes[0][1]
        ox, oy = -int(round((iw - sw) * fx)), -int(round((ih - sh) * fy))
        x0 = min(b[0] for b, _ in boxes) + ox
        y0 = min(b[1] for b, _ in boxes) + oy
        x1 = max(b[2] for b, _ in boxes) + ox
        y1 = max(b[3] for b, _ in boxes) + oy
        return self.app.pg.Rect(x0, y0, max(0, x1 - x0), max(0, y1 - y0))

    def shot_tag(self, cv, t, lt, u, shot):
        mood = shot.get("mood", "mid")
        pose = {"hi": 10, "mid": 8, "lo": 11}[mood]
        sw, sh = cv.surf.get_size()
        when = self._when()
        if mood == "mid" and self.pics.path("g08_think"):
            if not shot.get("started"):
                shot["started"] = True
                self.girl.think(time.monotonic(), hold=shot["dur"])
            self.girl_cover(cv, when, 1.12, 0.7, TAG_FY)
            return
        if mood == "lo" and self.pics.path("g08_oops_peak"):
            if not shot.get("started"):
                shot["started"] = True
                self.girl.oops(time.monotonic())
                self.sound("oops", OOPS_PEAK)
            self.girl_cover(cv, when, 1.12, 0.7, TAG_FY)
            return
        if mood == "hi" and self.drawn():
            # the laugh drawn frame by frame, its sparkles drawn in the frames: nothing laid over her
            if not shot.get("started"):
                shot["started"] = True
                self.girl.happy(time.monotonic())
                self.sound("happy", HAPPY_PEAK)
            self.girl_cover(cv, when, 1.12, 0.7, TAG_FY)
            return
        img = self.pics.cover(f"room_{pose:02d}", sw, sh, 1.12, tint=None if when == "day" else when)
        x0, y0, iw, ih = blit_cover(cv, img, 0.7, TAG_FY)
        lang = self.app.lang
        manpu = {"hi": "sparkle", "mid": "bubble", "lo": "drop"}[mood]
        # the face, in plan units: the symbol goes beside the head, never over it
        fx, fy = HEAD[pose]
        hx, hy = (x0 + fx * iw - cv.ox) / cv.scale, (y0 + fy * ih - cv.oy) / cv.scale
        if lt >= 0.4:
            with cv.physical():
                if manpu == "bubble":
                    bx, by = hx - 330, max(16, hy - 120)
                    m = self.pics.sized_layer("manpu_bubble", 250 * cv.scale, 200 * cv.scale)
                    px, py = cv.P(bx, by)
                    if m is not None:
                        cv.surf.blit(m, (int(px), int(py)))
                    line = tr(lang, {"hi": "thinkHi", "mid": "thinkMid", "lo": "thinkLo"}[mood])
                    cv.text(cv.fit(line, 180, 17, True), bx + 125, by + 104, 17, (40, 30, 52), True, "center")
                else:
                    size = 80 if lt >= 0.4 + 2 * STEP else 64
                    m = self.pics.sized_layer("manpu_" + manpu, size * cv.scale, size * cv.scale)
                    px, py = cv.P(hx + 70 if manpu == "drop" else hx - 150, hy - 95)
                    if m is not None:
                        cv.surf.blit(m, (int(px), int(py)))

    NEXT_IN = 0.42            # seconds: the "next time" band sweeps in, quick and eased, then everything holds still

    def shot_next(self, cv, t, lt, u, shot):
        """Next time, as a show's preview card: the rooftops still under a dark veil, a gold band that sweeps across
        once with the words on it, the episode's line under it and a big faint number of the next episode. It was the
        two lines over the rooftops drifting a few pixels a second, which moved in steps and looked like nothing in
        particular (18.11.2026). One quick move reads smooth; then the picture is still."""
        e, lang = self.ending, self.app.lang
        alt, morning = sun_now(self.app)
        self.roofs(cv, alt, morning, fx=0.5, zoom=1.1)
        with cv.physical():
            cv.rect(cv.vx, cv.vy, cv.vw, cv.vh, (10, 8, 20, 120))
        name = str(e["sm"].get("song", "")).replace("_", " ").strip().capitalize()
        if e["complete"] or e["learned"] >= e["total"]:
            self.caption(cv, tr(lang, "end"), W / 2, 220, 40, "center")
            self.caption(cv, tr(lang, "endSub", s=name), W / 2, 262, 18, "center")
            return
        k = ease(min(1.0, lt / self.NEXT_IN))
        dx = -(W + 120) * (1 - k)                  # the band comes in from the start side (it mirrors with the language)
        gold, ink = (255, 196, 120), (34, 22, 30)
        n = e["learned"] + 1
        # the next episode's number, big and faint, on the far side behind everything
        if lt >= self.NEXT_IN * 0.6:
            cv.text(str(n), W - 40, 410, 210, (255, 255, 255, 34), True, "right")
        band = [(dx - 40, 168), (dx + W * 0.78, 150), (dx + W * 0.74, 236), (dx - 40, 254)]
        cv.polygon(band, gold + (240,))
        cv.text(tr(lang, "next") + "…", dx + 48, 218, 40, ink, True)
        if lt >= self.NEXT_IN + 0.15:
            self.caption(cv, tr(lang, "nextEp", n=n, t=e["total"]), 52, 300, 21)
            if name:
                cv.text(cv.fit(name, 520, 16), 54, 330, 16, (226, 222, 240))
        nxt = e["sm"].get("next_part") if isinstance(e["sm"].get("next_part"), dict) else None
        if nxt and nxt.get("notes"):
            self.next_teaser(cv, lt, shot, nxt)

    TEASE = 5                 # the next part's first notes heard and shown in the preview; the rest is a "?"

    def next_teaser(self, cv, lt, shot, nxt):
        """The preview of the next part: its first notes play once, softly, and light one by one in a row that
        rises and falls as the tune does (the device's key numbers on them); the notes after them wait as "?",
        and a line says what is new in it (a note no part before had, a big leap, quicker notes)."""
        lang = self.app.lang
        notes = [int(x) for x in nxt["notes"]]
        steps = [max(0.25, min(0.55, float(x))) for x in (nxt.get("steps") or [0.4] * len(notes))]
        start = self.NEXT_IN + 0.5
        k = min(self.TEASE, len(notes))
        if not shot.get("teased"):
            shot["teased"] = True
            t0 = time.monotonic() + max(0.0, start - lt)
            for i in range(k):
                at = t0 + sum(steps[:i])
                self.fx_due += [(at, f"fxon {notes[i]}"), (at + min(FX_HOLD, steps[i] * 0.9), f"fxoff {notes[i]}")]
            self.fx_due.sort()
        if lt < start - 0.2:
            return
        shown = [i for i in range(min(len(notes), 9))]
        lo, hi = min(notes[:9]), max(notes[:9])
        x0, gap, base = 64, 58, 410
        gold, dim = (255, 196, 120), (255, 255, 255, 70)
        labels = {0: "1", 1: "1#", 2: "2", 3: "2#", 4: "3", 5: "4", 6: "4#", 7: "5", 8: "5#", 9: "6", 10: "6#", 11: "7"}
        now = lt - start
        for i in shown:
            y = base - (0 if hi == lo else 44 * (notes[i] - lo) / (hi - lo))
            x = x0 + i * gap
            if i < k:
                on = now >= sum(steps[:i])
                cv.rect(x, y - 20, 44, 30, gold + ((235 if on else 70),), r=10)
                if on:
                    cv.text(labels[notes[i] % 12], x + 22, y + 1, 16, (34, 22, 30), True, "center")
            else:
                cv.rect(x, y - 20, 44, 30, dim, r=10)
                cv.text("?", x + 22, y + 1, 16, (255, 255, 255, 150), True, "center")
        if now >= sum(steps[:k]) + 0.2:
            bits = []
            new = [labels[p % 12] for p in nxt.get("new") or []]
            if len(new) == 1:
                bits.append(tr(lang, "nextNew1", k=new[0]))
            elif new:
                bits.append(tr(lang, "nextNewN", k=", ".join(new)))
            if int(nxt.get("leap") or 0) >= 5:
                bits.append(tr(lang, "nextLeap"))
            if nxt.get("quick"):
                bits.append(tr(lang, "nextQuick"))
            if not bits and nxt.get("count"):
                bits.append(tr(lang, "nextLong", n=int(nxt["count"])))
            self.caption(cv, cv.fit(" · ".join(bits), 640, 17, True), 52, 456, 17)

