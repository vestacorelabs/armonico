"""gpu.py - the screen shown through the GPU on the device's own screen (KMS), with only what changed sent to it.

The screen is drawn by the CPU into pygame's surface as always (the canvas, every view). Before, pygame's flip sent
the whole surface to the GPU on every frame (SDL's window surface on KMS is a texture of SDL's own renderer): 800 x 480
x 4 bytes, about 8 ms of a Pi 3's frame (load test of 18.11.2026). Here the same renderer shows a texture of ours:

- only the parts of the frame that changed are sent (dirty bands, found by comparing the frame with the last one in
  rows of BAND pixels; a still background, a kept picture, a room drawn over the whole screen are not sent again
  while they stay). A frame that changes nearly everywhere (the video, a scene's pictures) is sent whole and the
  comparing rests for a few frames (FULL_REST), so it costs nothing there;
- the brightness drawn as a darkening (a screen whose backlight cannot be set) and the fade in at the start are the
  texture's color mod: the GPU multiplies, the CPU blends nothing over the whole screen.

Everything goes through SDL's C calls (ctypes), which let go of Python's lock while they run, as pygame's flip does
(pygame._sdl2's calls keep it). Any error, a renderer that is not the GPU's, or ARMONICO_GPU=0:
the usual flip, for good, and one line in the log. The pixels on the screen are the surface's own, the same as the
flip shows them."""
import ctypes
import os

STREAMING = 1                 # SDL_TEXTUREACCESS_STREAMING
RENDERER_SOFTWARE = 0x1       # SDL_RENDERER_SOFTWARE: no GPU behind it, nothing to gain


class _Rect(ctypes.Structure):
    _fields_ = [("x", ctypes.c_int), ("y", ctypes.c_int), ("w", ctypes.c_int), ("h", ctypes.c_int)]


class _Format(ctypes.Structure):
    _fields_ = [("format", ctypes.c_uint32)]


class _Surface(ctypes.Structure):
    _fields_ = [("flags", ctypes.c_uint32), ("format", ctypes.POINTER(_Format)), ("w", ctypes.c_int),
                ("h", ctypes.c_int), ("pitch", ctypes.c_int), ("pixels", ctypes.c_void_p)]


class _Info(ctypes.Structure):
    _fields_ = [("name", ctypes.c_char_p), ("flags", ctypes.c_uint32), ("num_texture_formats", ctypes.c_uint32),
                ("texture_formats", ctypes.c_uint32 * 16), ("max_texture_width", ctypes.c_int),
                ("max_texture_height", ctypes.c_int)]


def sdl_path():
    """The SDL library pygame loaded (the system's, or the one in pygame's own wheel), from this process' map."""
    with open("/proc/self/maps") as f:
        for line in f:
            path = line.split()[-1]
            name = path.rsplit("/", 1)[-1]
            if name.startswith(("libSDL2-", "libSDL2.")) and ".so" in name:
                return path
    raise RuntimeError("SDL is not loaded")


def wanted(pg):
    """The GPU's way is tried on the device's own screen (KMS) unless ARMONICO_GPU=0: a desktop's window is not
    ours to change."""
    if os.environ.get("ARMONICO_GPU", "1") == "0":
        return False
    try:
        return pg.display.get_driver() == "KMSDRM"
    except Exception:
        return False


# SDL's names of the pixel formats, by bits and masks (SDL_DEFINE_PIXELFORMAT in SDL_pixels.h)
_FORMATS = {
    (32, (0xFF0000, 0xFF00, 0xFF, 0)): 0x16161804,            # SDL_PIXELFORMAT_RGB888 (XRGB8888)
    (32, (0xFF0000, 0xFF00, 0xFF, 0xFF000000)): 0x16362004,   # SDL_PIXELFORMAT_ARGB8888
    (32, (0xFF, 0xFF00, 0xFF0000, 0)): 0x16561804,            # SDL_PIXELFORMAT_BGR888 (XBGR8888)
    (32, (0xFF, 0xFF00, 0xFF0000, 0xFF000000)): 0x16762004,   # SDL_PIXELFORMAT_ABGR8888
    (16, (0xF800, 0x7E0, 0x1F, 0)): 0x15151002,               # SDL_PIXELFORMAT_RGB565
}


def surface_format(surf):
    """SDL's pixel format of a pygame surface, from its bits and masks; None for one not in the list."""
    try:
        return _FORMATS.get((surf.get_bitsize(), tuple(int(m) & 0xFFFFFFFF for m in surf.get_masks())))
    except Exception:
        return None


