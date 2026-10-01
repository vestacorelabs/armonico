"""The anime theme's weather and seasons on the rest screen (18.12.2026, from anime_seasons_demo_v6, approved):
the year as it is in Tokyo, the city in the pictures, month by month.

There are no trees in the picture, so no petals and no leaves: the seasons come through the weather and the light.
  * What falls is the weather the city chosen in Settings really has (Open-Meteo, as on the sleep screen; 20.12.2026),
    not Tokyo's: offline or with no city nothing falls. A change takes half an hour. Clouds come first (the rainy picture fades in over
    the clear one), then the first drops, then the rain, and it eases off the same way. Never a cut from sun to rain.
    Tsuyu (June, early July) is a steady fine rain, a typhoon's (September) heavy, driven by the wind, under a heavier
    sky; snow is rare in winter and falls thin and quiet. Months without weather of their own stay dry.
  * The rainy picture is painted by day: it takes the hour's light from the clear pictures under it, so a rainy night
    is dark and a rainy sunset warm.
  * The season's light is graded by light, as a colourist would (never one flat colour over the picture, which greyed
    the darks and read as a filter): the colour falls where the light falls, strongest on the Sun's side, and the
    shadows keep their depth. Spring gets its haze (kasumi), low over the far city only.
  * What moves: rain in 3 depths, the far ones behind the near things (her building, the balcony, the building on the
    right), splashes and ripples where drops land, drops gathering under the rail; snow; a few birds far away, behind
    the roofs and her wall, swallows in spring and summer; and in high summer soft rays and dust in the light.
  * She goes in when the weather comes (through her door, as in the evening) and is back out when it clears.

The kept layer (App.draw_rest_layer) is drawn again every minute: the pictures, the grade and the haze go there (grade,
rainy_picture). What moves is drawn on every frame over it (draw_back under her, draw_front over her), only while
there is something to draw. ARMONICO_WEATHER=rain|snow|clear[:amount] fixes the weather, to look at it.
"""
import json
import math
import os
import random
import time
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data" / "anime"
WIDE_W = 1679                    # the wide pictures' width (balcony.json "wide"): the frame below is it at 800

# The month's light, as in Tokyo (what falls is the city's own weather, Weather.city_now; a storm there brings more wind
# and a heavier sky). tint/tintA: the season's light; haze: spring's haze; summer: rays and dust in the light; swallows
PLAN = {
    1: {"tint": (196, 216, 255), "tintA": 0.22},
    2: {"tint": (200, 220, 255), "tintA": 0.18},
    3: {"tint": (255, 226, 205), "tintA": 0.16, "haze": 0.16},
    4: {"tint": (255, 214, 214), "tintA": 0.18, "haze": 0.24, "swallows": True},
    5: {"swallows": True},
    6: {},
    7: {"summer": True},
    8: {"summer": True, "swallows": True},
    9: {},
    10: {},
    11: {"tint": (255, 190, 120), "tintA": 0.30},
    12: {"tint": (205, 222, 255), "tintA": 0.16},
}
RAMP = 30 * 60                   # seconds a change takes
# the rain's 3 depths, in the frame's pixels: how many drops, their length, width, speed, light and depth
RAIN = ({"n": 170, "len": 9, "w": 0.7, "v": 560, "a": 0.22, "depth": 0.2},
        {"n": 90, "len": 18, "w": 1.1, "v": 820, "a": 0.32, "depth": 0.6},
        {"n": 22, "len": 46, "w": 2.2, "v": 1250, "a": 0.22, "depth": 1.0})
SUN_AT = (760, -30)              # where the summer rays come from, in the frame (above its top right)


def guarded(fn):
    """A layer of the weather drawn safely (18.12.2026, "the screen froze"): an error in it is written to the log once,
    with its trace, and the layer is skipped from then on; the screen itself never stops for it."""
    import functools
    import traceback

    @functools.wraps(fn)
    def run(self, *a, **kw):
        if fn.__name__ in self.broken:
            return None
        try:
            return fn(self, *a, **kw)
        except Exception:
            self.broken.add(fn.__name__)
            print(f"Weather: {fn.__name__} failed and is off until a restart\n" + traceback.format_exc(), flush=True)
            return None
    return run


