#!/usr/bin/env python3
"""live_delay.py - how late the live view is, measured on the Pi itself (22.12.2026, "Chrome is late in the transitions,
on the cable too").

Reads /stream.mjpg from this Pi, as a player would, and for every second prints how many frames came and how long each
one took: from the screen to the JPEG (make), from the JPEG to the moment it was sent (wait), and from sending to
arriving here (send). Here there is no network: if these are small and the phone or the PC is still late, the delay is on
the way or in the player; if they are large, it is in the device.

Run on the Pi while the live view is on, with the code from its card, and move between screens for a while:
    python3 ~/armonico/device/tools/live_delay.py 1234
Ctrl+C ends it and prints the whole run.
"""
import base64
import sys
import time
import urllib.request


def main():
    if len(sys.argv) < 2:
        sys.exit("The live view's code: python3 live_delay.py 1234")
    code = sys.argv[1]
    port = int(sys.argv[2]) if len(sys.argv) > 2 else 8096
    req = urllib.request.Request(f"http://127.0.0.1:{port}/stream.mjpg", headers={
        "Authorization": "Basic " + base64.b64encode(f"pi:{code}".encode()).decode(), "User-Agent": "live_delay"})
    try:
        r = urllib.request.urlopen(req, timeout=10)
    except Exception as e:
        sys.exit(f"The live view did not answer ({e}). Is it on, and is the code right?")
    print("sec  frames  make ms (avg/max)  wait ms (avg/max)  send ms (avg/max)  age ms (avg/max)  KB/frame  JPEG q / ms")
    every, sec, start = [], [], time.monotonic()
    shown = start

    def line(rows, label):
        if not rows:
            print(f"{label:>4}  0")
            return
        def am(i):
            v = [x[i] for x in rows]
            return f"{sum(v) / len(v):6.0f} /{max(v):6.0f}"
        kb = sum(x[4] for x in rows) / len(rows) / 1024
        q = rows[-1][5]
        print(f"{label:>4}  {len(rows):6d}  {am(0)}     {am(1)}     {am(2)}     {am(3)}    {kb:6.1f}    {q}")

    try:
        while True:
            head = {}
            while True:
                raw = r.fp.readline()
                if not raw:
                    raise EOFError
                text = raw.decode(errors="replace").strip()
                if not text:
                    if head:
                        break
                    continue
                if ":" in text:
                    k, _, v = text.partition(":")
                    head[k.strip().lower()] = v.strip()
            n = int(head.get("content-length", 0))
            r.fp.read(n + 2)
            now = time.monotonic()
            tk, mk, st = (float(head.get(k, 0) or 0) for k in ("x-taken", "x-made", "x-sent"))
            if tk and mk and st and st - mk < 1.0:   # not the still screen's picture sent again every 2 s
                # the JPEG's quality now and how long one takes to make (22.12.2026), as the device chose them
                qe = f"{head.get('x-quality', '-')} / {head.get('x-encode', '-')}"
                row = ((mk - tk) * 1000, (st - mk) * 1000, (now - st) * 1000, (now - tk) * 1000, n, qe)
                every.append(row)
                sec.append(row)
            if now - shown >= 1:
                line(sec, int(now - start))
                sec, shown = [], now
    except (KeyboardInterrupt, EOFError):
        pass
    print("\nThe whole run:")
    line(every, "all")


if __name__ == "__main__":
    main()