class GpuScreen:
    BAND = 16                 # rows compared and sent together
    MERGE_GAP = 2             # bands this close (in bands) are sent as one piece
    FULL_SHARE = 0.7          # a frame that changed over this much of the screen is sent whole ...
    FULL_REST = 12            # ... and the next frames are sent whole too, without comparing

    def __init__(self, pg, surf, log=print):
        self.pg, self.log = pg, log
        import numpy as np
        self.np = np
        from pygame._sdl2.video import Window
        sdl = ctypes.CDLL(sdl_path())       # the same library pygame loaded: the same window and renderer
        vp, i32, u32 = ctypes.c_void_p, ctypes.c_int, ctypes.c_uint32
        for name, res, args in (
                ("SDL_GetWindowFromID", vp, [u32]), ("SDL_GetRenderer", vp, [vp]),
                ("SDL_GetWindowSurface", ctypes.POINTER(_Surface), [vp]),
                ("SDL_GetRendererInfo", i32, [vp, ctypes.POINTER(_Info)]),
                ("SDL_CreateTexture", vp, [vp, u32, i32, i32, i32]),
                ("SDL_UpdateTexture", i32, [vp, ctypes.POINTER(_Rect), vp, i32]),
                ("SDL_SetTextureColorMod", i32, [vp, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_uint8]),
                ("SDL_RenderCopy", i32, [vp, vp, vp, vp]), ("SDL_RenderPresent", None, [vp]),
                ("SDL_DestroyTexture", None, [vp]), ("SDL_GetError", ctypes.c_char_p, [])):
            fn = getattr(sdl, name)
            fn.restype, fn.argtypes = res, args
        self.sdl = sdl
        self.Window = Window
        self.win = self.ren = None
        self.tex, self.size, self.fmt = None, None, None
        self._follow()
        self.prev = None
        self.rest = 0
        self.mod = None
        self.sent = self.total = 0            # pixels sent and pixels shown, for the minute's line (share)
        import atexit
        atexit.register(self.close)          # the texture goes before pygame closes the display

    def _follow(self):
        """The screen's window and its renderer, asked again on every frame: a change of screens opens the display
        again (set_mode), and SDL may then make a new window or renderer. A texture of the old one is never touched
        again (it went with it): a new one is made."""
        sdl = self.sdl
        win = sdl.SDL_GetWindowFromID(int(self.Window.from_display_module().id))
        if not win:
            raise RuntimeError("no window")
        ren = sdl.SDL_GetRenderer(win)
        if not ren:
            raise RuntimeError("the screen's window has no renderer")
        if (win, ren) == (self.win, self.ren):
            return
        info = _Info()
        if sdl.SDL_GetRendererInfo(ren, ctypes.byref(info)) != 0:
            raise RuntimeError("no renderer info")
        if info.flags & RENDERER_SOFTWARE:
            raise RuntimeError(f"the renderer is the CPU's ({info.name.decode(errors='replace')})")
        self.win, self.ren, self.name = win, ren, info.name.decode(errors="replace")
        self.tex = None                      # of the renderer before, if any: not destroyed through it
        self.size = None

    # ---- the texture
    def _format(self, surf):
        """The pixel format of the screen's surface, as SDL names it (the texture takes the same: nothing converted)."""
        s = self.sdl.SDL_GetWindowSurface(self.win)
        if not s:
            # 18.12.2026, the load test's screen: "no window surface". On the device's KMS screen SDL keeps the
            # window's pixels through the renderer, and SDL_GetWindowSurface gives nothing; the GPU's way was then
            # never used. The screen's surface (pygame's) is the same pixels: its format is read from its masks
            fmt = surface_format(surf)
            if fmt is None:
                raise RuntimeError(f"no window surface, and the screen's surface format is unknown "
                                   f"({surf.get_bitsize()} bits, masks {surf.get_masks()})")
            return fmt
        if (s.contents.w, s.contents.h) != surf.get_size():
            raise RuntimeError("the window surface is not the screen's surface")
        return int(s.contents.format.contents.format)

    def _open(self, surf):
        if self.tex:
            self.sdl.SDL_DestroyTexture(self.tex)
            self.tex = None
        w, h = surf.get_size()
        self.fmt = self._format(surf)
        self.tex = self.sdl.SDL_CreateTexture(self.ren, self.fmt, STREAMING, w, h)
        if not self.tex:
            raise RuntimeError(f"the texture did not open: {self.sdl.SDL_GetError().decode(errors='replace')}")
        self.size, self.prev, self.rest, self.mod = (w, h), None, 0, None
        self.log(f"Screen: shown through the GPU ({self.name}, {w}x{h}), only what changed is sent")

    # ---- what changed
    def _pixels(self, surf):
        """The surface's pixels as an array of whole rows (h, pitch / 4) of 32 bits, read in place, without locking the
        surface (a locked display surface refuses blits)."""
        w, h = surf.get_size()
        key = (surf._pixels_address, surf.get_pitch(), w, h)
        if getattr(self, "_view_key", None) != key:
            np, (addr, pitch, w, h) = self.np, key
            buf = (ctypes.c_uint8 * (pitch * h)).from_address(addr)
            self._view = np.frombuffer(buf, dtype=np.uint32).reshape(h, pitch // 4)
            self._view_key = key
            self.prev = None
        return self._view

    _memcmp = None

    def _cmp(self):
        if GpuScreen._memcmp is None:
            libc = ctypes.CDLL("libc.so.6")
            libc.memcmp.restype, libc.memcmp.argtypes = ctypes.c_int, [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t]
            GpuScreen._memcmp = libc.memcmp
        return GpuScreen._memcmp

    def dirty(self, surf):
        """The pieces of the frame to send: [(x, y, w, h)], or None for the whole frame. Each band of BAND rows is
        compared with the last frame's by memcmp (C, without Python's lock, and it stops at the first difference),
        and only a band that changed is looked at column by column, for the part of it to send."""
        np = self.np
        w, h = self.size
        if surf.get_bytesize() != 4 or w % 2:
            return None
        cur = self._pixels(surf)
        if self.prev is None or self.rest > 0:
            self.rest = max(0, self.rest - 1)
            if self.rest == 0:
                self.prev = cur.copy()               # compared again from the next frame
            return None
        B = self.BAND
        hb = -(-h // B)
        pitch = surf.get_pitch()
        memcmp, a0, b0 = self._cmp(), surf._pixels_address, self.prev.ctypes.data
        rows = [i for i in range(hb) if memcmp(a0 + i * B * pitch, b0 + i * B * pitch, min(B, h - i * B) * pitch)]
        if not rows:
            return []
        if len(rows) > hb * self.FULL_SHARE:
            self.rest, self.prev = self.FULL_REST, None
            return None
        pieces = []
        start = prev_r = None
        x0 = x1 = None
        for r in rows + [None]:
            if r is not None:
                y0 = r * B
                d = np.not_equal(cur[y0:y0 + B, :w].view(np.uint64), self.prev[y0:y0 + B, :w].view(np.uint64)).any(axis=0)
                cols = np.flatnonzero(d)
                c0, c1 = int(cols[0]), int(cols[-1])
                if start is not None and r - prev_r <= self.MERGE_GAP:
                    x0, x1, prev_r = min(x0, c0), max(x1, c1), r
                    continue
            if start is not None:
                y0, y1 = start * B, min(h, (prev_r + 1) * B)
                pieces.append((x0 * 2, y0, (x1 - x0 + 1) * 2, y1 - y0))
            if r is None:
                break
            start = prev_r = r
            x0, x1 = c0, c1
        for x, y, pw, ph in pieces:
            self.prev[y:y + ph, x:x + pw] = cur[y:y + ph, x:x + pw]
        return pieces

    # ---- the frame
    def present(self, surf, mult=1.0):
        """The frame on the screen, darkened by mult (1: as drawn). Raises on any failure: the caller goes back to the
        usual flip."""
        sdl = self.sdl
        self._follow()
        if self.tex is None or self.size != surf.get_size():
            self._open(surf)
        pieces = self.dirty(surf)
        addr, pitch = surf._pixels_address, surf.get_pitch()
        w, h = self.size
        if pieces is None:
            if sdl.SDL_UpdateTexture(self.tex, None, ctypes.c_void_p(addr), pitch) != 0:
                raise RuntimeError(f"the frame did not reach the GPU: {sdl.SDL_GetError().decode(errors='replace')}")
            self.sent += w * h
        else:
            bpp = 4
            for x, y, pw, ph in pieces:
                r = _Rect(x, y, pw, ph)
                if sdl.SDL_UpdateTexture(self.tex, ctypes.byref(r), ctypes.c_void_p(addr + y * pitch + x * bpp), pitch) != 0:
                    raise RuntimeError(f"a part of the frame did not reach the GPU: {sdl.SDL_GetError().decode(errors='replace')}")
                self.sent += pw * ph
        self.total += w * h
        k = max(0, min(255, int(round(255 * mult))))
        if k != self.mod:
            if sdl.SDL_SetTextureColorMod(self.tex, k, k, k) != 0:
                raise RuntimeError("the color mod was refused")
            self.mod = k
        if sdl.SDL_RenderCopy(self.ren, self.tex, None, None) != 0:
            raise RuntimeError(f"the copy failed: {sdl.SDL_GetError().decode(errors='replace')}")
        sdl.SDL_RenderPresent(self.ren)

    def share(self):
        """The share of the frames' pixels sent since the last look, in percent (None when nothing was shown)."""
        if not self.total:
            return None
        out = 100 * self.sent / self.total
        self.sent = self.total = 0
        return out

    def forget(self):
        """The next frame is sent whole (the screen showed something else in between: the video's window, the flip)."""
        self.prev, self.rest = None, 0

    def close(self):
        if self.tex:
            try:
                self.sdl.SDL_DestroyTexture(self.tex)
            except Exception:
                pass
        self.tex = None
        self.prev = None
