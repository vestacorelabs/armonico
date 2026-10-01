#!/usr/bin/env python3
"""Draws the installer's wizard images from the logo in windows/installer/art, in the app's colors.

    python3 windows/tools/make-wizard-images.py

Writes windows/installer/images/: the large image of the Welcome and Finish pages (the lesson
screen's banner: the logo for dark backgrounds over the brand's blue and a dark keyboard) and the small image at the top of the other pages (the
icon on the rail's navy), each at 100, 125, 150 and 200 percent, as 24-bit BMP files, which is
what Inno Setup reads. Needs Pillow. The BMP files are committed, so a build does not need it.
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
IMAGES = ROOT / "windows" / "installer" / "art"
OUT = ROOT / "windows" / "installer" / "images"
FONT = ROOT / "windows" / "Assets" / "Heebo-Regular.ttf"

NAVY = (0x0E, 0x2A, 0x47)      # Brand.Navy (the lesson screen's --navy)
# the lesson screen's banner (--band1, --band2, --band3, --bandKeys) and its black keys
BAND1, BAND2, BAND3 = (0x0E, 0x2A, 0x47), (0x0A, 0x1B, 0x31), (0x05, 0x0A, 0x14)
BAND_KEYS, BLACK_KEY = (0x13, 0x2C, 0x52), (0x07, 0x0F, 0x1E)
LABEL = (0xC9, 0xD6, 0xE8)

LARGE = (164, 314)             # Inno Setup's sizes at 100 percent
SMALL = (55, 55)
SCALES = (100, 125, 150, 200)


def fit(img, width):
    return img.resize((width, round(img.height * width / img.width)), Image.LANCZOS)


def icon_part(stacked):
    """The house and keys at the top of the stacked logo: the rows down to the first empty gap."""
    alpha = stacked.getchannel("A")
    w, h = stacked.size
    top = next(y for y in range(h) if alpha.crop((0, y, w, y + 1)).getbbox())
    y = top
    while y < h and alpha.crop((0, y, w, y + 1)).getbbox():
        y += 1
    part = stacked.crop((0, top, w, y))
    return part.crop(part.getbbox())


def mix(a, b, t):
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def band(w, h):
    """The banner's radial blue: band1 in the middle, band2 at 62 percent, band3 at the edge."""
    img = Image.new("RGB", (w, h))
    px = img.load()
    cx, cy = w / 2, h * 0.38
    rx, ry = w * 0.95, h * 0.9
    for y in range(h):
        for x in range(w):
            d = min(1.0, (((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2) ** 0.5)
            px[x, y] = mix(BAND1, BAND2, d / 0.62) if d < 0.62 else mix(BAND2, BAND3, (d - 0.62) / 0.38)
    return img


def keys(d, w, top, h, scale):
    """A strip of dark keys, as under the lesson screen's banner: the white keys in the band's
    key blue, a thin line between them and the black keys over the top 60 percent."""
    d.rectangle((0, top, w, top + h), fill=BAND_KEYS)
    kw = h * 1.53125 / 7
    x, i = 0.0, 0
    while x < w:
        d.rectangle((round(x), top, round(x) + max(1, round(scale / 100)), top + h), fill=BLACK_KEY)
        if i % 7 not in (2, 6):
            bx = x + kw * 0.72
            d.rounded_rectangle((round(bx), top, round(bx + kw * 0.57), top + round(h * 0.6)), radius=max(1, round(2 * scale / 100)), fill=BLACK_KEY)
        x += kw
        i += 1


def large(scale, logo):
    w, h = (round(n * scale / 100) for n in LARGE)
    img = band(w, h)
    kh = round(h * 0.14)
    mark = fit(logo, round(w * 0.78))
    img.paste(mark, ((w - mark.width) // 2, round((h - kh) * 0.42) - mark.height // 2), mark)
    d = ImageDraw.Draw(img)
    keys(d, w, h - kh, kh, scale)
    font = ImageFont.truetype(str(FONT), round(11 * scale / 100))
    text = "Vesta Core Labs"
    tw = d.textlength(text, font=font)
    d.text(((w - tw) / 2, h - kh - round(26 * scale / 100)), text, font=font, fill=LABEL)
    return img


def small(scale, icon):
    s = round(SMALL[0] * scale / 100)
    img = Image.new("RGB", (s, s), NAVY)
    mark = fit(icon, round(s * 0.72))
    if mark.height > s * 0.72:
        mark = mark.resize((round(mark.width * s * 0.72 / mark.height), round(s * 0.72)), Image.LANCZOS)
    img.paste(mark, ((s - mark.width) // 2, (s - mark.height) // 2), mark)
    return img


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    light = Image.open(IMAGES / "logo-dark-stacked.png").convert("RGBA")   # the logo for a dark background
    icon = icon_part(Image.open(IMAGES / "logo-dark-stacked.png").convert("RGBA"))
    for scale in SCALES:
        large(scale, light).save(OUT / f"wizard-large-{scale}.bmp")
        small(scale, icon).save(OUT / f"wizard-small-{scale}.bmp")
    print("written to", OUT)


if __name__ == "__main__":
    main()
