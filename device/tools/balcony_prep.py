"""balcony_prep.py - the girl on her balcony for the anime theme's rest screen, made once on a computer, not on the Pi.

    python3 device/tools/balcony_prep.py <balcony kit folder> [device/ui/data/anime]

The kit is the folder of the balcony work (backgrounds/, girl/, gemini_results/). What it makes, in the data folder:

  * bg_XX_wide.jpg: the rooftops widened to the left with her balcony (Gemini, the original part pasted back by
    wide_paste.py). Only the hours that have one; the others keep the house on the plain rooftops.
  * balcony/<clip>_<frame>.png: her, cut out of the Flow clips (play, wave, pout), each frame a transparent layer at
    the wide picture's own scale, placed by balcony.json. Only the frames the hold lists use are kept.
  * balcony.json: where each layer sits on the wide picture, and the hold lists, in frames of 1/24 s.

How she is cut: the clips were made from one picture (keys_1), whose layer (girl/girl_layer_keys_1.png) is her
outline without the railing's bars in front of her. A frame is that outline plus whatever moved since the clip's
first frame (her head turning, the arm waving, the mark), so the bars stay the background's and nothing of the
clip's own background comes in where nothing moved.

The hold lists are anime's timing, not the clip's: play and wave on twos (every second frame held for two), the pout
as the research decided (HANDOFF.md): a quick turn on twos, the "boom" held, the mark pulsing on threes, held, and a
quick way back.
"""
import json
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

WIDE = (1679, 720)
ORIG_AT = 399                     # where the original 1280 columns sit in the wide picture
KEYS1_AT, KEYS1_SIZE = (330, 250), (190, 430)     # girl_layer_keys_1.png on the wide picture (HANDOFF.md)
CLIPS = {"play": "13_play_clip_flow.mp4", "wave": "14_wave_clip_flow.mp4", "pout": "17_pout_clip_flow.mp4",
         "look": "19_look_clip_flow.mp4",       # look: she stops playing and looks out at the city and the sky
         "oops": "25_oops_clip_flow.mp4",        # oops: a wrong note, a startled jump, a shy smile, and plays again
         "door": "27_door_clip_flow.mp4",        # door: she gets up with the keyboard and walks to the open door
         "listen": "28_listen_clip_flow.mp4",    # listen: eyes closed, a smile, swaying to the keys you play
         "lean": "31_lean_clip_flow.mp4",        # lean: arms folded on her keyboard, she looks out at the city, plays again
         "dream": "34_dream_clip_gemini.mp4"}    # dream: she plays on with her eyes closed and a smile (Gemini, 10 s)


def twos(n):
    return [[i, 2] for i in range(0, n, 2)]


POUT = ([[f, 2] for f in (0, 30, 54, 66, 72)] + [[84, 4], [154, 6]] + [[f, 3] for f in (161, 154, 161, 154)]
        + [[154, 12]] + [[f, 2] for f in (161, 154, 84, 72, 54, 30, 0)])
# oops on twos without frames 54-81: Flow drew her tongue out of a wide open mouth there (20.11.2026), so a hard cut
# from the startled face to the closed-eyes smile
OOPS = [[i, 2] for i in range(0, 54, 2)] + [[i, 2] for i in range(82, 192, 2)]
HOLDS = {"play": twos(192), "wave": twos(192), "pout": POUT, "look": twos(192), "lean": twos(192), "dream": twos(240),
         "oops": OOPS,
         # door on twos up to frame 116, the door open and she in front of it. After it Flow closed the door and
         # walked her through the glass (20.11.2026): a hard cut there to the clip's last frame, the balcony empty
         # with her stool (the wide picture has no stool)
         "door": [[i, 2] for i in range(0, 118, 2)] + [[191, 14]],
         # listen, not the whole 8 s clip: the part around her closed-eyes smile, at the clip's own pace (squeezing
         # its way in and out into a quarter second was too fast, 20.11.2026): eyes open 56-78, the closed-eyes
         # sway 80-112, eyes open again 114-130 (balcony.py adds a slower sway while keys keep coming)
         "listen": [[f, 2] for f in range(56, 131, 2)]}
# the drawings a reaction ends on, each with the drawing of the playing nearest to it
EXITS = (("wave", 190), ("pout", 0), ("look", 190), ("oops", 190), ("listen", 130), ("lean", 190), ("dream", 238))


def read_clip(path):
    cap = cv2.VideoCapture(str(path))
    frames = []
    while True:
        ok, f = cap.read()
        if not ok:
            break
        frames.append(f)
    return frames


