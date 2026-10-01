"""screensize.py - the physical size class of the connected screen: 3.5", 4.3", 5", 7" or 10".

The class comes from the screen's own size in millimetres (the EDID the display driver publishes under
/sys/class/drm), because a 5" and a 7" panel can both be 800x480. When the panel reports none (a DSI
panel often does not), the resolution decides. With no panel of its own connected, a screen on HDMI alone (a Pi
screen or a monitor) is the device's one screen, and its EDID size counts too, when it is believable for its pixels.
ARMONICO_SCREEN_INCH forces a class, for testing.
The plan stays 800x480 and is scaled to the screen's pixels by the canvas; the class sets how many
cards a settings page holds and how large the text is drawn in them."""
import glob
import math
import os

# class: (columns, rows, text factor). Cards per page = columns x rows.
LAYOUT = {3.5: (1, 4, 1.18), 4.3: (2, 3, 1.1), 5.0: (2, 4, 1.0), 7.0: (3, 4, 1.0), 10.0: (3, 5, 1.0)}


def classify(inch):
    """The nearest class to a diagonal in inches (the bounds sit between the classes)."""
    if inch < 3.9:
        return 3.5
    if inch < 4.65:
        return 4.3
    if inch < 6.0:
        return 5.0
    if inch < 8.5:
        return 7.0
    return 10.0


def _edid_mm(raw):
    if len(raw) < 23 or raw[:8] != b"\x00\xff\xff\xff\xff\xff\xff\x00":
        return None
    w, h = raw[21] * 10, raw[22] * 10                  # centimetres in the base block
    if len(raw) >= 72 and raw[54] | raw[55]:           # the first detailed timing has it in millimetres
        w, h = raw[66] | ((raw[68] & 0xF0) << 4), raw[67] | ((raw[68] & 0x0F) << 8)
    return (w, h) if w > 0 and h > 0 else None


INTERNAL = ("DSI", "DPI", "EDP", "LVDS")


# Pixels per inch a real screen has: a screen on HDMI whose EDID size gives fewer or more is not believed (cheap Pi
# screens on HDMI often send a made-up size, a 5" one saying 70"), and the resolution decides instead
PPI_MIN, PPI_MAX = 35, 450


def drm_inches(root="/sys/class/drm", w=None, h=None):
    """The diagonal in inches of the device's own panel (a DSI, DPI, eDP or LVDS connector) that reports its size,
    or None. An HDMI screen beside it is ignored: the device is built around its panel. With no panel of its own
    connected, the first HDMI screen connected is the one screen (diag.displays), and its size counts if its pixels
    per inch (w x h, the screen's) are believable."""
    own_connected = False
    for d in sorted(glob.glob(os.path.join(root, "card*-*"))):
        kind = os.path.basename(d).split("-", 1)[1].upper()
        if not kind.startswith(INTERNAL):
            continue
        try:
            if open(os.path.join(d, "status")).read().strip() != "connected":
                continue
            own_connected = True
            mm = _edid_mm(open(os.path.join(d, "edid"), "rb").read())
        except OSError:
            continue
        if mm:
            return math.hypot(*mm) / 25.4
    if own_connected:
        return None
    for d in sorted(glob.glob(os.path.join(root, "card*-HDMI*"))):
        try:
            if open(os.path.join(d, "status")).read().strip() != "connected":
                continue
            mm = _edid_mm(open(os.path.join(d, "edid"), "rb").read())
        except OSError:
            continue
        if not mm:
            return None
        inch = math.hypot(*mm) / 25.4
        if w and h and not PPI_MIN <= math.hypot(w, h) / inch <= PPI_MAX:
            return None
        return inch
    return None


def by_resolution(w, h):
    """The class when the screen reports no size: the usual panel for each resolution."""
    px = max(w, h)
    if px <= 480:
        return 3.5
    if px <= 800:
        return 5.0
    if px <= 1024:
        return 7.0
    return 10.0


def detect(w=800, h=480, env=None, root="/sys/class/drm"):
    v = (os.environ if env is None else env).get("ARMONICO_SCREEN_INCH", "").strip()
    try:
        if v:
            return classify(float(v))
    except ValueError:
        pass
    inch = drm_inches(root, w, h)
    return classify(inch) if inch else by_resolution(w, h)


def layout(cls):
    """(columns, rows, text factor) of a class."""
    return LAYOUT.get(cls, LAYOUT[5.0])
