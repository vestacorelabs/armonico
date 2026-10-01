#!/usr/bin/env python3
"""reset_screen.py - the screen of the full reset (device/full_reset.sh).

While the full reset runs, the program and its screens are deleted and installed again, so this
small screen shows the steps instead. It runs as root with the system's own Python and pygame,
from a folder in /var/lib/armonico-reset that holds a copy of this file, the fonts and the logo. The purge takes
pygame's package away while it runs; what it has loaded stays in memory, and if it stops anyway,
full_reset.sh starts it again after the install. It draws what full_reset.sh writes into status.json:

  {"lang": "he", "step": 2, "state": "running" | "done" | "failed" | "nonet" | "cancelled",
   "line": "...", "source": "..."}

nonet and cancelled come before anything is deleted: the device goes back to its own screen.

    python3 reset_screen.py FOLDER          on the screen, until full_reset.sh stops it
    python3 reset_screen.py FOLDER --png F  one frame into an image, for a look without a screen
"""
import json
import math
import os
import sys
import time
from pathlib import Path

W, H = 800, 480
NIGHT, PANEL, INK, DIM, GOLD, MINT, RED = (13, 20, 36), (22, 31, 51), (233, 237, 245), (141, 151, 171), \
    (232, 182, 79), (142, 227, 184), (240, 120, 110)

STEPS = {
    "en": [("Getting ready", "a copy of the installer is kept outside the program"),
           ("Packages and version", "looks for a newer version and gets the packages. No network: from the kit kept on the device"),
           ("Deleting", "program, data, backups and system packages"),
           ("Installing again", "the same way as a first install"),
           ("Starting again", "the setup opens by itself")],
    "he": [("הכנה", "עותק של ההתקנה נשמר מחוץ לתוכנה"),
           ("חבילות וגרסה", "בודק גרסה חדשה ומכין חבילות. בלי רשת: מהערכה השמורה במכשיר"),
           ("מחיקה", "תוכנה, נתונים, גיבויים וחבילות מערכת"),
           ("התקנה מחדש", "כמו בהתקנה ראשונה"),
           ("הפעלה מחדש", "אשף ההגדרה ייפתח מעצמו")],
}
TEXT = {
    "en": {"title": "Full reset", "keep": "The device is deleted and installed again. Do not turn it off or unplug it",
           "done": "Done. Starting again…", "failed": "The reset stopped", "how": "The log, and the install by hand:",
           "nonet": "No network and no kit on the device. Nothing was deleted", "cancelled": "Canceled. Nothing was deleted",
           "back": "Back to the device in a moment", "now": "What is happening now", "step": "Step {n} of {m}"},
    "he": {"title": "איפוס מלא", "keep": "המכשיר נמחק ומותקן מחדש. לא לכבות ולא לנתק מחשמל",
           "done": "הסתיים. מופעל מחדש…", "failed": "האיפוס נעצר", "how": "הלוג, וההתקנה הידנית:",
           "nonet": "אין רשת ואין ערכה במכשיר. שום דבר לא נמחק", "cancelled": "בוטל. שום דבר לא נמחק",
           "back": "חוזרים למכשיר בעוד רגע", "now": "מה קורה עכשיו", "step": "שלב {n} מתוך {m}"},
}


def bidi(s, he):
    """Hebrew in display order (python-bidi, copied next to this file before the program went)."""
    if not he:
        return s
    try:
        from bidi.algorithm import get_display
        return get_display(s, base_dir="R")
    except Exception:
        return s


