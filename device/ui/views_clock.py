"""The time picker: a round clock as on Android (24.12.2026, demo 2 approved: armonico_time_picker_demo_2.html).

Before, a time was set with 4 buttons in the setup (an hour or 5 minutes each way) and with ◂ ▸ in steps of 5
minutes for the alarm and night mode's hours. Now one clock for all of them: the time large on one side, the
dial on the other. The hours first, outer ring 12 and 1 to 11, inner ring 00 and 13 to 23, as Android's 24-hour
clock; lifting the finger turns it to the minutes, any minute. A touch on the hour or the minutes beside it turns to
that one. The buttons under the screen: ▼▲ move what is chosen by one, ✓ goes from the hours to the minutes and
from the minutes ends, ☰ goes back with nothing changed.

The time and the dial never mirror (3 is on the right in Hebrew too): they are drawn in physical coordinates.

self.clk while a clock is open: {"h", "m", "mode": "h" or "m", "drag", "box": the dial's centre and radius in the
plan, "done": called with the minutes of the day, "title", "back": the view to go back to (None in the setup)}.
"""
import math
import time

from .canvas import W, H
from .widgets import BAR

R_FACE, R_OUT, R_IN = 128, 102, 66        # the dial, the outer ring of numbers, the inner one (hours 00, 13-23)


def angle_of(i, of):
    return (i / of) * 2 * math.pi - math.pi / 2


def hour_at(dx, dy):
    """The hour under a point of the dial (from its centre): the ring by the distance, as Android's 24-hour clock."""
    a = (math.atan2(dy, dx) + math.pi / 2) % (2 * math.pi)
    i = int(round(a / (2 * math.pi) * 12)) % 12
    inner = math.hypot(dx, dy) < (R_IN + R_OUT) / 2
    return (0 if i == 0 else i + 12) if inner else (12 if i == 0 else i)


def minute_at(dx, dy):
    a = (math.atan2(dy, dx) + math.pi / 2) % (2 * math.pi)
    return int(round(a / (2 * math.pi) * 60)) % 60


