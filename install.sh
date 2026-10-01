#!/usr/bin/env bash
#
# install.sh - installer for Armonico
#
# Installs the MIDI bridge and the lesson engine on Debian or Ubuntu,
# runs them as systemd services under their own user, and opens a
# one-time setup screen in the browser to connect MQTT and the keyboard.
#
#   sudo ./install.sh
#       Install. The setup opens in the browser
#   sudo ./install.sh --cli
#       Install. The setup runs in the terminal
#   sudo ./install.sh --device
#       Install the Armonico Pi device as well. It finds
#       what it runs on: a Raspberry Pi (keys on GPIO,
#       the screen on DSI), a Linux container on Android
#       or a regular Linux machine (the screen as a
#       window: armonico screen)
#   sudo ./install.sh --reconfigure
#       Run the setup again, keep everything else
#   sudo ./install.sh --integrations
#       Refresh Home Assistant and the Telegram bot's
#       profile (with the kept tokens, or new ones)
#   sudo ./install.sh --connect
#       Armonico Pi: the external broker, Home Assistant
#       and Telegram, from a terminal over SSH
#   sudo ./install.sh --uninstall
#       Remove the program, the settings, the songs, the
#       progress and this folder (asks first; --yes skips the
#       question)
#   sudo ./install.sh --purge
#       The same, and the system packages, Mosquitto and
#       the retained messages on the broker (asks first;
#       --yes skips the question)
#
# Running it again on an installed machine updates the code and keeps
# the settings, the progress and the songs.

set -Eeuo pipefail

# ----------------------------------------------------------------------
# Names and paths. APP is the only line to change when renaming.
# ----------------------------------------------------------------------
APP="armonico"
APP_TITLE="Armonico"
REPO="vestacorelabs/armonico"          # GitHub owner/name, where updates come from

OPT_DIR="/opt/$APP"                 # code and the Python venv, owned by root
ETC_DIR="/etc/$APP"                 # settings, readable by root and the $APP group
VAR_DIR="/var/lib/$APP"             # progress and shortcuts, owned by the service user
SONGS_DIR="$VAR_DIR/songs"          # MIDI files
CONFIG="$ETC_DIR/config.env"
VENV="$OPT_DIR/venv"
SERVICE_USER="$APP"
SERVICES=("$APP-bridge" "$APP-lessons")
OPTIONAL_SERVICES=("$APP-recorder" "$APP-device" "$APP-screen")   # installed, started only when turned on
                                      # (armonico record on, install.sh --device)
UNIT_DIR="/etc/systemd/system"

SETUP_PORT=8098                     # the one-time setup screen
SETUP_TIMEOUT=900                   # an unused setup screen stops after 15 minutes
LESSON_UI_PORT=8099                 # the lesson screen, always on

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# alsa-utils: aconnect, amidi, aplaymidi, aseqdump. util-linux: flock, used by the bridge.
# unzip: opens the release archive when the program updates itself.
APT_PACKAGES=(alsa-utils mosquitto-clients util-linux curl unzip python3 python3-venv ca-certificates)
# paho-mqtt 2 is not packaged by every distribution, which is why a venv is used at all
PY_PACKAGES=("mido>=1.3" "python-rtmidi>=1.5" "paho-mqtt>=2.0,<3" "PyYAML>=6")
# Optional: mDNS, to find Home Assistant on the network. Everything works without it.
PY_OPTIONAL=("zeroconf>=0.130")
# needed only when python-rtmidi has no ready wheel for the CPU and has to be compiled
BUILD_PACKAGES=(build-essential python3-dev libasound2-dev pkg-config)

# The offline kit: every .deb the install used and the Python wheels, kept on the device so the full reset
# (device/full_reset.sh) can install again with no network. Outside /var/lib/$APP, which the reset deletes.
# --uninstall --purge removes it; the full reset keeps it (ARMONICO_FULL_RESET=yes).
KIT="${ARMONICO_OFFLINE_KIT:-/var/lib/$APP-offline}"
# ARMONICO_OFFLINE=yes: install from the kit, no network (set by the full reset when none answers)
if [ "${ARMONICO_OFFLINE:-}" = "yes" ]; then
    export PIP_NO_INDEX=1 PIP_FIND_LINKS="$KIT/wheels"
fi
# Raspberry Pi OS sets piwheels.org as pip's second index in /etc/pip.conf on every Pi, but piwheels has wheels for
# 32-bit only: on a 64-bit Pi (and a PC) every package was looked up there too, for nothing, and when piwheels was
# slow pip waited and printed "Retrying (Retry(total=4 ...))" in yellow, and the install looked stuck (18.12.2026).
# The variable takes the place of the file's line for this install's pip only; PyPI twice costs nothing
case "$(uname -m)" in
    x86_64|aarch64) export PIP_EXTRA_INDEX_URL="https://pypi.org/simple" ;;
esac
apt-get() {
    if [ "${ARMONICO_OFFLINE:-}" = "yes" ] && [ "${1:-}" = "update" ]; then
        return 0      # no lists to fetch; the kit's packages are installed by dpkg (kit_install_debs)
    fi
    command apt-get "$@"
}

# Files the installer copies. A missing one stops the install before anything changes.
REQUIRED_FILES=(
    CHANGELOG.md
    bridge/piano_bridge.sh
    bridge/shortcuts.conf.example
    lessons/piano_game.py
    lessons/piano_numbers.py
    lessons/piano_hands.py
    lessons/piano_learner.py
    lessons/piano_lang.py
    lessons/piano_topics.py
    lessons/fonts/heebo-hebrew.woff2
    lessons/fonts/heebo-latin.woff2
    lessons/fonts/heebo-latin-ext.woff2
    lessons/fonts/OFL.txt
    lessons/sounds/piano/A4.mp3
    lessons/sounds/piano/SOURCE.md
    setup/setup_web.py
    setup/find_ha.py
    setup/ha_setup.py
    setup/telegram_setup.py
    setup/bot-photo.jpg
    home-assistant/piano.yaml
    setup/install_music.py
    system/bridge.service
    system/lessons.service
    system/update.service
    system/update.path
    system/reset.service
    system/reset.path
    system/keyboard.path
    system/keyboard.service
    setup/keyboard_apply.sh
    bridge/piano_reset.sh
    system/recorder.service
    bridge/mqtt_recorder.py
    bridge/midi_seek.py
    setup/update.sh
    screen/piano-status.html
    setup/logo.ans
    cli/armonico.py
    VERSION
    bridge/piano_unstick.sh
    device/armonico_pi.py
    device/samples/C4.flac
    device/samples/SOURCE.md
    device/samples/gm/SOURCE.md
    device/samples/gm/drums/76.flac
    device/screen.py
    system/device.service
    system/screen.service
    system/device-mode.path
    system/device-mode.service
    device/diag.py
    device/fullcheck.py
    device/logs.py
    device/deepcheck.py
    device/powerloss.py
    device/soak.py
    system/boot-mark.service
    system/sampler.service
    system/sampler.timer
    system/device-fix.path
    system/device-fix.service
    device/backup.py
    device/backup_root.sh
    system/device-backup.path
    system/device-backup.service
    device/root_actions.py
    device/fan.py
    system/fan.service
    device/screen_rec.py
    device/ui/app.py
    device/ui/topics.py
    device/ui/threads.py
    system/device-request.path
    system/device-request.service
    device/report.sh
    device/pipewire/80-armonico.conf
    device/pipewire/80-armonico-wireplumber.conf
    device/pipewire/81-armonico-wireplumber-lowpower.conf
    device/pipewire/80-armonico-wifi.conf
    device/pipewire/80-armonico-pulse.conf
    device/greetd.toml
    device/session.sh
    device/window.sh
    device/full_reset.sh
    device/reset_screen.py
)

# What a person reads: 1.0.0 is written 1.0. Only a trailing zero goes, so 1.0.1 is shown whole
shown_version() { sed -E 's/^([0-9]+\.[0-9]+)\.0$/\1/' "$REPO_DIR/VERSION" 2>/dev/null; }

# ----------------------------------------------------------------------
# Output
# ----------------------------------------------------------------------
if [ -t 1 ]; then
    C_BLUE=$'\e[1;34m'; C_GREEN=$'\e[1;32m'; C_YELLOW=$'\e[1;33m'; C_RED=$'\e[1;31m'; C_OFF=$'\e[0m'
else
    C_BLUE=""; C_GREEN=""; C_YELLOW=""; C_RED=""; C_OFF=""
fi
# Messages wrap at the terminal's width on whole words, with the next lines
# indented under the text, so a long message never breaks in the middle of a word.
COLS=80
[ -t 1 ] && COLS="$(tput cols 2>/dev/null || echo 80)"
wrap() {            # wrap INDENT TEXT
    local w=$((COLS - $1 - 1))
    [ "$w" -lt 30 ] && w=30
    printf '%s\n' "$2" | fold -s -w "$w" | sed -e 's/ *$//' -e "2,\$ s/^/$(printf '%*s' "$1" '')/"
}
# The house beside the name, as on the lesson screen, drawn in 24-bit color. Many
# terminals that take 24-bit color still report TERM=xterm and 8 colors (PuTTY, and
# SSH from some clients), so any color terminal gets it. The Linux text console, a
# dumb or VT terminal, and a log file get the name alone.
# Below 64 columns the text goes under the drawing instead of beside it.
show_logo() {
    local art="$REPO_DIR/setup/logo.ans" colors lines i text=()
    colors="$(tput colors 2>/dev/null || echo 0)"
    if [ ! -t 1 ] || [ ! -r "$art" ] || [ "$COLS" -lt 32 ] || [ "${colors:-0}" -lt 8 ]; then
        colors=0
    fi
    case "${TERM:-dumb}" in linux|dumb|vt*|cons*) colors=0 ;; esac
    if [ "$colors" -eq 0 ]; then
        printf '%s%s%s %s\n' "$C_BLUE" "$APP_TITLE" "$C_OFF" "$(shown_version)"
        return 0
    fi
    text=("" "" "" "" ""
          $'\e[1;38;2;29;107;224m'"$APP_TITLE"$'\e[0m'
          $'\e[38;2;226;176;74m'"Your piano talks back"$'\e[0m'
          ""
          $'\e[2m'"Version $(shown_version)"$'\e[0m'
          $'\e[2m'"github.com/$REPO"$'\e[0m'
          ""
          $'\e[2m'"by "$'\e[0;38;2;168;212;240m'"Vesta Core Labs"$'\e[0m')
    mapfile -t lines < "$art"
    echo
    for i in "${!lines[@]}"; do
        if [ "$COLS" -ge 64 ] && [ -n "${text[$i]:-}" ]; then
            printf '  %s\e[34G%s\n' "${lines[$i]}" "${text[$i]}"
        else
            printf '  %s\n' "${lines[$i]}"
        fi
    done
    if [ "$COLS" -lt 64 ]; then
        echo
        for i in 5 6 8 9 11; do printf '  %s\n' "${text[$i]}"; done
    fi
}

step() { printf '\n%s==>%s %s\n' "$C_BLUE" "$C_OFF" "$(wrap 4 "$*")"; }
ok()   { printf '  %s✔%s %s\n' "$C_GREEN" "$C_OFF" "$(wrap 4 "$*")"; }
warn() { printf '  %s!%s %s\n' "$C_YELLOW" "$C_OFF" "$(wrap 4 "$*")"; }
die()  { printf '\n%s✘ %s%s\n' "$C_RED" "$(wrap 2 "$*")" "$C_OFF" >&2; exit 1; }
# Before a step that prints nothing for a while: it is working, not stuck
busy() {           # busy WHAT [HOW TO WATCH IT]
    local msg="$1 It prints nothing until it is done: it is working, not stuck."
    [ -n "${2:-}" ] && msg="$msg $2"
    printf '  %s…%s %s\n' "$C_BLUE" "$C_OFF" "$(wrap 4 "$msg")"
}
APT_WATCH="To watch it, in a second terminal: sudo tail -f /var/log/dpkg.log"

trap 'die "Stopped at line $LINENO: $BASH_COMMAND"' ERR

usage() {
    # the comment at the top of this file, down to its first line that is not a comment
    awk 'NR > 2 { if (!/^#/) exit; sub(/^# ?/, ""); print }' "${BASH_SOURCE[0]}"
    exit 0
}

# ----------------------------------------------------------------------
# Arguments
# ----------------------------------------------------------------------
MODE="web"
ACTION="install"
ASSUME_YES="no"
ADDON_RUN=""
DEVICE="no"
DEVICE_NAME="Armonico Pi"
for arg in "$@"; do
    case "$arg" in
        --cli)          MODE="cli" ;;
        --device)       DEVICE="yes" ;;
        --reconfigure)  ACTION="reconfigure" ;;
        --integrations) ACTION="integrations" ;;
        --addon=*)      ACTION="addon"; ADDON_RUN="${arg#--addon=}" ;;
        --connect)      ACTION="connect" ;;
        --uninstall)    ACTION="uninstall" ;;
        --purge)        ACTION="purge" ;;
        --yes)          ASSUME_YES="yes" ;;
        -h|--help)      usage ;;
        *)              die "Unknown option: $arg (see --help)" ;;
    esac
done
# A machine installed with --device stays one: an update, a --reconfigure and the screen's
# "Install" run without the flag, and find it here
DEVICE_STATE="$ETC_DIR/device"
[ -f "$DEVICE_STATE" ] && DEVICE="yes"
# What --device runs on, found here and never asked:
#   pi       a Raspberry Pi: the Armonico Pi itself, keys and buttons on GPIO, the screen on DSI
#   android  a Linux container on an Android phone (Droidspaces and the like): the kernel is Android's,
#            so its boot line (or bootconfig) carries androidboot. settings, and the binder device is there
#   linux    any other Linux machine, a PC or a virtual machine
# The two that are not a Pi get no GPIO and no boot settings, and the screen opens as a window
# (armonico screen). ARMONICO_DEVICE_KIND=pi|android|linux overrides what is found.
detect_device_kind() {
    case "${ARMONICO_DEVICE_KIND:-}" in pi|android|linux) echo "$ARMONICO_DEVICE_KIND"; return 0 ;; esac
    if grep -qs "Raspberry Pi" /proc/device-tree/model; then echo pi; return 0; fi
    if grep -qs "androidboot\." /proc/cmdline /proc/bootconfig || [ -e /dev/binder ] || [ -e /dev/binderfs ] \
        || [ -e /system/build.prop ]; then
        echo android; return 0
    fi
    echo linux
}
DEVICE_KIND=""
[ "$DEVICE" = "yes" ] && DEVICE_KIND="$(detect_device_kind)"
# Where the screen goes:
#   kms     straight on the machine's own screen at boot, with no desktop (greetd and $APP-screen): the Pi, and
#           a Linux machine with no desktop (a Lite or server install), on the screen connected to it
#   window  a window, opened with 'armonico screen': a Linux machine with a desktop, and a container on
#           Android, which has no screen of its own to draw on (Termux:X11 or an RDP desktop instead)
has_desktop() {
    # greetd is this program's own screen login (a machine with no desktop): Debian's package makes it
    # the display-manager, so a second run took the machine for a desktop and switched the screen to a
    # window. The full reset with no network then needed packages the offline kit never had, and stopped.
    local dm
    dm="$(basename "$(readlink -f /etc/systemd/system/display-manager.service 2>/dev/null)" 2>/dev/null)"
    [ "$dm" != "greetd.service" ] && systemctl is-enabled --quiet display-manager.service 2>/dev/null && return 0
    # graphical.target alone says nothing: Debian makes it the default also on a server with no desktop.
    # A desktop session that can be started is the sign
    [ "$(systemctl get-default 2>/dev/null)" = graphical.target ] \
        && { compgen -G "/usr/share/xsessions/*.desktop" >/dev/null || compgen -G "/usr/share/wayland-sessions/*.desktop" >/dev/null; }
}
DEVICE_SCREEN=""
if [ "$DEVICE" = "yes" ]; then
    case "$DEVICE_KIND" in
        pi)      DEVICE_SCREEN="kms" ;;
        android) DEVICE_SCREEN="window" ;;
        *)       if has_desktop; then DEVICE_SCREEN="window"; else DEVICE_SCREEN="kms"; fi ;;
    esac
fi
# The root of every MQTT topic (lessons/piano_topics.py): piano/ here, pianoDevice/ on the Armonico Pi, so the
# two are two pianos on one broker. HA_UID starts the ids of the sensors each one announces to Home Assistant.
if [ "$DEVICE" = "yes" ]; then TOPICS="pianoDevice"; HA_UID="armonico_pi_"; else TOPICS="piano"; HA_UID="piano_"; fi
# a --purge after an --uninstall of the Armonico Pi: only the broker's login is left, and it says whose it was
if [ "$DEVICE" != "yes" ] && grep -qs "^DEVICE='yes'" "$ETC_DIR/broker.env"; then TOPICS="pianoDevice"; HA_UID="armonico_pi_"; fi
export DEVICE          # the setup programs started from here (ha_setup.py, telegram_setup.py) read it

# ----------------------------------------------------------------------
# Checks
# ----------------------------------------------------------------------
require_root() {
    [ "$(id -u)" -eq 0 ] || die "Run as root: sudo $0 $*"
}

check_os() {
    # Termux runs Debian-like packages on Android, but has no systemd and no access to USB MIDI
    if [ -n "${TERMUX_VERSION:-}" ] || [ -d /data/data/com.termux ]; then
        die "Termux on Android is not supported: Android gives apps no access to the ALSA MIDI devices, and there is no systemd. See docs/installation.md"
    fi
    [ -r /etc/os-release ] || die "Cannot identify the system: /etc/os-release is missing"
    # shellcheck source=/dev/null
    . /etc/os-release
    case " ${ID:-} ${ID_LIKE:-} " in
        *" debian "*|*" ubuntu "*) ok "System: ${PRETTY_NAME:-$ID}" ;;
        *) die "Supported systems are Debian, Ubuntu and their derivatives. Found: ${PRETTY_NAME:-unknown}" ;;
    esac
    # Debian 11 and Raspberry Pi OS Bullseye: no security updates since 31 August 2026, and not tested here
    if [ "${VERSION_CODENAME:-}" = "bullseye" ]; then
        warn "Debian 11 (bullseye) reached its end of life on 31 August 2026 and gets no security updates. The install goes on, untested; Debian 12 or newer is better"
    fi
    command -v systemctl >/dev/null || die "systemd is required"
    [ -d /run/systemd/system ] || die "systemd is installed but not running (a container or chroot?)"
}

# Nothing in the code depends on the CPU: the scripts are bash and Python, and apt
# and pip pick the right build for the machine. The one exception is python-rtmidi,
# which has ready-made packages for 64-bit PCs and 64-bit ARM. On 32-bit ARM
# (Raspberry Pi OS 32-bit, Pi Zero, Pi 1 to 3) Raspberry Pi OS usually gets one from
# piwheels; anywhere else it is compiled, which build_venv handles.
check_platform() {
    local arch mem_mb free_mb
    arch="$(dpkg --print-architecture 2>/dev/null || uname -m)"
    case "$arch" in
        amd64|arm64)  ok "CPU: $arch" ;;
        armhf|armel|i386)
                      ok "CPU: $arch (32-bit: one Python package may have to be compiled, a few minutes)" ;;
        *)            warn "CPU: $arch is untested. The install continues and compiles what it has to" ;;
    esac
    mem_mb=$(awk '/MemTotal/ {print int($2 / 1024)}' /proc/meminfo)
    if [ "${mem_mb:-0}" -lt 400 ]; then
        warn "Memory: ${mem_mb} MB. Compiling on so little memory can fail; a swap file helps"
    else
        ok "Memory: ${mem_mb} MB"
    fi
    free_mb=$(df -Pm / | awk 'NR == 2 {print $4}')
    [ "${free_mb:-0}" -ge 300 ] || die "Only ${free_mb} MB free on /. At least 300 MB are needed (about 100 MB stay in use)"
    ok "Free space: ${free_mb} MB"
}

check_repo() {
    local f missing=0
    for f in "${REQUIRED_FILES[@]}"; do
        if [ ! -f "$REPO_DIR/$f" ]; then
            warn "Missing: $f"
            missing=1
        fi
    done
    [ "$missing" -eq 0 ] || die "The repository is incomplete. Clone it again and rerun the installer."
    ok "Repository files found"
}

check_python() {
    python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' \
        || die "Python 3.8 or newer is required, found $(python3 -V 2>&1)"
    ok "$(python3 -V)"
}

# ----------------------------------------------------------------------
# Packages this program added. Each install run compares the installed packages
# before and after and adds the new ones to a list, dependencies included, so
# --purge removes those and nothing that was on the machine before.
# ----------------------------------------------------------------------
PKG_LIST="$ETC_DIR/installed-packages"
PKG_KEEP=(curl ca-certificates)     # stay even when this program brought them: other tools expect curl
PKG_BEFORE=""

installed_packages() {
    dpkg-query -W -f='${db:Status-Abbrev} ${binary:Package}\n' 2>/dev/null \
        | awk '$1 == "ii" {print $2}' | LC_ALL=C sort -u
}

snapshot_packages() {
    PKG_BEFORE="$(mktemp)"
    installed_packages > "$PKG_BEFORE"
}

# runs from the EXIT trap as well, so packages added by a run that stopped halfway are listed too
record_packages() {
    [ -n "$PKG_BEFORE" ] && [ -f "$PKG_BEFORE" ] || return 0
    if [ -d "$ETC_DIR" ]; then
        { cat "$PKG_LIST" 2>/dev/null || true; LC_ALL=C comm -13 "$PKG_BEFORE" <(installed_packages); } \
            | LC_ALL=C sort -u > "$PKG_LIST.tmp"
        chmod 600 "$PKG_LIST.tmp"
        mv -f "$PKG_LIST.tmp" "$PKG_LIST"
    fi
    rm -f "$PKG_BEFORE"
    PKG_BEFORE=""
}

# ----------------------------------------------------------------------
# Install steps
# ----------------------------------------------------------------------
# True when the kit holds packages and wheels.
kit_ready() {
    compgen -G "$KIT/debs/*.deb" >/dev/null && compgen -G "$KIT/wheels/*" >/dev/null
}
# The offline install's system packages: every .deb of the kit at once, so dpkg orders them itself. A newer
# package already on the system stays (--refuse-downgrade).
kit_install_debs() {
    kit_ready || die "The offline kit in $KIT is missing or empty. Run again with a network connection."
    busy "Installing the system packages from the offline kit."
    DEBIAN_FRONTEND=noninteractive dpkg -i --skip-same-version --refuse-downgrade "$KIT"/debs/*.deb >/dev/null 2>&1 \
        || DEBIAN_FRONTEND=noninteractive dpkg --configure -a >/dev/null 2>&1 \
        || warn "Some packages of the offline kit did not install"
    ok "System packages from the offline kit"
}
# Keeps the .deb files apt downloaded for this install (about 150 MB, before apt-get clean takes them) for the
# offline install. Never stops the install: without a kit the full reset needs a network, as before.
kit_build_debs() {
    [ "${ARMONICO_OFFLINE:-}" = "yes" ] && return 0
    local f n last_n=""
    mkdir -p "$KIT/debs" "$KIT/wheels" || return 0
    chmod 700 "$KIT"
    if compgen -G "/var/cache/apt/archives/*.deb" >/dev/null; then
        cp -f /var/cache/apt/archives/*.deb "$KIT/debs/" 2>/dev/null || true
    fi
    # On a device that was installed before (an update), apt's cache is empty: the packages this program added
    # (the list kept by --purge, and what this run added) that the kit lacks are downloaded into it now
    local pkg missing=()
    while read -r pkg; do
        [[ "$pkg" =~ ^[a-z0-9][a-z0-9+.:-]*$ ]] || continue
        compgen -G "$KIT/debs/${pkg%%:*}_*.deb" >/dev/null || missing+=("$pkg")
    done < <({ cat "$PKG_LIST" 2>/dev/null || true; [ -n "${PKG_BEFORE:-}" ] && [ -f "$PKG_BEFORE" ] \
               && LC_ALL=C comm -13 "$PKG_BEFORE" <(installed_packages); } | LC_ALL=C sort -u)
    if [ "${#missing[@]}" -gt 0 ]; then
        apt-get install -y -qq --download-only --reinstall --no-install-recommends \
            -o Dir::Cache::archives="$KIT/debs" "${missing[@]}" >/dev/null 2>&1 \
            || warn "Some packages were not kept for the offline reset (no network?)"
    fi
    # one file per package: the newest (names are package_version_arch.deb)
    while read -r f; do
        n="${f%%_*}"
        if [ "$n" = "$last_n" ]; then rm -f "$KIT/debs/$f"; else last_n="$n"; fi
    done < <(cd "$KIT/debs" && ls -t -- *.deb 2>/dev/null | LC_ALL=C sort -t_ -k1,1 -s)
}
# The Python wheels of both environments, for the same offline install.
kit_build_wheels() {
    [ "${ARMONICO_OFFLINE:-}" = "yes" ] && return 0
    mkdir -p "$KIT/wheels" || return 0
    local venv py pkg failed=() log="$KIT/wheels.log"
    : > "$log"
    for venv in "$VENV" "$DEVICE_VENV"; do
        [ -x "$venv/bin/pip" ] || continue
        py=("${PY_PACKAGES[@]}" "${PY_OPTIONAL[@]}")
        [ "$venv" = "$DEVICE_VENV" ] && py=("${DEVICE_PY[@]}")
        # python-rtmidi from the system (python3-rtmidi, kept with the .deb files) needs no wheel: building one
        # would need the compiler, which a device that took the system's package never installed
        if [ "$venv" = "$VENV" ] && "$venv/bin/python" -c \
            'import rtmidi, sys; sys.exit(0 if rtmidi.__file__.startswith("/usr/lib/python3/") else 1)' 2>/dev/null; then
            py=("${py[@]/python-rtmidi*/}")
            local keep=() p
            for p in "${py[@]}"; do [ -n "$p" ] && keep+=("$p"); done
            py=("${keep[@]}")
        fi
        # Wheels, never source: python-rtmidi has no ready wheel for the Pi's CPU and Python (3.13 on aarch64), so
        # "pip download" failed on it (or brought its source, which an install with no network cannot build), and
        # the whole list was dropped. "pip wheel" downloads the ready wheels and builds the rest into one, with
        # the build tools this install added; one at a time when the list fails, and only what still fails is named.
        "$venv/bin/pip" wheel -q -w "$KIT/wheels" "${py[@]}" >>"$log" 2>&1 && continue
        for pkg in "${py[@]}"; do
            "$venv/bin/pip" wheel -q -w "$KIT/wheels" "$pkg" >>"$log" 2>&1 || failed+=("$pkg")
        done
    done
    if [ "${#failed[@]}" -gt 0 ]; then
        warn "Not kept for the offline reset: ${failed[*]} (pip's answer in $log)"
    fi
    date '+%F %T' > "$KIT/stamp"
    if kit_ready; then
        ok "Offline kit kept: $(du -sh "$KIT" 2>/dev/null | cut -f1) in $KIT, so the full reset needs no network"
    else
        warn "The offline kit is not complete: the full reset needs a network until the next install with one"
    fi
}

# ----------------------------------------------------------------------
# Install steps
# ----------------------------------------------------------------------
# The two packages the music needs come first, so the keyboard can already
# play while everything else installs.
early_packages() {
    step "Keyboard check"
    export DEBIAN_FRONTEND=noninteractive
    if [ "${ARMONICO_OFFLINE:-}" = "yes" ]; then
        kit_install_debs
    fi
    busy "Updating the package lists and installing alsa-utils and python3."
    apt-get update -qq
    apt-get install -y -qq --no-install-recommends alsa-utils python3 >/dev/null
    ok "alsa-utils, python3"
}

