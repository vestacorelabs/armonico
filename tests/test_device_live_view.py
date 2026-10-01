"""The live view of the device's screen in a phone's browser (device/ui/live.py and its card)."""
import os
import socket
import sys
import unittest
import unittest.mock
import urllib.error
import urllib.request
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "device"))

try:
    import pygame
    pygame.display.init()
except Exception:                                   # pragma: no cover - no pygame here
    pygame = None

from test_device_ui import load_screen, make_app    # noqa: E402


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


@unittest.skipIf(pygame is None, "pygame is missing")
class LiveServerTests(unittest.TestCase):
    def setUp(self):
        from ui.live import LiveView
        self.lv = LiveView(pygame, port=free_port())
        self.assertTrue(self.lv.start())
        self.url = f"http://127.0.0.1:{self.lv.port}"
        self.surf = pygame.Surface((80, 48))
        self.surf.fill((200, 30, 30))

    def tearDown(self):
        self.lv.stop()

    def get(self, path, cookie=None):
        req = urllib.request.Request(self.url + path, headers={"Cookie": cookie} if cookie else {})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.read(), r.headers
        except urllib.error.HTTPError as e:
            return e.code, e.read(), e.headers

    def login(self, code):
        op = urllib.request.build_opener(NoRedirect)
        req = urllib.request.Request(self.url + "/", data=f"code={code}".encode(), method="POST")
        try:
            r = op.open(req, timeout=5)
            return r.status, r.headers
        except urllib.error.HTTPError as e:
            return e.code, e.headers

    def test_no_frame_without_the_code(self):
        st, body, _ = self.get("/")
        self.assertEqual(st, 200)
        self.assertIn(b'name="code"', body)
        self.assertEqual(self.get("/frame.jpg")[0], 403)

    def test_code_then_frames_only_while_looking(self):
        self.lv.feed(self.surf)
        self.assertIsNone(self.lv.raw, "a frame was taken while no one looked")
        st, h = self.login(self.lv.code)
        self.assertEqual(st, 303)
        cookie = h["Set-Cookie"].split(";")[0]
        st, body, _ = self.get("/", cookie)
        self.assertIn(b"frame.jpg", body)
        self.assertEqual(self.get("/frame.jpg", cookie)[0], 503)       # asked: the next frame is taken
        self.lv.feed(self.surf)
        st, data, hd = self.get("/frame.jpg", cookie)
        self.assertEqual(st, 200)
        self.assertIn(hd["Content-Type"], ("image/jpeg", "image/png"))
        pic = pygame.image.load(__import__("io").BytesIO(data))
        self.assertEqual(pic.get_size(), (80, 48))
        self.lv.feed(self.surf)                                         # at most FPS a second
        self.assertEqual(self.lv.raw[0], 1)

    def test_wrong_codes_lock_out_and_off_forgets_the_phones(self):
        wrongs = [c for c in ("0000", "1111", "2222", "3333", "4444", "5555") if c != self.lv.code][:5]
        for w in wrongs:                                                # 5 different wrong codes
            self.assertEqual(self.login(w)[0], 403)
        self.assertEqual(self.login(self.lv.code)[0], 403)              # this address is refused now
        self.lv.wrong.clear()
        cookie = self.login(self.lv.code)[1]["Set-Cookie"].split(";")[0]
        port = self.lv.port
        code = self.lv.code
        self.lv.stop()
        self.assertFalse(self.lv.on)
        self.assertEqual(self.lv.code, code)                            # off and on again: the same code (OBS keeps it)
        self.assertTrue(self.lv.start())
        self.assertEqual(self.lv.code, code)
        self.lv.stop()
        from ui.live import LiveView
        self.lv = LiveView(pygame, port=port)
        self.assertTrue(self.lv.start())
        self.assertEqual(self.get("/frame.jpg", cookie)[0], 403)

    def open_stream(self, code=None):
        import base64
        h = {"Authorization": "Basic " + base64.b64encode(f"vlc:{code}".encode()).decode()} if code else {}
        req = urllib.request.Request(self.url + "/stream.mjpg", headers=h)
        try:
            return urllib.request.urlopen(req, timeout=5)
        except urllib.error.HTTPError as e:
            return e

    def test_stream_asks_for_the_code_by_basic(self):
        r = self.open_stream()
        self.assertEqual(r.code, 401)
        self.assertIn("Basic", r.headers["WWW-Authenticate"])
        wrong = "0000" if self.lv.code != "0000" else "1111"
        self.assertEqual(self.open_stream(wrong).code, 401)
        self.assertEqual(self.lv.wrong.get("127.0.0.1"), 1)            # counted with the page's wrong codes
        for w in [c for c in ("1111", "2222", "3333", "4444", "5555", "6666") if c not in (self.lv.code, wrong)][:4]:
            self.open_stream(w)
        self.assertEqual(self.open_stream(self.lv.code).code, 403)     # this address is refused now

    def test_a_player_retrying_an_old_code_is_not_locked_out(self):
        # OBS kept the old code in its address and retried by itself; the computer was refused for good,
        # and the retries drew a new code on their own
        old = "0000" if self.lv.code != "0000" else "1111"
        code = self.lv.code
        for _ in range(30):
            self.assertEqual(self.open_stream(old).code, 401)
        self.assertEqual(self.lv.wrong.get("127.0.0.1"), 1)            # the same wrong code counts once
        self.assertEqual(self.lv.code, code)                           # no new code drawn by the retries
        r = self.open_stream(code)
        try:
            self.assertEqual(r.status, 200)                            # the new code typed in: it streams
        finally:
            r.close()

    def test_stream_sends_jpeg_parts(self):
        r = self.open_stream(self.lv.code)
        try:
            self.assertEqual(r.status, 200)
            self.assertTrue(r.headers["Content-Type"].startswith("multipart/x-mixed-replace; boundary="))
            import time
            self.lv.asked_at = time.monotonic()                          # the stream's thread may not have asked yet
            self.lv.feed(self.surf)
            head = b""
            while b"\r\n\r\n" not in head:
                head += r.read(1)
            self.assertIn(b"--armonicoframe", head)
            n = int(head.split(b"Content-Length: ")[1].split(b"\r\n")[0])
            pic = pygame.image.load(__import__("io").BytesIO(r.read(n)))
            self.assertEqual(pic.get_size(), (80, 48))
        finally:
            r.close()

    def test_a_still_screen_is_not_a_new_frame(self):
        import time
        from ui import live
        self.lv.asked_at = time.monotonic()
        self.lv.feed(self.surf)
        self.lv.next_at = 0
        self.lv.feed(self.surf)                                          # the same picture again
        self.assertEqual(self.lv.raw[0], 1)
        self.surf.fill((10, 200, 10))
        self.lv.next_at = 0
        self.lv.feed(self.surf)
        self.assertEqual(self.lv.raw[0], 2)
        self.assertLessEqual(live.FPS, 30)                                # as the screen

    def test_the_stream_keeps_up_with_the_screen(self):
        """a frame goes out as soon as it is made, with no fixed sleep after it.
        The screen changes 30 times a second for 1.5 s; the player gets most of them, not 12 to 15 a second.
        The best of three: a busy test machine can lose frames once, a fixed sleep loses them every time."""
        import time
        made = self.lv.picture
        def slow():                       # a JPEG on the Pi 4 takes about 20 ms; here it takes 1
            time.sleep(0.02)
            return made()
        self.lv.picture = slow
        tries = []
        for _ in range(3):
            got, shown = self.stream_rate()
            tries.append(f"{got} of {shown}")
            if got >= int(shown * 0.8):
                return
        self.fail("frames that reached the player: " + ", ".join(tries))

    def stream_rate(self):
        """(frames the player got, frames the screen showed) in 1.5 s of a changing screen."""
        import threading
        import time
        r = self.open_stream(self.lv.code)
        got = []
        def read():
            buf = b""
            try:
                while True:
                    c = r.read(4096)
                    if not c:
                        return
                    buf += c
                    while b"--armonicoframe" in buf:
                        got.append(time.monotonic())
                        buf = buf.split(b"--armonicoframe", 1)[1]
            except Exception:
                return
        t = threading.Thread(target=read, daemon=True)
        t.start()
        try:
            end = time.monotonic() + 1.5
            i = 0
            while time.monotonic() < end:
                self.lv.asked_at = time.monotonic()
                self.surf.fill(((i * 37) % 256, (i * 11) % 256, 90))
                self.lv.next_at = 0
                self.lv.feed(self.surf)
                i += 1
                time.sleep(1 / 30)
        finally:
            time.sleep(0.2)
            r.close()
        return len(got), i

    def test_a_player_waiting_for_the_first_picture_takes_no_processor(self):
        """until the first picture came, the stream's loop ran without a wait and took a whole core."""
        import time
        r = self.open_stream(self.lv.code)
        try:
            time.sleep(0.1)
            before = time.process_time()
            time.sleep(0.5)
            self.assertLess(time.process_time() - before, 0.25)
        finally:
            r.close()

    def test_a_still_screen_sends_no_steady_rate_to_vlc_or_a_browser(self):
        """VLC gets the last picture again FPS times a second while the screen
        stands; a browser gets it only when the screen changed (and every KEEP seconds)."""
        import threading
        import time
        import urllib.request
        import base64
        def count(agent):
            req = urllib.request.Request(f"http://127.0.0.1:{self.lv.port}/stream.mjpg", headers={
                "User-Agent": agent, "Authorization": "Basic " + base64.b64encode(f"x:{self.lv.code}".encode()).decode()})
            r = urllib.request.urlopen(req, timeout=5)
            got = []
            def read():
                buf = b""
                try:
                    while True:
                        c = r.read(4096)
                        if not c:
                            return
                        buf += c
                        while b"--armonicoframe" in buf:
                            got.append(1)
                            buf = buf.split(b"--armonicoframe", 1)[1]
                except Exception:
                    return
            threading.Thread(target=read, daemon=True).start()
            self.lv.asked_at = time.monotonic()
            self.lv.next_at = 0
            self.lv.feed(self.surf)               # one frame, then the screen stands
            time.sleep(1.0)
            n = len(got)                          # counted now: closing waits for the reading thread's read
            try:
                r.fp.raw._sock.shutdown(2)
            except Exception:
                pass
            r.close()
            return n
        # the steady rate for VLC is off (half a minute late on the device): VLC is sent as a browser is
        self.assertLessEqual(count("VLC/3.0.20 LibVLC/3.0.20"), 2)
        self.assertLessEqual(count("Mozilla/5.0 Chrome/131"), 2)

    def test_a_failing_gstreamer_falls_back_to_pygame_for_good(self):
        class Broken:
            calls = 0
            def encode(self, data, size):
                Broken.calls += 1
                raise RuntimeError("no jpegenc")
            def close(self):
                pass
        self.lv.gst = Broken()
        self.lv.asked_at = __import__("time").monotonic()
        self.lv.next_at = 0
        self.lv.feed(self.surf)
        out = self.lv.picture()
        self.assertTrue(out[:2] in (b"\xff\xd8", b"\x89P"))
        self.assertIs(self.lv.gst, False)
        self.assertEqual(Broken.calls, 1)

    def test_the_gstreamer_picture_is_used_when_it_works(self):
        class Fine:
            def encode(self, data, size):
                return b"\xff\xd8small"
            def close(self):
                pass
        self.lv.gst = Fine()
        self.lv.asked_at = __import__("time").monotonic()
        self.lv.next_at = 0
        self.surf.fill((1, 2, 3))
        self.lv.feed(self.surf)
        self.assertEqual(self.lv.picture(), b"\xff\xd8small")

    def test_in_flight_reads_the_socket_queue(self):
        import socket
        from ui import live
        a, b = socket.socketpair()
        try:
            q = live.in_flight(a)
            self.assertIn(q, (0, None))
            if q is not None:
                a.setblocking(False)
                try:
                    a.send(b"x" * 5000)
                except BlockingIOError:
                    pass
                self.assertGreater(live.in_flight(a), 0)        # sent, not read by the other end yet
        finally:
            a.close()
            b.close()
        self.assertIsNone(live.in_flight(object()))

    def test_a_new_picture_waits_while_the_last_one_is_on_the_way(self):
        """a slow network gets fewer pictures, not later ones."""
        import time
        from ui import live
        queue = {"n": 10 ** 6}
        real = live.in_flight
        live.in_flight = lambda sock: queue["n"]
        try:
            r = self.open_stream(self.lv.code)
            self.lv.asked_at = time.monotonic()
            self.lv.next_at = 0
            self.lv.feed(self.surf)
            got = []
            import threading
            def read():
                try:
                    while True:
                        c = r.read(1)
                        if not c:
                            return
                        got.append(c)
                except Exception:
                    return
            threading.Thread(target=read, daemon=True).start()
            time.sleep(0.4)
            self.assertNotIn(b"image/", b"".join(got))        # the network is "full": no picture was sent
            queue["n"] = 0
            time.sleep(0.4)
            self.assertIn(b"image/", b"".join(got))           # it emptied: the picture went
            try:
                r.fp.raw._sock.shutdown(2)
            except Exception:
                pass
            r.close()
        finally:
            live.in_flight = real

    def test_the_last_picture_of_a_change_is_shown_at_once(self):
        """VLC ends a part at the next boundary, and Chrome shows a part when the next one begins. The
        boundary follows each picture, and for a browser the last picture of a change goes once more FLUSH_AFTER later: with one
        change and a still screen after it, two parts come within a fraction of a second, each closed by a boundary."""
        import time
        from ui import live
        r = self.open_stream(self.lv.code)
        self.lv.asked_at = time.monotonic()
        self.lv.next_at = 0
        self.surf.fill((9, 99, 199))
        self.lv.feed(self.surf)
        # up to 5 s for a busy test machine to make the first picture; from it, the second comes before KEEP (2 s) does,
        # and 0.6 s after it is enough to see that no third one follows
        buf, end, first = b"", time.monotonic() + 5, None
        sock = r.fp.raw._sock
        sock.settimeout(0.1)
        while time.monotonic() < end:
            try:
                c = sock.recv(65536)
            except OSError:
                continue
            if not c:
                break
            buf += c
            if first is None and b"Content-Type: image/" in buf:
                first = time.monotonic()
                end = first + 0.6
        try:
            sock.shutdown(2)
        except OSError:
            pass
        r.close()
        b = f"--{live.BOUNDARY}".encode()
        # (the boundary before the first picture may sit in urllib's own buffer already, read with the headers)
        self.assertEqual(buf.count(b"Content-Type: image/"), 2)
        self.assertGreaterEqual(buf.count(b), 2)              # each picture is followed by its boundary
        self.assertTrue(buf.rstrip().endswith(b))              # the second picture is closed too

    def test_vlc_gets_no_picture_twice(self):
        """VLC shows a picture at the boundary right after it; a picture sent twice made its video stutter."""
        import base64
        import time
        req = urllib.request.Request(self.url + "/stream.mjpg", headers={
            "User-Agent": "VLC/3.0.21 LibVLC/3.0.21",
            "Authorization": "Basic " + base64.b64encode(f"vlc:{self.lv.code}".encode()).decode()})
        r = urllib.request.urlopen(req, timeout=5)
        self.lv.asked_at = time.monotonic()
        self.lv.next_at = 0
        self.surf.fill((7, 77, 177))
        self.lv.feed(self.surf)
        sock = r.fp.raw._sock
        sock.settimeout(0.1)
        buf, end, first = b"", time.monotonic() + 5, None
        while time.monotonic() < end:
            try:
                c = sock.recv(65536)
            except OSError:
                continue
            if not c:
                break
            buf += c
            if first is None and b"Content-Type: image/" in buf:
                first = time.monotonic()
                end = first + 0.6
        try:
            sock.shutdown(2)
        except OSError:
            pass
        r.close()
        self.assertEqual(buf.count(b"Content-Type: image/"), 1)
        self.assertTrue(buf.rstrip().endswith(b"--armonicoframe"))

    def test_streams_are_limited(self):
        from ui import live
        self.lv.streams = live.MAX_STREAMS
        self.assertEqual(self.open_stream(self.lv.code).code, 503)
        self.lv.streams = 0


