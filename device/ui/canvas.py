"""canvas.py - one drawing surface for every screen of the Armonico Pi device.

The screens are laid out on an 800x480 plan, and the canvas draws that plan straight at the
screen's own resolution: from a 3.5" 480x320 panel to a 24" 1920x1080 monitor. Nothing is drawn
small and stretched afterwards, so text and lines stay sharp at every size. A screen that is
taller or wider than 5:3 gets the plan centered, and backgrounds use the full area (vx, vy, vw, vh).

Every shape goes through one affine transform, the same idea as a browser canvas: translate,
scale and rotate work for the characters, and Hebrew mirrors the whole layout right to left.
Inside `with cv.physical():` nothing is mirrored: the buttons under the screen, the keys and the
sky are where they are in the real world, in both languages.

Hebrew text: pygame draws letters left to right, so a line is put into display order first
(python-bidi), and Hebrew and Latin each use the Heebo file that has their letters.
"""
import itertools
import math
import re
import sys
import time
import unicodedata
from contextlib import contextmanager
from pathlib import Path

W, H = 800, 480
CACHE_MAX = 1500        # rendered lines kept (a line is 5-30 KB: at most some 25-40 MB); over it the oldest go
CACHE_DROP = 100        # ... this many at a time
# Characters always drawn with DejaVu (Heebo has none, or a different look). Any other character that
# Heebo lacks goes to DejaVu too when DejaVu has it (Fonts.route); app.py adds to this set.
SYMBOLS = set("○✓✔✕▲▼☰♪▶◀◂▸‖→←↑↓■⚠⬆⬑●◐◓◑◒·…⇧⌫›")
DEJAVU_DIR = "/usr/share/fonts/truetype/dejavu"
DEJAVU_FILES = ("DejaVuSans-Bold.ttf", "DejaVuSans.ttf")      # Bold first; the plain file if Bold is absent
_warned = set()


# 20.12.2026 ("question marks in the translation notes"): the teacher's Japanese had no font and came out as "?". A
# Japanese font from the system (the install adds fonts-ipafont-gothic), found where Debian's packages put one
JP_FONTS = ("/usr/share/fonts/opentype/ipafont-gothic/ipag.ttf", "/usr/share/fonts/truetype/fonts-japanese-gothic.ttf",
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
            "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf")
JP_BUNDLED = Path(__file__).resolve().parent / "data" / "fonts" / "NotoSansJP-Medium-Armonico.otf"
JP = re.compile("[\u3000-\u30ff\u31f0-\u31ff\u3400-\u4dbf\u4e00-\u9fff\uff00-\uffef]")
JP_SPAN = re.compile("([\u3000-\u30ff\u31f0-\u31ff\u3400-\u4dbf\u4e00-\u9fff\uff00-\uffef\u2026]*"
                     "[\u3000-\u30ff\u31f0-\u31ff\u3400-\u4dbf\u4e00-\u9fff\uff00-\uffef][\u2026!?.\uff01\uff1f]*)")


def jp_path():
    for f in JP_FONTS:
        if Path(f).exists():
            return f
    import glob
    for pat in ("/usr/share/fonts/**/ipa*gothic*/*.ttf", "/usr/share/fonts/**/*CJK*.tt[cf]"):
        found = sorted(glob.glob(pat, recursive=True))
        if found:
            return found[0]
    # 21.12.2026 ("the Japanese is still question marks"): when the system's font did not come with the install, the
    # one the device brings: a subset of Noto Sans CJK JP with the kana, the Japanese punctuation and the teacher's
    # lines (data/fonts/OFL.txt)
    return str(JP_BUNDLED) if JP_BUNDLED.exists() else None


def dejavu_path():
    for n in DEJAVU_FILES:
        if (Path(DEJAVU_DIR) / n).exists():
            return str(Path(DEJAVU_DIR) / n)
    return None


def _joiner(ch):
    """Variation selectors, zero-width joiners and keycap marks: only ever parts of an emoji."""
    o = ord(ch)
    return 0xFE00 <= o <= 0xFE0F or o in (0x200D, 0x20E3) or 0xE0000 <= o <= 0xE01EF


def _dropped(ch):
    """Invisible characters (controls, format marks, combining marks no font has): left out quietly. Emoji are
    not here: they are drawn by DejaVu where it has them, as before, and are a "?" where no font does."""
    return unicodedata.category(ch) in ("Cc", "Cf", "Cs", "Me", "Mn", "Zl", "Zp")


HEB = re.compile(r"[֐-׿]")
# the start of a number that a Latin unit follows: digits (and a second number after / or ×), maybe a space, a letter or °
# a size as 1920×1080 in a Hebrew line: the × between the two numbers is neutral, and the line read 1080×1920
# (20.11.2026); a left to right mark on each side of it keeps the two in their order
DIMS_BIND = re.compile(r"(?<=\d)×(?=\d)")
LATIN_PAREN = re.compile(r"([A-Za-z0-9][^()\u0590-\u05FF]*\([^()\u0590-\u05FF]*\))")
UNIT_BIND = re.compile(r"(?<![\w.\u200e])(?=\d[\d.,]*(?:\s*[/×]\s*\d[\d.,]*)*\s*(?:[A-Za-z°µ]))")
# "C3 עד C5 · 25 קלידים": a number after a Latin word joins it across the dot (or a comma), so the two were drawn in
# the wrong order, "25 · C5" (seen on the device, 25.12.2026). A right to left mark at the separator keeps the parts of
# the line apart, each in its own place
PART_BIND = re.compile(r"(?<=\S) ([·|]) (?=\S)")
COMMA_BIND = re.compile(r"(?<=[A-Za-z\d)])([,:]) (?=\d)")
# "A+" was drawn "+A", and "/proc/mounts" with its first slash at the end
SIGN_BIND = re.compile(r"(?<=[A-Za-z])([+−])(?![\w+−])")
PATH_BIND = re.compile(r"(?<![\w/])(?=/[A-Za-z])")

try:                                            # python3-bidi on Raspberry Pi OS, python-bidi from pip
    from bidi.algorithm import get_display
except Exception:                               # pragma: no cover - without it Hebrew comes out reversed
    def get_display(s, base_dir=None):
        return s[::-1] if HEB.search(s) else s


class Fonts:
    """Heebo in two weights for words, DejaVu for the symbols Heebo does not have."""

    def __init__(self, pg, font_dir):
        self.pg, self.dir, self.cache = pg, Path(font_dir), {}
        self._route = {}
        self._dv = dejavu_path()
        self._jp = jp_path()
        self._check()

    def _check(self):
        """One line on stderr (the journal) per missing set: without these files pygame uses its own
        font and Hebrew, symbols and other scripts come out as squares."""
        if not (self.dir / "Heebo-Hebrew-Medium.ttf").exists() and "heebo" not in _warned:
            _warned.add("heebo")
            print(f"armonico: font file {self.dir / 'Heebo-Hebrew-Medium.ttf'} is missing: Hebrew and text will show "
                  f"as squares (run 'armonico_pi.py prepare')", file=sys.stderr, flush=True)
        if not self._dv and "dejavu" not in _warned:
            _warned.add("dejavu")
            print(f"armonico: DejaVuSans-Bold.ttf not found in {DEJAVU_DIR}: symbols, arrows and Cyrillic/Greek names "
                  f"will be left out or shown as '?' (apt install fonts-dejavu-core)", file=sys.stderr, flush=True)

    def _cmap(self, path):
        """The set of code points a TrueType file has a glyph for, read once (None: unreadable). pygame's
        own metrics() answers with the "missing" box for an absent glyph, so it cannot tell."""
        if path not in self.cache:
            try:
                from fontTools.ttLib import TTFont
                self.cache[path] = frozenset(TTFont(path, lazy=True).getBestCmap())
            except Exception:
                self.cache[path] = None
        return self.cache[path]

    def _has(self, ch, symbol):
        path = self._dv if symbol else self._file(False, False)
        if path is None:                            # no file: pygame's own font, whose answer is all there is
            return not symbol and ord(ch) < 128
        cm = self._cmap(path)
        if cm is not None:
            return ord(ch) in cm
        try:
            m = self.get(16, False, False, symbol).metrics(ch)
        except Exception:
            return False
        return bool(m) and m[0] is not None

    def route(self, ch):
        """Which font draws this character: "sym" (DejaVu), "lat" (Heebo), "heb", None (left out), or
        ("lat", "?") for a character no font has. The one place where this is decided; kept per character."""
        r = self._route.get(ch, 0)
        if r != 0:
            return r
        if JP.match(ch) and self._jp and (self._cmap(self._jp) is None or ord(ch) in self._cmap(self._jp)):
            r = "jp"
        elif ch in SYMBOLS and self._has(ch, True):
            r = "sym"
        elif HEB.match(ch):
            r = "heb"
        elif ch in " \u00a0":
            r = "lat"
        elif _joiner(ch):
            r = None
        elif self._has(ch, False):
            r = "lat"
        elif _dropped(ch):
            r = None
        elif self._has(ch, True):
            r = "sym"
        else:
            r = ("lat", "?")
        self._route[ch] = r
        return r

    def _file(self, bold, hebrew):
        names = (["Heebo-Hebrew-Bold.ttf"] if hebrew and bold else ["Heebo-Hebrew-Medium.ttf"] if hebrew else []) + \
                (["Heebo-Bold.ttf", "Heebo-ExtraBold.ttf"] if bold else ["Heebo-Medium.ttf", "Heebo-Regular.ttf"])
        for n in names:
            if (self.dir / n).exists():
                return str(self.dir / n)
        return None

    def get(self, px, bold=False, hebrew=False, symbol=False, jp=False):
        px = max(6, int(round(px)))
        key = (px, bold, hebrew, symbol, jp)
        if key not in self.cache:
            if jp:
                path = self._jp
            elif symbol:
                path = self._dv
            else:
                path = self._file(bold, hebrew)
            self.cache[key] = self.pg.font.Font(path, px)
        return self.cache[key]