install_packages() {
    step "System packages"
    busy "Installing ${#APT_PACKAGES[@]} system packages, which can take several minutes." "$APT_WATCH"
    apt-get install -y -qq --no-install-recommends "${APT_PACKAGES[@]}" >/dev/null
    ok "${APT_PACKAGES[*]}"
}

# The whole system brought up to date at every install and update, right after the lists early_packages refreshed
# and before the program's own packages, which are then installed against it. full-upgrade, as Raspberry Pi's
# documentation advises: it also takes the new or changed dependencies an upgrade alone leaves behind. Nothing is
# asked: a changed config file of the system keeps the one on the machine (confold). Not offline, and not with
# ARMONICO_NO_UPGRADE=yes. A failure only warns: the install goes on with what is there.
SYSTEM_REBOOT="no"
system_upgrade() {
    [ "${ARMONICO_OFFLINE:-}" = "yes" ] || [ "${ARMONICO_NO_UPGRADE:-}" = "yes" ] && return 0
    step "System update"
    busy "Updating the system's packages (apt-get full-upgrade), which can take several minutes." "$APT_WATCH"
    local before
    before="$(date +%s)"
    if apt-get -y -qq -o DPkg::Lock::Timeout=60 -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold \
            full-upgrade >/dev/null 2>&1; then
        ok "The system's packages are up to date"
    else
        warn "The system's packages were not all updated (apt-get full-upgrade failed). By hand: sudo apt update && sudo apt full-upgrade"
    fi
    # a new kernel needs a restart: Debian's marker, or a kernel's modules folder written just now
    if [ -e /run/reboot-required ] || [ -n "$(find /lib/modules -mindepth 1 -maxdepth 1 -newermt "@$before" 2>/dev/null)" ]; then
        SYSTEM_REBOOT="yes"
        DEVICE_REBOOT="yes"
    fi
}

# ----------------------------------------------------------------------
# Music while installing. Optional, offered only when someone is at the
# terminal and a keyboard is connected. Playing proves the output works,
# and any key pressed stops it, which proves the input works too.
# ----------------------------------------------------------------------
MUSIC_PID=""
MUSIC_PORT=""
MUSIC_END="stop"            # stop: cut it when the install is done. finish: let the piece end.
MUSIC_PY="$REPO_DIR/setup/install_music.py"

start_music() {
    [ -t 0 ] && [ -t 1 ] || return 0
    [ "$DEVICE" = "yes" ] && return 0     # Armonico Pi: its keys are on GPIO, there is no USB keyboard to look for
    # Offered on the first install only: an update asks nothing, so "sudo ./install.sh && reboot" goes on to its end
    [ -f "$CONFIG" ] && return 0
    local found name answer
    found="$(python3 "$MUSIC_PY" detect 2>/dev/null)" || {
        warn "No MIDI keyboard found yet. That is fine, the setup looks for it again later."
        return 0
    }
    MUSIC_PORT="${found%%$'\t'*}"
    name="${found#*$'\t'}"
    ok "Keyboard found: $name ($MUSIC_PORT)"
    read -r -p "  Play some classical music on it while the rest installs? [Y/n] " answer
    case "${answer,,}" in n|no) return 0 ;; esac
    read -r -p "  When the install is done: stop right away, or let the piece finish? [S/f] " answer
    case "${answer,,}" in f|finish) MUSIC_END="finish" ;; esac
    echo "  Press any key on the keyboard to stop the music at any time."
    python3 "$MUSIC_PY" play "$MUSIC_PORT" &
    MUSIC_PID=$!
}

stop_music() {
    [ -n "$MUSIC_PORT" ] && [ -n "$MUSIC_PID" ] || return 0
    local rc=0
    if kill -0 "$MUSIC_PID" 2>/dev/null; then
        if [ "$MUSIC_END" = "finish" ]; then
            echo "  ♪ Letting the piece finish..."
            kill -USR1 "$MUSIC_PID" 2>/dev/null || true
        else
            kill -TERM "$MUSIC_PID" 2>/dev/null || true
        fi
    fi
    wait "$MUSIC_PID" 2>/dev/null || rc=$?
    MUSIC_PID=""
    # the closing flourish, unless the music never managed to play at all
    if [ "$rc" -ne 1 ]; then
        python3 "$MUSIC_PY" finale "$MUSIC_PORT" 2>/dev/null || true
    fi
}

# on errors and Ctrl+C: silence the keyboard, never leave it playing on its own
# The services --reconfigure stopped, while its setup has not finished. Emptied once it has.
RESTORE_SERVICES=()
cleanup() {
    if [ -n "$MUSIC_PID" ] && kill -0 "$MUSIC_PID" 2>/dev/null; then
        kill -TERM "$MUSIC_PID" 2>/dev/null || true
        wait "$MUSIC_PID" 2>/dev/null || true
    fi
    if [ "${#RESTORE_SERVICES[@]}" -gt 0 ]; then
        systemctl start "${RESTORE_SERVICES[@]}" 2>/dev/null || true
        warn "The setup did not finish, so the settings are as they were. Started again: ${RESTORE_SERVICES[*]}"
        RESTORE_SERVICES=()
    fi
    record_packages
}
trap cleanup EXIT

# The ALSA sequencer is what aconnect and aseqdump talk to. Minimal and
# virtual systems often ship without it loaded, and then no keyboard shows up.
enable_sequencer() {
    if [ ! -e /dev/snd/seq ]; then
        modprobe snd-seq 2>/dev/null || true
    fi
    if [ -e /dev/snd/seq ]; then
        echo "snd-seq" > "/etc/modules-load.d/$APP.conf"
        ok "ALSA sequencer is available"
        # Without the usual udev rule (minimal and virtual systems) the node belongs to root, and the
        # services and the setup screen, which run as a user of the audio group, cannot open it.
        if [ "$(stat -c %G /dev/snd/seq 2>/dev/null)" != "audio" ]; then
            printf 'SUBSYSTEM=="sound", KERNEL=="seq", GROUP="audio", MODE="0660"\n' > "/etc/udev/rules.d/60-$APP-seq.rules"
            udevadm control --reload 2>/dev/null || true
            udevadm trigger --subsystem-match=sound 2>/dev/null || true
            # the rule applies at the next device event: the node is set right now as well
            chgrp audio /dev/snd/seq 2>/dev/null && chmod 660 /dev/snd/seq 2>/dev/null || true
            if [ "$(stat -c %G /dev/snd/seq 2>/dev/null)" = "audio" ]; then
                ok "/dev/snd/seq now belongs to the audio group, so the services can open it"
            else
                warn "/dev/snd/seq is not in the audio group. By hand: sudo chgrp audio /dev/snd/seq && sudo chmod 660 /dev/snd/seq"
            fi
        fi
    else
        warn "The ALSA sequencer is not available. A USB MIDI keyboard will not be seen until it is."
    fi
}

# What the installer changed in the system outside its own folders, so --uninstall and --purge undo
# that and nothing else: the groups it added a person to, the pip cache when it made it, and on the
# Armonico Pi the user units it enabled for everyone, greetd's state and the saved ALSA levels.
# Each is written as it is changed, with the state from before. A machine installed before this
# list existed has none of it, and nothing is undone there.
CHANGES="$ETC_DIR/system-changes"
change_get() { sed -n "s/^$1='\(.*\)'\$/\1/p" "$CHANGES" 2>/dev/null || true; }     # every value of KEY
change_add() {          # change_add KEY VALUE [once]: once leaves a KEY that is there already as it is
    no_quote "$2" || return 0
    if [ "${3:-}" = "once" ] && grep -q "^$1=" "$CHANGES" 2>/dev/null; then return 0; fi
    grep -qxF "$1='$2'" "$CHANGES" 2>/dev/null && return 0
    [ -d "$ETC_DIR" ] || install -d -m 750 -o root -g "$SERVICE_USER" "$ETC_DIR"
    ( umask 077; printf "%s='%s'\n" "$1" "$2" >> "$CHANGES" )
}

# A system user with no login and no password. Membership in the audio
# group is what gives it access to /dev/snd, so the services never run as root.
NEW_GROUPS="no"
create_user() {
    step "Service user"
    if id "$SERVICE_USER" >/dev/null 2>&1; then
        usermod -aG audio "$SERVICE_USER"
        ok "$SERVICE_USER exists"
    else
        useradd --system --home-dir "$VAR_DIR" --no-create-home \
                --shell /usr/sbin/nologin --groups audio "$SERVICE_USER"
        ok "$SERVICE_USER created"
    fi
    # the person who ran sudo may use the armonico command without sudo, after logging in again:
    # the armonico group reads the settings, and adm / systemd-journal read the service logs
    if [ -n "${SUDO_USER:-}" ] && [ "$SUDO_USER" != "root" ]; then
        local g added=""
        for g in "$SERVICE_USER" adm systemd-journal; do
            getent group "$g" >/dev/null 2>&1 || continue
            if ! grep -qw -- "$g" < <(id -nG "$SUDO_USER"); then
                if usermod -aG "$g" "$SUDO_USER"; then added="$added $g"; change_add GROUP_ADDED "$SUDO_USER:$g"; fi
            fi
        done
        if [ -n "$added" ]; then
            NEW_GROUPS="yes"
            ok "$SUDO_USER added to the groups:$added"
        fi
    fi
}

# Folders of the service user, made or set right as root. Inside the data folder every name belongs
# to that user, so one can be a link it made: install -d sets the owner and mode of whatever a link
# points at (a link to /etc gave /etc to the service user). A link is replaced by a real folder
# (what it pointed at is left as it is), and nothing is set through one.
user_dirs() {       # user_dirs DIR...
    local d
    for d in "$@"; do
        # a link whose folder only root can write to was put there by the machine's admin (the data
        # moved to another disk with ln -s): it is kept and followed. Only a link in a folder the
        # service user owns can have been planted, and that one is replaced.
        if [ -L "$d" ] && [ "$(stat -c %u "$(dirname "$d")" 2>/dev/null)" = "0" ] && [ "$(stat -c %u "$d" 2>/dev/null)" = "0" ]; then
            install -d -m 750 -o "$SERVICE_USER" -g "$SERVICE_USER" "$(readlink -f "$d")"
            continue
        fi
        if [ -L "$d" ]; then
            warn "$d was a link (to $(readlink "$d")), not a folder. It is replaced by a folder; what it pointed at is left as it is"
            rm -f "$d"
        fi
        install -d -m 750 -o "$SERVICE_USER" -g "$SERVICE_USER" "$d"
    done
}

create_dirs() {
    install -d -m 755 -o root -g root "$OPT_DIR"
    # the group may read the settings, so its members run the armonico command without sudo
    install -d -m 750 -o root -g "$SERVICE_USER" "$ETC_DIR"
    if [ -f "$CONFIG" ]; then chown "root:$SERVICE_USER" "$CONFIG"; chmod 640 "$CONFIG"; fi
    # checks/: the deep check's history (the sampler, as the service user) and its reports. Made here, so a
    # first `sudo armonico check` does not leave it to root, where the history could not be written
    user_dirs "$VAR_DIR" "$VAR_DIR/checks" "$SONGS_DIR"
}