@unittest.skipIf(pygame is None, "pygame is missing")
class LiveCardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_screen()

    def test_off_by_default_and_the_card_turns_it_on_and_off(self):
        app = make_app(self.mod)
        app.live.port = free_port()
        app.save = lambda **kw: app.st.update(kw)
        app.open_page("net")
        names = [c[0] for c in app.settings_cells()["net"]]
        self.assertIn(app.tr("c.live"), names)
        self.assertFalse(app.live.on)
        cell = app.live_cell()
        self.assertEqual(cell[1], app.tr("off"))
        cell[3]()
        try:
            self.assertTrue(app.live.on)
            self.assertTrue(app.st["live_view"])
            self.assertIn(app.live.code, app.live_cell()[1])
            app.draw()
        finally:
            app.live_cell()[3]()
        self.assertFalse(app.live.on)
        self.assertFalse(app.st["live_view"])


@unittest.skipIf(pygame is None, "pygame is missing")
class DeepCheckRateTests(unittest.TestCase):
    """While the full check measures (its 30 seconds), its screen is drawn MEASURE_FPS times a second (app.measuring)."""
    @classmethod
    def setUpClass(cls):
        cls.mod = load_screen()

    def test_only_the_measuring_step_is_slowed(self):
        app = make_app(self.mod)
        from ui import app as app_mod
        self.assertLessEqual(app_mod.MEASURE_FPS, 5)
        self.assertFalse(app.measuring())
        app.view, app.chk = "check", {"phase": "deep", "dstep": "live", "dend": None}
        self.assertTrue(app.measuring())
        app.chk["dstep"] = "boot"
        self.assertFalse(app.measuring())
        app.chk.update(dstep="live", dend=1.0)                # the measuring is over
        self.assertFalse(app.measuring())


