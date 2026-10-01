"""light.py - the screen's brightness: the day level, and the night level while night mode is active.

The levels are the backlight's own (/sys/class/backlight, root_actions.py set-brightness): the PiTFT50 V2.1
dims for real at every level from 5% to 100% (tried on the device step by step, 18.11.2026). Before, it was set
only fully on or off and the level was drawn as a dark layer over every frame, which cost time on every frame
and only darkened the picture, with the light behind it still at full. The drawn layer (or the display's gamma
table on KMS, App.gamma_dim) is left for a screen with no backlight here, or one whose backlight cannot be set.
An HDMI monitor has none here: it is asked once through its cable (DDC/CI, root_actions.ddc_brightness), and one that
answers dims for real too (21.11.2026).
The level is as the eye sees it (root_actions.backlight_share, CIE L*): written straight, 75% and 50% looked nearly
like 100%, and the drawn layer had looked darker (18.11.2026).
Fully on at every start, so a restart always brings the light back.
Writing the backlight needs root: the root unit does it (root_actions.py set-brightness).
"""
import glob
import os
import threading
import time

BACKLIGHT = "/sys/class/backlight"
DAY_LEVELS = (100, 75, 50, 25)
# night mode's 3 strengths: (screen brightness %, volume %), both fixed values that drop together, close to each other.
# The volume is cubed on its way to the speaker (armonico_pi.loudness), so the steps are about -9, -16 and -24 dB
# from 100%: a fixed 20% was -42 dB, and on AUX and on Bluetooth night mode sounded like no sound at all.
NIGHT_STRENGTH = ((75, 70), (50, 55), (25, 40))
NIGHT_FLOOR = 35        # night mode never takes the volume below this (cubed, about -27 dB); a lower day volume stays as it is


def night_volume(day, fixed):
    """The volume while night mode is active: the strength's fixed volume, never above the day's own volume
    (a day volume already quieter than the strength stays as it is) and never under NIGHT_FLOOR."""
    day = max(0, min(100, int(day)))
    if day <= NIGHT_FLOOR:
        return day
    return max(NIGHT_FLOOR, min(day, int(fixed)))
NIGHT_WHEN = ("sun", "hours", "off")  # the older single choice: sunset to sunrise, 2 chosen times, or never
NIGHT_AUTO = ("sun", "hours", "manual")  # what turns night mode on while its switch is on: sunset to sunrise, 2 chosen times, or only the switch


def backlights(root=BACKLIGHT):
    """[(path, max)] of the backlights the system shows, readable without root."""
    found = []
    for d in sorted(glob.glob(os.path.join(root, "*"))):
        try:
            top = int(open(os.path.join(d, "max_brightness")).read().strip())
        except (OSError, ValueError):
            continue
        if top > 0 and os.path.exists(os.path.join(d, "brightness")):
            found.append((d, top))
    return found


class Light:
    """Follows the wanted level and changes the backlight only when it changes, so the screen's own
    buttons keep working until the next change (sunset, sunrise, a new choice in the settings)."""

    def __init__(self, request, root=BACKLIGHT):
        self.request, self.root = request, root
        self.has = bool(backlights(root))
        self.ext = None                    # an HDMI monitor's own backlight through its cable (root_actions.py
                                           # ddc_brightness): None until asked once, then True or False
        self.applied = None
        self.busy = False
        self.fails, self.wait_until = 0, 0.0
        self.born = time.monotonic()
        self.looked = self.born
        self.again = list(self.AGAIN)

    # 20.12.2026 ("the brightness is not kept when the Pi starts again"): at boot the panel's backlight can come up
    # after the screen program, or come up at its own full level after the first write. The level is written again a
    # few times in the first minute, and a backlight not there at the start is looked for again for two minutes
    AGAIN = (5.0, 20.0, 60.0)
    LOOK_FOR = 120.0

    LOWEST = 5               # % of the backlight at the lowest level above off: the panel stays readable

    def want(self, pct):
        """pct 0..100. Returns the darkening still to draw (0..1): none when the backlight takes the level."""
        pct = max(0, min(100, int(pct)))
        dim = min(0.85, (100 - pct) / 100) if 0 < pct < 100 else 0.0
        now = time.monotonic()
        if not self.has and now - self.born < self.LOOK_FOR and now - self.looked >= 5.0:
            self.looked = now
            if backlights(self.root):
                self.has, self.applied, self.fails, self.wait_until = True, None, 0, 0.0   # it came up: set it now
        if self.again and now - self.born >= self.again[0]:
            self.again.pop(0)
            if self.has and not self.busy:
                self.applied, self.fails, self.wait_until = None, 0, 0.0              # written once more
        if not self.has and self.ext is None and not self.busy:
            self.busy = True                     # asked once: a monitor that answers takes the level itself from now on

            def ask(first=max(self.LOWEST, pct) if pct > 0 else 0):
                try:
                    ok, _ = self.request("set-brightness", pct=first, timeout=30)
                    self.ext = bool(ok)
                    if ok:
                        self.applied = first
                except Exception:
                    self.ext = False
                finally:
                    self.busy = False
            threading.Thread(target=ask, daemon=True).start()
        if not (self.has or self.ext) or self.fails >= 3:
            # no backlight, or one that kept refusing: the level drawn over the picture as before
            return 0.85 if pct == 0 else dim
        # the backlight itself goes down: nothing drawn over the picture. A monitor's lowest light is still a lit
        # screen, so "off" is drawn dark over it as well
        dim = 0.85 if pct == 0 and not self.has else 0.0
        pct = max(self.LOWEST, pct) if pct > 0 else 0
        if pct != self.applied and not self.busy and time.monotonic() >= self.wait_until:
            self.busy, self.applied = True, pct

            def go():
                try:
                    ok, _ = self.request("set-brightness", pct=pct, timeout=30)
                    if ok:
                        self.fails = 0
                    else:
                        # tried again later, waiting longer each time (30 s, 1, 2, 4 minutes, then 10):
                        # every try starts the root unit, and other requests wait behind it
                        self.fails += 1
                        self.wait_until = time.monotonic() + min(600, 30 * 2 ** (self.fails - 1))
                        self.applied = None
                finally:
                    self.busy = False
            threading.Thread(target=go, daemon=True).start()
        return dim