# Where the project was unpacked, kept so that --uninstall and --purge can remove that folder
# even when they run from /opt (the armonico command). Not recorded by an update, which runs
# from a temporary folder, or by a run that has no terminal.
record_source_dir() {
    [ "$REPO_DIR" != "$OPT_DIR" ] && [ -t 0 ] && [ -d "$ETC_DIR" ] || return 0
    case "$REPO_DIR" in /tmp/*|/var/tmp/*) return 0 ;; esac
    ( umask 077; printf '%s\n' "$REPO_DIR" > "$ETC_DIR/source_dir" )
}

install_files() {
    step "Program files"
    local d
    record_source_dir
    # system/ and install.sh come along, so the armonico command can run the setup
    # again and remove the program without a copy of the repository
    for d in bridge lessons setup system cli screen home-assistant device; do
        rm -rf "${OPT_DIR:?}/$d"
        cp -R "$REPO_DIR/$d" "$OPT_DIR/$d"
    done
    install -m 755 "$REPO_DIR/install.sh" "$OPT_DIR/install.sh"
    # private/: the add-ons (lessons/piano_addons.py, 18.12.2026), never in git or in a release. Copied when this copy
    # has it (without their tests and their dev/ folder, the material they were made from), and the installed one kept
    # as it is when it has none: an update unpacks a release
    if [ -d "$REPO_DIR/private" ] && [ "$REPO_DIR" != "$OPT_DIR" ]; then
        rm -rf "${OPT_DIR:?}/private"
        cp -R "$REPO_DIR/private" "$OPT_DIR/private"
        rm -rf "$OPT_DIR"/private/*/tests "$OPT_DIR"/private/*/dev
    fi
    if [ -d "$OPT_DIR/private" ]; then
        # root's and written by root alone: the device's root actions load from it (piano_addons._safe)
        chown -R root:root "$OPT_DIR/private"
        find "$OPT_DIR/private" -type d -exec chmod 755 {} +
        find "$OPT_DIR/private" -type f -exec chmod 644 {} +
    fi
    chown -R root:root "$OPT_DIR/bridge" "$OPT_DIR/lessons" "$OPT_DIR/setup" "$OPT_DIR/system" "$OPT_DIR/cli" "$OPT_DIR/screen" "$OPT_DIR/home-assistant" "$OPT_DIR/device"
    find "$OPT_DIR/bridge" "$OPT_DIR/lessons" "$OPT_DIR/setup" "$OPT_DIR/system" "$OPT_DIR/cli" "$OPT_DIR/home-assistant" "$OPT_DIR/device" -type f -exec chmod 644 {} +
    chmod 755 "$OPT_DIR/bridge/piano_bridge.sh" "$OPT_DIR/bridge/piano_unstick.sh" "$OPT_DIR/bridge/piano_reset.sh" "$OPT_DIR/setup/update.sh" "$OPT_DIR/setup/keyboard_apply.sh" "$OPT_DIR/bridge/mqtt_recorder.py" "$OPT_DIR/bridge/midi_seek.py"
    # The code is root's, and the services run as $SERVICE_USER: Python cannot write its compiled copy (__pycache__)
    # there, so each start compiled every module again (the screen's are the largest: seconds of a Pi 3's processor
    # at every boot and restart). Compiled once here, readable by all; a module changed later is compiled again here
    find "$OPT_DIR" -path "$OPT_DIR/venv" -prune -o -path "$OPT_DIR/device-venv" -prune -o \
        -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
    if (umask 022; python3 -m compileall -q -j 0 -x '/tests?/' "$OPT_DIR/bridge" "$OPT_DIR/lessons" "$OPT_DIR/setup" \
            "$OPT_DIR/cli" "$OPT_DIR/device" >/dev/null 2>&1); then
        ok "Python code compiled once (no compiling at each start)"
    else
        warn "Python code not compiled ahead: it still runs, compiled at each start"
    fi
    printf '#!/bin/sh\nexec %s/venv/bin/python %s/cli/armonico.py "$@"\n' "$OPT_DIR" "$OPT_DIR" > "/usr/local/bin/$APP"
    chmod 755 "/usr/local/bin/$APP"
    install -m 644 "$REPO_DIR/VERSION" "$OPT_DIR/VERSION"
    install -m 644 "$REPO_DIR/CHANGELOG.md" "$OPT_DIR/CHANGELOG.md"
    printf '%s\n' "$REPO" > "$OPT_DIR/REPO"
    ok "Code copied to $OPT_DIR (version $(shown_version))"

    # the shortcuts file belongs to the user: created once, never overwritten.
    # No shortcuts are shipped, so this only seeds an empty file with the format notes.
    if [ ! -f "$VAR_DIR/shortcuts.conf" ]; then
        install -m 640 -o "$SERVICE_USER" -g "$SERVICE_USER" \
            "$REPO_DIR/bridge/shortcuts.conf.example" "$VAR_DIR/shortcuts.conf"
        ok "Empty shortcuts file created in $VAR_DIR/shortcuts.conf"
    else
        ok "Existing shortcuts kept"
    fi

    # the installer's music doubles as the first songs, so there is something to
    # play right away. A song already there with the same name is never replaced.
    # A built-in song of an earlier install that nobody changed is brought up to date: the five classical songs
    # were single-voice excerpts and are now the editions' own files, with the left hand on a track of its own
    # (the band of a lesson and of the game), and two songs were taken out. Told by the file's checksum, so a
    # song of the same name that a player put there, or changed, is never touched.
    local f added=0 old sum
    for old in "eaae3b984453c6bce185ae126e6872d6fb7e171e9baeb8742abd7e7a814b59a1 eine_kleine_nachtmusik.mid" \
               "241994340db4b34f39d1e57b9ebaa4e0c0510a678b9794d7f01187a002636878 fur_elise.mid" \
               "8ef79859655b99e13aff79940388411563e3e2b01dc0a3f0dbebc07a5632c16e minuet_in_g.mid" \
               "1dba72398b0b42aabaf723434ed5c555c2a343bde4d039825c3e28f422ea77ad ode_to_joy.mid" \
               "24d568e821487c7d5d6bd22a2c04b81a282c88fba0e4d7b58b744df92ec11f9b rondo_alla_turca.mid" \
               "b2b2c7e00bfaf87f0ada42284c7bd300982b1ef4c7dbf593a8e485b1a3838e0d prelude_in_c.mid" \
               "12c91f6bb133a4482f044c53b25e8293a2c5252c2f064e8b049e636b933af472 au_clair_de_la_lune.mid"; do
        f="$SONGS_DIR/${old#* }"
        [ -f "$f" ] && [ ! -L "$f" ] || continue
        sum=$(sha256sum "$f" 2>/dev/null | cut -d' ' -f1)
        [ "$sum" = "${old%% *}" ] && rm -f "$f"
    done
    for f in "$REPO_DIR"/setup/music/*.mid; do
        [ -f "$f" ] || continue                      # no songs in the folder: the pattern itself
        [ -e "$SONGS_DIR/$(basename "$f")" ] && continue
        # a built-in song deleted on the device (or the lesson screen) stays deleted
        grep -qxF "$(basename "$f")" "$VAR_DIR/songs_removed.txt" 2>/dev/null && continue
        install -m 640 -o "$SERVICE_USER" -g "$SERVICE_USER" "$f" "$SONGS_DIR/"
        added=$((added + 1))
    done
    [ "$added" -gt 0 ] && ok "$added songs added to $SONGS_DIR"
    return 0
}

# Everything here is bash and pure Python, the same on every CPU. The one exception is
# python-rtmidi, which has compiled code. Where a ready-made package exists for this CPU
# and Python version it is downloaded; everywhere else it is compiled once, here.
#   x86_64 and aarch64 (64-bit Raspberry Pi OS): ready-made up to Python 3.12 on PyPI
#   armv7l and armv6l (32-bit Raspberry Pi OS): ready-made on piwheels.org
#   anything else, or a newer Python: compiled
build_venv() {
    step "Python environment"
    local arch pyver pip_extra=() need_build=0
    arch="$(uname -m)"
    pyver="$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
    case "$arch" in
        x86_64|aarch64)
            python3 -c 'import sys; sys.exit(0 if sys.version_info < (3, 13) else 1)' || need_build=1 ;;
        armv7l|armv6l)
            pip_extra=(--extra-index-url https://www.piwheels.org/simple) ;;
        *)
            need_build=1 ;;
    esac
    ok "CPU $arch, Python $pyver"
    # No ready-made python-rtmidi on PyPI for this Python (3.13 on Raspberry Pi OS trixie): the system's
    # own package is taken when the distribution has one (python3-rtmidi, 1.5.8 on Debian trixie), and the
    # venv sees it. Compiling it took minutes on a Pi and needed the build tools; it stays the fallback.
    local system_rtmidi=0
    if [ "$need_build" -eq 1 ] && apt-cache show python3-rtmidi >/dev/null 2>&1 \
        && apt-get install -y -qq --no-install-recommends python3-rtmidi >/dev/null 2>&1 \
        && python3 -c 'import rtmidi' 2>/dev/null; then
        system_rtmidi=1
        ok "python-rtmidi from the system (python3-rtmidi), nothing to compile"
        if [ -f "$VENV/pyvenv.cfg" ] && grep -q '^include-system-site-packages *= *false' "$VENV/pyvenv.cfg"; then
            rm -rf "${VENV:?}"                   # made before: it could not see the system's package
        fi
    elif [ "$need_build" -eq 1 ]; then
        warn "No ready-made python-rtmidi for this CPU and Python, it is compiled (a few minutes on a Raspberry Pi)"
        apt-get install -y -qq --no-install-recommends "${BUILD_PACKAGES[@]}" >/dev/null
    fi

    # after a system upgrade to a newer Python the old environment points at a Python
    # that is gone; it is rebuilt instead of failing on the next step
    if [ -e "$VENV" ] && ! "$VENV/bin/python" -c '' 2>/dev/null; then
        warn "The Python environment belongs to an older Python, rebuilding it"
        rm -rf "${VENV:?}"
    fi
    if [ ! -x "$VENV/bin/python" ]; then
        if [ "$system_rtmidi" -eq 1 ]; then
            python3 -m venv --system-site-packages "$VENV"
        else
            python3 -m venv "$VENV"
        fi
    fi
    busy "Installing the Python packages, about a minute or two."
    # pip keeps the wheels it downloads in root's cache. Made by this install, it goes with it
    local pip_cache="${PIP_CACHE_DIR:-${XDG_CACHE_HOME:-${HOME:-/root}/.cache}/pip}"
    case "$pip_cache" in /*) [ -e "$pip_cache" ] || change_add PIP_CACHE "$pip_cache" ;; esac
    "$VENV/bin/pip" install -q --upgrade pip >/dev/null 2>&1 || [ "${ARMONICO_OFFLINE:-}" = "yes" ] || die "pip could not be updated. Run again with a network connection."
    if ! "$VENV/bin/pip" install -q "${pip_extra[@]}" --upgrade "${PY_PACKAGES[@]}" >/dev/null 2>&1; then
        # usually python-rtmidi on a CPU with no ready-made wheel: compile it
        warn "Ready-made packages did not fit this CPU, compiling (this can take a few minutes)"
        apt-get install -y -qq --no-install-recommends "${BUILD_PACKAGES[@]}" >/dev/null
        "$VENV/bin/pip" install -q "${pip_extra[@]}" --upgrade "${PY_PACKAGES[@]}" \
            || die "Python packages failed to install. Run again with a network connection."
    fi
    # The ready-made python-rtmidi of piwheels (32-bit Raspberry Pi OS) is linked to JACK's library, which Pi OS
    # Lite does not have: "ImportError: libjack.so.0: cannot open shared object file" (22.11.2026, a Pi 3 on armhf).
    # piwheels names the package itself (libjack0); on Debian libjack-jackd2-0 gives the same file. Only the
    # library, no JACK server.
    if ! "$VENV/bin/python" -c 'import rtmidi' 2>/dev/null \
        && grep -q 'libjack' < <("$VENV/bin/python" -c 'import rtmidi' 2>&1); then
        apt-get install -y -qq --no-install-recommends libjack-jackd2-0 >/dev/null 2>&1 \
            || apt-get install -y -qq --no-install-recommends libjack0 >/dev/null 2>&1 || true
        ok "JACK's library added for python-rtmidi (the ready-made 32-bit package needs it)"
    fi
    "$VENV/bin/python" -c 'import mido, rtmidi, paho.mqtt' \
        || die "Python packages are installed but do not load"
    ok "${PY_PACKAGES[*]}"

    # Only for finding Home Assistant on the network, and the setup works without it,
    # so a failure here is a warning and not the end of the install
    if "$VENV/bin/pip" install -q "${pip_extra[@]}" --upgrade "${PY_OPTIONAL[@]}" >/dev/null 2>&1; then
        ok "${PY_OPTIONAL[*]}"
    else
        warn "${PY_OPTIONAL[*]} did not install. The setup will ask for the MQTT address instead of finding it."
    fi
}

# A unit that names a group this system does not have never starts (status=216/GROUP), and
# systemd retries it forever. gpio exists on Raspberry Pi OS only, so on plain Debian or Ubuntu
# the device's unit would loop. gpio and input are made as empty system groups when missing (input
# may come only later, with the device's packages, and owns the touch screen then); any other
# missing group is left off the unit's SupplementaryGroups= line.
drop_missing_groups() {
    local f="$1" line g kept=""
    line="$(grep -m1 '^SupplementaryGroups=' "$f")" || return 0
    for g in ${line#SupplementaryGroups=}; do
        case "$g" in
            gpio|input) getent group "$g" >/dev/null 2>&1 || { groupadd -r "$g" 2>/dev/null && change_add GROUP_MADE "$g"; } ;;
        esac
        getent group "$g" >/dev/null 2>&1 && kept="$kept $g"
    done
    if [ -n "$kept" ]; then
        sed -i "s|^SupplementaryGroups=.*|SupplementaryGroups=${kept# }|" "$f"
    else
        sed -i '/^SupplementaryGroups=/d' "$f"
    fi
}

# The unit files in system/ hold placeholders, so a rename touches one line here only.
install_units() {
    step "Services"
    local src dst video_sed
    # the sampler reads vcgencmd, which needs the video group: the line stays only where that group exists
    # (a unit naming a missing group fails to start)
    if getent group video >/dev/null 2>&1; then video_sed="s|@VIDEO_GROUP@|video|g"; else video_sed="/@VIDEO_GROUP@/d"; fi
    # the bridge and the lessons wait for the network on a general install; the device works offline (its own
    # broker, keys and sound), and waiting held its screen back by NetworkManager-wait-online's whole time
    local net_online="network-online.target"
    [ "$DEVICE" = "yes" ] && net_online="network.target"
    # bridge and lessons, plus the update pair: a path unit that watches for a request
    # from the lesson screen and the root service it starts
    for src in "$REPO_DIR"/system/*.service "$REPO_DIR"/system/*.path "$REPO_DIR"/system/*.timer; do
        # the power-loss marker is a device feature (install.sh --device): never installed on a general install
        if [ "$(basename "$src")" = "boot-mark.service" ] && [ "$DEVICE" != "yes" ]; then continue; fi
        dst="$UNIT_DIR/$APP-$(basename "$src")"
        sed -e "$video_sed" -e "s|@APP@|$APP|g" \
            -e "s|@NET_ONLINE@|$net_online|g" \
            -e "s|@APP_TITLE@|$APP_TITLE|g" \
            -e "s|@OPT_DIR@|$OPT_DIR|g" \
            -e "s|@ETC_DIR@|$ETC_DIR|g" \
            -e "s|@VAR_DIR@|$VAR_DIR|g" \
            -e "s|@USER@|$SERVICE_USER|g" \
            -e "s|@UID@|$(id -u "$SERVICE_USER")|g" \
            "$src" > "$dst"
        drop_missing_groups "$dst"
        chmod 644 "$dst"
    done
    systemctl daemon-reload
    systemctl enable --now "$APP-update.path" "$APP-reset.path" "$APP-keyboard.path" >/dev/null 2>&1 || true
    # the deep check's history: one light reading every 5 minutes, kept in RAM (device/deepcheck.py)
    systemctl enable --now "$APP-sampler.timer" >/dev/null 2>&1 || true
    ok "${SERVICES[*]}, $APP-update.path for updates from the lesson screen, $APP-reset.path for the full reset, and $APP-keyboard.path for the keyboard picked on the screen"
}

stop_services() {
    local s
    for s in "${SERVICES[@]}" "${OPTIONAL_SERVICES[@]}"; do
        systemctl stop "$s" 2>/dev/null || true
    done
}

start_services() {
    step "Starting"
    local s
    for s in "${SERVICES[@]}"; do
        systemctl enable "$s" >/dev/null 2>&1
        systemctl restart "$s" || true
    done
    for s in "${OPTIONAL_SERVICES[@]}"; do
        systemctl is-enabled --quiet "$s" 2>/dev/null && systemctl restart "$s" || true
    done
    sleep 3
    for s in "${SERVICES[@]}"; do
        if systemctl is-active --quiet "$s"; then
            ok "$s is running"
        else
            warn "$s did not start. Details: journalctl -u $s -n 30"
        fi
    done
}

# ----------------------------------------------------------------------
# Helpers shared by the terminal setup. Values travel in environment
# variables, never as arguments, so a password never shows up in ps.
# ----------------------------------------------------------------------
py() { "$VENV/bin/python" -; }

# prints OK, or a sentence that says what went wrong
mqtt_test() {
    MQ_HOST="$1" MQ_PORT="$2" MQ_USER="$3" MQ_PASS="$4" py <<'PY'
import os, threading
import paho.mqtt.client as mqtt

result, done = [], threading.Event()
def on_connect(client, userdata, flags, reason, props=None):
    result.append(reason)
    done.set()

c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="piano-setup-test")
if os.environ["MQ_USER"]:
    c.username_pw_set(os.environ["MQ_USER"], os.environ["MQ_PASS"])
c.on_connect = on_connect
try:
    c.connect(os.environ["MQ_HOST"], int(os.environ["MQ_PORT"]), keepalive=10)
except OSError as e:
    print(f"The broker cannot be reached: {e}")
    raise SystemExit
c.loop_start()
done.wait(8)
c.loop_stop()
if not result:
    print("The broker did not answer within 8 seconds")
elif result[0].is_failure:
    print(f"The broker refused the connection: {result[0]}")
else:
    print("OK")
c.disconnect()
PY
}

# one line per MIDI input: the ALSA client name, which is what the services match on
midi_devices() {
    py <<'PY'
import mido
seen = []
try:
    names = mido.get_input_names()
except Exception:            # no ALSA sequencer: report no devices instead of a traceback
    names = []
for name in names:
    client = name.split(":")[0]
    # Virtual Raw MIDI is the Armonico Pi's output for lessons (snd-virmidi), never a keyboard
    if client not in seen and "Midi Through" not in client and "RtMidi" not in client \
            and not client.startswith("Virtual Raw MIDI"):
        seen.append(client)
print("\n".join(seen))
PY
}

# waits for one key press on the device and prints its MIDI note number
wait_key() {
    MIDI_NAME="$1" WAIT_SECS="$2" py <<'PY'
import os, sys, time
import mido

name = os.environ["MIDI_NAME"]
ports = [n for n in mido.get_input_names() if n.split(":")[0] == name]
if not ports:
    sys.exit(2)
with mido.open_input(ports[0]) as port:
    for _ in port.iter_pending():
        pass
    end = time.time() + float(os.environ["WAIT_SECS"])
    while time.time() < end:
        for msg in port.iter_pending():
            if msg.type == "note_on" and msg.velocity > 0:
                print(msg.note)
                sys.exit(0)
            # the stop may be the sustain pedal (controller 64): asked for with WAIT_PEDAL=1
            if os.environ.get("WAIT_PEDAL") == "1" and msg.type == "control_change" \
                    and msg.control == 64 and msg.value >= 64:
                print("pedal")
                sys.exit(0)
        time.sleep(0.01)
sys.exit(1)
PY
}

note_name() {
    local names=(C C# D D# E F F# G G# A A# B)
    echo "${names[$(( $1 % 12 ))]}$(( $1 / 12 - 1 ))"
}

# ----------------------------------------------------------------------
# Settings file
# ----------------------------------------------------------------------
# Single quotes are read the same way by systemd and by bash, and nothing
# inside them is expanded, so passwords with $ or " are safe. A single
# quote itself cannot be stored, and the setup refuses it.
cfg_line() { printf "%s='%s'\n" "$1" "$2"; }

write_config() {
    local tmp
    # Drawn once and kept. Python, not a shell pipeline, so a short read cannot pass unnoticed.
    if [ -z "${C_MQTT_ADMIN_SECRET:-}" ]; then
        C_MQTT_ADMIN_SECRET="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"
        [ "${#C_MQTT_ADMIN_SECRET}" -ge 24 ] || die "The admin secret could not be created"
    fi
    tmp="$(mktemp "$ETC_DIR/.config.XXXXXX")"
    {
        echo "# $APP_TITLE settings. Written by the setup, safe to edit by hand."
        echo "# Apply changes with: sudo systemctl restart ${SERVICES[*]}"
        echo
        echo "# MQTT broker"
        cfg_line MQTT_HOST "$C_MQTT_HOST"
        cfg_line MQTT_PORT "$C_MQTT_PORT"
        cfg_line MQTT_USER "$C_MQTT_USER"
        cfg_line MQTT_PASS "$C_MQTT_PASS"
        echo "# Proves a command came from here and not from anyone else who reached the broker."
        echo "# The three commands that hand out the screen code, open the editing tools or"
        echo "# change the active profile answer only to a request carrying it."
        cfg_line MQTT_ADMIN_SECRET "$C_MQTT_ADMIN_SECRET"
        echo "# The recorder's own login: it sees every topic and writes to none."
        echo "# Empty means it falls back to the login above, which is where an outside"
        echo "# broker leaves it, since its logins are not this setup's to make."
        cfg_line MQTT_REC_USER "${C_MQTT_REC_USER:-}"
        cfg_line MQTT_REC_PASS "${C_MQTT_REC_PASS:-}"
        echo "# yes: the broker was installed by this program, and --purge removes its settings"
        cfg_line MQTT_LOCAL "$C_MQTT_LOCAL"
        echo
        echo "# Keyboard: the ALSA client name as shown by 'aconnect -i'"
        cfg_line MIDI_DEVICE "$C_MIDI_DEVICE"
        echo "# Lowest and highest key, as MIDI note numbers (middle C is 60)"
        cfg_line KEY_LOWEST "$C_KEY_LOWEST"
        cfg_line KEY_HIGHEST "$C_KEY_HIGHEST"
        echo "# The key that stops the alarm and anything playing (0: no key)"
        cfg_line STOP_KEY "$C_STOP_KEY"
        echo "# yes: the sustain pedal stops them instead of a key"
        cfg_line STOP_PEDAL "${C_STOP_PEDAL:-no}"
        echo
        echo "# Paths and the lesson screen"
        cfg_line DATA_DIR "${C_DATA_DIR:-$VAR_DIR}"
        cfg_line SONGS_DIR "${C_SONGS_DIR:-$SONGS_DIR}"
        cfg_line LESSON_UI_PORT "$LESSON_UI_PORT"
        echo "# en or he: the language of the lesson screen and Telegram, until it is changed on the screen"
        cfg_line UI_LANG "${C_UI_LANG:-en}"
        echo "# Optional: extra names the lesson screen answers to, comma separated (a reverse proxy, a DNS name)"
        cfg_line LESSON_HOSTS "${C_LESSON_HOSTS:-}"
        echo "# on makes the lesson screen ask for a 6-digit code once on each device (armonico code)"
        cfg_line SCREEN_CODE "${C_SCREEN_CODE:-on}"
        echo
        echo "# Optional keys, added by hand and kept when the setup runs again:"
        echo "#   AMIDI_DEVICE='hw:1,0'  the raw MIDI device lessons play on, when the name alone does not find it"
        echo "#   MQTT_RECORD_DAYS='14'  days the MQTT recorder keeps its files (armonico record on)"
        if [ -n "${C_EXTRA:-}" ]; then
            printf '%s\n' "$C_EXTRA"
        fi
        # the Armonico Pi: also the root of its topics, pianoDevice/ (lessons/piano_topics.py)
        if [ "${DEVICE:-no}" = "yes" ] && ! grep -q "^DEVICE=" <<< "${C_EXTRA:-}"; then
            echo "# Armonico Pi: this machine is the device (its stop button shows on the lesson screen)"
            cfg_line DEVICE yes
        fi
    } > "$tmp"
    chmod 640 "$tmp"
    chown "root:$SERVICE_USER" "$tmp"
    mv -f "$tmp" "$CONFIG"
    ok "Settings saved to $CONFIG"
}

# ----------------------------------------------------------------------
# Terminal setup
# ----------------------------------------------------------------------
ask() {             # ask VAR "question" "default"
    local reply
    read -r -p "  $2${3:+ [$3]}: " reply
    printf -v "$1" '%s' "${reply:-$3}"
}

ask_secret() {      # ask_secret VAR "question"
    local reply
    read -r -s -p "  $2: " reply
    echo
    printf -v "$1" '%s' "$reply"
}

no_quote() { [[ "$1" != *"'"* ]]; }

setup_cli() {
    step "MQTT broker"
    [ "$C_MQTT_LOCAL" = "yes" ] && ok "The local broker, 127.0.0.1:1883"
    local ha_login="no"
    if [ "$HA_DONE" = "yes" ] && [ "$C_MQTT_LOCAL" != "yes" ] && [ -n "${C_MQTT_USER:-}" ]; then
        ha_login="yes"          # the password was made by the installer and nobody knows it: nothing to ask
        ok "The broker Home Assistant gave: $C_MQTT_HOST:$C_MQTT_PORT, user $C_MQTT_USER"
    fi
    while [ "$C_MQTT_LOCAL" != "yes" ] && [ "$ha_login" != "yes" ]; do
        ask C_MQTT_HOST "Broker address" "${C_MQTT_HOST:-}"
        ask C_MQTT_PORT "Port" "${C_MQTT_PORT:-1883}"
        ask C_MQTT_USER "User name (empty for none)" "${C_MQTT_USER:-}"
        C_MQTT_PASS=""
        [ -n "$C_MQTT_USER" ] && ask_secret C_MQTT_PASS "Password"
        if [ -z "$C_MQTT_HOST" ] || ! [[ "$C_MQTT_PORT" =~ ^[0-9]+$ ]]; then
            warn "An address and a numeric port are required"
            continue
        fi
        if ! no_quote "$C_MQTT_USER$C_MQTT_PASS"; then
            warn "A single quote (') cannot be used in the user name or password"
            continue
        fi
        local res
        res="$(mqtt_test "$C_MQTT_HOST" "$C_MQTT_PORT" "$C_MQTT_USER" "$C_MQTT_PASS")"
        if [ "$res" = "OK" ]; then
            ok "Connected to $C_MQTT_HOST:$C_MQTT_PORT"
            break
        fi
        warn "$res"
    done

    step "Keyboard"
    if [ "$DEVICE" = "yes" ]; then
        # 13 keys from C to the high C, always the same: nothing to pick and nothing to measure.
        # No key stops the alarm (STOP_KEY 0 is below any key): a button does, chosen on the screen
        C_MIDI_DEVICE="$DEVICE_NAME"; C_KEY_LOWEST="36"; C_KEY_HIGHEST="96"; C_STOP_KEY="0"; C_STOP_PEDAL="no"
        ok "$DEVICE_NAME, 13 keys. The alarm and songs stop with a button, chosen in the device's settings"
    else
    local devices=() i choice answer no_kb="no"
    if [ ! -e /dev/snd/seq ]; then
        warn "The ALSA sequencer is missing (/dev/snd/seq), so no MIDI keyboard can be seen. On a virtual machine, pass the USB keyboard through and load the module: sudo modprobe snd-seq"
        no_kb="yes"
    fi
    while [ "$no_kb" = "no" ]; do
        mapfile -t devices < <(midi_devices)
        if [ "${#devices[@]}" -eq 0 ]; then
            warn "No MIDI keyboard found. Connect it by USB and switch it on, then press Enter. Or type s to continue without a keyboard."
            read -r answer || answer="s"
            [ "$answer" = "s" ] || [ "$answer" = "S" ] && no_kb="yes"
            continue
        fi
        for i in "${!devices[@]}"; do
            printf '    %d) %s\n' "$((i + 1))" "${devices[$i]}"
        done
        ask choice "Which one" "1"
        if [[ "$choice" =~ ^[0-9]+$ ]] && [ "$choice" -ge 1 ] && [ "$choice" -le "${#devices[@]}" ]; then
            C_MIDI_DEVICE="${devices[$((choice - 1))]}"
            break
        fi
        warn "Pick a number from the list"
    done

    if [ "$no_kb" = "yes" ]; then
        # No keyboard yet: the install goes on. A full 88-key range until one is set up
        C_MIDI_DEVICE=""; C_KEY_LOWEST="21"; C_KEY_HIGHEST="108"; C_STOP_KEY="0"; C_STOP_PEDAL="no"
        warn "No keyboard set up. Everything else is installed. When it is connected: sudo $APP reconfigure"
    else

    # Pressing the two end keys proves the right device was picked and
    # measures the keyboard, so any size works: from one octave of 12 keys up to 88.
    local low high
    while true; do
        echo "  Press the LOWEST key on the keyboard (30 seconds)"
        low="$(wait_key "$C_MIDI_DEVICE" 30)" || { warn "No key arrived. Check the cable and that the right device was picked."; continue; }
        ok "Lowest key: $(note_name "$low") (MIDI $low)"
        echo "  Press the HIGHEST key on the keyboard (30 seconds)"
        high="$(wait_key "$C_MIDI_DEVICE" 30)" || { warn "No key arrived."; continue; }
        ok "Highest key: $(note_name "$high") (MIDI $high)"
        if [ "$high" -gt "$low" ]; then
            break
        fi
        warn "The highest key came out lower than the lowest one. Once more."
    done
    C_KEY_LOWEST="$low"
    C_KEY_HIGHEST="$high"
    ok "$((high - low + 1)) keys."

    # The stop: any one key of this keyboard, or the sustain pedal. It stops the alarm and anything playing.
    local stop
    while true; do
        echo "  Press the key that will stop the alarm and anything playing, or the sustain pedal (30 seconds)"
        stop="$(WAIT_PEDAL=1 wait_key "$C_MIDI_DEVICE" 30)" || { warn "Nothing arrived."; continue; }
        if [ "$stop" = "pedal" ]; then
            C_STOP_KEY="0"; C_STOP_PEDAL="yes"
            ok "The stop is the sustain pedal."
            break
        fi
        if [ "$stop" -ge "$low" ] && [ "$stop" -le "$high" ]; then
            C_STOP_KEY="$stop"; C_STOP_PEDAL="no"
            ok "The stop key is $(note_name "$stop") (MIDI $stop)."
            break
        fi
        warn "That key is outside the measured keyboard. Once more."
    done
    fi
    fi

    step "Language"
    wrap 2 "  The language of the lesson screen and the Telegram answers: en for English, he for Hebrew. It can be changed later on the lesson screen."
    while :; do
        ask C_UI_LANG "Language (en or he)" "${C_UI_LANG:-en}"
        case "$C_UI_LANG" in en|he) break ;; *) warn "Type en or he" ;; esac
    done

    step "Lesson screen code"
    wrap 2 "  Without the code, the lesson screen is open to everyone on the network: anyone who reaches it can start a lesson, play on the keyboard, read the practice history, download a full backup and ask for a system update. With the code on, each device enters a 6-digit code once and is then remembered for 14 days, renewed every time it is used. The code is shown by 'armonico code' or by /pianocode in Telegram, and it can be turned off later in the screen's settings or with 'armonico code off'."
    while :; do
        ask C_SCREEN_CODE "Ask for a code on every screen (on or off)" "${C_SCREEN_CODE:-on}"
        case "$C_SCREEN_CODE" in
            on|off) break ;;
            yes|true|1) C_SCREEN_CODE="on"; break ;;
            no|false|0) C_SCREEN_CODE="off"; break ;;
            *) warn "Type on or off" ;;
        esac
    done

    write_config
}

# ----------------------------------------------------------------------
# Home Assistant. It publishes itself on the network over mDNS, so the broker
# address can be filled in instead of typed. setup/find_ha.py does the looking
# and answers in "key<tab>value" lines. Its add-on does not publish itself and
# its users cannot be read from outside, so the address and the port are all
# that can be found: a user name and a password are still asked for.
# ----------------------------------------------------------------------
HA_FOUND="no"; HA_HOST=""; HA_WHERE=""; HA_VERSION=""; HA_NAME=""; HA_BROKER="no"; HA_URL_FOUND=""

find_home_assistant() {
    step "Home Assistant"
    local key value others=()
    while IFS=$'\t' read -r key value; do
        case "$key" in
            found)   HA_FOUND="$value" ;;
            host)    HA_HOST="$value" ;;
            where)   HA_WHERE="$value" ;;
            version) HA_VERSION="$value" ;;
            name)    HA_NAME="$value" ;;
            broker)  HA_BROKER="$value" ;;
            url)     HA_URL_FOUND="$value" ;;
            other)   others+=("${value//$'\t'/$'\x1f'}") ;;    # \x1f keeps an empty field (two tabs would merge)
        esac
    done < <("$VENV/bin/python" "$OPT_DIR/setup/find_ha.py" 2>/dev/null || true)
    [ "${#others[@]}" -gt 0 ] && choose_home_assistant "${others[@]}"

    # a container on this machine that publishes no port still shows up in docker
    if [ "$HA_FOUND" != "yes" ] && command -v docker >/dev/null 2>&1 \
        && grep -qx 'homeassistant' < <(docker ps --format '{{.Names}}' 2>/dev/null); then
        HA_FOUND="yes"; HA_HOST="127.0.0.1"; HA_WHERE="local"
        port_in_use 1883 && HA_BROKER="yes" || true
    fi

    if [ "$HA_FOUND" != "yes" ]; then
        ok "Not found. The setup asks for the broker address."
        return 0
    fi
    local what="$HA_HOST"
    [ -n "$HA_NAME" ] && what="$what ($HA_NAME)"
    [ -n "$HA_VERSION" ] && what="$what, version $HA_VERSION"
    [ "$HA_WHERE" = "local" ] && what="$what, on this machine"
    ok "Found: $what"
    if [ "$HA_BROKER" = "yes" ]; then
        ok "A broker answers on $HA_HOST:1883, so the Mosquitto add-on is installed"
    else
        warn "Nothing answers on $HA_HOST:1883, so the Mosquitto add-on is probably missing"
    fi
    # the address is offered as the default of the broker question. set -u is on and
    # nothing has set it yet on a first install, so it is read with a fallback
    [ -z "${C_MQTT_HOST:-}" ] && C_MQTT_HOST="$HA_HOST"
    return 0
}

# More than one Home Assistant answered (a test instance beside the real one, two homes on one
# network): the person chooses, and the one chosen fills HA_* as if it was the only one found.
# Each "other" line from find_ha.py is: host, where, version, name, url, broker, apart by \x1f here.
choose_home_assistant() {
    local US=$'\x1f'
    local all=("$HA_HOST$US$HA_WHERE$US$HA_VERSION$US$HA_NAME$US$HA_URL_FOUND$US$HA_BROKER" "$@")
    if [ ! -t 0 ]; then
        ok "${#all[@]} Home Assistant instances found. No terminal to ask in: the first, $HA_HOST"
        return 0
    fi
    ok "${#all[@]} Home Assistant instances answered on the network"
    local i h w v n u b line
    for i in "${!all[@]}"; do
        IFS="$US" read -r h w v n u b <<<"${all[$i]}"
        line="$((i + 1))) ${u:-$h}"
        [ -n "$n" ] && line="$line  $n"
        [ -n "$v" ] && line="$line, version $v"
        [ "$w" = "local" ] && line="$line, on this machine"
        [ "$b" = "yes" ] && line="$line, broker on 1883"
        echo "    $line"
    done
    local answer
    while :; do
        read -r -p "  Which one? [1-${#all[@]}, 1]: " answer || answer=""
        answer="${answer:-1}"
        [[ "$answer" =~ ^[0-9]+$ ]] && [ "$answer" -ge 1 ] && [ "$answer" -le "${#all[@]}" ] && break
        warn "Type a number from 1 to ${#all[@]}"
    done
    IFS="$US" read -r HA_HOST HA_WHERE HA_VERSION HA_NAME HA_URL_FOUND HA_BROKER <<<"${all[$((answer - 1))]}"
    ok "Chosen: ${HA_URL_FOUND:-$HA_HOST}"
}

# ----------------------------------------------------------------------
# Home Assistant from here. One access token from the Home Assistant profile page lets
# ha_setup.py do what is otherwise five manual steps: the Mosquitto app, the piano's user,
# the sensors, the helpers, the automations and the blueprints. The token is asked for with
# no echo, handed to that one process through its environment (never the command line),
# never written to disk, and its deletion is the last thing this says about it.
# ----------------------------------------------------------------------
HA_DONE="no"; HA_URL=""
ha_run() {          # ha_run COMMAND: ha_setup.py's lines, shown as ok / warn / fail
    # the admin secret goes into the Telegram automation, so /pianocode and /pianoprofile pass.
    # Read from the settings file, which is written by the time the package is sent.
    local admin
    admin="$(sed -n "s/^MQTT_ADMIN_SECRET='\\(.*\\)'$/\\1/p" "$CONFIG" 2>/dev/null | tail -1 || true)"
    HA_URL="$HA_URL" HA_TOKEN="$HA_TOKEN" MQTT_HOST="${C_MQTT_HOST:-}" MQTT_PORT="${C_MQTT_PORT:-1883}" \
        MQTT_USER="${C_MQTT_USER:-}" MQTT_PASS="${C_MQTT_PASS:-}" MQTT_ADMIN_SECRET="${admin:-${C_MQTT_ADMIN_SECRET:-}}" \
        "$VENV/bin/python" "$OPT_DIR/setup/ha_setup.py" "$1" 2>&1
}

connect_home_assistant() {
    [ -t 0 ] || return 0
    step "Home Assistant"
    wrap 2 "  This installer can set Home Assistant up for you: the MQTT broker, the piano's sensors and automations. It needs one access token, which you make in Home Assistant in 30 seconds. Without it, the setup screen walks you through the same steps by hand, with a button for each."
    local answer
    read -r -p "  Set Home Assistant up now? [Y/n] " answer
    case "$answer" in n|N|no|NO) ok "Skipped. The setup screen will guide you through it"; return 0 ;; esac
    local url="${HA_URL_FOUND:-${HA_HOST:+http://$HA_HOST:8123}}"
    if [ "$HA_FOUND" != "yes" ]; then
        wrap 2 "  Home Assistant was not found on its own (discovery over mDNS does not cross to another VLAN or subnet, and some routers block it). Type its address below and the setup goes on exactly the same way. If it lives on another VLAN or subnet: the router has to route between the two networks, and its firewall has to let this machine reach Home Assistant on port 8123 (the web page and its API) and port 1883 (the broker), in both directions for replies. Some switches and access points also block traffic between devices (client isolation): that has to be off for these two."
    fi
    echo
    echo "  1. In a browser, open Home Assistant, then your profile (your name, bottom left)."
    echo "  2. Security tab, scroll down to \"Long-lived access tokens\", Create token, name it armonico."
    echo "  3. Copy the token (it is shown once) and paste it here."
    echo "  Direct link: ${url:-http://<home assistant address>:8123}/profile/security"
    echo
    local text out tries=0
    while :; do
        ask HA_URL "Home Assistant address (as you open it in the browser)" "$url"
        [ -n "$HA_URL" ] || { ok "Skipped"; return 0; }
        if [ -z "$HA_TOKEN" ]; then
            ask_secret HA_TOKEN "Access token (hidden while you paste, empty to skip)"
            [ -n "$HA_TOKEN" ] || { ok "Skipped. The setup screen will guide you through it"; return 0; }
            # nothing shows while pasting, so say what arrived: the length and both ends
            local n part rep i
            for n in 8 7 6 5 4 3 2; do      # a terminal that kept every paste: the same token, repeated
                part=$(( ${#HA_TOKEN} / n ))
                [ $((part * n)) -eq ${#HA_TOKEN} ] && [ "$part" -ge 40 ] || continue
                rep=""; for ((i = 0; i < n; i++)); do rep+="${HA_TOKEN:0:part}"; done
                if [ "$rep" = "$HA_TOKEN" ]; then
                    warn "The token was pasted $n times in a row. One copy is used"
                    HA_TOKEN="${HA_TOKEN:0:part}"; break
                fi
            done
            ok "Token received: ${#HA_TOKEN} characters, ${HA_TOKEN:0:4}...${HA_TOKEN: -4}"
            [ "${#HA_TOKEN}" -ge 100 ] || warn "That is short for a token (they are about 180 characters). If the next step refuses it, copy it again, whole"
        fi
        if out="$(HA_URL="$HA_URL" HA_TOKEN="$HA_TOKEN" "$VENV/bin/python" "$OPT_DIR/setup/ha_setup.py" check 2>&1)" \
             && ! grep -q '^fail' <<<"$out"; then
            break
        fi
        text="$(grep '^fail' <<<"$out" | cut -f2- | head -1 || true)"
        warn "$text"
        tries=$((tries + 1))
        if [ "$tries" -ge 3 ]; then
            warn "Skipped. The setup screen will guide you through it"; HA_TOKEN=""; return 0
        fi
        case "$text" in
            *"refused the token"*) HA_TOKEN="" ;;      # the token is what to type again
            *) wrap 2 "  Use the address exactly as it opens in the browser, with its port: http://192.168.1.10:8123, or https://… when it has a certificate. Empty skips." ;;
        esac
        url="$HA_URL"
    done
    ok "Connected to Home Assistant $(grep '^version' <<<"$out" | cut -f2)"
    if [ "$HA_FOUND" != "yes" ]; then
        # typed by hand: the address is split out of the URL, and the setup carries on as if it was found
        HA_HOST="$(sed -E 's#^[a-zA-Z]+://##; s#[/?].*$##; s#:[0-9]+$##' <<<"$HA_URL")"
        HA_FOUND="yes"; HA_WHERE="network"
        [ -n "$HA_NAME" ] || HA_NAME="$(grep '^name' <<<"$out" | cut -f2 || true)"
        [ -n "$HA_VERSION" ] || HA_VERSION="$(grep '^version' <<<"$out" | cut -f2 || true)"
        HA_BROKER="no"
        "$VENV/bin/python" -c "import socket,sys; socket.create_connection((sys.argv[1], 1883), 2)" "$HA_HOST" 2>/dev/null && HA_BROKER="yes"
        [ -n "${C_MQTT_HOST:-}" ] || C_MQTT_HOST="$HA_HOST"
    fi
    if [ "$C_MQTT_LOCAL" != "yes" ]; then
        local key value
        wrap 2 "  This takes 1 to 5 minutes: the Mosquitto app is installed and started, and the broker is tested. Each step is shown as it finishes."
        local no_apps="no" refused="no"
        while IFS=$'\t' read -r key value; do      # shown as they arrive, not after the end
            case "$key" in
                ok) ok "$value" ;;  warn) warn "$value" ;;
                fail) warn "$value"; case "$value" in *"no apps"*) no_apps="yes" ;; esac ;;
                refused) refused="yes" ;;
                host) C_MQTT_HOST="$value" ;; port) C_MQTT_PORT="$value" ;;
                user) C_MQTT_USER="$value" ;; pass) C_MQTT_PASS="$value" ;;
            esac
        done < <(ha_run broker || true)
        # The login is taken only when the broker accepted it. One it refused is not used: the setup
        # asks for the broker's login, and the sensors and the rest follow over the same token
        if [ "$refused" = "yes" ]; then
            C_MQTT_USER=""; C_MQTT_PASS=""
            warn "The setup asks for the broker's login. The sensors, automations and blueprints are added right after it"
            HA_DONE="package"; return 0
        fi
        if [ -z "${C_MQTT_USER:-}" ]; then
            if [ "$no_apps" = "yes" ]; then
                # Container or Core: the broker is the setup's question, and once it is answered the
                # sensors, helpers, automations and blueprints are added over the same token
                warn "The setup asks for the broker. The sensors, automations and blueprints are added right after it"
                HA_DONE="package"; return 0
            fi
            warn "No broker came out of Home Assistant. The setup asks for it instead"
            HA_TOKEN=""; return 0
        fi
        HA_DONE="yes"
        HA_BROKER="yes"          # the Mosquitto app is installed and answered: the setup screen must not say it is missing
    else
        HA_DONE="yes"
    fi
}

# Add-ons (lessons/piano_addons.py, 18.12.2026): private/<name>/install-hook.sh, sourced the first time a hook is
# asked for, from this copy's private/ or, when it has none (an update unpacks a release, which never has it), from
# the one installed. It may define addon_<name>_ha, run after the piano's own Home Assistant automations, and
# addon_<name>_run, run by --addon=<name>. A hook that fails, or a file that does not read, is said and skipped:
# an add-on never stops the installer. With no private/ folder nothing here does anything.
ADDONS_LOADED=""
ADDON_NAMES=()
load_addons() {
    [ -z "$ADDONS_LOADED" ] || return 0
    ADDONS_LOADED="yes"
    local base f name
    base="$REPO_DIR/private"
    [ -d "$base" ] || base="$OPT_DIR/private"
    [ -d "$base" ] || return 0
    for f in "$base"/*/install-hook.sh; do
        [ -f "$f" ] || continue
        name="$(basename "$(dirname "$f")")"
        [[ "$name" =~ ^[a-z0-9_]+$ ]] || continue
        if bash -n "$f" 2>/dev/null && source "$f"; then
            ADDON_NAMES+=("$name")
        else
            warn "The add-on $name did not load (its install-hook.sh)"
        fi
    done
}
addon_hooks() {      # addon_hooks STEP: addon_<name>_STEP of every add-on that has it
    load_addons
    local name
    for name in ${ADDON_NAMES[@]+"${ADDON_NAMES[@]}"}; do
        declare -F "addon_${name}_$1" >/dev/null || continue
        "addon_${name}_$1" || warn "The add-on $name did not finish its step ($1)"
    done
}
addon_run() {        # --addon=NAME
    load_addons
    { [[ "$1" =~ ^[a-z0-9_]+$ ]] && declare -F "addon_${1}_run" >/dev/null; } || die "No add-on named $1"
    "addon_${1}_run" || warn "The add-on $1 did not finish"
}