if __name__ == "__main__":
    unittest.main()


class SharpAndFull(unittest.TestCase):
    """the stream at a high fixed JPEG quality, and every frame the screen draws at 30 reaches it."""

    def test_the_quality_is_high_and_fixed_with_whole_colors(self):
        from ui import live
        self.assertEqual(live.JPEG_QUALITY, 97)
        self.assertFalse(hasattr(live.GstJpeg, "adapt"), "no stepping down: a Pi 4 or 5 only")
        src = Path(live.__file__).read_text()
        self.assertIn("format=Y444 ! jpegenc", src)

    def test_a_frame_a_little_early_is_still_taken(self):
        from ui import live
        v = live.LiveView.__new__(live.LiveView)
        v.next_at, v.asked_at = 0.0, 0.0
        taken = []
        v.looking = lambda: True
        with unittest.mock.patch("time.monotonic", side_effect=[i * 0.031 for i in range(10)]):
            for _ in range(10):
                now_before = v.next_at
                with unittest.mock.patch.object(v, "pg", create=True) as pg:
                    pg.image.tobytes.side_effect = lambda *a: os.urandom(8)
                    v.lock = __import__("threading").Lock()
                    v.cond = __import__("threading").Condition(v.lock)
                    v.raw, v.seq, v.taken = getattr(v, "raw", None), getattr(v, "seq", 0), getattr(v, "taken", {})
                    surf = unittest.mock.Mock()
                    surf.get_size.return_value = (800, 480)
                    v.feed(surf)
                taken.append(v.next_at != now_before)
        self.assertTrue(all(taken), "every frame 31 ms after the one before is taken")
