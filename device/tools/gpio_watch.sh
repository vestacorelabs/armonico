#!/bin/bash
# Armonico Pi: the whole path of a press, for 30 seconds: the pin's level (pinctrl), what the keys'
# service sent on (MQTT pianoDevice/device/key, button, power), and what the service said about GPIO.
# Run: sudo bash gpio_watch.sh, then press every key, every button and the power button once (short).
# Nothing is changed.
SECS="${1:-30}"
CFG=/etc/armonico/config.env
[ -r "$CFG" ] && set -a && . "$CFG" && set +a
HOST="${MQTT_HOST:-localhost}"; PORT="${MQTT_PORT:-1883}"
declare -A NAME=([3]=POWER [15]=C [17]=C# [18]=D [27]=D# [22]=E [23]=F [24]=F# [10]=G [9]=G# [25]=A [11]=A# [8]=B [7]=C2 [5]=MENU [6]=DOWN [12]=UP [13]=OK)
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
for p in 3 15 17 18 27 22 23 24 10 9 25 11 8 7 5 6 12 13; do printf '%-6s ' "${NAME[$p]}"; pinctrl get "$p"; done
echo
echo "=== who holds the pins ==="
gpioinfo 2>/dev/null | grep -E 'line +(3|5|6|7|8|9|10|11|12|13|15|17|18|22|23|24|25|27):' || gpioinfo -c gpiochip0 2>/dev/null | head -30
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
