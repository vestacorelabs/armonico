"""sampler.py - where the screen program spends its time, measured on the device itself.

The load test (device/soak.py) turns it on through its strip (device/soak, "profile": true). A thread
looks at the main thread's Python stack 100 times a second and counts what it finds: the innermost line
of the screen's own code (a C call such as a blit or a polygon shows as the line that called it), every
function of the screen's code on the way to it, and for time in the canvas the screen's line that asked
for it. The screen asks for one line a minute, with its "Frames:" line (report), so both cover the same
minute and the same way of drawing:

  Profile: lesson, 5982 samples, wait 1%; self: canvas.py:_polys:361 18%, ...; total: app.py:draw 71%, ...;
  via: views_main.py:view_lesson:398 30%, ...; mode: fast on

Off, it costs nothing: no thread runs. On, it takes a sample in a few microseconds; the load test also turns
it off one minute in five, so the report shows what it costs. A sample while the main thread waits for its
next frame (clock.tick) counts as "wait", so the shares of the rest are of the time the frames really took.
"""
import os
import sys
import threading
from collections import Counter

EVERY = 0.01            # seconds between two samples
TOP = 8                 # entries in each list of the line
HERE = os.path.dirname(os.path.abspath(__file__))
DEVICE = os.path.dirname(HERE)
WAIT = {("app.py", "run")}      # the loop itself: between frames it sleeps in clock.tick
DRAWING = {"canvas.py"}         # the drawing itself: a sample there is also counted for the line that called it


def _ours(path):
    return path.startswith(DEVICE)


class Sampler:
    def __init__(self, scene=lambda: "?"):
        self.scene = scene
        self.on = False
        self._stop = None
        self.main = threading.main_thread().ident
        self.lock = threading.Lock()
        self._new()

    def _new(self):
        self.own, self.total, self.via, self.scenes, self.n, self.wait = Counter(), Counter(), Counter(), Counter(), 0, 0

    def set(self, want):
        """On or off; nothing happens when it already is. Turned on, it counts from nothing."""
        if want and not self.on:
            with self.lock:
                self._new()
            self._stop = threading.Event()
            self.on = True
            threading.Thread(target=self._run, args=(self._stop,), daemon=True, name="sampler").start()
        elif not want and self.on:
            self.on = False
            self._stop.set()

    def report(self, mode=""):
        """The line for what was counted since the last one, printed to the log; nothing when off or empty."""
        if not self.on:
            return None
        with self.lock:
            own, total, via, scenes, n, wait = self.own, self.total, self.via, self.scenes, self.n, self.wait
            self._new()
        if not n:
            return None
        text = line(own, total, scenes, n, wait, via) + (f"; mode: {mode}" if mode else "")
        print(text, flush=True)
        return text

    def _run(self, stop):
        while not stop.wait(EVERY):
            f = sys._current_frames().get(self.main)
            if f is None:
                continue
            first, seen, caller = None, set(), None
            while f is not None:
                co = f.f_code
                if _ours(co.co_filename):
                    name = (os.path.basename(co.co_filename), co.co_name)
                    if first is None:
                        first = name + (f.f_lineno,)
                    elif caller is None and name[0] not in DRAWING:
                        caller = name + (f.f_lineno,)      # the screen's line that asked the canvas for it
                    seen.add(name)
                f = f.f_back
            try:
                scene = self.scene()
            except Exception:
                scene = "?"
            with self.lock:
                self.n += 1
                self.scenes[scene] += 1
                if first is not None and first[:2] in WAIT:
                    self.wait += 1
                elif first is not None:
                    self.own[first] += 1
                    for name in seen:
                        self.total[name] += 1
                    if first[0] in DRAWING and caller is not None:
                        self.via[caller] += 1


def line(own, total, scenes, n, wait, via=None):
    """The minute in one line: the scene drawn most of it, the samples, then the shares of the busy samples:
    the innermost lines (self), every function on the way (total), and the screen's lines that asked the canvas
    for what took its time (via)."""
    busy = max(1, n - wait)
    scene = scenes.most_common(1)[0][0] if scenes else "?"
    pc = lambda c: f"{100 * c / busy:.0f}%"
    a = ", ".join(f"{f}:{fn}:{ln} {pc(c)}" for (f, fn, ln), c in own.most_common(TOP))
    b = ", ".join(f"{f}:{fn} {pc(c)}" for (f, fn), c in total.most_common(TOP) if (f, fn) not in WAIT)
    c = ", ".join(f"{f}:{fn}:{ln} {pc(c)}" for (f, fn, ln), c in (via or Counter()).most_common(TOP))
    return f"Profile: {scene}, {n} samples, wait {100 * wait / max(1, n):.0f}%; self: {a}; total: {b}" + \
        (f"; via: {c}" if c else "")