# After the settings are saved and the broker answers: the sensors and automations.
# The optional Telegram bot. It asks before each step, and prints the manual way for any step declined.
telegram_step() {
    [ -t 0 ] || return 0
    HA_URL="$HA_URL" HA_TOKEN="$HA_TOKEN" SECRETS_FILE="${SECRETS_FILE:-}" "$VENV/bin/python" "$OPT_DIR/setup/telegram_setup.py" || true
}

# Tokens kept for updates: Home Assistant's, and Telegram's when the bot was set up. They live in a
# file of their own that only root reads (the settings file is readable by the armonico group), are
# read back as text and never run, and go only to Home Assistant and to Telegram.
SECRETS="$ETC_DIR/secrets.env"
secret_get() { { sed -n "s/^$1='\(.*\)'\$/\1/p" "$SECRETS" 2>/dev/null || true; } | tail -1; }
secret_put() {          # secret_put KEY VALUE
    no_quote "$2" || return 0
    local tmp
    tmp="$(mktemp)"
    [ -f "$SECRETS" ] && grep -v "^$1=" "$SECRETS" > "$tmp" || true
    printf "%s='%s'\n" "$1" "$2" >> "$tmp"
    install -m 600 -o root -g root "$tmp" "$SECRETS"
    rm -f "$tmp"
}
secret_drop() {         # secret_drop KEY: the line goes, the rest stays
    grep -q "^$1=" "$SECRETS" 2>/dev/null || return 0
    local tmp
    tmp="$(mktemp)"
    grep -v "^$1=" "$SECRETS" > "$tmp" || true
    install -m 600 -o root -g root "$tmp" "$SECRETS"
    rm -f "$tmp"
}
yes_no() {              # yes_no "question" default(y|n)
    local reply hint="[y/N]"
    [ "$2" = "y" ] && hint="[Y/n]"
    read -r -p "  $1 $hint " reply || reply=""
    reply="${reply:-$2}"
    case "$reply" in y|Y|yes|YES) return 0 ;; *) return 1 ;; esac
}
ask_keep_tokens() {
    KEEP_TOKENS="no"
    if [ -t 0 ]; then
        wrap 2 "  Keep the tokens, so that future updates refresh the Home Assistant parts (sensors, automations, blueprints) and the Telegram bot's profile by themselves? They are stored in $SECRETS, readable by root only, and used only to talk to Home Assistant and Telegram. With them kept, the lesson screen's smart home page also shows the house from Home Assistant, read only. If not, an update leaves those parts as they are, and you refresh them with: sudo $APP integrations (it asks for new tokens)."
        yes_no "Keep the tokens for updates?" n && KEEP_TOKENS="yes"
    fi
    if [ "$KEEP_TOKENS" = "yes" ]; then
        [ -n "$HA_TOKEN" ] && { secret_put HA_URL "$HA_URL"; secret_put HA_TOKEN "$HA_TOKEN"; }
        ok "Tokens kept in $SECRETS"
    else
        # an earlier answer of yes is withdrawn: the installer's own keys only. What the device's screen
        # kept (HA_DEVICE_*, and the bot's token with TELEGRAM_ON_DEVICE) stays: it was typed on the
        # device and answers a question that was never asked here
        secret_drop HA_URL; secret_drop HA_TOKEN
        [ -n "$(secret_get TELEGRAM_ON_DEVICE)" ] || secret_drop TELEGRAM_TOKEN
        [ -s "$SECRETS" ] || rm -f "$SECRETS"
    fi
}

# The local broker's port 1883 answers this machine only (127.0.0.1): a Home Assistant on another
# machine never reaches it, so its sensors, automations and Telegram bot would be set up for nothing.
ha_off_this_machine() {     # ha_off_this_machine URL: true when that Home Assistant is on another machine
    local host a me
    host="$(sed -E 's#^[a-zA-Z]+://##; s#[/?].*$##; s#:[0-9]+$##; s#^\[(.*)\]$#\1#' <<<"$1")"
    case "$host" in ""|localhost|127.*|::1) return 1 ;; esac
    me="$(hostname 2>/dev/null || true)"
    [ -n "$me" ] && { [ "$host" = "$me" ] || [ "$host" = "$me.local" ]; } && return 1
    for a in $(hostname -I 2>/dev/null || true); do [ "$a" = "$host" ] && return 1; done
    return 0
}
ha_local_broker_note() {    # ha_local_broker_note URL: says so, when that is the case, and is true then
    [ "$C_MQTT_LOCAL" = "yes" ] && ha_off_this_machine "$1" || return 1
    # opened to the network as docs/installation.md says (listener 1883 with no address): reachable
    grep -qE '^listener 1883[[:space:]]*$' "${LOCAL_BROKER_CONF:-}" 2>/dev/null && return 1
    warn "Home Assistant was not set up: the local broker answers this machine only (127.0.0.1:1883), so Home Assistant on another machine cannot reach it"
}

finish_home_assistant() {
    { [ "$HA_DONE" = "yes" ] || [ "$HA_DONE" = "package" ]; } && [ -n "$HA_TOKEN" ] || return 0
    if ha_local_broker_note "$HA_URL"; then
        wrap 2 "  The token is not needed: delete it in Home Assistant (Profile, Security, Long-lived access tokens)."
        HA_TOKEN=""; return 0
    fi
    step "Home Assistant: sensors and automations"
    local out kind text
    ask_keep_tokens
    while IFS=$'\t' read -r kind text; do
        case "$kind" in ok) ok "$text" ;; warn) warn "$text" ;; fail) warn "$text. Do it by hand: docs/home-assistant.md" ;; esac
    done < <(ha_run package || true)
    addon_hooks ha
    SECRETS_FILE=""
    [ "$KEEP_TOKENS" = "yes" ] && SECRETS_FILE="$SECRETS"
    telegram_step
    HA_TOKEN=""
    echo
    if [ "$KEEP_TOKENS" = "yes" ]; then
        wrap 2 "  The Home Assistant token stays in Home Assistant too, because updates and the smart home page use it. To stop that: delete it there (Profile, Security, Long-lived access tokens) and run: sudo $APP forget-tokens"
    else
        wrap 2 "  Last step in Home Assistant: delete the token, it is not needed anymore. Profile, Security, Long-lived access tokens, the armonico token, Delete."
    fi
}

# An update or "armonico integrations": the Home Assistant parts and the Telegram bot's profile, from
# the kept tokens. With none kept, only "armonico integrations" in a terminal asks for new ones; an
# install or an update (auto) never stops to ask, so it goes on to its end (and the reboot after it).
refresh_integrations() {
    local url tok tg
    url="$(secret_get HA_URL)"; tok="$(secret_get HA_TOKEN)"; tg="$(secret_get TELEGRAM_TOKEN)"
    if [ -z "$tok" ] && [ -z "$tg" ]; then
        if [ "${1:-}" = "auto" ]; then
            ok "Home Assistant and Telegram were not touched: no tokens are kept. To refresh them: sudo $APP integrations"
            return 0
        fi
        if [ ! -t 0 ]; then
            # this is "armonico integrations" itself, with no terminal to ask in: pointing at it again said nothing
            ok "Home Assistant and Telegram were not touched: no tokens are kept, and there is no terminal to ask for new ones in. Run it in a terminal"
            return 0
        fi
        step "Home Assistant and Telegram"
        wrap 2 "  Nothing is kept from the install, so this needs new tokens. Enter the ones you want refreshed; empty skips."
        local out text tries=0 guess=""
        if yes_no "Refresh the Home Assistant parts?" y; then
            # the broker's machine is Home Assistant's only when the broker is not this machine's own:
            # with the local broker that guess was http://127.0.0.1:8123. Then it is looked for on the network
            if [ "${C_MQTT_LOCAL:-no}" = "yes" ]; then
                find_home_assistant
                guess="${HA_URL_FOUND:-${HA_HOST:+http://$HA_HOST:8123}}"
            else
                guess="${C_MQTT_HOST:+http://$C_MQTT_HOST:8123}"
            fi
            while [ "$tries" -lt 3 ]; do
                ask url "Home Assistant address (as you open it in the browser)" "$guess"
                [ -n "$url" ] || break
                ask_secret tok "Long-lived access token (hidden)"
                [ -n "$tok" ] || break
                if out="$(HA_URL="$url" HA_TOKEN="$tok" "$VENV/bin/python" "$OPT_DIR/setup/ha_setup.py" check 2>&1)" \
                   && ! grep -q '^fail' <<<"$out"; then break; fi
                text="$(grep '^fail' <<<"$out" | cut -f2- | head -1 || true)"; warn "${text:-Home Assistant did not answer}"
                tok=""; tries=$((tries + 1))
            done
        fi
        if yes_no "Refresh the Telegram bot's profile (commands, description, picture)?" n; then
            ask_secret tg "Bot token from BotFather (hidden)"
        fi
        { [ -n "$tok" ] || [ -n "$tg" ]; } || { ok "Nothing to refresh"; return 0; }
        HA_URL="$url"; HA_TOKEN="$tok"
        run_refresh "$url" "$tok" "$tg"
        ask_keep_tokens_for "$url" "$tok" "$tg"
        HA_TOKEN=""
        return 0
    fi
    step "Home Assistant and Telegram: updating from the kept tokens"
    run_refresh "$url" "$tok" "$tg"
}

run_refresh() {         # run_refresh URL HA_TOKEN TELEGRAM_TOKEN
    local kind text
    if [ -n "$2" ] && ! ha_local_broker_note "$1"; then
        HA_URL="$1" HA_TOKEN="$2"
        while IFS=$'\t' read -r kind text; do
            case "$kind" in
                ok) ok "$text" ;; warn) warn "$text" ;;
                # a kept token that was deleted or replaced in Home Assistant: integrations alone would use it again
                fail) case "$text" in
                          *"refused the token"*) warn "$text. The kept token no longer works: sudo $APP forget-tokens, then sudo $APP integrations asks for new ones" ;;
                          *) warn "$text. Run: sudo $APP integrations" ;;
                      esac ;;
            esac
        done < <(ha_run package || true)
        addon_hooks ha
    fi
    if [ -n "$3" ]; then
        # telegram_setup.py says why, and what to run
        TELEGRAM_TOKEN="$3" "$VENV/bin/python" "$OPT_DIR/setup/telegram_setup.py" --refresh || warn "The Telegram bot was not updated"
    fi
}

ask_keep_tokens_for() {  # asks, then keeps what was just used
    if yes_no "Keep these tokens, so updates refresh them by themselves? (stored in $SECRETS, root only)" n; then
        [ -n "$2" ] && { secret_put HA_URL "$1"; secret_put HA_TOKEN "$2"; }
        [ -n "$3" ] && secret_put TELEGRAM_TOKEN "$3"
        ok "Tokens kept in $SECRETS"
    fi
}
HA_TOKEN=""

# ----------------------------------------------------------------------
# MQTT broker. The two services talk to each other over MQTT, so a broker is
# needed even without Home Assistant. Asked once, on the first install only.
# ----------------------------------------------------------------------
C_MQTT_LOCAL="no"
LOCAL_BROKER_CONF="/etc/mosquitto/conf.d/$APP.conf"
LOCAL_BROKER_USERS="/etc/mosquitto/$APP.passwd"
LOCAL_BROKER_ACL="/etc/mosquitto/$APP.acl"
PYTHON_BIN="${PYTHON_BIN:-python3}"

# The real question is not "does something answer on this port" but "can this program
# listen on it", and those are not the same. A service bound to one address of this
# machine answers nothing on 127.0.0.1, yet still blocks a listener on every address.
# So the check makes the same move the server will make: bind 0.0.0.0 on that port and
# see what happens. The socket is closed at once. SO_REUSEADDR is set as the servers set it
# (http.server.HTTPServer.allow_reuse_address), so this asks exactly the question the server
# asks: a port left in TIME_WAIT by a closed browser tab is free for both, a listener is not.
# HTTP is TCP, and so is this.
# Something answers a connection on this port here, over IPv4 or IPv6
port_answers() {
    "$PYTHON_BIN" -c '
import socket, sys
for host in ("127.0.0.1", "::1"):
    try:
        socket.create_connection((host, int(sys.argv[1])), timeout=2).close()
        sys.exit(0)
    except OSError:
        pass
sys.exit(1)
' "$1" 2>/dev/null
}

port_in_use() {
    "$PYTHON_BIN" -c '
import socket, sys
sock = socket.socket()
sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
try:
    sock.bind(("0.0.0.0", int(sys.argv[1])))
except OSError:
    sys.exit(0)          # taken
finally:
    sock.close()
sys.exit(1)              # free
' "$1" 2>/dev/null
}

# A home machine often runs plenty of other things, and 8098 and 8099 are ordinary numbers
# that something else may already have. Failing to listen at the last moment leaves an
# install half done with nothing said, so the port is settled before anything opens it.
# HTTP is TCP, and so is the check.
who_has_port() {
    local p="$1" who=""
    if command -v ss >/dev/null 2>&1; then
        # users:(("python3",pid=109,fd=3)) shown as: python3 (process 109)
        who="$(ss -ltnp "sport = :$p" 2>/dev/null | awk 'NR>1 {print $NF}' | head -1 \
               | sed -n 's/^users:(("\([^"]*\)",pid=\([0-9]*\).*/\1 (process \2)/p')"
    fi
    [ -n "$who" ] && echo "$who"
    return 0
}

# first free port at or after $1, looking at most 20 ahead
free_port_from() {
    local p="$1" tries=0
    while [ "$tries" -lt 20 ]; do
        port_in_use "$p" || { echo "$p"; return 0; }
        p=$((p + 1)); tries=$((tries + 1))
    done
    return 1
}

# The address of the interface that actually carries the network. `hostname -I` prints
# every address in no useful order, so on a machine with docker, a VPN or a second card it
# often printed one nothing outside can reach.
# Never fails: with no network or no default route both lookups find nothing (and "ip route get"
# exits 2), which under pipefail and the ERR trap stopped the install. The callers show a
# placeholder for an empty address.
lan_ip() {
    local ip=""
    ip="$(ip -4 route get 1.1.1.1 2>/dev/null | sed -n 's/.* src \([0-9.]*\).*/\1/p' | head -1)" || ip=""
    [ -n "$ip" ] || ip="$(hostname -I 2>/dev/null | tr ' ' '\n' | grep -v '^127\.' | head -1)" || ip=""
    printf '%s' "$ip"
}

settle_port() {          # settle_port VAR_NAME "what it is for"
    local var="$1" what="$2" want="${!1}" free="" answer=""
    port_in_use "$want" || return 0
    local who; who="$(who_has_port "$want")" || who=""
    warn "Port $want is already taken on this machine${who:+ by $who}, and $what needs one."
    free="$(free_port_from "$((want + 10))")" || die "No free port was found near $want. Free one, or set $var by hand."
    if [ -t 0 ]; then
        read -r -p "  Use port $free instead? Enter another number, or press Enter for $free: " answer
        case "$answer" in
            "") ;;
            *[!0-9]*) warn "Not a number, using $free" ;;
            *) if [ "$answer" -ge 1 ] && [ "$answer" -le 65535 ] && ! port_in_use "$answer"; then
                   free="$answer"
               else
                   warn "Port $answer is not usable, using $free"
               fi ;;
        esac
    fi
    printf -v "$var" '%s' "$free"
    ok "$what will use port $free"
}

choose_broker() {
    step "MQTT broker"
    if [ ! -f "$CONFIG" ] && [ -f "$LOCAL_BROKER_CONF" ]; then
        resume_local_broker; return 0
    fi
    echo "  The piano needs an MQTT broker, also without Home Assistant:"
    echo "  the bridge and the lessons talk to each other through it."
    echo
    echo "    1) I have one: Home Assistant's Mosquitto app, or another broker"
    echo "       That broker belongs to someone else, so this setup does not touch its"
    echo "       rules. Which client may reach which topic is decided there, and in the"
    echo "       Home Assistant add-on that decision is not enforced at all today."
    echo "       The piano guards its own three sensitive commands instead."
    echo
    echo "    2) I have none: install Mosquitto on this machine"
    echo "       The setup owns this broker: it writes a rule file, holds the piano to"
    echo "       its own branch of the topics, gives the recorder a read-only login,"
    echo "       and keeps port 1883 on this machine (only the status screen's port 9001 is open)."
    echo
    if [ "$HA_FOUND" = "yes" ] && [ "$HA_BROKER" = "yes" ]; then
        ok "Home Assistant at $HA_HOST answers on port 1883: choice 1, with a user of that broker"
    elif [ "$HA_FOUND" = "yes" ]; then
        warn "Home Assistant was found at $HA_HOST, but nothing answers on its port 1883"
    fi
    if [ ! -t 0 ]; then
        ok "No terminal to ask in: using an existing broker"; return 0
    fi
    local answer
    read -r -p "  Choose 1 or 2 [1]: " answer
    [ "$answer" = "2" ] || return 0
    # The Mosquitto an earlier install of this program put here, left by --uninstall (only --purge removes it):
    # installed by us (its name is in the kept package list) and with no settings of anyone else in conf.d.
    # It is taken back with new logins and the rule file, not used as an open broker with no login.
    if grep -qx mosquitto "$PKG_LIST" 2>/dev/null \
        && [ -z "$(find /etc/mosquitto/conf.d -maxdepth 1 -name '*.conf' 2>/dev/null)" ]; then
        ok "The Mosquitto an earlier install put here is taken back, with new logins"
        install_local_broker
        return 0
    fi
    # a broker that already runs here has its own listeners and users; a second
    # listener on the same port would stop it from starting
    if port_in_use 1883 || systemctl is-active --quiet mosquitto 2>/dev/null; then
        warn "A broker already listens on port 1883 of this machine, so none is installed."
        warn "In the setup, use 127.0.0.1 with a user of that broker."
        return 0
    fi
    install_local_broker
}

# Mosquitto on this machine. Two logins, because two jobs that have no reason to share
# one: "piano" acts and is held to its own branch of the topics, "piano-rec" watches
# everything and can write nothing. A stolen recorder login listens; it cannot command.
# The broker stays on this machine unless the setup is told another machine needs it.
# Passwords are random, go to config.env only, and are written to the users file in
# plain text and hashed there with -U, so neither ever appears on a command line.
new_secret() { python3 -c 'import secrets; print(secrets.token_urlsafe(18))'; }

# A first install that stopped after option 2 (Ctrl+C, the setup screen left to time out) left
# this program's Mosquitto settings behind, with logins that only that run knew: the settings file
# is written at the end of the setup. The broker then held port 1883, so a new run found it taken
# and installed none. Our own settings with no settings file of the program are that broker: it is
# taken again, with new logins.
resume_local_broker() {
    ok "The local broker an earlier run installed and did not finish setting up is used again, with new logins"
    install_local_broker
}

install_local_broker() {
    busy "Installing the Mosquitto broker."
    apt-get install -y -qq --no-install-recommends mosquitto >/dev/null
    C_MQTT_HOST="127.0.0.1"; C_MQTT_PORT="1883"; C_MQTT_USER="piano"
    C_MQTT_PASS="$(new_secret)"
    C_MQTT_REC_USER="piano-rec"
    C_MQTT_REC_PASS="$(new_secret)"
    [ "${#C_MQTT_PASS}" -ge 16 ] && [ "${#C_MQTT_REC_PASS}" -ge 16 ] \
        || die "The broker passwords could not be created"

    # Port 1883 stays on this machine: the piano, the recorder and the command line are all here.
    # Port 9001 (websockets) answers on the network, because the status screen runs in a browser
    # on another device and connects from there. Both need a login and are held to the rules below.
    local bind="127.0.0.1 "

    ( umask 077; printf 'piano:%s\npiano-rec:%s\n' "$C_MQTT_PASS" "$C_MQTT_REC_PASS" > "$LOCAL_BROKER_USERS" )
    mosquitto_passwd -U "$LOCAL_BROKER_USERS"
    chown mosquitto:mosquitto "$LOCAL_BROKER_USERS"
    chmod 0700 "$LOCAL_BROKER_USERS"

    {
        echo "# $APP_TITLE: who may touch what. Removed by install.sh --purge."
        echo "# piano acts, and only inside its own branch ($TOPICS/)."
        echo "user piano"
        echo "topic readwrite $TOPICS/#"
        echo "# and announces its sensors to Home Assistant (MQTT discovery)"
        echo "topic write homeassistant/sensor/#"
        echo
        echo "# The recorder watches the whole broker and writes nothing."
        echo "user piano-rec"
        echo "topic read #"
        echo
        echo "# Home Assistant, when this broker is opened to it (docs/installation.md): the piano's"
        echo "# topics and its own. Its login is made by hand: sudo mosquitto_passwd $LOCAL_BROKER_USERS ha"
        echo "user ha"
        echo "topic readwrite $TOPICS/#"
        echo "topic readwrite homeassistant/#"
    } > "$LOCAL_BROKER_ACL"
    chown mosquitto:mosquitto "$LOCAL_BROKER_ACL"
    chmod 0640 "$LOCAL_BROKER_ACL"

    {
        echo "# $APP_TITLE: the local broker. Removed by install.sh --purge."
        echo "per_listener_settings true"
        echo "# each message is sent at once: a key's note never waits for the one before it to be answered"
        echo "set_tcp_nodelay true"
        echo "listener 1883 ${bind}"
        echo "allow_anonymous false"
        echo "password_file $LOCAL_BROKER_USERS"
        echo "acl_file $LOCAL_BROKER_ACL"
        echo
        echo "# the touch screen (screen/piano-status.html) speaks MQTT over websockets"
        echo "listener 9001"
        echo "protocol websockets"
        echo "allow_anonymous false"
        echo "password_file $LOCAL_BROKER_USERS"
        echo "acl_file $LOCAL_BROKER_ACL"
    } > "$LOCAL_BROKER_CONF"
    systemctl enable mosquitto >/dev/null 2>&1 || true
    systemctl restart mosquitto
    local res
    res="$(mqtt_test "$C_MQTT_HOST" "$C_MQTT_PORT" "$C_MQTT_USER" "$C_MQTT_PASS")"
    [ "$res" = "OK" ] || die "The local broker did not accept the login: $res. Details: journalctl -u mosquitto -n 20"
    res="$(mqtt_test "$C_MQTT_HOST" "$C_MQTT_PORT" "$C_MQTT_REC_USER" "$C_MQTT_REC_PASS")"
    [ "$res" = "OK" ] || die "The local broker did not accept the recorder login: $res"
    # said only once it is so: mosquitto starts without the websockets listener and logs nothing when
    # that listener cannot open (seen on a machine with IPv6 turned off), and the status screen then stays empty
    if port_answers 9001; then
        ok "The broker answers this machine on 1883, and the status screen's websockets on the network (9001)"
    else
        ok "The broker answers this machine on 1883"
        warn "Port 9001 (websockets, for the status screen) did not open. The lessons and the bridge work without it."
        warn "Details: journalctl -u mosquitto -n 20"
    fi
    C_MQTT_LOCAL="yes"
    ok "Mosquitto installed, users piano and piano-rec, rules in $LOCAL_BROKER_ACL"
}

# ----------------------------------------------------------------------
# Browser setup
# ----------------------------------------------------------------------
setup_web() {
    step "Setup screen"
    local code ip
    local again="sudo $0"
    [ "$ACTION" = "reconfigure" ] && again="$again --reconfigure"
    settle_port SETUP_PORT "the setup screen"
    code="$(printf '%06d' $(( $(od -An -N4 -tu4 /dev/urandom) % 1000000 )))"
    ip="$(lan_ip)"
    echo
    echo "  Open in a browser on any device in the same network:"
    echo
    echo "      http://${ip:-<this machine>}:$SETUP_PORT"
    echo
    echo "  One-time code:  $code"
    echo
    echo "  After saving, the setup continues here. Unused, the screen stops"
    echo "  after $((SETUP_TIMEOUT / 60)) minutes."
    echo "  No browser around? Stop with Ctrl+C and run: $again --cli"
    echo

    # The screen only collects and tests the values. It hands them back in a
    # temporary file, one "KEY<tab>value" per line, and this script writes the
    # settings file, so its format is defined in one place: write_config.
    #
    # The screen runs as $SERVICE_USER, not as root. It is an HTTP server open to
    # the network for as long as the setup lasts, and nothing it does needs root:
    # a MIDI port comes from the audio group, the broker test is network only, and
    # the answer goes into a folder of its own that belongs to that user. So a hole
    # in the screen reaches that user and no further.
    local rc=0 result key value defaults="$CONFIG" work
    local -a cmd
    work="$(mktemp -d)"
    chmod 700 "$work"
    result="$work/result"
    if [ "$C_MQTT_LOCAL" = "yes" ] || [ "$HA_DONE" = "yes" ]; then
        # the screen shows the local broker filled in; its password stays on this machine.
        # The settings file comes first, so the rest of the answers stay the defaults of a
        # second run; the broker lines are appended, and a later line wins.
        # It holds the broker password, so the screen may read it and not write it.
        # Written while the folder is still root's alone: once it is the service user's, a name
        # in it can be a link of that user's, and root would write the password through it.
        defaults="$work/defaults"
        ( umask 077
          { if [ -r "$CONFIG" ]; then cat "$CONFIG"; fi
            cfg_line MQTT_HOST "$C_MQTT_HOST"; cfg_line MQTT_PORT "$C_MQTT_PORT"
            cfg_line MQTT_USER "$C_MQTT_USER"; cfg_line MQTT_PASS "$C_MQTT_PASS"; } > "$defaults" )
        chown "root:$SERVICE_USER" "$defaults"
        chmod 640 "$defaults"
    fi
    # the screen writes its answer here, as the service user
    chown "$SERVICE_USER:$SERVICE_USER" "$work"
    cmd=("$VENV/bin/python" "$OPT_DIR/setup/setup_web.py"
         --result "$result" --defaults "$defaults" --port "$SETUP_PORT"
         --timeout "$SETUP_TIMEOUT" --title "$APP_TITLE" --repo "$REPO" --lesson-port "$LESSON_UI_PORT"
         --ha-host "$HA_HOST" --ha-where "$HA_WHERE" --ha-version "$HA_VERSION"
         --ha-name "$HA_NAME" --ha-broker "$HA_BROKER" --ha-done "$HA_DONE"
         --local-broker "$C_MQTT_LOCAL" --device "$DEVICE")
    # runuser keeps the environment, so the one-time code stays out of the command
    # line, where any user on the machine could read it with ps.
    if command -v runuser >/dev/null 2>&1 && id "$SERVICE_USER" >/dev/null 2>&1; then
        cmd=(runuser -u "$SERVICE_USER" -- "${cmd[@]}")
    else
        warn "runuser was not found, so the setup screen runs with full rights until it closes"
    fi
    # ALSA's own C library writes "ALSA lib ... open /dev/snd/seq failed" when there is no sequencer:
    # noise in the installer's output, said once in plain words earlier (the sequencer check)
    SETUP_CODE="$code" "${cmd[@]}" 2> >(grep -v '^ALSA lib ' >&2) || rc=$?
    case "$rc" in
        0) ;;
        3) rm -rf "$work"; die "The setup screen timed out. Run again: sudo $0 --reconfigure" ;;
        *) rm -rf "$work"; die "The setup screen stopped (code $rc). Try the terminal instead: $again --cli" ;;
    esac
    # the screen makes the answer as a file of its own; anything else at that name is not its answer
    if [ -L "$result" ] || [ ! -f "$result" ]; then
        rm -rf "$work"; die "The setup screen left no answer. Run again: $again"
    fi
    while IFS=$'\t' read -r key value; do
        case "$key" in
            MQTT_HOST|MQTT_PORT|MQTT_USER|MQTT_PASS|MIDI_DEVICE|KEY_LOWEST|KEY_HIGHEST|STOP_KEY|STOP_PEDAL|UI_LANG|LESSON_HOSTS|SCREEN_CODE)
                no_quote "$value" || die "The setup screen returned a value with a single quote"
                printf -v "C_$key" '%s' "$value" ;;
        esac
    done < "$result"
    rm -rf "$work"
    [ -z "${C_MIDI_DEVICE:-}" ] && warn "No keyboard set up. Everything else is installed. When it is connected: sudo $APP reconfigure"
    write_config
}

