"""time.sleep replaced for this test's own thread only.

mock.patch.object(mod.time, "sleep", ...) replaces sleep in the time module itself, so every thread sees it: a
thread an earlier test left running (a watcher that sleeps 0.5 s) then lands in this test's list, or raises its
Stop. On a busy machine (CI) that made tests fail now and then. With only_here(...) the other threads sleep for real.
"""
import threading
import time

_REAL_SLEEP = time.sleep


def only_here(effect):
    me = threading.current_thread()
    seq = iter(effect) if isinstance(effect, (list, tuple)) else None

    def side(*a, **k):
        if threading.current_thread() is not me:
            return _REAL_SLEEP(*a, **k)
        e = next(seq) if seq is not None else effect
        if isinstance(e, BaseException) or (isinstance(e, type) and issubclass(e, BaseException)):
            raise e
        return e(*a, **k) if callable(e) else e
    return side
