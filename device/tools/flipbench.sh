#!/bin/bash
# One run on the device (about a minute): stops the screen, measures the flip and the Pi's pixel work
# (pi_flipbench.py), and starts again only what was running before. The result: ~/flipbench.json of the user
# who ran sudo.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
WHO="${SUDO_USER:-$USER}"
OUT="$(getent passwd "$WHO" | cut -d: -f6)/flipbench.json"
WAS=()
for u in greetd armonico-screen; do
    systemctl is-active --quiet "$u" && WAS+=("$u")
done
echo "עוצר את המסך..."
[ ${#WAS[@]} -gt 0 ] && systemctl stop "${WAS[@]}"
sleep 2
echo "מודד (בערך 40 שניות)..."
python3 "$HERE/pi_flipbench.py" > "$OUT" 2> "$OUT.log"
rc=$?
chown "$WHO": "$OUT" "$OUT.log" 2>/dev/null
echo "מפעיל את המסך שוב..."
[ ${#WAS[@]} -gt 0 ] && systemctl start "${WAS[@]}"
if [ $rc -eq 0 ] && python3 -c "import json,sys; json.load(open(sys.argv[1]))" "$OUT" 2>/dev/null; then
    echo "נשמר: $OUT"
else
    echo "נכשל, הפרטים ב-$OUT.log"
fi