# On --reconfigure the current values become the defaults of every question.
# The settings file as text, never run: "KEY<tab>value" for each KEY=value line, with the value's
# quotes taken off ('...', "..." or none). Sourcing it ran it as root under set -u, so one line
# edited by hand that bash could not take stopped every update.
cfg_parse() {           # cfg_parse FILE
    local line key val
    while IFS= read -r line || [ -n "$line" ]; do
        [[ "$line" =~ ^[[:space:]]*(export[[:space:]]+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$ ]] || continue
        key="${BASH_REMATCH[2]}"; val="${BASH_REMATCH[3]}"
        val="${val%"${val##*[![:space:]]}"}"
        case "$val" in
            \'*\'|\"*\") val="${val:1:${#val}-2}" ;;
        esac
        printf '%s\t%s\n' "$key" "$val"
    done < "$1"
}

cfg_value() { cfg_parse "$1" | awk -F'\t' -v k="$2" '$1 == k {v = substr($0, length(k) + 2)} END {print v}'; }   # cfg_value FILE KEY: the last one

load_existing() {
    [ -r "$CONFIG" ] || return 0
    local MQTT_HOST="" MQTT_PORT="" MQTT_USER="" MQTT_PASS="" MIDI_DEVICE="" MQTT_LOCAL="no" UI_LANG="en" LESSON_HOSTS="" SCREEN_CODE="on" MQTT_ADMIN_SECRET="" MQTT_REC_USER="" MQTT_REC_PASS=""
    local DATA_DIR="" SONGS_DIR="" key value
    # LESSON_UI_PORT is not local: a port that was moved because something else had 8099 has to
    # reach the rest of the installer (the summary, a new settings file), not end with this function
    local keep_port="$LESSON_UI_PORT"
    # The keys the setup writes. A later line wins, as it would for systemd.
    while IFS=$'\t' read -r key value; do
        case "$key" in
            MQTT_HOST|MQTT_PORT|MQTT_USER|MQTT_PASS|MIDI_DEVICE|MQTT_LOCAL|UI_LANG|LESSON_HOSTS|SCREEN_CODE|MQTT_ADMIN_SECRET|MQTT_REC_USER|MQTT_REC_PASS|DATA_DIR|SONGS_DIR|LESSON_UI_PORT)
                printf -v "$key" '%s' "$value" ;;
        esac
    done < <(cfg_parse "$CONFIG")
    # the data and songs folders can be moved (docs/installation.md): a rewritten file keeps them
    C_DATA_DIR="$DATA_DIR"; C_SONGS_DIR="$SONGS_DIR"
    C_MQTT_LOCAL="$MQTT_LOCAL"
    C_MQTT_HOST="$MQTT_HOST"; C_MQTT_PORT="$MQTT_PORT"
    C_MQTT_USER="$MQTT_USER"; C_MQTT_PASS="$MQTT_PASS"
    C_MIDI_DEVICE="$MIDI_DEVICE"
    C_UI_LANG="$UI_LANG"
    C_LESSON_HOSTS="$LESSON_HOSTS"
    C_SCREEN_CODE="$SCREEN_CODE"
    C_MQTT_ADMIN_SECRET="$MQTT_ADMIN_SECRET"
    C_MQTT_REC_USER="$MQTT_REC_USER"; C_MQTT_REC_PASS="$MQTT_REC_PASS"
    case "$LESSON_UI_PORT" in ""|*[!0-9]*) LESSON_UI_PORT="$keep_port" ;; esac
    # lines added by hand (AMIDI_DEVICE and the like) go back into the rewritten file as they are,
    # whatever their quotes: AMIDI_DEVICE="hw:1,0" and MQTT_RECORD_DAYS=30 too
    C_EXTRA="$(grep -E "^[A-Za-z_][A-Za-z0-9_]*=" "$CONFIG" \
        | grep -vE "^(MQTT_HOST|MQTT_PORT|MQTT_USER|MQTT_PASS|MQTT_LOCAL|MIDI_DEVICE|KEY_LOWEST|KEY_HIGHEST|STOP_KEY|STOP_PEDAL|DATA_DIR|SONGS_DIR|LESSON_UI_PORT|UI_LANG|LESSON_HOSTS|SCREEN_CODE|MQTT_ADMIN_SECRET|MQTT_REC_USER|MQTT_REC_PASS)=" || true)"
}

# Lessons, reviews, the streak and the alarm all count days on this machine's clock.
# The time zone is the system's own setting (timedatectl), kept after every restart.
check_timezone() {
    step "Time zone"
    local tz answer
    tz="$(timedatectl show -p Timezone --value 2>/dev/null || cat /etc/timezone 2>/dev/null || echo unknown)"
    wrap 2 "  Lessons, reviews, the practice streak and the alarm clock follow this machine's clock. With a wrong time zone every day starts at the wrong hour, so reviews come early or late and the alarm rings at another time."
    echo "  Now: $tz, the time here is $(date '+%H:%M')"
    if [ ! -t 0 ]; then
        case "$tz" in UTC|Etc/UTC|unknown) warn "The time zone is $tz. To change it: sudo timedatectl set-timezone Asia/Jerusalem" ;; esac
        return 0
    fi
    while true; do
        read -r -p "  Enter keeps it, or type another, for example Asia/Jerusalem: " answer
        [ -z "$answer" ] && { ok "Time zone kept: $tz"; return 0; }
        # (22.12.2026: every other "cmd | grep -q" of this file reads the same way now, < <(cmd).)
        # 18.12.2026: the list read whole, and the answer as text: under pipefail grep -q leaving early made
        # timedatectl die of SIGPIPE and a real zone "unknown", and "Asia/.*" passed as a pattern and then failed in
        # set-timezone, under the ERR trap
        if grep -qxF -- "$answer" < <(timedatectl list-timezones 2>/dev/null); then
            timedatectl set-timezone "$answer"
            ok "Time zone set to $answer, now $(date '+%H:%M'). It is saved in the system and stays after restarts"
            return 0
        fi
        warn "Unknown time zone: $answer. The full list: timedatectl list-timezones"
    done
}

# Armonico Pi: nothing is asked here. The device's own screen asks for the language, the place,
# the time, the connection, Home Assistant and Telegram on first start. The broker is the local
# one; a Mosquitto that is already on the machine with no listeners of its own is taken over.
device_configure() {
    load_existing
    [ -n "${LESSON_UI_PORT_SET:-}" ] || settle_port LESSON_UI_PORT "the lesson screen"
    LESSON_UI_PORT_SET=1
    step "Time zone"
    ok "Kept: $(timedatectl show -p Timezone --value 2>/dev/null || echo unknown). The device's screen sets it from the place"
    step "MQTT broker"
    local others
    others="$(grep -lsE '^[[:space:]]*(listener|port)[[:space:]]' /etc/mosquitto/mosquitto.conf /etc/mosquitto/conf.d/*.conf 2>/dev/null | grep -v "/$APP.conf\$" || true)"
    [ -z "$others" ] || die "Mosquitto here already has listeners of its own ($others). Remove them or the package (sudo apt purge mosquitto), then install again"
    if grep -q '^ii' < <(dpkg-query -W -f='${db:Status-Abbrev}' mosquitto 2>/dev/null); then
        # installed before, with nothing of its own: it becomes this program's, so --purge removes it.
        # The folder is there already (create_dirs, 750 root:armonico): install -d would reset its mode
        [ -d "$ETC_DIR" ] || install -d -m 750 -o root -g "$SERVICE_USER" "$ETC_DIR"
        { cat "$PKG_LIST" 2>/dev/null || true; echo mosquitto; } | LC_ALL=C sort -u > "$PKG_LIST.tmp"
        chmod 600 "$PKG_LIST.tmp"; mv -f "$PKG_LIST.tmp" "$PKG_LIST"
        ok "The Mosquitto already installed here is taken over"
    fi
    install_local_broker
    C_MIDI_DEVICE="$DEVICE_NAME"; C_KEY_LOWEST="36"; C_KEY_HIGHEST="96"; C_STOP_KEY="0"; C_STOP_PEDAL="no"
    C_UI_LANG="${C_UI_LANG:-he}"; C_SCREEN_CODE="${C_SCREEN_CODE:-on}"
    write_config
    ok "The rest of the setup is on the device's screen"
}

configure() {
    [ "$DEVICE" = "yes" ] && [ "$ACTION" = "install" ] && { device_configure; return; }
    load_existing
    [ -n "${LESSON_UI_PORT_SET:-}" ] || settle_port LESSON_UI_PORT "the lesson screen"
    LESSON_UI_PORT_SET=1
    check_timezone
    find_home_assistant
    [ "$ACTION" = "install" ] && connect_home_assistant
    [ "$ACTION" = "install" ] && [ "$HA_DONE" != "yes" ] && choose_broker
    # --reconfigure after such a first install: the broker question is not asked again, the broker is ours
    if [ "$ACTION" = "reconfigure" ] && [ ! -f "$CONFIG" ] && [ -f "$LOCAL_BROKER_CONF" ]; then
        step "MQTT broker"
        resume_local_broker
    fi
    if [ "$MODE" = "cli" ]; then
        setup_cli
    else
        setup_web
    fi
}

# ----------------------------------------------------------------------
# Removal
# ----------------------------------------------------------------------
# The data folders as the services see them. config.env may point them
# somewhere else than the defaults, and --purge has to find them there too.
DATA_DIRS=()
find_data_dirs() {
    local d cfg_data="" cfg_songs=""
    if [ -r "$CONFIG" ]; then
        cfg_data="$(  cfg_value "$CONFIG" DATA_DIR  2>/dev/null || true)"
        cfg_songs="$( cfg_value "$CONFIG" SONGS_DIR 2>/dev/null || true)"
    fi
    DATA_DIRS=("$VAR_DIR")
    for d in "$cfg_data" "$cfg_songs"; do
        [ -n "$d" ] || continue
        d="$(realpath -m "$d")"
        case "$d/" in "$VAR_DIR"/*) continue ;; esac      # already inside the default folder
        # never a system folder, even if config.env says so by mistake
        case "$d" in
            /|/bin|/boot|/dev|/etc|/home|/lib|/lib64|/media|/mnt|/opt|/proc|/root|/run|/sbin|/srv|/sys|/tmp|/usr|/var|/var/lib)
                warn "Skipped $d: config.env points there, and it is not a folder this program owns"; continue ;;
        esac
        [ "$(dirname "$d")" = "/home" ] && { warn "Skipped $d: a home folder is never removed"; continue; }
        DATA_DIRS+=("$d")
    done
}

count_files() { find "$@" -type f 2>/dev/null | wc -l; }

# The local broker goes completely only when this program installed the package
# and no other program keeps its own settings for it.
BROKER_GOES="no"
BROKER_NEEDED="no"          # this program installed Mosquitto, and another package now needs it
PKG_REMOVE=()
plan_packages() {
    local p keep others
    PKG_REMOVE=(); BROKER_GOES="no"; BROKER_NEEDED="no"
    others="$(find /etc/mosquitto/conf.d -mindepth 1 -maxdepth 1 ! -name README ! -name "$APP.conf" 2>/dev/null || true)"
    # The settings file of this program is not required: after a plain --uninstall it is gone,
    # and the package list that was kept says the broker was installed here
    if [ -z "$others" ] && grep -qx 'mosquitto\(:.*\)\{0,1\}' "$PKG_LIST" 2>/dev/null; then
        BROKER_GOES="yes"
    fi
    [ -r "$PKG_LIST" ] || return 0
    local cand=()
    while IFS= read -r p; do
        [ -n "$p" ] || continue
        grep -q '^ii' < <(dpkg-query -W -f='${db:Status-Abbrev}' "$p" 2>/dev/null) || continue
        for keep in "${PKG_KEEP[@]}"; do [ "${p%%:*}" = "$keep" ] && continue 2; done
        [ "${p%%:*}" = "mosquitto" ] && [ "$BROKER_GOES" = "no" ] && continue
        [ "$(dpkg-query -W -f='${Essential}' "$p" 2>/dev/null)" = "yes" ] && continue
        cand+=("$p")
    done < "$PKG_LIST"
    # A package goes only when removing it takes nothing outside the list with it:
    # something installed later may depend on it. Checked with apt's dry run, and
    # repeated until nothing more drops out.
    local changed=1 extra
    while [ "$changed" -eq 1 ] && [ "${#cand[@]}" -gt 0 ]; do
        changed=0
        extra="$(outside_removals "${cand[@]}")"
        [ -z "$extra" ] && break
        local kept=()
        for p in "${cand[@]}"; do
            if [ -n "$(outside_removals_of "$p" "${cand[@]}")" ]; then changed=1; else kept+=("$p"); fi
        done
        cand=("${kept[@]}")
        # nothing single dropped out but the set still takes more: remove nothing at all
        [ "$changed" -eq 0 ] && cand=()
    done
    PKG_REMOVE=("${cand[@]}")
    # Decided after the dry run: a Mosquitto that stays because another package needs it keeps its
    # service, its settings and its data; only this program's own files in it go (remove_local_broker)
    if [ "$BROKER_GOES" = "yes" ] && grep -q '^ii' < <(dpkg-query -W -f='${db:Status-Abbrev}' mosquitto 2>/dev/null) \
       && ! grep -qx 'mosquitto\(:.*\)\{0,1\}' < <(printf '%s\n' "${PKG_REMOVE[@]}"); then
        BROKER_GOES="no"; BROKER_NEEDED="yes"
    fi
    return 0
}

# the packages apt would remove for "purge ARGS" that are not among SET (names without :arch)
_apt_removals() { { apt-get -s purge "$@" 2>/dev/null || true; } | awk '/^(Purg|Remv) / {sub(/:.*/, "", $2); print $2}' | LC_ALL=C sort -u; }
_names() { printf '%s\n' "$@" | sed 's/:.*//' | LC_ALL=C sort -u; }
outside_removals() { LC_ALL=C comm -23 <(_apt_removals "$@") <(_names "$@"); }
outside_removals_of() { local one="$1"; shift; LC_ALL=C comm -23 <(_apt_removals "$one") <(_names "$@"); }

remove_packages() {
    [ "${#PKG_REMOVE[@]}" -gt 0 ] || { ok "No system packages to remove"; return 0; }
    local users
    users="$(package_sysusers "${PKG_REMOVE[@]}")"
    if apt-get purge -y -qq "${PKG_REMOVE[@]}" >/dev/null 2>&1; then
        ok "${#PKG_REMOVE[@]} system packages this program installed removed"
        # a service that ran while its package went (rtkit-daemon) stays listed as failed until the next boot
        systemctl reset-failed >/dev/null 2>&1 || true
    else
        warn "The system packages could not be removed. By hand: sudo apt-get purge ${PKG_REMOVE[*]}"
    fi
    remove_package_users "$users"
    # user units the device enabled for every user (pipewire.socket and the like) point at
    # files that went with their packages: the links left behind go too
    find /etc/systemd/user -xtype l -delete 2>/dev/null || true
}

# The system users and groups the packages declare in sysusers.d (polkitd, for one). Debian
# keeps such a user when its package is purged, so they are read before the purge and removed after.
package_sysusers() {
    local p f
    # never fails: most packages have no sysusers.d file, and grep finding nothing must not stop
    # the purge (set -e, pipefail and the ERR trap reach into this substitution)
    for p in "$@"; do
        while IFS= read -r f; do
            case "$f" in */sysusers.d/*.conf) [ ! -f "$f" ] || awk '$1 == "u" || $1 == "g" {print $1, $2}' "$f" || true ;; esac
        done < <(dpkg -L "$p" 2>/dev/null || true)
    done | LC_ALL=C sort -u
    return 0
}

# Each one goes only when its package is gone and nothing runs as it any more.
remove_package_users() {
    local kind name n=0
    [ -n "$1" ] || return 0
    while read -r kind name; do
        [ -n "$name" ] || continue
        # the base groups the system's own files use stay, whoever declares them
        case "$name" in root|audio|video|render|input|plugdev|netdev|i2c|gpio|spi|dialout|kvm|users|nogroup|nobody) continue ;; esac
        if [ "$kind" = "u" ] && getent passwd "$name" >/dev/null; then
            [ "$(getent passwd "$name" | cut -d: -f3)" -ge 100 ] 2>/dev/null || continue
            pgrep -u "$name" >/dev/null 2>&1 && continue
            # a file it still owns would go to the next user given the same number: then it stays
            [ -n "$(find / -xdev -user "$name" -print -quit 2>/dev/null)" ] && continue
            userdel "$name" 2>/dev/null && n=$((n + 1))
        fi
        # a group with members, or one below 100, stays
        if getent group "$name" >/dev/null && [ -z "$(getent group "$name" | cut -d: -f4)" ] \
           && [ "$(getent group "$name" | cut -d: -f3)" -ge 100 ] 2>/dev/null \
           && [ -z "$(find / -xdev -group "$name" -print -quit 2>/dev/null)" ]; then
            groupdel "$name" 2>/dev/null || true
        fi
    done <<< "$1"
    [ "$n" -gt 0 ] && ok "$n system users the packages had made removed"
    return 0
}

# The folder the project was unpacked in goes too, with whatever else was put in it, unless it is a
# system or home folder, one of the person's own folders, or a git checkout with uncommitted changes.
REPO_GOES="no"
REPO_KEEP_WHY=""
plan_repo_dir() {
    local d="$REPO_DIR" f
    REPO_GOES="no"; REPO_KEEP_WHY=""
    if [ "$d" = "$OPT_DIR" ] || [ "${ARMONICO_FULL_RESET:-}" = "yes" ]; then
        # run by the armonico command, or by the device's full reset from its copy in /var/lib/armonico-reset:
        # the folder the project was unpacked in was recorded at install
        d="$(head -1 "$ETC_DIR/source_dir" 2>/dev/null || true)"
        [ -n "$d" ] && [ -d "$d" ] || return 0
    fi
    d="$(realpath -m "$d")"
    REPO_DIR="$d"
    case "$d" in
        /|/bin|/boot|/dev|/etc|/home|/lib|/lib64|/media|/mnt|/opt|/proc|/root|/run|/sbin|/srv|/sys|/tmp|/usr|/usr/*|/var|/var/*)
            REPO_KEEP_WHY="it is a system folder"; return 0 ;;
    esac
    [ "$(dirname "$d")" = "/home" ] && { REPO_KEEP_WHY="it is a home folder"; return 0; }
    for f in install.sh VERSION lessons/piano_game.py; do
        [ -f "$d/$f" ] || { REPO_KEEP_WHY="it does not look like a copy of this project"; return 0; }
    done
    # the project was unpacked straight into a folder that holds a person's own things
    case "$(basename "$d")" in Desktop|Documents|Downloads|Pictures|Music|Videos|Public|Templates)
        REPO_KEEP_WHY="it looks like one of your own folders. Unpack the project in a folder of its own"; return 0 ;;
    esac
    for f in .bashrc .profile .ssh .config Documents; do
        [ -e "$d/$f" ] && { REPO_KEEP_WHY="it holds $f, so it is not a folder made for the project"; return 0; }
    done
    # Whatever else was put in that folder goes with it: it is the folder the project was unpacked in.
    # Only a git checkout with changes that were never committed stays.
    # git is asked as the folder's owner: as root it refuses a checkout of another user's (exit 128,
    # "dubious ownership") and says nothing, which read as no changes. Run as root with that check
    # turned off, it would run whatever that checkout's own git settings name. A git that cannot
    # answer, or no git at all, keeps the folder.
    if [ -d "$d/.git" ]; then
        local owner changes rc=0
        owner="$(stat -c %U "$d" 2>/dev/null || true)"
        if ! command -v git >/dev/null; then
            rc=1
        elif [ "$owner" = "root" ]; then
            changes="$(git --no-optional-locks -C "$d" status --porcelain 2>/dev/null)" || rc=$?
        else
            changes="$(runuser -u "$owner" -- git --no-optional-locks -C "$d" status --porcelain 2>/dev/null)" || rc=$?
        fi
        if [ "$rc" -ne 0 ]; then
            REPO_KEEP_WHY="it is a git checkout and git could not tell whether it has local changes"; return 0
        fi
        if [ -n "$changes" ]; then
            REPO_KEEP_WHY="it has local changes in git"; return 0
        fi
    fi
    REPO_GOES="yes"
}

# Shows exactly what --purge is about to delete and waits for the word DELETE.
confirm_purge() {
    local d recs songs size
    step "About to remove $APP_TITLE and ALL of its data"
    recs=0; songs=0
    for d in "${DATA_DIRS[@]}"; do
        [ -d "$d" ] || continue
        recs=$((recs + $(find "$d" -path '*/recordings/*' -name '*.json' -type f 2>/dev/null | wc -l)))
        songs=$((songs + $(find "$d" -name '*.mid' -not -path '*/recordings/*' -type f 2>/dev/null | wc -l)))
        size="$(du -sh "$d" 2>/dev/null | cut -f1)"
        echo "  ${C_RED}✘${C_OFF} $d  (${size:-0}, $(count_files "$d") files)"
    done
    echo "  ${C_RED}✘${C_OFF} $ETC_DIR  (settings and the MQTT password)"
    echo "  ${C_RED}✘${C_OFF} $OPT_DIR  (the program)"
    echo "  ${C_RED}✘${C_OFF} the services ${SERVICES[*]} ${OPTIONAL_SERVICES[*]}, the user $SERVICE_USER, /run/$APP"
    echo "  ${C_RED}✘${C_OFF} the retained $TOPICS/ messages on the MQTT broker"
    if [ "$BROKER_GOES" = "yes" ]; then
        echo "  ${C_RED}✘${C_OFF} the local broker this program installed (Mosquitto and its data, removed completely)"
    elif [ "$BROKER_NEEDED" = "yes" ] && [ -f "$LOCAL_BROKER_CONF" ]; then
        echo "  ${C_RED}✘${C_OFF} this program's settings in the local broker. Mosquitto itself, its settings and its data stay: another package needs it"
    elif [ -f "$LOCAL_BROKER_CONF" ]; then
        echo "  ${C_RED}✘${C_OFF} this program's settings in the local broker (Mosquitto itself stays)"
    elif [ "$BROKER_NEEDED" = "yes" ]; then
        echo "  Mosquitto stays, with its settings and its data: another package needs it"
    fi
    [ "${#PKG_REMOVE[@]}" -gt 0 ] && echo "  ${C_RED}✘${C_OFF} system packages this program installed: $(wrap 6 "${PKG_REMOVE[*]}")"
    [ "$REPO_GOES" = "yes" ] && echo "  ${C_RED}✘${C_OFF} $REPO_DIR  (the copy of the project this installer runs from)"
    echo
    printf '  %sThis deletes %s lesson recordings, %s songs (including every uploaded one),\n' "$C_YELLOW" "$recs" "$songs"
    printf '  the lesson progress and history, the shortcuts and the settings.\n'
    printf '  It cannot be undone.%s\n' "$C_OFF"
    echo "  To keep a copy first:"
    echo "    (umask 077; sudo tar czf ~/$APP-backup.tar.gz ${DATA_DIRS[*]} $ETC_DIR)"
    echo
    [ "$ASSUME_YES" = "yes" ] && { warn "--yes given, not asking"; return 0; }
    [ -t 0 ] || die "No terminal to ask in, so nothing was removed. To purge without the question: sudo $0 --purge --yes"
    local answer
    read -r -p "  Type DELETE to remove everything, anything else cancels: " answer
    [ "$answer" = "DELETE" ] || die "Canceled, nothing was removed"
}

# --uninstall deletes the same data as --purge (songs, recordings, progress, settings), so it asks the
# same way. --yes skips the question.
confirm_uninstall() {
    local d recs=0 songs=0
    for d in "${DATA_DIRS[@]}"; do
        [ -d "$d" ] || continue
        recs=$((recs + $(find "$d" -path '*/recordings/*' -name '*.json' -type f 2>/dev/null | wc -l)))
        songs=$((songs + $(find "$d" -name '*.mid' -not -path '*/recordings/*' -type f 2>/dev/null | wc -l)))
    done
    step "About to remove $APP_TITLE and its data"
    printf '  %sThis deletes %s lesson recordings, %s songs (including every uploaded one),\n' "$C_YELLOW" "$recs" "$songs"
    printf '  the lesson progress and history, the shortcuts and the settings.\n'
    printf '  It cannot be undone.%s\n' "$C_OFF"
    echo "  To keep a copy first:"
    echo "    (umask 077; sudo tar czf ~/$APP-backup.tar.gz ${DATA_DIRS[*]} $ETC_DIR)"
    echo
    [ "$ASSUME_YES" = "yes" ] && { warn "--yes given, not asking"; return 0; }
    [ -t 0 ] || die "No terminal to ask in, so nothing was removed. To remove without the question: sudo $0 --uninstall --yes"
    local answer
    read -r -p "  Type DELETE to remove it, anything else cancels: " answer
    [ "$answer" = "DELETE" ] || die "Canceled, nothing was removed"
}

# The bridge keeps its state on the broker as retained messages, so Home Assistant
# would go on showing it after the program is gone. An empty retained message
# deletes one. The login comes from config.env through the environment, never argv.
# A plain --uninstall that could not reach the broker keeps its login, root only, in $BROKER_KEEP:
# the retained messages are still there, and a later --purge clears them with it and deletes it.
BROKER_KEEP="$ETC_DIR/broker.env"
RETAINED_CLEARED="no"
# Every broker this machine was set up with: the one in use, and the other connection saved for the switch
# (/etc/armonico/modes: a device that moved from the local broker to an external one, or back). Before, only the
# broker in use was cleared, so after a switch the other broker kept the piano's retained messages and Home
# Assistant went on showing the device after a reset or a purge.
clear_retained_mqtt() {
    local cfg="$CONFIG" f key seen=" " any="no"
    [ -r "$cfg" ] || cfg="$BROKER_KEEP"
    for f in "$cfg" "$(dirname "$CONFIG")"/modes/*.env; do
        [ -r "$f" ] || continue
        key="$(cfg_value "$f" MQTT_HOST):$(cfg_value "$f" MQTT_PORT)"
        [ "$key" != ":" ] || continue
        case "$seen" in *" $key "*) continue ;; esac
        seen="$seen$key "
        any="yes"
        clear_retained_on "$f"
    done
    [ "$any" = "yes" ] || warn "Retained MQTT messages not cleared (no settings left). By hand: mosquitto_sub -t '$TOPICS/#' --retained-only -v"
    return 0
}

clear_retained_on() {     # clear_retained_on SETTINGS_FILE: the piano's retained messages on that file's broker
    local res cfg="$1" where
    where="$(cfg_value "$cfg" MQTT_HOST):$(cfg_value "$cfg" MQTT_PORT)"
    if [ ! -x "$VENV/bin/python" ] || [ ! -f "$OPT_DIR/cli/armonico.py" ]; then
        clear_retained_mqtt_clients "$cfg"      # the program was already removed with --uninstall
        return 0
    fi
    # the one clearing there is (cli/armonico.py clear_broker): this piano's topics ($TOPICS/) and its sensors
    res="$(DEVICE="$DEVICE" "$VENV/bin/python" "$OPT_DIR/cli/armonico.py" clear-broker "$cfg" 2>&1 | tail -1)" || true
    case "$res" in
        "OK "*) ok "${res#OK } retained MQTT messages cleared from the broker at $where"; RETAINED_CLEARED="yes" ;;
        *)      warn "Retained MQTT messages not cleared at $where: ${res#FAIL }" ;;
    esac
}

# The same without the Python environment, with the mosquitto clients the installer
# added. Their options go in a private file read through XDG_CONFIG_HOME, so the
# password stays out of the process list here too.
clear_retained_mqtt_clients() {     # clear_retained_mqtt_clients SETTINGS_FILE
    local cfg="$1"
    command -v mosquitto_sub >/dev/null && command -v mosquitto_pub >/dev/null || {
        warn "Retained MQTT messages not cleared: mosquitto-clients is missing"; return 0; }
    local tmp t n=0 host port user pass
    host="$(cfg_value "$cfg" MQTT_HOST)"
    port="$(cfg_value "$cfg" MQTT_PORT)"; port="${port:-1883}"
    user="$(cfg_value "$cfg" MQTT_USER)"
    pass="$(cfg_value "$cfg" MQTT_PASS)"
    tmp="$(mktemp -d)"; chmod 700 "$tmp"
    {
        printf -- '-h %s\n-p %s\n' "$host" "${port:-1883}"
        [ -n "$user" ] && printf -- '-u %s\n-P %s\n' "$user" "$pass"
    } > "$tmp/mosquitto_sub"
    cp "$tmp/mosquitto_sub" "$tmp/mosquitto_pub"
    local list rc=0
    list="$(XDG_CONFIG_HOME="$tmp" timeout 8 mosquitto_sub -t "$TOPICS/#" --retained-only -F '%t' -W 3 2>&1)" || rc=$?
    # 27 is the normal end of -W: the retained messages came and the wait ran out
    if [ "$rc" -ne 0 ] && [ "$rc" -ne 27 ]; then
        rm -rf "$tmp"
        warn "Retained MQTT messages not cleared: ${list:-the broker did not answer}"
        return 0
    fi
    # the sensors the piano announced to Home Assistant, so the device goes from there too
    list="$list"$'\n'"$(XDG_CONFIG_HOME="$tmp" timeout 8 mosquitto_sub -t 'homeassistant/+/+/config' --retained-only -F '%t' -W 3 2>/dev/null || true)"
    while IFS= read -r t; do
        case "$t" in "$TOPICS"/*) ;; homeassistant/*/"$HA_UID"*/config) ;; *) continue ;; esac
        XDG_CONFIG_HOME="$tmp" mosquitto_pub -t "$t" -r -n -q 1 2>/dev/null && n=$((n + 1))
    done <<< "$list"
    rm -rf "$tmp"
    ok "$n retained MQTT messages cleared from the broker"
    RETAINED_CLEARED="yes"
}