class Roll:
    """A roll up the screen (the credits) that moves the same whole number of pixels on every frame. Moved by the
    time alone, 38 pixels a second at 30 frames was 1 or 2 pixels a frame in turn, and the lines shook as they
    rolled (18.11.2026). Timed from its first frame, so a step never falls between two frames; a late frame still
    catches up. offset(): how far it has rolled, in plan pixels. Each screen keeps its own steps: with a second screen
    (App.mirror_frame) the same frame is drawn again at that screen's scale and rate."""

    def __init__(self):
        self.screens = {}           # id(canvas) -> [t0, rate, base, last]

    @staticmethod
    def speed(cv, speed):
        """The speed it really rolls at for this one, in plan pixels a second: whole screen pixels a frame."""
        rate = max(1, getattr(cv, "frame_rate", 30))
        return max(1, round(speed * cv.scale / rate)) * rate / cv.scale

    def offset(self, cv, t, speed):
        rate = max(1, getattr(cv, "frame_rate", 30))
        s = self.screens.get(id(cv))
        if s is None:
            s = self.screens[id(cv)] = [t, rate, 0.0, 0.0]         # from its first frame on this screen
        elif rate != s[1]:
            s[0], s[1], s[2] = t, rate, s[3]                       # again from a new rate, where it was
        step = max(1, round(speed * cv.scale / rate))              # screen pixels a frame
        s[3] = s[2] + step * max(0, round((t - s[0]) * rate)) / cv.scale
        return s[3]


def in_order(s):
    """A line with Hebrew in it, as it is drawn from left to right."""
    # a number and its Latin unit stay together and in order in a Hebrew line ("58 MB", "547 / 3794 MB",
    # "140 ms", "48°C"): without the mark the algorithm puts the space between them on the Hebrew side, and
    # the line read "MB 58". The mark is invisible and taken out after the reordering.
    s = DIMS_BIND.sub("\u200e×\u200e", s)
    # a Latin name with its own brackets ("SCP (SSH)", "SMB (Windows)") keeps its closing bracket: at the end of
    # a Hebrew line, or before Hebrew, the bracket was taken as Hebrew's and drawn on the far side, "(SCP (SSH"
    # (18.12.2026). The same invisible mark after it
    s = LATIN_PAREN.sub("\\1\u200e", s)
    # a Japanese line in a Hebrew one (the teacher's line and its translation, 20.12.2026) keeps its own order,
    # its closing "？" or "！" too: without the marks they went to the far side of the Japanese
    s = JP_SPAN.sub("\u200e\\1\u200e", s)
    s = PATH_BIND.sub("\u200e", SIGN_BIND.sub("\\1\u200e", s))
    s = COMMA_BIND.sub("\u200f\\1 \u200f", PART_BIND.sub(" \u200f\\1\u200f ", s))
    s = get_display(UNIT_BIND.sub("\u200e", s), base_dir="R").replace("\u200e", "").replace("\u200f", "")
    return s


