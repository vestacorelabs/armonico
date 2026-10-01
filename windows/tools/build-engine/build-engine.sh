#!/usr/bin/env bash
# Builds engine/armonico-engine.zip: the lesson engine of the Linux version (lessons/ and the
# status screen from the armonico repository, as they are: the Windows switches are part of
# piano_game.py, off unless Armonico for Windows sets them) plus a private Python for Windows,
# so Armonico.exe can run the same engine without anything installed.
#
#   tools/build-engine/build-engine.sh [path to the armonico repo]
#   PY_ARCH=arm64 tools/build-engine/build-engine.sh              (Windows on ARM)
#
# Runs on Linux, macOS or WSL (bash, curl, unzip, zip, python3 with pip). The zip is
# embedded in Armonico.exe by the project file when it exists; without it the app builds and
# runs, only without lessons.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
APP="$(cd "$HERE/../.." && pwd)"
# ---- packaging: inside the armonico repository (windows/), the repository itself is the default
DEFAULT_REPO="$APP/../../vestacorelabs/armonico"
[ -f "$APP/../lessons/piano_game.py" ] && DEFAULT_REPO="$APP/.."
# ---- end packaging
REPO="$(cd "${1:-${ARMONICO_REPO:-$DEFAULT_REPO}}" && pwd)"

# The official "embeddable package" of CPython for Windows: the smallest complete runtime
# (python.exe, the DLL and the standard library as one zip), made for exactly this use.
# PY_ARCH is the one place the processor is named: python.org's suffix ("amd64"), which is
# also pip's platform tag after "win_". PY_SHA256 belongs to that file.
PY_VER=3.13.17
# ---- packaging: PY_ARCH=amd64 (default) or arm64, one hash per file. The libraries are pure
# Python, so only the runtime differs. amd64 keeps the old zip name; arm64 gets its own, which
# the project file embeds when publishing for win-arm64.
PY_ARCH="${PY_ARCH:-amd64}"
case "$PY_ARCH" in
    amd64) PY_SHA256=9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38
           ENGINE_ZIP=armonico-engine.zip ;;
    arm64) PY_SHA256=7b58787a047b400edbfcb539aa3cdb4e2ed77bf0f22cae42b7c01cedd7dd6614
           ENGINE_ZIP=armonico-engine-arm64.zip ;;
    *)     echo "PY_ARCH is amd64 or arm64, not $PY_ARCH" >&2; exit 2 ;;
esac
# ---- end packaging
PY_ZIP="python-$PY_VER-embed-$PY_ARCH.zip"
PY_URL="https://www.python.org/ftp/python/$PY_VER/$PY_ZIP"
PY_TAG=313

# Parts of the embeddable package the engine never imports (no sqlite, xml, asyncio,
# multiprocessing or sound), and pythonw.exe, since the app starts python.exe without a window.
# The Microsoft Visual C++ runtime DLLs are left out too: python.exe takes them from Windows
# (System32), where the installer puts Microsoft's own package when it is missing.
DROP="pythonw.exe python.cat winsound.pyd _sqlite3.pyd sqlite3.dll _multiprocessing.pyd
      _overlapped.pyd _asyncio.pyd _elementtree.pyd pyexpat.pyd
      vcruntime140.dll vcruntime140_1.dll"

CACHE="$HERE/cache"
OUT_DIR="$APP/engine"
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
mkdir -p "$CACHE" "$OUT_DIR"

echo "== Python $PY_VER (embeddable, $PY_ARCH)"
if [ ! -f "$CACHE/$PY_ZIP" ]; then
    curl -fsSL -o "$CACHE/$PY_ZIP.part" "$PY_URL"
    mv "$CACHE/$PY_ZIP.part" "$CACHE/$PY_ZIP"
fi
echo "$PY_SHA256  $CACHE/$PY_ZIP" | sha256sum -c --quiet -
mkdir -p "$STAGE/python"
unzip -q "$CACHE/$PY_ZIP" -d "$STAGE/python"
for f in $DROP; do rm -f "$STAGE/python/$f"; done
# The ._pth file is what makes this Python private: it fixes sys.path to these entries and
# ignores PYTHONPATH, PYTHONHOME and any Python the user installed.
printf 'python%s.zip\n.\nLib\\site-packages\n' "$PY_TAG" > "$STAGE/python/python$PY_TAG._pth"

echo "== Libraries (mido, paho-mqtt, packaging; pinned with hashes in requirements.txt)"
WHEELS="$CACHE/wheels-$PY_ARCH"
mkdir -p "$WHEELS"
python3 -m pip download --quiet --require-hashes -r "$REPO/requirements.txt" --dest "$WHEELS" \
    --only-binary=:all: --platform "win_$PY_ARCH" --python-version "$PY_TAG" --implementation cp
mkdir -p "$STAGE/python/Lib/site-packages"
for w in "$WHEELS"/*.whl; do unzip -q -o "$w" -d "$STAGE/python/Lib/site-packages"; done

echo "== Lesson engine from $REPO"
# an older repository has no Windows switches: the engine would try to open ALSA and never start
for need in MIDI_TRANSPORT LESSON_PROXIED LESSON_LOCAL_OPEN UPDATE_VIA; do
    grep -q "$need" "$REPO/lessons/piano_game.py" || { echo "$REPO is too old: lessons/piano_game.py has no $need" >&2; exit 1; }
done
grep -q "ARMONICO_WINDOWS" "$REPO/lessons/piano_topics.py" || { echo "$REPO is too old: lessons/piano_topics.py has no pianoWindows" >&2; exit 1; }
cp -r "$REPO/lessons" "$STAGE/lessons"
rm -rf "$STAGE/lessons/__pycache__"
mkdir -p "$STAGE/screen"
cp "$REPO/screen/piano-status.html" "$STAGE/screen/"
cp "$REPO/VERSION" "$STAGE/VERSION"
# the pictures the lesson screen draws (ART_DIR: the anime theme, Primo, the logos, the cities and the stars),
# without the device's own fonts, and the names of the songs that ship with the project (SYSTEM_SONGS)
mkdir -p "$STAGE/device/ui" "$STAGE/setup/music"
cp -r "$REPO/device/ui/data" "$STAGE/device/ui/data"
rm -rf "$STAGE/device/ui/data/fonts"
cp "$REPO"/setup/music/*.mid "$STAGE/setup/music/"

rm -f "$OUT_DIR/$ENGINE_ZIP"
(cd "$STAGE" && zip -q -r -9 -X "$OUT_DIR/$ENGINE_ZIP" python lessons screen device setup VERSION)
ls -l "$OUT_DIR/$ENGINE_ZIP"