class ClockViews:
    def init_clock_state(self):
        self.clk = None

    def clock_state(self, minutes, done=None, title="", back=None):
        return {"h": (minutes // 60) % 24, "m": minutes % 60, "mode": "h", "drag": False, "box": None,
                "done": done, "title": title, "back": back}

    def open_clock(self, title, minutes, done):
        """A clock of its own screen (the alarm, night mode's hours): done(minutes) when it ends with ✓."""
        self.clk = self.clock_state(int(minutes) % 1440, done, title, self.view)
        self.go("clock")

    def clock_minutes(self):
        c = self.clk or {}
        return c.get("h", 0) * 60 + c.get("m", 0)

    def clock_step(self, d):
        c = self.clk
        if not c:
            return
        if c["mode"] == "h":
            c["h"] = (c["h"] + d) % 24
        else:
            c["m"] = (c["m"] + d) % 60

    def clock_ok(self, finish):
        """✓: from the hours to the minutes, from the minutes finish()."""
        c = self.clk
        if c and c["mode"] == "h":
            c["mode"] = "m"
        else:
            finish()

    def clock_end(self, save):
        c, self.clk = self.clk, None
        if not c:
            return
        self.go(c["back"] or "settings")
        if save and c["done"]:
            c["done"](c["h"] * 60 + c["m"])

    # ---- the touch on the dial (app.pointer_down finds the dial's hit, views_main.pointer_move, app.pointer_up)
    def clock_pick(self, x, y):
        c = self.clk
        if not c or not c.get("box"):
            return
        cx, cy, r = c["box"]
        if c["mode"] == "h":
            c["h"] = hour_at(x - cx, y - cy)
        else:
            c["m"] = minute_at(x - cx, y - cy)
        self.bump()

    def clock_down(self):
        c = self.clk
        if c and self.swipe:
            c["drag"] = True
            self.clock_pick(*self.swipe)

    def clock_move(self, px, py):
        c = self.clk
        if not c or not c.get("drag"):
            return False
        self.clock_pick(*self.cv.to_plan(px, py))
        return True

    def clock_up(self):
        c = self.clk
        if c and c.get("drag"):
            c["drag"] = False
            if c["mode"] == "h":
                c["mode"] = "m"                       # as on Android: the hour chosen, on to the minutes
                c["turned"] = time.monotonic()

    # ---- drawing
    def clock_widget(self, top, bottom):
        """The time and the dial between the plan rows top and bottom, centred on the screen."""
        P, cv, c = self.P, self.cv, self.clk
        cy = (top + bottom) / 2
        r = min(R_FACE, (bottom - top) / 2 - 4)
        k = r / R_FACE
        dial_x = W / 2 + 150
        read_x = W / 2 - 150
        gold, ink, dim, panel = P["gold"], P["ink"], P["dim"], P["panel"]
        dark = (26, 20, 5)
        with cv.physical():
            # the time, its two parts touchable
            fw, fh = 112, 92
            for i, (val, mode) in enumerate(((c["h"], "h"), (c["m"], "m"))):
                bx = read_x - fw - 14 + i * (fw + 28)
                on = c["mode"] == mode
                cv.rect(bx, cy - fh / 2, fw, fh, gold if on else panel, r=14)
                cv.text(f"{val:02d}", bx + fw / 2, cy + 26, 64, dark if on else ink, False, "center")
                self.hits.append((bx, cy - fh / 2, fw, fh, lambda mode=mode: c.update(mode=mode)))
            cv.text(":", read_x, cy + 22, 58, ink, False, "center")
            # the dial
            cv.circle(dial_x, cy, r, panel)
            if c["mode"] == "h":
                inner = c["h"] == 0 or c["h"] > 12
                a, rr, dot = angle_of(c["h"] % 12, 12), (R_IN if inner else R_OUT) * k, (16 if inner else 19) * k
            else:
                a, rr, dot = angle_of(c["m"], 60), R_OUT * k, 19 * k
            hx, hy = dial_x + rr * math.cos(a), cy + rr * math.sin(a)
            cv.line(dial_x, cy, hx, hy, gold, 2)
            cv.circle(dial_x, cy, 4, gold)
            cv.circle(hx, hy, dot, gold)
            if c["mode"] == "m" and c["m"] % 5:
                cv.circle(hx, hy, 3, dark)
            if c["mode"] == "h":
                for i in range(12):
                    out, inn = (12 if i == 0 else i), (0 if i == 0 else i + 12)
                    a = angle_of(i, 12)
                    for val, rad, size, col in ((out, R_OUT, 18, ink), (inn, R_IN, 14, dim)):
                        tx, ty = dial_x + rad * k * math.cos(a), cy + rad * k * math.sin(a)
                        txt = str(val) if rad == R_OUT else f"{val:02d}"
                        cv.text(txt, tx, ty + size * 0.36, size, dark if val == c["h"] else col, val == c["h"], "center")
            else:
                for i in range(0, 60, 5):
                    a = angle_of(i, 60)
                    tx, ty = dial_x + R_OUT * k * math.cos(a), cy + R_OUT * k * math.sin(a)
                    cv.text(f"{i:02d}", tx, ty + 18 * 0.36, 18, dark if i == c["m"] else ink, i == c["m"], "center")
            c["box"] = (dial_x, cy, r)
            self.hits.append((dial_x - r, cy - r, 2 * r, 2 * r, self.clock_down))

    def view_clock(self, t):
        c, tr = self.clk, self.tr
        if not c:
            self.go("settings")
            return
        self.hills(0.35)
        self.header(c["title"] or tr("c.alarmTime"))
        self.clock_widget(70, H - BAR - 10)
        self.bar([("☰", tr("back"), lambda: self.clock_end(False)),
                  ("▼", "−1", lambda: self.clock_step(-1)), ("▲", "+1", lambda: self.clock_step(1)),
                  ("✓", tr("done") if c["mode"] == "m" else tr("c.minutes"), lambda: self.clock_ok(lambda: self.clock_end(True)))])
