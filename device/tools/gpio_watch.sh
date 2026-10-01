#!/bin/bash
# Armonico Pi: the whole path of a press, for 30 seconds: the pin's level (pinctrl), what the keys'
# service sent on (MQTT pianoDevice/device/key, button, power), and what the service said about GPIO.
# Run: sudo bash gpio_watch.sh, then press every key, every button and the power button once (short).
# Nothing is changed.
SECS="${1:-30}"
CFG=/etc/armonico/config.env
[ -r "$CFG" ] && set -a && . "$CFG" && set +a
HOST="${MQTT_HOST:-localhost}"; PORT="${MQTT_PORT:-1883}"
# the names come from the wiring in config.env, or from the default wiring (docs/armonico-pi.md)
declare -A NAME=([3]=POWER); PINS=(3)
KEYS=(C C# D D# E F F# G G# A A# B C2); i=0
for p in $(tr ',' ' ' <<<"${DEVICE_KEY_PINS:-15,23,27,24,10,7,21,5,25,13,9,17,18}"); do NAME[$p]="${KEYS[$i]}"; PINS+=("$p"); i=$((i + 1)); done
for b in $(tr ',' ' ' <<<"${DEVICE_BUTTON_PINS:-menu:11,down:8,up:6,ok:12}"); do p="${b#*:}"; n="${b%%:*}"; NAME[$p]="${n^^}"; PINS+=("$p"); done
OUT="$(mktemp)"
auth=(); [ -n "${MQTT_USER:-}" ] && auth=(-u "$MQTT_USER" -P "${MQTT_PASS:-}")
if command -v mosquitto_sub >/dev/null; then
    mosquitto_sub -h "$HOST" -p "$PORT" "${auth[@]}" -v -t 'pianoDevice/device/key' -t 'pianoDevice/device/button' \
        -t 'pianoDevice/device/power' -t 'pianoDevice/device/keys/set' -t 'pianoDevice/device/test' \
        -t 'pianoDevice/device/keyboard/set' -t 'pianoDevice/device/state' 2>&1 \
        | while IFS= read -r l; do echo "$(date +%T) $l"; done > "$OUT" &
    SUB=$!
else
    echo "mosquitto_sub is missing: the MQTT part is skipped"
fi
echo "=== press every key and button now, $SECS seconds ==="
declare -A last
end=$((SECONDS + SECS))
while [ $SECONDS -lt $end ]; do
    while read -r pin rest; do
        pin="${pin%:}"
        [ -n "${NAME[$pin]:-}" ] || continue
        lv="$(grep -oE '\| (hi|lo)' <<<"$rest" | tr -d '| ')"
        if [ -n "${last[$pin]:-}" ] && [ "${last[$pin]}" != "$lv" ]; then
            echo "$(date +%T) PIN GPIO$pin (${NAME[$pin]}): ${last[$pin]} -> $lv"
        fi
        last[$pin]="$lv"
    done < <(pinctrl get 0-27 2>/dev/null)
    sleep 0.05
done
echo
echo "=== pins at the end (should be: ip pu | hi) ==="
for p in "${PINS[@]}"; do printf '%-6s ' "${NAME[$p]}"; pinctrl get "$p"; done
echo
echo "=== who holds the pins ==="
gpioinfo 2>/dev/null | grep -E "line +($(IFS='|'; echo "${PINS[*]}")):" || gpioinfo -c gpiochip0 2>/dev/null | head -30
echo
echo "=== what the keys' service sent on MQTT ($HOST:$PORT) ==="
[ -n "${SUB:-}" ] && { kill "$SUB" 2>/dev/null; sleep 0.3; }
cat "$OUT"; rm -f "$OUT"
echo
echo "=== the keys' service ==="
systemctl is-active armonico-device
journalctl -u armonico-device -b --no-pager -o cat | grep -iE 'gpio|pin factory|power button|traceback|error' | tail -15
grep -E '^DEVICE_(KEY|BUTTON)_PINS=' "$CFG" 2>/dev/null
cat /var/lib/armonico/device/gpio.json 2>/dev/null; echo
grep -nE '^(dtparam=spi|enable_uart|dtoverlay=gpio)' /boot/firmware/config.txt 2>/dev/null
