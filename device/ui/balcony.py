"""balcony.py - the anime theme's rest screen: the girl on her balcony, in the place of the house.

The rooftops picture of an hour has a wide version (bg_XX_wide, made in Gemini: the same picture widened to the left
with her balcony, the original part the same pixels). On the rest screen the whole wide picture is shown, fitted to
the screen's width at its bottom, and its sky goes on up to the top of the screen (Balcony.fit, sky_above): the
picture widened, not a band beside it (22.11.2026, "I asked to widen the picture, not to add margins"). Nothing moves in it but her; the hour's pictures blend into each other, slowly. On a screen as wide as
the picture, it covers the screen with the camera turned left to her balcony, as before. An hour without its wide
picture keeps the plain rooftops and the house.

She is a layer of her own over the picture (balcony_prep.py cut her out of the Flow clips), so one set of drawings
serves every hour: in the evening she gets the room's evening color and her side toward the Sun stays lighter. At
evening she goes in through her door at a moment of her own each day (Balcony.evening), and the balcony is empty: her
door lit warm, softly, until her bedtime (night_light.png, drawn into its glass panes), then dark: she is asleep, as
in the opening of the Japanese video.

What she does: the approved Flow clips in their own order and anime timing (balcony.json: a frame and how many
1/24 s it is held), nothing random. A random walk through the clips, moments of her own, keys lit on her keyboard
and a cat at random were tried and turned down (20.11.2026): "jumpy", "random", "flickering"; and keys that light
where her hands do not land are wrong, so no key lights on her keyboard, in the echo game either.
  * she plays, the play clip on twos; after every LOOK_EVERY rounds of it she stops for a moment of her own (IDLE, in
    turn: looks out at the city and the sky), and plays again: a fixed order;
  * a touch, or the echo game won: the wave clip; the echo game lost: the oops clip;
  * a key played on the rest screen: she listens, the part of the listen clip around her closed-eyes smile at the
    clip's own pace (about 3 s). Keys during it make the sway go on (back and forth on the same drawings, slower),
    so she listens as long as you play;
  * many quick touches: the pout (a quick turn, the "boom" held with the mark, the mark
    pulsing on threes, held, a quick way back), and she plays on. No chibi panel after it.
One clip to the next is blended over FADE seconds, so a switch never pops.

The drawings are decoded in a thread of their own, each scaled once to the screen and kept up to a budget (Frames):
the playing loop is about 19 MB at 800x480; a reaction's drawings come in as it plays and give way afterwards.

A see-through drawing given an alpha for a blend gets 255 back, never None: on pygame 2 set_alpha(None) turns the
blending off, and the drawing came out as a black box.
"""
import json
import math
import random
import threading
import time
from collections import OrderedDict

from . import anime as A
from .anime import DATA, alpha_back, blit_cover
from .canvas import H
from .widgets import BAR

ZOOM = 1.0                     # a screen wider than the picture: the picture covers it, its whole height (1.25 read
                               # as a close-up, 21.11.2026)
# the whole picture, all its width (21.11.2026, on the 5" screen: "still not wide, not everything is seen"; at the whole
# height 1200 of its 1679 pixels were shown and the city's right side was cut). The picture is fitted to the screen's
# width at its bottom, and above it its own sky goes on to the top of the screen (sky_above), with the city's stars
SKY_ABOVE_DARK = 70            # how much darker the sky above the picture gets at the top of the screen (of 255)
# where the camera looks, by picture: the top-left of the view in the wide picture's pixels (the demo's CAM)
CAM = {"bg_08": (70, 90), "bg_06": (30, 96), "bg_05": (30, 96), "bg_04": (10, 104), "bg_03": (40, 110),
       "bg_02": (90, 104)}
CAM_MORNING = {"bg_06": (120, 96), "bg_05": (120, 96)}
FADE = 0.16                    # seconds one clip blends into the next
IDLE = ("look", "lean", "dream")   # her moments between the rounds of playing, in this order (a clip not in the data is
                               # skipped). The stretch was taken out (20.11.2026): it read as tired, not happy; the
                               # lean on her keyboard and the eyes-closed dream came in on 21.11.2026
LOOK_EVERY = 2                 # after that many rounds of the play clip she stops and looks out at the sky (the look
                               # clip), then plays again: a fixed order, nothing random
POUT_BOOM = 14 / 24            # seconds from the pout's start to its "boom" (the mark): her line comes with it
# the cat on her front rail (the wide picture's pixels): the rail's top line, from the bottom left of the view (where it
# goes on out of the picture) up to its corner post at x 706. The cat walks on it from the left, past her lap, sits
# right of her keyboard, and goes back the same way. It came from x 790 before, past the corner: on nothing, in the
# air (20.11.2026)
def CAT_RAIL(x):
    return 655 - x * 237 / 700


CAT_SLOPE = math.degrees(math.atan(237 / 700))    # the rail rises to the right: the walking cat leans with it
CAT_FROM, CAT_SIT_AT, CAT_H, CAT_SPEED = -60.0, (560.0, 650.0), 40.0, 45.0
CAT_GAP = (40.0, 140.0)        # seconds between two of its visits
CAT_ON = False                 # off until approved: what came and went at random was "jumpy" (20.11.2026)
DOOR_FADE = 10                                 # rows at the door clip's top that fade in (decode): her hair touches it
BUDGET = 24_000_000            # bytes of her decoded drawings kept (the playing loop and a reaction's start)


def scaled_size(box, w, h, k):
    """A drawing's size on the screen, from where its edges fall there (18.12.2026: "she jumps up and down with the
    piano and the chair as she plays"). The play clip's drawings are cut two ways, a pixel apart at the top
    (y 295 with 383 rows, 296 with 382), the same bottom. Each was scaled by its own size and placed by its own
    top, and on the 800x480 screen the two came out a pixel apart at the bottom: all of her bobbed with the beat
    of the cuts. The size is now from the screen's own pixels of its two edges (round(edge * k)), so an edge the
    drawings share falls on the same pixel in every one of them."""
    if not box:
        return max(1, round(w * k)), max(1, round(h * k))
    x, y = box[0], box[1]
    return max(1, round((x + w) * k) - round(x * k)), max(1, round((y + h) * k) - round(y * k))


