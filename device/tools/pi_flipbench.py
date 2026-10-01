#!/usr/bin/env python3
"""pi_flipbench.py - one run on the device itself (about 40 seconds) that measures what the PC cannot:
the cost of showing a frame (flip) on KMS, and the cost of each kind of pixel work on the Pi's own CPU.

Run it with the screen program stopped (it needs the screen):
    sudo systemctl stop armonico-screen        # or whatever stops the screen on this install
    python3 pi_flipbench.py > flipbench.json
    sudo systemctl start armonico-screen

It opens the screen the way device/screen.py does (KMSDRM, SDL_RENDER_VSYNC=1, full screen at the panel's size)
and prints one JSON object. Nothing is written anywhere else.
"""
import json
import os
import platform
import time

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")     # pygame's greeting went to stdout, into the JSON
os.environ.setdefault("SDL_VIDEODRIVER", "kmsdrm")
os.environ.setdefault("SDL_RENDER_VSYNC", "1")
import pygame  # noqa: E402

pygame.display.init()
size = pygame.display.get_desktop_sizes()[0]
scr = pygame.display.set_mode(size, pygame.FULLSCREEN)
W, H = scr.get_size()
out = {"machine": platform.machine(), "python": platform.python_version(), "pygame": pygame.version.ver,
       "sdl_linked": pygame.get_sdl_version(), "sdl_compiled": pygame.get_sdl_version(linked=False),
       "driver": pygame.display.get_driver(), "size": [W, H], "bits": scr.get_bitsize(),
       "masks": [hex(m) for m in scr.get_masks()], "env_blend_sdl2": os.environ.get("PYGAME_BLEND_ALPHA_SDL2")}
noise = pygame.image.frombuffer(os.urandom(W * H * 4), (W, H), "RGBX").convert()


def paced(fn, n=90, fps=30):
    """fn once a frame at fps, as the screen's loop does; the time fn itself took (ms): median, 95%, max."""
    ts = []
    nxt = time.perf_counter()
    for i in range(n):
        scr.blit(noise, (0, 0)) if i % 2 else scr.fill((i % 255, 40, 90))
        t = time.perf_counter()
        fn()
        ts.append((time.perf_counter() - t) * 1000)
        nxt += 1 / fps
        time.sleep(max(0.0, nxt - time.perf_counter()))
    ts.sort()
    return {"median": round(ts[len(ts) // 2], 2), "p95": round(ts[int(len(ts) * .95)], 2), "max": round(ts[-1], 2)}


out["flip"] = paced(pygame.display.flip)
out["update_full_list"] = paced(lambda: pygame.display.update([pygame.Rect(0, 0, W, H)]))
for rows in (240, 120, 48):
    out[f"update_{rows}_rows"] = paced(lambda r=rows: pygame.display.update([pygame.Rect(0, 0, W, r)]))
out["update_band_keys_200x800"] = paced(lambda: pygame.display.update([pygame.Rect(0, H - 260, W, 200)]))


def timed(fn, n=60):
    ts = []
    for _ in range(n):
        t = time.perf_counter()
        fn()
        ts.append((time.perf_counter() - t) * 1000)
    ts.sort()
    return round(ts[len(ts) // 2], 3)


# the pixel work of a frame, per kind (ms for the size given); each one is a blit the screen does every frame
full = pygame.Surface((W, H), 0, scr)
full.blit(noise, (0, 0))
pp = pygame.Surface((400, 400), pygame.SRCALPHA, 32)
pp.fill((200, 120, 60, 150))
pp_opaque = pygame.Surface((400, 400), pygame.SRCALPHA, 32)
pp_opaque.fill((200, 120, 60, 255))
sa = pygame.Surface((400, 400), 0, scr)
sa.fill((200, 120, 60))
sa.set_alpha(150)
ck = pygame.Surface((400, 400), 0, scr)
ck.fill((1, 2, 3))
pygame.draw.circle(ck, (200, 120, 60), (200, 200), 190)
ck.set_colorkey((1, 2, 3))
op = pygame.Surface((400, 400), 0, scr)
op.fill((200, 120, 60))
out["pixels_ms"] = {
    "copy_full_screen": timed(lambda: scr.blit(full, (0, 0))),
    "scroll_full_screen": timed(lambda: scr.scroll(1, 0)),
    "fill_400x400_at_13": timed(lambda: scr.fill((10, 20, 30), (13, 13, 400, 400))),
    "opaque_400x400": timed(lambda: scr.blit(op, (13, 13))),
    "perpixel_alpha_400x400_a150": timed(lambda: scr.blit(pp, (13, 13))),
    "perpixel_alpha_400x400_a255": timed(lambda: scr.blit(pp_opaque, (13, 13))),
    "surface_alpha_400x400": timed(lambda: scr.blit(sa, (13, 13))),
    "colorkey_400x400": timed(lambda: scr.blit(ck, (13, 13))),
    "tobytes_RGB_full": timed(lambda: pygame.image.tobytes(scr, "RGB"), 20),
    "tobytes_RGBX_full": timed(lambda: pygame.image.tobytes(scr, "RGBX"), 20),
}
# Python's own speed on this CPU: a loop of plain bytecodes, ns each (for the PC-to-Pi estimate)
t = time.perf_counter()
x = 0
for i in range(300000):
    x += i & 7
out["python_ns_per_loop_iteration"] = round((time.perf_counter() - t) / 300000 * 1e9, 1)
print(json.dumps(out, indent=1))
pygame.display.quit()