class Canvas:
    def __init__(self, pg, surface, fonts):
        self.pg, self.fonts = pg, fonts
        try:
            # pygame does not load gfxdraw by itself, and every panel is drawn with it: without this
            # line the first panel on the rest screen ended the program when the sky theme was not on
            import pygame.gfxdraw  # noqa: F401
        except ImportError:
            pass
        self.zoom = 1.0                 # the interface size setting (0.8 to 1.5): the text grows, the plan stays
        self.rtl = False                # Hebrew: the plan is mirrored, except inside physical()
        self._fix = 0
        self.m = [1, 0, 0, 1, 0, 0]      # the current transform: x' = a x + c y + e, y' = b x + d y + f
        self.stack = []
        self._cache = {}
        self._shape_pts = {}            # rect: its points on the screen, by the rectangle and the transform (see rect)
        self._shape_ints = {}           # _polys: the same points rounded to pixels, by the rectangle, transform and layer
        self._solid = {}                # _solid_rect: a strip of one color at one alpha, by the color and the pixel format
        self._stamps, self._stamp_at, self._stamp_seen = {}, {}, {}   # _fill: stamps by shape, by place, shapes seen once
        self._ss_kept, self._ss_px = {}, 0                               # _ss_fill: smooth shapes kept by points
        self._sprites, self._sprite_at, self._sprite_seen = {}, {}, {}
        self._sprite_half = set()      # _sprite: shapes with a point on a half pixel, kept per corner (see _sprite)   # _sprite: the same for shapes with alpha
        self._sprites_px = 0
        self.builds = self.BUILDS             # kept pictures still to be made in this frame (App.draw sets it again)
        self._stamps_px = 0
        self.rec = None                 # a list while a still layer is drawn: the pixel boxes of what lies on top
        self.moving = False             # on while shapes are drawn that move every frame (the game's falling notes): no
                                        # kept picture is looked up or made for them (_sprite), each place is new
        self.sig_on = False             # on: every line, shape and picture drawn is folded into self.sig (see app.run:
        self.sig = 0                    # a frame whose sig equals the last one's is the same picture, bar the sky's twinkle)
        self._last_key = None
        self.frame_rate = 30            # frames a second now (App.run sets it: 30, or the steady 20): Roll's steps
        self._tick_t0 = {}              # ticker: when each scrolling line was first drawn, so its steps fall on frames
        self._outlined = {}             # outlined: a line with its edge drawn around it, made once
        self.set_surface(surface)

    # ---- the plan on the real screen
    def set_surface(self, surface):
        self.surf = surface
        sw, sh = surface.get_size()
        self.scale = min(sw / W, sh / H)
        self.ox, self.oy = (sw - W * self.scale) / 2, (sh - H * self.scale) / 2
        # the full screen in plan units, for backgrounds that must cover it all
        self.vx, self.vy = -self.ox / self.scale, -self.oy / self.scale
        self.vw, self.vh = sw / self.scale, sh / self.scale

    def to_plan(self, px, py):
        """A touch or click on the real screen, in plan units (before mirroring)."""
        return (px - self.ox) / self.scale, (py - self.oy) / self.scale

    @property
    def mirrored(self):
        return self.rtl and not self._fix

    @contextmanager
    def physical(self):
        self._fix += 1
        try:
            yield
        finally:
            self._fix -= 1

    @contextmanager
    def band(self, y0, y1):
        """Drawing cut to the plan's rows y0 to y1 (the whole width): a list that glides shows half a card at
        its edge, never a card over the header or the buttons."""
        prev = self.surf.get_clip()
        sw = self.surf.get_width()
        top = int(self.oy + y0 * self.scale)
        self.surf.set_clip(self.pg.Rect(0, top, sw, max(0, int(self.oy + y1 * self.scale) - top)).clip(prev))
        try:
            yield
        finally:
            self.surf.set_clip(prev)

    def mx(self, x):
        """A plan x as it lands on the screen: mirrored in Hebrew."""
        return W - x if self.mirrored else x

    # ---- transform
    def save(self):
        self.stack.append(list(self.m))

    def restore(self):
        self.m = self.stack.pop()

    def _mul(self, a2, b2, c2, d2, e2, f2):
        a, b, c, d, e, f = self.m
        self.m = [a * a2 + c * b2, b * a2 + d * b2, a * c2 + c * d2, b * c2 + d * d2, a * e2 + c * f2 + e, b * e2 + d * f2 + f]

    def translate(self, x, y):
        self._mul(1, 0, 0, 1, x, y)

    def scale_by(self, sx, sy=None):
        self._mul(sx, 0, 0, sx if sy is None else sy, 0, 0)

    def rotate(self, ang):
        c, s = math.cos(ang), math.sin(ang)
        self._mul(c, s, -s, c, 0, 0)

    @contextmanager
    def at(self, x, y, s=1.0, rot=0.0):
        """Draw a figure around (x, y): the characters use this, with their own size and tilt."""
        self.save()
        self.translate(x, y)
        if rot:
            self.rotate(rot)
        if s != 1.0:
            self.scale_by(s)
        try:
            yield
        finally:
            self.restore()

    def Pmany(self, pts):
        """P for a whole list of points at once: with no turn in the transform (the usual case: cards, keys,
        buttons) the mirror and the scale fold into one multiply and add per axis, without a call per point."""
        a, b, c, d, e, f = self.m
        if b or c:
            return [self.P(x, y) for x, y in pts]
        s = self.scale
        if self.mirrored:
            bx, sx = self.ox + (W - e) * s, -a * s
        else:
            bx, sx = self.ox + e * s, a * s
        by, sy = self.oy + f * s, d * s
        return [(bx + sx * x, by + sy * y) for x, y in pts]

    def P(self, x, y):
        """A point through the transform, then the mirror, then onto the real pixels."""
        a, b, c, d, e, f = self.m
        X, Y = a * x + c * y + e, b * x + d * y + f
        if self.mirrored:
            X = W - X
        return (self.ox + X * self.scale, self.oy + Y * self.scale)

    def k(self):
        """How many real pixels one plan unit is, at the current transform."""
        a, b = self.m[0], self.m[1]
        return math.hypot(a, b) * self.scale

    # ---- color with alpha
    def _poly(self, pts, color, width=0, key=None):
        self._polys([pts], color, width, None if key is None else (key,))

    # The quicker ways of drawing the same pixels (_fill's stamps, _solid_rect, rects drawn together). Always on;
    # the load test turns them off every other minute (app.py, "ab") to measure on the device what they save
    FAST = True
    SPLIT = True             # big opaque kept shapes as an opaque inside and see-through edges (_split_sprite)

    SHAPE_CACHE = 600       # rectangles kept (rect): a screen draws up to a few dozen; past this all start again (a few MB at most)

    # Exact time in the canvas by the screen's line that asked for it, while the load test measures (app.py
    # soak_minute sets a dict here; None the rest of the time, one look per call). Unlike the sampler, which can
    # only see the program between its steps, this is the time each call really took.
    TIMING = None

    @staticmethod
    def _caller():
        f = sys._getframe(2)
        while f is not None and f.f_code.co_filename == __file__:
            f = f.f_back
        return (Path(f.f_code.co_filename).name, f.f_code.co_name, f.f_lineno) if f is not None else ("?", "?", 0)

    def _polys(self, shapes, color, width=0, keys=None, group=None):
        timing = Canvas.TIMING
        if timing is None:
            return self._polys_raw(shapes, color, width, keys, group)
        t = time.perf_counter()
        try:
            return self._polys_raw(shapes, color, width, keys, group)
        finally:
            k = self._caller()
            timing[k] = timing.get(k, 0.0) + time.perf_counter() - t

    def _polys_raw(self, shapes, color, width=0, keys=None, group=None):
        """Opaque colors draw straight on the screen. With alpha, all the shapes are drawn opaque on
        a copy of the screen under them, and the copy is blended back once at the color's alpha:
        outside the shapes the copy equals the screen, so only the shapes change. A plain copy blends
        with one alpha for the whole layer, which SDL does several times faster than a layer with an
        alpha per pixel (on a Pi 4 that layer was most of the time of a frame, and the screens crawled
        on the 24"). The pieces of one line or arc share the layer, so their joints are not darker."""
        if keys is not None:
            pairs = [(p, k) for p, k in zip(shapes, keys) if len(p) >= 2]
            shapes, keys = [p for p, _ in pairs], [k for _, k in pairs]
        else:
            shapes = [p for p in shapes if len(p) >= 2]
        if not shapes or color is None:
            return
        if self.sig_on:
            a, z = shapes[0], shapes[-1]
            self.sig = hash((self.sig, tuple(color), width, len(shapes), len(a), a[0], a[len(a) // 2], z[-1]))
        gfx = self.pg.gfxdraw
        pad = int(width) + 2
        rnd = None
        alpha = len(color) == 4 and color[3] < 255
        if alpha and color[3] <= 0:
            return
        if (keys is not None or group is not None) and self.rec is None and Canvas.FAST and not self.moving \
                and not self.surf.get_flags() & self.pg.SRCALPHA:
            # a shape drawn again where it was: one blit of its kept picture (_sprite)
            if group is not None:
                if self._sprite(shapes, group, color, width):
                    return
            else:
                # rounded from the corner of the whole batch's copy, as the usual way rounds them (rects). Worked out
                # only when a shape of the batch is looked up for the first time (_sprite_box): a batch whose
                # pictures are all known (the stars' rows, the song card's squares, every frame) needs no corner
                org = None
                if len(shapes) > 1 and alpha:
                    corner = []

                    def org():
                        if not corner:
                            corner.append((max(0, int(min(x for p in shapes for x, _ in p)) - pad),
                                           max(0, int(min(y for p in shapes for _, y in p)) - pad)))
                        return corner[0]
                rest = [(p, k) for p, k in zip(shapes, keys) if not self._sprite((p,), k, color, width, org)]
                if not rest:
                    return
                if len(rest) < len(shapes):
                    if org is not None:
                        rnd = org()             # the rest round from the whole batch's corner, as they did with it all
                    shapes, keys = [p for p, _ in rest], [k for _, k in rest]
        if alpha or self.rec is not None:
            # the box around the shapes, in one pass over the points (it was four passes, and four more for rec)
            xs = [x for p in shapes for x, _ in p]
            ys = [y for p in shapes for _, y in p]
            bx0, by0, bx1, by1 = min(xs), min(ys), max(xs), max(ys)
        if alpha:
            sw, sh = self.surf.get_size()
            x0 = max(0, int(bx0) - pad)
            y0 = max(0, int(by0) - pad)
            x1 = min(sw, int(bx1) + pad)
            y1 = min(sh, int(by1) + pad)
            if x1 <= x0 or y1 <= y0:
                return
            tgt = None                              # the copy of the screen under the shapes: made below if needed
            col, off = tuple(color[:3]), (x0, y0)
        else:
            tgt, col, off = self.surf, color[:3], (0, 0)
        if self.rec is not None:
            self.rec.append((bx0 - pad, by0 - pad, bx1 + pad, by1 + pad))
        ox, oy = off
        rx, ry = rnd if rnd is not None else off   # where points are rounded from (the copy's corner, or the batch's)
        ints = self._shape_ints
        if alpha and width == 0 and len(shapes) == 1 and len(shapes[0]) == 4 and not self.surf.get_flags() & self.pg.SRCALPHA:
            ck = (keys[0], ox, oy, rx, ry) if keys is not None else None
            ipts = ints.get(ck) if ck is not None else None
            if ipts is None:
                ipts = [(round(x - rx) + rx - ox, round(y - ry) + ry - oy) for x, y in shapes[0]]
                if ck is not None:
                    if len(ints) >= self.SHAPE_CACHE:
                        ints.clear()
                    ints[ck] = ipts
            if self._solid_rect(ipts, ox, oy, color):
                return
        if tgt is None:
            # made only now: a plain rectangle with alpha (_solid_rect) never needed it, and for the veil over a whole
            # screen it was a copy of the whole screen on every frame for nothing
            tgt = self.surf.subsurface((x0, y0, x1 - x0, y1 - y0)).copy()
        for i, pts in enumerate(shapes):
            # a rectangle drawn again at the same place (the keys, the cards, every frame) takes its pixels from
            # the cache: the same numbers from the same expression, without rounding a few hundred points per frame
            ck = (keys[i], ox, oy, rx, ry) if keys is not None else None
            ipts = ints.get(ck) if ck is not None else None
            if ipts is None:
                ipts = [(round(x - rx) + rx - ox, round(y - ry) + ry - oy) for x, y in pts]
                if ck is not None:
                    if len(ints) >= self.SHAPE_CACHE:
                        ints.clear()
                    ints[ck] = ipts
            if width == 0:
                if len(ipts) >= 3:
                    # the real points (22.12.2026), as a kept picture now takes them too (_sprite_box)
                    if Canvas.SMOOTH and self._ss_fill(tgt, pts, ox, oy, col):
                        continue
                    self._fill(tgt, ipts, col, ck)
                    gfx.aapolygon(tgt, ipts, col)
            else:
                self.pg.draw.lines(tgt, col, False, ipts, max(1, int(round(width))))
        if tgt is not self.surf:
            tgt.set_alpha(color[3])
            self.surf.blit(tgt, off)

    # 22.12.2026 ("the drawings are still not smooth, broken lines, pixels, in every place"): a shape's points were
    # rounded to whole pixels and its edge drawn as a one-pixel outline around the fill, so a thin line or a small
    # curve came out as steps, and the pieces of one line met with a notch. Now each filled shape is drawn at 4 times
    # the size with its points at a quarter of a pixel, and shrunk: every edge pixel gets the share of it the shape
    # really covers. The shrunk picture is kept by the shape's points and its place within a pixel, so a shape drawn
    # again (a key, a card, a figure standing still) is one blit
    SMOOTH = True
    SS = 4
    SS_MAX = 400000          # pixels of the shape's box (the horizon's hill is ~250000): a bigger one is filled the old way
    SS_KEPT_PX = 3000000     # pixels of all the kept smooth shapes (about 12 MB); past it they all start again

    def _ss_fill(self, tgt, pts, ox, oy, col):
        S = self.SS
        xs = [x - ox for x, _ in pts]
        ys = [y - oy for _, y in pts]
        bx, by = math.floor(min(xs)), math.floor(min(ys))
        w, h = math.ceil(max(xs)) - bx + 1, math.ceil(max(ys)) - by + 1
        if w * h > self.SS_MAX or w <= 0 or h <= 0:
            return False
        if len(pts) == 4 and len({round(x, 3) for x in xs}) == 2 and len({round(y, 3) for y in ys}) == 2:
            return False                         # a rectangle straight up and across has no slanted edge to smooth
        rel = tuple((round((x - bx) * S), round((y - by) * S)) for x, y in zip(xs, ys))
        col = tuple(col[:3])
        key = (rel, col)
        kept = self._ss_kept
        pic = kept.get(key)
        if pic is None:
            pg = self.pg
            big = pg.Surface((w * S, h * S), pg.SRCALPHA, 32)
            big.fill(col + (0,))
            pg.gfxdraw.filled_polygon(big, list(rel), col + (255,))
            pic = pg.transform.smoothscale(big, (w, h))
            if self._ss_px + w * h > self.SS_KEPT_PX:
                kept.clear()
                self._ss_px = 0
            kept[key] = pic
            self._ss_px += w * h
        tgt.blit(pic, (bx, by))
        return True

    BUILDS = 1               # kept pictures made in one frame at most: a screen seen for the second time makes its
                             # few dozen over its first frames, not all in one frame several times slower than the rest;
                             # one a frame, as a figure that moves keeps making some (each a few ms on a Pi 3)
    SPRITE_AT_MAX = 6000     # places of kept pictures known (a few hundred bytes each): a moving figure adds some every
                             # frame, and at 1200 they were all looked up again every 15 s on the rest screen
    SPRITES_PX = 2500000     # pixels of all the kept shapes together (about 10 MB); past it they all start again
    SPRITE_MAX = 120000      # pixels: a bigger shape is drawn the usual way

    def _sprite(self, shapes, key, color, width=0, org=None):
        """A shape drawn again where it was (a key, a card, a button, a ring: rect's and ellipse's key) is made once
        into a picture with an alpha of its own per pixel, and from then on drawn with one blit. The usual way fills
        the shape and draws its edge each frame, and with alpha also copies the screen under it and blends the copy
        back: up to four passes over the shape's box on every frame, and on a Pi 3 those passes and the calls for
        them were most of a frame. The picture is made by drawing the shape the usual way over black and over white:
        what changes between the two is how much of the screen shows through each pixel, so each pixel of the
        picture is the color at the share the usual way gives it (within 2 of 255, SDL's rounding). The pieces of
        one line or arc are one picture, as they were one layer. A shape seen once is drawn the usual way, and so is
        a plain rectangle with alpha (_solid_rect's strips are quicker than a blend per pixel). Returns False when
        the shape is to be drawn the usual way."""
        sk = (key, tuple(color), width)
        if org is not None and sk in self._sprite_half:
            # a point on a half pixel rounds by the corner it is counted from (round() to even), and the same shape
            # comes in batches with other corners: in a batch, one place per side its corner falls on, as the usual
            # way draws it. Alone its corner is always its own: the plain place, which _quick finds before the points
            if callable(org):
                org = org()
            sk = sk + (org[0] & 1, org[1] & 1)
        at = self._sprite_at.get(sk)
        if at is None:
            if len(self._sprite_at) >= self.SPRITE_AT_MAX:
                self._sprite_at.clear()
                self._sprite_half.clear()
            if callable(org):
                org = org()
            rel, mx, my, w, h = self._sprite_box(shapes, color, width, org)
            if rel is None:
                self._sprite_at[sk] = False
                return False
            if len(sk) == 3 and len(color) == 4 and color[3] < 255 and \
                    any(x % 1 == 0.5 or y % 1 == 0.5 for p in shapes for x, y in p):
                self._sprite_half.add(sk)
                if org is not None:
                    sk = sk + (org[0] & 1, org[1] & 1)
            fmt = (self.surf.get_bitsize(), self.surf.get_masks())
            rk = (rel, tuple(color), width, fmt)
            spr = self._sprites.get(rk)
            if spr is None:
                if rk not in self._sprite_seen:
                    if len(self._sprite_seen) >= 1500:     # about 3 MB of keys at most (a moving figure fills it)
                        self._sprite_seen.clear()
                    self._sprite_seen[rk] = True
                    return False                # drawn the usual way this time; kept if it comes again
                if self.builds <= 0:
                    return False                # enough made in this frame: on a later one
                self.builds -= 1
                spr = self._make_sprite(rel, (w, h), color, width)
                if spr is None:
                    self._sprite_at[sk] = False
                    return False
                if self._sprites_px + w * h > self.SPRITES_PX:
                    self._sprites.clear()
                    self._sprite_at.clear()
                    self._sprite_half.clear()
                    self._sprites_px = 0
                self._sprites[rk] = spr
                self._sprites_px += w * h
            at = self._sprite_at[sk] = (spr, mx, my)
        if at is False:
            return False
        self._blit_sprite(at[0], at[1], at[2])
        return True

    def _blit_sprite(self, spr, x, y):
        """A kept picture onto the screen: one blit, or its pieces (_split_sprite)."""
        if type(spr) is list:
            blit = self.surf.blit
            for piece, dx, dy in spr:
                blit(piece, (x + dx, y + dy))
        else:
            self.surf.blit(spr, (x, y))

    SPLIT_MIN = 4096         # opaque pixels: a kept shape with at least this many is split (_split_sprite)
    SPLIT_BAND = 16          # rows of a band of edge pieces
    SPLIT_GAP = 48           # pixels between two runs of edge pixels in a band past which they are pieces of their own

    def _split_sprite(self, spr, col, alpha):
        """A big opaque shape (a key, a card, a panel) kept as two kinds of piece: its inside, fully opaque, as a picture
        of the screen's own format with a color key (RLE: whole rows copied), and the few pixels of its edges that
        are partly see-through, in small pictures with an alpha per pixel. Blitting a picture with an alpha per pixel
        blends every pixel of it: the 13 keys and the song cards were 100 to 250 thousand of them a frame, a fifth of
        a Pi 3's frame on the play, lesson and song screens (load test of 18.11.2026). The same pixels: the inside is
        the color itself where the picture's alpha was 255, and the edges are the picture's own pixels."""
        import numpy as np
        pg = self.pg
        full = alpha == 255
        n_full = int(full.sum())
        if n_full < self.SPLIT_MIN:
            return spr
        w, h = spr.get_size()
        body = pg.Surface((w, h), 0, self.surf)
        key = tuple(255 - c for c in col)
        if body.map_rgb(key) == body.map_rgb(col):
            key = ((col[0] + 64) % 256, col[1], col[2])
        body.fill(col)
        try:
            px = pg.surfarray.pixels2d(body)
            px[~full] = body.map_rgb(key)
            del px
        except ValueError:                      # a format with no 2-D view: not split
            return spr
        body.set_colorkey(key, pg.RLEACCEL)
        pieces = [(body, 0, 0)]
        part = (alpha > 0) & ~full
        B, G = self.SPLIT_BAND, self.SPLIT_GAP
        for y0 in range(0, h, B):
            cols = np.nonzero(part[:, y0:y0 + B].any(axis=1))[0]
            if not len(cols):
                continue
            runs, a = [], int(cols[0])
            prev = a
            for c in cols[1:]:
                c = int(c)
                if c - prev > G:
                    runs.append((a, prev))
                    a = c
                prev = c
            runs.append((a, prev))
            bh = min(B, h - y0)
            for a, b in runs:
                pieces.append((spr.subsurface((a, y0, b - a + 1, bh)).copy(), a, y0))
        return pieces

    def _sprite_box(self, shapes, color, width, org=None):
        """The shapes in whole pixels relative to their picture's corner, the corner and the picture's size; None for a
        shape drawn the usual way."""
        ox = oy = 0
        if callable(org):
            org = org()                         # the batch's corner, worked out now (_polys_raw)
        if len(color) == 4 and color[3] < 255:
            # rounded as the usual way rounds them: from the corner of the copy it makes (_polys_raw), so a point
            # on a half pixel lands on the same pixel both ways
            ox, oy = org if org is not None else self._sprite_org(shapes, width)
        ishapes = [[(round(x - ox) + ox, round(y - oy) + oy) for x, y in p] for p in shapes]
        if width == 0 and any(len(p) < 3 for p in ishapes):
            return None, 0, 0, 0, 0
        if len(color) == 4 and color[3] < 255 and width == 0 and len(ishapes) == 1 and len(ishapes[0]) == 4 \
                and len({x for x, _ in ishapes[0]}) == 2 and len({y for _, y in ishapes[0]}) == 2:
            return None, 0, 0, 0, 0             # a plain rectangle with alpha: _solid_rect
        pad = int(width) + 2
        xs = [x for p in ishapes for x, _ in p]
        ys = [y for p in ishapes for _, y in p]
        mx, my = min(xs) - pad, min(ys) - pad
        w, h = max(xs) - mx + pad + 1, max(ys) - my + pad + 1
        if w * h > self.SPRITE_MAX:
            return None, 0, 0, 0, 0
        if width == 0 and Canvas.SMOOTH:
            # 22.12.2026 ("the circles and drawings are still not smooth"): the smooth fill takes the points where they
            # really are, not rounded to whole pixels first: rounded, a circle's rim stepped and wobbled however
            # finely its edge was then smoothed
            rel = tuple(tuple((x - mx, y - my) for x, y in p) for p in shapes)
        else:
            rel = tuple(tuple((x - mx, y - my) for x, y in p) for p in ishapes)
        return rel, mx, my, w, h

    @staticmethod
    def _sprite_org(shapes, width):
        """The corner of the copy the usual way makes for these shapes alone (_polys_raw)."""
        pad = int(width) + 2
        return (max(0, int(min(x for p in shapes for x, _ in p)) - pad),
                max(0, int(min(y for p in shapes for _, y in p)) - pad))

    def _make_sprite(self, rel, size, color, width=0):
        """The picture of shapes for _sprite: drawn the usual way (_polys_raw's loop) over black and over white."""
        try:
            import numpy as np
        except Exception:
            return None
        pg, out = self.pg, []
        col = tuple(color[:3])
        a = color[3] if len(color) == 4 else 255
        for back in (0, 255):
            under = pg.Surface(size, 0, self.surf)
            under.fill((back, back, back))
            tgt = under.copy() if a < 255 else under
            for pts in rel:
                if width == 0 and Canvas.SMOOTH and self._ss_fill(tgt, pts, 0, 0, col):
                    continue                     # the kept picture is drawn smooth too (22.12.2026)
                if width == 0:
                    ipts = [(round(x), round(y)) for x, y in pts]
                    pg.gfxdraw.filled_polygon(tgt, ipts, col)
                    pg.gfxdraw.aapolygon(tgt, ipts, col)
                else:
                    pg.draw.lines(tgt, col, False, list(pts), max(1, int(round(width))))
            if a < 255:
                tgt.set_alpha(a)
                under.blit(tgt, (0, 0))
            out.append(under)
        # over black a pixel is col * share, over white col * share + 255 * (1 - share): the difference is the screen.
        # Read in place (pixels3d) and subtracted straight into 16 bits: the same numbers as copying both pictures out
        # and widening each copy, without the 4 copies (a picture is made while a frame is drawn: on a Pi 3 each copy
        # counts). One channel at a time: numpy's max across the 3 channels of each pixel was most of the picture's time
        try:
            v0, v1 = pg.surfarray.pixels3d(out[0]), pg.surfarray.pixels3d(out[1])
        except ValueError:                      # a screen of 16 bits a pixel has no 3-byte view: copied out as before
            v0, v1 = pg.surfarray.array3d(out[0]), pg.surfarray.array3d(out[1])
        d = [np.subtract(v1[..., c], v0[..., c], dtype=np.int16) for c in range(3)]
        del v0, v1
        show = np.maximum(np.maximum(d[0], d[1]), d[2])
        if not show.min() < 255:
            return None                         # nothing of it shows
        spr = pg.Surface(size, pg.SRCALPHA, 32)
        spr.fill(col + (0,))
        alpha = np.clip(255 - show, 0, 255).astype(np.uint8)
        pg.surfarray.pixels_alpha(spr)[:] = alpha
        if a == 255 and Canvas.SPLIT:
            return self._split_sprite(spr, col, alpha)
        return spr

    STAMP_MIN = 600          # pixels: a smaller rectangle is filled at once, faster than blitting its stamp
    STAMP_MAX = 60000        # pixels: a filled shape up to this size is kept as a stamp (_fill); a bigger one is filled
    STAMPS_PX = 1500000      # pixels of all the stamps together (about 6 MB); past it they all start again

    def _fill(self, tgt, ipts, col, ck=None):
        """The inside of a polygon in one color, the same pixels as pygame.gfxdraw.filled_polygon. A rectangle filled
        again (the keys, the cards, the buttons: the same shape every frame, often at the same place) is
        filled once onto a stamp of its own size, the rest of the stamp a color it cannot have, and from then on the
        stamp is blitted with that color left out. filled_polygon works the shape out row by row, edge by edge,
        on every frame: in the load test on a Pi 3 it was half the time of a frame on the play and rest screens.
        The rows of a polygon depend only on its points relative to each other (the same whole-number steps moved
        by whole pixels), so the stamp holds exactly the pixels the fill would have set, wherever it is blitted.
        A shape seen for the first time is filled as before: one that moves or changes every frame never pays
        for a stamp it would not use again."""
        if ck is None or not Canvas.FAST:  # a shape worked out anew each frame (a circle, a line, a figure): as before
            self.pg.gfxdraw.filled_polygon(tgt, ipts, col)
            return
        col = tuple(col[:3])
        fmt = (tgt.get_bitsize(), tgt.get_masks())
        at = self._stamp_at.get((ck, col, fmt))
        if at is None:
            xs = [x for x, _ in ipts]
            ys = [y for _, y in ipts]
            mx, my = min(xs), min(ys)
            w, h = max(xs) - mx + 1, max(ys) - my + 1
            # the fill's work grows with the rows times the corners' points, the stamp's with the pixels: a tall
            # rounded shape (a key) is far quicker as a stamp, a wide low one (a card) is quicker filled
            if not self.STAMP_MIN <= w * h <= self.STAMP_MAX or w > 8 * len(ipts):
                if len(self._stamp_at) >= self.SHAPE_CACHE:
                    self._stamp_at.clear()
                self._stamp_at[(ck, col, fmt)] = (None, 0, 0)     # filled as before, without asking again
                self.pg.gfxdraw.filled_polygon(tgt, ipts, col)
                return
            rk = (tuple((x - mx, y - my) for x, y in ipts), col, fmt)
            stamp = self._stamps.get(rk)
            if stamp is None:
                if rk not in self._stamp_seen:
                    if len(self._stamp_seen) >= 2000:
                        self._stamp_seen.clear()
                    self._stamp_seen[rk] = True
                    self.pg.gfxdraw.filled_polygon(tgt, ipts, col)
                    return
                if self._stamps_px + w * h > self.STAMPS_PX:
                    self._stamps.clear()
                    self._stamp_at.clear()
                    self._stamps_px = 0
                stamp = self.pg.Surface((w, h), 0, tgt)
                off = (col[0] ^ 0x80, col[1] ^ 0x80, col[2] ^ 0x80)      # differs in the high bits: also at 16 bits
                stamp.fill(off)
                self.pg.gfxdraw.filled_polygon(stamp, list(rk[0]), col)
                stamp.set_colorkey(off)
                self._stamps[rk] = stamp
                self._stamps_px += w * h
            at = (stamp, mx, my)
            if len(self._stamp_at) >= self.SHAPE_CACHE:
                self._stamp_at.clear()
            self._stamp_at[(ck, col, fmt)] = at
        if at[0] is None:
            self.pg.gfxdraw.filled_polygon(tgt, ipts, col)
        else:
            tgt.blit(at[0], (at[1], at[2]))

    SOLID_ROWS = 32         # the height of a kept strip of one color (_solid_rect): the screen's width times this

    def _solid_rect(self, ipts, ox, oy, color):
        """A rectangle with alpha whose sides are straight up and across (a veil, a bar, a header): blended by
        blitting a kept strip of its color at its alpha, in steps down the rectangle, instead of copying the
        screen under it, filling the copy and blending the copy back. The same pixels: the polygon of a
        rectangle covers its corners' rows and columns, both included, and its outline lies on them, so the
        copy came back as the color inside and the screen itself outside; both ways blend the color into the
        screen with one SDL blit at the same alpha. On a Pi 3 the copy was a whole extra pass over the
        rectangle: the lesson's veil over the room is the whole screen. Returns False for any other shape."""
        if not Canvas.FAST:
            return False
        xs = sorted({x for x, _ in ipts})
        ys = sorted({y for _, y in ipts})
        if len(xs) != 2 or len(ys) != 2 or set(ipts) != {(x, y) for x in xs for y in ys}:
            return False
        x0, x1 = xs[0] + ox, xs[1] + ox
        y0, y1 = ys[0] + oy, ys[1] + oy
        w = x1 - x0 + 1
        sw = self.surf.get_width()
        key = (tuple(color[:3]), color[3], self.surf.get_bitsize(), self.surf.get_masks())
        strip = self._solid.get(key)
        if strip is None or strip.get_width() < w:
            if len(self._solid) >= 24:
                self._solid.clear()
            strip = self.pg.Surface((max(sw, w), self.SOLID_ROWS), 0, self.surf)
            strip.fill(color[:3])
            strip.set_alpha(color[3])
            self._solid[key] = strip
        y = y0
        while y <= y1:
            h = min(self.SOLID_ROWS, y1 - y + 1)
            self.surf.blit(strip, (x0, y), (0, 0, w, h))
            y += h
        return True

    # ---- shapes, all in plan units
    def fill(self, color):
        """The whole real screen, past the plan's edges too."""
        self.surf.fill(color[:3])

    # The corners' and the ellipses' cosines and sines, worked out once instead of on every shape of every frame:
    # the rest screen draws a few dozen of them 30 times a second, and on a Pi 4 the trigonometry alone was a good
    # part of the screen program's time there. The same numbers as before, from the same expressions.
    _CORNER = tuple(tuple((math.cos(math.radians(a0 + i * 15)), math.sin(math.radians(a0 + i * 15))) for i in range(7))
                    for a0 in (-90, 0, 90, 180))
    _UNIT = {}

    @classmethod
    def _unit(cls, n):
        u = cls._UNIT.get(n)
        if u is None:
            u = cls._UNIT[n] = tuple((math.cos(2 * math.pi * i / n), math.sin(2 * math.pi * i / n)) for i in range(n + 1))
        return u

    def _quick(self, key, color, width=0):
        """The kept picture of a shape drawn here before (_sprite), blitted before its points are even worked out.
        False when there is none: the shape is drawn the usual way (and kept from its second time)."""
        if color is None or not Canvas.FAST or self.moving:
            return False
        at = self._sprite_at.get((key, tuple(color), width))
        if not at or self.rec is not None or self.surf.get_flags() & self.pg.SRCALPHA:
            return False
        timing = Canvas.TIMING
        if timing is not None:
            t = time.perf_counter()
        if self.sig_on:
            self.sig = hash((self.sig, key, tuple(color), width))
        self._blit_sprite(at[0], at[1], at[2])
        if timing is not None:
            k = self._caller()
            timing[k] = timing.get(k, 0.0) + time.perf_counter() - t
        return True

    def _tkey(self):
        """Where the current transform puts things: part of every kept shape's key."""
        return (*self.m, self.scale, self.mirrored, self.ox, self.oy)

    def rect(self, x, y, w, h, color, r=0, width=0):
        if width:
            # 22.12.2026 ("not smooth, not a round shape"): an outline was pygame.draw.lines, with no smoothing at all,
            # and stepped on every corner. Now a filled band between the outline's outer and inner edge, smoothed on
            # both like any filled shape (_ring)
            key = ("rr", x, y, w, h, r, width, *self._tkey())
            if self._quick(key, color):
                return
            hw = width / 2
            outer, _ = self._rect_pts(x - hw, y - hw, w + width, h + width, r + hw if r else 0, 0)
            if w - width <= 0 or h - width <= 0:
                self._poly(outer, color, 0, key)
                return
            inner, _ = self._rect_pts(x + hw, y + hw, w - width, h - width, max(0.0, r - hw) if r else 0, 0)
            self._poly(self._ring(outer, inner), color, 0, key)
            return
        pts, key = self._rect_pts(x, y, w, h, r, width)
        if self._quick(key, color, 0):
            return
        self._poly(pts, color, 0, key)

    @staticmethod
    def _ring(outer, inner):
        """One polygon for the band between two closed outlines: around the outer one, across, back around the inner
        one the other way. Filled even-odd, the inside stays open; the crossing has no width."""
        outer, inner = list(outer), list(inner)
        return outer + [outer[0]] + inner[::-1] + [inner[-1]]

    def rects(self, boxes, color, r=0):
        """Filled rectangles of one color that do not touch (a row of squares): one call, and with alpha one copy
        of the screen under all of them and one blend back, instead of one of each per square. The same pixels as
        drawing them one by one: outside the shapes the copy is the screen itself, and nothing is drawn twice."""
        if not Canvas.FAST:
            for b in boxes:
                self.rect(*b, color, r)
            return
        shapes, keys = [], []
        for x, y, w, h in boxes:
            pts, key = self._rect_pts(x, y, w, h, r, 0)
            shapes.append(pts)
            keys.append(key)
        self._polys(shapes, color, 0, keys)

    def _rect_pts(self, x, y, w, h, r, width):
        # the same rectangle under the same transform is the same points: worked out once and kept (on a Pi 3 the
        # corners' points of the keys and cards were most of a frame of the play and lesson screens)
        key = (x, y, w, h, r, bool(width), *self.m, self.scale, self.mirrored, self.ox, self.oy)
        cache = self._shape_pts
        pts = cache.get(key)
        if pts is not None:
            return pts, key
        if r <= 0:
            pts = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
        else:
            r = min(r, w / 2, h / 2)
            pts = []
            for (cx, cy), corner in zip(((x + w - r, y + r), (x + w - r, y + h - r), (x + r, y + h - r), (x + r, y + r)),
                                        self._CORNER):
                for co, si in corner:
                    pts.append((cx + r * co, cy + r * si))
        if width:
            pts.append(pts[0])
        pts = self.Pmany(pts)
        if len(cache) >= self.SHAPE_CACHE:
            cache.clear()
        cache[key] = pts
        return pts, key

    def ellipse(self, cx, cy, rx, ry, color, rot=0.0, width=0):
        if width:
            # a ring: the band between two ellipses, smoothed as a filled shape (see rect). It was pygame.draw.lines,
            # 22.12.2026: "the lock is still pixelated"
            key = ("er", cx, cy, rx, ry, rot, width, *self._tkey())
            if self._quick(key, color):
                return
            hw = width / 2
            outer = self._ellipse_pts(cx, cy, rx + hw, ry + hw, rot)
            if rx - hw <= 0 or ry - hw <= 0:
                self._poly(outer, color, 0, key)
                return
            self._poly(self._ring(outer, self._ellipse_pts(cx, cy, rx - hw, ry - hw, rot)), color, 0, key)
            return
        key = ("e", cx, cy, rx, ry, rot, False, *self._tkey())
        if self._quick(key, color, 0):
            return
        self._poly(self._ellipse_pts(cx, cy, rx, ry, rot, False), color, 0, key)

    def circle(self, cx, cy, r, color, width=0):
        self.ellipse(cx, cy, r, r, color, 0.0, width)

    def polygon(self, pts, color):
        try:
            key = ("p", tuple(map(tuple, pts)), *self._tkey())
        except TypeError:
            key = None
        if key is not None and self._quick(key, color):
            return
        self._poly(self.Pmany(pts), color, 0, key)

    def _ellipse_pts(self, cx, cy, rx, ry, rot=0.0, closed=False):
        # a side every 2.5 pixels of the rim (21.12.2026, "the lock's circle is not a circle, it is shapes"): it was one
        # every 6.3, and a large ring showed its flat sides. A shape is kept after it is drawn (_quick): only once
        n = max(16, min(360, int(math.pi * (rx + ry) * self.k() / 2.5)))
        c, s = math.cos(rot), math.sin(rot)
        unit = self._unit(n)[:n + (1 if closed else 0)]
        if s == 0.0:                                   # no tilt of its own (nearly every circle and dot)
            return self.Pmany([(cx + rx * co, cy + ry * si) for co, si in unit])
        return self.Pmany([(cx + rx * co * c - ry * si * s, cy + rx * co * s + ry * si * c) for co, si in unit])

    def _line_shapes(self, x1, y1, x2, y2, width, start=True):
        dx, dy = x2 - x1, y2 - y1
        L = math.hypot(dx, dy) or 1e-6
        nx, ny = -dy / L * width / 2, dx / L * width / 2
        out = [[self.P(x1 + nx, y1 + ny), self.P(x2 + nx, y2 + ny), self.P(x2 - nx, y2 - ny), self.P(x1 - nx, y1 - ny)]]
        if start:
            out.append(self._ellipse_pts(x1, y1, width / 2, width / 2))
        out.append(self._ellipse_pts(x2, y2, width / 2, width / 2))
        return out

    def line(self, x1, y1, x2, y2, color, width=1.0):
        """A thick line with round ends, as a polygon so it tilts and mirrors with everything else."""
        key = ("l", x1, y1, x2, y2, width, *self._tkey())
        if self._quick(key, color):
            return
        self._polys(self._line_shapes(x1, y1, x2, y2, width), color, 0, None, key)

    def polyline(self, pts, color, width=1.0, key=None):
        if key is None:
            try:
                key = ("pl", tuple(map(tuple, pts)), width, *self._tkey())
            except TypeError:
                key = None
            if key is not None and self._quick(key, color):
                return
        shapes = []
        for i, ((a, b), (c, d)) in enumerate(zip(pts, pts[1:])):
            shapes += self._line_shapes(a, b, c, d, width, start=i == 0)
        self._polys(shapes, color, 0, None, key)

    def arc(self, cx, cy, r, a0, a1, color, width=2.0, ry=None):
        """An arc from angle a0 to a1 (radians, clockwise on screen, 0 to the right)."""
        key = ("a", cx, cy, r, a0, a1, width, ry, *self._tkey())
        if self._quick(key, color):
            return
        n = max(6, int(abs(a1 - a0) * max(r, ry or 0) * self.k() / 2.5))   # a side every 2.5 pixels, as _ellipse_pts
        ry = r if ry is None else ry
        # 22.12.2026 ("not smooth"): one band with round ends, smoothed on its edges as any filled shape. It was a
        # chain of short thick pieces, each with its own round ends, and the ring's edge came out lumpy
        hw = width / 2
        sgn = 1.0 if a1 >= a0 else -1.0
        angs = [a0 + (a1 - a0) * i / n for i in range(n + 1)]
        outer = [(cx + (r + hw) * math.cos(a), cy + (ry + hw) * math.sin(a)) for a in angs]
        inner = [(cx + max(0.0, r - hw) * math.cos(a), cy + max(0.0, ry - hw) * math.sin(a)) for a in reversed(angs)]

        def cap(a, ahead):
            # half a circle of the band's width at angle a, from the outer edge round to the inner one
            ux, uy = math.cos(a), math.sin(a)
            tx, ty = -uy * sgn * ahead, ux * sgn * ahead
            px, py = cx + r * ux, cy + ry * uy
            m = max(4, int(math.pi * hw * self.k() / 2.5))
            if ahead > 0:
                return [(px + hw * (ux * math.cos(math.pi * j / m) + tx * math.sin(math.pi * j / m)),
                         py + hw * (uy * math.cos(math.pi * j / m) + ty * math.sin(math.pi * j / m)))
                        for j in range(1, m)]
            return [(px + hw * (-ux * math.cos(math.pi * j / m) + tx * math.sin(math.pi * j / m)),
                     py + hw * (-uy * math.cos(math.pi * j / m) + ty * math.sin(math.pi * j / m)))
                    for j in range(1, m)]
        if abs(a1 - a0) >= 2 * math.pi - 1e-6:
            self._poly(self.Pmany(self._ring(outer, inner[::-1])), color, 0, key)
            return
        pts = outer + cap(a1, 1) + inner + cap(a0, -1)
        self._poly(self.Pmany(pts), color, 0, key)


    def glow(self, cx, cy, r, color, alpha_in=0.9):
        """A soft round light: a few rings, faint outside, strong in the middle."""
        for i in range(10, 0, -1):
            a = int(255 * alpha_in * (1 - i / 10) ** 2 * 0.5)
            self.circle(cx, cy, r * i / 10, color[:3] + (a,))

    def image(self, img, x, y, w, h):
        timing = Canvas.TIMING
        if timing is None:
            return self._image_raw(img, x, y, w, h)
        t = time.perf_counter()
        try:
            return self._image_raw(img, x, y, w, h)
        finally:
            k = self._caller()
            timing[k] = timing.get(k, 0.0) + time.perf_counter() - t

    def _image_raw(self, img, x, y, w, h):
        """A picture into a plan box, scaled once, in real pixels."""
        (x0, y0), (x1, y1) = self.P(x, y), self.P(x + w, y + h)
        x0, x1 = sorted((x0, x1))
        size = (max(1, int(x1 - x0)), max(1, int(y1 - y0)))
        iw, ih = img.get_size()
        if self.sig_on:
            self.sig = hash((self.sig, id(img), size, int(x0), int(y0)))
        if abs(iw - size[0]) <= 2 and abs(ih - size[1]) <= 2:
            # a video frame already at the screen's size: copied, not scaled
            self.surf.blit(img, (int(x0 + (size[0] - iw) / 2), int(y0 + (size[1] - ih) / 2)))
            return
        # a still picture is drawn every frame: it is scaled once and kept until it or the box changes
        kept = getattr(self, "_img_kept", None)
        if kept is None or kept[0] is not img or kept[1] != size:
            kept = self._img_kept = (img, size, self.pg.transform.smoothscale(img, size))
        self.surf.blit(kept[2], (int(x0), int(y0)))

    # ---- text
    def _runs(self, s):
        out, cur, kind = [], "", None
        for ch in s:
            k = self.fonts.route(ch)
            if isinstance(k, tuple):                # in no font: a quiet "?"
                k, ch = k[0], "?"
            if k is None:                           # emoji parts, joiners: left out
                continue
            if k != kind and cur:
                out.append((cur, kind))
                cur = ""
            cur, kind = cur + ch, k
        if cur:
            out.append((cur, kind))
        # spaces and punctuation between two Hebrew runs stay Hebrew, so words keep their spacing
        return out

    def render(self, s, size, color, bold=False):
        """One line of text as an image at the real pixel size, in display order. Lines repeat
        from frame to frame, so each one is drawn once and kept (a few hundred at most)."""
        # the small lines (13 and under: the gray explanations, labels and notes) one size up: they were
        # hard to read on the 5". Measured the same way, so everything that fits text to a place still fits.
        if size <= 13:
            size += 1
        if self.zoom != 1.0:
            # the text of the screens grows with the setting; the big titles and clocks only by half of it
            size = size * (self.zoom if size <= 22 else 1 + (self.zoom - 1) / 2)
        key = (str(s), size, tuple(color), bold, self.scale)
        self._last_key = key
        img = self._cache.get(key)
        if img is None:
            if len(self._cache) >= CACHE_MAX:
                # the oldest lines go (the dict keeps insertion order), never the whole cache at once: all the
                # lines of a screen drawn again in one frame was a hitch of 100 ms and more on the Pi
                for old in list(itertools.islice(self._cache, CACHE_DROP)):
                    del self._cache[old]
            img = self._cache[key] = self._render(str(s), size, color, bold)
        return img

    def _render(self, s, size, color, bold):
        if HEB.search(s):
            s = in_order(s)
        px = size * self.scale
        imgs = []                                   # (image, gap before it): spaces at a run's edges are kept as gaps
        gap = 0
        for t, kind in self._runs(s) or [("", "lat")]:
            f = self.fonts.get(px * (0.85 if kind == "sym" else 1), bold, kind == "heb", kind == "sym", kind == "jp")
            body = t.strip(" ")
            sp = f.size(" ")[0]
            gap += sp * (len(t) - len(t.lstrip(" ")))
            if body:
                imgs.append((f.render(body, True, color[:3]), gap))
                gap = sp * (len(t) - len(t.rstrip(" ")))
        if not imgs:
            imgs.append((self.fonts.get(px, bold, False, False).render("", True, color[:3]), 0))
        hgt = max(i.get_height() for i, _ in imgs)
        out = self.pg.Surface((max(1, int(sum(i.get_width() + g for i, g in imgs))), hgt), self.pg.SRCALPHA)
        x = 0
        for i, g in imgs:
            x += g
            out.blit(i, (int(x), (hgt - i.get_height()) // 2))
            x += i.get_width()
        if len(color) == 4 and color[3] < 255:
            out.set_alpha(color[3])
        return out

    def measure(self, s, size, bold=False):
        """The width of a line, in plan units."""
        return self.render(s, size, (0, 0, 0), bold).get_width() / self.scale

    def text(self, s, x, y, size, color, bold=False, align="left"):
        timing = Canvas.TIMING
        if timing is None:
            return self._text_raw(s, x, y, size, color, bold, align)
        t = time.perf_counter()
        try:
            return self._text_raw(s, x, y, size, color, bold, align)
        finally:
            k = self._caller()
            timing[k] = timing.get(k, 0.0) + time.perf_counter() - t

    def _text_raw(self, s, x, y, size, color, bold=False, align="left"):
        """A line whose baseline sits at plan y. In Hebrew, x and the alignment mirror."""
        img = self.render(s, size, color, bold)
        w = img.get_width() / self.scale
        al = align
        if self.mirrored:
            x = W - x
            al = {"left": "right", "right": "left"}.get(al, al)
        left = x if al == "left" else x - w if al == "right" else x - w / 2
        # the transform's translation applies (characters' speech bubbles); rotation does not
        a, b, c, d, e, f = self.m
        left, y2 = left + (e if not self.mirrored else -e), y + f
        px, py = self.ox + left * self.scale, self.oy + y2 * self.scale - img.get_height() * 0.78
        if self.sig_on:
            self.sig = hash((self.sig, self._last_key, int(px), int(py)))
        self.surf.blit(img, (int(px), int(py)))
        if self.rec is not None:
            self.rec.append((px - 2, py - 2, px + img.get_width() + 2, py + img.get_height() + 2))
        return w

    def outlined(self, s, x, y, size, color, edge, offsets, bold=True, align="left"):
        """A line with its edge around it (offsets: where the edge is drawn, in plan pixels), as text() draws it
        with the edge drawn first at each offset, but made once into one picture: a caption over a moving scene
        was 9 lines blitted on every frame."""
        key = (str(s), size, tuple(color), tuple(edge), bold, offsets, self.scale, self.zoom)
        img = self._outlined.get(key)
        base = self.render(s, size, color, bold)
        if img is None:
            under = self.render(s, size, edge, bold)
            pad = int(math.ceil(max(max(abs(dx), abs(dy)) for dx, dy in offsets) * self.scale)) + 1
            img = self.pg.Surface((base.get_width() + 2 * pad, base.get_height() + 2 * pad), self.pg.SRCALPHA)
            for dx, dy in offsets:
                img.blit(under, (pad + int(dx * self.scale), pad + int(dy * self.scale)))
            img.blit(base, (pad, pad))
            if len(self._outlined) > 300:
                self._outlined.clear()
            self._outlined[key] = img
        pad = (img.get_width() - base.get_width()) // 2
        w = base.get_width() / self.scale
        al = align
        if self.mirrored:
            x = W - x
            al = {"left": "right", "right": "left"}.get(al, al)
        left = x if al == "left" else x - w if al == "right" else x - w / 2
        a, b, c, d, e, f = self.m
        left, y2 = left + (e if not self.mirrored else -e), y + f
        px, py = self.ox + left * self.scale, self.oy + y2 * self.scale - base.get_height() * 0.78
        if self.sig_on:
            self.sig = hash((self.sig, key, int(px), int(py)))
        self.surf.blit(img, (int(px) - pad, int(py) - pad))
        if self.rec is not None:
            self.rec.append((px - pad - 2, py - pad - 2, px + base.get_width() + pad + 2, py + base.get_height() + pad + 2))
        return w

    def ticker(self, s, x, y, max_w, size, color, t, bold=False):
        """One line that does not fit its place scrolls slowly inside it, whole, instead of being cut:
        it waits at its start, moves to its end, waits, and starts over. A line that fits is plain text.
        In Hebrew the window mirrors like any text and the line starts from its right end."""
        if self.measure(s, size, bold) <= max_w:
            return self.text(s, x, y, size, color, bold)
        img = self.render(s, size, color, bold)
        iw, ih = img.get_width(), img.get_height()
        ww = int(max_w * self.scale)
        over = iw - ww
        # about 40 pixels a second, as a whole number of pixels on every frame: 40 a second at 30 frames was 1 or
        # 2 pixels a frame in turn, which read as a shake (18.11.2026). Timed from the line's first frame, so a
        # step never falls between two frames.
        rate = max(1, self.frame_rate)
        step = max(1, round(40 * self.scale / rate))
        speed = step * rate                           # pixels a second
        run = over / speed
        cycle = 1.5 + run + 1.5
        key = (str(s), size, bold, max_w)            # not its place: a line in a list that glides keeps its time
        t0 = self._tick_t0.get(key)
        if t0 is None:
            if len(self._tick_t0) > 200:
                self._tick_t0.clear()
            t0 = self._tick_t0[key] = t
        ph = (t - t0) % cycle
        o = 0 if ph < 1.5 else over if ph > 1.5 + run else min(over, step * round((ph - 1.5) * rate))
        if self.mirrored:
            left = W - x - max_w
            src_x = over - o                          # Hebrew is read from the right: start at the right end
        else:
            left = x
            src_x = o
        a, b, c, d, e, f = self.m
        px = self.ox + (left + (e if not self.mirrored else -e)) * self.scale
        py = self.oy + (y + f) * self.scale - ih * 0.78
        if self.sig_on:
            self.sig = hash((self.sig, self._last_key, int(px), int(py), int(src_x), ww))
        self.surf.blit(img, (int(px), int(py)), self.pg.Rect(int(src_x), 0, ww, ih))
        return max_w

    def wrap(self, s, max_w, size, bold=False):
        lines, line = [], ""
        for word in str(s).split(" "):
            t = f"{line} {word}" if line else word
            if line and self.measure(t, size, bold) > max_w:
                lines.append(line)
                line = word
            else:
                line = t
        if line:
            lines.append(line)
        # A Hebrew sentence that ends in an English word ("... דרך MQTT."): that word alone on the last line has no
        # Hebrew to set its direction, and stood there as ".MQTT", cut off from its sentence. The last word of the
        # line before comes down with it, when the two still fit
        heb = lambda x: any("\u0590" <= ch <= "\u05ff" for ch in x)
        if len(lines) > 1 and heb(lines[-2]) and not heb(lines[-1]):
            words = lines[-2].split(" ")
            k = len(words) - 1
            while k > 0 and not heb(words[k]):
                k -= 1                              # the English words before it come down too ("Your piano")
            moved = " ".join(words[k:] + [lines[-1]])
            if k > 0 and self.measure(moved, size, bold) <= max_w:
                lines[-2:] = [" ".join(words[:k]), moved]
        return lines

    def drawable(self, s):
        """s without the characters no font here has, which would show as "?": the emoji at the start of the
        lesson engine's titles ("🔹 Part 1 of 22") came out as a question mark beside the part. Spaces left at
        an end go too."""
        return "".join(ch for ch in str(s) if not isinstance(self.fonts.route(ch), tuple)).strip()

    def fit(self, s, max_w, size, bold=False, end=False):
        """A long text keeps its start and loses its end, marked with …. end=True is for a path or the
        text being typed, where the end is what matters: the start is cut instead."""
        s = str(s)
        if self.measure(s, size, bold) <= max_w:
            return s
        if end:
            while len(s) > 4 and self.measure("…" + s, size, bold) > max_w:
                s = s[1:]
            return "…" + s
        while len(s) > 4 and self.measure(s + "…", size, bold) > max_w:
            s = s[:-1]
        s = s.rstrip()
        # a Hebrew line cut inside a Latin name: the … stays at the cut. Without the invisible mark (taken out in
        # _render) it went to the name's other side, "…Go tell aunt rh", as if its start had been cut
        mark = "\u200e" if s[-1:].isascii() and s[-1:].isalpha() and HEB.search(s) else ""
        return s + "…" + mark