def clip_to_wide(frame, bg):
    """The affine move from a clip's frame (1280x720) onto the wide picture (ORB on both)."""
    orb = cv2.ORB_create(5000)
    k1, d1 = orb.detectAndCompute(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), None)
    k2, d2 = orb.detectAndCompute(cv2.cvtColor(bg, cv2.COLOR_BGR2GRAY), None)
    m = sorted(cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True).match(d1, d2), key=lambda v: v.distance)[:1000]
    M, _ = cv2.estimateAffinePartial2D(np.float32([k1[v.queryIdx].pt for v in m]),
                                       np.float32([k2[v.trainIdx].pt for v in m]), ransacReprojThreshold=2)
    return M


def base_mask(kit, S):
    """Her outline in keys_1, on the wide picture at S times its size (float 0..1)."""
    lay = cv2.imread(str(kit / "girl" / "girl_layer_keys_1.png"), cv2.IMREAD_UNCHANGED)
    (x, y), (w, h) = KEYS1_AT, KEYS1_SIZE
    a = np.zeros((WIDE[1] * S, WIDE[0] * S), np.float32)
    al = cv2.resize(lay[:, :, 3], (w * S, h * S), interpolation=cv2.INTER_CUBIC).astype(np.float32) / 255
    al[-3 * S:] = 0                # the line at the layer's bottom edge, under her slippers
    a[y * S:(y + h) * S, x * S:(x + w) * S] = al
    return a