class Frames:
    """Her drawings, decoded from balcony/<stem>.jpg and <stem>_a.png, scaled to the screen and kept (LRU, BUDGET).
    get() never waits: a drawing not decoded yet is asked of the thread, and None comes back meanwhile."""

    def __init__(self, pg):
        self.pg = pg
        self.kept = OrderedDict()          # (stem, k, tint) -> surface
        self.bytes = 0
        self.want = []                     # keys asked for, the first first
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.thread = None
        self.gen = 0                       # drop() moves it on: a drawing decoded for the old one is not kept
        self.box_of = lambda stem: None    # (x, y, w, h) of a drawing on the wide picture (Balcony sets it): its size

    def decode(self, stem, k, tint):
        pg = self.pg
        try:
            import numpy as np
            rgb = pg.image.load(str(DATA / "balcony" / f"{stem}.jpg"))
            a = pg.image.load(str(DATA / "balcony" / f"{stem}_a.png"))
            w, h = rgb.get_size()
            img = pg.Surface((w, h), pg.SRCALPHA)
            img.blit(rgb, (0, 0))
            al = pg.surfarray.pixels_alpha(img)
            al[:] = pg.surfarray.array2d(a).astype(np.uint8) if a.get_bytesize() == 1 else \
                pg.surfarray.array3d(a)[:, :, 0]
            if stem.startswith("door_"):
                # standing up, her hair reaches the clip's top edge and was cut flat there: in the rest screen's own
                # framing (17.12.2026, no close framing any more) the top rows fade out instead of ending in a line
                fade = min(DOOR_FADE, h)
                al[:, :fade] = (al[:, :fade] * (np.arange(fade) / fade)[None, :]).astype(np.uint8)
            del al
            img = pg.transform.smoothscale(img, scaled_size(self.box_of(stem), w, h, k))
            if tint:                                   # (r, g, b, side): the hour's color, the Sun's side lighter
                img.fill(tuple(tint[:3]) + (255,), special_flags=pg.BLEND_RGBA_MULT)
                if tint[3]:
                    self.side_light(img, tint[3])
            try:
                img = img.convert_alpha()
            except Exception:
                pass
            return img
        except Exception:
            return None

    def side_light(self, img, side):
        """The side away from the Sun a little darker: side is 1 with the Sun on the right, -1 on the left."""
        try:
            import numpy as np
            w = img.get_width()
            f = np.linspace(0.84, 1.0, w) if side > 0 else np.linspace(1.0, 0.84, w)
            px = self.pg.surfarray.pixels3d(img)
            px[:] = (px * f[:, None, None]).astype(np.uint8)
            del px
        except Exception:
            pass

    def get(self, stem, k, tint, wait=False):
        key = (stem, round(k, 4), tint)
        with self.lock:
            img = self.kept.get(key)
            if img is not None:
                self.kept.move_to_end(key)
                return img
        if wait:
            img = self.decode(stem, k, tint)
            if img is not None:
                self.keep(key, img)
            return img
        self.ask([key])
        return None

    def ask(self, keys):
        with self.lock:
            for key in keys:
                if key not in self.kept and key not in self.want:
                    self.want.append(key)
        if self.thread is None or not self.thread.is_alive():
            self.thread = threading.Thread(target=self.run, name="balcony_frames", daemon=True)
            self.thread.start()
        self.wake.set()

    def keep(self, key, img, gen=None):
        with self.lock:
            if key in self.kept or (gen is not None and gen != self.gen):
                return
            self.kept[key] = img
            self.bytes += img.get_width() * img.get_height() * 4
            while self.bytes > BUDGET and len(self.kept) > 1:
                _, old = self.kept.popitem(last=False)
                self.bytes -= old.get_width() * old.get_height() * 4

    def run(self):
        while True:
            with self.lock:
                key = self.want.pop(0) if self.want else None
                gen = self.gen
            if key is None:
                self.wake.clear()
                if not self.wake.wait(5.0):
                    return                         # nothing asked for a while: the thread ends, ask() starts it again
                continue
            img = self.decode(*key)
            if img is not None:
                self.keep(key, img, gen)

    def drop(self):
        with self.lock:
            self.kept.clear()
            self.want.clear()
            self.bytes = 0
            self.gen += 1


# her color at each hour's picture (multiplied into her drawings; between two pictures, their mix): she was the warm
# evening color over the pink and blue dusk too, warmer than everything around her (20.11.2026)
PIC_TINT = {"bg_03": (255, 255, 255), "bg_02": (255, 238, 216), "bg_04": (255, 206, 186), "bg_05": (208, 190, 222),
            "bg_06": (150, 158, 205), "bg_08": (96, 108, 160)}


