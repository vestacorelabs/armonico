#!/bin/bash
# keyboard_apply.sh - the keyboard picked and measured on the lesson screen, written into the configuration.
# Runs as root, started by the keyboard path unit when the lesson engine writes <data folder>/keyboard-request:
# three lines, the keyboard's name, its lowest key and its highest key (MIDI note numbers). The same three values
# sudo armonico reconfigure asks for. Everything in the file is checked again here: it was written by a user
# with no rights, and nothing from it is ever run.
set -Euo pipefail

APP_DIR="$(dirname "$(dirname "$(readlink -f "$0")")")"
APP="$(basename "$APP_DIR")"
CONFIG="/etc/$APP/config.env"
DATA="/var/lib/$APP"
cfg_get() {
    sed -n "s/^$1='\\(.*\\)'$/\\1/p" "$CONFIG" 2>/dev/null | tail -1
}
CFG_DATA="$(cfg_get DATA_DIR)"
case "$CFG_DATA" in /*) DATA="$CFG_DATA" ;; esac
REQ="$DATA/keyboard-request"
[ -f "$REQ" ] && [ ! -L "$REQ" ] || { rm -f "$REQ"; exit 0; }
NAME="$(sed -n 1p "$REQ" | head -c 60)"
LOW="$(sed -n 2p "$REQ" | tr -cd '0-9' | head -c 3)"
HIGH="$(sed -n 3p "$REQ" | tr -cd '0-9' | head -c 3)"
rm -f "$REQ"
[ -f "$CONFIG" ] || exit 0
# the same letters the engine allows: no quote, no $ and no backslash can reach the file
if ! [[ "$NAME" =~ ^[A-Za-z0-9_\ .()+-]{1,60}$ ]]; then echo "Keyboard name refused"; exit 0; fi
# base 10 by name: with a zero in front (036) bash counted in octal, and 099 stopped the script
[ -z "$LOW" ] || LOW=$((10#$LOW))
[ -z "$HIGH" ] || HIGH=$((10#$HIGH))
if [ -z "$LOW" ] || [ -z "$HIGH" ] || [ "$LOW" -gt 127 ] || [ "$HIGH" -gt 127 ] || [ $((HIGH - LOW)) -lt 12 ]; then
    echo "Keyboard range refused"; exit 0
fi
exec 9>"/run/$APP-keyboard.lock"
flock -n 9 || exit 0

TMP="$(mktemp "$CONFIG.XXXXXX")"
grep -vE "^(MIDI_DEVICE|KEY_LOWEST|KEY_HIGHEST)=" "$CONFIG" > "$TMP" || true
printf "MIDI_DEVICE='%s'\nKEY_LOWEST='%s'\nKEY_HIGHEST='%s'\n" "$NAME" "$LOW" "$HIGH" >> "$TMP"
chmod --reference="$CONFIG" "$TMP" 2>/dev/null || chmod 600 "$TMP"
chown --reference="$CONFIG" "$TMP" 2>/dev/null || true
mv -f "$TMP" "$CONFIG"
echo "Keyboard: $NAME, keys $LOW to $HIGH"
systemctl restart "$APP-bridge" "$APP-lessons" 2>/dev/null || true