class Screen:
    def __init__(self, pg, folder, surf):
        self.pg, self.dir, self.surf = pg, Path(folder), surf
        self.fonts = {}
        self.logo = self.vcl = None
        self.lines = []                              # the lines the installer wrote, for the live log (the last LOG_KEEP)
        self.scroll = 0                              # lines scrolled back from the newest; 0 follows the newest
        self.drag = None                             # (y where the finger went down, scroll then)
        self.touched = 0.0                           # when the log was last scrolled: it follows again after a while
        self.shown = None                            # the percent as drawn: it moves toward the step's, never back
        self.step_seen, self.step_t0, self.last_t = None, 0.0, None
        self._smooth = {}                            # shapes drawn at 4x and scaled down, kept by what they show
        for attr, name in (("logo", "logo.png"), ("vcl", "vcl.png")):
            try:
                setattr(self, attr, pg.image.load(str(self.dir / name)).convert_alpha())
            except Exception:
                pass

    def font(self, size, bold=False, hebrew=False, symbol=False):
        key = (size, bold, hebrew, symbol)
        if key not in self.fonts:
            names = (["DejaVuSans-Bold.ttf"] if symbol else []) + \
                    (["Heebo-Hebrew-Bold.ttf" if bold else "Heebo-Hebrew-Medium.ttf"] if hebrew else []) + \
                    ["Heebo-Bold.ttf" if bold else "Heebo-Medium.ttf", "Heebo-Regular.ttf"]
            path = next((str(self.dir / n) for n in names if (self.dir / n).exists()), None)
            if symbol and path is None and Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf").exists():
                path = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
            self.fonts[key] = self.pg.font.Font(path, size)
        return self.fonts[key]

    def text(self, s, x, y, size, color, bold=False, align="left", he=False):
        heb = he and any("֐" <= ch <= "׿" for ch in s)
        line = bidi(s, heb)
        # Hebrew letters from the Hebrew file, everything else (digits, commas, Latin) from the Latin one:
        # the Hebrew file has no punctuation, and a comma came out as a box
        runs, cur, kind = [], "", None
        for ch in line:
            k = "heb" if "֐" <= ch <= "׿" else ("sp" if ch == " " else "lat")
            if k == "sp":
                k = kind or "lat"
            if k != kind and cur:
                runs.append((cur, kind))
                cur = ""
            cur, kind = cur + ch, k
        if cur:
            runs.append((cur, kind))
        imgs = [self.font(size, bold, k == "heb").render(r, True, color) for r, k in runs] or \
            [self.font(size, bold).render("", True, color)]
        img = self.pg.Surface((sum(i.get_width() for i in imgs), max(i.get_height() for i in imgs)), self.pg.SRCALPHA)
        xx = 0
        for i in imgs:
            img.blit(i, (xx, 0))
            xx += i.get_width()
        if align == "right":
            x -= img.get_width()
        elif align == "center":
            x -= img.get_width() // 2
        self.surf.blit(img, (int(x), int(y - img.get_height() * 0.78)))
        return img.get_width()

    # 21.12.2026 ("the circle is not smooth, it looks drawn from particles"): the ring and the marks were rows of small
    # circles with hard edges. Now each is drawn 4 times bigger and scaled down, so its edges are smooth, and kept: the
    # same picture is not drawn again
    SS = 4

    def smooth(self, key, size, paint):
        img = self._smooth.get(key)
        if img is None:
            if len(self._smooth) > 400:
                self._smooth.clear()
            big = self.pg.Surface((size * self.SS, size * self.SS), self.pg.SRCALPHA)
            paint(big, self.SS)
            img = self._smooth[key] = self.pg.transform.smoothscale(big, (size, size))
        return img

    def band(self, surf, cx, cy, r, w, a0, a1, color):
        """A band along a circle from angle a0 to a1 (radians, clockwise from the top), its ends rounded."""
        pg = self.pg
        steps = max(2, int(abs(a1 - a0) / (2 * math.pi) * 180))
        pts = lambda rr, rev: [(cx + rr * math.sin(a), cy - rr * math.cos(a))
                               for a in ((a0 + (a1 - a0) * k / steps) for k in (range(steps, -1, -1) if rev else range(steps + 1)))]
        pg.draw.polygon(surf, color, pts(r + w / 2, False) + pts(r - w / 2, True))
        for a in (a0, a1):
            pg.draw.circle(surf, color, (cx + r * math.sin(a), cy - r * math.cos(a)), w / 2)

    def mark(self, kind, cx, cy, t):
        n = 26                                       # the picture's size: a mark of radius 11 and a little room
        if kind == "done":
            def paint(b, k):
                self.pg.draw.circle(b, MINT, (n * k / 2, n * k / 2), 11 * k)
                c = n * k / 2
                self.pg.draw.lines(b, NIGHT, False, [(c - 5 * k, c), (c - 1 * k, c + 4 * k), (c + 6 * k, c - 4 * k)], 3 * k)
            img = self.smooth(("done",), n, paint)
        elif kind == "failed":
            def paint(b, k):
                c = n * k / 2
                self.pg.draw.circle(b, RED, (c, c), 11 * k)
                self.pg.draw.line(b, NIGHT, (c - 4 * k, c - 4 * k), (c + 4 * k, c + 4 * k), 3 * k)
                self.pg.draw.line(b, NIGHT, (c + 4 * k, c - 4 * k), (c - 4 * k, c + 4 * k), 3 * k)
            img = self.smooth(("failed",), n, paint)
        elif kind == "running":
            # a gold arc that turns, the same smooth line as the progress ring (it was 8 dots)
            step = int(t * 36) % 36                  # 36 positions a turn, a turn a second
            a = step * 2 * math.pi / 36

            def paint(b, k):
                c = n * k / 2
                self.band(b, c, c, 8 * k, 3.2 * k, 0, 2 * math.pi, (52, 62, 84))
                self.band(b, c, c, 8 * k, 3.2 * k, a, a + 4.2, GOLD)
            img = self.smooth(("run", step), n, paint)
        else:
            img = self.smooth(("wait",), n, lambda b, k: self.pg.draw.circle(b, (60, 70, 92), (n * k / 2, n * k / 2), 5 * k))
        self.surf.blit(img, (cx - n // 2, cy - n // 2))

    def logo_at(self, img, cy, h):
        """A logo of height h centered on the screen, its proportions kept."""
        if img is None:
            return
        w = max(1, int(img.get_width() * h / img.get_height()))
        self.surf.blit(self.pg.transform.smoothscale(img, (w, h)), ((W - w) // 2, cy))

    def ring(self, cx, cy, r, frac, color):
        """The progress ring: a track, and the done part of it drawn clockwise from the top, with round ends."""
        frac = max(0.0, min(1.0, frac))
        n = 2 * r + 16
        q = int(frac * 1000)

        def paint(b, k):
            c = n * k / 2
            self.band(b, c, c, (r - 5) * k, 10 * k, 0, 2 * math.pi, PANEL)
            if q:
                self.band(b, c, c, (r - 5) * k, 10 * k, 0, 2 * math.pi * q / 1000, color)
        self.surf.blit(self.smooth(("ring", r, q, color), n, paint), (cx - n // 2, cy - n // 2))

    # the seconds a step takes, about: the percent goes on within the step by these, so it moves all the time
    # (21.12.2026: "it jumps at once from 0 to 50 to 70"). It slows near the step's end and waits there for the next
    STEP_SECS = (10, 60, 60, 300, 30)

    def percent(self, step, state, n, t):
        if state == "done":
            target = 1.0
        else:
            if step != self.step_seen:
                self.step_seen, self.step_t0 = step, t
            secs = self.STEP_SECS[min(step, len(self.STEP_SECS) - 1)]
            inside = 0.0 if state != "running" else 0.92 * (1 - math.exp(-(t - self.step_t0) / secs))
            target = min(1.0, (step + inside) / n)
        dt = 0.05 if self.last_t is None else max(0.0, t - self.last_t)
        self.last_t = t
        if self.shown is None:
            self.shown = target
        elif target > self.shown:
            self.shown = min(target, self.shown + max(0.002, (target - self.shown) * min(1.0, dt * 2.5)))
        return self.shown

    def on_event(self, e, now):
        """A finger dragged in the log's box, a mouse, or a wheel: the log scrolls back.
        24.12.2026 ("the touch does not scroll at all"): on the device's screen (KMS) a touch comes as FINGER events,
        with x and y as fractions of the screen, and SDL makes no mouse of it; only the mouse was read here. The main
        screen reads the fingers too (ui/app.py). A mouse event SDL made from a touch (e.touch) is left out, so one
        drag is not read twice."""
        pg = self.pg
        x, y, w, h = LOG_BOX
        most = max(0, len(self.lines) - LOG_ROWS)
        finger_motion = getattr(pg, "FINGERMOTION", -4)
        if e.type in (pg.FINGERDOWN, pg.FINGERUP, finger_motion):
            sw, sh = self.surf.get_size()
            kind = {pg.FINGERDOWN: "down", pg.FINGERUP: "up"}.get(e.type, "move")
            px, py = e.x * sw, e.y * sh
        elif e.type in (pg.MOUSEBUTTONDOWN, pg.MOUSEBUTTONUP, pg.MOUSEMOTION) and not getattr(e, "touch", False):
            if e.type != pg.MOUSEMOTION and getattr(e, "button", 1) != 1:
                return
            kind = {pg.MOUSEBUTTONDOWN: "down", pg.MOUSEBUTTONUP: "up"}.get(e.type, "move")
            px, py = e.pos
        else:
            kind = None
        if kind == "down" and x <= px <= x + w and y <= py <= y + h:
            self.drag = (py, self.scroll)
        elif kind == "up":
            self.drag = None
        elif kind == "move" and self.drag:
            y0, s0 = self.drag
            self.scroll = max(0, min(most, s0 + round((py - y0) / LOG_STEP)))
            self.touched = now
        elif e.type == pg.MOUSEWHEEL:
            self.scroll = max(0, min(most, self.scroll + e.y))
            self.touched = now

    def draw(self, st, t):
        lang = "he" if st.get("lang") == "he" else "en"
        he = lang == "he"
        tx, steps = TEXT[lang], STEPS[lang]
        step, state = int(st.get("step", 0)), st.get("state", "running")
        s = self.surf
        s.fill(NIGHT)
        stopped = state in ("failed", "nonet", "cancelled")
        # the header, centered: the Armonico logo, the title, and the line that says what is going on
        # the logos big enough to read and clear of the screen's edges: at 26 and 22 high they were hard to make
        # out, and pressed against the top and the bottom edge, where the frame of the screen covers a little
        self.logo_at(self.logo, 14, 42)
        self.text(tx["title"], W // 2, 80, 22, INK, True, "center", he)
        warn = tx.get(state) if stopped else tx["done"] if state == "done" else tx["keep"]
        self.text(warn, W // 2, 100, 14, RED if stopped else MINT if state == "done" else GOLD, True, "center", he)
        # the ring on the side away from the reading side, with the percent and the step in it
        frac = self.percent(step, state, len(steps), t)
        cx, cy = (130 if he else W - 130), 228
        self.ring(cx, cy, 80, frac, RED if stopped else MINT if state == "done" else GOLD)
        self.text(f"{int(frac * 100)}%", cx, cy + 8, 36, INK, True, "center")
        self.text(tx["step"].format(n=min(step + 1, len(steps)), m=len(steps)) if state != "done" else "", cx, cy + 32, 13,
                  DIM, False, "center", he)
        # the steps, on the reading side
        right = W - 20 if he else 20
        al = "right" if he else "left"
        y0 = 124                                     # clear of the line under the title
        for i, (name, sub) in enumerate(steps):
            y = y0 + i * 40
            kind = ("failed" if stopped else "running") if i == step and state != "done" else \
                "done" if i < step or state == "done" else "waiting"
            if i == step and state != "done":
                self.pg.draw.rect(s, PANEL, (260 if he else 16, y - 4, 524, 40), border_radius=12)
            mx = right - 18 if he else right + 18
            self.mark(kind, mx, y + 18, t)
            nx = right - 46 if he else right + 46
            self.text(name, nx, y + 16, 17, INK if kind != "waiting" else DIM, True, al, he)
            self.text(sub, nx, y + 34, 12, DIM, False, al, he)
        # the live log: the last lines the installer wrote, each with a dot (done green, now gold)
        line = "" if state == "nonet" else str(st.get("line", ""))[:100]
        if line and (not self.lines or self.lines[-1] != line):
            self.lines = (self.lines + [line])[-LOG_KEEP:]
            if self.scroll:                          # scrolled back: the same lines stay in view as new ones come
                self.scroll = min(self.scroll + 1, max(0, len(self.lines) - LOG_ROWS))
        if self.scroll and not self.drag and t - self.touched > FOLLOW_AFTER:
            self.scroll = 0
        if state in ("nonet", "cancelled"):
            self.text(tx["back"], W // 2, 376, 15, INK, True, "center", he)
        elif state == "failed":
            self.text(tx["how"], W // 2, 356, 13, INK, True, "center", he)
            self.text("/var/lib/armonico-reset/reset.log", W // 2, 378, 12, INK, False, "center")
            self.text("cd /var/lib/armonico-reset/src && sudo ./install.sh --device", W // 2, 398, 12, INK, False, "center")
        else:
            bx, by, bw, bh = LOG_BOX
            self.text(tx["now"], right, by - 6, 12, DIM, False, al, he)
            self.pg.draw.rect(s, (10, 16, 29), LOG_BOX, border_radius=12)
            end = len(self.lines) - self.scroll
            shown = self.lines[max(0, end - LOG_ROWS):end]
            for i, ln in enumerate(shown):
                last = self.scroll == 0 and i == len(shown) - 1
                col = (MINT if state == "done" else GOLD) if last else MINT
                yy = by + 18 + i * LOG_STEP
                self.pg.draw.circle(s, col, (40, yy - 4), 3)
                self.text(ln, 52, yy, 12, INK if last else DIM, False, "left")
            if len(self.lines) > LOG_ROWS:           # a thin bar on the box's edge: where in the log this is
                track = bh - 16
                size = max(12, track * LOG_ROWS // len(self.lines))
                pos = (track - size) * (1 - self.scroll / max(1, len(self.lines) - LOG_ROWS))
                self.pg.draw.rect(s, (44, 53, 73), (bx + bw - 8, by + 8 + int(pos), 3, size), border_radius=2)
        # the footer: the Vesta Core Labs logo alone. The line above it (where the install comes from, and the
        # power-cut note) pressed against it and said little (21.12.2026): it is gone, the log tells where it comes from
        self.logo_at(self.vcl, 444, 30)


LOG_BOX = (24, 344, W - 48, 94)                  # the live log's box: 6 lines (21.12.2026: "1-2 more lines")
LOG_ROWS, LOG_STEP, LOG_KEEP = 6, 14, 300
FOLLOW_AFTER = 8.0                                 # seconds after the last scroll: back to the newest lines


def read_status(folder):
    try:
        return json.loads((Path(folder) / "status.json").read_text())
    except (OSError, ValueError):
        return {}


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    folder = Path(sys.argv[1])
    sys.path.insert(0, str(folder / "lib"))          # python-bidi, copied before the program went
    png = sys.argv[3] if len(sys.argv) == 4 and sys.argv[2] == "--png" else None
    if png:
        os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    else:
        os.environ.setdefault("SDL_VIDEODRIVER", "kmsdrm")
        os.environ.setdefault("SDL_RENDER_VSYNC", "1")
    import pygame as pg
    pg.display.init()
    pg.font.init()
    if png:
        surf = pg.display.set_mode((W, H))
    else:
        # the device's own 5" first: on a Pi 4 the HDMI ports come before the DSI in SDL's list
        sizes = []
        try:
            sizes = [tuple(x) for x in pg.display.get_desktop_sizes()]
        except Exception:
            pass
        idx = next((i for i, sz in enumerate(sizes) if sz in ((800, 480), (480, 800))), max(0, len(sizes) - 1))
        try:
            surf = pg.display.set_mode((W, H), pg.FULLSCREEN, display=idx)
        except Exception:
            surf = pg.display.set_mode((W, H), pg.FULLSCREEN)
        pg.mouse.set_visible(False)
    scr = Screen(pg, folder, surf)
    t0 = time.monotonic()
    if png:
        scr.draw(read_status(folder), 0.3)
        pg.image.save(surf, png)
        return
    clock = pg.time.Clock()
    st = {}
    while True:
        now = time.monotonic() - t0
        for e in pg.event.get():
            if e.type == pg.QUIT:
                return
            scr.on_event(e, now)
        # the last status stays on the screen when the file is gone (the reset deletes its folder last)
        st = read_status(folder) or st
        scr.draw(st, time.monotonic() - t0)
        pg.display.flip()
        if st.get("quit"):
            return
        clock.tick(20)


if __name__ == "__main__":
    main()
