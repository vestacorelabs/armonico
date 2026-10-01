"""threads.py - the threads of the device's processes (the screen, screen.py, and the keys, armonico_pi.py) named in
the OS, one helper for both."""
import sys
import threading


def name_threads():
    """Give each Python thread its function's name in the OS (/proc/<pid>/task/<tid>/comm), so top -H and the
    load test can tell which thread uses the CPU. Before Python 3.14 every thread is just "python3". Only the
    name changes; any failure leaves it as it was."""
    if sys.version_info >= (3, 14) or getattr(threading.Thread, "_armonico_named", False):
        return
    try:
        import ctypes
        prctl = ctypes.CDLL(None, use_errno=True).prctl
    except (OSError, AttributeError):
        return
    run = threading.Thread.run

    def named_run(self):
        try:
            target = getattr(self, "_target", None)
            name = getattr(target, "__name__", "") or self.name
            prctl(15, ctypes.c_char_p(name.lstrip("_")[:15].encode("ascii", "replace") or b"py"), 0, 0, 0)
        except Exception:
            pass
        return run(self)

    threading.Thread.run = named_run
    threading.Thread._armonico_named = True

