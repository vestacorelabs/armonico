#!/bin/sh
# session.sh - the Armonico Pi screen's login session, run by greetd as the screen user
# (system/screen.service, device/greetd.toml). greetd starts it again whenever it ends: after a
# change of screens or of the screen choice, the program ends on purpose and this decides again.
#
# The program draws straight on KMS, sharp at the screen's own resolution, with no compositor, on
# the device's own DSI screen (the BIGTREETECH PiTFT50 the case is built for).
# Everything goes to $VAR/device/session.log, which armonico-pi-report collects.

OPT="$(cd "$(dirname "$0")/.." && pwd)"
APP="$(basename "$OPT")"
VAR="/var/lib/$APP"
LOG="$VAR/device/session.log"
PY="$OPT/device-venv/bin/python"
SCREEN="$OPT/device/screen.py"

set -a
[ -r "/etc/$APP/config.env" ] && . "/etc/$APP/config.env"
set +a
export DATA_DIR="$VAR" PYTHONUNBUFFERED=1 ARMONICO_SESSION=1
# glibc: 2 memory pools for the whole process instead of one for each thread (up to 8 for each core). Every
# start of the rest video opens new GStreamer threads, and the frames they copy stayed held in pools of
# their own after the video closed: 10 to 30 MB more at each start, 172 to 370 MB in an 8-hour load test
export MALLOC_ARENA_MAX="${MALLOC_ARENA_MAX:-2}"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
READY="$XDG_RUNTIME_DIR/$APP-screen.ready"
export ARMONICO_READY_FILE="$READY"
cd "$VAR" 2>/dev/null || cd /

[ -f "$LOG" ] && mv -f "$LOG" "$LOG.1"
exec >>"$LOG" 2>&1
# A screen program of the last session that has not finished going still holds the screen (DRM):
# the next one, lit straight on KMS, could not take the DSI, which stayed dark until a reboot.
if pgrep -u "$(id -u)" -f "$SCREEN" >/dev/null; then
    echo "=== $(date '+%T') ending what the last session left: $(pgrep -u "$(id -u)" -a -f "$SCREEN" | tr '\n' ' ')"
    pkill -u "$(id -u)" -f "$SCREEN"
    sleep 1
    pkill -9 -u "$(id -u)" -f "$SCREEN"
fi
echo "=== $(date '+%F %T') session on $(tty 2>/dev/null) · seat ${XDG_SEAT:-?}"
rm -f "$READY"

# No screen: the program counts each time it could not open one (screen.py, no_display) and ends. A DSI
# panel cannot be connected while the Pi is on, so after NO_DISPLAY_TRIES misses in a row, and once the
# boot is NO_DISPLAY_AFTER seconds behind (a panel found late at boot still gets its chance), the
# session waits here doing nothing instead of starting the program again every few seconds (about half
# a core). The count lives in /run/user, so a reboot tries again; so does deleting the file.
# The keys, the sound and MQTT are another service (armonico_pi.py) and go on.
NO_DISPLAY="$XDG_RUNTIME_DIR/$APP-screen.nodisplay"
NO_DISPLAY_TRIES=3
NO_DISPLAY_AFTER=90
misses="$(cat "$NO_DISPLAY" 2>/dev/null)"
case "$misses" in ''|*[!0-9]*) misses=0 ;; esac
up="$(cut -d . -f 1 /proc/uptime 2>/dev/null)"
case "$up" in ''|*[!0-9]*) up=0 ;; esac
if [ "$misses" -ge "$NO_DISPLAY_TRIES" ] && [ "$up" -ge "$NO_DISPLAY_AFTER" ]; then
    echo "=== $(date '+%T') no screen: it did not open $misses times in a row. The screen program is not started again until a reboot (or until $NO_DISPLAY is deleted and the screen service restarted). Keys, sound and MQTT go on"
    exec sleep infinity
fi

SDL_VIDEODRIVER=kmsdrm exec "$PY" "$SCREEN"