# The broker installed by choose_broker. When this program installed the package and
# no other program left settings next to ours (BROKER_GOES), the broker goes completely:
# the service stops, the package and the dependencies it brought are purged with the
# other packages, and its data and log folders are removed, so no trace of MQTT is left.
# Otherwise only our settings are removed and Mosquitto stays.
remove_local_broker() {
    [ -f "$LOCAL_BROKER_CONF" ] || return 0
    rm -f "$LOCAL_BROKER_CONF" "$LOCAL_BROKER_USERS" "$LOCAL_BROKER_ACL"
    if [ "$BROKER_GOES" = "yes" ]; then
        systemctl disable --now mosquitto 2>/dev/null || true
        ok "The local broker stopped, it is removed with the packages"
    else
        systemctl restart mosquitto 2>/dev/null || true
        ok "The local broker's settings removed; Mosquitto stays, other settings use it"
    fi
}

# What stays in Home Assistant. Removing it there would need an access token at the moment of
# the removal, would delete things that may have been edited since, and would fail when Home
# Assistant is not reachable. So it is listed, with where each item is.
ha_leftovers() {
    echo
    echo "  Outside this machine, in Home Assistant, which is left as it is:"
    echo "    - Settings, Automations: the 5 named \"Piano: ...\", and the blueprints under \"piano\""
    echo "    - Settings, Devices & services, Helpers: piano_alarm_stop, piano_log_chat_id, piano_alert_chat_id, piano_last_played"
    echo "    - Settings, Devices & services, MQTT: the device \"Piano\" (Delete). Its 29 sensors go with it"
    echo "    - Settings, People, Users: the user armonicopiano (the tab shows with Advanced mode on in your profile)"
    echo "    - Settings, Apps: the Mosquitto broker app, when nothing else uses it"
    echo "    - The Telegram bot is Home Assistant's own integration, and stays until it is removed there"
    echo "  Nothing of it stops working harmfully: the sensors only stay empty. Where to click, in detail:"
    echo "  https://github.com/${REPO:-vestacorelabs/armonico}/blob/main/docs/home-assistant.md#taking-it-out-again"
}

uninstall() {
    local purge="$1" s d
    # Both paths clear the machine of everything this program put on it and then remove
    # the folder the installer was run from, last of all. plan_repo_dir decides whether
    # removing that folder is safe: a system folder, a home folder, a folder holding
    # anything that is not part of the project, or a checkout with local changes stays.
    # --purge goes further: the system packages, Mosquitto itself and the retained
    # messages on the broker, and it asks before any of it.
    plan_repo_dir
    find_data_dirs
    if [ "$purge" = "yes" ]; then
        plan_packages
        confirm_purge
    else
        confirm_uninstall
    fi
    step "Removing $APP_TITLE"
    for s in "${SERVICES[@]}" "${OPTIONAL_SERVICES[@]}" "$APP-update.path" "$APP-reset.path" "$APP-keyboard.path" "$APP-device-mode.path" "$APP-device-fix.path" "$APP-device-backup.path" "$APP-device-request.path" "$APP-device-hdmi-audio" "$APP-boot-mark.service" "$APP-sampler.timer" "$APP-fan.service"; do
        systemctl disable --now "$s" 2>/dev/null || true
    done
    rm -f "$UNIT_DIR/$APP-update.path" "$UNIT_DIR/$APP-update.service" "$UNIT_DIR/$APP-reset.path" "$UNIT_DIR/$APP-reset.service" \
          "$UNIT_DIR/$APP-keyboard.path" "$UNIT_DIR/$APP-keyboard.service" \
          "$UNIT_DIR/$APP-device-mode.path" "$UNIT_DIR/$APP-device-mode.service" \
          "$UNIT_DIR/$APP-device-fix.path" "$UNIT_DIR/$APP-device-fix.service" \
          "$UNIT_DIR/$APP-device-backup.path" "$UNIT_DIR/$APP-device-backup.service" \
          "$UNIT_DIR/$APP-device-request.path" "$UNIT_DIR/$APP-device-request.service" \
          "$UNIT_DIR/$APP-device-hdmi-audio.service" "$UNIT_DIR/$APP-boot-mark.service" \
          "$UNIT_DIR/$APP-sampler.service" "$UNIT_DIR/$APP-sampler.timer" "$UNIT_DIR/$APP-fan.service"
    # after the services stop, so the bridge cannot publish its state again
    clear_retained_mqtt          # both ways: the piano's retained messages and its sensors go from the broker, so Home Assistant forgets the device
    for s in "${SERVICES[@]}" "${OPTIONAL_SERVICES[@]}"; do
        rm -f "$UNIT_DIR/$s.service"
        [ "$purge" = "yes" ] && rm -rf "${UNIT_DIR:?}/$s.service.d"    # overrides made with systemctl edit
        systemctl reset-failed "$s" 2>/dev/null || true
    done
    systemctl daemon-reload 2>/dev/null || true
    remove_device_system
    revert_system_changes
    rm -rf "${OPT_DIR:?}" "/etc/modules-load.d/$APP.conf" "/etc/udev/rules.d/60-$APP-seq.rules" "/run/${APP:?}" "/usr/local/bin/${APP:?}"
    ok "Program and services removed"
    # The data, the settings and the user go either way. Nothing of this program is left
    # behind to be found months later by someone who no longer knows what it was.
    for d in "${DATA_DIRS[@]}"; do rm -rf "${d:?}"; done
    remove_local_broker
    # A plain --uninstall keeps the list of packages the installer added (no password in it), so a
    # later --purge still knows which ones are this program's, Mosquitto among them
    local pkg_keep="" broker_keep="" from k
    if [ "$purge" != "yes" ] && [ -s "$PKG_LIST" ]; then
        pkg_keep="$(mktemp)"; cp "$PKG_LIST" "$pkg_keep"
    fi
    # The broker did not answer: its retained messages are still there, and its login stays (root
    # only) for a later --purge to clear them. Not for the local broker, whose logins went with it above.
    if [ "$purge" != "yes" ] && [ "$RETAINED_CLEARED" != "yes" ]; then
        from="$CONFIG"; [ -r "$from" ] || from="$BROKER_KEEP"
        if [ -r "$from" ] && [ "$(cfg_value "$from" MQTT_LOCAL)" != "yes" ] && [ -n "$(cfg_value "$from" MQTT_HOST)" ]; then
            broker_keep="$(mktemp)"
            { for k in MQTT_HOST MQTT_PORT MQTT_USER MQTT_PASS; do cfg_line "$k" "$(cfg_value "$from" "$k")"; done
              # the Armonico Pi's: a later --purge clears its pianoDevice/ topics, not piano/ (lessons/piano_topics.py)
              [ "$DEVICE" = "yes" ] && cfg_line DEVICE yes; } > "$broker_keep"
        fi
    fi
    rm -rf "${ETC_DIR:?}"
    if [ -n "$pkg_keep" ] || [ -n "$broker_keep" ]; then
        install -d -m 700 "$ETC_DIR"
    fi
    if [ -n "$pkg_keep" ]; then
        install -m 600 "$pkg_keep" "$PKG_LIST"; rm -f "$pkg_keep"
    fi
    if [ -n "$broker_keep" ]; then
        install -m 600 "$broker_keep" "$BROKER_KEEP"; rm -f "$broker_keep"
        warn "The broker's login is kept in $BROKER_KEEP (root only), so that --purge can clear the retained messages later; --purge deletes it"
    fi
    # userdel refuses a user with a process left (the device's PipeWire session can outlive its service
    # by a moment): those go first, and it is tried again once
    if ! userdel "$SERVICE_USER" 2>/dev/null && id "$SERVICE_USER" >/dev/null 2>&1; then
        loginctl terminate-user "$SERVICE_USER" >/dev/null 2>&1 || true
        pkill -KILL -u "$SERVICE_USER" 2>/dev/null || true
        sleep 1
        userdel "$SERVICE_USER" 2>/dev/null || true
    fi
    getent group "$SERVICE_USER" >/dev/null && groupdel "$SERVICE_USER" 2>/dev/null || true
    if id "$SERVICE_USER" >/dev/null 2>&1; then
        ok "Recordings, songs, progress, history, shortcuts and settings removed"
        warn "The service user $SERVICE_USER could not be removed. By hand: sudo userdel $SERVICE_USER"
    else
        ok "Recordings, songs, progress, history, shortcuts, settings and the service user removed"
    fi
    if [ "$purge" = "yes" ]; then
        # the broker is stopped before its package goes: a process that outlives the package
        # keeps port 1883, and the next install finds the port taken
        if [ "$BROKER_GOES" = "yes" ]; then
            systemctl disable --now mosquitto 2>/dev/null || true
        fi
        remove_packages
        # the offline kit goes with a purge; the full reset keeps it, it installs from it
        [ "${ARMONICO_FULL_RESET:-}" = "yes" ] || rm -rf "${KIT:?}"
        if [ "$BROKER_GOES" = "yes" ]; then
            pkill -x mosquitto 2>/dev/null || true
            rm -rf /etc/mosquitto /var/lib/mosquitto /var/log/mosquitto
            systemctl reset-failed mosquitto 2>/dev/null || true
            systemctl daemon-reload 2>/dev/null || true
        fi
        wrap 2 "  Left on purpose: ${PKG_KEEP[*]}, and packages that were on the machine before or that something else now needs. The service's lines in the system journal age out by themselves."
        ha_leftovers
    else
        wrap 2 "  Still installed: the system packages the installer added, and Mosquitto itself if it was installed here. Their list is kept in $PKG_LIST. Removing those too: unpack the project again and run --purge."
        ha_leftovers
    fi
    # Last of all, once nothing on the machine needs it any more.
    remove_repo_dir
}

# The folder the installer was run from, once nothing on the machine needs it.
remove_repo_dir() {
    if [ "$REPO_GOES" = "yes" ]; then
        cd /
        rm -rf -- "${REPO_DIR:?}"
        ok "The project folder $REPO_DIR removed. The shell may still sit in it: cd ~"
    elif [ -n "$REPO_KEEP_WHY" ]; then
        ok "Kept the project folder $REPO_DIR: $REPO_KEEP_WHY"
    fi
}

# ----------------------------------------------------------------------
# The Armonico Pi device (--device): 13 keys and 4 buttons on GPIO,
# sound on the headphone jack, the PiTFT50 screen on DSI. docs/armonico-pi.md
# ----------------------------------------------------------------------
DEVICE_VENV="$OPT_DIR/device-venv"
# GStreamer provides ordinary, timestamped A/V playback for device video. The picture is
# handed to pygame for the Armonico UI, but audio and video stay in one playbin pipeline.
DEVICE_APT=(python3-gpiozero python3-lgpio python3-pygame python3-numpy ffmpeg fonts-dejavu-core python3-gi python3-gst-1.0 gstreamer1.0-alsa gstreamer1.0-plugins-base gstreamer1.0-plugins-good gstreamer1.0-libav)
# backup and restore over the network (device/backup.py): SMB shares, and SFTP with a password
DEVICE_APT+=(smbclient sshpass openssh-client alsa-utils exfatprogs ntfs-3g dosfstools)
# the sound server of Raspberry Pi OS's own desktop, without the desktop
DEVICE_APT+=(pipewire pipewire-alsa pipewire-bin wireplumber)
# real-time priority for PipeWire's sound thread, as on the desktop: without it, a busy screen (the 24"
# drawn in Python) held the thread back, the HDMI output ran dry, and its sound came out harsh and torn
DEVICE_APT+=(rtkit)
# the video's sound through pulsesink and pipewire-pulse, as on the desktop: pulsesink keeps a ring buffer
# of its own (GstAudioBaseSink) and had no dropouts in 4 runs on the Pi, while pipewiresink, which sends
# each buffer only when it is due, dropped 2 to 8 times in 15 seconds. pipewiresink stays the fallback.
DEVICE_APT+=(gstreamer1.0-pipewire pipewire-pulse gstreamer1.0-pulseaudio)
# pactl: several outputs at once (a combine sink, device/ui/audio.py) and the screen recording's sound
DEVICE_APT+=(pulseaudio-utils)
# Bluetooth headphones and speakers: BlueZ, and PipeWire's own Bluetooth module (A2DP), driven from the screen
# (device/ui/views_bt.py, root action bt-*)
DEVICE_APT+=(bluez libspa-0.2-bluetooth)
# the Raspberry Pi radio is attached by pi-bluetooth (hciuart / bthelper); already there on Raspberry Pi OS images
if grep -qs "Raspberry Pi" /proc/device-tree/model && apt-cache show pi-bluetooth >/dev/null 2>&1; then
    DEVICE_APT+=(pi-bluetooth)
fi
# the login manager that starts the screen in a real login session, as a desktop does (system/screen.service)
DEVICE_APT+=(greetd)
DEVICE_PY=("alsa-midi>=1.0.4" "paho-mqtt>=2.0,<3" "fonttools>=4.40" "brotli>=1.0")
# the screens (device/ui): Hebrew in display order, the real sky, the Hebrew date offline
DEVICE_PY+=("python-bidi>=0.4" "astronomy-engine>=2.1" "pyluach>=2.2")
VIRMIDI_CARD=7                       # a fixed card number, so AMIDI_DEVICE can name it (hw:7,0)
BOOT_CONFIG="/boot/firmware/config.txt"
DEVICE_REBOOT="no"

# What --device changed outside the program's folders, in $DEVICE_STATE, so --uninstall and
# --purge put it back. Written on the first device install and kept by every later run, so
# the state from before the device stays the one recorded.
device_state() { sed -n "s/^$1='\(.*\)'\$/\1/p" "$DEVICE_STATE" 2>/dev/null | tail -1; }

# Five keys sit on the SPI pins (GPIO 7 to 11): with SPI on, the kernel holds them and those keys are dead.
# Turned off, and noted, so --uninstall turns it on again
spi_off() {
    grep -q '^dtparam=spi=on' "$BOOT_CONFIG" || return 0
    grep -q "^SPI_WAS_ON=" "$DEVICE_STATE" 2>/dev/null || cfg_line SPI_WAS_ON "yes" >> "$DEVICE_STATE"
    if command -v raspi-config >/dev/null; then raspi-config nonint do_spi 1 || true; fi
    grep -q '^dtparam=spi=on' "$BOOT_CONFIG" && sed -i 's/^dtparam=spi=on/#dtparam=spi=on/' "$BOOT_CONFIG"
    DEVICE_REBOOT="yes"
    ok "SPI turned off, so GPIO 7 to 11 are free for the keys"
}

device_setup() {
    step "Armonico Pi device"
    if [ ! -f "$DEVICE_STATE" ]; then
        local i2c_was="no" asound_was="no" uart_was="no"
        grep -qs '^dtparam=i2c_arm=on' "$BOOT_CONFIG" && i2c_was="yes"
        grep -qs '^enable_uart=1' "$BOOT_CONFIG" && uart_was="yes"
        [ -e /etc/asound.conf ] && asound_was="yes"
        {
            echo "# $APP_TITLE: this machine is an Armonico Pi (install.sh --device). Read by --uninstall and --purge"
            cfg_line DEVICE_INSTALL "yes"
            cfg_line I2C_WAS_ON "$i2c_was"
            cfg_line UART_WAS_ON "$uart_was"
            cfg_line ASOUND_WAS_THERE "$asound_was"
        } > "$DEVICE_STATE"
        chmod 640 "$DEVICE_STATE"
        chown "root:$SERVICE_USER" "$DEVICE_STATE"
    fi
    local key val
    for key in DEVICE_KIND DEVICE_SCREEN; do
        val="${!key}"
        if grep -q "^$key=" "$DEVICE_STATE"; then
            sed -i "s/^$key=.*/$key='$val'/" "$DEVICE_STATE"
        else
            cfg_line "$key" "$val" >> "$DEVICE_STATE"
        fi
    done
    case "$DEVICE_KIND:$DEVICE_SCREEN" in
        pi:*)       ok "Found: a Raspberry Pi. The full Armonico Pi: keys and buttons on GPIO, the screen on DSI" ;;
        android:*)  ok "Found: a Linux container on Android. No GPIO and no boot settings; the screen is a window (armonico screen)" ;;
        *:kms)      ok "Found: a Linux machine with no desktop. No GPIO and no boot settings; the screen starts at boot on the connected screen" ;;
        *)          ok "Found: a Linux machine with a desktop. No GPIO and no boot settings; the screen is a window (armonico screen)" ;;
    esac
    # Armonico Pi is made for a Pi 4 or newer. An older one is installed the same way, with a warning
    if [ "$DEVICE_KIND" = pi ] \
            && ! grep -qsaE "Raspberry Pi (4|5|400|500)|Compute Module (4|5)" /proc/device-tree/model; then
        warn "This Pi is older than a Pi 4 and is not recommended: 1 GB of memory is too little. A Pi 4 or newer with at least 2 GB is better. The install continues"
    # a newer one with 1 GB (it reports about 900 MB, a 2 GB one about 1800): the same, a warning only
    elif [ "$DEVICE_KIND" = pi ] \
            && awk '/^MemTotal:/ {mb = int($2 / 1024)} END {exit !(mb > 0 && mb < 1500)}' /proc/meminfo 2>/dev/null; then
        warn "This Pi has 1 GB of memory and is not recommended: it is too little. A Pi with at least 2 GB is better. The install continues"
    fi
    if [ "$DEVICE_KIND" != pi ]; then
        # pi-bluetooth is the Pi's radio. greetd lights the screen at boot, only where there is no desktop: where
        # there is one, it and its login manager are left alone. xhost lets the screen program, which runs as
        # $SERVICE_USER, draw on the user's display
        local keep=() p
        for p in "${DEVICE_APT[@]}"; do
            case "$p" in
                pi-bluetooth) ;;
                greetd) [ "$DEVICE_SCREEN" = kms ] && keep+=("$p") ;;
                *) keep+=("$p") ;;
            esac
        done
        DEVICE_APT=("${keep[@]}")
        [ "$DEVICE_SCREEN" = window ] && DEVICE_APT+=(x11-xserver-utils)
        # Some packages live only in Raspberry Pi OS's own repository (python3-lgpio): on plain Debian or Ubuntu
        # apt-get stopped at "Unable to locate package" and the whole install with it. Those are left out here;
        # the screen runs without them (no GPIO keys, armonico_pi.py says so in its log)
        local pkg have=() missing=()
        for pkg in "${DEVICE_APT[@]}"; do
            if apt-cache show "$pkg" >/dev/null 2>&1; then have+=("$pkg"); else missing+=("$pkg"); fi
        done
        if [ "${#missing[@]}" -gt 0 ]; then
            warn "Not in this system's repositories, left out: ${missing[*]}"
            DEVICE_APT=("${have[@]}")
        fi
    fi
    # greetd's own service, as it was before this program's first device install: --uninstall puts it back
    if [ "$DEVICE_SCREEN" = kms ]; then
        local greetd_was="absent"
        if grep -q '^ii' < <(dpkg-query -W -f='${db:Status-Abbrev}' greetd 2>/dev/null); then
            greetd_was="$(systemctl is-enabled greetd.service 2>/dev/null || true)"
        fi
        change_add GREETD_WAS "${greetd_was:-unknown}" once
    fi
    busy "Installing the device's system packages (GPIO, pygame, ffmpeg, GStreamer). ffmpeg alone brings dozens of packages, so on a fresh Lite system this takes several minutes." "$APT_WATCH"
    apt-get install -y -qq --no-install-recommends "${DEVICE_APT[@]}" >/dev/null
    # an HDMI monitor's own backlight through its cable (device/root_actions.py ddc_brightness). Without the
    # package the brightness on such a screen is drawn, as before: never a reason to stop the install
    apt-get install -y -qq --no-install-recommends ddcutil >/dev/null 2>&1 || true
    # a Japanese font for the anime teacher's lines and their notes (20.12.2026: they showed as "?"). Without it
    # the Japanese shows as "?", as before: never a reason to stop the install
    apt-get install -y -qq --no-install-recommends fonts-ipafont-gothic >/dev/null 2>&1 || true
    # the downloaded packages are installed now: about 150 MB of .deb files left in apt's cache. The offline
    # kit keeps them first (kit_build_debs), then the cache is cleaned
    kit_build_debs
    apt-get clean >/dev/null 2>&1 || true
    ok "${DEVICE_APT[*]}"
    # Debian's greetd.service would show its own login prompt on VT 7: $APP-screen runs greetd instead
    [ "$DEVICE_SCREEN" = kms ] && { systemctl disable --now greetd.service >/dev/null 2>&1 || true; }
    # The rest of this, down to the boot settings, is for the Pi alone: on another machine the desktop, its
    # modem and its manual pages are its owner's, and are left as they are
    if [ "$DEVICE_KIND" = pi ]; then
    # Nothing here uses a cellular modem or reads the manual pages: ModemManager scans the USB ports at every
    # start, and man-db rebuilds its index after every package change (disk work that wears the card).
    # --uninstall puts both back (revert_system_changes)
    if [ "$(systemctl is-enabled ModemManager.service 2>/dev/null || true)" = "enabled" ]; then
        change_add MODEMMANAGER_WAS enabled once
        systemctl disable --now ModemManager.service >/dev/null 2>&1 || true
        ok "ModemManager turned off (no cellular modem on the device)"
    fi
    if [ -e /var/lib/man-db/auto-update ]; then
        change_add MANDB_AUTOUPDATE_WAS yes once
        rm -f /var/lib/man-db/auto-update
        ok "The manual pages index is no longer rebuilt after each package change"
    fi
    # cloud-init applies Raspberry Pi Imager's settings (user, Wi-Fi, SSH) on the first boot, which is over by
    # now; on every later boot it still waits for the network (NetworkManager-wait-online) before the boot ends.
    # Its own switch, /etc/cloud/cloud-init.disabled, stops it; the package stays. --uninstall removes the file
    if [ -d /etc/cloud ] && [ ! -e /etc/cloud/cloud-init.disabled ] && command -v cloud-init >/dev/null 2>&1; then
        change_add CLOUD_INIT_DISABLED yes once
        : > /etc/cloud/cloud-init.disabled
        ok "cloud-init turned off from the next start (the first boot's settings are applied already)"
    fi
    # apt's daily timers keep running (the updates stay automatic), but out of the way: they wait for a moment
    # when no lesson runs (device/tools/apt_wait.py: the lesson engine's /state; no answer lets them run), and
    # then run on the processor's and the card's idle time only. A 1 GB Pi was in the middle of a lesson when apt
    # refreshed its lists (the Pi 3's load test stopped at 06:07: swap, then a 2 s key delay).
    # A run that waits is done at the timer's next turn. --uninstall removes these
    for u in apt-daily.service apt-daily-upgrade.service; do
        [ -e "/usr/lib/systemd/system/$u" ] || [ -e "/lib/systemd/system/$u" ] || continue
        install -d "/etc/systemd/system/$u.d"
        cat > "/etc/systemd/system/$u.d/80-$APP.conf" <<UNIT
