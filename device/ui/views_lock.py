"""The screen lock (20.12.2026): the screen stops answering touches, the keys still play.

Locked from Settings › System, or by a press of the power button. It opens by holding the power button or the lock in
the middle of the screen, the same LOCK_HOLD seconds and the same ring (22.12.2026: a short press does not open it), or by
holding ☰ on the device, so it can be opened with none of the buttons wired. With a code set, the hold brings a
number pad and the code opens it. The code is kept only as a salted hash in the settings.

The lock takes the touches itself, before the screen's own handling (App.event): a touch on the panel's noise is a
few milliseconds long (GHOST_MS), and the lock asks for a held finger, so the noise never opens it. The pad's keys
count on the finger's lifting, and only after GHOST_MS on the glass, as every touch of the screen does."""
import hashlib
import math
import os
import time

W, H = 800, 480
LOCK_HOLD = 1.5                  # seconds the lock is held before it opens
LOCK_R = 56                      # the lock's touch circle, plan pixels
LOCK_X, LOCK_Y = W / 2, 250      # in the middle, away from the panel's edge that touches by itself
CODE_LEN = 4
PAD_IDLE = 20.0                  # seconds untouched before the pad goes and the lock stands again
MSG_SECS = 2.5                   # a wrong code's line on the pad, until it goes or a digit is typed
KEY_W, KEY_H, KEY_GAP = 84, 54, 10
PAD_TOP = 150
PAD_KEYS = ("1", "2", "3", "4", "5", "6", "7", "8", "9", "✕", "0", "⌫")


def code_hash(code, salt):
    return hashlib.sha256((salt + ":" + code).encode()).hexdigest()


