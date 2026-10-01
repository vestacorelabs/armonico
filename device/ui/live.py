"""live.py - the Armonico Pi's screen, live in a phone's browser on the same network.

Off unless turned on (Settings › Network and links › Live view on a phone). While on, the screen serves a page on
port 8096: the phone opens armonico-pi.local:8096, types the 4-digit code shown on the card once, and sees the
screen as it is drawn. It only shows the screen: a touch on the phone does nothing on the device.

Nothing is spent while no one looks: a frame is taken only while a phone asked for one in the last 2 seconds,
at most FPS a second, and only as raw bytes (pg.image.tobytes, as the recording does); the JPEG is made in the
server's thread, once for each new frame, so drawing never waits for it. A video on the rest screen is drawn by the
GPU, not by the screen program, so the phone keeps the last frame drawn until the video ends.

The code is the same kind as the token page's (phone.py): an address that sends 5 different wrong codes is refused
(the same wrong code again, as a player retrying with an old code, counts once), every 25 wrong codes in all draw a
new code, and a phone that typed it gets a key of its own in a cookie, good until the
view is turned off or the screen program starts again. The code itself is drawn when the screen program starts and
stays when the view is turned off and on (22.12.2026: OBS keeps it in its address); only a restart, or 25 wrong codes,
draws a new one.

A player such as VLC opens /stream.mjpg (Media › Open Network Stream): the same frames as one MJPEG stream
(multipart/x-mixed-replace). VLC keeps no cookie, so the stream asks for the code by HTTP Basic: VLC shows a box,
any user name, and the code as the password. Wrong codes there count with the page's. A frame the same as the one
before it is not made into a JPEG again and not sent, so a still screen costs only the copy; the last picture is
sent again every KEEP seconds so the player does not drop the stream. At most MAX_STREAMS at once. One thread
(encoder) makes each new frame a JPEG while the one before is still being sent, and a player sends a picture the
moment it is made, without a fixed sleep between frames. OBS opens the same address in a Media Source (Local File off,
the address with the code in it: http://armonico:CODE@<ip>:8096/stream.mjpg, Input Format mpjpeg); it reads the
stream through FFmpeg and is served as VLC is.
"""
import base64
import binascii
import html
import io
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

# import lowpower              # device/lowpower.py (the Pi 3 rate above, off)

PORT = 8096
FPS = 30                      # frames a second at most, while someone looks: as the screen itself (21.12.2026, "15 is
                              # very slow, raise it to 30"). A frame the network cannot take in time is not sent (SEND_BUF)
# FPS = 3 if lowpower.is_low() else 15    # a Pi 3: each JPEG is slower to make (off: the device is for a Pi 4 or newer)
LOOKING = 2.0                 # seconds after the last frame asked for: no one looks
MAX_BODY = 1024
MAX_WRONG = 5
NEW_CODE_AFTER = 25
MAX_KEYS = 20                 # phones let in at once; the oldest goes first
MAX_STREAMS = 3               # players on /stream.mjpg at once
SEND_BUF = 64 * 1024          # bytes the stream's socket keeps waiting: about one or two frames (22.12.2026: was 160 KB,
                              # and on Wi-Fi up to 5 frames of the smaller pictures waited in it, the delay that built up)
JPEG_QUALITY = 97             # 22.12.2026 ("high quality, sharp", for a Pi 4 or 5 only, "not the Pi 3"): fixed, with the
                              # colors whole (Y444): 61 KB for the settings screen, 50 for the songs (85 at half-size
                              # colors: 27 and 22). How long each takes is measured (GstJpeg.took) and in the load test.
                              # GStreamer's jpegenc (22.12.2026): 36 KB for the anime rest screen by day (pygame's fixed
                              # 85: 60 KB), 26 at night (44); pygame's JPEG stays when GStreamer cannot make one
FLUSH_AFTER = 0.15            # seconds: the last picture of a change goes once more, so a browser shows it (see below).
                              # Longer than the gaps of a playing video (up to about 0.09 s on the device): 0.06 sent a
                              # quarter of a video's pictures twice (22.12.2026, measured), and VLC played it badly
IN_FLIGHT = 24 * 1024         # bytes sent and not yet received by the player: past this, no new picture goes (22.12.2026)
KEEP = 2.0                    # seconds: a still screen's last picture is sent again, so the player stays connected
BOUNDARY = "armonicoframe"