# $APP_TITLE: package updates while no lesson runs, on idle time only (install.sh --device)
[Service]
ExecCondition=/usr/bin/python3 -I $OPT_DIR/device/tools/apt_wait.py
Nice=19
CPUSchedulingPolicy=idle
IOSchedulingClass=idle
UNIT
        chmod 644 "/etc/systemd/system/$u.d/80-$APP.conf"
        change_add APT_DROPIN "$u"
    done
    systemctl daemon-reload >/dev/null 2>&1 || true
    ok "Package updates stay automatic, and wait while a lesson runs"
    # Debian's mosquitto.service waits for network-online.target: the device's own broker (on 127.0.0.1) started
    # only after NetworkManager-wait-online, about 60 s after power on, and the keys did nothing until then.
    # A dependency cannot be taken away in a drop-in, so a copy of the unit with network.target in its place;
    # --uninstall removes it
    src_unit=""
    for f in /usr/lib/systemd/system/mosquitto.service /lib/systemd/system/mosquitto.service; do
        [ -f "$f" ] && { src_unit="$f"; break; }
    done
    if [ -n "$src_unit" ] && grep -q "network-online.target" "$src_unit" && [ ! -e /etc/systemd/system/mosquitto.service ]; then
        { echo "# $APP_TITLE: $src_unit with network.target instead of network-online.target (install.sh --device)"
          sed "s/network-online\.target/network.target/g" "$src_unit"; } > /etc/systemd/system/mosquitto.service
        chmod 644 /etc/systemd/system/mosquitto.service
        change_add MOSQUITTO_UNIT_MADE yes once
        systemctl daemon-reload >/dev/null 2>&1 || true
        ok "The local broker starts without waiting for the network"
    fi
    fi

    # its own environment, with the system's gpiozero, lgpio and pygame inside it: the Pi's
    # GPIO library is packaged for Raspberry Pi OS and not worth compiling from pip
    if [ -e "$DEVICE_VENV" ] && ! "$DEVICE_VENV/bin/python" -c '' 2>/dev/null; then
        rm -rf "${DEVICE_VENV:?}"
    fi
    [ -x "$DEVICE_VENV/bin/python" ] || python3 -m venv --system-site-packages "$DEVICE_VENV"
    busy "Installing the device's Python packages, about a minute."
    "$DEVICE_VENV/bin/pip" install -q --upgrade "${DEVICE_PY[@]}" >/dev/null \
        || die "The device's Python packages failed to install. Run again with a network connection."
    PYGAME_HIDE_SUPPORT_PROMPT=1 "$DEVICE_VENV/bin/python" -c 'import alsa_midi, gpiozero, pygame, paho.mqtt; import gi; gi.require_version("Gst", "1.0"); from gi.repository import Gst; Gst.init(None)' \
        || die "The device's Python or GStreamer packages are installed but do not load"
    ok "${DEVICE_PY[*]}"
    kit_build_wheels

    # The lesson engine plays through amidi on a raw MIDI device. snd-virmidi gives it one
    # that only goes out: the device listens to it and plays it, and the engine, which reads
    # the keys from "Armonico Pi", never hears its own notes as keys.
    printf 'options snd-virmidi midi_devs=1 index=%s\n' "$VIRMIDI_CARD" > "/etc/modprobe.d/$APP-device.conf"
    # One command that tests each sound output by ear and gathers the screen's and the sound's state
    chmod 755 "$OPT_DIR/device/report.sh"
    chmod 755 "$OPT_DIR/device/window.sh"
    ln -sf "$OPT_DIR/device/report.sh" "/usr/local/bin/$APP-pi-report"
    echo "snd-virmidi" > "/etc/modules-load.d/$APP-device.conf"
    modprobe snd-virmidi 2>/dev/null || true
    if [ -e "/dev/snd/midiC${VIRMIDI_CARD}D0" ]; then
        ok "snd-virmidi on hw:$VIRMIDI_CARD,0, the lesson engine's output"
    else
        warn "snd-virmidi did not load as card $VIRMIDI_CARD (another card may hold the number). After a reboot: amidi -l"
        DEVICE_REBOOT="yes"
    fi

    device_sound
    if [ "$DEVICE_KIND" = pi ]; then
    # The jack's own level is left wherever the system put it, and it goes up to +4 dB, where
    # the sound distorts. 0 dB is the clean level, for the speakers and for an amplifier after it.
    # alsactl keeps it over a restart.
    if amixer -c Headphones -q sset PCM 0dB 2>/dev/null; then
        [ -e /var/lib/alsa/asound.state ] || change_add ASOUND_STATE_MADE yes once
        alsactl store 2>/dev/null || true
        ok "Headphone jack level: 0 dB"
    else
        warn "The headphone jack's level was not set (no 'Headphones' card yet). After a reboot: amixer -c Headphones sset PCM 0dB"
    fi

    # The power button on GPIO3 (pin 5): one press shuts down, the next one starts the Pi. GPIO3 is also I2C's
    # clock line, and the Argon fan needs I2C: on a Pi 3 or 4 I2C is on and the button is read by GPIO3's level,
    # with no overlay; a Pi 5 gets the gpio-shutdown overlay and I2C off (device/fan.py --boot does both).
    # The keys use the SPI pins (GPIO 7 to 11), so SPI has to stay off, which is the default.
    if [ -w "$BOOT_CONFIG" ]; then
        case "$(ARMONICO_BOOT_CONFIG="$BOOT_CONFIG" python3 "$REPO_DIR/device/fan.py" --boot 2>/dev/null)" in
            changed) DEVICE_REBOOT="yes"; ok "Power button and I2C set in $BOOT_CONFIG" ;;
            same) ;;
            *) warn "The power button and I2C were not set: sudo python3 $REPO_DIR/device/fan.py --boot" ;;
        esac
        spi_off
        # the key C sits on GPIO15 (pin 10), the serial port's receive pin: the serial port has to be off,
        # as it is on a Pi 4 unless enable_uart=1 turned it on
        if grep -q '^enable_uart=1' "$BOOT_CONFIG"; then
            sed -i 's/^enable_uart=1/#enable_uart=1/' "$BOOT_CONFIG"
            DEVICE_REBOOT="yes"
            ok "The serial port turned off, so GPIO15 is free for the key C"
        fi
    else
        warn "$BOOT_CONFIG is not there: the power button and I2C were not set"
    fi
    # A press of the power button asks on the screen first (armonico_pi.py reads the key and the
    # screen asks "Shut the device down?"), so logind leaves the key alone. Held 4 seconds, it shuts
    # down without the screen. The wake from GPIO3 is the hardware's and does not change.
    if [ ! -e /etc/systemd/logind.conf.d/$APP-device.conf ]; then
        install -d /etc/systemd/logind.conf.d
        printf '# Armonico Pi: the power button asks on the screen first\n[Login]\nHandlePowerKey=ignore\n' \
            > "/etc/systemd/logind.conf.d/$APP-device.conf"
        DEVICE_REBOOT="yes"
        ok "Power button: a press locks the screen, held it opens the power menu"
    fi
    # A Bluetooth MIDI keyboard (the Armonico keychain on its ESP32) plays through BlueZ's MIDI support, which
    # Raspberry Pi OS's bluez has. BlueZ's default LE connection interval (30 to 50 ms) is heard as a late note:
    # Armonico's lines ask for 7.5 to 11.25 ms (units of 1.25 ms). The stock main.conf has an [LE] header with all
    # its keys commented out, so the lines go right under that header (or in a new [LE] at the end when there is
    # none); a main.conf that already sets its own interval is left as it is. Taken out again on purge. Read when
    # bluetoothd starts: the restart after the install.
    BT_MAIN=/etc/bluetooth/main.conf
    if [ -w "$BT_MAIN" ] && ! grep -q '^# >>> Armonico Pi: BLE MIDI' "$BT_MAIN"; then
        if grep -qE '^[[:space:]]*(Min|Max)ConnectionInterval[[:space:]]*=' "$BT_MAIN"; then
            warn "$BT_MAIN sets its own LE connection interval: left as it is"
        else
            BT_LINES="$(mktemp)"
            printf '%s\nMinConnectionInterval=6\nMaxConnectionInterval=9\nConnectionLatency=0\n%s\n' \
                "# >>> Armonico Pi: BLE MIDI, a short connection interval so a Bluetooth MIDI keyboard is not late" \
                "# <<< Armonico Pi: BLE MIDI" > "$BT_LINES"
            if grep -q '^\[LE\]' "$BT_MAIN"; then
                sed -i "0,/^\[LE\]/{/^\[LE\]/r $BT_LINES
}" "$BT_MAIN"
            else
                { printf '\n[LE]\n'; cat "$BT_LINES"; } >> "$BT_MAIN"
            fi
            rm -f "$BT_LINES"
            DEVICE_REBOOT="yes"
            ok "Bluetooth MIDI keyboards: short connection interval in $BT_MAIN"
        fi
    fi
    fi
    # rtkit writes "Supervising N threads of N processes of N users." each time a sound thread asks for
    # real time (PipeWire, each start of the rest video, every pw-top): about 1,300 lines in a 4-hour load
    # test. That line only, dropped by journald (LogFilterPatterns=, systemd 253 and later); its other lines
    # stay. Takes effect at rtkit's next start (the restart after the install)
    if [ ! -e "/etc/systemd/system/rtkit-daemon.service.d/$APP-device.conf" ]; then
        install -d /etc/systemd/system/rtkit-daemon.service.d
        printf '# Armonico Pi: rtkit'"'"'s routine line out of the journal\n[Service]\nLogFilterPatterns=~^Supervising [0-9]+ threads of\n' \
            > "/etc/systemd/system/rtkit-daemon.service.d/$APP-device.conf"
        systemctl daemon-reload 2>/dev/null || true
    fi

    # a wiring written by hand in config.env wins over the board's: said, so old pins are not a mystery
    if grep -qE '^DEVICE_(KEY|BUTTON)_PINS=' "$CONFIG" 2>/dev/null; then
        warn "$CONFIG sets its own pins: $(grep -E '^DEVICE_(KEY|BUTTON)_PINS=' "$CONFIG" | tr '\n' ' ')"
        warn "The wiring needs 15,23,27,24,10,7,9,5,25,13,11,17,18 and menu:21,down:8,up:6,ok:12. Remove those lines to use them"
    fi
    local g
    for g in gpio video render input; do
        getent group "$g" >/dev/null && usermod -aG "$g" "$SERVICE_USER"
    done
    user_dirs "$VAR_DIR/device" "$VAR_DIR/device/media" "$VAR_DIR/backups"
    # the power-loss marker is written by the boot-mark unit and read by the device, both as $SERVICE_USER:
    # a marker file an earlier run left owned by another user is handed over too
    chown "$SERVICE_USER:$SERVICE_USER" "$VAR_DIR"/device/running.json "$VAR_DIR"/device/unclean.json "$VAR_DIR"/device/last.json 2>/dev/null || true
    busy "Preparing the 88 piano samples, the other voices, the drums and the fonts, a minute or two on a Pi 4 the first time, seconds on an update."
    # its own lines go in under the step, indented like the rest (pipefail keeps prepare's failure)
    runuser -u "$SERVICE_USER" -- env DATA_DIR="$VAR_DIR" PYGAME_HIDE_SUPPORT_PROMPT=1 "$DEVICE_VENV/bin/python" "$OPT_DIR/device/armonico_pi.py" prepare 2>&1 \
        | sed 's/^/    /' || die "The piano samples could not be prepared"
    ok "Piano samples, voices and fonts ready in $VAR_DIR/device"
    # the symbols, arrows and Cyrillic/Greek names are drawn with DejaVu (fonts-dejavu-core); Bold, or the plain file
    ls /usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf /usr/share/fonts/truetype/dejavu/DejaVuSans.ttf >/dev/null 2>&1 \
        || die "DejaVu fonts are missing (fonts-dejavu-core): symbols would show as squares"

    # running before the setup, so the setup finds "Armonico Pi" among the keyboards
    systemctl enable "$APP-device" >/dev/null 2>&1
    systemctl restart "$APP-device" || true
    sleep 2
    if grep -qF -- "$DEVICE_NAME" < <(aconnect -i 2>/dev/null); then
        ok "The keys are on the ALSA sequencer as '$DEVICE_NAME'. Pick it in the setup"
    else
        warn "'$DEVICE_NAME' is not on the sequencer yet. Details: journalctl -u $APP-device -n 30"
    fi
}

# After the setup: the settings the device needs, the broker saved for the mode switch,
# and the screen. Lines are added once and never repeated.
# Sound and screen without a desktop: PipeWire mixes every program into the headphone jack, USB and
# Bluetooth, and greetd starts the screen program on the device's own DSI screen, the BIGTREETECH
# PiTFT50 the case is built for (system/screen.service, device/session.sh).
# PipeWire runs as the service user's own, so that user gets a lasting user manager (linger).
device_sound() {
    local uid
    uid="$(id -u "$SERVICE_USER")"
    # an /etc/asound.conf of someone else's would hold the ALSA default away from PipeWire
    if [ -e /etc/asound.conf ] && ! grep -qs '^# Armonico Pi:' /etc/asound.conf; then
        warn "/etc/asound.conf was written by someone else and is kept. If it sets pcm.!default, the sound skips PipeWire"
    fi
    install -d /etc/pipewire/pipewire.conf.d /etc/pipewire/pipewire-pulse.conf.d /etc/wireplumber/wireplumber.conf.d
    install -m 644 "$OPT_DIR/device/pipewire/80-$APP.conf" "/etc/pipewire/pipewire.conf.d/80-$APP.conf"
    install -m 644 "$OPT_DIR/device/pipewire/80-$APP-pulse.conf" "/etc/pipewire/pipewire-pulse.conf.d/80-$APP.conf"
    install -m 644 "$OPT_DIR/device/pipewire/80-$APP-wireplumber.conf" "/etc/wireplumber/wireplumber.conf.d/80-$APP.conf"
    # 22.12.2026 ("everything for the Pi 3: comments only, not fitted to it"): the device is for a Pi 4 or 5. The Pi 3
    # settings below are kept as comments; an earlier install's are taken away
    # # a Pi 3 or older (device/lowpower.py, the same test the programs use): a USB sound card with a longer buffer
    # if ARMONICO_LOWPOWER="${ARMONICO_LOWPOWER:-}" python3 -I -c "import sys; sys.path.insert(0, '$OPT_DIR/device'); import lowpower; sys.exit(0 if lowpower.is_low() else 1)" 2>/dev/null; then
    #     install -m 644 "$OPT_DIR/device/pipewire/81-$APP-wireplumber-lowpower.conf" "/etc/wireplumber/wireplumber.conf.d/81-$APP-lowpower.conf"
    #     # ...and its processor at full speed all the time (the "performance" governor, from every boot). On a Pi 3
    #     # "ondemand" drops to 600 MHz when quiet and climbs back when a key comes, and the sound, above all on USB,
    #     # stuttered while it climbed. A few degrees warmer at rest; under load it runs at full speed anyway.
    #     printf '# %s on a Pi 3 or older: the processor at full speed (install.sh device_sound)\nw /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor - - - - performance\n' "$APP_TITLE" \
    #         > "/etc/tmpfiles.d/$APP-lowpower.conf"
    #     local g
    #     for g in /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor; do
    #         [ -w "$g" ] && echo performance > "$g" 2>/dev/null || true
    #     done
    # else
    #     rm -f "/etc/wireplumber/wireplumber.conf.d/81-$APP-lowpower.conf" "/etc/tmpfiles.d/$APP-lowpower.conf"
    # fi
    rm -f "/etc/wireplumber/wireplumber.conf.d/81-$APP-lowpower.conf" "/etc/tmpfiles.d/$APP-lowpower.conf"
    # Wi-Fi power saving off: it shares its chip and antenna with the Bluetooth sound (80-armonico-wifi.conf)
    if [ -d /etc/NetworkManager ]; then
        install -d /etc/NetworkManager/conf.d
        install -m 644 "$OPT_DIR/device/pipewire/80-$APP-wifi.conf" "/etc/NetworkManager/conf.d/80-$APP-wifi.conf"
        iw dev wlan0 set power_save off 2>/dev/null || true     # now as well, not only from the next connection
        # The network cable (21.12.2026, "the cable does not connect at all"): on Raspberry Pi OS Trixie the first boot's
        # cloud-init and netplan made no wired connection at all (only lo in /run, seen on the device), and this install
        # turns cloud-init off. A wired profile of the device's own in /etc, and eth0 always managed, so a cable connects
        # on every start (DHCP; Wi-Fi's own profiles stay as they are). With it the cable came up on the device.
        # --uninstall removes both
        cat > "/etc/NetworkManager/conf.d/80-$APP-wired.conf" <<NMCONF
# $APP_TITLE: the network cable is always NetworkManager's (install.sh --device)
[device-$APP-wired]
match-device=interface-name:eth0
managed=1
NMCONF
        chmod 644 "/etc/NetworkManager/conf.d/80-$APP-wired.conf"
        install -d -m 700 /etc/NetworkManager/system-connections
        if ! grep -qs "^interface-name=eth0" /etc/NetworkManager/system-connections/*.nmconnection; then
            cat > "/etc/NetworkManager/system-connections/$APP-wired.nmconnection" <<NMCONN
[connection]
id=$APP_TITLE cable
uuid=$(cat /proc/sys/kernel/random/uuid)
type=ethernet
interface-name=eth0
autoconnect=true

[ethernet]

[ipv4]
method=auto

[ipv6]
method=auto
may-fail=true
NMCONN
            chmod 600 "/etc/NetworkManager/system-connections/$APP-wired.nmconnection"
        fi
        nmcli general reload >/dev/null 2>&1 || true
        nmcli connection reload >/dev/null 2>&1 || true
        if [ "$(cat /sys/class/net/eth0/carrier 2>/dev/null)" = "1" ]; then
            nmcli device connect eth0 >/dev/null 2>&1 || true        # a cable in now: up now, not at the next start
        fi
    fi
    # The screen's login: greetd with Debian's own PAM file (/etc/pam.d/greetd)
    sed -e "s|@APP@|$APP|g" -e "s|@APP_TITLE@|$APP_TITLE|g" -e "s|@OPT_DIR@|$OPT_DIR|g" \
        -e "s|@ETC_DIR@|$ETC_DIR|g" -e "s|@USER@|$SERVICE_USER|g" \
        "$OPT_DIR/device/greetd.toml" > "$ETC_DIR/greetd.toml"
    chmod 644 "$ETC_DIR/greetd.toml"
    chmod 755 "$OPT_DIR/device/session.sh"
    # Levels WirePlumber kept from earlier builds (40%, faint and muffled) are forgotten: every
    # output starts again at full level (device/pipewire/80-armonico-wireplumber.conf)
    local home
    home="$(getent passwd "$SERVICE_USER" | cut -d: -f6)"
    # the folders on the way belong to the service user: through a link of its own, rm would reach elsewhere
    [ -n "$home" ] && [ ! -L "$home/.local" ] && [ ! -L "$home/.local/state" ] && [ ! -L "$home/.local/state/wireplumber" ] \
        && [ -d "$home/.local/state/wireplumber" ] && rm -rf "${home:?}/.local/state/wireplumber"
    # Real-time priority for the sound: Debian's pipewire package gives it to the members of its
    # "pipewire" group (/etc/security/limits.d/25-pw-rlimits.conf), and rtkit gives it to everyone
    # else. The screen's user joins the group too, so it does not hang on rtkit alone.
    if getent group pipewire >/dev/null; then
        usermod -aG pipewire "$SERVICE_USER" 2>/dev/null || true
    fi
    systemctl enable --now rtkit-daemon.service >/dev/null 2>&1 || true
    # Bluetooth sound: PipeWire's Bluetooth module talks to bluetoothd on the system bus as the service
    # user, and Debian's bluez gives that to the members of the "bluetooth" group. The adapter is switched on
    # (rfkill holds it off on some images) and bluetooth.service runs from the start.
    if getent group bluetooth >/dev/null && ! grep -qw bluetooth < <(id -nG "$SERVICE_USER"); then
        usermod -aG bluetooth "$SERVICE_USER" 2>/dev/null && change_add GROUP_ADDED "$SERVICE_USER:bluetooth"
    fi
    command -v rfkill >/dev/null 2>&1 && rfkill unblock bluetooth >/dev/null 2>&1 || true
    systemctl enable --now bluetooth.service >/dev/null 2>&1 || true
    local unit
    for unit in pipewire.socket pipewire-pulse.socket wireplumber.service; do
        systemctl --global is-enabled --quiet "$unit" 2>/dev/null || change_add GLOBAL_ENABLED "$unit"
    done
    systemctl --global enable pipewire.socket pipewire-pulse.socket wireplumber.service >/dev/null 2>&1 || true
    # PipeWire for the service user alone. Debian starts it for every user who logs in (preset enabled),
    # and a login as pi over SSH brought a second PipeWire and WirePlumber of its own on the same sound
    # cards. An hw: device opens once, and with support.logind off (80-armonico-wireplumber.conf) nothing
    # hands a card from one to the other: a USB headset plugged in meanwhile was probed by both at once,
    # each got "busy" on part of it, and the device's PipeWire lost the headset's output + microphone
    # profile (a recording then moved it to microphone only, and its sound went to the speakers).
    # Not on another machine: there the logged-in user's own sound (a desktop's PipeWire) is left alone
    if [ "$DEVICE_KIND" = pi ]; then
    for unit in pipewire.socket pipewire.service pipewire-pulse.socket pipewire-pulse.service wireplumber.service; do
        install -d "/etc/systemd/user/$unit.d"
        printf '# Armonico Pi: PipeWire for the service user alone (install.sh --device)\n[Unit]\nConditionUser=%s\n' \
            "$SERVICE_USER" > "/etc/systemd/user/$unit.d/80-$APP.conf"
        # pipewire-pulse wrote "stream ... OVERFLOW" for the rest video's sound up to 5 times a second (14,000 lines in
        # under 3 hours on a Pi 3): that one topic logs errors only, every other topic stays at warnings. Dropouts are
        # still counted by pw-top (the deep check and the load test)
        [ "$unit" = pipewire-pulse.service ] && printf '[Service]\nEnvironment=PIPEWIRE_DEBUG=W,mod.protocol-pulse:E\n' \
            >> "/etc/systemd/user/$unit.d/80-$APP.conf"
        chmod 644 "/etc/systemd/user/$unit.d/80-$APP.conf"
    done
    # a PipeWire another user has running now (the login this install runs from) is stopped at once
    local other
    for other in $(loginctl list-users --no-legend 2>/dev/null | awk '{print $2}'); do
        [ "$other" = "$SERVICE_USER" ] && continue
        systemctl --user -M "$other@" daemon-reload >/dev/null 2>&1 || true
        systemctl --user -M "$other@" stop pipewire-pulse.socket pipewire.socket pipewire-pulse.service \
            wireplumber.service pipewire.service >/dev/null 2>&1 || true
    done
    fi
    loginctl enable-linger "$SERVICE_USER" 2>/dev/null || true
    systemctl start "user@$uid.service" 2>/dev/null || true
    systemctl --user -M "$SERVICE_USER@" daemon-reload >/dev/null 2>&1 || true
    systemctl --user -M "$SERVICE_USER@" restart pipewire wireplumber >/dev/null 2>&1 || true
    # restarted, so it reads its 80-armonico.conf (the socket starts it again on the first client)
    systemctl --user -M "$SERVICE_USER@" stop pipewire-pulse.service >/dev/null 2>&1 || true
    systemctl --user -M "$SERVICE_USER@" start pipewire-pulse.socket >/dev/null 2>&1 || true
    if [ "$DEVICE_KIND" = pi ]; then
        ok "PipeWire mixes the sound into the headphone jack, USB and Bluetooth; greetd starts the screen on the DSI"
    else
        ok "PipeWire for the device's sound, as $SERVICE_USER"
    fi
}

device_finish() {
    step "Armonico Pi settings"
    [ -f "$CONFIG" ] || return 0
    local name
    name="$(sed -n "s/^MIDI_DEVICE='\(.*\)'\$/\1/p" "$CONFIG")"
    [ "$name" = "$DEVICE_NAME" ] || warn "The keyboard in the settings is '$name'. On the device it is '$DEVICE_NAME': sudo $APP reconfigure"
    if ! grep -q "^DEVICE=" "$CONFIG"; then
        printf "# Armonico Pi: this machine is the device (its stop button shows on the lesson screen)\nDEVICE='yes'\n" >> "$CONFIG"
    fi
    if ! grep -q "^AMIDI_DEVICE=" "$CONFIG"; then
        printf "# Armonico Pi: lessons play on the device's output-only virtual MIDI device\nAMIDI_DEVICE='hw:%s,0'\n" "$VIRMIDI_CARD" >> "$CONFIG"
        ok "AMIDI_DEVICE='hw:$VIRMIDI_CARD,0' added to $CONFIG"
    fi
    "$VENV/bin/python" "$OPT_DIR/cli/armonico.py" device-mode save >/dev/null && ok "Broker saved for the mode switch (sudo $APP device-mode)"
    systemctl enable "$APP-device" >/dev/null 2>&1
    # the screen on its own login (greetd on VT 7) where there is no desktop; elsewhere a window (armonico screen)
    if [ "$DEVICE_SCREEN" = kms ]; then
        systemctl enable "$APP-screen" >/dev/null 2>&1
    else
        systemctl disable --now "$APP-screen" >/dev/null 2>&1 || true
    fi
    # a path unit that hit the old start limit stays failed and watches nothing until it is reset
    systemctl reset-failed "$APP-device-request.path" "$APP-device-request.service" >/dev/null 2>&1 || true
    systemctl enable --now "$APP-device-mode.path" "$APP-device-fix.path" "$APP-device-backup.path" "$APP-device-request.path" >/dev/null 2>&1 || true
    systemctl restart "$APP-device-request.path" >/dev/null 2>&1 || true
    ok "$APP-device, $APP-screen, $APP-device-mode.path, $APP-device-fix.path, $APP-device-backup.path and $APP-device-request.path enabled"
    # a boot after a power loss shows the recovery screen: the "running" marker (removed at a clean shutdown),
    # and the boot's file system check set to repair (fsck.repair=yes) on the kernel command line
    systemctl enable --now "$APP-boot-mark.service" >/dev/null 2>&1 || true
    # the Argon fan: on only while fan.conf controls it (root_actions fan-set turns it on and off from the screen)
    if [ "$DEVICE_KIND" = pi ] && grep -qs "^FAN_MODE='\(auto\|fixed\|off\)'" "$ETC_DIR/fan.conf"; then
        systemctl enable "$APP-fan.service" >/dev/null 2>&1 || true
        systemctl restart "$APP-fan.service" >/dev/null 2>&1 || true
        ok "$APP-fan enabled (the Argon fan, $(sed -n "s/^FAN_MODE='\(.*\)'\$/\1/p" "$ETC_DIR/fan.conf"))"
    fi
    if [ "$DEVICE_KIND" = pi ]; then
        case "$("$VENV/bin/python" "$OPT_DIR/device/powerloss.py" ensure-fsck 2>/dev/null)" in
            added) ok "fsck.repair=yes added to the kernel command line (the file system check repairs at boot)"
                   change_add FSCK_REPAIR_ADDED /boot/firmware/cmdline.txt once ;;   # --uninstall takes it out again
        esac
    fi
    clear_old_device_topics
}

# Before it had pianoDevice/, the Armonico Pi talked on piano/: what it left retained under piano/device/ on the
# brokers it knows (the one in use and the saved one) is cleared, once. A broker that does not answer is tried
# again at the next update. Nothing else under piano/ is touched: that is the big piano's.
TOPICS_MOVED="$ETC_DIR/.topics-moved"
clear_old_device_topics() {
    [ ! -f "$TOPICS_MOVED" ] && [ -x "$VENV/bin/python" ] || return 0
    local f key seen=" " cleared_all="yes" res
    for f in "$CONFIG" "$ETC_DIR"/modes/*.env; do
        [ -r "$f" ] || continue
        key="$(cfg_value "$f" MQTT_HOST):$(cfg_value "$f" MQTT_PORT)"
        [ "$key" != ":" ] || continue
        case "$seen" in *" $key "*) continue ;; esac
        seen="$seen$key "
        res="$(DEVICE=yes "$VENV/bin/python" "$OPT_DIR/cli/armonico.py" clear-broker "$f" piano/device 2>&1 | tail -1)" || true
        case "$res" in
            "OK 0") ;;
            "OK "*) ok "${res#OK } old retained messages under piano/device/ cleared at $key (the device talks on pianoDevice/ now)" ;;
            *)      cleared_all="no"; warn "The old piano/device/ messages at $key were not cleared: ${res#FAIL }. The next update tries again" ;;
        esac
    done
    [ "$cleared_all" = "yes" ] && { echo "pianoDevice" > "$TOPICS_MOVED"; chmod 640 "$TOPICS_MOVED"; }
    return 0
}

device_note() {
    step "Armonico Pi"
    echo "  Rest screen:     bundled Armonico video or built-in animation"
    echo "  Connection:      sudo $APP device-mode (Local broker / External broker)"
    echo "  External broker: sudo $APP device-mode setup-external (one-time guided setup)"
    if [ "$DEVICE_SCREEN" = window ]; then
        echo "  The screen:      in a terminal on the desktop (or Termux:X11): $APP screen"
        echo "                   Details: docs/armonico-pi.md, \"On a machine that is not a Pi\""
    elif [ "$DEVICE_KIND" != pi ]; then
        echo "  The screen:      starts at boot on the connected screen (sudo reboot)"
    fi
    if [ "$DEVICE_KIND" = pi ] && [ "$DEVICE_REBOOT" = "yes" ]; then
        warn "Restart the Pi once (sudo reboot): the power button and the boot settings take effect then"
    fi
}

# What --device added outside the program's own folders, removed with it, and what it
# turned off turned on again. The device's packages are in $PKG_LIST, so --purge removes them.
remove_device_system() {
    [ -f "$DEVICE_STATE" ] || [ -e "/etc/modprobe.d/$APP-device.conf" ] || return 0
    rm -f "/etc/modprobe.d/$APP-device.conf" "/etc/modules-load.d/$APP-device.conf"
    modprobe -r snd-virmidi 2>/dev/null || true
    if grep -qs '^# Armonico Pi:' /etc/asound.conf; then
        rm -f /etc/asound.conf
    fi
    if [ -w "$BOOT_CONFIG" ] && grep -q '^# Armonico Pi: the power button' "$BOOT_CONFIG"; then
        sed -i '/^# Armonico Pi: the power button$/,+1d' "$BOOT_CONFIG"
    fi
    # the I2C block for the Argon fan (and 178's name for it) and the fan's setting; I2C as it was comes below
    if [ -w "$BOOT_CONFIG" ]; then
        sed -i -e '/^# >>> Armonico Pi: I2C/,/^# <<< Armonico Pi: I2C$/d' \
               -e '/^# >>> Armonico: Argon fan/,/^# <<< Armonico: Argon fan$/d' "$BOOT_CONFIG"
    fi
    rm -f "$ETC_DIR/fan.conf" /run/armonico-fan.json
    if [ -w /etc/bluetooth/main.conf ]; then
        sed -i '/^# >>> Armonico Pi: BLE MIDI/,/^# <<< Armonico Pi: BLE MIDI$/d' /etc/bluetooth/main.conf
    fi
    rm -f "/etc/systemd/logind.conf.d/$APP-device.conf" "/usr/local/bin/$APP-pi-report" \
          "/etc/systemd/system/rtkit-daemon.service.d/$APP-device.conf"
    rmdir /etc/systemd/system/rtkit-daemon.service.d 2>/dev/null || true
    # the load test (device/soak.py): a run that is going (it puts the device back first), the units it left
    # for once after a restart, and its reports in root's own folder
    systemctl stop "$APP-soak" 2>/dev/null || true
    local su
    for su in soak-boot soak-after soak-recover; do
        systemctl disable "$APP-$su.service" 2>/dev/null || true
        rm -f "/etc/systemd/system/$APP-$su.service"
    done
    rm -rf "/var/lib/${APP:?}-soak"
    rm -f "/etc/pipewire/pipewire.conf.d/80-$APP.conf" "/etc/pipewire/pipewire-pulse.conf.d/80-$APP.conf" "/etc/wireplumber/wireplumber.conf.d/80-$APP.conf" "/etc/wireplumber/wireplumber.conf.d/81-$APP-lowpower.conf" "/etc/tmpfiles.d/$APP-lowpower.conf" "/etc/NetworkManager/conf.d/80-$APP-wifi.conf" "/etc/NetworkManager/conf.d/80-$APP-wired.conf" "/etc/NetworkManager/system-connections/$APP-wired.nmconnection" "/etc/pam.d/$APP-screen" "$ETC_DIR/greetd.toml"
    local unit
    for unit in pipewire.socket pipewire.service pipewire-pulse.socket pipewire-pulse.service wireplumber.service; do
        rm -f "/etc/systemd/user/$unit.d/80-$APP.conf"
        rmdir "/etc/systemd/user/$unit.d" 2>/dev/null || true
    done
    loginctl disable-linger "$SERVICE_USER" 2>/dev/null || true
    # USB sticks the screen opened for a backup
    local m
    for m in /media/$APP/*; do [ -d "$m" ] && { umount "$m" 2>/dev/null || true; rmdir "$m" 2>/dev/null || true; }; done
    rmdir "/media/$APP" 2>/dev/null || true
    if [ "$(device_state I2C_WAS_ON)" = "yes" ] && [ -w "$BOOT_CONFIG" ]; then
        if command -v raspi-config >/dev/null; then raspi-config nonint do_i2c 0 || true
        else sed -i 's/^#dtparam=i2c_arm=on/dtparam=i2c_arm=on/' "$BOOT_CONFIG"; fi
        ok "I2C turned on again, as it was before the device"
    fi
    if [ "$(device_state SPI_WAS_ON)" = "yes" ] && [ -w "$BOOT_CONFIG" ]; then
        if command -v raspi-config >/dev/null; then raspi-config nonint do_spi 0 || true
        else sed -i 's/^#dtparam=spi=on/dtparam=spi=on/' "$BOOT_CONFIG"; fi
        ok "SPI turned on again, as it was before the device"
    fi
    if [ "$(device_state UART_WAS_ON)" = "yes" ] && [ -w "$BOOT_CONFIG" ]; then
        sed -i 's/^#enable_uart=1/enable_uart=1/' "$BOOT_CONFIG"
        ok "The serial port turned on again, as it was before the device"
    fi
    rm -f "$DEVICE_STATE"
    ok "The device's system settings removed: snd-virmidi, the sound settings, the power button. A restart applies it"
}

# What the installer recorded in $CHANGES as changed by it, put back as it was, and nothing else
revert_system_changes() {
    [ -f "$CHANGES" ] || return 0
    local v u g left="" p
    while IFS= read -r v; do
        [ -n "$v" ] || continue
        u="${v%%:*}"; g="${v#*:}"
        [[ " $(id -nG "$u" 2>/dev/null || true) " == *" $g "* ]] || continue
        gpasswd -d "$u" "$g" >/dev/null 2>&1 && left="$left $u:$g"
    done < <(change_get GROUP_ADDED)
    [ -n "$left" ] && ok "Taken out of the groups the installer added them to:$left"
    for g in $(change_get GROUP_MADE); do       # the empty gpio or input group the installer made (drop_missing_groups)
        groupdel "$g" 2>/dev/null && ok "The group $g the installer made removed"
    done
    p="$(change_get PIP_CACHE | tail -1)"
    case "$p" in
        /*/pip) if [ -d "$p" ] && [ ! -L "$p" ]; then rm -rf -- "$p"; ok "The pip cache this program made removed ($p)"; fi ;;
    esac
    for u in $(change_get GLOBAL_ENABLED); do
        systemctl --global disable "$u" >/dev/null 2>&1 || true
    done
    [ "$(change_get GREETD_WAS | tail -1)" = "enabled" ] && { systemctl enable greetd.service >/dev/null 2>&1 || true; }
    [ "$(change_get ASOUND_STATE_MADE | tail -1)" = "yes" ] && rm -f /var/lib/alsa/asound.state
    [ "$(change_get MODEMMANAGER_WAS | tail -1)" = "enabled" ] && { systemctl enable ModemManager.service >/dev/null 2>&1 || true; }
    [ "$(change_get MANDB_AUTOUPDATE_WAS | tail -1)" = "yes" ] && { mkdir -p /var/lib/man-db && : > /var/lib/man-db/auto-update; }
    [ "$(change_get CLOUD_INIT_DISABLED | tail -1)" = "yes" ] && rm -f /etc/cloud/cloud-init.disabled
    for u in $(change_get APT_DROPIN); do
        rm -f "/etc/systemd/system/$u.d/80-$APP.conf"
        rmdir "/etc/systemd/system/$u.d" 2>/dev/null || true
    done
    if [ "$(change_get MOSQUITTO_UNIT_MADE | tail -1)" = "yes" ] && grep -qs "^# $APP_TITLE:" /etc/systemd/system/mosquitto.service; then
        rm -f /etc/systemd/system/mosquitto.service
        systemctl daemon-reload >/dev/null 2>&1 || true
    fi
    # fsck.repair=yes, when the device install added it: taken off the kernel command line, and the copy made
    # before that change removed
    p="$(change_get FSCK_REPAIR_ADDED | tail -1)"
    if [ -n "$p" ] && [ -f "$p" ]; then
        sed -i -e 's/ fsck\.repair=yes$//' -e 's/ fsck\.repair=yes / /' "$p" && sync
        rm -f "$p.armonico-bak"
        ok "fsck.repair=yes taken off $p, as it was before the device"
    fi
    return 0
}