class LockViews:
    # ---- state
    def lock_active(self):
        return bool(getattr(self, "locked", False) or getattr(self, "lock_pad", None))

    def lock_has_code(self):
        return bool(self.st.get("lock_code"))

    def lock_now(self):
        """Locks the screen (Settings › System › Screen lock). Kept in the settings: a restart stays locked."""
        self.locked = True
        self.lock_pad = None
        self.lock_hold = None
        self.save(locked=True)
        self.layer_dirty(backdrop=False)

    def lock_open(self):
        self.locked = False
        self.lock_pad = None
        self.lock_hold = None
        self.save(locked=False)
        self.layer_dirty(backdrop=False)

    def lock_passed(self):
        """The lock held long enough: open, or the pad first when a code is set."""
        self.lock_hold = None
        if self.lock_has_code():
            self.lock_pad = {"mode": "enter", "digits": "", "first": "", "at": time.monotonic()}
        else:
            self.lock_open()

    def lock_card(self):
        """Settings › System › Screen lock: one card. A press asks: lock now (✓), or the code (☰), set or taken off."""
        self.ask(self.tr("lock.q"), self.lock_now, self.lock_set_code,
                 labels=(self.tr("lock.codeBtn"), self.tr("lock.lockBtn")))

    def lock_set_code(self):
        """Settings › System › Lock code: a new code typed twice, or the code taken off after a question."""
        if self.lock_has_code():
            self.ask(self.tr("lock.offQ"), lambda: (self.save(lock_code="", lock_salt=""),
                                                     self.toast(self.tr("lock.offDone"), 3)))
            return
        self.lock_pad = {"mode": "set1", "digits": "", "first": "", "at": time.monotonic()}

    # ---- input
    def lock_event(self, e, sw, sh):
        """A touch while locked or while the pad is up: taken here. True when the event was taken."""
        pg = self.pg
        finger = e.type in (pg.FINGERDOWN, pg.FINGERUP, getattr(pg, "FINGERMOTION", -4))
        mouse = e.type in (pg.MOUSEBUTTONDOWN, pg.MOUSEBUTTONUP, pg.MOUSEMOTION) and not getattr(e, "touch", False)
        if not (finger or mouse):
            # a USB keyboard's typing is not let through either; leaving the program and the window are
            return e.type in (pg.KEYDOWN, pg.KEYUP, pg.TEXTINPUT)
        if finger:
            px, py, who = e.x * sw, e.y * sh, getattr(e, "finger_id", 0)
            down, up = e.type == pg.FINGERDOWN, e.type == pg.FINGERUP
        else:
            px, py = e.pos
            who = "mouse"
            down = e.type == pg.MOUSEBUTTONDOWN and e.button == 1
            up = e.type == pg.MOUSEBUTTONUP and e.button == 1
        if down and self.woke():
            return True                                  # asleep: the touch only wakes the screen
        x, y = self.cv.to_plan(px, py)
        now = time.monotonic()
        pad = getattr(self, "lock_pad", None)
        if pad is not None:
            if down:
                self._lock_tap = (who, now, x, y)
            elif up:
                tap, self._lock_tap = getattr(self, "_lock_tap", None), None
                if tap and tap[0] == who and now - tap[1] >= self.GHOST_MS / 1000:
                    key = self.lock_key_at(tap[2], tap[3])
                    if key is not None and key == self.lock_key_at(x, y):
                        self.lock_press(key)
            return True
        if down and (x - LOCK_X) ** 2 + (y - LOCK_Y) ** 2 <= LOCK_R ** 2:
            self.lock_hold = (who, now)
        elif up and getattr(self, "lock_hold", None) and self.lock_hold[0] == who:
            self.lock_hold = None
        elif not down and not up and getattr(self, "lock_hold", None) and self.lock_hold[0] == who \
                and (x - LOCK_X) ** 2 + (y - LOCK_Y) ** 2 > (LOCK_R * 1.6) ** 2:
            self.lock_hold = None                        # the finger slid off the lock
        return True

    def lock_button(self, name, hold):
        """A button while locked: only ☰ held opens it (the same as holding the lock). With the pad up, ☰ cancels."""
        if self.woke():
            return
        if getattr(self, "lock_pad", None) is not None:
            if name == "menu" and not hold:
                self.lock_press("✕")
            return
        if name == "menu" and hold and getattr(self, "locked", False):
            self.lock_passed()

    def lock_key_at(self, x, y):
        x0 = W / 2 - (3 * KEY_W + 2 * KEY_GAP) / 2
        for i, k in enumerate(PAD_KEYS):
            kx = x0 + (i % 3) * (KEY_W + KEY_GAP)
            ky = PAD_TOP + (i // 3) * (KEY_H + KEY_GAP)
            if kx <= x <= kx + KEY_W and ky <= y <= ky + KEY_H:
                return k
        return None

    def lock_press(self, key):
        pad = self.lock_pad
        if pad is None:
            return
        pad["at"] = time.monotonic()
        if key == "✕":
            self.lock_pad = None                         # entering: the lock stands again; setting: nothing changed
            return
        if key == "⌫":
            pad["digits"] = pad["digits"][:-1]
            return
        pad["digits"] += key
        if len(pad["digits"]) < CODE_LEN:
            return
        code, pad["digits"] = pad["digits"], ""
        if pad["mode"] == "enter":
            salt = self.st.get("lock_salt") or ""
            if code_hash(code, salt) == self.st.get("lock_code"):
                self.lock_open()
            else:
                # on the pad itself (21.12.2026, "a wrong code says nothing"): a toast was drawn under the lock's shade
                pad["msg"] = ("lock.wrong", time.monotonic())
        elif pad["mode"] == "set1":
            pad["first"], pad["mode"] = code, "set2"
        else:
            if code == pad["first"]:
                salt = os.urandom(8).hex()
                self.save(lock_code=code_hash(code, salt), lock_salt=salt)
                self.lock_pad = None
                self.toast(self.tr("lock.codeSet"), 3)
            else:
                pad["first"], pad["mode"] = "", "set1"
                pad["msg"] = ("lock.noMatch", time.monotonic())

    # ---- drawing
    def draw_lock(self):
        """Over the frame, after everything else is drawn (a step of its own in the frame, app.py)."""
        if not self.lock_active():
            return
        now = time.monotonic()
        hold = getattr(self, "lock_hold", None)
        if hold and now - hold[1] >= LOCK_HOLD:
            self.lock_passed()                           # held long enough, whatever is drawn
            if not self.lock_active():
                return
        if self.asleep():
            return
        cv, tr = self.cv, self.tr
        pad = getattr(self, "lock_pad", None)
        if pad is not None and now - pad.get("at", now) > PAD_IDLE:
            self.lock_pad = pad = None
            if not getattr(self, "locked", False):
                return
        self.bump()                                      # drawn on every frame while it is up
        cv.rect(cv.vx, cv.vy, cv.vw, cv.vh, (6, 10, 20, 205))
        white, dim, gold = (255, 255, 255), (170, 182, 205), (232, 190, 92)
        if pad is not None:
            title = {"enter": "lock.enter", "set1": "lock.new", "set2": "lock.again"}[pad["mode"]]
            cv.text(tr(title), W / 2, 70, 20, white, True, "center")
            msg = pad.get("msg")
            bad = msg is not None and now - msg[1] < MSG_SECS and not pad["digits"]
            if bad:
                cv.text(tr(msg[0]), W / 2, 142, 15, (240, 120, 110), True, "center")
            # a number pad is laid out the same in every language (1 at the top left, as on a phone), and its keys
            # are found by the touch's place before mirroring (lock_key_at): drawn unmirrored
            with cv.physical():
                for i in range(CODE_LEN):
                    cx = W / 2 + (i - (CODE_LEN - 1) / 2) * 30
                    # a wrong code: the four dots red and shaking for a moment, as a phone's
                    shake = 6 * math.sin((now - msg[1]) * 40) * max(0.0, 1 - (now - msg[1]) / 0.5) if bad else 0
                    col = (240, 120, 110) if bad else white if i < len(pad["digits"]) else dim
                    cv.circle(cx + shake, 112, 8, col, 0 if bad or i < len(pad["digits"]) else 2)
                x0 = W / 2 - (3 * KEY_W + 2 * KEY_GAP) / 2
                for i, k in enumerate(PAD_KEYS):
                    kx = x0 + (i % 3) * (KEY_W + KEY_GAP)
                    ky = PAD_TOP + (i // 3) * (KEY_H + KEY_GAP)
                    cv.rect(kx, ky, KEY_W, KEY_H, (29, 39, 64), r=12)
                    cv.text(k, kx + KEY_W / 2, ky + KEY_H / 2 + 8, 22, white, True, "center")
            return
        cv.text(tr("lock.title"), W / 2, 150, 24, white, True, "center")
        hold = getattr(self, "lock_hold", None)
        part = min(1.0, (now - hold[1]) / LOCK_HOLD) if hold else 0.0
        cv.circle(LOCK_X, LOCK_Y, LOCK_R, (29, 39, 64))
        cv.circle(LOCK_X, LOCK_Y, LOCK_R, dim, 2)
        if part > 0:
            cv.arc(LOCK_X, LOCK_Y, LOCK_R - 3, -math.pi / 2, -math.pi / 2 + 2 * math.pi * part, gold, 6)
        # the lock itself, the same drawn sign as on the power menu (widgets.power_sign): smoothed bands and a rounded
        # body (22.12.2026, "the lock is still pixelated")
        self.power_sign("lock", LOCK_X, LOCK_Y - 4, white)
        cv.text(tr("lock.hold"), W / 2, LOCK_Y + LOCK_R + 36, 16, dim, False, "center")