def cut_clip(name, frames, M, base, S, out):
    """Her layers for one clip: [(frame number, file, (x, y, w, h) on the wide picture)]."""
    M2 = M * S
    size = (WIDE[0] * S, WIDE[1] * S)
    first = cv2.warpAffine(frames[0], M2, size, flags=cv2.INTER_AREA).astype(np.int16)
    inside = cv2.warpAffine(np.full(frames[0].shape[:2], 255, np.uint8), M2, size) > 250
    want = sorted({f for f, _ in HOLDS[name]})
    res = []
    for f in want:
        img = cv2.warpAffine(frames[f], M2, size, flags=cv2.INTER_AREA)
        moved = (np.abs(img.astype(np.int16) - first).sum(2) > 90) & inside
        moved = cv2.morphologyEx(moved.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        moved = cv2.morphologyEx(moved, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
        n, lab, st, _ = cv2.connectedComponentsWithStats(moved)
        keep = np.zeros_like(moved)
        for i in range(1, n):
            if st[i, cv2.CC_STAT_AREA] > 60 * S * S:
                keep[lab == i] = 1
        filled = keep.copy()                       # holes inside what moved (the inside of a raised arm) belong to it
        cnts, _ = cv2.findContours(keep, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        cv2.drawContours(filled, cnts, -1, 1, -1)
        mv = cv2.GaussianBlur(filled.astype(np.float32), (0, 0), 0.8 * S)
        a = np.maximum(base, np.clip(mv * 1.4, 0, 1)) * inside
        ys, xs = np.nonzero(a > 0.02)
        x0, y0 = (xs.min() // S) - 1, (ys.min() // S) - 1
        x1, y1 = (xs.max() // S) + 2, (ys.max() // S) + 2
        rgba = np.dstack([img[..., ::-1], (a * 255).astype(np.uint8)])[y0 * S:y1 * S, x0 * S:x1 * S]
        pic = Image.fromarray(rgba, "RGBA").resize((x1 - x0, y1 - y0), Image.LANCZOS)
        file = f"{name}_{f:03d}"
        save_split(pic, out / file)
        res.append((f, file, (int(x0), int(y0), int(x1 - x0), int(y1 - y0))))
    return res


def save_split(pic, stem):
    """A layer as two small files: its colors as a JPEG (<stem>.jpg) and its outline as a PNG of 16 levels
    (<stem>_a.png). A clip's frame is noisy, and one PNG with both was about 100 KB; the two are about 26 KB. Under
    the outline the JPEG keeps the clip's own pixels, so her edge has no fringe of another color."""
    a = np.asarray(pic.getchannel("A")).astype(np.float32)
    q = (np.round(a / 255 * 15) * 17).astype(np.uint8)
    pic.convert("RGB").save(f"{stem}.jpg", quality=82)
    Image.fromarray(q, "L").save(f"{stem}_a.png", optimize=True)


# her door's four glass panes on the night picture (bg_08_wide), its floor in front, and the rail line over its
# bottom (20.11.2026): the room's light for the evening, drawn into the panes only, the curtains kept
DOOR_PANES = [[(96, 242), (176, 248), (176, 416), (96, 418)], [(196, 252), (264, 257), (264, 405), (196, 415)],
              [(95, 436), (177, 432), (177, 586), (95, 590)], [(196, 423), (265, 419), (265, 572), (196, 580)]]
DOOR_FLOOR = [(95, 592), (265, 575), (420, 700), (150, 720)]
WARM = (255, 196, 120)


def night_light(kit, data):
    """The lit door: a layer over bg_08_wide (night_light.png), returns its box on the wide picture. The panes get
    a warm light with the curtains' own shading in it; the plant's leaves stay in front, and so does the rail; a
    soft glow on the floor before the door. A rectangle drawn in code did not sit on the door (20.11.2026)."""
    bg = Image.open(kit / "backgrounds" / "bg_08_wide.png").convert("RGB")
    W, H = bg.size
    a = np.asarray(bg).astype(np.float32)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    leaf = (g > r + 12) & (g > b - 5)
    m = Image.new("L", (W, H), 0)
    for pane in DOOR_PANES:
        ImageDraw.Draw(m).polygon(pane, fill=255)
    yy, xx = np.mgrid[0:H, 0:W]
    mask = np.asarray(m).astype(np.float32) / 255 * (yy < 585 - (xx - 195) * 0.286 - 3) * ~leaf
    mask = np.asarray(Image.fromarray((mask * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(0.8))) / 255.0
    lum = (0.3 * r + 0.59 * g + 0.11 * b) / 255
    warm = np.array(WARM, np.float32)
    lit = np.clip(a * 0.35 + warm * (0.30 + 1.9 * lum)[..., None], 0, 255)
    f = Image.new("L", (W, H), 0)
    ImageDraw.Draw(f).polygon(DOOR_FLOOR, fill=255)
    f = np.asarray(f.filter(ImageFilter.GaussianBlur(18))).astype(np.float32) / 255 * 0.22 * ~leaf
    # the floor's glow is the warm color itself, blended in: the light is on in the evening's pictures too, and the
    # night picture's own floor pasted over them did not match
    rgb = lit * mask[..., None] + warm * (1 - mask[..., None])
    alpha = np.maximum(mask, f * 0.55)
    ys, xs = np.nonzero(alpha > 0.003)
    x0, y0, x1, y1 = int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1
    lay = np.dstack([rgb, alpha * 255]).astype(np.uint8)[y0:y1, x0:x1]
    Image.fromarray(lay, "RGBA").save(data / "night_light.png", optimize=True)
    return [x0, y0, x1 - x0, y1 - y0]


def main(kit, data):
    kit, data = Path(kit), Path(data)
    out = data / "balcony"
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*"):
        old.unlink()
    bg = cv2.imread(str(kit / "backgrounds" / "bg_03_wide.png"))
    for p in sorted((kit / "backgrounds").glob("bg_*_wide.png")):
        Image.open(p).convert("RGB").save(data / (p.stem + ".jpg"), quality=90)
    S = 2
    base = base_mask(kit, S)
    info = {"wide": list(WIDE), "orig_at": ORIG_AT, "clips": {}, "holds": HOLDS, "back": {}}
    small = {}
    for name, file in CLIPS.items():
        frames = read_clip(kit / "gemini_results" / file)
        M = clip_to_wide(frames[0], bg)
        info["clips"][name] = {f: [file_, list(box)] for f, file_, box in cut_clip(name, frames, M, base, S, out)}
        small[name] = [cv2.resize(f[0:400, 400:800], (100, 100), interpolation=cv2.INTER_AREA).astype(np.float32)
                       for f in frames]
        print(name, "frames", len(info["clips"][name]))
    # where the playing goes on after a reaction: the place in its hold list nearest to the reaction's last drawing
    play = [f for f, _ in HOLDS["play"]]

    def near(img):
        return min(range(len(play)), key=lambda i: float(np.abs(small["play"][play[i]] - img).mean()))
    for name in ("wave", "pout"):
        info["back"][name] = near(small[name][HOLDS[name][-1][0]])
    info["exits"] = {f"{c}:{f}": near(small[c][f]) for c, f in EXITS}
    if (kit / "backgrounds" / "bg_08_wide.png").exists():
        info["night_light"] = night_light(kit, data)
    (data / "balcony.json").write_text(json.dumps(info, separators=(",", ":")), encoding="utf-8")
    total = sum(p.stat().st_size for p in out.glob("*"))
    print("saved", len(list(out.glob("*"))), "files,", round(total / 1e6, 1), "MB")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else Path(__file__).resolve().parents[1] / "ui" / "data" / "anime")