ASK = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Armonico Pi</title><style>body{{font:17px system-ui,sans-serif;margin:24px;background:#0d1424;color:#e9edf5}}
input,button{{font:inherit;width:100%;box-sizing:border-box;margin:8px 0;padding:10px;border-radius:10px;border:1px solid #2c3549;background:#161f33;color:#e9edf5}}
button{{background:#e8b64f;color:#0d1424;border:0;font-weight:700}}</style></head><body>
<h2>Armonico Pi</h2><p>{msg}</p><form method="post"><input name="code" inputmode="numeric" maxlength="4" placeholder="code / קוד" autocomplete="off" autofocus>
<button>Open / פתיחה</button></form></body></html>"""

VIEW = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Armonico Pi</title><style>html,body{margin:0;height:100%;background:#000}
body{display:flex;align-items:center;justify-content:center}
img{max-width:100vw;max-height:100vh;width:auto;height:auto;display:block;image-rendering:auto}
#off{position:fixed;left:0;right:0;bottom:12px;text-align:center;font:14px system-ui,sans-serif;color:#9aa3bd;display:none}</style></head>
<body><img id="s" alt="Armonico Pi"><div id="off">Not connected · אין חיבור</div><script>
const s=document.getElementById('s'),off=document.getElementById('off');let n=0,busy=false;
function next(){if(busy||document.hidden)return;busy=true;const i=new Image();
i.onload=()=>{s.src=i.src;off.style.display='none';busy=false;setTimeout(next,@MS@)};
i.onerror=()=>{off.style.display='block';busy=false;setTimeout(next,1500)};
i.src='/frame.jpg?'+(n++)}
document.addEventListener('visibilitychange',next);next();
</script></body></html>""".replace("@MS@", str(1000 // FPS))


def in_flight(sock):
    """Bytes of this socket the player has not received yet: waiting in it, and on the way (Linux SIOCOUTQ, the same
    number as TIOCOUTQ). None where it cannot be asked (then frames go as before)."""
    try:
        import fcntl
        import struct
        import termios
        return struct.unpack("i", fcntl.ioctl(sock.fileno(), termios.TIOCOUTQ, b"\0\0\0\0"))[0]
    except (OSError, ImportError, AttributeError, ValueError):
        return None


class GstJpeg:
    """A JPEG of a chosen quality from GStreamer (installed on the device for the video): appsrc ! videoconvert !
    jpegenc ! appsink, one frame in and one picture out. pygame can only save at 85, about 60-80 KB for this screen,
    too much for 30 a second on Wi-Fi (22.12.2026, "transitions still slow"). Anything wrong here (no GStreamer, a
    picture that does not come in half a second, not a JPEG) raises, and the caller goes back to pygame for good."""

    def __init__(self, quality=JPEG_QUALITY):
        import gi
        gi.require_version("Gst", "1.0")
        from gi.repository import Gst
        Gst.init(None)
        self.Gst, self.quality = Gst, int(quality)
        self.pipe = self.size = None
        self.avg = None               # seconds a picture takes, averaged over about 20 (sent with each part)

    def build(self, size):
        Gst = self.Gst
        self.close()
        w, h = size
        self.pipe = Gst.parse_launch(
            f"appsrc name=src format=time caps=video/x-raw,format=RGBx,width={w},height={h},framerate=0/1 "
            # Y444: the colors at full resolution (22.12.2026, sharper: I420's half-size colors blurred every colored
            # edge and the small letters). RGBx straight into jpegenc came out far larger (102 KB at quality 65)
            f"! videoconvert ! video/x-raw,format=Y444 ! jpegenc quality={self.quality} ! appsink name=sink sync=false")
        self.src, self.sink = self.pipe.get_by_name("src"), self.pipe.get_by_name("sink")
        if self.pipe.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
            raise RuntimeError("the JPEG pipeline did not start")
        self.size = size

    def encode(self, data, size):
        Gst = self.Gst
        if size != self.size or self.pipe is None:
            self.build(size)
        t0 = time.monotonic()
        if self.src.emit("push-buffer", Gst.Buffer.new_wrapped(bytes(data))) != Gst.FlowReturn.OK:
            raise RuntimeError("the JPEG pipeline took no frame")
        sample = self.sink.emit("try-pull-sample", Gst.SECOND // 2)
        if sample is None:
            raise TimeoutError("no JPEG in half a second")
        buf = sample.get_buffer()
        out = buf.extract_dup(0, buf.get_size())
        if out[:2] != b"\xff\xd8":
            raise ValueError("not a JPEG")
        took = time.monotonic() - t0
        self.avg = took if self.avg is None else self.avg * 0.95 + took * 0.05
        return out

    def close(self):
        if self.pipe is not None:
            try:
                self.pipe.set_state(self.Gst.State.NULL)
            except Exception:
                pass
        self.pipe = self.size = None


class LiveView:
    def __init__(self, pg, port=PORT):
        self.pg, self.port = pg, port
        self.code = self.new_code()
        self.test_code = None         # the load test's own code (armonico-soak.py, its "live" phase): from this Pi only
        self.keys = []                # the keys of the phones let in, oldest first
        self.wrong, self.wrong_all, self.tried = {}, 0, {}
        self.lock = threading.Lock()
        self.cond = threading.Condition(self.lock)   # a new frame taken, or a new picture made: wakes who waits on it
        self.gst = None               # GstJpeg once it made a picture; False when it cannot (pygame from then on)
        self.gst_lock = threading.Lock()  # one frame in the pipeline at a time (the encoder and /frame.jpg both make)
        self.srv = None
        self.asked_at = -99.0         # when a phone last asked for a frame
        self.next_at = 0.0
        self.raw = None               # (seq, bytes, size): the latest frame taken
        self.jpeg = (-1, b"")         # (seq, data): the latest frame made into a picture
        self.taken = {}               # seq -> (when taken, when made), monotonic: sent with each part, for the delay
        self.seq = 0
        self.streams = 0              # players on /stream.mjpg now

    @staticmethod
    def new_code():
        return f"{secrets.randbelow(10000):04d}"

    @property
    def on(self):
        return self.srv is not None

    def looking(self):
        return self.on and time.monotonic() - self.asked_at < LOOKING

    def feed(self, surface):
        """The frame just shown: kept as raw bytes, at most FPS a second, and only while a phone looks."""
        if not self.looking():
            return
        now = time.monotonic()
        if now < self.next_at:
            return
        # 22.12.2026 ("as many frames as the screen draws, 30, none dropped while it moves"): the next frame may come
        # a little early. With a full 1/FPS a frame drawn 32 ms after the one before (the drawing's own jitter) was
        # left out, and a video drawn at 30 reached the stream at 20 to 25. The rate stays at most about 40
        self.next_at = now + 0.75 / FPS
        # RGBX: the screen's own 4 bytes a pixel copied as they are. "RGB" packed them to 3 on the way, measured on the
        # device (flipbench, 18.11.2026) 3.7 ms a frame against 2.6, taken from the drawing while a phone looks
        data = self.pg.image.tobytes(surface, "RGBX")
        with self.lock:
            if self.raw is not None and self.raw[2] == surface.get_size() and self.raw[1] == data:
                return                    # the screen did not change: no new JPEG, nothing new to send
            self.seq += 1
            self.raw = (self.seq, data, surface.get_size())
            self.taken[self.seq] = (now, 0.0)
            if len(self.taken) > 8:
                self.taken.pop(min(self.taken))
            self.cond.notify_all()        # the encoder makes it a picture now, not at the next poll

    def picture(self):
        """The latest frame as a JPEG, made once for each new frame (b"" before the first)."""
        with self.lock:
            raw, (done_seq, done) = self.raw, self.jpeg
        if raw is None or raw[0] == done_seq:
            return done
        seq, data, size = raw
        out = self.gst_jpeg(data, size)
        if not out:
            surf = self.pg.image.frombytes(data, size, "RGBX")
            buf = io.BytesIO()
            try:
                self.pg.image.save(surf, buf, "frame.jpg")
            except Exception:                 # a pygame without JPEG: a PNG, larger but still a picture
                buf = io.BytesIO()
                self.pg.image.save(surf, buf, "frame.png")
            out = buf.getvalue()
        with self.lock:
            if seq > self.jpeg[0]:
                self.jpeg = (seq, out)
                if seq in self.taken:
                    self.taken[seq] = (self.taken[seq][0], time.monotonic())
                self.cond.notify_all()    # the players send it now
        return out

    def gst_jpeg(self, data, size):
        """The smaller JPEG of GStreamer, or b"" to make it with pygame. The first failure turns it off until restart."""
        with self.gst_lock:
            if self.gst is False:
                return b""
            try:
                if self.gst is None:
                    self.gst = GstJpeg()
                return self.gst.encode(data, size)
            except Exception as e:
                print(f"Live view: GStreamer JPEG off ({type(e).__name__}: {e}), pygame from now on", flush=True)
                if self.gst:
                    self.gst.close()
                self.gst = False
                return b""

    def encoder(self):
        """One thread makes each new frame a JPEG while the next one is being sent (22.12.2026, "VLC still slow").
        Before, every player made the picture itself, then sent it, then slept a whole 1/FPS: a frame cost the
        JPEG + the sending + 33 ms, about 12 to 15 a second. Now the making and the sending overlap, and nobody sleeps
        a fixed time: a frame goes out as soon as it is ready."""
        while self.srv is not None:
            with self.lock:
                while self.srv is not None and (self.raw is None or self.raw[0] == self.jpeg[0]):
                    self.cond.wait(0.5)
            if self.srv is None:
                with self.gst_lock:       # the view is off: the pipeline lets its memory go; made again when it is on
                    if self.gst:
                        self.gst.close()
                        self.gst = None
                return
            try:
                self.picture()
            except Exception as e:        # a frame that could not be made never ends the thread
                print(f"Live view picture failed: {type(e).__name__}: {e}", flush=True)
                time.sleep(0.2)

    def start(self):
        if self.srv is not None:
            return True
        owner = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def send(self, code, body, kind, extra=()):
                self.send_response(code)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                for k, v in extra:
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

            def ask(self, msg, code=200):
                self.send(code, ASK.format(msg=html.escape(msg)).encode(), "text/html; charset=utf-8")

            def key(self):
                for part in (self.headers.get("Cookie") or "").split(";"):
                    k, _, v = part.strip().partition("=")
                    if k == "armonico_live" and v:
                        with owner.lock:
                            return v in owner.keys
                return False

            def refused(self):
                with owner.lock:
                    return owner.wrong.get(self.client_address[0], 0) >= MAX_WRONG

            def wrong_code(self, tried=""):
                # 22.12.2026 ("OBS does not stream, I changed the code"): OBS tries again by itself every few seconds
                # with the old code in its address. Each try counted, so after 5 the computer was refused until the
                # view was turned off, even with the new code typed in; and every 25 drew a new code on its own.
                # The same wrong code from the same address now counts once: guessing needs different codes anyway
                with owner.lock:
                    who = self.client_address[0]
                    seen = owner.tried.setdefault(who, set())
                    if tried in seen:
                        return
                    if len(seen) < 64:
                        seen.add(tried)
                    owner.wrong[who] = owner.wrong.get(who, 0) + 1
                    owner.wrong_all += 1
                    if owner.wrong_all % NEW_CODE_AFTER == 0:
                        owner.code = owner.new_code()

            def basic_pw(self):
                """The password a player sent by HTTP Basic, as text (empty when it cannot be read)."""
                val = (self.headers.get("Authorization") or "").partition(" ")[2]
                try:
                    return base64.b64decode(val.strip(), validate=True).decode(errors="replace").partition(":")[2].strip()
                except (binascii.Error, ValueError):
                    return ""

            def basic(self):
                """The code as the password of HTTP Basic (a player keeps no cookie): True, False, or None when not sent."""
                kind, _, val = (self.headers.get("Authorization") or "").partition(" ")
                if kind.lower() != "basic" or not val:
                    return None
                try:
                    pw = base64.b64decode(val.strip(), validate=True).decode(errors="replace").partition(":")[2]
                except (binascii.Error, ValueError):
                    return False
                test = owner.test_code
                if test and self.client_address[0] == "127.0.0.1" and secrets.compare_digest(pw.strip().encode(), test.encode()):
                    return True                   # the load test's viewer, on the Pi itself (armonico-soak.py)
                return secrets.compare_digest(pw.strip().encode(), owner.code.encode())   # bytes: any text refused, never an error

            def stream(self):
                """/stream.mjpg: the frames as one MJPEG stream, until the player leaves or the view is turned off."""
                if self.refused():
                    self.close_connection = True
                    return self.send(403, b"", "text/plain")
                if not self.key():
                    ok = self.basic()
                    if ok is False:
                        self.wrong_code(self.basic_pw())
                    if not ok:
                        return self.send(401, b"", "text/plain",
                                         [("WWW-Authenticate", 'Basic realm="Armonico Pi: the code on the screen"')])
                with owner.lock:
                    if owner.streams >= MAX_STREAMS:
                        busy = True
                    else:
                        busy, owner.streams = False, owner.streams + 1
                if busy:
                    return self.send(503, b"", "text/plain", [("Retry-After", "5")])
                self.close_connection = True
                try:
                    # a small send buffer (21.12.2026, "the delay over the network is very slow"): the kernel let
                    # seconds of frames wait in it on a slow Wi-Fi, and the player showed the screen of seconds ago.
                    # Now about two frames wait at most; a frame that does not fit is not sent, the next one is
                    import socket
                    try:
                        self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, SEND_BUF)
                        self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    except OSError:
                        pass
                    self.send_response(200)
                    self.send_header("Content-Type", f"multipart/x-mixed-replace; boundary={BOUNDARY}")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    # Tried for VLC (22.12.2026, "stops and goes on, jumpy, late"): the last picture again FPS times a
                    # second while the screen stands, so VLC gets a steady rate.
                    # 22.12.2026, measured: the steady rate made VLC much worse (half a minute late, not 1 s), so it
                    # is off; every player gets a picture when the screen changed, and the last one every KEEP seconds
                    steady = False                # "vlc" in (self.headers.get("User-Agent") or "").lower()
                    gap = 1 / FPS if steady else KEEP
                    # 22.12.2026, found in Chrome and in VLC's source (the transitions came late, on the cable too):
                    # neither shows a picture of the stream until something comes after it. VLC ends a part at the
                    # next boundary, so the boundary now goes right after each picture, not before the next one.
                    # Chrome shows a part only when the next part begins (measured: a last picture with nothing after
                    # it was not shown at all, and when another part came, 35 ms later). So the last picture of a
                    # change goes once more FLUSH_AFTER later: the end of a transition shows at once, not with the
                    # picture sent again KEEP (2 s) later
                    # 22.12.2026: OBS's Media Source reads the stream with FFmpeg ("Lavf/..."), which takes each part by
                    # its Content-Length and shows it at once, as VLC does: no picture sent twice for it either
                    ua = (self.headers.get("User-Agent") or "").lower()
                    vlc = "vlc" in ua or "lavf" in ua or "obs" in ua
                    self.wfile.write(f"--{BOUNDARY}\r\n".encode())
                    self.wfile.flush()
                    sent, sent_at, again = -1, 0.0, False
                    last_len = 0
                    while owner.srv is not None:
                        owner.asked_at = time.monotonic()
                        with owner.lock:
                            # waits for the next picture the encoder makes (FPS a second at most, set by feed), never
                            # a fixed sleep; wakes every 0.5 s anyway, so the phone still counts as looking
                            left = (FLUSH_AFTER if again else gap) - (time.monotonic() - sent_at)
                            if owner.jpeg[0] == sent and left > 0:
                                owner.cond.wait(min(0.5, left))
                            seq, data = owner.jpeg
                        # 22.12.2026 ("Chrome too is late in the transitions"): on Wi-Fi the pictures of a transition
                        # waited on the way (the router, the radio), however small the socket's own buffer. A new
                        # picture now goes only when the one before has arrived, or nearly: the player is never more
                        # than about one picture behind, and a slow network gets fewer pictures, not later ones
                        if seq != sent:
                            waited = 0.0
                            while owner.srv is not None and waited < 1.0:
                                q = in_flight(self.connection)
                                # at least half of the picture before it arrived (22.12.2026: the sharper pictures are
                                # 40 to 60 KB, and 24 KB held back every other one on Wi-Fi)
                                if q is None or q <= max(IN_FLIGHT, last_len // 2):
                                    break
                                time.sleep(0.005)
                                waited += 0.005
                            with owner.lock:
                                seq, data = owner.jpeg        # the newest picture, made while the last one travelled
                        now = time.monotonic()
                        if data and (seq != sent or now - sent_at >= (FLUSH_AFTER if again else gap)):
                            kind = "image/jpeg" if data[:2] == b"\xff\xd8" else "image/png"
                            # when this frame was taken from the screen and made a JPEG, and when it goes: the device's
                            # own clock (time.monotonic), so device/tools/live_delay.py on the Pi measures the delay
                            tk, mk = owner.taken.get(seq, (0.0, 0.0))
                            g = owner.gst or None
                            qual = f"X-Quality: {g.quality}\r\nX-Encode: {(g.avg or 0) * 1000:.1f}\r\n" if g else ""
                            self.wfile.write(f"Content-Type: {kind}\r\n{qual}"
                                             f"X-Taken: {tk:.4f}\r\nX-Made: {mk:.4f}\r\nX-Sent: {time.monotonic():.4f}\r\n"
                                             f"Content-Length: {len(data)}\r\n\r\n".encode() + data
                                             + f"\r\n--{BOUNDARY}\r\n".encode())
                            self.wfile.flush()
                            last_len = len(data)
                            # a new picture: once more soon; the same one: not again. Not for VLC: it ends a part at the
                            # boundary right after it, so it shows each picture without one more after it, and a picture
                            # sent twice made a video stutter in it (22.12.2026, "the video was good in VLC, now worst")
                            again = seq != sent and not vlc
                            sent, sent_at = seq, now
                except (BrokenPipeError, ConnectionError, OSError):
                    pass                          # the player left
                finally:
                    with owner.lock:
                        owner.streams -= 1

            def do_GET(self):
                path = self.path.split("?", 1)[0]
                if path == "/stream.mjpg":
                    return self.stream()
                if not self.key():
                    if path == "/frame.jpg":
                        return self.send(403, b"", "text/plain")
                    return self.ask("The code is on the Armonico Pi screen · הקוד מופיע על המסך")
                if path == "/frame.jpg":
                    owner.asked_at = time.monotonic()
                    data = owner.picture()
                    if not data:                  # the first frame is taken after this ask
                        return self.send(503, b"", "text/plain", [("Retry-After", "1")])
                    kind = "image/jpeg" if data[:2] == b"\xff\xd8" else "image/png"
                    return self.send(200, data, kind)
                self.send(200, VIEW.encode(), "text/html; charset=utf-8")

            def do_POST(self):
                try:
                    n = int(self.headers.get("Content-Length") or "")
                except ValueError:
                    n = -1
                if not 0 <= n <= MAX_BODY:
                    self.close_connection = True
                    return self.ask("Refused · נדחה", 413 if n > MAX_BODY else 411)
                if self.refused():
                    self.close_connection = True
                    return self.ask("Refused · נדחה", 403)
                form = parse_qs(self.rfile.read(n).decode(errors="replace"))
                tried = (form.get("code") or [""])[0].strip()
                if tried != owner.code:
                    self.wrong_code(tried)
                    return self.ask("Wrong code · קוד שגוי", 403)
                k = secrets.token_hex(16)
                with owner.lock:
                    owner.keys = (owner.keys + [k])[-MAX_KEYS:]
                self.send(303, b"", "text/plain", [("Location", "/"),
                                                  ("Set-Cookie", f"armonico_live={k}; Path=/; HttpOnly; SameSite=Strict")])

        try:
            srv = ThreadingHTTPServer(("0.0.0.0", self.port), H)
        except OSError:
            return False
        srv.daemon_threads = True
        self.srv = srv
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        threading.Thread(target=self.encoder, daemon=True, name="live-jpeg").start()
        return True

    def stop(self):
        """Off: the server closes and every phone let in must type the code again next time. The code itself stays
        until the screen program starts again (22.12.2026, "stays until a restart": OBS keeps it in its address)."""
        srv, self.srv = self.srv, None
        self.test_code = None
        with self.lock:
            self.keys, self.raw, self.jpeg = [], None, (-1, b"")
            self.taken = {}
            self.wrong, self.wrong_all, self.tried = {}, 0, {}
            self.cond.notify_all()        # the encoder and the players see the view is off and leave
        if srv is not None:
            srv.shutdown()
            srv.server_close()
