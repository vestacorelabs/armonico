"""views_main.py - the screens of playing: rest, lesson, summary, songs, free play, hardware test,
the network screen."""
import json
import math
import os
import re
import sys
import time
from pathlib import Path

from .canvas import W, H
from .topics import TOPICS
from .characters import LOW
from .widgets import BAR, RED, PINK, NOTE_NAMES, RING_INSET, alpha, key_name
from . import sky as sky_mod
from .light import DAY_LEVELS

try:
    import diag                                    # device/diag.py
except Exception:                                  # pragma: no cover
    diag = None

SKYH = sky_mod.SKYH
DAYS_EN = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
DAYS_HE = ["שני", "שלישי", "רביעי", "חמישי", "שישי", "שבת", "ראשון"]
LESSON_UI_PORT = os.environ.get("LESSON_UI_PORT", "8099")
APP_DIR = Path(__file__).resolve().parent.parent.parent


def song_title(name):
    return str(name or "").replace("_", " ").strip().capitalize()


class MainViews:
    # ------------------------------------------------------------------ the rest screen
    def day_name(self):
        d = self.local()
        if self.lang == "he":
            return f"יום {DAYS_HE[d.weekday()]}, {d.day} ב{sky_mod.MONTHS_HE[d.month - 1]}"
        return f"{DAYS_EN[d.weekday()]} {d.day} {sky_mod.MONTHS_EN[d.month - 1]}"

    def song_card_data(self):
        """The song played last, and for each of its parts: 2 remembered, 1 fading, 0 not learned yet.
        From the overview and the active profile's progress file; worked out every 10 seconds."""
        at, data = self.card_cache
        if time.time() - at < 10:
            return data
        data = None
        songs = [s for s in self.screen.songs() if s.get("last")]
        if songs:
            song = max(songs, key=lambda s: s.get("last") or 0)
            total, learned = int(song.get("total", 0)), int(song.get("learned", 0))
            parts = self.part_records(song["name"])
            states = []
            for k in range(total):
                p = parts.get(str(k)) if parts else None
                if p is None:
                    states.append(2 if parts is None and k < learned else 0)
                else:
                    states.append(1 if self.fading(p) else 2)
            data = {"name": song["name"], "states": states}
        self.card_cache = (time.time(), data)
        return data

    def part_records(self, name):
        data_dir = Path(os.environ.get("DATA_DIR", "/var/lib/armonico"))
        try:
            active = json.loads((data_dir / "profiles.json").read_text()).get("active", "main")
        except (OSError, ValueError, AttributeError):
            active = "main"
        folder = data_dir if active == "main" or not re.fullmatch(r"p[0-9a-f]{8}", str(active)) else data_dir / "profiles" / active
        try:
            rec = json.loads((folder / "lessons.json").read_text()).get(name) or {}
            return rec.get("parts") if isinstance(rec.get("parts"), dict) else None
        except (OSError, ValueError, AttributeError):
            return None

    def fading(self, part):
        """The learning engine's own measure: a part this unlikely to be remembered now is fading."""
        try:
            if str(APP_DIR / "lessons") not in sys.path:
                sys.path.append(str(APP_DIR / "lessons"))
            import piano_learner
            r = piano_learner.recall_now(part, time.time())
            if r is not None:
                return r < getattr(piano_learner, "FADING", 0.7)
        except Exception:
            pass
        return part.get("streak", 0) == 0

    def rest_bar(self):
        self.bar([("☰", self.tr("menu"), None), ("▼", self.tr("oct"), lambda: self.octave_move(-1)),
                  ("▲", self.tr("oct"), lambda: self.octave_move(1)), ("✓", self.tr("keep"), self.keep_practicing)])

    def keep_practicing(self):
        card = self.song_card_data()
        if card:
            self.screen.start_lesson(card["name"])
        else:
            self.go("songs")

    def oct_note(self, t):
        if t - self.oct_at > 1.6:
            return
        P, cv = self.P, self.cv
        a = min(1.0, (1.6 - (t - self.oct_at)) * 3)
        label = self.tr("octNote", n=self.screen.octave)
        w = cv.measure(label, 16, True) + 40
        cv.rect(W / 2 - w / 2, 196, w, 40, alpha(P["panel"], a), r=20)
        cv.text(label, W / 2, 222, 16, alpha(P["ink"], a), True, "center")

    def top_notes(self):
        """A problem found by the diagnosis first, then an update."""
        P, cv = self.P, self.cv
        notes = []
        # the room between the clock and the streak, by their real widths: a note in the middle of the screen lay over
        # both (in English, and in Hebrew at 150%; found on a running screen, 24.12.2026). Over the video or the
        # picture neither is drawn, and the note has the whole width
        x0, x1 = self.notes_room(0)                  # the first note is always the problem, when there is one
        room = x1 - x0
        sure = getattr(self, "checks_confirmed", None)
        bad = next((c for c in self.checks if c.level == 2 and (sure is None or c.key in sure)), None)
        if bad:
            what = bad.detail_he if self.lang == "he" else bad.detail_en
            # only what was found is cut, to the room there is: "diagnose ›" after it always stays
            free = room - 32 - cv.measure(self.tr("problem", what=""), 13, True)
            what = cv.fit(what, min(300, free), 13, True) if what and free >= 40 else ""
            notes.append((self.tr("problem", what=what) if what else self.tr("problem", what="").replace(":  ·", " ·"), RED,
                          self.open_problem_check))
        if self.update:
            notes.append((self.tr("update", v=self.update[0]), P["gold"], lambda: self.open_upd("rest")))
        offer = self.chk_offer_note() if hasattr(self, "chk_offer_note") else None
        if offer:                                    # the first start after an update: the full check, once
            notes.append((offer[0], P["ok"], offer[1]))
        for i, (label, col, fn) in enumerate(notes):
            x0, x1 = self.notes_room(i)
            label = cv.fit(label, min(560, x1 - x0 - 28), 13, True)
            w = cv.measure(label, 13, True) + 28
            big = max(0.0, cv.zoom - 1)                      # the interface size: the words grow, so the note does too
            h = 26 + 8 * big
            x, y = max(x0, min(W / 2 - w / 2, x1 - w)), 10 + i * (h + 6)
            self.hit(x, y, w, h, fn)
            cv.rect(x, y, w, h, P["panel"], r=h / 2)
            cv.rect(x, y, w, h, col, r=h / 2, width=1.5)
            cv.text(label, x + w / 2, y + 18 + 11 * big, 13, P["ink"], True, "center")

    def streak_text(self):
        """The streak's line on the rest screen and its size."""
        n = int((self.screen.engine.overview.get("stats") or {}).get("streak", 0) or 0)
        return (self.tr("streak", n=n) if n > 1 else self.tr("streak1") if n == 1 else self.tr("streak0")), 22 if n else 15

    def notes_room(self, i=0):
        """Where the rest screen's note number i may stand, from and to: between the clock and the streak where they are
        drawn. The first stands above the week's line; the next ones beside it."""
        cv = self.cv
        if self.rest_content == "video" and getattr(self, "covered", False) or \
                self.rest_content == "nasa" and self.apod.image is not None:
            return 12, W - 12
        text, size = self.streak_text()
        far = cv.measure(text, size, True)
        if i:
            week = self.tr("week", n=(self.screen.engine.overview.get("stats") or {}).get("week_minutes", 0) or 0)
            far = max(far, cv.measure(week, 13))
        return 28 + cv.measure(self.hm(self.now_ms()), 48, True) + 12, W - 26 - far - 12

    def view_rest(self, t, part="all"):
        """part: "all"; or, for the still layer (App.draw_rest_layer), "still" for what stays the same
        and "live" for what moves (the figure, the song card, the octave note)."""
        cv, s = self.cv, self.screen
        ms = self.now_ms()
        if part != "all":
            return self.rest_animation(t, ms, part)
        frame, painted = None, False
        if self.rest_content == "video":
            # the frame is written straight into the screen when it is the screen's size: one copy,
            # instead of a copy into a picture and a second one onto the screen (8 MB each on the 24")
            paint = getattr(s.media, "paint_into", None)
            painted = bool(paint and paint(cv.surf))
            frame = None if painted else s.media.surface()
        pic = self.apod.image if self.rest_content == "nasa" else None
        if painted or frame is not None or pic is not None:
            if not painted:
                img = frame if frame is not None else pic
                iw, ih = img.get_size()
                k = max(cv.vw / iw, cv.vh / ih)
            with cv.physical():
                if not painted:
                    cv.image(img, cv.vx + (cv.vw - iw * k) / 2, cv.vy + (cv.vh - ih * k) / 2, iw * k, ih * k)
                if pic is None:
                    # 22.12.2026: the loop's end goes smoothly to black and comes up from black (Media.shade_level)
                    shade = getattr(s.media, "shade_level", lambda: 0.0)()
                    if shade >= 0.995:
                        cv.rect(cv.vx, cv.vy, cv.vw, cv.vh, (0, 0, 0))
                    elif shade > 0.005:
                        cv.rect(cv.vx, cv.vy, cv.vw, cv.vh, (0, 0, 0, int(255 * shade * shade * (3 - 2 * shade))))
                    if shade > 0.005:
                        self.bump()                  # every frame while it fades or stays black: no new video frame
                if pic is not None:
                    cv.rect(cv.vx, H - BAR - 54, cv.vw, 54, (0, 0, 0, 128))
            self.top_notes()
            if pic is not None:
                d = self.apod.date
                when = ""
                if d:
                    when = (f", {d.day} ב{sky_mod.MONTHS_HE[d.month - 1]}" if self.lang == "he"
                            else f", {sky_mod.MONTHS_EN[d.month - 1]} {d.day}")
                cv.text(self.tr("picture") + when, 16, H - BAR - 32, 13, (255, 255, 255, 204))
                with cv.physical() if self.lang != "he" else _null():
                    cv.text(cv.fit(self.apod.name, 760, 16, True), 16, H - BAR - 11, 16, (255, 255, 255), True)
            else:
                line = s.media.lyric()
                if line:
                    with cv.physical():
                        cv.text(cv.fit(line, 760, 21), W / 2, H - BAR - 20, 21, (255, 255, 255), align="center")
            if not (painted or frame is not None):   # no clock over the video: the sleep screen has it
                cv.text(self.hm(ms), 22, 62, 46, (255, 255, 255), True)
            self.oct_note(t)
            if time.time() < getattr(self, "bar_until", 0):
                self.rest_bar()                      # hidden over the video and the picture until a touch
            else:
                # the buttons are not drawn, but ☰ still does what it does with them up
                self.bar_items = [("☰", "", lambda n=self.next_view(): self.go(n))]
            return
        if getattr(self, "covered", False):
            cv.fill((0, 0, 0))                       # the video was there a moment ago, and has no frame now
            self.background(t)
        self.rest_animation(t, ms, "all")

    def rest_animation(self, t, ms, part):
        P, cv, s = self.P, self.cv, self.screen
        if part == "live":
            self.rest_moving(t)
            return
        self.hills(1)
        self.top_notes()
        st, he = self.sky_st, self.lang == "he"
        if not self.online():
            label = self.tr("noNet")
            bw = cv.measure(label, 13, True) + 26
            self.hit(W - 26 - bw, 118, bw, 26, self.open_net_settings)
            cv.rect(W - 26 - bw, 118, bw, 26, P["panel"], r=13)
            cv.text(label, W - 39, 136, 13, P["ink"], True, "right")
        if self.rest_content == "video" and s.media.status:
            cv.text(cv.fit(self.tr("videoFail"), 300, 13), W - 26, 166, 13, P["dim"], align="right")
        if self.rest_content == "nasa" and self.apod.image is None:
            note = sky_mod.Apod.TEXT[self.lang].get(self.apod.status, "")
            if note:
                cv.text(cv.fit(self.tr("picture") + ": " + note, 320, 13), W - 26, 166, 13, P["dim"], align="right")
        # the lines under the clock, measured first: on her balcony a soft shade goes behind them (left_lines)
        left = self.left_lines(ms, st, he)
        wide = max((cv.measure(text, size) for text, size, _y in left), default=0)
        ly = (left[-1][2] + (19 if left[-1][1] == 13 else 20)) if left else 112
        if self.balcony_on() and left:
            self.info_shade(30, 70, 30 + wide, ly - 6)
        cv.text(self.hm(ms), 28, 64, 48, P["ink"], True)
        for text, size, y in left:
            cv.text(text, 30, y, size, P["dim"])
        stats = s.engine.overview.get("stats") or {}
        line, size = self.streak_text()
        cv.text(line, W - 26, 46, size, P["gold"], True, "right")
        cv.text(self.tr("week", n=stats.get("week_minutes", 0) or 0), W - 26, 70, 13, P["dim"], align="right")
        if st is not None:
            if self.is_night():
                ny = 86
                label = self.tr("quiet")
                ix = W - 26 - cv.measure(label, 13, True) - 14
                cv.circle(ix, ny - 5, 6, P["gold"])
                bg = self.zen if self.theme in ("sky", "anime") else (13, 20, 36) if self.dark else (245, 241, 232)
                cv.circle(ix + 3, ny - 8, 5.5, bg)
                cv.text(label, W - 26, ny + 4, 13, P["ink"], True, "right")
                # darker only when the night level is below the day's (100%, the default, is not)
                darker = self.light_level() < (self.st.get("brightness", 100) if self.st.get("brightness", 100) in DAY_LEVELS else 100)
                if self.night_when() == "hours":
                    sub_text = self.tr("quietSubH" if darker else "quietSubHQ", t=f"{self.night_hours()[1] // 60:02d}:{self.night_hours()[1] % 60:02d}")
                elif self.night_when() == "manual":
                    sub_text = self.tr("quietSubM" if darker else "quietSubMQ")
                else:
                    sub_text = self.tr("quietSub" if darker else "quietSubQ")
                cv.text(sub_text, W - 26, ny + 21, 12, P["dim"], align="right")
        # the block of the date lines, in physical plan units: the bubble keeps clear of it (talk_draw)
        self.info_box = ((W - 30 - wide, 70, W - 30, ly) if he else (30, 70, 30 + wide, ly))
        if part == "all":
            self.rest_moving(t)
        self.rest_bar()

    def left_lines(self, ms, st, he):
        """The lines under the clock, as (text, size, baseline): the day, the Hebrew date (in Hebrew), the Sun's rise
        and set, and the sky's events of the week."""
        cv = self.cv
        out = [(self.day_name(), 16, 92)]
        ly = 112
        if he and st is not None:
            hd = sky_mod.hebrew_date(ms, st.tz, sky_mod.after_sunset(st, ms), online=self.online())
            if hd:
                out.append((hd, 15, 112))
                ly = 132
        if st is None:
            return out
        if st.rise and st.set:
            out.append((f"{self.tr('rise')} {self.hm(st.rise)} · {self.tr('set')} {self.hm(st.set)}", 13, ly))
            ly += 19
        # the sky's events of the week in every theme (they were shown in the sky theme only, and the lines went
        # away with another theme); narrower outside it, clear of the figure in the middle. On her balcony (the
        # anime theme, in English) they end before her head, which is left of the middle: they ran over her face
        room = 420 if self.theme == "sky" else 300
        if self.balcony_on():
            # 17.12.2026: no figure in the middle on her balcony, so the sky theme's width (420); they were cut at 300.
            # Only her head limits them: in English the lines run toward it from the left, in Hebrew they start at the
            # right and end 70 short of it (her head is left of the middle, so 420 fits). At night she is not there
            hx = self.anime.balcony.head()[0]
            if hx > -9000:
                room = max(160, min(420, int(hx) - 70 - 30)) if not he else max(160, min(420, int(W - 30 - hx) - 70))
            else:
                room = 420
        for ev in sky_mod.events_week(st, ms)[:3]:
            text, date = sky_mod.event_text(ev, self.lang, st.tz)
            out.append((cv.fit(f"{text} · {date}", room, 13), 13, ly))
            ly += 18
        return out

    def info_shade(self, x0, y0, x1, y1):
        """A soft shade behind the lines under the clock, on her balcony: in English they sit on her door's glass,
        and dim text on it was hard to read (20.11.2026). Light by day, dark at night, as the band behind the clock
        (Anime.top_shade), with soft edges. Plan units, left to right; Hebrew mirrors."""
        cv, pg = self.cv, self.pg
        from .anime import sun_now
        dark = sun_now(self)[0] <= 1
        # 18.12.2026: no box at all, by day or night: at sunset it came in dark over a still bright sky, its left edge a
        # line down the sky ("the part by the clock is very bad"). The band behind the clock (Anime.top_shade) is enough
        return
        # 21.11.2026: the box was too strong ("too much felt"): fainter, and it fades out over a wide margin with no
        # edge to see, so it reads as a little less light behind the text, not as a panel
        pad = 56
        if self.lang == "he":
            x0, x1 = W - x1, W - x0
        with cv.physical():
            (px0, py0), (px1, py1) = cv.P(x0 - pad, y0 - pad), cv.P(x1 + pad, y1 + pad)
        w, h = max(2, int(px1 - px0)), max(2, int(py1 - py0))
        key = ("info_shade", w, h, dark)
        img = getattr(self, "_info_shade", {}).get(key)
        if img is None:
            import numpy as np
            r, g, b, a = (10, 12, 30, 60) if dark else (255, 250, 244, 66)
            soft = max(6.0, pad * cv.scale)
            img = pg.Surface((w, h), pg.SRCALPHA)
            img.fill((r, g, b, 0))
            ax = np.minimum(1.0, np.minimum(np.arange(w), w - 1 - np.arange(w)) / soft)
            ay = np.minimum(1.0, np.minimum(np.arange(h), h - 1 - np.arange(h)) / soft)
            sx, sy = ax * ax * (3 - 2 * ax), ay * ay * (3 - 2 * ay)          # smoothstep: no line where it starts
            alpha = pg.surfarray.pixels_alpha(img)
            alpha[:, :] = (a * np.outer(sx, sy)).astype("uint8")
            del alpha
            self._info_shade = {key: img}
        cv.surf.blit(img, (int(px0), int(py0)))

    def rest_moving(self, t):
        cv, kind = self.cv, self.kind
        cy = min(SKYH - 36 if self.theme == "sky" else 290, H - BAR - 50 - 4 - 2 - LOW[kind])
        if not self.tour_on():                       # on the tour the figure stands beside its bubble (tour.py)
            if self.balcony_on():
                # the anime theme: the girl on her balcony instead of the house (balcony.py); the bubble and the
                # touches go where her head is
                self.anime.balcony.draw(cv, t)
                self.char.last = self.anime.balcony.head()
            else:
                self.char.draw(cv, kind, W / 2, cy, t)
                self.char.draw_owl(cv, self.lang, t)
            self.talk_draw(t)                        # its bubble, the echo game's dots, a star that rings (talk.py)
        elif self.balcony_on():
            # on the tour the house still guides, and the rest screen under it is as it really is: she plays on her
            # balcony behind the dimming (20.11.2026)
            self.anime.balcony.draw(cv, t)
        self.song_card(t)
        self.oct_note(t)

    def balcony_on(self):
        """The anime theme's rest screen shows the girl on her balcony (an hour that has its wide picture)."""
        return self.theme == "anime" and "_anime" in self.__dict__ and self.anime.balcony.on()

    def song_card_y(self):
        """Where the song's card stands (20.12.2026: "with the bar hidden the practice strip stays where it was, and the
        room under it looks dead"): down in the bar's room while the buttons are hidden, back over them when they show,
        gliding there (GLIDE of the way a frame) rather than jumping."""
        # 21.12.2026 ("it comes up slowly, about a second"): a part of the way each frame was slow at the rest screen's 12
        # frames a second. Now by the clock: CARD_GLIDE seconds, eased out, whatever the frame rate
        goal = H - 50 if self.bar_hidden() else H - BAR - 50
        y = self.__dict__.get("_card_y", goal)
        g = self.__dict__.get("_card_glide")
        now = time.monotonic()
        if g is None or g[2] != goal:
            if abs(goal - y) < 0.5:
                self._card_y, self._card_glide = goal, None
                return goal
            g = self._card_glide = (y, now, goal)
        u = min(1.0, (now - g[1]) / self.CARD_GLIDE)
        y = g[0] + (goal - g[0]) * (1 - (1 - u) ** 3)
        if u >= 1.0:
            y, self._card_glide = goal, None
        else:
            self.bump()
        self.layer_dirty(backdrop=False)
        self._card_y = y
        return y

    CARD_GLIDE = 0.18       # seconds the song's card takes to its place as the buttons come up or go

    def song_card(self, t):
        P, cv = self.P, self.cv
        y = self.song_card_y()
        card = self.song_card_data()
        if self.bar_hidden():
            # the buttons are hidden (Settings › Look and screen): the song's strip goes with them (22.12.2026, "why
            # does the keep-practicing strip not go away together with the buttons"). ✓ on the device still goes on
            # with the song, as the hidden bar's other buttons still work (widgets.bar)
            self.song_rect = None
            return
        self.song_rect = (12, y, W - 24, 42)         # for the tour's outline
        cv.rect(12, y, W - 24, 42, P["panel"], r=12)
        if not card:
            cv.text(self.tr("noSong"), 26, y + 26, 14, P["ink"], True)
            cv.text(self.tr("noSongSub"), W - 26, y + 26, 13, P["gold"], True, "right")
            self.hit(12, y, W - 24, 42, lambda: self.go("songs"))
            return
        # with a bigger interface the two lines move apart inside the card (at 150% the first lay on the name's letters)
        big = max(0.0, min(1.0, (cv.zoom - 1) / 0.5))
        cv.text(self.tr("lastSong"), 26, y + 15 - 2 * big, 10, P["dim"], True)
        # the name takes the room it needs (up to 200), and the parts start after it; a longer one ends in …
        nm = song_title(card["name"])
        name_w = min(200, max(92, cv.measure(nm, 14, True) + 2))
        xs = 34 + name_w
        cv.text(cv.fit(nm, name_w, 14, True), 26, y + 33 + 3 * big, 14, P["ink"], True)
        states = card["states"]
        n = max(1, len(states))
        step = min(19.0, 150.0 / n)
        kw = max(3.0, step - 4)
        # the parts that hold still are drawn together, one call for each color: on the rest screen of a Pi 3 the
        # squares one by one were a good part of every frame. Apart (2 or more between them; on a long song they
        # are 3 wide and may overlap, and are drawn one by one) the pixels are the same as one by one; the part
        # that fades pulses and is drawn on its own, with its outline
        still, apart = {}, step - kw >= 2
        for i, v in enumerate(states):
            x = xs + i * step
            if v != 1 and not apart:
                cv.rect(x, y + 10, kw, 22, alpha(P["gold"], 1.0) if v else (128, 128, 128, 64), r=min(3, kw / 2))
                continue
            if v != 1:
                still.setdefault(alpha(P["gold"], 1.0) if v else (128, 128, 128, 64), []).append((x, y + 10, kw, 22))
                continue
            a = 0.45 + 0.45 * math.sin(t * 4)
            cv.rect(x, y + 10, kw, 22, alpha(P["gold"], a), r=min(3, kw / 2))
            cv.rect(x, y + 10, kw, 22, P["gold"], r=min(3, kw / 2), width=1.5)
        for col, boxes in still.items():
            cv.rects(boxes, col, r=min(3, kw / 2))
        keep = sum(1 for v in states if v)
        fade = next((i for i, v in enumerate(states) if v == 1), None)
        right = self.tr("practice", p=fade + 1) if fade is not None else self.tr("practiceOn")
        rw = cv.measure(right, 13, True)
        cv.text(right, W - 26, y + 26, 13, P["gold"], True, "right")
        mid = self.tr("remembered", k=keep, n=len(states))
        if fade is not None:
            mid += " · " + self.tr("fadingPart", p=fade + 1)
        x0 = xs + n * step + 10
        cv.text(cv.fit(mid, W - 40 - rw - x0, 12), x0, y + 26, 12, P["dim"])
        self.hit(12, y, W - 24, 42, self.keep_practicing)

    # ------------------------------------------------------------------ the lesson
    def view_lesson(self, t):
        P, cv, s = self.P, self.cv, self.screen
        st = s.engine.state
        if self.theme == "anime" and self.anime.eyecatch_on():
            self.anime.draw_eyecatch(cv, t)         # the breath before the duet: nothing is played now (anime.py)
            self.lesson_stop()
            return
        self.hills(0.5)
        pos, total = st.get("pos", 0) or 0, st.get("total", 0) or 0
        song = song_title(st.get("song") or "")
        drill = st.get("drill") if isinstance(st.get("drill"), dict) else None
        # no bar under the keys in a lesson (its stop is a small pill in the top corner, lesson_stop): the keys,
        # the progress line and the lines under them take its room (18.11.2026)
        OY, KY, KH, BY, TY = 100, 172, 172 + BAR, 356 + BAR, 386 + BAR     # the octave under the plan's chips
        # the row of rounds between the label buttons and the keys grows with the interface size: the keys start
        # that much lower and are that much shorter, so the row never sits on the buttons or on the keys
        grow = self.round_h() - 22
        KY, KH = KY + grow + 4, KH - grow - 4
        # the ear step (piano_game.Engine.hear) is answered on the 4 buttons: their bar comes back under the keys
        hear = st.get("hear") if isinstance(st.get("hear"), dict) else None
        if hear:
            KH, BY, TY = KH - BAR, BY - BAR, TY - BAR
        # the second line under the lesson's line (why this round, the ghost, the warm-up) must end above the buttons:
        # at a bigger interface size the keys are that much shorter and everything under them moves up
        z = max(1.0, cv.zoom)
        over = TY + 18 * z + 5 - 476
        if over > 0:
            KH, BY, TY = KH - over, BY - over, TY - over
        stop_w = self.stop_pill_w()
        # the engine's titles and lines start with an emoji for the browser; here they would be a "?"
        self.header(self.tr("lesson") + (" · " + song if song else ""), cv.drawable(st.get("title") or ""),
                    reserve=stop_w)
        marked = {n - 1 for n in (drill or {}).get("notes", []) if isinstance(n, int)}
        # the plan's chips at the far side, the parts' dots before them (16 at most, fewer when they would meet)
        room = self.plan_chips(st, 60) - 24 - 12
        most = max(4, min(16, int(room // 36)))
        first = max(0, min(pos - most // 2, total - most))
        for j, i in enumerate(range(first, min(total, first + most))):
            col = P["ok"] if i < pos else P["gold"] if i == pos else P["panel"]
            cv.rect(24 + j * 36, 66, 30, 8, col, r=4)
            if i in marked:                          # the notes of the step drilled alone
                cv.rect(22 + j * 36, 64, 34, 12, P["lit"], r=6, width=2)
        midi = st.get("midi") or []
        at = st.get("expect", -1)
        if at is None or at < 0:
            at = st.get("demo", -1)
        if at is None:
            at = -1
        mod = sys.modules.get(type(s).__module__)
        stage = mod.lesson_display_stage(st.get("show", True)) if hasattr(mod, "lesson_display_stage") else "numbers"
        label_mode = st.get("device_labels", "num")
        colors_mode = st.get("device_colors", "notes")
        labels = st.get("device_key_labels") or None
        colours = st.get("device_key_colours") or None
        next_pc, finger, target = None, "", ""
        if 0 <= at < len(midi) and stage in ("numbers", "keys"):
            next_pc = self.lit_key(midi[at])
            if stage == "numbers":
                fing = st.get("fing") or []
                m = re.search(r"\d", fing[at]) if at < len(fing) and fing[at] else None
                finger = m.group(0) if m else ""
                if labels:
                    target = key_name(labels, next_pc, label_mode)
        # the names on the keys are chosen in Settings › Playing › Lessons: they show only while a part is played to
        # you, and the 4 buttons here changed nothing the rest of the lesson (21.11.2026)
        # the keys stay put in a lesson: the corner says the octave the next note really sounds in,
        # with an arrow (and in green) when it is above or below the keys' own octave
        want = s.lesson_expect() if hasattr(s, "lesson_expect") else None
        real = want // 12 - 1 if want is not None else s.octave
        up = real - s.octave
        if next_pc == 12:
            up = 0                                   # the high C has a key of its own: no arrow
        cv.text(self.tr("octave"), W - 24, OY, 13, P["dim"], align="right")
        cv.text(("↑ " if up > 0 else "↓ " if up < 0 else "") + str(real), W - 24, OY + 28, 24,
                P["ok"] if up else P["sel"], True, "right")
        if stage in ("numbers", "keys") and midi:
            self.contour(midi, at)
        self.round_line(st, 140)
        why = cv.drawable(str(st.get("why") or ""))
        # what this round is for, and why a round comes again (the engine's ear_cycle): under the lesson's line (below).
        # Beside the rounds it was cut short, and it sat on the label buttons (123, C D E): the row between them and
        # the keys has no room for a line
        g = st.get("ghost")
        ghost = self.lit_key(midi[g]) if s.ghost_on() and isinstance(g, int) and 0 <= g < len(midi) else None
        marks = None
        if hear:
            marks = {"dim": hear.get("dim"), "way": hear.get("way"), "gold": hear.get("gold"),
                     "prev": hear.get("prev") if hear.get("q") in ("dir", "size", "find") else None,
                     "tag": (hear.get("pair") or ["", ""])[0]}
        rects = self.keys(KY, next_pc, ghost, labels=labels if stage == "numbers" else [""] * 12, colours=colours,
                          label_mode=label_mode, colors_mode=colors_mode, stage=stage, finger=finger, flash=s.flash,
                          kh=KH, marks=marks)
        self.touch_keys(rects)                       # the lesson is played by touch too, as free play
        if want is not None and up and stage in ("numbers", "keys"):
            self.key_arrow(rects, want % 12, up > 0, bool(finger) and stage == "numbers")
        cv.rect(24, BY, W - 48, 8, P["panel"], r=4)
        if total:
            cv.rect(24, BY, max(8, (W - 48) * min(1, pos / total)), 8, P["sel"], r=4)
        line = cv.drawable(st.get("stop_hint") or st.get("msg") or "")
        if line and labels and label_mode in ("num", "abc", "do"):
            # "Note 4 is 22": the engine names a key by the big keyboard's number; here it is the device keys' own
            def own(m):
                k = int(m.group(2)) - 1
                return m.group(0) if not 0 <= k < len(midi) else f"{m.group(1)}{m.group(2)}{m.group(3)}{key_name(labels, self.lit_key(midi[k]), label_mode)}"
            line = re.sub(r"(Note |הצליל ה-)(\d+)( is | הוא )(\S+)", own, str(line))
        if line and not hear:
            cv.text(cv.fit(str(line), 560, 15, True), 24, TY, 15, P["ok"] if st.get("stop_hint") else P["ink"], True)
        side = self.tr("drill") if drill else ""
        if side:
            side = cv.fit(side, 380, 13, True)
            cv.text(side, W - 24, TY + 18 * max(1.0, cv.zoom), 13, P["lit"], True, "right")
        if stage == "numbers" and next_pc in (1, 3, 6, 8, 10) and label_mode in ("num", "abc", "do") and target:
            cv.text(self.tr("next", k=target), W - 24, TY, 15, P["gold"], True, "right")
        low = TY + 18 * max(1.0, cv.zoom)               # the second line, clear of the first at any interface size
        room = W - 48 - (cv.measure(side, 13, True) + 16 if side else 0)
        if ghost is not None:
            gw = cv.measure(self.tr("ghost"), 13) + 12
            cv.text(self.tr("ghost"), 24, low, 13, PINK)
        else:
            gw = 0
        if why and room - gw > 60 and not hear:
            cv.text(cv.fit(why, room - gw, 13), 24 + gw, low, 13, P["dim"])
        if hear:
            self.hear_lines(hear, line, TY, low)
        if self.theme == "anime":
            self.anime.draw_cutin(cv)               # the girl's face, as she reacts
        self.lesson_stop()                           # last, over the girl's face too
        if hear:
            self.hear_bar(hear)

    def hear_lines(self, h, line, ty, low):
        """The ear step's question over the line of the lesson, the note before and the next as two labels that
        light as each sounds, and the whole part's dots, green as each note is played (Engine.hear)."""
        P, cv = self.P, self.cv
        q = h.get("q")
        right = W - 24
        if q in ("dir", "size", "find") and h.get("i"):
            pair = list(h.get("pair") or ["", ""])[:2]
            on = h.get("playing")
            x = right
            # laid out from the far side: in Hebrew the layout is mirrored, so the arrow is too ("הקודם ← הבא")
            arrow = "←" if self.lang == "he" else "→"
            for k, text in ((2, pair[1]), (0, arrow), (1, pair[0])):
                w = cv.measure(text, 13, True) + 18
                lit_now = k and on == k
                cv.rect(x - w, low - 13, w, 20, P["gold"] if lit_now else (255, 255, 255, 18), r=8)
                cv.text(text, x - w / 2, low + 2, 13, (16, 22, 42) if lit_now else P["dim"], bool(lit_now), "center")
                x -= w + 6
            right = x
        elif q in ("whole", "done"):
            n, hits = int(h.get("n") or 0), int(h.get("hits") or 0)
            step = 18 if n <= 16 else max(9, 288 // max(1, n))
            x = right - n * step
            for k in range(n):
                cx = x + k * step + step / 2
                if k < hits:
                    cv.circle(cx, low - 3, 7, P["ok"])
                else:
                    cv.circle(cx, low - 3, 7, P["gold"] if k == hits and q == "whole" else P["dim"], 3 if k == hits else 2)
            right = x - 8
        # the question, and the line under it in green or red (the lesson's line, drawn over the old place)
        text = cv.drawable(str(h.get("text") or ""))
        if text:
            cv.text(cv.fit(text, W - 48, 17, True), 24, ty, 17, P["ink"], True)
        tone = h.get("tone")
        col = P["ok"] if tone == "ok" else (239, 138, 122) if tone == "bad" else P["dim"]
        if line:
            cv.text(cv.fit(str(line), right - 24 - 12, 14), 24, low, 14, col)

    def hear_bar(self, h):
        """The 4 buttons in the ear step: ☰ leaves (asking first), ▼ ▲ ✓ the answers the engine gives them."""
        btn = h.get("btn") if isinstance(h.get("btn"), dict) else {}
        s = self.screen

        def send(name):
            return lambda: s.engine.post("/lesson/answer", {"a": name})
        items = [("☰", self.tr("leave"), self.leave_lesson)]
        for name, icon in (("down", "▼"), ("up", "▲"), ("ok", "✓")):
            label = str(btn.get(name) or "")
            items.append((icon, label, send(name) if label else (lambda: None)))
        # shown even with the buttons hidden by the setting: the question says higher or lower, and the answers are on
        # these buttons (22.12.2026, "the buttons are hidden but it says higher and lower")
        self.bar(items, needed=True)

    def view_countdown(self, t):
        """The 3 seconds before a lesson (Screen.LESSON_READY): its song, and the seconds counted down in a ring that
        empties with each one. The engine makes the lesson ready meanwhile and its first sound waits for the end of
        the count. Before it, after the anime opening, the songs' screen came back for a moment and 4 clicks sounded
        (18.11.2026). A slow start past the count shows a turning ring until the lesson is on. The stop cancels it."""
        P, cv, s = self.P, self.cv, self.screen
        left = getattr(s, "LESSON_READY", 3) - (time.monotonic() - s.lesson_request_at)
        with cv.physical():
            cv.rect(cv.vx, cv.vy, cv.vw, cv.vh, (8, 10, 24, 120))     # the room or the sky stays, quieter
        # the plan of the lesson, its first row in gold (21.11.2026, the approved demo plan_card_demo_171): the user
        # never saw a plan before, only "get ready" and a lesson that opened on runs of everything learned
        name = s.lesson_request_song or ""
        plan = self.lesson_plan_for(name)
        self.lesson_plan, self.lesson_plan_at = plan, 0
        white = (255, 255, 255)
        cw, rh = 430, 44
        ch = 92 + len(plan) * (rh + 6) + 70
        cx, top = W / 2, max(40, 236 - ch / 2)
        cv.rect(cx - cw / 2, top, cw, ch, (8, 10, 24, 150), r=26)  # a quiet card: it reads over the room too
        song = song_title(name)
        if song:
            cv.text(cv.fit(song, cw - 40, 24, True), cx, top + 40, 24, white, True, "center")
        info = self.plan_song(name)
        if info.get("total"):
            cv.text(self.tr("lp.learned", a=info.get("learned") or 0, b=info["total"]), cx, top + 66, 14,
                    P["dim"], False, "center")
        gold = P["sel"]
        y = top + 92
        for i, (_key, title, sub) in enumerate(plan):
            x0, now = cx - cw / 2 + 16, i == 0
            if now:
                cv.rect(x0, y, cw - 32, rh, (232, 182, 79, 36), r=12)
            cv.circle(x0 + 26, y + rh / 2, 14, gold if now else (255, 255, 255, 26))
            cv.text(str(i + 1), x0 + 26, y + rh / 2 + 5, 15, (26, 20, 5) if now else P["dim"], True, "center")
            sw = cv.measure(sub, 13) if sub else 0
            cv.text(cv.fit(title, cw - 32 - 50 - 16 - sw - 12, 17, now), x0 + 50, y + rh / 2 + 6, 17,
                    white if now else P["ink"], now)
            if sub:
                cv.text(sub, x0 + cw - 48, y + rh / 2 + 5, 13, P["dim"], False, "right")
            y += rh + 6
        # the count, small, under the plan: a ring of 3 seconds, then a turning ring while the lesson gets ready
        rx, ry, r = cx - 40, y + 34, 23
        cv.circle(rx, ry, r, (255, 255, 255, 46), 4)
        if left > 0:
            n = math.ceil(left)
            frac = left - (n - 1)                                 # 1 at the start of a second, 0 at its end
            steps = max(1, round(frac * 60))                      # in 60 steps: each is one kept shape (canvas.arc)
            cv.arc(rx, ry, r, -math.pi / 2, -math.pi / 2 + 2 * math.pi * steps / 60, gold, 4)
            cv.text(str(n), rx, ry + 8, 22, white, True, "center")
            cv.text(self.tr("cd.ready"), rx + r + 12, ry + 6, 16, (255, 255, 255, 220), True)
        else:
            a = (time.monotonic() * 4) % (2 * math.pi)
            a = round(a / (2 * math.pi) * 60) / 60 * 2 * math.pi
            cv.arc(rx, ry, r, a, a + 1.6, gold, 4)
            cv.text(self.tr("cd.wait"), rx + r + 12, ry + 6, 16, (255, 255, 255, 220), True)

        def cancel():
            s.engine.post("/lessonstop")
            s.lesson_request_pending = False
            s.lesson_request_accepted = False
        self.bar_items, self.bar_rects = [("■", self.tr("stopL"), cancel)], []
        self.stop_pill(cancel)

    def plan_song(self, name):
        return next((x for x in self.screen.engine.overview.get("songs", []) if x.get("name") == name), None) or {}

    def lesson_plan_for(self, name):
        """The lesson's plan, from the song's card (the engine's overview): [(key, title, parts)], key "review",
        "new" or "all". The review is the opening run, of the last parts only (piano_game.OPEN_PARTS); a new part
        while the song is not all learned; everything together at the end, with the band when the song has one."""
        tr, song = self.tr, self.plan_song(name)
        total, learned = int(song.get("total") or 0), int(song.get("learned") or 0)
        new = min(max(1, int(song.get("new_next") or 1)), total - learned) if total > learned else 0

        def parts(a, b):
            return tr("lp.part", k=a) if a == b else tr("lp.parts", a=a, b=b)
        rows = []
        if learned:
            rows.append(("review", tr("lp.review"), tr("lp.last", n=3) if learned > 3 else parts(1, learned)))
        if new or not total:
            rows.append(("new", tr("lp.new"), parts(learned + 1, learned + new) if new else ""))
        end = learned + new
        rows.append(("all", tr("lp.allBand") if song.get("band") else tr("lp.all"), parts(1, end) if end else ""))
        return rows

    def plan_step(self, st):
        """Where the lesson is in its plan: the row's index, never back (a drill between the runs keeps it)."""
        plan = getattr(self, "lesson_plan", None) or []
        keys = [k for k, _t, _s in plan]
        phase = str(st.get("phase") or "")
        want = "review" if phase.startswith("recap") else "new" if phase == "new" else \
            "all" if phase.startswith("final") else None
        at = getattr(self, "lesson_plan_at", 0)
        if want in keys:
            at = max(at, keys.index(want))
        self.lesson_plan_at = at
        return at

    def plan_chips(self, st, y):
        """The plan during the lesson: its rows as small chips at the far side of the parts' dots, the done ones
        with ✓ in green, the one now in gold. Returns the x where they start (the dots stop before it)."""
        P, cv = self.P, self.cv
        plan = getattr(self, "lesson_plan", None)
        if not plan:                                 # a lesson started with no count on the screen (Telegram)
            plan = self.lesson_plan = self.lesson_plan_for(st.get("song") or "")
            self.lesson_plan_at = 0
        at = self.plan_step(st)
        short = {"review": self.tr("lp.c.review"), "new": self.tr("lp.c.new"), "all": self.tr("lp.c.all")}
        texts = [("✓ " if i < at else "") + short[k] for i, (k, _t, _s) in enumerate(plan)]
        ws = [cv.measure(t, 12, i == at) + 18 for i, t in enumerate(texts)]
        x = W - 24 - sum(ws) - 6 * (len(ws) - 1)
        start = x
        h = 20
        for i, (t, w) in enumerate(zip(texts, ws)):
            if i == at:
                cv.rect(x, y, w, h, (232, 182, 79, 52), r=h / 2)
                cv.text(t, x + w / 2, y + 14, 12, P["gold"], True, "center")
            else:
                cv.rect(x, y, w, h, (255, 255, 255, 20), r=h / 2)
                cv.text(t, x + w / 2, y + 14, 12, P["ok"] if i < at else P["dim"], False, "center")
            x += w + 6
        return start

    def lesson_stop(self):
        """The lesson's stop, a small pill in the top corner (stop_pill), asking first as before. The bar under the
        keys is gone in a lesson; bar_items keeps the stop for what reads it (the tour, the tests). Its width."""
        self.bar_items, self.bar_rects = [("■", self.tr("leave"), self.leave_lesson)], []
        return self.stop_pill(self.leave_lesson)

    def round_h(self):
        """The height of a round's chip: its text grows with the interface size (cv.zoom), the chip with it."""
        return max(22, round(12 * self.cv.zoom * 1.25 + 7))

    def round_line(self, st, y):
        """The rounds this part goes through, from the easiest, the one now in gold, the ones done in green: a new
        round never comes as a surprise. Nothing for a single round."""
        P, cv = self.P, self.cv
        rounds = [r for r in (st.get("rounds") or []) if r in ("demo", "lead", "ear", "memory")]   # as counted under it
        if len(rounds) < 2:
            return 24
        now, done = st.get("round_now"), set(st.get("round_done") or [])
        x = 24
        for r in rounds:
            text = self.tr("er.r." + r)
            if r in done:
                text = "✓ " + text
            w = cv.measure(text, 12, r == now) + 20
            h = self.round_h()
            ty = y + h / 2 + 5 * max(1.0, cv.zoom)
            if r == now:
                cv.rect(x, y, w, h, P["sel"], r=h / 2)
                cv.text(text, x + w / 2, ty, 12, (13, 20, 36), True, "center")
            else:
                cv.rect(x, y, w, h, P["panel"], r=h / 2)
                cv.text(text, x + w / 2, ty, 12, P["ok"] if r in done else P["dim"], False, "center")
            x += w + 6
        return x + 4                                 # where the line beside the rounds can start

    def contour(self, midi, at):
        """The tune of the part as a line that goes up and down: it shows that the C after a B goes up,
        though on the device's keys it is the key on the far left. The notes played are green, the next gold.
        Shown with the numbers and with the keys lit, not from memory."""
        P, cv = self.P, self.cv
        # 24 notes at most, around the next one; `at` counts in the whole list, other entries and all, so
        # each dot keeps its place in it (the gold dot went missing past 24 notes, or moved with a gap)
        idx = [i for i, n in enumerate(midi) if isinstance(n, int)]
        if len(idx) < 2:
            return
        k = next((j for j, i in enumerate(idx) if i >= at), len(idx)) if at >= 0 else 0
        first = max(0, min(k - 12, len(idx) - 24))
        idx = idx[first:first + 24]
        notes = [midi[i] for i in idx]
        x0, x1, top, bot = 30, 200, 90, 130
        lo, hi = min(notes), max(notes)
        step = (x1 - x0) / (len(notes) - 1)
        pts = [(x0 + i * step, (top + bot) / 2 if hi == lo else bot - (n - lo) / (hi - lo) * (bot - top))
               for i, n in enumerate(notes)]
        cv.polyline(pts, P["dim"], 2)
        for i, (x, y) in zip(idx, pts):
            if i == at:
                cv.circle(x, y, 6, P["gold"])
            else:
                cv.circle(x, y, 3.5, P["ok"] if 0 <= at and i < at else P["dim"])

    def key_arrow(self, rects, pc, up, beside):
        """↑ or ↓ over the key of the next note when it sounds above or below the keys' octave; beside
        the gold finger mark when there is one."""
        P, cv = self.P, self.cv
        r = next((k for k in rects if k[0] == pc), None)
        if not r:
            return
        _, x, y, w, _ = r
        with cv.physical():
            cv.text("↑" if up else "↓", x + w / 2 + (28 if beside else 0), y - 14, 22, P["ok"], True, "center")

    def view_summary(self, sm, t):
        P, cv = self.P, self.cv
        self.lesson_plan = None                      # the next lesson makes its own plan
        self.hills(0.4)
        x, y, w, h = 140, 110, 520, 250
        cv.rect(x, y, w, h, P["panel"], r=16)
        cv.text(cv.fit(song_title(sm.get("song", "")), w - 40, 24, True), x + w / 2, y + 48, 24, P["ink"], True, "center")
        cv.text(self.tr("learnedOf", k=sm.get("learned", 0), n=sm.get("total", 0)), x + w / 2, y + 88, 17, P["dim"], align="center")
        if sm.get("score") is not None:
            cv.text(f"{sm['score']}%", x + w / 2, y + 152, 48, P["gold"], True, "center")
        wk = sm.get("weakest")
        if isinstance(wk, dict) and wk.get("skill"):
            name = self.tr("skill." + str(wk["skill"]))
            cv.text(self.tr("weakest", s=name, p=round(100 * wk.get("level", 0))), x + w / 2, y + 196, 15, P["lit"], True, "center")
        extra = []
        if sm.get("drills"):
            extra.append(self.tr("sumDrill1") if sm["drills"] == 1 else self.tr("sumDrills", n=sm["drills"]))
        if sm.get("tired"):
            extra.append(self.tr("sumTired"))
        if extra:
            cv.text(cv.fit(" · ".join(extra), w - 40, 13), x + w / 2, y + 220, 13, P["dim"], align="center")
        cv.text(self.tr("goOn"), x + w / 2, y + h - 12, 13, P["dim"], align="center")

    # ------------------------------------------------------------------ songs and free play
    @staticmethod
    def same_song(a, b):
        """The bridge names the song playing as its file name, the list as the engine's name: the same
        words, whatever the spaces, underscores and case."""
        norm = lambda x: re.sub(r"[\W_]+", " ", str(x or "")).strip().lower()
        return bool(norm(a)) and norm(a) == norm(b)

    def song_is_playing(self, name):
        """This song plays now and is not paused: its button shows the pause sign."""
        s = self.screen
        return bool(s.song and not s.alarm and not s.paused_state() and self.same_song(s.song_name, name))

    def songs_play(self):
        """The ▶ of a song. A song that plays now: pause, or go on from the same place when paused
        (pianoDevice/pause, the bridge keeps the second). Another song while one plays: that one is stopped
        and this one starts. The alarm is never touched here."""
        s = self.screen
        songs = s.songs()
        if songs:
            name = songs[s.sel_song % len(songs)]["name"]
            if s.song and not s.alarm:
                if self.same_song(s.song_name, name):
                    was = s.paused_state()
                    s.hint_paused(not was)                     # the sign changes now, the bridge confirms
                    s.pub(TOPICS + "/pause", "resume" if was else "pause")
                    self.say(self.tr("songResumed" if was else "songPaused"))
                    return
                s.pub(TOPICS + "/stop", "Armonico Pi: another song")
            s.pub(TOPICS + "/play", f"{name}|Armonico Pi")
            self.say(f"Playing {song_title(name)}")      # the name as the list shows it, not the file's

    def bin_icon(self, cx, cy, col):
        """A small bin, drawn: the font has no such sign."""
        cv = self.cv
        cv.rect(cx - 9, cy - 8, 18, 3, col, r=1)               # the lid
        cv.rect(cx - 3, cy - 11, 6, 3, col, r=1)               # its handle
        cv.rect(cx - 7, cy - 4, 14, 15, col, r=2)              # the body
        for dx in (-3, 0, 3):
            cv.rect(cx + dx - 0.6, cy - 1, 1.2, 9, (0, 0, 0, 90))

    def song_delete(self, name):
        """A song taken off the device with its progress (the lesson engine's /songs/delete). One that plays now is
        stopped first; a song that came with the device is not put back by an update (the engine notes it)."""
        s = self.screen
        if s.song and not s.alarm and self.same_song(s.song_name, name):
            s.pub(TOPICS + "/stop", "Armonico Pi: song deleted")

        def done(ok, code):
            if ok:
                ov = s.engine.overview
                ov["songs"] = [x for x in ov.get("songs", []) if x.get("name") != name]
                n = len(s.songs())
                s.sel_song = min(s.sel_song, max(0, n - 1))
                self.toast(self.tr("delSongDone", s=song_title(name)), 3)
            else:
                self.toast(self.tr("resetBusy") if code == 409 else self.tr("failed"), 3)
            self.layer_dirty()
        s.engine.post("/songs/delete", {"name": name}, on_result=done)

    def songs_leave(self):
        """Out of the songs list: a song playing from it (or paused) is stopped, so it does not go on behind another
        screen. The alarm is never touched here."""
        s = self.screen
        if s.song and not s.alarm:
            s.pub(TOPICS + "/stop", "Armonico Pi: left the songs")

    def songs_start(self):
        songs = self.screen.songs()
        if songs:
            self.screen.start_lesson(songs[self.screen.sel_song % len(songs)]["name"])

    def view_songs(self, t):
        P, cv, s = self.P, self.cv, self.screen
        self.hills(0.45)
        songs = s.songs()
        if not songs and getattr(s, "song_lv", ""):
            s.song_lv = ""                                 # a level left with no songs: all again
            songs = s.songs()
        self.header(self.tr("songs"), str(len(songs)) if songs else "")
        on_net = bool(songs) and getattr(self, "sn_entry", False)       # Search online framed (views_songnet.py)
        on_imp = bool(songs) and getattr(self, "imp_entry", False)      # Songs from USB framed
        if songs:
            self.lv_chip(self.imp_entry_chip(self.sn_entry_chip(on_net) + 10, on_imp) + 10)
            self.bar([("☰", "", None), ("▼", self.tr("down"), lambda: self.songs_step(1)),
                      ("▲", self.tr("up"), lambda: self.songs_step(-1)),
                      ("✓", self.tr("sn.find"), self.open_songnet) if on_net else
                      ("✓", self.tr("c.open"), self.open_import) if on_imp else ("✓", self.tr("start"), self.songs_start)])
        else:
            # no songs: Search online and Songs from USB; ▼▲ choose between them, ✓ opens
            imp = getattr(self, "imp_entry", False)
            flip = lambda: setattr(self, "imp_entry", not getattr(self, "imp_entry", False))
            self.bar([("☰", "", None), ("▼", self.tr("down"), flip), ("▲", self.tr("up"), flip),
                      ("✓", self.tr("c.open"), self.open_import) if imp else ("✓", self.tr("sn.find"), self.open_songnet)])
        if not songs:
            self.sn_entry_card(24, 66, W - 48, 62, not getattr(self, "imp_entry", False))
            self.imp_entry_card(24, 136, W - 48, 62, getattr(self, "imp_entry", False))
            ov = s.engine.overview
            if not s.engine.ok:
                lines = [(self.tr("noEngine"), 18, P["ink"]), (s.engine.why[:80], 13, P["dim"])]
            elif s.engine.over_why:
                lines = [(self.tr("noLoad"), 18, P["ink"]), (s.engine.over_why[:80], 13, P["dim"])]
                if "401" in s.engine.over_why:
                    lines.append((self.tr("noCode"), 14, P["gold"]))
            elif ov.get("songs"):
                why = next((x.get("problem") for x in ov["songs"] if x.get("problem")), "")
                lines = [(self.tr("noneRead", n=len(ov["songs"])), 18, P["ink"]), (why[:80] or self.tr("seeLogs"), 13, P["dim"])]
            else:
                lines = [(self.tr("noSongs"), 18, P["ink"])]
            for i, (line, size, col) in enumerate(lines):
                cv.text(cv.fit(line, W - 48, size), 24, 232 + i * 28, size, col, size >= 18)
            return
        s.song_rows()                                # the page as it stands now (song_first)
        if len(songs) > 5:
            # a drag scrolls the list, as on the other lists; the marked song stays on the page
            def drag(d, n=len(songs)):
                first = max(0, min(n - 5, s.song_first + d))
                s.song_first = first
                s.sel_song = max(first, min(first + 4, int(getattr(s, "sel_song", 0)) % n))
            self.scroll_bar(66, 5 * 68 - 10, s.song_first, 5, len(songs))
            self.scroll_zone(24, 66, W - 48, 5 * 68, 68, drag)
        for i, _ in s.song_rows():
            song = songs[i]
            y = 66 + (i - s.song_first) * 68
            total, learned = int(song.get("total", 0)), int(song.get("learned", 0))
            done = learned >= total > 0
            sub = self.tr("partsDone", n=total) if done else self.tr("partsSome", n=total, k=learned) if learned \
                else self.tr("partsNew", n=total)
            if song.get("reading"):
                sub = self.tr("songReading")             # its numbers come with the next overview
            if not total and song.get("problem") and not song.get("reading"):
                sub = self.tr("songWide") if song.get("wide") else song["problem"]
            elif song.get("faded"):
                sub += " · " + (self.tr("faded1") if song["faded"] == 1 else self.tr("faded", n=song["faded"]))
            if song.get("level") in ("beginner", "intermediate", "advanced"):
                sub += " · " + self.tr("lv." + song["level"])
            self.hit(24, y, W - 48, 58, lambda i=i: (setattr(s, "sel_song", i), s.start_lesson(songs[i]["name"])))
            # ▶ on the card plays the song as it is, to hear it before learning it (✓ held does the same)
            px = W - 326                                 # between the name and the progress bar
            self.hit(px, y + 4, 52, 50, lambda i=i: (setattr(s, "sel_song", i), setattr(self, "sn_entry", False), setattr(self, "imp_entry", False),
                                                     self.songs_play()))
            learned_any = learned or song.get("last")
            bx = W - 24 - 124
            if learned_any:
                # this song from the start: a touch asks first (the row itself starts the lesson)
                self.hit(bx, y + 6, 56, 46, lambda n=song["name"]: self.ask(
                    self.tr("resetSongQ", s=song_title(n)), lambda: self.reset_song(n)))
            # the song deleted from the device: a touch asks first (song_delete)
            dx = W - 24 - 62
            self.hit(dx, y + 6, 56, 46, lambda n=song["name"]: self.ask(
                self.tr("delSongQ", s=song_title(n)), lambda: self.song_delete(n)))
            secs = song.get("secs")
            now_on = bool(s.song and not s.alarm and self.same_song(s.song_name, song["name"]))
            sel = i == s.sel_song % len(songs) and not on_net and not on_imp
            # the card without its name kept as the picture of its box (box_kept): it is the same every frame
            # but while the song plays from here (its slider moves). The name is drawn over it each frame: a long one
            # scrolls (cv.ticker). On a Pi 3 the cards were most of this screen's 40 ms (load test of 18.11.2026)
            ckey = None if now_on else (song.get("name"), sub, total, learned, song.get("faded"), song.get("level"), secs,
                                        bool(learned_any), sel, self.song_is_playing(song["name"]), y)
            ckey = ckey and ckey + (getattr(s, "song_first", 0),)
            if not self.box_kept(("song", i), ckey, 24, y, W - 48, 58):
                self.song_row_card(song, y, sel, px, bx, dx, sub, secs, now_on, learned, total, learned_any)
                self.box_keep(("song", i), ckey, 24, y, W - 48, 58)
            cv.ticker(song_title(song["name"]), 44, y + 26, W - 372, 19, P["ink"], t, True)
        # no line under the list for a song that cannot be a lesson (Für Elise, too wide for the 13 keys): "write
        # nothing" (21.11.2026). The full check still counts such songs

    def song_row_card(self, song, y, sel, px, bx, dx, sub, secs, now_on, learned, total, learned_any):
        """One song's card on the songs' screen, its name aside (view_songs draws it over the card)."""
        P, cv, s = self.P, self.cv, self.screen
        cv.rect(24, y, W - 48, 58, P["panel"], r=14)
        if sel:
            cv.rect(24, y, W - 48, 58, P["sel"], r=14, width=2)
        if isinstance(secs, (int, float)) and secs > 0:
            # how long the song plays, at the end of the line under its name, next to ▶ (18.11.2026); while it
            # plays: how far it is and how long it is, and the slider over the progress bar follows it
            mmss = lambda v: f"{int(v) // 60}:{int(v) % 60:02d}"
            if now_on:
                # as a player shows it, in the place of the learning bar (between ▶ and the buttons): the slider,
                # the time played under its start, the length under its end, left to right in both languages
                el = min(float(secs), s.play_elapsed()) if hasattr(s, "play_elapsed") else 0.0
                lo, hi = (W - 272, W - 160)
                if cv.mirrored:
                    lo, hi = W - hi, W - lo
                with cv.physical():
                    part = el / secs
                    cv.rect(lo, y + 23, hi - lo, 6, (128, 128, 128, 80), r=3)
                    cv.rect(lo, y + 23, max(4, (hi - lo) * part), 6, P["gold"], r=3)
                    cv.rect(lo + (hi - lo) * part - 5, y + 20, 10, 12, P["gold"], r=5)
                    cv.text(mmss(el), lo, y + 48, 12, P["gold"], True)
                    cv.text(mmss(secs), hi, y + 48, 12, P["dim"], True, "right")
                cv.text(self.short(sub, W - 380, 13), 44, y + 46, 13, P["dim"])
                self.bump(0.5)                         # drawn again as it runs
            else:
                cv.text(mmss(secs), px - 8, y + 46, 13, P["gold"], True, "right")
                cv.text(self.short(sub, W - 430, 13), 44, y + 46, 13, P["dim"])
        else:
            cv.text(self.short(sub, W - 380, 13), 44, y + 46, 13, P["dim"])
        cv.rect(px + 6, y + 11, 40, 36, (128, 128, 128, 40), r=10)
        cx = W - (px + 26) if cv.mirrored else px + 26
        with cv.physical():                          # ▶ points the same way in Hebrew: a sign, not text
            if self.song_is_playing(song["name"]):   # playing now: ‖, a touch pauses it
                cv.rect(cx - 7, y + 20, 5, 18, P["gold"], r=1)
                cv.rect(cx + 2, y + 20, 5, 18, P["gold"], r=1)
            else:
                cv.polygon([(cx - 6, y + 20), (cx - 6, y + 38), (cx + 9, y + 29)], P["dim"])
        # the learning bar, hidden while this song plays: then the one slider is the player's, under its name
        if not (now_on and isinstance(secs, (int, float)) and secs > 0):
            cv.rect(W - 272, y + 25, 110, 8, (128, 128, 128, 64), r=4)
        if learned and total and not (now_on and isinstance(secs, (int, float)) and secs > 0):
            cv.rect(W - 272, y + 25, max(8, 110 * min(1, learned / total)), 8, P["ok"], r=4)
        if learned_any:
            cv.rect(bx + 8, y + 11, 40, 36, (128, 128, 128, 40), r=10)
            cx, cy = bx + 28, y + 29                 # a circular arrow, drawn: the font has no such sign
            cv.arc(cx, cy, 9, 0.6, 2 * math.pi - 0.2, P["dim"], 2.5)
            ax, ay = cx + 9 * math.cos(0.6), cy + 9 * math.sin(0.6)
            cv.polygon([(ax - 5, ay - 1), (ax + 4, ay - 3), (ax + 1, ay + 6)], P["dim"])
        cv.rect(dx + 8, y + 11, 40, 36, (128, 128, 128, 40), r=10)
        self.bin_icon(dx + 28, y + 29, P["dim"])

    TOUCH_KEY_MAX = 20          # seconds: a key whose finger was never seen lifting is let go then

    def touch_keys(self, rects):
        """The keys drawn on this frame take touches, and a finger sliding over them plays each key
        it reaches (key_at, pointer_move), as a hand run along a piano."""
        rects = [self.touch_area(r) for r in rects]
        self.key_rects = rects
        self._keys_at = time.monotonic()             # keys are on the screen: touches are looked for within a frame (App.quick_touches)
        for kpc, x, y, w, h in reversed(rects):
            self.hits.append((x, y, w, h, lambda p=kpc: self.free_key(p)))

    BLACK_SIDE, BLACK_FOOT = 7, 12     # plan units of a black key's edge that a touch gives to the white key under it

    @classmethod
    def touch_area(cls, r):
        """The part of a key that takes a touch. A black key takes less than it shows: its sides and its
        lower end go to the white keys around it. A finger aimed at the top of a white key between two black
        ones landed on a black key, since a finger's touch is wider than the gap the picture leaves."""
        kpc, x, y, w, h = r
        if kpc % 12 in (1, 3, 6, 8, 10):
            return (kpc, x + cls.BLACK_SIDE, y, w - 2 * cls.BLACK_SIDE, h - cls.BLACK_FOOT)
        return r

    def key_at(self, x, y):
        for kpc, kx, ky, kw, kh in getattr(self, "key_rects", ()) or ():   # the black keys come first
            if kx <= x <= kx + kw and ky <= y <= ky + kh:
                return kpc
        return None

    def pointer_move(self, px, py):
        """A finger (or the mouse button) held down and moving: on a new key, the key before lets go and
        the new one sounds. Only for a press that began on a key, so a swipe elsewhere plays nothing."""
        if self.clock_move(px, py):
            return                                   # the clock's hand follows the finger (views_clock.py)
        who = getattr(self, "pointer_id", "mouse")
        # 18.12.2026: a slide plays on every screen again. A filter put in that day (only a touch coming down played a
        # key in the game and in a lesson) was never asked for, and the game by touch got worse with it
        if who not in getattr(self, "_sliding", set()):
            return
        x, y = self.cv.to_plan(px, py)
        pc = self.key_at(x, y)
        cur = getattr(self, "_touch_held", {}).get(who)
        if pc is None:
            self.release_touch_key(who)              # slid off the keys: silent until it reaches one again
        elif cur is None or getattr(self, "_touch_key", {}).get(who) != pc:
            self.free_key(pc)

    def touch_off(self):
        return self.play_input() == "off"

    def free_key(self, pc):
        """A touch on a key plays it on the device's own sound at once, like a real key (armonico_pi.py,
        pianoDevice/device/note), and the lesson engine hears it as one. The note sounds while the finger (or
        the mouse button) stays down and is let go when it lifts, as on a piano: before, every touch was
        let go after a fixed 0.35 s, so a held key stopped after about half a second, pedal or not."""
        if self.touch_off():
            if time.time() - getattr(self, "_touch_off_said", 0) > 4:
                self._touch_off_said = time.time()
                self.toast(self.tr("touchOff"), 3)
            return
        note = 12 * (self.screen.octave + 1) + pc
        who = getattr(self, "pointer_id", "mouse")
        held = getattr(self, "_touch_held", {})
        self._touch_held = held
        if who in held:
            self.release_touch_key(who)
        gen = getattr(self, "_touch_gen", {})
        self._touch_gen = gen
        gen[note] = gen.get(note, 0) + 1
        mine = gen[note]
        held[who] = (note, mine)
        self._touch_key = {**getattr(self, "_touch_key", {}), who: pc}     # the key under the finger, whatever the octave
        self._sliding = getattr(self, "_sliding", set()) | {who}   # until it lifts: a slide plays on (pointer_move)
        self.screen.pub(TOPICS + "/device/note", f"on {note}")
        # the lift never came (a lost event): let go by follow_touch_keys on the loop. A timer thread
        # for each key made hundreds of threads in a glissando, and quitting waited for them
        due = getattr(self, "_touch_due", {})
        self._touch_due = due
        due[who] = (time.monotonic() + self.TOUCH_KEY_MAX, note, mine)
        self.screen.flash[pc] = time.time()
        if self.view == "game":
            self.game_touched(pc)                    # judged as it lands (views_game.py)
        # the lesson engine hears this press too, and lists it a moment later with the keys pressed:
        # that copy is the same press (follow_keys takes it off), not a second note
        sent = getattr(self.screen, "touch_sent", None)
        if sent is None:
            sent = self.screen.touch_sent = []
        sent[:] = [x for x in sent if time.time() - x[1] < 2] + [(pc % 12, time.time())]   # no copy came: dropped

    def follow_touch_keys(self):
        """A touched key still held TOUCH_KEY_MAX seconds after its press is let go (from tick)."""
        due = getattr(self, "_touch_due", None)
        if not due:
            return
        now, held = time.monotonic(), getattr(self, "_touch_held", {})
        for who, (at, note, mine) in list(due.items()):
            if held.get(who) != (note, mine):
                due.pop(who, None)                   # lifted, or another press of this finger since
            elif now >= at:
                due.pop(who, None)
                self.release_touch_key(who)

    def release_touch_key(self, who):
        held = getattr(self, "_touch_held", {})
        got = held.pop(who, None)
        if got is None:
            return
        note, mine = got
        if getattr(self, "_touch_gen", {}).get(note) == mine:   # not struck again by another finger meanwhile
            self.screen.pub(TOPICS + "/device/note", f"off {note}")

    def view_free(self, t):
        P, cv, s = self.P, self.cv, self.screen
        self.hills(0.45)
        self.header(self.tr("free"), self.tr("pedalOn") if s.pedal else self.tr("pedalOff"))
        cv.text(self.tr("octave"), W - 24, 80, 13, P["dim"], align="right")
        cv.text(str(s.octave), W - 24, 108, 24, P["sel"], True, "right")
        # the notes played sit in the middle, cut from the start, so they never reach the recording's
        # buttons on one side or the octave's corner on the other
        self.draw_rec_buttons(t)
        if self.free_notes:
            with cv.physical():
                cv.text(cv.fit(self.free_line(), 340, 20, True), W / 2, 104, 20, P["ink"], True, "center")
        else:
            cv.text(self.short(self.tr("playSomething"), 340, 20, True), W / 2, 104, 20, P["ink"], True, "center")
        pc, at = self.free_lit
        rects = self.keys(150, pc if t - at < 0.35 else None, flash=s.flash)
        self.touch_keys(rects)
        self.bar([("☰", self.tr("menu"), None), ("▼", self.tr("oct"), lambda: self.octave_move(-1)),
                  ("▲", self.tr("oct"), lambda: self.octave_move(1)), ("✓", self.tr("songs"), lambda: self.go("songs"))])

    # ------------------------------------------------------------------ hardware test
    def open_test(self):
        self.screen.test = {"keys": set(), "buttons": {}, "taps": [], "speaker": "",
                            "usb": {"name": "", "note": None, "n": 0}}
        self.screen.view = "test"
        self.go("test")

    def tone(self, side):
        s = self.screen
        if not self.mixer_ready():
            self.toast(self.tr("noSound"), 4)
            return
        s.test_tone(side, quiet=True)
        self.toast(self.tr("toneSide", s=self.tr("left" if side == "left" else "right")), 2)

    def usb_test_line(self, tst):
        """A USB keyboard has a test of its own: the keys' test does not hear it, and in the test it
        plays nothing (armonico_pi.py only says what was played)."""
        u = tst.get("usb") or {}
        if u.get("n"):
            n = u["note"]
            return self.tr("usbOf", name=u.get("name") or self.tr("c.kbUsb"),
                           note=f"{NOTE_NAMES[n % 12]}{n // 12 - 1}", n=u["n"])
        return self.tr("usbPlay") if getattr(self, "keyboards", None) else self.tr("usbNone")

    def view_test(self, t):
        P, cv, s = self.P, self.cv, self.screen
        mod = sys.modules.get(type(s).__module__)
        tst = s.test
        # the texts clear of the corner rings, which sat on them (ring 30 px in, 18 px round)
        self.header(self.tr("test"), self.tr("testHint"), inset=max(0, 56 - int(min(22 - cv.vx, 22 + cv.vx + cv.vw - W))), temp=True)
        now = time.time()
        key_pins = getattr(mod, "KEY_PINS", [])
        btn_pins = getattr(mod, "BUTTON_PINS", {})
        with cv.physical():
            n_keys = self.key_total()
            kp = 58                                   # 13 keys: C to C, the last the high C
            for pc in range(n_keys):
                x, y = 24 + pc * kp, 62
                live = now - max(s.flash.get(pc, 0), tst.get("at", {}).get(pc, 0)) < 0.25
                done = pc in tst["keys"]
                cv.rect(x, y, kp - 5, 62, P["ok"] if live else P["gold"] if done else P["panel"], r=8)
                col = (13, 20, 36) if live or done else P["ink"]
                cv.text(NOTE_NAMES[pc % 12], x + (kp - 5) / 2, y + 34 if pc >= 12 else y + 26, 17, col, True, "center")
                if pc >= 12:                         # the high C: a small word over its name
                    zoom = cv.zoom                   # the small word keeps its size: the box does not grow
                    cv.zoom = 1.0
                    try:
                        cv.text(cv.fit(self.tr("chk.high"), kp - 9, 9), x + (kp - 5) / 2, y + 13, 9, col, align="center")
                    finally:
                        cv.zoom = zoom
                pin = f"GPIO {key_pins[pc] if pc < len(key_pins) else '?'}"
                cv.text(pin if cv.measure("GPIO 27", 11) <= kp - 7 else pin[5:], x + (kp - 5) / 2, y + 52, 11, col, align="center")   # "GPIO 17", or "17" when it does not fit
            for i, (name, sym) in enumerate((("menu", "☰"), ("down", "▼"), ("up", "▲"), ("ok", "✓"))):
                x, y = 24 + i * 190, 134                 # the 4 buttons across the row
                n = tst["buttons"].get(name, 0)
                cv.rect(x, y, 182, 62, P["gold"] if n else P["panel"], r=8)
                col = (13, 20, 36) if n else P["ink"]
                cv.text(sym, x + 91, y + 28, 20, col, True, "center")
                lab = f"GPIO {btn_pins.get(name, '?')} · {n}"
                cv.text(lab if cv.measure(lab, 12) <= 172 else lab[5:], x + 91, y + 52, 12, col, align="center")
        corners = tst.setdefault("corners", set())
        cv.rect(24, 206, 276, 200, P["panel"], r=10)
        for i, line in enumerate(cv.wrap(self.tr("touchHere", n=len(corners)), 240, 15)):
            cv.text(line, 36, 236 + i * 22, 15, P["ok"] if len(corners) == 4 else P["ink"], True)

        cv.rect(312, 206, 464, 200, P["panel"], r=10)
        keys_ok, btn_ok = len(tst["keys"]) == n_keys, len(tst["buttons"]) >= 4
        if keys_ok and btn_ok and not tst.get("kept"):
            tst["kept"] = True                       # the diagnosis counts the wiring as checked from now on
            self.save(hw_test={"at": time.time()})
        spk = tst["speaker"]
        lines = [(self.tr("keysOf", n=len(tst["keys"]), t=n_keys), P["ok"] if keys_ok else P["ink"]),
                 (self.tr("btnsOf", n=len(tst["buttons"])), P["ok"] if btn_ok else P["ink"]),
                 (self.usb_test_line(tst), P["ok"] if tst.get("usb", {}).get("n") else P["ink"]),
                 (self.tr("speakers", s=self.tr("played", s=self.tr("left" if spk == "left" else "right")) if spk
                          else self.tr("speakersHint")), P["ink"]),
                 (self.tr("netIs", ip=self.ip or self.tr("c.noNet")), P["ink"]),
                 (self.tr("powerHint"), P["dim"]), (self.tr("frameHint"), P["dim"])]
        parts = [(part, col) for line, col in lines for part in cv.wrap(line, 440, 13)]
        # the lines share the panel: the pitch shrinks when there are many (a larger interface size wraps more)
        pitch = min(22 * max(1.0, min(cv.zoom, 1.2)), (404 - 230) / max(1, len(parts)))
        yy = 230
        for part, col in parts:
            cv.text(part, 324, yy, 13, col)
            yy += pitch
        with cv.physical():
            cv.rect(cv.vx + 1, cv.vy + 1, cv.vw - 2, cv.vh - 2, P["gold"], width=2)
        self.bar([("◀", self.tr("left"), lambda: self.tone("left")), ("▶", self.tr("right"), lambda: self.tone("right")),
                  ("■", self.tr("done"), lambda: self.go("settings"))], inset=RING_INSET)
        with cv.physical():                          # the corner rings over everything, the button bar too
            for i, (tx, ty) in enumerate(self.touch_targets()):
                on = i in corners
                cv.circle(tx, ty, 18, P["ok"] if on else P["gold"], width=0 if on else 4)

    def open_net_settings(self):
        """The rest screen's "No network" chip: Settings › Network and links (the page of what works without a
        network was taken out, 21.11.2026)."""
        self.page, self.sel = "net", 0
        self.go("settings")


class _null:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False
