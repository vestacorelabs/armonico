#!/bin/bash
# All the tests, from any folder: each test file on its own (python3 -m unittest discover, as CI does),
# so a file that leaves something behind cannot fail another, and no single run is long.
# Run: bash tests/run.sh            every file
#      bash tests/run.sh device     only the files whose name holds "device"
# Ends with the files that failed, and exits 1 when there is one.
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT" || exit 1
WANT="${1:-}"
PER_FILE="${ARMONICO_TEST_SECS:-110}"   # seconds a file may take; one that hangs is named and the run goes on
failed=()
total=0
for f in tests/test_*.py; do
    name="$(basename "$f")"
    [ -n "$WANT" ] && [[ "$name" != *"$WANT"* ]] && continue
    total=$((total + 1))
    # DEVICE is set (empty unless the caller gave it), so the topics' root never comes from an install on this
    # machine: run from ~/armonico on an Armonico Pi, /etc/armonico/config.env made it pianoDevice and the tests
    # that send on piano/ failed (lessons/piano_topics.py reads that file when DEVICE is not in the environment)
    out="$(DEVICE="${DEVICE-}" SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy PYGAME_HIDE_SUPPORT_PROMPT=1 \
        timeout "$PER_FILE" python3 -m unittest discover -s tests -p "$name" 2>&1)"
    code=$?
    last="$(printf '%s\n' "$out" | grep -E '^(OK|FAILED)' | tail -1)"
    if [ $code -eq 0 ]; then
        printf '%-55s %s\n' "$name" "${last:-OK}"
    else
        [ $code -eq 124 ] && last="took more than ${PER_FILE} s"
        printf '%-55s %s\n' "$name" "${last:-FAILED}"
        printf '%s\n' "$out" | grep -E '^(FAIL|ERROR):' | sed 's/^/    /'
        failed+=("$name")
    fi
done
echo
if [ ${#failed[@]} -eq 0 ]; then
    echo "All $total files passed"
else
    echo "${#failed[@]} of $total files failed: ${failed[*]}"
    exit 1
fi