summary() {
    local ip
    ip="$(lan_ip)"
    step "Done"
    echo "  Lesson screen:   http://${ip:-<this machine>}:$LESSON_UI_PORT"
    echo "  Songs folder:    ${C_SONGS_DIR:-$SONGS_DIR}"
    echo "  Shortcuts:       $VAR_DIR/shortcuts.conf"
    echo "  Settings:        $CONFIG"
    echo "  Command:         $APP help"
    echo "  Live log:        $APP logs -f"
    echo "  Silent keyboard: sudo $APP unstick, and if that is not enough: sudo $APP reset"
    if [ "${C_SCREEN_CODE:-on}" = "on" ]; then
        local code_file="$VAR_DIR/screen_code" code=""
        # The engine draws it on first use; drawing it here means the installer can show it.
        # The data folder is the service user's, so the name can be a link: it is never written or
        # read through one. The code is written in a file of root's own and put in place by install,
        # which replaces whatever is at the name.
        [ -L "$code_file" ] && rm -f "$code_file"
        if [ ! -s "$code_file" ]; then
            local tmp
            tmp="$(mktemp)"
            python3 -c 'import secrets; print("%06d" % secrets.randbelow(10**6))' > "$tmp"
            install -T -m 600 -o "$SERVICE_USER" -g "$SERVICE_USER" "$tmp" "$code_file"
            rm -f "$tmp"
        fi
        [ -r "$code_file" ] && [ ! -L "$code_file" ] && code="$(tr -dc '0-9' < "$code_file" | head -c 6)"
        echo "  Screen code:     ${code:-drawn when the screen is first opened}"
        echo "                   Entered once on each device, then remembered for 14 days."
        echo "                   Again later: $APP code   Off: sudo $APP code off"
    else
        echo "  Screen code:     off. Every device on the network can use the lesson screen."
        echo "                   Turn it on: sudo $APP code on"
    fi
    if [ "$C_MQTT_LOCAL" = "yes" ]; then
        # The machine's own address on the network. config.env keeps 127.0.0.1 for the
        # services here, because that one holds even when the machine changes network.
        echo "  Broker:          Mosquitto on this machine, user piano. Port ${C_MQTT_PORT} answers this machine only;"
        echo "                   the status screen reaches it at ${ip:-<this machine>}:9001 (chosen by the page"
        echo "                   itself, nothing to type)."
        echo "                   Its password: sudo grep MQTT_PASS $CONFIG"
    else
        echo "  Broker:          ${C_MQTT_HOST}:${C_MQTT_PORT}"
    fi
    if [ -n "${C_MIDI_DEVICE:-}" ]; then
        echo "  First test:      $APP play ode_to_joy"
    else
        echo "  First test:      after a keyboard is connected: sudo $APP reconfigure, then $APP play ode_to_joy"
    fi
    if [ "$NEW_GROUPS" = "yes" ]; then
        echo "                   Group membership starts with a new login. Until then, in this terminal:"
        echo "                     newgrp $SERVICE_USER      (or log out and in again)"
        echo "                   Commands that change the system ask for the password by themselves."
    fi
    # a new kernel from the system update (system_upgrade); the device says it with its own restart line
    if [ "${SYSTEM_REBOOT:-no}" = "yes" ] && [ "${DEVICE:-}" != "yes" ]; then
        warn "The system update brought a new kernel: restart once (sudo reboot)"
    fi
    echo
}

# ----------------------------------------------------------------------
# armonico connect: the Armonico Pi's connection, from a terminal. The device's screen cannot take a
# 180-character token, so it shows how to reach this terminal over SSH (PuTTY, a phone app, ssh). The
# steps are the install's own, in its order: Home Assistant found or typed, the token, the Mosquitto
# app and the piano's login made from it, the sensors and automations, then Telegram. At the end the
# device switches to that broker, the screen is told what was set up (root_actions.connect_mark), and
# it starts again on the step after the connection. Canceled anywhere, nothing on the device changes.
# The tokens stay in root's secrets file under the device's own keys, as the screen's own setup keeps them.
# ----------------------------------------------------------------------
connect_broker_login() {    # Home Assistant gave no broker (Container or Core): its address and login, typed here
    step "MQTT broker"
    wrap 2 "  Home Assistant here has no apps, so the broker is not made from the token. Type the broker the piano should use: its address, port, and a user of that broker."
    local res tries=0
    while [ "$tries" -lt 3 ]; do
        ask C_MQTT_HOST "Broker address" "${C_MQTT_HOST:-$HA_HOST}"
        [ -n "$C_MQTT_HOST" ] || return 1
        ask C_MQTT_PORT "Port" "${C_MQTT_PORT:-1883}"
        ask C_MQTT_USER "User" "${C_MQTT_USER:-}"
        ask_secret C_MQTT_PASS "Password (hidden)"
        if ! no_quote "$C_MQTT_HOST$C_MQTT_USER$C_MQTT_PASS" || ! [[ "$C_MQTT_PORT" =~ ^[0-9]+$ ]]; then
            warn "A single quote cannot be used, and the port is a number"; tries=$((tries + 1)); continue
        fi
        res="$(mqtt_test "$C_MQTT_HOST" "$C_MQTT_PORT" "$C_MQTT_USER" "$C_MQTT_PASS")"
        [ "$res" = "OK" ] && { ok "The broker accepted the login"; return 0; }
        warn "$res"; tries=$((tries + 1))
    done
    return 1
}

connect_python() {          # connect_python CODE: a line of Python with root_actions and the CLI loaded
    "$VENV/bin/python" - "$@" <<PY
import importlib.util, json, os, sys
def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod
ra = load("armonico_root_actions", "$OPT_DIR/device/root_actions.py")
cli = load("armonico_cli", "$OPT_DIR/cli/armonico.py")
$1
PY
}

device_connect() {
    [ -f "$DEVICE_STATE" ] || die "armonico connect is for the Armonico Pi. On this machine: sudo $APP reconfigure"
    [ -t 0 ] || die "Run it in a terminal: sudo $APP connect"
    load_existing
    step "Armonico Pi: broker, Home Assistant and Telegram"
    wrap 2 "  These are the install's own steps. When they are done the device switches to the broker set up here, and its screen goes on by itself. Ctrl+C stops at any point, and nothing on the device changes until the end."
    local was_local="$C_MQTT_LOCAL"
    C_MQTT_LOCAL="no"                       # the external broker is what this sets up
    C_MQTT_USER=""; C_MQTT_PASS=""          # the login comes from Home Assistant (or is typed), never the local one
    [ "$was_local" = "yes" ] && C_MQTT_HOST="" && C_MQTT_PORT="1883"
    find_home_assistant
    connect_home_assistant
    if [ -z "$HA_TOKEN" ] || { [ "$HA_DONE" != "yes" ] && [ "$HA_DONE" != "package" ]; }; then
        ok "Nothing was changed on the device"
        return 0
    fi
    if [ -z "${C_MQTT_USER:-}" ]; then
        connect_broker_login || { warn "No broker. Nothing was changed on the device"; HA_TOKEN=""; return 0; }
    fi
    C_MQTT_REC_USER="$C_MQTT_USER"; C_MQTT_REC_PASS="$C_MQTT_PASS"

    step "Home Assistant: sensors and automations"
    local kind text ha_ok="yes"
    while IFS=$'\t' read -r kind text; do
        case "$kind" in ok) ok "$text" ;; warn) warn "$text" ;; fail) warn "$text. Do it by hand: docs/home-assistant.md"; ha_ok="no" ;; esac
    done < <(ha_run package || true)
    addon_hooks ha
    # kept as the screen's own setup keeps it: the bot can be connected later from the screen without it
    secret_put HA_DEVICE_URL "$HA_URL"; secret_put HA_DEVICE_TOKEN "$HA_TOKEN"

    local result tg_ok="no"
    result="$(mktemp)"
    HA_URL="$HA_URL" HA_TOKEN="$HA_TOKEN" SECRETS_FILE="$SECRETS" RESULT_FILE="$result" \
        "$VENV/bin/python" "$OPT_DIR/setup/telegram_setup.py" || true
    HA_TOKEN=""
    [ -s "$result" ] && tg_ok="yes"
    [ "$tg_ok" = "yes" ] && [ -n "$(secret_get TELEGRAM_TOKEN)" ] && secret_put TELEGRAM_ON_DEVICE 1

    step "Switching the device"
    # the broker as the device's external profile, and what was set up to the screen, then the switch,
    # which restarts the services and the screen with them
    MQTT_HOST="$C_MQTT_HOST" MQTT_PORT="$C_MQTT_PORT" MQTT_USER="$C_MQTT_USER" MQTT_PASS="$C_MQTT_PASS" \
    RESULT="$result" HA_OK="$ha_ok" TG_OK="$tg_ok" connect_python '
e = os.environ
cli.save_profile({"MQTT_HOST": e["MQTT_HOST"], "MQTT_PORT": e["MQTT_PORT"], "MQTT_USER": e["MQTT_USER"],
                  "MQTT_PASS": e["MQTT_PASS"], "MQTT_LOCAL": "no", "MQTT_REC_USER": e["MQTT_USER"],
                  "MQTT_REC_PASS": e["MQTT_PASS"]}, "lab")
marks = {"ha_done": e["HA_OK"] == "yes", "ha_kept": True}
if e["TG_OK"] == "yes":
    r = json.load(open(e["RESULT"]))
    marks.update(tg_done=bool(r.get("connected")), tg_bot=r.get("bot", ""), tg_chats=r.get("chats") or [],
                 tg_kept=bool(ra.secret_read("TELEGRAM_TOKEN")))
ra.connect_mark(marks)
cli.switch_mode("lab")
' || { rm -f "$result"; die "The device was not switched. Nothing else changed; run it again: sudo $APP connect"; }
    rm -f "$result"
    ok "The device uses the broker at $C_MQTT_HOST:$C_MQTT_PORT. Its screen starts again and goes on from here"
    wrap 2 "  Back on the device: Settings › Network and links › Broker and services shows the connection. To go back to the local broker, choose it there."
}

# ----------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------
require_root "$@"
# One at a time: a second run in another terminal, or an update asked from the lesson screen while
# this one runs, would rewrite the same program folder and Python environment under it. The second
# one stopped at apt's own lock with only "Stopped at line 88".
exec 9>"/run/$APP-install.lock"
flock -n 9 || die "Another install, update or removal of $APP_TITLE is running on this machine. Run this again when it ends."
show_logo

case "$ACTION" in
    uninstall) uninstall no; exit 0 ;;
    purge)     uninstall yes; exit 0 ;;
esac

if [ "$ACTION" = "connect" ]; then
    [ -x "$VENV/bin/python" ] || die "Nothing installed yet. Run: sudo $0 --device"
    device_connect
    exit 0
fi

if [ "$ACTION" = "addon" ]; then
    [ -x "$VENV/bin/python" ] || die "Nothing installed yet. Run: sudo $0"
    load_existing
    addon_run "$ADDON_RUN"
    exit 0
fi

if [ "$ACTION" = "integrations" ]; then
    [ -x "$VENV/bin/python" ] || die "Nothing installed yet. Run: sudo $0"
    load_existing
    refresh_integrations
    exit 0
fi

[ "$REPO_DIR" = "$OPT_DIR" ] && [ "$ACTION" = "install" ] \
    && die "This is the installed copy. To update: sudo $APP update. To install again, run install.sh from a copy of the repository"

step "Checks"
check_os
check_repo
check_platform

if [ "$ACTION" = "reconfigure" ]; then
    [ -x "$VENV/bin/python" ] || die "Nothing installed yet. Run: sudo $0"
    # A setup left halfway (Ctrl+C, the screen timed out, an error) starts again what ran before (cleanup)
    for s in "${SERVICES[@]}" "${OPTIONAL_SERVICES[@]}"; do
        systemctl is-active --quiet "$s" 2>/dev/null && RESTORE_SERVICES+=("$s")
    done
    stop_services
    configure
    RESTORE_SERVICES=()
    start_services
    finish_home_assistant
    summary
    exit 0
fi
# A local broker set up by an earlier version held each small message back until the one before it was
# answered (up to 40 ms between two keys played quickly, the 8-hour load test of 24.12.2026): a new broker is
# written with set_tcp_nodelay (install_local_broker), and one that is already there gets the line here. If
# Mosquitto does not start with it, the line is taken out again and the broker runs as it did.
ensure_broker_nodelay() {
    [ "$C_MQTT_LOCAL" = "yes" ] && [ -f "$LOCAL_BROKER_CONF" ] || return 0
    grep -q '^set_tcp_nodelay' "$LOCAL_BROKER_CONF" && return 0
    sed -i '1i set_tcp_nodelay true' "$LOCAL_BROKER_CONF"
    if systemctl restart mosquitto 2>/dev/null; then
        ok "The local broker now sends each message at once"
    else
        sed -i '/^set_tcp_nodelay true$/d' "$LOCAL_BROKER_CONF"
        systemctl restart mosquitto 2>/dev/null || true
        warn "Mosquitto did not start with set_tcp_nodelay, so the line was taken out again. Details: journalctl -u mosquitto -n 20"
    fi
}

# A broker this program installed before the touch screen existed has no websockets
# listener. Added on an update, on every address of the machine (not only where 1883 listens), and only once.
ensure_ws_listener() {
    [ "$C_MQTT_LOCAL" = "yes" ] && [ -f "$LOCAL_BROKER_CONF" ] || return 0
    if grep -q '^protocol websockets' "$LOCAL_BROKER_CONF"; then
        # an earlier version kept the status screen's listener on this machine, where no other
        # device can reach it: it answers on the network now
        if grep -qE '^listener +9001 +[0-9.]+' "$LOCAL_BROKER_CONF"; then
            sed -i -E 's/^listener +9001 +[0-9.]+.*/listener 9001/' "$LOCAL_BROKER_CONF"
            if systemctl restart mosquitto 2>/dev/null; then
                ok "The status screen's websockets listener (9001) now answers on the network"
            else
                warn "Mosquitto did not restart. Details: journalctl -u mosquitto -n 20"
            fi
        fi
        return 0
    fi
    if port_in_use 9001; then
        warn "Port 9001 is taken, so the touch screen's websockets listener was not added"
        return 0
    fi
    # two listeners with their own password_file and acl_file need per-listener settings,
    # or Mosquitto refuses to start on the duplicate
    grep -q '^per_listener_settings' "$LOCAL_BROKER_CONF" || sed -i '1i per_listener_settings true' "$LOCAL_BROKER_CONF"
    {
        echo
        echo "# the touch screen (screen/piano-status.html) speaks MQTT over websockets"
        echo "listener 9001"
        echo "protocol websockets"
        echo "allow_anonymous false"
        echo "password_file $LOCAL_BROKER_USERS"
        echo "acl_file $LOCAL_BROKER_ACL"
    } >> "$LOCAL_BROKER_CONF"
    if systemctl restart mosquitto 2>/dev/null; then
        ok "The local broker now also answers websockets on port 9001, for the touch screen"
    else
        warn "Mosquitto did not restart after adding the websockets listener. Details: journalctl -u mosquitto -n 20"
    fi
}

# The broker this program installed lets its login write in one branch of the topics. The Armonico Pi
# talked on piano/ before it had pianoDevice/ of its own: an update moves the rule to the branch it talks on now.
# An install from before: its rule file had no line for the sensors the piano announces to Home
# Assistant (refused, so no sensor ever appeared there) and no rules for a Home Assistant login.
ensure_acl_ha() {
    [ "$C_MQTT_LOCAL" = "yes" ] && [ -f "$LOCAL_BROKER_ACL" ] || return 0
    grep -qx "user ha" "$LOCAL_BROKER_ACL" && return 0
    sed -i "/^topic readwrite [A-Za-z]*\/#\$/a # and announces its sensors to Home Assistant (MQTT discovery)\ntopic write homeassistant/sensor/#" "$LOCAL_BROKER_ACL"
    printf '\n# Home Assistant, when this broker is opened to it (docs/installation.md): the piano'"'"'s\n# topics and its own. Its login is made by hand: sudo mosquitto_passwd %s ha\nuser ha\ntopic readwrite %s/#\ntopic readwrite homeassistant/#\n' \
        "$LOCAL_BROKER_USERS" "$TOPICS" >> "$LOCAL_BROKER_ACL"
    if systemctl restart mosquitto 2>/dev/null; then
        ok "The local broker's rules now let the piano announce its sensors to Home Assistant"
    else
        warn "Mosquitto did not restart. Details: journalctl -u mosquitto -n 20"
    fi
}

ensure_acl_root() {
    [ "$C_MQTT_LOCAL" = "yes" ] && [ -f "$LOCAL_BROKER_ACL" ] || return 0
    grep -qx "topic readwrite $TOPICS/#" "$LOCAL_BROKER_ACL" && return 0
    grep -q '^topic readwrite [A-Za-z]*/#$' < <(grep -v homeassistant "$LOCAL_BROKER_ACL") || return 0
    # the piano's branch only: Home Assistant's own (homeassistant/#) stays as it is
    sed -i -E "/homeassistant/! s|^topic readwrite [A-Za-z]+/#\$|topic readwrite $TOPICS/#|" "$LOCAL_BROKER_ACL"
    sed -i -E "s|^# piano acts, and only inside its own branch.*|# piano acts, and only inside its own branch ($TOPICS/).|" "$LOCAL_BROKER_ACL"
    if systemctl restart mosquitto 2>/dev/null; then
        ok "The local broker's login now writes in $TOPICS/"
    else
        warn "Mosquitto did not restart. Details: journalctl -u mosquitto -n 20"
    fi
}

snapshot_packages
early_packages
start_music
system_upgrade          # before the packages: they are installed against an up-to-date system
install_packages
check_python
enable_sequencer
create_user
create_dirs
stop_services
install_files
build_venv
install_units
[ "$DEVICE" = "yes" ] && device_setup
stop_music              # the setup needs the keys, so the music ends here

UPDATING="no"
if [ -f "$CONFIG" ]; then
    step "Settings"
    load_existing
    ensure_broker_nodelay
    ensure_ws_listener
    ensure_acl_root
    ensure_acl_ha
    # kept by earlier versions and read by nothing: only the token is kept now
    secret_drop TELEGRAM_CHATS
    UPDATING="yes"
    ok "Existing settings kept. To change them: sudo $0 --reconfigure"
else
    configure
fi
[ "$DEVICE" = "yes" ] && device_finish

start_services
finish_home_assistant
[ "$UPDATING" = "yes" ] && { refresh_integrations auto || true; }
summary
[ "$DEVICE" = "yes" ] && device_note
exit 0