class Balcony:
    def __init__(self, anime):
        self.anime = anime
        self.app = anime.app
        self.frames = Frames(self.app.pg)
        self.frames.box_of = self.box_of_stem
        self.seq = None                    # a reaction playing: {"name", "at", "list", "ends", "exit"}
        self.prev = None                   # (stem, box, until) of the drawing it blends from
        self.rnd = random.Random()
        now = time.monotonic()
        self.walk = {"i": 0, "until": now, "rounds": 0, "idle": 0}  # her playing (step)
        self.cat_state = {"ph": "gap", "until": now + self.rnd.uniform(8.0, 25.0)}
        self.view_k = None                 # (k, ox, oy) of the last background: wide pixels to the screen's
        self.shown = None                  # the drawing of the last frame: (stem, box)

    # ---- what there is
    def info(self):
        if not hasattr(self, "_info"):
            self._info = None
            try:
                self._info = json.loads((DATA / "balcony.json").read_text(encoding="utf-8"))
            except Exception:
                pass
        return self._info

    def wide(self, name):
        return self.anime.pics.path(name + "_wide") is not None

    def usable(self, alt, morning):
        """Her balcony can be shown at this hour: every picture of the hour has its wide version, and her drawings
        are there."""
        return self.info() is not None and all(self.wide(n) for n, w in A.sky_mix(alt, morning) if w > 0.001)

    def on(self):
        """The rest screen of the anime theme shows her balcony now, not the house."""
        return self.app.theme == "anime" and self.usable(*A.sun_now(self.app))

    # the evening, a new moment each day (20.11.2026, "whoever catches it, catches it"): she gets up and goes in
    # through her door at a sun height in IN_ALT, before the night; her room's light comes on softly after her, and
    # goes off softly at a minute in BED (local time). Not in a random order of clips: one moment a day, seeded by the date
    IN_ALT = (-5.5, -1.5)                  # degrees, the Sun going down
    BED = (22 * 60 + 30, 23 * 60 + 30)      # minutes after midnight
    # and not before a minute in IN_AT (local time), after the Sun or not (11.12.2026): in winter the Sun is down by
    # 17:00, and from there to her bedtime the balcony stood empty for six hours. Now she stays out into the night,
    # in its colors, and goes in between 20:00 and 21:00; on a summer evening the Sun's moment and this one meet
    IN_AT = (20 * 60, 21 * 60)
    LIGHT_IN, LIGHT_OUT = 2.5, 4.0         # seconds the light takes to come on, and to go off

    def _day(self):
        d = self.app.local().date()
        r = random.Random(d.toordinal() * 7919 + 13)
        return d, r.uniform(*self.IN_ALT), r.randint(*self.BED), r.randint(*self.IN_AT)

    def gone_time(self, alt, in_alt, in_at):
        """Her moment to go in has come: the Sun down to the day's height and the clock past the day's minute."""
        loc = self.app.local()
        return alt <= in_alt and loc.hour * 60 + loc.minute >= in_at

    def going_in(self):
        return self.seq is not None and self.seq["name"] == "door"

    def light_level(self, now=None):
        """How lit her door is, 0 to 1: on after she went in (softly, LIGHT_IN), off from her bedtime (LIGHT_OUT), dark
        after midnight and until she is out again in the morning."""
        if self.info() is None or "night_light" not in self.info():
            return 0.0
        now = time.monotonic() if now is None else now
        loc = self.app.local()
        if loc.hour < 12:
            return 0.0
        _d, _a, bed, _t = self._day()
        past = (loc.hour * 60 + loc.minute - bed) * 60 + loc.second
        lvl = 1.0 if past < 0 else max(0.0, 1.0 - past / self.LIGHT_OUT)
        at = getattr(self, "gone_at", None)
        if at is not None:
            lvl *= max(0.0, min(1.0, (now - at - 0.3) / self.LIGHT_IN))
        return lvl

    def draw_light(self, cv, level=1.0):
        """The lit door over the picture, scaled as the background is (view_k), as lit as level."""
        k = self.view_k[0]
        x, y, w, h = self.info()["night_light"]
        key = (round(k, 4), w, h)
        img = getattr(self, "_light", {}).get(key)
        if img is None:
            try:
                pic = self.app.pg.image.load(str(DATA / "night_light.png")).convert_alpha()
            except Exception:
                return
            img = self.app.pg.transform.smoothscale(pic, (max(1, round(w * k)), max(1, round(h * k))))
            self._light = {key: img}
        sx, sy = self.to_screen(x, y)
        if level < 0.999:
            img.set_alpha(int(255 * level))
        cv.surf.blit(img, (int(sx), int(sy)))
        img.set_alpha(255)                               # 255, never None (see the top of this file)

    def weather_in(self, now):
        """The weather comes (weather.py): she goes in through her door, as in the evening, and is back out when it
        clears (18.12.2026). With the screen elsewhere she is simply in."""
        try:
            wet = self.anime.weather.ready() and self.anime.weather.wet()
        except Exception:
            wet = False
        if wet and not getattr(self, "rained_in", False):
            self.rained_in = True
            if self.shown is not None and not self.going_in() and "door" in self.info().get("holds", {}):
                self.blend_from(now)
                lst = [("door", f, h) for f, h in self.holds("door")]
                self.seq = {"name": "door", "at": now, "list": lst, "ends": now + sum(h for *_x, h in lst) / 24, "exit": None}
        elif not wet and getattr(self, "rained_in", False) and self.anime.weather.now()[1] < 0.15:
            self.rained_in = False
            self.back_at = now                           # she comes back out: faded in (draw_her)

    def here(self):
        """She is out on the balcony: by day, and in the evening and the night until she goes in (IN_AT); not before
        dawn. Not in the weather (weather_in). On the screen she never just vanishes (21.12.2026, "she is gone at once,
        with no door"): when she is drawn and should be in, she goes in through her door first. The clock that jumps
        once the network comes after a start without it (the Pi has no clock of its own) did that."""
        out = self._here()
        if out or self.shown is None or self.going_in() or "door" not in (self.info() or {}).get("holds", {}):
            return out
        now = time.monotonic()
        if now - getattr(self, "_door_auto", -1e9) < 120:
            return out                                   # she went in a moment ago: once
        self._door_auto = now
        self.gone_day = self._day()[0]
        self.blend_from(now)
        lst = [("door", f, h) for f, h in self.holds("door")]
        self.seq = {"name": "door", "at": now, "list": lst, "ends": now + sum(h for *_x, h in lst) / 24, "exit": None}
        return True

    def _here(self):
        if getattr(self, "rained_in", False) and not self.going_in():
            return False
        alt, morning = A.sun_now(self.app)
        if morning:
            return A.period(alt, morning) != "night"
        if self.going_in():
            return True
        if self.app.local().hour < 12:
            return False                                 # after midnight on a day she never went in on screen
        day = self._day()[0]
        return getattr(self, "gone_day", None) != day

    def evening(self, now):
        """The evening's moment: she goes in through the door when the Sun is down to the day's height. On the screen
        it is the door clip, framed close; with the screen elsewhere she is simply in, her light already on."""
        alt, morning = A.sun_now(self.app)
        if morning or self.going_in() or self.app.local().hour < 12:
            return
        day, in_alt, _bed, in_at = self._day()
        if not self.gone_time(alt, in_alt, in_at) or getattr(self, "gone_day", None) == day:
            return
        self.gone_day = day
        if self.shown is None or "door" not in self.info().get("holds", {}):
            self.gone_at = None
            return
        self.blend_from(now)
        lst = [("door", f, h) for f, h in self.holds("door")]
        self.seq = {"name": "door", "at": now, "list": lst, "ends": now + sum(h for *_x, h in lst) / 24, "exit": None}

    # ---- the background
    def camera(self, mix, morning):
        x = y = 0.0
        for name, w in mix:
            cx, cy = (CAM_MORNING if morning else {}).get(name, CAM.get(name, CAM["bg_03"]))
            x, y = x + cx * w, y + cy * w
        return x, y


    def fit(self, sw, sh):
        """The picture's height when all its width is on the screen, or None on a screen as wide as the picture or
        wider (there it covers the screen, as before)."""
        WW, WH = self.info()["wide"]
        ph = int(round(sw * WH / WW))
        return ph if ph < sh - 8 else None

    def sky_above(self, name, img, sw, top):
        """The picture's sky gone on up over it, to the top of the screen: its top row, smoothed across, stretched
        up, and a little darker toward the top as a sky is. Made once for a picture and a size, and kept."""
        key = ("sky_above", name, sw, top)
        ext = self.anime.pics.sized.get(key)
        if ext is None:
            pg = self.anime.app.pg
            iw = img.get_width()
            wall = max(0, min(iw - 2, int(round(self.info().get("orig_at", 399) * iw / self.info()["wide"][0]))))
            edge = self.wall_edge(img, wall)
            ext = pg.Surface((sw, top))
            sky_x = self.wall_above(ext, img, edge, top) if edge else 0
            # 21.12.2026 ("half of it is black, a band of the sky theme"): the sky above was the top row smoothed into one
            # colour, a flat band over the painted picture. Now it is the picture's own sky, its top part mirrored up
            # over the seam (the same row meets itself there, so there is no line) and stretched a little: painted
            # clouds and stars that go on, fading into the row's colour only near the top of the screen
            if iw - sky_x >= 2:
                row = img.subsurface((sky_x, 0, iw - sky_x, 2)).copy()
                ext.blit(pg.transform.smoothscale(pg.transform.smoothscale(row, (10, 1)), (iw - sky_x, top)), (sky_x, 0))
                band_h = max(2, min(img.get_height() // 3, top))
                band = pg.transform.flip(img.subsurface((sky_x, 0, iw - sky_x, band_h)), False, True)
                band = pg.transform.smoothscale(band, (iw - sky_x, top))
                ext.blit(band, (sky_x, 0))
                # 18.12.2026: the row's light and dark patches went up the whole height as columns, lighter and darker
                # stripes down the sky by the clock. Going up it turns into the row's one colour: the patches stay only
                # where the sky meets the picture, so the seam is still smooth
                try:
                    px = pg.surfarray.array3d(row).reshape(-1, 3)
                    mean = tuple(int(v) for v in px.mean(axis=0))
                except Exception:
                    mean = tuple(pg.transform.average_color(row)[:3])
                fade = pg.Surface((1, top), pg.SRCALPHA)
                for y in range(top):
                    u = 1 - y / max(1, top - 1)               # 1 at the top of the screen, 0 at the picture
                    fade.set_at((0, y), tuple(mean) + (int(255 * 0.85 * max(0.0, (u - 0.35) / 0.65) ** 1.4),))
                ext.blit(pg.transform.scale(fade, (iw - sky_x, top)), (sky_x, 0))
            shade = pg.Surface((1, top), pg.SRCALPHA)
            for y in range(top):
                shade.set_at((0, y), (0, 0, 0, int(SKY_ABOVE_DARK * (1 - y / max(1, top - 1)) ** 1.5)))
            ext.blit(pg.transform.scale(shade, (sw, top)), (0, 0))
            self.anime.pics._keep(key, ext)
        return ext

    WALL_ROWS = 6       # the picture's top rows the wall above it is taken from (their median, column by column)
    WALL_BLEND = 14     # rows at the bottom of the wall above where its texture comes in, so there is no seam

    def wall_above(self, ext, img, edge, top):
        """Her building's wall gone up over the picture (18.12.2026): smooth and even across, its dark outline a
        straight line in the very columns it has on the picture, and the picture's own texture faded in over the
        last rows. Before, the top row was smoothed across with the outline in it: the line came out 3 pixels wide,
        2 to the right of the picture's, a step at the seam, and the wall's stripes went up with it. Returns where
        the sky starts."""
        pg = self.anime.app.pg
        try:
            import numpy as np
            rows = min(self.WALL_ROWS, img.get_height())
            src = pg.surfarray.array3d(img.subsurface((0, 0, edge + 3, rows))).astype(np.float32)
        except Exception:
            row = img.subsurface((0, 0, edge + 2, 2)).copy()        # no numpy: the wall smoothed as one row
            ext.blit(pg.transform.smoothscale(pg.transform.smoothscale(row, (max(2, edge // 24), 1)), (edge + 2, top)), (0, 0))
            return edge + 2
        col = np.median(src, axis=1)                    # (x, rgb): each column as it stands at the picture's top
        a = max(1, edge - 1)                            # the wall, up to the outline's soft first column
        w = max(3, a // 6) | 1                          # wide enough that no stripe of the texture is left
        pad = np.pad(col[:a], ((w // 2, w // 2), (0, 0)), mode="edge")
        k = np.ones(w, np.float32) / w
        smooth = np.stack([np.convolve(pad[:, c], k, mode="valid") for c in range(3)], axis=1)
        line = np.concatenate([smooth, col[a:edge + 2]])  # the outline's columns kept as they are: sharp
        n = len(line)
        out = np.repeat(line[:, None, :], top, axis=1)
        b = min(self.WALL_BLEND, top)
        if b:
            t = (np.arange(b, dtype=np.float32) / b)[None, :, None]
            out[:a, top - b:, :] = out[:a, top - b:, :] * (1 - t) + src[:a, 0:1, :] * t
        pg.surfarray.blit_array(ext.subsurface((0, 0, n, top)), np.clip(out, 0, 255).astype(np.uint8))
        return n

    @staticmethod
    def wall_edge(img, wall):
        """The first column of her building's dark outline on the picture's top rows. orig_at is where the original
        picture starts, about 24 pixels right of the wall's edge: those 24 pixels of sky went up with the wall,
        smoothed, as a blurred band over the night sky (17.12.2026). The edge is the strongest step in brightness
        in the last quarter before orig_at, and the outline the darkest column beside it."""
        if wall < 8:
            return wall
        try:
            import numpy as np
            import pygame
            row = pygame.surfarray.array3d(img.subsurface((0, 0, wall + 1, 2))).mean(axis=(1, 2))
        except Exception:
            return wall
        lo = wall * 3 // 4
        d = np.abs(np.diff(row[lo:wall + 1]))
        if not len(d) or d.max() < 30:
            return wall                                  # no clear edge: as before
        k = lo + int(np.argmax(d))                      # the step: into the outline, or out of it on a bright sky
        near = row[max(0, k - 1):k + 3]
        return min(wall, max(0, k - 1) + int(np.argmin(near)))   # the outline's darkest column beside it

    def place_fitted(self, cv, name, img, sw, sh, alpha=None):
        """A wide picture with all its width on the screen, at the bottom, its sky above it (sky_above). Returns
        its box."""
        iw, ih = img.get_size()
        top = max(0, sh - ih)
        parts = [(img, (0, top))]
        if top > 0:
            try:
                parts.insert(0, (self.sky_above(name, img, sw, top), (0, 0)))
            except Exception as e:
                # 21.12.2026 ("half of it is black"): whatever failed here left the screen's own dark fill over the top
                # half. The picture's top row stretched up is drawn instead, and the reason goes to session.log once
                if not getattr(self, "_sky_warned", False):
                    self._sky_warned = True
                    import traceback
                    print(f"Balcony: the sky above the picture failed: {e}\n" + traceback.format_exc(), flush=True)
                pg = self.anime.app.pg
                parts.insert(0, (pg.transform.smoothscale(img.subsurface((0, 0, iw, 2)), (sw, top)), (0, 0)))
        for surf, at in parts:
            if alpha is not None:
                surf.set_alpha(int(alpha * 255))
            cv.surf.blit(surf, at)
            if alpha is not None:
                alpha_back(surf)                      # 255 to a see-through one (see the top of this file)
        return (0, top, iw, ih)

    def background(self, cv, alt, morning, live):
        """The wide pictures of the hour, blended, with the camera on her balcony; the city's windows and its sky over
        the original part only (the wall of her building is to its left). Returns the original part's box."""
        sw, sh = cv.surf.get_size()
        mix = A.sky_mix(alt, morning)
        cx, cy = self.camera(mix, morning)
        zoom = ZOOM
        WW, WH = self.info()["wide"]
        box = None
        mix = [(n, w) for n, w in mix if w > 0.001] or mix
        ph = self.fit(sw, sh)
        for i, (name, w) in enumerate(mix):
            if ph is not None:                        # all its width, at the bottom, its sky above it
                img = self.anime.pics.cover(name + "_wide", sw, ph, 1.0)
                if img is None:
                    continue
                box = self.place_fitted(cv, name + "_wide", img, sw, sh, w if i else None)
                continue
            img = self.anime.pics.cover(name + "_wide", sw, sh, zoom)
            if img is None:
                continue
            iw, ih = img.get_size()
            k = iw / WW
            fx = cx * k / max(1, iw - sw)
            fy = cy * k / max(1, ih - sh)
            box = blit_cover(cv, img, max(0.0, min(1.0, fx)), max(0.0, min(1.0, fy)), None if i == 0 else w) or box
            at_f = (max(0.0, min(1.0, fx)), max(0.0, min(1.0, fy)))
        if box is None:
            return None
        try:
            self.weather_over(cv, box, mix, ph, zoom, locals().get("at_f"))
        except Exception as e:                       # the weather never stops the background (18.12.2026)
            if not getattr(self, "_wx_said", False):
                self._wx_said = True
                import traceback
                print(f"Weather: the background's weather failed: {e}\n" + traceback.format_exc(), flush=True)
        x0, y0, iw, ih = box
        k = iw / WW
        self.view_k = (k, x0, y0)
        at = self.info().get("orig_at", 399)
        orig = (x0 + at * k, y0, 1280 * k, ih)
        self.anime.windows(cv, orig, alt)
        self.anime.sky_left = orig[0]
        sky_box = orig
        if y0 > 0:
            # the sky above the picture is the same sky: the horizon stays where the picture has it, and the
            # zenith goes up to the top of the screen, so the stars and the Moon go on over the sky above
            hy = y0 + ih * A.HORIZON
            full = hy / (A.HORIZON - A.ZENITH_AT)
            sky_box = (orig[0], hy - A.HORIZON * full, orig[2], full)
        self.anime.cloud_now = self.anime.weather.cloud() if self.anime.weather.ready() else 0.0
        try:
            self.anime.sky_over(cv, sky_box, alt, live)
        finally:
            self.anime.sky_left = 0
            self.anime.cloud_now = 0.0
        return orig

    def weather_over(self, cv, box, mix, ph, zoom, at_f):
        """The weather and the season over the hour's pictures (weather.py, 18.12.2026): the rainy picture as the clouds
        come, at the hour's light, then the season's light and spring's haze. In the kept layer: drawn again each minute."""
        wx = self.anime.weather
        if not wx.ready():
            return
        sw, sh = cv.surf.get_size()
        cloud = wx.cloud()
        if cloud > 0.005:
            pics = self.anime.pics
            # the hour's light: the hour's pictures' mean colour against the day's (bg_03), channel by channel
            means = [(wx.mean(pics.cover(n + "_wide", 96, 41, 1.0)), w) for n, w in mix if pics.cover(n + "_wide", 96, 41, 1.0) is not None]
            day = wx.mean(pics.cover("bg_03_wide", 96, 41, 1.0)) if pics.cover("bg_03_wide", 96, 41, 1.0) is not None else None
            if means and day:
                tot = sum(w for _m, w in means) or 1.0
                light = [sum(m[i] * w for m, w in means) / tot / day[i] for i in range(3)]
                if ph is not None:
                    src = pics.cover("rain_wide", sw, ph, 1.0)
                    if src is not None:
                        img = wx.rainy_picture(src, light)
                        if img is None:
                            return
                        # the sky above it is made from the graded picture: kept per light (sky_above keeps by name)
                        tag = "rain_wide@" + "_".join(str(int(v * 32)) for v in light)
                        self.place_fitted(cv, tag, img, sw, sh, cloud)
                else:
                    src = pics.cover("rain_wide", sw, sh, zoom)
                    if src is not None:
                        img = wx.rainy_picture(src, light)
                        if img is not None:
                            blit_cover(cv, img, *(at_f or (0.5, 0.5)), cloud)
        wx.grade(cv, box)

    def to_screen(self, x, y):
        k, ox, oy = self.view_k
        return ox + x * k, oy + y * k

    # ---- what she does
    def holds(self, name):
        return self.info()["holds"][name]

    def has(self, clip, f):
        return str(f) in self.info()["clips"].get(clip, {})

    def build(self, kind):
        """The drawings of a reaction, [(clip, frame, hold)], and the drawing of the playing it goes back to: the
        approved clips in their own order and timing, nothing random."""
        if kind == "pout":
            return [("pout", f, h) for f, h in self.holds("pout")], "pout:0"
        if kind == "oops":
            return [("oops", f, h) for f, h in self.holds("oops")], "oops:190"
        if kind == "listen":
            return [("listen", f, h) for f, h in self.holds("listen")], "listen:130"
        if kind in IDLE:
            return [(kind, f, h) for f, h in self.holds(kind)], kind + (":238" if kind == "dream" else ":190")
        return [("wave", f, h) for f, h in self.holds("wave")], "wave:190"

    def react(self, kind, now=None):
        """A reaction ("wave" or "pout") from now, unless one is playing. The pout cuts into a wave: the first of 5
        quick touches starts the wave (8 seconds), and the pout of the fifth never came (20.11.2026). True when it
        starts."""
        if self.info() is None or not self.here():
            return False
        now = time.monotonic() if now is None else now
        s = self.seq
        if s is not None and now < s["ends"] and not (kind == "pout" and s["name"] != "pout") and s["name"] not in IDLE:
            return False                               # (a touch cuts into her moments of her own)
        self.blend_from(now)
        lst, exit_ = self.build(kind)
        self.seq = {"name": kind, "at": now, "list": lst, "ends": now + sum(h for *_x, h in lst) / 24,
                    "exit": exit_}
        k = self.view_k[0] if self.view_k else 1.0
        self.frames.ask([(self.stem(c, f), round(k, 4), self.tint()) for c, f, _h in lst[:40]])
        return True

    def touch(self, got):
        """A touch on her, as the house took it (Character.touch): "spin" (many quick touches) is the pout, a touch of
        its own the wave."""
        if got == "spin":
            return self.react("pout")
        if got in ("talk", "laugh"):
            return self.react("wave")
        return False

    SWAY = (84, 112)                       # the listen clip's sway, her eyes closed (balcony_prep.py HOLDS)

    def heard(self, now=None):
        """A key played on the rest screen (talk_key, not an answer in the echo game): she stops and listens, once
        its drawings are in the data (20.11.2026). While she listens, a key makes the sway go on: one more sway
        back and forth (on threes, slower than the clip) before the way back, when less than a second of swaying is left. A reaction on keeps going;
        her moments of her own give way. True when she starts or sways on."""
        info = self.info()
        if info is None or "listen" not in info.get("holds", {}) or not self.here():
            return False
        now = time.monotonic() if now is None else now
        s = self.seq
        if s is None or s["name"] != "listen" or now >= s["ends"]:
            return self.react("listen", now=now)
        lst = s["list"]
        out = next((i for i, (_c, f, _h) in enumerate(lst) if f > self.SWAY[1]), len(lst))
        t = (now - s["at"]) * 24
        if sum(h for _c, _f, h in lst[:out]) - t >= 24:
            return False                                 # a second or more of swaying left
        a, b = self.SWAY
        more = [("listen", f, 3) for f in list(range(b - 2, a - 1, -2)) + list(range(a + 2, b + 1, 2))]
        s["list"] = lst[:out] + more + lst[out:]
        s["ends"] = s["at"] + sum(h for *_x, h in s["list"]) / 24
        k = self.view_k[0] if self.view_k else 1.0
        self.frames.ask([(self.stem("listen", f), round(k, 4), self.tint()) for _c, f, _h in more[:6]])
        return True

    def echo_done(self, won):
        """The echo game over: a wave for a round won. A round lost is not the pout, which is too much for a game
        (20.11.2026): a lighter reaction of its own (the clip "oops") once its drawings are in the data, and until
        then only her line in the bubble."""
        if won:
            self.react("wave")
        elif "oops" in self.info().get("holds", {}):
            self.react("oops")

    def blend_from(self, now):
        if self.shown is not None:
            self.prev = (self.shown[0], self.shown[1], now + FADE)

    def box_of_stem(self, stem):
        """(x, y, w, h) on the wide picture of a drawing by its file's name, or None."""
        boxes = self.__dict__.get("_boxes_by_stem")
        if boxes is None:
            boxes = {}
            for frames in ((self.info() or {}).get("clips") or {}).values():
                for st, box in frames.values():
                    boxes[st] = box
            self._boxes_by_stem = boxes
        return boxes.get(stem)

    def body_hit(self, px, py, pad=0):
        """Is the touch (physical pixels) on her drawing as it was last drawn (20.12.2026: "a touch anywhere set her
        off, only on her")? False when she is not drawn."""
        shown = getattr(self, "shown", None)
        if not shown or self.view_k is None or not self.here():
            return False
        box = shown[1]
        k = self.view_k[0]
        x, y = self.place(box)
        return x - pad <= px <= x + box[2] * k + pad and y - pad <= py <= y + box[3] * k + pad   # pad: talk.rest_touch

    def place(self, box):
        """Where a drawing's top left falls on the screen: the wide picture's origin there and its corner, each
        rounded the way scaled_size rounds its edges, so the drawings meet the background and each other exactly."""
        k, ox, oy = self.view_k
        return int(round(ox)) + round(box[0] * k), int(round(oy)) + round(box[1] * k)

    def stem(self, clip, f):
        return self.info()["clips"][clip][str(f)][0]

    def box(self, clip, f):
        return self.info()["clips"][clip][str(f)][1]

    def tint(self):
        """(r, g, b, side) for her drawings now, or None by day: the color of the hour's pictures, in steps of 8 (a
        blend between two pictures takes half an hour or more: few colors on the way), and the side of the low Sun
        (1: the evening Sun in the west, the right of a view to the south; -1: the morning Sun)."""
        alt, morning = A.sun_now(self.app)
        rgb = [0.0, 0.0, 0.0]
        for name, w in A.sky_mix(alt, morning):
            c = PIC_TINT.get(name, (255, 255, 255))
            rgb = [v + w * q for v, q in zip(rgb, c)]
        rgb = tuple(min(255, int(round(v / 8)) * 8) for v in rgb)
        side = (-1 if morning else 1) if 0 < alt < 14 else 0
        if min(rgb) >= 248 and not side:
            return None
        return rgb + (side,)

    def step(self, now):
        """One drawing on in her playing: the clip in its order, on twos."""
        w = self.walk
        w["i"] = (w["i"] + 1) % len(self.holds("play"))
        w["until"] += 2 / 24
        if w["i"] == 0:
            w["rounds"] += 1

    def current(self, now):
        """(clip, frame) of this moment. A reaction over, the playing goes on from the drawing nearest to its last."""
        s = self.seq
        if s is not None:
            t = (now - s["at"]) * 24
            for c, f, h in s["list"]:
                if t < h:
                    return c, f
                t -= h
            if s["name"] == "door":
                self.seq, self.shown, self.prev = None, None, None    # she went in: the light comes on after her
                self.gone_at = now
                return None, None
            self.blend_from(now)
            self.walk.update(i=self.info().get("exits", {}).get(s["exit"], 0), until=now, rounds=0)
            self.seq = None
        w = self.walk
        if w["until"] < now - 0.5:
            w["until"] = now                       # the screen was away: no catching up
        k = 0
        while now >= w["until"] and k < 12:
            self.step(now)
            k += 1
        if w["rounds"] >= LOOK_EVERY:
            have = [k for k in IDLE if k in self.info()["holds"]]
            if have:
                kind = have[w.get("idle", 0) % len(have)]
                if self.react(kind, now=now):
                    w["idle"] = w.get("idle", 0) + 1
                    return self.current(now)
        return "play", self.holds("play")[w["i"]][0]

    # ---- the cat on her rail
    def cat(self, now):
        """(drawing, x, flipped) of the cat on the front rail now, or None. Now and then it comes up the rail from the
        bottom left, past her, sits right of her keyboard a while (sometimes stands up and looks), and goes back down:
        the cat of the Japanese video, the same drawings (they face right)."""
        c, r = self.cat_state, self.rnd
        if c["ph"] == "gap":
            if now < c["until"]:
                return None
            c.update(ph="in", x=CAT_FROM, at=now, to=r.uniform(*CAT_SIT_AT))
        if c["ph"] == "in":
            c["x"] = CAT_FROM + (now - c["at"]) * CAT_SPEED
            if c["x"] >= c["to"]:
                c.update(ph="sit", x=c["to"], until=now + r.uniform(15, 45), stand=now + r.uniform(5, 12))
            else:
                return f"cat_{int((now - c['at']) * 6) % 2}", c["x"], False
        if c["ph"] == "sit":
            if now >= c["until"]:
                c.update(ph="out", at=now, start=c["x"])
            elif c["stand"] <= now < c["stand"] + 2.5:
                return "cat_2", c["x"], False                # stands up a moment, looks
            else:
                if now >= c["stand"] + 2.5:
                    c["stand"] = now + r.uniform(8, 20)
                return "cat_3", c["x"], False
        if c["ph"] == "out":
            c["x"] = c["start"] - (now - c["at"]) * CAT_SPEED
            if c["x"] <= CAT_FROM:
                c.update(ph="gap", until=now + r.uniform(*CAT_GAP))
                return None
            return f"cat_{int((now - c['at']) * 6) % 2}", c["x"], True
        return None

    def draw_cat(self, cv, now):
        got = self.cat(now)
        if got is None:
            return
        name, x, flip = got
        src = self.anime.pics.layer(name)
        if src is None:
            return
        k = self.view_k[0]
        cw, ch = src.get_size()
        h = CAT_H * k
        when = A.period(*A.sun_now(self.app))
        img = self.anime.pics.sized_layer(name, cw * h / ch, h, None if when == "day" else when)
        if img is None:
            return
        walking = name in ("cat_0", "cat_1")
        key = ("cat", name, img.get_size(), when, flip, walking)
        pic = self.anime.pics.small.get(key)
        if pic is None:
            pic = self.app.pg.transform.flip(img, True, False) if flip else img
            if walking:                                  # its body along the rail; sitting or standing it is upright
                pic = self.app.pg.transform.rotozoom(pic, CAT_SLOPE, 1.0)
            self.anime.pics.small[key] = pic
        fx, fy = self.to_screen(x, CAT_RAIL(x) + 2)      # its feet on the rail's top
        d = img.get_height() / 2
        a = math.radians(CAT_SLOPE if walking else 0.0)
        cx, cy = fx - d * math.sin(a), fy - d * math.cos(a)       # the drawing's middle, turned with it
        cv.surf.blit(pic, (int(cx - pic.get_width() / 2), int(cy - pic.get_height() / 2)))

    # ---- drawing (the rest screen's moving part)
    def head(self):
        """Where the house stood, for the bubble and the touches (Character.last): over her head, as plan units."""
        if self.view_k is None or not self.here():
            return (-9999.0, -9999.0, 1.0)
        cv = self.app.cv
        x, y = self.to_screen(395, 300)                 # her head on the wide picture
        px, py = cv.to_plan(x, y)
        return (px, py + 95 - 8, 1.0)

    def draw(self, cv, t):
        """She over the kept background. False when she is not shown (the night too: the balcony is empty, nothing to
        draw)."""
        if self.view_k is None or self.info() is None:
            return False
        now = time.monotonic()
        sw, sh = cv.surf.get_size()
        hidden = getattr(self.app, "bar_hidden", lambda: False)()
        bottom = sh if hidden else int(cv.oy + (H - BAR) * cv.scale)
        old = cv.surf.get_clip()
        cv.surf.set_clip(self.app.pg.Rect(0, 0, sw, bottom))     # under the buttons, not over them
        try:
            wx = self.anime.weather
            wx.draw_back(cv, t, self.view_k)             # the far rain and snow, the birds: behind her (weather.py)
            self.evening(now)
            self.weather_in(now)
            if self.here():
                # her going in too, in the rest screen's own framing (17.12.2026): it was framed close on the clip,
                # and the picture jumped bigger when she stood up and back after; the top of her hair fades in (DOOR_FADE)
                self.draw_her(cv, t, now)
            else:
                self.shown = None                        # evening and night: she is in, the balcony empty
                lvl = self.light_level(now)
                if lvl > 0:
                    self.draw_light(cv, lvl)
                    self.draw_z(cv, t, notes=lvl)        # she is awake in there, playing: notes out of her lit door
                elif A.sun_now(self.app)[0] < 0:
                    self.draw_z(cv, t)                   # her light is off: she is asleep inside
            if CAT_ON:
                self.draw_cat(cv, now)
            wx.draw_front(cv, t, self.view_k)            # the near rain, the splashes, the near snow, the summer light
            return True
        finally:
            cv.surf.set_clip(old)

    def draw_her(self, cv, t, now):
        clip, f = self.current(now)
        if clip is None:
            return True                                  # she went in just now
        k = self.view_k[0]
        tint = self.tint()
        stem, box = self.stem(clip, f), self.box(clip, f)
        img = self.frames.get(stem, k, tint, wait=self.shown is None)
        if img is None and self.shown is not None:
            stem, box = self.shown                       # not decoded yet: the drawing before holds a moment
            img = self.frames.get(stem, k, tint)
        if img is None:
            return True
        if clip == "play":                               # the drawings that may come next, ahead of time
            lst, w = self.holds("play"), self.walk
            nxt = [(w["i"] + j) % len(lst) for j in (1, 2, 3)]
            self.frames.ask([(self.stem("play", lst[j][0]), round(k, 4), tint) for j in nxt])
        x, y = self.place(box)
        p = self.prev
        if p is not None and now < p[2]:
            under = self.frames.get(p[0], k, tint)
            if under is not None:
                ux, uy = self.place(p[1])
                cv.surf.blit(under, (int(ux), int(uy)))
                img.set_alpha(int(255 * (1 - (p[2] - now) / FADE)))
                cv.surf.blit(img, (int(x), int(y)))
                img.set_alpha(255)
            else:
                cv.surf.blit(img, (int(x), int(y)))
        else:
            self.prev = None
            back = getattr(self, "back_at", None)
            if back is not None and now - back < 0.8:      # back out after the weather: she fades in, no jump
                img.set_alpha(int(255 * max(0.0, (now - back) / 0.8)))
                cv.surf.blit(img, (int(x), int(y)))
                img.set_alpha(255)
            else:
                cv.surf.blit(img, (int(x), int(y)))
        self.shown = (stem, box)
        self.shade_over(cv, img, int(x), int(y))
        return True

    def shade_over(self, cv, img, x, y):
        """The soft band behind the clock (Anime.top_shade) is in the kept layer under her: the same band over her
        too, where she is in it, so she is not brighter than the wall beside her."""
        sw, sh = cv.surf.get_size()
        dark = A.sun_now(self.app)[0] <= 1
        band = self.anime.pics.sized.get(("shade", sw, sh, dark))
        if band is None or y >= band.get_height() or x >= sw or x + img.get_width() <= 0:
            return
        pg = self.app.pg
        r = pg.Rect(x, y, img.get_width(), min(img.get_height(), band.get_height() - y)).clip(band.get_rect())
        if r.w <= 0 or r.h <= 0:
            return
        part = band.subsurface(r).copy()
        her = img.subsurface(pg.Rect(r.x - x, r.y - y, r.w, r.h)).copy()
        her.fill((255, 255, 255, 0), special_flags=pg.BLEND_RGBA_MAX)     # white, her outline as its alpha
        part.blit(her, (0, 0), special_flags=pg.BLEND_RGBA_MULT)          # the band only where she is
        depth = max(0.0, min(1.0, (1 - A.sun_now(self.app)[0]) / 9))       # as deep as the band itself (top_shade)
        if depth < 0.97:
            part.set_alpha(int(255 * depth))
        cv.surf.blit(part, r.topleft)

    DOOR_CUT = 0.42                        # without the clip: the share of the shot she is still there

    def door_len(self):
        """The door shot's length in seconds: the clip of her going to the door and its last drawing, the empty
        balcony, or 1.7 without the clip."""
        if self.info() is None or "door" not in self.info().get("holds", {}):
            return 1.7
        return sum(h for _f, h in self.holds("door")) / 24

    def door_shot(self, cv, u):
        """The door shot, in the rest screen's own framing (17.12.2026: it was framed close, and the picture jumped
        bigger when the shot began); view_k is kept for after it."""
        keep = self.view_k
        try:
            self._door_shot(cv, u)
        finally:
            self.view_k = keep

    def _door_shot(self, cv, u):
        """The beat before a lesson (Anime.preroll): her on the balcony, then she goes in. With the clip "door" she
        gets up with the keyboard and walks to the open door, then a hard cut to the clip's last drawing, the balcony
        without her and her stool left there (Flow closed the door and walked her through the glass, so the clip
        stops at the open door, 20.11.2026). Without
        the clip: her hands on the keys, then the same hard cut. The room's light through the door was tried as a
        warm rectangle drawn in code: it did not sit on the door, and it is left out (20.11.2026)."""
        alt, morning = A.sun_now(self.app)
        has = "door" in self.info().get("holds", {})
        if self.background(cv, alt, morning, None) is None:
            return
        k, tint = self.view_k[0], self.tint()
        if has:
            lst = self.holds("door")
            n = self.door_len() * u * 24                 # frames of 24 a second since the shot began
            at, i = 0, None
            for j, (_f, h) in enumerate(lst):
                if n < at + h:
                    i = j
                    break
                at += h
            if i is None:
                return                                   # the shot is over
            f = lst[i][0]
            self.frames.ask([(self.stem("door", g), round(k, 4), tint) for g, _h in lst[i + 1:i + 4]])
            img = self.frames.get(self.stem("door", f), k, tint, wait=True)
            if img is not None:
                x, y = self.to_screen(*self.box("door", f)[:2])
                cv.surf.blit(img, (int(x), int(y)))
            return
        if u >= self.DOOR_CUT:
            return
        f = self.holds("play")[0][0]
        img = self.frames.get(self.stem("play", f), k, tint, wait=True)
        if img is not None:
            x, y = self.to_screen(*self.box("play", f)[:2])
            cv.surf.blit(img, (int(x), int(y)))

    # ---- the sleep screen (sleep.py)
    SLEEP_DOOR = (180, 300)                # the top of her door's glass on the wide picture: the z's come from here

    Z_EVERY = 6.0                          # seconds a z takes to drift up and fade, as on the sleep screen

    def draw_z(self, cv, t, notes=0.0):
        """After her bedtime the balcony is not just empty (21.11.2026, "there is nothing"): small z's drift up out of
        her dark door with a slow sway, the sleep screen's own (Sleep._door_z), a little brighter. notes: her door lit,
        she is awake inside and plays, so warm ♪ rise the same way, as lit as the door (11.12.2026: the lit door
        alone looked like a still picture)."""
        if self.view_k is None:
            return
        glyph, col = ("♪", (255, 214, 150)) if notes > 0 else ("z", (143, 205, 246))
        fade = notes if notes > 0 else 1.0
        px, py = self.to_screen(*self.SLEEP_DOOR)
        with cv.physical():
            hx, hy = cv.to_plan(px, py)
            for i in range(3):
                p = (t / self.Z_EVERY + i / 3) % 1
                a = p / 0.25 if p < 0.25 else (1 - p) / 0.75
                a = round(a * fade * 5) / 5 * 0.85
                if a <= 0:
                    continue
                sway = 6 * math.sin(p * 2 * math.pi * 1.5 + i)
                cv.text(glyph, hx + 10 + p * 36 + sway, hy - 4 - p * 70, 17 + 4 * i,
                        col + (int(255 * a),), True, "center")

    def sleep_ready(self):
        """The sleep screen can be her balcony at night: the night picture and her drawings are there."""
        return self.info() is not None and self.wide("bg_08")

    def sleep_picture(self, cv):
        """Her balcony at night, as the rest screen shows it after dark (bg_08_wide, its camera), with no one on it
        and her door dark: she is asleep inside. Returns where her door is, in screen pixels. Nothing else, the
        city's windows and its stars are the picture's own."""
        sw, sh = cv.surf.get_size()
        ph = self.fit(sw, sh)
        img = self.anime.pics.cover("bg_08_wide", sw, sh if ph is None else ph, ZOOM if ph is None else 1.0)
        if img is None:
            return None
        WW, _WH = self.info()["wide"]
        iw, ih = img.get_size()
        k = iw / WW
        if ph is not None:                            # as the rest screen: all the width, its sky above it
            x0, y0, _w, _h = self.place_fitted(cv, "bg_08_wide", img, sw, sh)
        else:
            cx, cy = CAM["bg_08"]
            fx = max(0.0, min(1.0, cx * k / max(1, iw - sw)))
            fy = max(0.0, min(1.0, cy * k / max(1, ih - sh)))
            x0, y0, _w, _h = blit_cover(cv, img, fx, fy)
        at = self.info().get("orig_at", 399)
        self.sleep_orig = (x0 + at * k, y0, 1280 * k, ih)      # where the sky of the rest screen is (moon_over)
        return x0 + self.SLEEP_DOOR[0] * k, y0 + self.SLEEP_DOOR[1] * k

    def sleep_moon(self, cv):
        """The Moon on the sleep screen where the rest screen has it (21.11.2026, "the same place, don't change"):
        its real place in the sky over the picture's original part (Anime.moon_over). False when there is no sky
        to place it by; nothing is drawn when it is below the horizon, as on the rest screen."""
        st = getattr(self.app, "sky_st", None)
        orig = getattr(self, "sleep_orig", None)
        if st is None or orig is None:
            return False
        keep = self.anime.sky_left
        self.anime.sky_left = orig[0]
        try:
            self.anime.moon_over(cv, st, orig, orig[1] + orig[3] * A.CLEAR)
        finally:
            self.anime.sky_left = keep
        return True

    def busy(self):
        """A reaction is on: the frame rate stays up."""
        return self.seq is not None and self.seq["name"] not in IDLE and time.monotonic() < self.seq["ends"]

    def release(self):
        """Her drawings out of memory (a lesson needs it, on a 1 GB Pi)."""
        self.frames.drop()
        self.seq, self.prev, self.shown = None, None, None