def smooth(u):
    u = max(0.0, min(1.0, u))
    return u * u * (3 - 2 * u)


def wind(t):
    """One wind for everything: gusts that come and go."""
    return 0.35 + 0.65 * max(0.0, math.sin(t / 7) * math.sin(t / 3.1 + 1))


class Weather:
    def __init__(self, anime):
        self.anime = anime
        self.app = anime.app
        self._geo = None
        self._seen = (None, None)
        self.drops = [[] for _ in RAIN]
        self.splashes, self.ripples, self.drips, self.flakes, self.settled = [], [], [], [], []
        self.flock, self.next_flock = None, time.monotonic() + 30
        self.motes = [(420 + random.random() * 380, random.random() * 260, random.random() * 6) for _ in range(26)]
        self.last_t = None
        self.drop_light = 1.0
        self._surf = {}
        self.broken = set()           # layers that failed once (guarded): skipped
        self._src, self._asked, self._eased, self.storm = None, -1e9, None, False   # the city's weather (city_now) and its eased amount

    # ---- the geometry of the picture (weather.json)
    def geo(self):
        if self._geo is None:
            try:
                self._geo = json.loads((DATA / "weather.json").read_text(encoding="utf-8"))
            except Exception:
                self._geo = {}
        return self._geo

    def ready(self):
        return bool(self.geo().get("sky")) and (DATA / "rain_wide.jpg").exists()

    # ---- the weather now
    def plan(self, month=None):
        return PLAN.get(month or self.app.local().month, {})

    # what falls, from the weather the city chosen in Settings really has now (20.12.2026: "why snow or rain at the
    # wrong times? it is not from the city but from the weather in Japan, not like that"). The same Open-Meteo answer as
    # the sleep screen's (sleep.Weather), asked at most every half an hour and kept on disk; offline, or with no city,
    # nothing falls: never weather that is not there. The WMO code to (what falls, how much):
    FALLS = {"w.drizzle": ("rain", 0.35), "w.rain": ("rain", 0.7), "w.showers": ("rain", 0.8),
             "w.storm": ("rain", 1.0), "w.snow": ("snow", 0.7)}

    def city_now(self):
        """(kind, amount) the city has now, or ("", 0.0)."""
        app = self.app
        city = getattr(app, "city", None)
        if not city:
            return "", 0.0
        try:
            if self._src is None:
                from .sleep import Weather as CityWeather
                self._src = CityWeather(Path(os.environ.get("DATA_DIR", "/var/lib/armonico")) / "device")
            t = time.monotonic()
            if t - self._asked > 60:
                self._asked = t
                self._src.start(city, app.online())
            got = self._src.now(city)
        except Exception:
            return "", 0.0
        self.storm = bool(got) and got[1] == "w.storm"
        return self.FALLS.get(got[1], ("", 0.0)) if got else ("", 0.0)

    def now(self):
        """(kind, amount 0..1): what falls and how much. A change is eased over RAMP (clouds first, then the drops,
        and off the same way), from rain to snow through none; at the start it is as it is outside."""
        fixed = os.environ.get("ARMONICO_WEATHER", "").strip().lower()
        if fixed:
            kind, _, amt = fixed.partition(":")
            if kind == "clear":
                return "", 0.0
            try:
                a = float(amt) if amt else 1.0
            except ValueError:
                a = 1.0
            return (kind if kind in ("rain", "snow") else "rain"), max(0.0, min(1.0, a))
        try:
            secs = self.app.local().timestamp()
        except Exception:
            secs = time.time()
        key = int(secs // 10)
        if self._seen[0] == key:
            return self._seen[1]
        want_k, want_a = self.city_now()
        if self._eased is None:
            self._eased = [want_k, want_a, secs]
        k, a, last = self._eased
        step = max(0.0, secs - last) / RAMP
        if want_k and k and want_k != k:          # rain to snow: down to nothing first
            want_a = 0.0
        if a < want_a:
            a = min(want_a, a + step)
        else:
            a = max(want_a, a - step)
        if a == 0.0:
            k = want_k
        elif not k:
            k = want_k
        self._eased = [k, a, secs]
        out = ((k if a > 0 else ""), a)
        self._seen = (key, out)
        return out

    def cloud(self):
        """How overcast the sky is, 0..1: the clouds come before the drops."""
        return smooth(self.now()[1] / 0.6)

    def wet(self):
        """Weather enough that she goes in."""
        return self.now()[1] > 0.4

    # ---- the kept layer: the rainy picture and the season's light
    @staticmethod
    def mean(img):
        try:
            import pygame
            small = pygame.transform.smoothscale(img, (24, 10))
            px = pygame.surfarray.array3d(small).reshape(-1, 3)
            return [max(1.0, float(px[:, i].mean())) for i in range(3)]
        except Exception:
            return [128.0, 128.0, 128.0]

    @guarded
    def rainy_picture(self, img, light):
        """The rainy picture at the hour's light: multiplied by how the hour's pictures differ from the day's, and by
        the month's heavier sky. Kept for the light it was made for."""
        dk = 0.78 if self.storm else 1.0
        lc = tuple(min(255, int(round(255 * dk * c))) for c in light)
        key = (id(img), img.get_size(), tuple(v // 4 for v in lc))
        got = self._surf.get("rainpic")
        if got is not None and got[0] == key:
            return got[1]
        out = img.copy()
        out.fill(lc, special_flags=self.app.pg.BLEND_RGB_MULT)
        self._surf["rainpic"] = (key, out)
        self.drop_light = 0.35 + 0.65 * sum(lc) / 765
        return out

    def sun_alt(self):
        """The Sun's height as the rest of the theme reads it (anime.sun_now): the pictures, her hours and the light agree."""
        from . import anime as A
        try:
            return float(A.sun_now(self.app)[0])
        except Exception:
            return 30.0

    def day_light(self):
        return smooth((self.sun_alt() + 4) / 8)

    @guarded
    def grade(self, cv, box):
        """The season's light over the picture and the sky above it: soft-light from the Sun's side (the upper right),
        weaker in the weather and gone at night; and spring's haze over the far city."""
        p = self.plan()
        weak = (1 - min(1.0, self.now()[1] * 1.4)) * self.day_light()
        a, haze = p.get("tintA", 0) * weak, p.get("haze", 0) * weak
        x0, y0, iw, ih = box
        sw, sh = cv.surf.get_size()
        bottom = int(min(sh, y0 + ih))
        if a > 0.005 and bottom > 0:
            try:
                import numpy as np
                pg = self.app.pg
                arr = pg.surfarray.pixels3d(cv.surf)
            except Exception:
                return                                 # a surface without 24/32-bit pixels: no grade
            reg = None
            try:
                reg = arr[:, :bottom, :]
                b = reg.astype(np.float32) / 255.0
                s = np.array(p["tint"], np.float32) / 255.0
                # the light's strength across the picture: from the upper right corner of the picture down to the left
                # along the line from the picture's top right corner to 15% of its width at its bottom, as the demo's
                # gradient: strongest at the corner (tintA x 3.2), weakest at the far end (x 1.2)
                vx, vy = -0.85 * iw, float(ih)
                xs = np.arange(sw, dtype=np.float32) - (x0 + iw)
                ys = np.arange(bottom, dtype=np.float32) - y0
                u = np.clip((xs[:, None] * vx + ys[None, :] * vy) / (vx * vx + vy * vy), 0, 1)
                al = (a * 3.2 + (a * 1.2 - a * 3.2) * u)[:, :, None]
                lo = b - (1 - 2 * s) * b * (1 - b)                            # soft-light (W3C), s <= 0.5
                hi = b + (2 * s - 1) * (np.sqrt(b) - b)                       # s > 0.5
                sl = np.where(s <= 0.5, lo, hi)
                reg[:] = np.clip((b + (sl - b) * np.clip(al, 0, 1)) * 255 + 0.5, 0, 255).astype(np.uint8)
            finally:
                del arr, reg                           # the surface unlocked, always: a locked one stops every blit
        if haze > 0.005:
            self.haze(cv, box, haze)

    def haze(self, cv, box, haze):
        pg = self.app.pg
        x0, y0, iw, ih = box
        sw, _sh = cv.surf.get_size()
        left = int(max(0, x0 + iw * 0.23))
        hy = y0 + ih * 0.5
        top, h = int(hy - ih * 0.22), max(2, int(ih * 0.34))
        key = ("haze", sw - left, h, round(haze, 2))
        img = self._surf.get(key)
        if img is None:
            img = pg.Surface((max(1, sw - left), h), pg.SRCALPHA)
            for y in range(h):
                u = y / max(1, h - 1)
                k = u / 0.55 if u < 0.55 else (1 - u) / 0.45
                img.fill((250, 240, 240, int(255 * haze * max(0.0, k))), pg.Rect(0, y, img.get_width(), 1))
            self._surf = {k2: v for k2, v in self._surf.items() if k2[0] != "haze"}
            self._surf[key] = img
        cv.surf.blit(img, (left, top))

    # ---- what moves, on every frame
    def frame(self, box_k):
        """The frame's place on the screen: (scale of the 800-wide frame, left, top), from the background's view_k."""
        k, x0, y0 = box_k
        return k * WIDE_W / 800, x0, y0

    def masks(self, cv, s, ox, oy):
        """The near things (far drops are hidden behind them) and the sky (the birds stay in it), at the screen's size."""
        pg = self.app.pg
        sw, sh = cv.surf.get_size()
        key = ("masks", sw, sh, round(s, 4), int(ox), int(oy))
        got = self._surf.get("masks")
        if got is not None and got[0] == key:
            return got[1]
        g = self.geo()
        top = -oy / s                                  # the screen's top, in the frame (the sky above the picture)
        P = lambda x, y: (ox + x * s, oy + y * s)
        far = pg.Surface((sw, sh), pg.SRCALPHA)
        far.fill((255, 255, 255, 255))
        for i, poly in enumerate(g["near"]):
            pts = [P(x, top if (i == 0 and y == 0) else y) for x, y in poly]
            pg.draw.polygon(far, (255, 255, 255, 0), pts)
        sky = pg.Surface((sw, sh), pg.SRCALPHA)
        sky.fill((255, 255, 255, 0))
        wall = g.get("wall", 182)
        pts = [P(wall, top)] + [P(x, max(0, g["sky"][x] - 1)) for x in range(wall, 800, 4)] + [P(799, max(0, g["sky"][799] - 1)), P(800, top)]
        pg.draw.polygon(sky, (255, 255, 255, 255), pts)
        self._surf["masks"] = (key, (far, sky))
        return far, sky

    def layer(self, cv, name):
        pg = self.app.pg
        size = cv.surf.get_size()
        lay = self._surf.get(name)
        if lay is None or lay.get_size() != size:
            lay = self._surf[name] = pg.Surface(size, pg.SRCALPHA)
        lay.fill((0, 0, 0, 0))
        return lay

    def surf_y(self, x, depth):
        best = None
        for x1, y1, x2, y2, d in self.geo()["surf"]:
            if abs(d - depth) > 0.35 or x < min(x1, x2) or x > max(x1, x2):
                continue
            y = y1 + (y2 - y1) * (x - x1) / (x2 - x1)
            if best is None or y < best[0]:
                best = (y, d)
        fl = self.geo()["floor"]
        if best is None and depth > 0.75 and x < fl[2]:
            best = (fl[1] + 10, 1.0)
        return best

    def step(self, t):
        dt = 0.016 if self.last_t is None else max(0.0, min(0.05, t - self.last_t))
        self.last_t = t
        return dt

    @guarded
    def draw_back(self, cv, t, box_k):
        """Under her: the far rain and snow, behind the near things; the birds in the sky."""
        if not self.ready() or box_k is None:
            return
        dt = self.step(t)
        s, ox, oy = self.frame(box_k)
        kind, amt = self.now()
        self._dt = dt
        far = None
        if (kind == "rain" and amt > 0.15) or self.flakes:
            far_mask, _sky = self.masks(cv, s, ox, oy)
            far = self.layer(cv, "far")
            if kind == "rain" and amt > 0.15:
                slant = self.slant(t)
                for li in (0, 1):
                    self.rain_layer(far, t, dt, li, slant, s, ox, oy, amt)
            self.snow(far, t, dt, s, ox, oy, kind, amt, near=False)
            far.blit(far_mask, (0, 0), special_flags=self.app.pg.BLEND_RGBA_MULT)
            cv.surf.blit(far, (0, 0))
        elif kind == "snow" and amt > 0.15:
            self.snow(None, t, dt, s, ox, oy, kind, amt, near=False)
        if amt < 0.25:
            self.birds(cv, t, s, ox, oy)

    @guarded
    def draw_front(self, cv, t, box_k):
        """Over her: the near rain, splashes, ripples and drips, the near snow, and the summer light."""
        if not self.ready() or box_k is None:
            return
        dt = getattr(self, "_dt", 0.016)
        s, ox, oy = self.frame(box_k)
        kind, amt = self.now()
        p = self.plan()
        summer = p.get("summer") and amt < 0.1 and self.day_light() > 0.5
        if not (amt > 0.15 or self.splashes or self.ripples or self.drips or self.flakes or self.settled or summer):
            return
        near = self.layer(cv, "near")
        if kind == "rain" and amt > 0.15:
            self.rain_layer(near, t, dt, 2, self.slant(t), s, ox, oy, amt)
        self.after_rain(near, t, dt, s, ox, oy, amt if kind == "rain" else 0.0)
        self.snow(near, t, dt, s, ox, oy, kind, amt, near=True)
        if summer:
            self.rays(cv, t, s, ox, oy)
            self.dust(near, t, s, ox, oy)
        cv.surf.blit(near, (0, 0))

    def slant(self, t):
        return 0.12 + (0.10 + (0.22 if self.storm else 0)) * wind(t)

    def rain_layer(self, lay, t, dt, li, slant, s, ox, oy, amt):
        pg = self.app.pg
        L = RAIN[li]
        top = -oy / s
        pool = self.drops[li]
        want = int(L["n"] * (1.3 if self.storm else 1.0) * max(0.0, (amt - 0.15) / 0.85) ** 1.3)
        while len(pool) < want:
            pool.append([random.random() * 1000 - 100, top + random.random() * (343 - top)])
        del pool[want:]
        col = (225, 232, 242, int(255 * L["a"] * self.drop_light))
        w = max(1, int(round(L["w"] * s)))
        for d in pool:
            d[1] += L["v"] * dt
            d[0] += L["v"] * slant * dt
            hit = self.surf_y(d[0], L["depth"]) if li > 0 else None
            if (hit and d[1] >= hit[0]) or d[1] > 363:
                if hit and random.random() < 0.7:
                    self.splashes.append((d[0], hit[0], t, 0.5 + hit[1] * 1.6))
                if hit and hit[0] > self.geo()["floor"][1] and random.random() < 0.5:
                    px = self.geo()["puddle"]
                    self.ripples.append((px[0] + random.random() * (px[2] - px[0]), px[1] + random.random() * (px[3] - px[1]), t))
                d[1] = top - L["len"] - random.random() * 60
                d[0] = random.random() * 1000 - 200
            x, y = ox + d[0] * s, oy + d[1] * s
            pg.draw.line(lay, col, (x, y), (x - L["len"] * slant * s, y - L["len"] * s), w)

    def after_rain(self, lay, t, dt, s, ox, oy, amt):
        pg = self.app.pg
        P = lambda x, y: (int(ox + x * s), int(oy + y * s))
        self.splashes = [q for q in self.splashes if t - q[2] < 0.22][-160:]
        for x, y, at, sz in self.splashes:            # a small crown: two drops thrown up and out, gone in 0.2 s
            k = (t - at) / 0.22
            col = (235, 240, 248, int(255 * 0.32 * self.drop_light * (1 - k)))
            for side in (-1, 1):
                a, b = P(x, y), P(x + side * 5 * sz * k, y - 2 * sz + 4 * sz * k)
                c = P(x + side * 3 * sz, y - 5 * sz * (1 - k * .5))
                pg.draw.lines(lay, col, False, [a, c, b], 1)
        self.ripples = [q for q in self.ripples if t - q[2] < 0.9][-60:]
        for x, y, at in self.ripples:                 # rings in the puddle painted on the floor
            k = (t - at) / 0.9
            rx, ry = (3 + k * 16) * s, (1 + k * 4) * s
            cx, cy = P(x, y)
            pg.draw.ellipse(lay, (220, 230, 240, int(255 * 0.4 * self.drop_light * (1 - k))),
                            pg.Rect(int(cx - rx), int(cy - ry), max(2, int(2 * rx)), max(2, int(2 * ry))), 1)
        x1, y1, x2, y2, _d = self.geo()["surf"][0]    # drops gathering under the rail and falling from it
        if amt > 0.15 and random.random() < dt * 3 * amt:
            x = 20 + random.random() * 300
            self.drips.append((x, y1 + (y2 - y1) * (x - x1) / (x2 - x1) + 3, t))
        self.drips = [q for q in self.drips if t - q[2] < 1.4]
        for x, y, at in self.drips:
            k = t - at
            yy = y if k < 0.8 else y + (k - 0.8) ** 2 * 900
            h = (1 + k * 1.5) if k < 0.8 else 2.4
            cx, cy = P(x, yy)
            pg.draw.ellipse(lay, (230, 238, 248, 178), pg.Rect(int(cx - 1.3 * s), int(cy - h * s), max(2, int(2.6 * s)), max(2, int(2 * h * s))))

    def snow(self, lay, t, dt, s, ox, oy, kind, amt, near):
        """Snow from above, moved by the wind; a few flakes near the camera, larger and softer."""
        pg = self.app.pg
        if not near:                                   # the flakes move once a frame, with the far layer
            dens = (amt - 0.15) / 0.85 if kind == "snow" and amt > 0.15 else 0.0
            if len(self.flakes) < int(90 * dens) and random.random() < dt * 30 * dens:
                r = random.random()
                depth = 1.4 if r < 0.12 else 0.6 if random.random() < 0.5 else 1.0
                self.flakes.append([random.random() * 1100 - 300, -oy / s - 20, depth, random.random() * 6])
            w = wind(t)
            for f in self.flakes:
                f[0] += (f[2] * (10 + 40 * w) + math.sin(t * 1.7 + f[3]) * 18 * f[2]) * dt
                f[1] += (30 * f[2] + math.cos(t * 2.3 + f[3]) * 10 * f[2]) * dt
                hit = self.surf_y(f[0], 0.95 if f[2] >= 1 else 0.6) if 0.6 <= f[2] <= 1.0 else None
                if hit and f[1] >= hit[0] - 1:
                    f.append("dead")
                    if len(self.settled) < 40:
                        self.settled.append((f[0], hit[0] - 1, t, f[2]))
                elif f[1] > 373 or f[0] > 840:
                    f.append("dead")
            self.flakes = [f for f in self.flakes if len(f) == 4]
            self.settled = [q for q in self.settled if t - q[2] < 3]
        if lay is None:
            return
        for f in self.flakes:
            if (f[2] >= 0.9) != near:
                continue
            x, y = ox + f[0] * s, oy + f[1] * s
            if f[2] > 1.2:                             # near the camera: larger and soft
                pg.draw.circle(lay, (255, 255, 255, 80), (int(x), int(y)), max(2, int(3.4 * s)))
                pg.draw.circle(lay, (255, 255, 255, 120), (int(x), int(y)), max(1, int(2.2 * s)))
            else:
                pg.draw.circle(lay, (255, 255, 255, 240), (int(x), int(y)), max(1, int(round(1.6 * f[2] * s))))
        if near:
            for x, y, at, dep in self.settled:
                a = int(255 * 0.8 * min(1.0, (3 - (t - at)) / 3) * 0.6)
                pg.draw.circle(lay, (255, 255, 255, a), (int(ox + x * s), int(oy + y * s)), max(1, int(1.6 * dep * s)))

    def birds(self, cv, t, s, ox, oy):
        """A flock far away on a path through the open sky, flapping then gliding; swallows in spring and
        summer, quick and low with dips, a forked tail."""
        if self.day_light() < 0.5:
            self.flock = None
            return
        pg = self.app.pg
        now = time.monotonic()
        sky = self.geo()["sky"]
        if self.flock is None and now > self.next_flock:
            sw_ = bool(self.plan().get("swallows")) and random.random() < 0.6
            n = 1 + random.randrange(2) if sw_ else 2 + random.randrange(4)
            # 19.12.2026: in from the side of the picture, almost level, as birds fly past a window: never down from
            # above ("a diving plane"), never out of a building. In from the right edge, high over the roofs (sky[x] is
            # the skyline's height at x, 0 where her wall stands), and out on the left past her wall, or in a wide
            # level turn back out on the right. Height changes by a few pixels only along the way
            wall = int(self.geo().get("wall") or 0)
            left = wall + 40
            top = max(30, int(min(sky[left:790])) - 18)
            y = 26 + random.random() * max(4, top - 40)
            ys = [min(top, max(22, y + random.uniform(-8, 8))) for _ in range(3)]
            if random.random() < 0.65:  # right to left, across the whole sky and out behind her wall
                p0, p1, p2 = (840, ys[0]), (480 + random.random() * 80, ys[1]), (wall - 60, ys[2])
            else:                       # in from the right, a wide level turn, back out on the right
                p0, p1, p2 = (840, ys[0]), (left + 60 + random.random() * 120, ys[1]), (840, ys[2])
            self.flock = {"t0": now, "dur": (9 + random.random() * 3) if sw_ else (20 + random.random() * 8), "sw": sw_,
                          "p": (p0, p1, p2), "s": 0.5 if sw_ else 0.45 + random.random() * 0.25,
                          "birds": [((i - n / 2) * 13 + random.random() * 7, abs(i - n / 2) * 5 + random.random() * 4,
                                     random.random() * 6) for i in range(n)]}
        fl = self.flock
        if fl is None:
            return
        u = (now - fl["t0"]) / fl["dur"]
        if u > 1:
            self.flock = None
            low = self.sun_alt() < 14
            # 18.12.2026: too many and too restless ("too many bird movements, not logical"): a flock only now and
            # then, a little more often at the day's ends, as birds fly home
            self.next_flock = now + (45 if low else 90) + random.random() * 60
            return
        (a0, b0), (a1, b1), (a2, b2) = fl["p"]
        x = (1 - u) ** 2 * a0 + 2 * (1 - u) * u * a1 + u * u * a2
        y = (1 - u) ** 2 * b0 + 2 * (1 - u) * u * b1 + u * u * b2 + (math.sin(u * math.pi * 2) * 6 if fl["sw"] else 0)
        sc = fl["s"]
        pts = []
        for dx, dy, ph in fl["birds"]:
            bx = x + dx * sc * 2                      # the flock keeps its shape: no bird wanders in it
            by = y + dy * sc * 2
            cyc = (t * 0.9 + ph) % 4                  # a few beats of the wings, then a long glide
            flap = math.sin(cyc / 1.0 * math.pi * 3) if cyc < 1.0 else 0.15
            pts.append((bx, by, flap))
        X = [ox + p[0] * s for p in pts]
        Y = [oy + p[1] * s for p in pts]
        rect = pg.Rect(int(min(X) - 14 * s), int(min(Y) - 10 * s), int(max(X) - min(X) + 28 * s), int(max(Y) - min(Y) + 20 * s))
        rect = rect.clip(cv.surf.get_rect())
        if rect.w <= 0 or rect.h <= 0:
            return
        _far, skym = self.masks(cv, s, ox, oy)
        alt = self.sun_alt()
        col = (45, 30, 40, 216) if alt < 14 else (45, 50, 62, 204)
        # 22.12.2026 ("the drawings are broken lines, pixels"): the wings were drawn as plain lines at the screen's
        # size. Now at 4 times the size and shrunk, so their edges are smooth
        Q = 4
        big = pg.Surface((rect.w * Q, rect.h * Q), pg.SRCALPHA)
        big.fill(col[:3] + (0,))
        lw = max(Q, int(round(1.5 * sc * s * Q)))
        w = 8 * sc
        for bx, by, flap in pts:
            cx, cy = ox + bx * s - rect.x, oy + by * s - rect.y
            P = lambda dx_, dy_: ((cx + dx_ * s) * Q, (cy + dy_ * s) * Q)
            wing = [P(-w, -flap * 4 * sc), P(-w * .45, -2 * sc - flap * 2 * sc), P(0, 0),
                    P(w * .45, -2 * sc - flap * 2 * sc), P(w, -flap * 4 * sc)]
            pg.draw.lines(big, col[:3] + (255,), False, wing, lw)
            for p in wing[1:-1]:                       # round joints, so the bend has no notch
                pg.draw.circle(big, col[:3] + (255,), p, lw / 2)
            if fl["sw"]:                               # the forked tail
                pg.draw.line(big, col[:3] + (255,), P(0, 0), P(-1.6 * sc, 4 * sc), Q)
                pg.draw.line(big, col[:3] + (255,), P(0, 0), P(1.6 * sc, 4 * sc), Q)
        small = pg.transform.smoothscale(big, rect.size)
        if col[3] < 255:
            a = pg.Surface(rect.size, pg.SRCALPHA)
            a.fill((255, 255, 255, col[3]))
            small.blit(a, (0, 0), special_flags=pg.BLEND_RGBA_MULT)
        small.blit(skym, (0, 0), area=rect, special_flags=pg.BLEND_RGBA_MULT)
        cv.surf.blit(small, rect.topleft)

    def rays(self, cv, t, s, ox, oy):
        """High summer: soft rays from the Sun above the top right, breathing slowly."""
        pg = self.app.pg
        sw, sh = cv.surf.get_size()
        key = ("rays", sw, sh, round(s, 3), int(ox), int(oy))
        got = self._surf.get("rays")
        if got is None or got[0] != key:
            img = pg.Surface((sw, sh), pg.SRCALPHA)
            try:
                import numpy as np
                sx, sy = ox + SUN_AT[0] * s, oy + SUN_AT[1] * s
                xs, ys = np.meshgrid(np.arange(sw, dtype=np.float32), np.arange(sh, dtype=np.float32), indexing="ij")
                ang = np.arctan2(ys - sy, xs - sx)
                dist = np.hypot(xs - sx, ys - sy)
                a = np.zeros_like(dist)
                for i in range(5):
                    c = 2.05 + i * 0.11
                    a += np.clip(1 - np.abs(ang - c) / 0.03, 0, 1) * (0.06 + 0.02 * (i % 2))
                a *= np.clip(1 - dist / (600 * s), 0, 1)
                img.fill((255, 245, 215, 0))
                al = pg.surfarray.pixels_alpha(img)
                al[:] = np.clip(a * 255 * 2.2, 0, 255).astype(np.uint8)
                del al
            except Exception:
                pass
            self._surf["rays"] = got = (key, img)
        img = got[1]
        img.set_alpha(int(255 * (0.75 + 0.25 * math.sin(t / 5))))
        cv.surf.blit(img, (0, 0))
        img.set_alpha(255)

    def dust(self, lay, t, s, ox, oy):
        """Dust in the summer light, nearly still."""
        for x, y, ph in self.motes:
            mx, my = x + math.sin(t * .3 + ph) * 4, y + math.cos(t * .25 + ph) * 3
            a = 0.25 + 0.2 * math.sin(t * .8 + ph)
            self.app.pg.draw.circle(lay, (255, 250, 230, int(255 * a)), (int(ox + mx * s), int(oy + my * s)), max(1, int(1.2 * s)))
