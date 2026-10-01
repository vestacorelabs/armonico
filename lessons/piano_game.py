#!/usr/bin/env python3
"""
piano_game.py - learning songs on any MIDI keyboard, a few short pieces at a time.

The method: a short piece with the key numbers on screen, then from memory, then with the
numbers again, then from memory, until a round from memory comes out clean. That works for
short pieces and breaks on long ones, because too much new material in one sitting does not
stick. So a song is cut into short pieces where the music breathes, and learned a few at a time:

  1. measure - everything learned so far in one go, from the first note: once alone, then the
               same again with the song's own accompaniment. No numbers. This first run is
               what moves every piece's count, because a melody is remembered forward and not
               from its middle, and here nothing has warmed it up yet.
  2. new     - the pace's number of new pieces, each through the cycle: with, without, with, without.
               A piece is done when a round without numbers comes out clean.
  3. connect - every new piece is played together with the one before it, without numbers.
  4. measure - the same two runs again, now with today's piece in them. This one says how the
               lesson went; what slipped in either run is practiced again with the numbers back.

Commands (Telegram -> Home Assistant -> piano/game/cmd):
  /lesson <song>          today's session
  /lesson <song> reset    start the song over
  /lessonstop             stop and save
  /lessons                songs and how much of each is learned
  /getmidi <name|number>  search a public MIDI archive and download a song

No key of the keyboard is held back for a lesson: it ends with the stop button, /lessonstop or
"armonico lesson stop", and in a run a note that does not come is named by itself after a few
seconds. The stop key still stops the alarm. While a lesson runs, the lesson flag mutes the
bridge's shortcuts. The alarm always wins.
"""
import difflib, faulthandler, hashlib, hmac, json, logging, os, queue, re, secrets, shutil, signal, \
    subprocess, sys, threading, time
try:
    import fcntl              # Linux: the lock shared with the bridge on shortcuts.conf
except ImportError:           # Windows has no fcntl; there the app is the only other writer
    fcntl = None
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote
from urllib.request import urlopen, Request, HTTPRedirectHandler, build_opener
from pathlib import Path
import zipfile

import mido
import paho.mqtt.client as mqtt

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from piano_numbers import (best_shift, white_number, nearest_white, is_black, timed_melody,
                           melody_events, melody_track, rhythm_and_starts, band_events, harmony_events,
                           to_piano, FIRST_WHITE, HIGH, LOW)
from piano_hands import plan_hands, hand_label, note_name, thumb_key
import piano_learner as learner
import piano_addons
from piano_lang import translate, plural as _plural, telegram, LANGS
import piano_lang
import piano_topics
import song_titles

# piano/ on a regular install, pianoDevice/ on the Armonico Pi (DEVICE='yes'): every topic starts with it
TOPICS = piano_topics.root()

# =========================
# Settings
# =========================
# Everything that differs between machines comes from the environment, which systemd
# loads from the settings file the installer writes.
ENV = os.environ
DATA_DIR = Path(ENV.get("DATA_DIR", "/var/lib/armonico"))
MIDI_DIR = Path(ENV.get("SONGS_DIR", str(DATA_DIR / "songs")))
SHORTCUTS_FILE = DATA_DIR / "shortcuts.conf"
PROFILES_FILE = DATA_DIR / "profiles.json"     # who plays on this piano, and who is at it now
TEXT_OVERRIDES_FILE = DATA_DIR / "text_overrides.json"  # wording corrected on the screen; the code stays as is
# The wording that travels with the code, so a fresh install looks the way the project
# was written rather than the way it was first drafted. Whatever a machine edits for
# itself sits above this and wins, so an update never overwrites local wording.
TEXT_DEFAULTS_FILE = Path(__file__).resolve().parent / "text_defaults.json"
MEDIA_DIR = DATA_DIR / "media"                          # images uploaded from edit mode, kept beside the data
FONT_DIR = Path(__file__).resolve().parent / "fonts"   # Heebo, so the screen needs no internet
STATUS_PAGE = Path(__file__).resolve().parent.parent / "screen" / "piano-status.html"   # the touch status screen
SOUND_DIR = Path(__file__).resolve().parent / "sounds" / "piano"   # the grand piano, recorded (CC BY 3.0)
# the classical pieces shipped with the project (installed from setup/music): shown as "system"
# and never deletable, so only songs a person added can be removed from the screen
SYSTEM_SONGS = frozenset(p.stem for p in (Path(__file__).resolve().parent.parent / "setup" / "music").glob("*.mid"))
REC_KEEP = 30                                  # recordings kept; the oldest go first

RUN_DIR = Path(ENV.get("RUN_DIR", "/tmp"))      # flags shared with the bridge
FLAG_GAME = RUN_DIR / "piano_game_active"
FLAG_ALARM = RUN_DIR / "piano_alarm_active"
FLAG_SONG = RUN_DIR / "piano_song_active"      # the bridge is playing a song
FLAG_SCREEN = RUN_DIR / "piano_screen_keys"    # the screen is sounding notes: the bridge ignores them
FLAG_PAGE = RUN_DIR / "piano_page_open"        # a lesson screen is open and in view: no shortcuts from the keys
_page_seen = [0.0]
SCREEN_CODE_FILE = DATA_DIR / "screen_code"    # the code a screen needs before it can act
SCREEN_SECRET_FILE = DATA_DIR / "screen_secret"   # signs the pass a screen keeps; replacing it ends every pass
CODE_STATE_FILE = DATA_DIR / "code_enabled"    # the switch on the screen and in the terminal
EDIT_FLAG = DATA_DIR / "edit-mode"             # while it exists, the screen offers its editing tools
COOKIE_NAME = "armonico_pass"
COOKIE_DAYS = 14                               # a screen in daily use never asks again: every visit renews it
# On unless the installer turned it off. A screen that acts on the keyboard, reads the
# history and can start a system update is not something any device on the network should
# reach without being let in once.
SCREEN_CODE_DEFAULT = ENV.get("SCREEN_CODE", "on").strip().lower() not in ("off", "no", "false", "0")
LAST_CHAT_FILE = DATA_DIR / "last_chat"        # where a lesson started from the screen reports

PIANO_NAME = ENV.get("MIDI_DEVICE", "")
# The Armonico Pi device (install.sh --device): its stop button is chosen on this screen too,
# and kept in the file the device's own screen and keys read
IS_DEVICE = ENV.get("DEVICE", "") == "yes"
try:
    DEVICE_TOUCH_PORT = int(ENV.get("DEVICE_TOUCH_PORT") or 47130)   # the device daemon's local port (armonico_pi.py)
except ValueError:
    DEVICE_TOUCH_PORT = 47130
DEVICE_SETTINGS = DATA_DIR / "device" / "settings.json"
DEVICE_STOPS = ("ok", "up", "down", "menu") + tuple(f"key:{i}" for i in range(13))
DEVICE_LOW, DEVICE_HIGH = 24, 108             # the notes of the device's keys in its octaves 1 to 7 (the high C of octave 7 is 108)
# How the engine reaches the keyboard. "alsa" (the default): it opens the keyboard itself.
# "mqtt": another program owns the keyboard (Armonico for Windows, where a MIDI input can be
# open in one program only) and the engine never opens a port. Every message from the keyboard
# arrives on <root>/midi/in, and everything the engine plays leaves on <root>/midi/out, both as
# raw MIDI bytes in hex ("90 3c 64"). Whether the keyboard is there is read from <root>/status.
MIDI_MQTT = ENV.get("MIDI_TRANSPORT", "alsa").strip().lower() == "mqtt"
TOPIC_MIDI_IN, TOPIC_MIDI_OUT = TOPICS + "/midi/in", TOPICS + "/midi/out"
MQTT_HOST = ENV.get("MQTT_HOST", "localhost")
MQTT_PORT = int(ENV.get("MQTT_PORT", "1883"))
MQTT_USER = ENV.get("MQTT_USER", "")
MQTT_PASS = ENV.get("MQTT_PASS", "")
# The broker cannot be relied on to say who may publish what: the Home Assistant add-on
# does not enforce topic rules at all. So the commands that hand out the screen code, open
# the editing tools, or change whose progress is recorded carry their own proof, and so do
# those an add-on names as guarded (GUARDED in its engine.py).
MQTT_ADMIN_SECRET = ENV.get("MQTT_ADMIN_SECRET", "")
# Add-ons (lessons/piano_addons.py): engine.py of each folder in addons/, when there is one.
# It may hold setup(game), called once with this module's names (piano_addons.live); get(handler, path)
# and post(handler, path, data) for its own addresses (None when the address is not its own; get answers
# a status number or (body, type, headers), post answers True once it has replied); POST_CAPS {address
# prefix: largest body}; GUARDED; command(engine, action, args, chat), True when the MQTT command was its
# own; lesson_done(engine, score, stopped, secs); page() {mark: text} for the lesson screen's marks
# (render_page), with "replace" a list of (old, new); HE, Hebrew for its replies. With no addons/ folder
# there is none of it.
ADDONS = piano_addons.load("engine")
piano_addons.call(ADDONS, "setup", piano_addons.live(globals()))
for _k, _v in piano_addons.merged(ADDONS, "HE").items():
    piano_lang.HE.setdefault(_k, _v)
GUARDED_ACTIONS = ("code", "editmode", "profile") + piano_addons.joined(ADDONS, "GUARDED")


# The method
MIN_PHRASE, MAX_PHRASE = 4, 8   # notes per piece, about the size of the shortcuts you remember
WAIT_FIRST = 12           # seconds to wait for the first note of a piece
WAIT_NEXT = 6             # and between notes; silence this long counts as stuck
IDLE_LIMIT = 120          # no key at all for this long closes the lesson
WATCH_EVERY = 1           # seconds between checks that the piano is still plugged in
WATCH_MISSES = 2          # checks in a row that must fail before it counts as unplugged

# Sound
OUT_BACKEND = "amidi"     # "amidi" is the proven path on this machine
AMIDI_DEVICE = ENV.get("AMIDI_DEVICE", "")   # empty: found with "amidi -l". The Armonico Pi device sets its own output
PORT_WARMUP = 0.5
MELODY_PROGRAM = 0        # voice of channel 1, where your keys and the demos sound: grand piano
SPEED = 60                # demo and accompaniment speed, percent of the original
TEMPO_SCALE = 1.3         # the note length limits below are set for this scale
NOTE_SECS, NOTE_GAP = 0.45, 0.12   # demo timing when the song has no rhythm of its own
MIN_NOTE, MAX_NOTE = 0.18, 1.4
MAX_GAP = 0.9
PAUSE_AFTER = 1.2         # a breath between rounds
# after the part is played to you and before your turn: a quiet moment to hear it again in your head (audiation,
# Gordon's "sound before sight"). Keys pressed in it are not an answer: the turn starts after it
HEAR_INSIDE = 2.0
UI_BIND = ENV.get("LESSON_BIND", "").strip() or "0.0.0.0"   # which address the screen listens on; all of them unless set
UI_PORT = int(ENV.get("LESSON_UI_PORT", "8099"))   # the lesson screen: http://<this machine>:8099
# The Android app: the screen answers this phone and the local network it is on, never an address from outside it
# (mobile data, a carrier's shared network): security review
UI_PRIVATE_ONLY = ENV.get("LESSON_PRIVATE_ONLY", "") == "yes"
# Both off unless set, and neither is set by the Linux installer. Armonico for Windows keeps the
# screen on 127.0.0.1 and lets phones in through a front door of its own, which passes every
# request on from 127.0.0.1 with the phone's address in X-Forwarded-For.
#   LESSON_PROXIED=1: that header names the real client, but only on a request from 127.0.0.1,
#     so the code, its slow-down and the PIN count each phone on its own address.
#   LESSON_LOCAL_OPEN=1: a client on this machine itself needs no code (the app's own window).
#     A phone that comes through the front door is not on this machine and still needs it.
UI_PROXIED = ENV.get("LESSON_PROXIED", "").strip().lower() in ("1", "yes", "true", "on")
UI_LOCAL_OPEN = ENV.get("LESSON_LOCAL_OPEN", "").strip().lower() in ("1", "yes", "true", "on")

# Count-in: clicks on the drum channel before a round, only on the Armonico Pi when chosen in its settings
CLICK_CHANNEL, CLICK_NOTE, CLICK_VELOCITY = 9, 76, 70
# The rounds a new part goes through, always in this order. The screen's settings choose which
LESSON_STEP_NAMES = ("numbers", "memory")
MIN_BEAT, MAX_BEAT = 0.35, 1.0

# Accompaniment in the last part: taken from the song file, it follows your pace
FOLLOW_MIN, FOLLOW_MAX = 0.5, 3.0
FOLLOW_SMOOTH = 0.4
FINAL_RING = 2.5
DOUBLE_WINDOW = 0.06
HINT_SILENCE = 6          # seconds stuck in a run before the next note is named. Being stuck with
                          # nothing to go on teaches nothing, so the help always comes in the end
TEST_END_SILENCE = 45     # a run ends by itself only after this long with no key: the run at the
                          # start of a lesson is played cold, and stopping to think is normal.
                          # Leaving early is the stop button, not a short silence
BAND_LEVEL = 80           # band loudness, percent of how hard you play
PLAYER_START = 70
PLAYER_SMOOTH = 0.3
BAND_HOLD = 1.5           # the band holds its chord this long while you hesitate

# Fetching songs
# The version, from the VERSION file at the top of the installed program. ARMONICO_VERSION, when
# set, wins: Armonico for Windows carries this engine inside a program of its own version.
try:
    APP_VERSION = (Path(__file__).resolve().parent.parent / "VERSION").read_text().strip()
except OSError:
    APP_VERSION = "dev"
APP_VERSION = ENV.get("ARMONICO_VERSION", "").strip() or APP_VERSION
try:
    APP_REPO = (Path(__file__).resolve().parent.parent / "REPO").read_text().strip()
except OSError:
    APP_REPO = ""
IN_APP = ENV.get("ARMONICO_ANDROID") == "yes"       # the Android app: no root units; its own settings do both
UPDATE_REQUEST = DATA_DIR / "update-request"      # watched by the root update unit
UPDATE_STATUS = DATA_DIR / "update-status.json"   # written by it
_LATEST = {"checked": 0, "tag": None, "error": None}
# UPDATE_VIA=app: another program updates this one (Armonico for Windows). It asks for the newest
# version itself and writes the answer to UPDATE_OFFER ({"latest": "1.1.0", "error": null}); a
# check asked for on the screen touches UPDATE_CHECK for it. Installing is the same as on Linux:
# the request file, then that program's state in UPDATE_STATUS.
UPDATE_VIA_APP = ENV.get("UPDATE_VIA", "").strip().lower() == "app"
UPDATE_OFFER = DATA_DIR / "update-offer.json"
UPDATE_CHECK = DATA_DIR / "update-check"

def _mqtt_nodelay(sock):
    """The broker's connection sends each message at once. Never fails: a websocket or a closed socket is left as it is."""
    try:
        import socket
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    except Exception:
        pass



def trim_heap():
    """Memory that glibc keeps after free() handed back to the system (malloc_trim(0)), once at the end of a
    lesson. On a 1 GB Pi the engine grew about 1 MB an hour over an 8-hour load test. A few ms; nothing where
    there is no glibc (Android, macOS)."""
    try:
        import ctypes
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):
        pass


def version_tuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", v)[:4]) or (0,)


def app_offer(force=False):
    """UPDATE_VIA=app: the newest version as the program that updates this one last saw it. A forced
    check asks it again and waits a few seconds for the answer."""
    def read():
        try:
            o = json.loads(UPDATE_OFFER.read_text())
            return o if isinstance(o, dict) else {}
        except (OSError, ValueError):
            return {}
    if force:
        # the program answers by writing the offer and then removing the request
        try:
            UPDATE_CHECK.write_text("check\n")
        except OSError:
            pass
        until = time.time() + 6
        while time.time() < until and UPDATE_CHECK.exists():
            time.sleep(0.2)
        if UPDATE_CHECK.exists():
            UPDATE_CHECK.unlink(missing_ok=True)
            return dict(read(), error="The check did not answer")
    return read()


def update_info(force=False):
    """This version, the newest release on GitHub (asked at most once an hour), and the last update's state."""
    now = time.time()
    if UPDATE_VIA_APP:
        offer = app_offer(force)
        _LATEST.update(checked=now, tag=offer.get("latest") or None,
                       error=(str(offer["error"]), {}) if offer.get("error") else None)
    elif APP_REPO and (force or now - _LATEST["checked"] > 3600):
        _LATEST.update(checked=now, error=None)
        try:
            req = Request(f"https://api.github.com/repos/{APP_REPO}/releases/latest",
                          headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"})
            with urlopen(req, timeout=HTTP_TIMEOUT) as r:
                _LATEST["tag"] = json.loads(r.read(200000)).get("tag_name")
        except Exception as e:
            _LATEST["error"] = ("no release published yet", {}) if "404" in str(e) else ("GitHub did not answer: {e}", {"e": e})
    try:
        status = json.loads(UPDATE_STATUS.read_text())
    except (OSError, ValueError):
        status = None
    tag = _LATEST["tag"]
    err = ("In the app, updates are checked in Settings, Tools", {}) if IN_APP else _LATEST["error"]
    return {"version": APP_VERSION, "latest": tag, "error": tr(err[0], **err[1]) if err else None,
            "available": bool(tag) and version_tuple(tag) > version_tuple(APP_VERSION),
            "requested": UPDATE_REQUEST.exists(), "status": status,
            "via": "app" if UPDATE_VIA_APP else "system"}


def attachment(name):
    """A Content-Disposition value that survives a Hebrew name: HTTP headers are Latin-1, so the
    plain name is ASCII only and the real one travels in the UTF-8 form (RFC 5987)."""
    from urllib.parse import quote as q
    plain = re.sub(r'[^A-Za-z0-9 ._()-]', "_", name) or "download"
    return f"attachment; filename=\"{plain}\"; filename*=UTF-8''{q(name)}"


_SAFE_SONG = r"[\w \-().,&֐-׿]+"
_BACKUP_SONG = re.compile(r"songs/(" + _SAFE_SONG + r"\.(mid|midi|credit\.json))", re.I)
_BACKUP_REC = r"recordings/[0-9a-f-]{1,40}\.(json|mid)"
PROFILE_ITEMS = ("lessons.json", "history.json", "settings.json", "learner.json")
RESTORE_MAX = 64 * 1024 * 1024            # the largest backup that is accepted
RESTORE_FILE = DATA_DIR / ".restore.zip"  # the uploaded backup, kept until it is applied
BACKUP_FORMAT = 2
# what an older backup (the whole data folder, every profile) could hold, besides the files above
_LEGACY_TOP = {"profiles.json", "shortcuts.conf", "text_overrides.json", "code_enabled", "volume", "last_chat",
               "install_id", "screen_secret", "edit-mode", "update-status.json"}


def backup_name():
    """The file name of a backup: the profile it holds and the day. Hebrew is fine: the header carries
    the name in UTF-8 (see attachment), and nothing a file system refuses is left in it."""
    prof = load_profiles()
    me = next((p for p in prof["list"] if p["id"] == prof["active"]), {})
    who = re.sub(r'[\\/:*?"<>|\x00-\x1f‎‏‪-‮]', "_", profile_label(me)).strip(" .") or "profile"
    return f"armonico-backup-{who[:30]}-{time.strftime('%Y-%m-%d')}.zip"


def backup_zip(pid=None):
    """The profile that is signed in (or pid), in one zip: its progress, history, settings and recordings,
    and the songs (which every profile shares). Not the other profiles, and not the piano's own settings.
    Only files the restore accepts go in, so a backup always passes its own check."""
    import io, zipfile
    prof = load_profiles()
    pid = pid or prof["active"]
    me = next((p for p in prof["list"] if p["id"] == pid), {})
    base = profile_dir(pid)
    manifest = {"app": "armonico", "format": BACKUP_FORMAT, "version": APP_VERSION,
                "date": time.strftime("%Y-%m-%d %H:%M"), "profile": {"id": pid, "name": me.get("name") or ""}}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("backup.json", json.dumps(manifest, ensure_ascii=False, indent=1))
        for item in PROFILE_ITEMS:
            if (base / item).is_file():
                z.write(base / item, item)
        rec = base / "recordings"
        if rec.is_dir():
            for f in sorted(rec.iterdir()):
                if f.is_file() and re.fullmatch(_BACKUP_REC, f"recordings/{f.name}"):
                    z.write(f, Path("recordings") / f.name)
        if MIDI_DIR.is_dir():
            for f in sorted(MIDI_DIR.glob("*")):
                if f.is_file() and _BACKUP_SONG.fullmatch(f"songs/{f.name}"):
                    z.write(f, Path("songs") / f.name)
    return buf.getvalue()


def _backup_names(z):
    """The files of an uploaded backup, after the checks that keep a hostile zip from doing harm."""
    infos = z.infolist()
    if len(infos) > 20000 or sum(i.file_size for i in infos) > 150 * 1024 * 1024 or any(i.file_size > 32 * 1024 * 1024 for i in infos):
        raise ValueError("The backup is too large")
    names = []
    for i in infos:
        n = i.filename
        if i.is_dir():
            continue
        if n.startswith(("/", "\\")) or ".." in Path(n).parts or "\\" in n:
            raise ValueError("The backup holds a file with an unsafe name")
        names.append(n)
    return names


def _num(d, *keys):
    """Those of the keys that are there hold numbers (or nothing)."""
    return all(d.get(k) is None or isinstance(d[k], (int, float)) for k in keys)


def _history_ok(data):
    """The fields the home page adds up. One lesson with a list where a number belongs kept the whole page from
    loading, and with it the way to restore another backup."""
    return all(isinstance(h, dict) and _num(h, "start", "secs", "new") and isinstance(h.get("song", ""), (str, type(None)))
               for h in data)


def _lessons_ok(data):
    """As _history_ok, for the parts of the songs."""
    for rec in data.values():
        if not isinstance(rec, dict):
            continue                                     # song_list passes over it by itself
        parts = rec.get("parts", {})
        if not isinstance(parts, dict) or not all(
                isinstance(p, dict) and _num(p, "S", "D", "streak", "mem_at", "day_at", "day_S", "adj", "clean_in_row",
                                             "attempts", "errors", "first", "last", "interval", "speed")
                for p in parts.values()):
            return False
    return True


def _check_backup(z, names):
    """Accepts only a backup this program made: every file is one it writes, and the ones that are read
    back are in the form they are read in. Returns (manifest or None, profiles in it). Anything else is
    refused, and nothing of it is kept."""
    bad = ValueError("This is not a backup this version can restore")
    manifest = None
    if "backup.json" in names:
        try:
            manifest = json.loads(z.read("backup.json"))
            prof = manifest["profile"]
            ok = (manifest.get("app") == "armonico" and isinstance(manifest.get("format"), int)
                  and 1 <= manifest["format"] <= BACKUP_FORMAT and re.fullmatch(r"main|p[0-9a-f]{8}", str(prof["id"])))
        except (ValueError, KeyError, TypeError, AttributeError):
            raise bad
        if not ok:
            raise ValueError("This backup was made by a newer version, or is not an Armonico backup")
    found = {}
    for n in names:
        top = "/" not in n
        if n == "backup.json" and manifest is not None:
            continue
        if top and n in PROFILE_ITEMS:
            found["main"] = ""
        elif re.fullmatch(_BACKUP_REC, n) or _BACKUP_SONG.fullmatch(n):
            if n.startswith("recordings/"):
                found["main"] = ""
        elif manifest is None and (n in _LEGACY_TOP or re.fullmatch(r"media/[A-Za-z0-9._-]+", n)):
            pass
        elif manifest is None and re.fullmatch(r"profiles/p[0-9a-f]{8}/((lessons|history|settings)\.json|" + _BACKUP_REC + ")", n):
            found[n.split("/")[1]] = ""
        else:
            raise bad                              # a file this program never writes: not its backup
    if manifest is not None:
        found = {str(manifest["profile"]["id"]): str(manifest["profile"].get("name") or "")[:24]}
    elif "profiles.json" in names:
        try:
            for p in json.loads(z.read("profiles.json")).get("list", []):
                if isinstance(p, dict) and p.get("id") in found:
                    found[p["id"]] = str(p.get("name") or "")[:24]
        except (ValueError, AttributeError):
            raise bad
    # what is read back has to be what it is said to be
    for n in names:
        try:
            if re.fullmatch(r"(profiles/p[0-9a-f]{8}/)?(lessons|history|settings|learner)\.json", n):
                data = json.loads(z.read(n))
                if not isinstance(data, list if n.endswith("history.json") else dict):
                    raise ValueError
                if (n.endswith("history.json") and not _history_ok(data)) or (n.endswith("lessons.json") and not _lessons_ok(data)):
                    raise ValueError
            elif re.fullmatch(r"(profiles/p[0-9a-f]{8}/)?recordings/.*\.json", n):
                if not isinstance(json.loads(z.read(n)).get("events"), list):
                    raise ValueError
            elif n.lower().startswith("songs/") and n.lower().endswith((".mid", ".midi")):
                with z.open(n) as f:
                    if f.read(4) != b"MThd":
                        raise ValueError
        except (ValueError, AttributeError, KeyError):
            raise ValueError("The backup holds a damaged file")
    return manifest, found


def restore_inspect(raw):
    """Reads an uploaded backup and says what is in it, and into which profile it would go. Nothing is
    written yet, and a file that is not a backup of this program is refused here."""
    import io, zipfile
    try:
        z = zipfile.ZipFile(io.BytesIO(raw))
        names = _backup_names(z)
        manifest, found = _check_backup(z, names)
    except zipfile.BadZipFile:
        raise ValueError("This is not a backup file")
    prof = load_profiles()
    here = {p["id"]: p for p in prof["list"]}
    out = []
    for pid, name in found.items():
        p = here.get(pid)
        out.append({"id": pid, "name": (p.get("name") if p else name) or "", "exists": p is not None,
                    "locked": bool(p and p.get("pin") and prof["active"] != pid)})
    songs = sum(1 for n in names if _BACKUP_SONG.fullmatch(n) and not n.lower().endswith(".json"))
    if not out and not songs:
        raise ValueError("This is not a backup this version can restore")
    RESTORE_FILE.write_bytes(raw)
    os.chmod(RESTORE_FILE, 0o600)
    return {"profiles": out, "songs": songs, "date": str((manifest or {}).get("date") or "")[:20]}


def restore_into(source, with_songs):
    """Puts one profile of the uploaded backup into the same profile of this piano, which becomes the
    profile at the piano. A profile that was deleted is made again first. Its progress, history and
    settings are replaced; recordings and songs are added and never overwritten. Called with
    PROFILE_LOCK held and the PIN of a locked profile already checked."""
    import zipfile
    if not RESTORE_FILE.exists():
        raise ValueError("Choose the backup file again")
    if not re.fullmatch(r"main|p[0-9a-f]{8}", str(source)):
        raise ValueError("Unknown profile")
    z = zipfile.ZipFile(RESTORE_FILE)
    names = _backup_names(z)
    manifest, found = _check_backup(z, names)
    if source not in found:
        raise ValueError("Unknown profile")
    root = manifest is not None or source == "main"
    pre = "" if root else f"profiles/{source}/"
    prof = load_profiles()
    target = next((p for p in prof["list"] if p["id"] == source), None)
    if target is None:                                        # it was deleted: made again, under the same id
        if len(prof["list"]) >= PROFILES_MAX:
            raise ValueError("There is room for 12 profiles")
        name = valid_name(found.get(source)) or "Restored"
        taken = {(p.get("name") or "").lower() for p in prof["list"]}
        base, k = name, 2
        while name.lower() in taken:
            name, k = f"{base[:20]} ({k})", k + 1
        target = {"id": source, "name": name, "pin": None, "created": int(time.time()), "lang": load_settings()["lang"]}
        prof["list"].append(target)
        save_profiles(prof)
    dest = profile_dir(source)
    dest.mkdir(parents=True, exist_ok=True)
    wrote = {"files": 0, "recordings": 0, "songs": 0}
    for item in PROFILE_ITEMS:
        if pre + item in names:
            tmp = dest / (item + ".tmp")
            tmp.write_bytes(z.read(pre + item))
            tmp.replace(dest / item)
            wrote["files"] += 1
    for n in names:
        m = re.fullmatch(re.escape(pre) + r"recordings/([0-9a-f-]{1,40}\.(json|mid))", n)
        if m:
            f = dest / "recordings" / m.group(1)
            if not f.exists():
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(z.read(n))
                wrote["recordings"] += 1
    if with_songs:
        MIDI_DIR.mkdir(parents=True, exist_ok=True)
        for n in names:
            m = _BACKUP_SONG.fullmatch(n)
            if m and not (MIDI_DIR / m.group(1)).exists():
                (MIDI_DIR / m.group(1)).write_bytes(z.read(n))
                wrote["songs"] += 1
    prof = load_profiles()
    if prof["active"] != source:
        switch_profile(prof, next(p for p in prof["list"] if p["id"] == source))
    RESTORE_FILE.unlink(missing_ok=True)
    return {"id": source, "name": target.get("name") or "", **wrote}


# Wikimedia asks every program to say who it is and where to find it
USER_AGENT = f"Armonico/{APP_VERSION} (+https://github.com/vestacorelabs/armonico)"

# Song search: only archives whose files may legally be downloaded and kept, each with its
# license recorded next to the file. See docs/sources.md for why each one is in, or out.
MUTOPIA_SEARCH = "https://www.mutopiaproject.org/cgibin/make-table.cgi?searchingfor={}"
COMMONS_API = "https://commons.wikimedia.org/w/api.php"
DOWNLOAD_PREFIXES = ("https://www.mutopiaproject.org/ftp/", "https://upload.wikimedia.org/wikipedia/commons/")
# the pages that are searched; a file is only ever downloaded from DOWNLOAD_PREFIXES
SEARCH_PREFIXES = ("https://www.mutopiaproject.org/cgibin/", "https://commons.wikimedia.org/w/api.php")
SEARCH_RESULTS = 60        # the screen pages through them, 10 at a time
TELEGRAM_RESULTS = 10      # a chat message stays short
SEARCH_PAGES = 4           # Mutopia answers 10 pieces a page
HTTP_TIMEOUT = 20

logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
log = logging.getLogger("piano_game").info
# every key pressed in a lesson: at debug level, out of the journal (about 450 lines an hour of play on the device,
# the most of the engine's own lines); PIANO_DEBUG or a debug log level brings them back
log_key = logging.getLogger("piano_game").debug
def label(n):
    """MIDI note -> the number written on the key. Black keys get # after the white on their left.
    On Armonico Pi the number of its keys (1 to 7, 1# to 6#), which stay put in a lesson."""
    if IS_DEVICE:
        return device_number(n % 12)
    num = white_number(nearest_white(n))
    return f"{num}#" if is_black(n) else str(num)


def device_hand_keys(pos):
    """Armonico Pi: the keys under a hand whose leftmost finger is on white key pos of the big keyboard,
    in the Pi's numbers, 1 (C) to 8 (the high C). A hand past the keys is moved by whole octaves to where most of it
    is on them, as a note past the keys is played on the key of its name (key_at); the part still past them is left
    out, so a hand reads 4-8 and never 4-1."""
    c4 = white_number(12 * (DEVICE_FIT_OCTAVE + 1))
    lo = pos - c4 + 1
    k = max((-7 * j for j in range(-12, 13)), key=lambda d: (len(set(range(lo + d, lo + d + 5)) & set(range(1, 9))), -abs(d)))
    return max(1, lo + k), min(8, lo + k + 4)


def start_position_text(opening):
    """The lesson's starting position for Telegram. On the Armonico Pi in its keys' numbers 1 to 8 (it
    was written in the big keyboard's numbers, 15-19, which the Pi has none of); the big keyboard keeps its own."""
    l, r = opening
    (l1, l2), (r1, r2) = (device_hand_keys(l), device_hand_keys(r)) if IS_DEVICE else ((l, l + 4), (r, r + 4))
    return tr("\n\n✋ Starting position:\n• Left: {l}-{l4} (thumb on {lt})\n• Right: {r}-{r4} (thumb on {rt})",
              l=l1, l4=l2, lt=note_name(thumb_key('L', l)), r=r1, r4=r2, rt=note_name(thumb_key('R', r)))


def labels(notes):
    return " ".join(label(n) for n in notes)


# The Pi's own screen uses the same per-profile labels and colors as the browser
# lesson screen. Keep this mapping here, next to the engine's real keyboard numbering,
# so it can never quietly restart the key numbers at 1 for each displayed octave.
_NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
_NOTE_LETTERS = ("C", "C", "D", "D", "E", "F", "F", "G", "G", "A", "A", "B")
_SOLFA = {"C": "Do", "D": "Re", "E": "Mi", "F": "Fa", "G": "Sol", "A": "La", "B": "Si"}
_PC_LABELS = ("Z", "S", "X", "D", "C", "V", "G", "B", "H", "N", "J", "M")
_NOTE_COLOURS = {
    "C": (217, 101, 107), "D": (227, 143, 79), "E": (226, 191, 79),
    "F": (134, 181, 106), "G": (63, 159, 152), "A": (111, 143, 214),
    "B": (160, 124, 200),
}
_SIMPLE_COLOUR = (59, 111, 184)
_DEVICE_DISPLAY_CACHE = {"at": 0.0, "octave": None, "path": None, "mtime": None, "value": {}}
_DEVICE_DISPLAY_LOCK = threading.Lock()


def device_number(pc):
    """The number on one of the Pi's keys: the whites 1 to 7, a black the white on its left and #."""
    whites = (0, 2, 4, 5, 7, 9, 11)
    return str(whites.index(pc) + 1) if pc in whites else f"{whites.index(pc - 1) + 1}#"


def device_display_state():
    """Metadata needed to draw the Pi's keys exactly like the lesson screen.

    Settings are per profile. The short cache avoids reading settings.json on every
    100-ms state poll, while still making a change from the browser visible quickly.
    """
    now = time.monotonic()
    octave = device_octave()
    if octave is None:
        octave = 4
    try:
        settings_path = settings_file()
        settings_path_key = str(settings_path)
        settings_mtime = settings_path.stat().st_mtime_ns
    except OSError:
        settings_path_key, settings_mtime = None, None
    with _DEVICE_DISPLAY_LOCK:
        cached = _DEVICE_DISPLAY_CACHE
        if (now - cached["at"] < 0.35 and cached["octave"] == octave
                and cached["path"] == settings_path_key and cached["mtime"] == settings_mtime):
            return dict(cached["value"])

        settings = load_settings()
        label_mode = settings.get("labels", "num")
        # Computer-key labels describe keys on a desktop computer, not the Pi's
        # physical piano keys. Keep that input mode browser-only; on
        # the device, a profile set to "pc" falls back to piano-key numbers.
        if label_mode not in ("num", "abc", "do", "none"):
            label_mode = "num"
        colour_mode = settings.get("colors", "notes")
        if colour_mode not in COLORS:
            colour_mode = "notes"

        first_midi = 12 * (int(octave) + 1)
        key_labels = []
        key_colours = []
        for pc in range(12):
            midi = first_midi + pc
            letter = _NOTE_LETTERS[pc]
            # the keys stay put in a lesson (C is always key 1), so their labels do not carry
            # the octave: 1 to 7 and the sharps between them, C to B
            if label_mode == "num":
                text = device_number(pc)
            elif label_mode == "abc":
                text = _NOTE_NAMES[pc]
            elif label_mode == "do":
                text = _SOLFA[letter] + ("#" if is_black(midi) else "")
            else:  # "none"
                text = ""
            key_labels.append(text)
            key_colours.append(list(_SIMPLE_COLOUR if colour_mode == "simple" else _NOTE_COLOURS[letter]))

        value = {
            "device_labels": label_mode,
            "device_colors": colour_mode,
            "device_key_labels": key_labels,
            "device_key_colours": key_colours,
        }
        _DEVICE_DISPLAY_CACHE.update({"at": now, "octave": octave, "path": settings_path_key,
                                      "mtime": settings_mtime, "value": value})
        return dict(value)


UI = {"rounds": [], "round_now": "", "round_done": [], "round_sub": "",
      "mode": "idle", "song": "", "wide": False, "title": "", "seq": [], "midi": [], "show": True, "fing": [],
      "piano": None,
      "demo": -1, "expect": -1, "pos": 0, "run_pos": 0, "total": 0, "msg": "", "why": "",
      "live": [],           # the last keys pressed on the keyboard: [id, note], for live mode
      "notice": [0, ""],    # the last message the engine sent, for the screen as well as Telegram
      "summary": None,      # the result of the last lesson, shown on the screen when it ends
      "replay": None,       # the recording being played back: {"id", "started"}
      "ghost": None,        # in a full run: the note the previous run had reached at this moment
      "ghost_result": None, # after a full run that had a ghost: {"id", "ahead"}, keys ahead (+) or behind (-)
      "pedal": False,       # the keyboard's own sustain pedal, from the bridge
      "drill": None,        # a tricky step drilled alone: {"part", "notes"}, numbers counted from 1
      "stop_hint": None,    # set once the mistakes rise late in a lesson: a good place to stop
      "volume": None,       # the master volume last set from the screen, percent
      # where the lesson is, for the device's anime theme (device/ui/anime.py), which shows a lesson as an episode:
      # recap / recap_breath / recap_band (the run that opens it), drill, new, final / final_breath /
      # final_band (the run that ends it); "" out of a lesson. band: the lesson has the song's band
      "phase": "", "band": False,
      "counting": False,    # the count-in clicks are sounding
      "hear": None}         # Armonico Pi, the ear step (Engine.hear): its question, keys dimmed, lit and buttons
UI_LOCK = threading.Lock()
LIVE_KEEP = 32              # presses kept for the screen; it asks every 100 ms, so none is missed
_live_id = 0


# One at a time: on the first use two screens could each draw a code (or a key) of their own, or read the file while
# it was being written, and the one whose code was not kept was refused with a right code
_SCREEN_LOCK = threading.RLock()


def screen_code(fresh=False):
    with _SCREEN_LOCK:
        return _screen_code(fresh)


def _screen_code(fresh):
    """The 6-digit code a screen enters once. Made on first use, kept in the data folder."""
    if not fresh:
        try:
            code = SCREEN_CODE_FILE.read_text().strip()
            if re.fullmatch(r"\d{6}", code):
                return code
        except OSError:
            pass
    code = f"{secrets.randbelow(10 ** 6):06d}"
    try:
        SCREEN_CODE_FILE.parent.mkdir(parents=True, exist_ok=True)
        SCREEN_CODE_FILE.write_text(code + "\n")
        os.chmod(SCREEN_CODE_FILE, 0o600)
    except OSError as e:
        log(f"The screen code was not saved: {e}")
    return code


def code_on():
    """Whether a screen is asked for the code. The installer sets the first answer; the
    settings and the terminal write the file that overrides it from then on."""
    try:
        state = CODE_STATE_FILE.read_text().strip().lower()
        if state in ("on", "off"):
            return state == "on"
    except OSError:
        pass
    return SCREEN_CODE_DEFAULT


def set_code_on(on):
    CODE_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    CODE_STATE_FILE.write_text("on\n" if on else "off\n")
    try:
        os.chmod(CODE_STATE_FILE, 0o600)
    except OSError:
        pass


_SECRET_HELD = b""


def screen_secret(fresh=False):
    with _SCREEN_LOCK:
        return _screen_secret(fresh)


def _screen_secret(fresh):
    """The key the passes are signed with. It never leaves this machine. Replacing it is
    what "sign every screen out" does: a pass signed with the old key stops adding up."""
    global _SECRET_HELD
    if not fresh:
        try:
            got = SCREEN_SECRET_FILE.read_bytes().strip()
            if len(got) >= 32:
                return got
        except OSError:
            pass
        if _SECRET_HELD:                      # not saved: the same key for as long as this runs,
            return _SECRET_HELD               # or every pass was signed with a key drawn anew
    got = secrets.token_hex(32).encode()
    _SECRET_HELD = got
    try:
        SCREEN_SECRET_FILE.parent.mkdir(parents=True, exist_ok=True)
        SCREEN_SECRET_FILE.write_bytes(got + b"\n")
        os.chmod(SCREEN_SECRET_FILE, 0o600)
    except OSError as e:
        log(f"The screen secret was not saved: {e}")
    return got


def issue_pass():
    """A pass is its own end date and a signature over it, and nothing else: no name, no
    address, nothing that says who is holding it."""
    ends = int(time.time()) + COOKIE_DAYS * 86400
    sig = hmac.new(screen_secret(), str(ends).encode(), hashlib.sha256).hexdigest()[:32]
    return f"{ends}.{sig}"


def same_secret(got, want):
    """A constant-time comparison that takes any text: compare_digest refuses a str with a letter
    outside ASCII (TypeError), so both sides are compared as their UTF-8 bytes."""
    return hmac.compare_digest(str(got).encode("utf-8", "surrogatepass"),
                               str(want).encode("utf-8", "surrogatepass"))


def pass_ok(token):
    parts = str(token).split(".")
    if len(parts) != 2 or not parts[0].isdigit():
        return False
    if int(parts[0]) < time.time():
        return False
    want = hmac.new(screen_secret(), parts[0].encode(), hashlib.sha256).hexdigest()[:32]
    return same_secret(parts[1], want)


# The admin secret itself never travels: it crossed MQTT as "secret:<value>", so whoever
# could read the piano's topics once could send every guarded command for good. A guarded command now carries
# "mac:<time>.<once>.<signature>" as its first word: SHA-256 over the secret and the whole command, nested so
# nothing can be added to a signed command (Home Assistant's templates have sha256 but no HMAC), good for 5 minutes
# and once only.
ADMIN_WINDOW = 300
ADMIN_RE = re.compile(r"mac:(\d{9,11})\.([0-9a-f]{6,32})\.([0-9a-f]{64})")
_ADMIN_SEEN = {}
_ADMIN_LOCK = threading.Lock()


def admin_mac(secret, action, ts, nonce, rest):
    msg = f"{action}|{ts}|{nonce}|{rest}"
    inner = hashlib.sha256(f"{secret}|{msg}".encode("utf-8", "surrogatepass")).hexdigest()
    return hashlib.sha256(f"{secret}|{inner}".encode("utf-8", "surrogatepass")).hexdigest()


def admin_sign(secret, action, rest="", now=None):
    """The first word a guarded command carries, followed by its arguments."""
    ts, nonce, rest = int(now or time.time()), secrets.token_hex(6), str(rest).strip()
    return f"mac:{ts}.{nonce}.{admin_mac(secret, action, ts, nonce, rest)} {rest}".strip()


def admin_ok(args, action):
    """A guarded command proves the secret with its signature. With no secret set in the settings file nothing can
    prove itself, and the guarded commands stay shut."""
    if not MQTT_ADMIN_SECRET:
        return False
    first, _, rest = str(args).strip().partition(" ")
    m = ADMIN_RE.fullmatch(first)
    if not m:
        return False
    ts, nonce, sig = m.groups()
    now = time.time()
    if abs(now - int(ts)) > ADMIN_WINDOW:
        return False
    if not same_secret(sig, admin_mac(MQTT_ADMIN_SECRET, action, ts, nonce, rest.strip())):
        return False
    with _ADMIN_LOCK:
        for k, t in list(_ADMIN_SEEN.items()):
            if now - t > 2 * ADMIN_WINDOW:
                _ADMIN_SEEN.pop(k, None)
        if f"{ts}.{nonce}" in _ADMIN_SEEN:
            return False                    # the same command heard again: a replay
        _ADMIN_SEEN[f"{ts}.{nonce}"] = now
    return True


def strip_admin(args):
    rest = str(args).strip().split(" ", 1)
    return rest[1].strip() if len(rest) > 1 else ""


def cookie_value(header, name):
    for part in str(header).split(";"):
        key, _, val = part.strip().partition("=")
        if key == name:
            return val
    return ""


# A lesson asked for that is not running yet: queued behind another command, or loading its song
# and opening the keyboard, which can take seconds (amidi -l alone may take 5). FLAG_GAME is only
# written once all that is done, so until then this is what says a lesson is on its way: two quick
# starts became two queued lessons, and a profile switched in that gap had its progress written over.
LESSON_PENDING = threading.Event()
LESSON_CANCEL = threading.Event()      # a stop that came while the lesson was still on its way
# the screen counts down 3 seconds before a lesson (Armonico Pi): the lesson is made ready meanwhile and its first
# sound waits for this moment (time.time()), so the count and the lesson meet. 0: no wait (Telegram, the browser)
LESSON_READY_AT = [0.0]
_LESSON_CLAIM = threading.Lock()


def lesson_busy():
    """A lesson is running, or queued or starting."""
    return FLAG_GAME.exists() or LESSON_PENDING.is_set()


def claim_lesson():
    """True for the request that may queue a lesson now; False while one is queued, starting or running."""
    with _LESSON_CLAIM:
        if lesson_busy():
            return False
        LESSON_CANCEL.clear()
        LESSON_PENDING.set()
        return True


def keyboard_busy():
    """Why the screen may not sound the keyboard now, or None."""
    if lesson_busy():
        return "A lesson is running"
    if FLAG_ALARM.exists():
        return "The alarm is playing"
    if FLAG_SONG.exists():
        return "A song is playing"
    return None


def screen_sound():
    """Marks that the screen is sounding notes, so the bridge does not take them as played."""
    try:
        FLAG_SCREEN.touch()
    except OSError:
        pass


def live_press(note):
    """A key pressed on the keyboard, reported by the bridge on piano/notes."""
    global _live_id
    with UI_LOCK:
        _live_id += 1
        UI["live"] = (UI["live"] + [[_live_id, note]])[-LIVE_KEEP:]


class LiveOut:
    """Keys pressed on the screen, played on the keyboard. Only while no lesson runs.

    The output is opened when a key goes down and closed a few seconds after the last one
    comes up, so it is never held when a lesson starts and needs the same device. A key whose
    release never arrives (a closed tab, a lost touch) is released by the clock.
    """
    VELOCITY = 90
    HOLD_MAX = 6            # seconds before a key with no release is released anyway
    CLOSE_AFTER = 3         # seconds of quiet before the output is closed

    def __init__(self, engine):
        self.engine = engine
        self.lock = threading.Lock()
        self.fd = None
        self.device = None
        self.held = {}      # note -> when it went down
        self.last = 0.0
        self.pedal = False  # the screen's sustain pedal
        self.warned_at = 0.0  # when the log last said that the keys of the screen are not getting through
        threading.Thread(target=self._clock, daemon=True).start()

    def _open(self):
        if self.fd is not None or self.device:
            return
        self.device = self.engine.amidi_device()
        self.fd = self.engine.open_raw(self.device) if self.device else None
        if self.pedal and self.device:               # a pedal held on the screen, on a fresh device
            self._write(bytes([0xB0, 64, 127]), retry=False)

    def _drop(self):
        """Forgets the device without writing to it: after an unplug, the old one is gone."""
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
        self.fd, self.device = None, None

    def _write(self, data, retry=True):
        if MIDI_MQTT:
            mqtt_midi_out(data)
            return
        if self.fd is not None:
            try:
                os.write(self.fd, data)
                return
            except BlockingIOError:
                self._warn("the keyboard is not taking data right now, notes are dropped instead of waiting")
                return          # a busy or stuck link drops the note instead of waiting
            except OSError:
                # the device behind the open file is gone: the keyboard was unplugged and came
                # back under a new device number. Found again, and the note is sent once more.
                self._drop()
                if retry:
                    self._open()
                    self._write(data, retry=False)
                return
        elif self.device:
            # 
            # with the device file not open, every note started an amidi process, inside the lock and up to 2 s each.
            # A band of hundreds of notes then held the Pi and every key behind it, and the queue played on after the
            # game stopped. Now the file is tried again at most once a second and a note that cannot go is dropped
            now = time.monotonic()
            if now - getattr(self, "reopened_at", 0.0) >= 1.0:
                self.reopened_at = now
                self.fd = self.engine.open_raw(self.device)
                if self.fd is not None:
                    self._write(data, retry=False)
                    return
            self._warn("the keyboard's output did not open, notes are dropped instead of waiting")

    def _warn(self, why):
        """One line in the log when keys do not get through, at most once a minute."""
        now = time.time()
        if now - self.warned_at > 60:
            self.warned_at = now
            log(f"Screen keys: {why}")

    def key(self, note, down, velocity=None):
        """Plays or releases one key. False when there is no output to the keyboard at all."""
        with self.lock:
            self._open()
            if self.fd is None and not self.device:
                self._warn("no raw MIDI output for the keyboard (amidi -l does not list it for this user), "
                           "notes are not sounded")
                return False
            if down:
                screen_sound()
                self.held[note] = time.time()
                self._write(bytes([0x90, note, velocity or self.VELOCITY]))
            elif self.held.pop(note, None) is not None:
                self._write(bytes([0x80, note, 0]))
            self.last = time.time()
            return True

    def raw(self, data):
        with self.lock:
            self._open()
            if (data[0] & 0xF0) == 0x90 and len(data) > 2 and data[2]:
                screen_sound()
            self._write(bytes(data))
            self.last = time.time()

    def set_pedal(self, down):
        with self.lock:
            self._open()
            self.pedal = bool(down)
            self._write(bytes([0xB0, 64, 127 if down else 0]))
            self.last = time.time()

    def close(self):
        """Releases every key and the device. Called before a lesson opens its ports."""
        with self.lock:
            if self.pedal:
                self._open()            # the output may have been given back with the pedal still down
            for note in list(self.held):
                self._write(bytes([0x80, note, 0]))
            self.held.clear()
            if self.pedal:
                self._write(bytes([0xB0, 64, 0]))
                self.pedal = False
            if self.fd is not None:
                try:
                    os.close(self.fd)
                except OSError:
                    pass
            self.fd, self.device = None, None

    def _let_go(self):
        """Gives the device back and keeps what the screen asked for, the pedal included.

        A pedal that stays down on the screen must not keep the output open: the alarm and the
        songs go through the same device, and they cannot connect to it while it is held here.
        The pedal is sent again when the output opens next (see _open).
        """
        with self.lock:
            if self.held or time.time() - self.last <= self.CLOSE_AFTER:
                return                       # a key came in while this was being decided
            if self.fd is not None:
                try:
                    os.close(self.fd)
                except OSError:
                    pass
            self.fd, self.device = None, None

    def _clock(self):
        while True:
            time.sleep(0.5)
            now = time.time()
            with self.lock:
                for note, since in list(self.held.items()):
                    if now - since > self.HOLD_MAX:
                        self.held.pop(note)
                        self._write(bytes([0x80, note, 0]))
                idle = not self.held and now - self.last > self.CLOSE_AFTER
                pedal = self.pedal
            if idle and (self.fd is not None or self.device):
                if pedal:
                    self._let_go()
                else:
                    self.close()


LIVE_OUT = None             # set when the engine starts
VOLUME_FILE = DATA_DIR / "volume"


def master_volume(percent):
    """The keyboard's master volume, 0-100, by the universal Master Volume SysEx message.

    It sits above the volume of every channel, so a song or the band can still set their own
    balance and this stays the one knob for the whole instrument.
    """
    v = max(0, min(16383, round(percent * 16383 / 100)))
    return bytes([0xF0, 0x7F, 0x7F, 0x04, 0x01, v & 0x7F, v >> 7, 0xF7])


def load_volume():
    try:
        return max(0, min(100, int(VOLUME_FILE.read_text().strip())))
    except (OSError, ValueError):
        return None


class Replayer:
    """Plays a recorded lesson back on the keyboard, while the screen shows it."""

    def __init__(self):
        self.stop_flag = threading.Event()
        self.thread = None

    LESSON_CH, LESSON_VOICE = 1, 4       # the lesson's notes: channel 2, electric piano

    def start(self, rid, at=0.0):
        """Plays from `at` seconds into the recording, like dragging a video's slider."""
        self.stop()
        if not re.fullmatch(r"[0-9a-f-]{1,40}", str(rid)):
            return False               # a name, not a path: deleting checks this, playing did not
        try:
            path = (rec_dir() / f"{rid}.json").resolve()
            if path.parent != rec_dir().resolve():
                return False
            data = json.loads(path.read_text())
            events = data["events"]
        except (OSError, ValueError, KeyError):
            return False
        self.stop_flag.clear()
        at = max(0.0, float(at))
        started = time.time() - at
        ui(replay={"id": rid, "started": started, "at": at})
        self.thread = threading.Thread(target=self._run, args=(events, started, at), daemon=True)
        self.thread.start()
        return True

    def _run(self, events, t0, at):
        # the lesson's demo notes get their own voice, so you hear who is who
        LIVE_OUT.raw([0xC0 | self.LESSON_CH, self.LESSON_VOICE])
        pedal = next((e[2] for e in reversed(events) if e[1] == "p" and e[0] <= at), 0)
        LIVE_OUT.raw([0xB0, 64, pedal])
        for e in events:
            if e[0] < at or e[1] not in ("k", "d", "p"):
                continue
            wait = t0 + e[0] - time.time()
            if wait > 0 and self.stop_flag.wait(wait):
                break
            if keyboard_busy():                      # a lesson, the alarm or a song took over
                break
            if e[1] == "p":
                LIVE_OUT.raw([0xB0, 64, e[2]])
            elif e[1] == "d":
                LIVE_OUT.raw([(0x90 if e[3] else 0x80) | self.LESSON_CH, e[2], e[3]])
            else:
                LIVE_OUT.key(e[2], e[3] > 0, e[3] or None)
        LIVE_OUT.raw([0xB0, 64, 0])
        LIVE_OUT.raw([0xB0 | self.LESSON_CH, 123, 0])      # all notes off on the lesson's channel
        LIVE_OUT.close()
        if not self.stop_flag.is_set():
            ui(replay=None)

    def stop(self):
        self.stop_flag.set()
        if self.thread is not None:
            self.thread.join(timeout=2)
        self.thread = None


REPLAY = Replayer()


class Preview:
    """A song found online, heard before it is downloaded (the device's Search online, /songs/preview): the file is
    fetched into memory only, never saved among the songs, and its first PREVIEW_SECONDS play through the screen's
    output as a recording does. Stops by itself, on /songs/preview/stop, and when a lesson, the alarm or a song
    takes the keyboard."""
    PREVIEW_SECONDS = 30

    def __init__(self):
        self.stop_flag = threading.Event()
        self.thread = None
        self.key = None                         # (search, id) playing now

    def start(self, blob, key, seconds=None):
        """seconds: how much of it plays; a song of this piano is heard whole (None: PREVIEW_SECONDS)."""
        import io
        self.stop()
        mid = mido.MidiFile(file=io.BytesIO(blob))
        self.key = key
        self.limit = self.PREVIEW_SECONDS if seconds is None else seconds
        self.stop_flag.clear()
        self.thread = threading.Thread(target=self._run, args=(mid,), daemon=True)
        self.thread.start()

    def playing(self):
        return self.key if self.thread is not None and self.thread.is_alive() else None

    def _run(self, mid):
        used, t0, at = set(), time.monotonic(), 0.0
        try:
            for msg in mid:                     # mido gives each message's seconds after the one before
                at += msg.time
                if at > getattr(self, "limit", self.PREVIEW_SECONDS):
                    break
                wait = t0 + at - time.monotonic()
                if wait > 0 and self.stop_flag.wait(wait):
                    break
                if self.stop_flag.is_set() or keyboard_busy():
                    break
                if msg.is_meta or msg.type == "sysex":
                    continue
                data = msg.bytes()
                # never the voice of channel 1: that channel is the player's piano (as GameBand's band)
                if (data[0] & 0x0F) == 0 and ((data[0] & 0xF0) == 0xC0 or
                                              ((data[0] & 0xF0) == 0xB0 and len(data) > 1 and data[1] in (0, 32))):
                    continue
                used.add(data[0] & 0x0F)
                LIVE_OUT.raw(list(data))
        except Exception as e:                  # a broken file: the preview ends, nothing else
            log(f"Preview: {e}")
        finally:
            if not keyboard_busy():
                for ch in used:
                    LIVE_OUT.raw([0xB0 | ch, 64, 0])
                    LIVE_OUT.raw([0xB0 | ch, 123, 0])
            self.key = None

    def stop(self):
        self.stop_flag.set()
        if self.thread is not None:
            self.thread.join(timeout=2)
        self.thread = None
        self.key = None


PREVIEW = Preview()
SONG_LISTEN_MAX = 600       # seconds: a song heard before its lesson plays whole, up to this long


def song_notes(blob, seconds=SONG_LISTEN_MAX):
    """The notes of a MIDI file for the screen's own sound (Sound on this device): [start, note, velocity 0-1,
    length] in seconds, up to `seconds`, drums left out (channel 10), as Preview plays it on the keyboard."""
    import io
    mid = mido.MidiFile(file=io.BytesIO(blob))
    out, held, at = [], {}, 0.0
    vol, expr = {}, {}                          # each channel's volume (CC 7) and expression (CC 11)
    for msg in mid:
        at += msg.time
        if at > seconds:
            break
        if msg.type == "control_change" and msg.control in (7, 11):
            (vol if msg.control == 7 else expr)[msg.channel] = msg.value
            continue
        if msg.type not in ("note_on", "note_off") or msg.channel == 9:
            continue
        key = (msg.channel, msg.note)
        if key in held:                         # a note struck again or let go: the one before ends here
            t0, vel, i = held.pop(key)
            out[i][3] = round(max(0.05, at - t0), 3)
        if msg.type == "note_on" and msg.velocity > 0:
            held[key] = (at, msg.velocity, len(out))
            # as the Armonico Pi hears them (armonico_pi.Sampler.cc_gain): 1 at a GM instrument's start, a square law
            g = min(1.6, (vol.get(msg.channel, 100) / 100) ** 2 * (expr.get(msg.channel, 127) / 127) ** 2)
            out.append([round(at, 3), msg.note, round(min(1.0, msg.velocity / 127 * g), 2), 0.5])
    for t0, vel, i in held.values():            # still held when the file or the time ends
        out[i][3] = round(max(0.05, min(at, seconds) - t0), 3)
    return out

# The lesson screen draws the pictures of the Armonico Pi's screens (device/ui/data): the anime theme's rooftops, her
# room and her balcony, and the logos. The installer copies device/ on every install, so they are here on a general
# install too. Read straight from the files: nothing is made from them on the server.
ART_DIR = Path(__file__).resolve().parent.parent / "device" / "ui" / "data"
ART_TYPES = {".jpg": "image/jpeg", ".png": "image/png", ".svg": "image/svg+xml"}
# primo/: the grand with the bow tie, drawn once by the device's own code (device/ui/characters.py, _grand)
_ART_RE = re.compile(r"/art/((anime/(balcony/)?[a-z0-9_]+\.(jpg|png))|(primo/[a-z]+\.png)|(logos/[a-z0-9-]+\.(png|svg)))")
_ART_JSON = {}


# ---------------------------------------------------------------- the house, for the smart home page
# Home Assistant's address and token come from RUN_DIR/ha.env, written by root before the engine starts
# (ha_share.sh) or when the device's screen keeps or forgets them: only those two lines of the secrets file.
# Read only: the page shows the house, it does not switch anything. The token never leaves this process.
HA_SHARE = RUN_DIR / "ha.env"
_HOME = {"t": 0.0, "data": None}
HOME_TTL = 15                      # seconds a reading is kept: every screen that opens the page shares it


def ha_access():
    """(url, token) from the shared file, the installer's first and then the device's; (None, None) without one."""
    vals = {}
    try:
        for line in HA_SHARE.read_text().splitlines():
            m = re.fullmatch(r"(HA_(?:DEVICE_)?(?:URL|TOKEN))='([^']*)'", line.strip())
            if m:
                vals[m.group(1)] = m.group(2)
    except OSError:
        return None, None
    for u, t in (("HA_URL", "HA_TOKEN"), ("HA_DEVICE_URL", "HA_DEVICE_TOKEN")):
        if vals.get(u) and vals.get(t) and re.fullmatch(r"https?://[A-Za-z0-9._:\[\]-]{1,200}(?:/[A-Za-z0-9._~/-]{0,200})?", vals[u]):
            return vals[u].rstrip("/"), vals[t]
    return None, None


def _ha_name(e):
    return str((e.get("attributes") or {}).get("friendly_name") or e.get("entity_id", ""))[:60]


def home_summary(states):
    """What the page's tiles show, from Home Assistant's /api/states: the lights, the air conditioner, the
    temperature, the TV and what changed last. Only names, states and numbers."""
    by = {}
    for e in states if isinstance(states, list) else []:
        if isinstance(e, dict) and isinstance(e.get("entity_id"), str) and "." in e["entity_id"]:
            by.setdefault(e["entity_id"].split(".", 1)[0], []).append(e)
    live = lambda e: e.get("state") not in ("unavailable", "unknown")
    lights = [e for e in by.get("light", []) if live(e)]
    out = {"lights": {"on": sorted(_ha_name(e) for e in lights if e.get("state") == "on")[:8],
                      "count": len(lights)} if lights else None}
    climate = next((e for e in by.get("climate", []) if live(e)), None)
    if climate:
        a = climate.get("attributes") or {}
        out["climate"] = {"name": _ha_name(climate), "state": str(climate.get("state"))[:20],
                          "now": a.get("current_temperature"), "target": a.get("temperature")}
    temps = []
    for e in by.get("sensor", []):
        a = e.get("attributes") or {}
        if a.get("device_class") == "temperature" and live(e):
            try:
                temps.append({"name": _ha_name(e), "value": round(float(e["state"]), 1), "unit": str(a.get("unit_of_measurement") or "°C")[:4]})
            except (TypeError, ValueError):
                pass
    out["temps"] = temps[:3]
    tv = next((e for e in by.get("media_player", []) if live(e) and (e.get("attributes") or {}).get("device_class") == "tv"), None) \
        or next((e for e in by.get("media_player", []) if live(e)), None)
    if tv:
        a = tv.get("attributes") or {}
        out["tv"] = {"name": _ha_name(tv), "state": str(tv.get("state"))[:20], "title": str(a.get("media_title") or "")[:80]}
    shown = [e for d in ("light", "climate", "media_player", "switch", "cover", "lock") for e in by.get(d, []) if live(e)]
    shown.sort(key=lambda e: str(e.get("last_changed") or ""), reverse=True)
    out["recent"] = [{"name": _ha_name(e), "state": str(e.get("state"))[:20], "at": str(e.get("last_changed") or "")[:25]} for e in shown[:4]]
    return out


def home_states():
    """The house now, or {"connected": False} without Home Assistant's token, or when it did not answer."""
    now = time.time()
    if _HOME["data"] is not None and now - _HOME["t"] < HOME_TTL:
        return _HOME["data"]
    url, token = ha_access()
    if not url:
        data = {"connected": False}
    else:
        try:
            req = Request(url + "/api/states", headers={"Authorization": "Bearer " + token, "Accept": "application/json"})
            with urlopen(req, timeout=4) as r:
                states = json.loads(r.read(8_000_000).decode("utf-8", "replace"))
            data = {"connected": True, **home_summary(states)}
        except Exception as e:                      # refused, away or slow: the page says so, nothing else
            data = {"connected": False, "error": "token" if getattr(e, "code", 0) in (401, 403) else "away"}
    _HOME.update(t=now, data=data)
    return data


def art_file(path):
    """The file of an /art/ address, or None: only names of the kind the pictures have, inside ART_DIR."""
    m = _ART_RE.fullmatch(path)
    if not m:
        return None
    f = (ART_DIR / m.group(1)).resolve()
    try:
        f.relative_to(ART_DIR.resolve())
    except ValueError:
        return None
    return f if f.is_file() else None


def _npy_floats(raw):
    """One array of a .npz (a .npy file): its shape and its numbers, read without numpy (the lessons need none).
    Only what relight.npz holds: little-endian float16 or float32, in C order."""
    import ast
    import struct
    if raw[:6] != b"\x93NUMPY":
        raise ValueError("not a .npy file")
    major = raw[6]
    if major == 1:
        hlen, at = struct.unpack("<H", raw[8:10])[0], 10
    else:
        hlen, at = struct.unpack("<I", raw[8:12])[0], 12
    head = ast.literal_eval(raw[at:at + hlen].decode("latin-1"))
    if head.get("fortran_order"):
        raise ValueError("Fortran order")
    kind = {"<f2": "e", "<f4": "f"}[head["descr"]]
    shape = tuple(head["shape"])
    n = 1
    for d in shape:
        n *= d
    body = raw[at + hlen:]
    vals = struct.unpack("<" + kind * n, body[:n * struct.calcsize(kind)])
    return list(shape), [round(v, 4) for v in vals]


def art_json(name):
    """The data the screen draws her with: balcony.json as it is, and relight.npz (the evening's and the night's
    light of her room, anime.Pics.relit) as JSON. Kept once read."""
    if name in _ART_JSON:
        return _ART_JSON[name]
    out = None
    try:
        if name == "balcony":
            out = json.loads((ART_DIR / "anime" / "balcony.json").read_text(encoding="utf-8"))
        elif name in ("stars", "cities"):            # the sky theme's 519 stars and its cities with no internet
            out = json.loads((ART_DIR / f"{name}.json").read_text(encoding="utf-8"))
        elif name == "relight":
            out = {}
            with zipfile.ZipFile(ART_DIR / "anime" / "relight.npz") as z:
                for item in z.namelist():
                    shape, vals = _npy_floats(z.read(item))
                    out[item.rsplit(".", 1)[0]] = {"shape": shape, "v": vals}
    except Exception as e:
        log(f"Art data {name}: {e!r}")
        out = None
    _ART_JSON[name] = out
    return out


# The keyboard, picked and measured on the lesson screen (Settings › Keyboard) instead of in reconfigure: the
# keyboards connected now, and its lowest and highest key, as reconfigure asks for them. The engine has no right to
# write the configuration, so the choice goes to a request file and the root unit (keyboard.path) writes it and
# restarts the services. The Armonico Pi keeps its own keyboard settings on its screen.
KEYBOARD_REQUEST = DATA_DIR / "keyboard-request"
_KB_SKIP = ("Midi Through", "Through Port", "RtMidi", "VirMIDI", "Armonico Pi")
MEASURE = {"port": None, "low": None, "high": None, "state": "idle", "at": 0.0, "why": ""}
MEASURE_LOCK = threading.Lock()
MEASURE_WAIT = 30          # seconds for each of the two keys, as reconfigure waits


def keyboard_names():
    """The MIDI keyboards connected now, by the name the ALSA sequencer gives them (the port number left out, as
    MIDI_DEVICE is written), the piano's own virtual ports and Midi Through aside."""
    try:
        names = mido.get_input_names()
    except Exception:
        return []
    out = []
    for n in names:
        if any(x in n for x in _KB_SKIP):
            continue
        short = re.sub(r"\s+\d+:\d+$", "", n).strip()
        short = short.split(":")[0].strip() or short
        if short and short not in out:
            out.append(short)
    return out


def _measure_run(name, run=None):
    """Opens the keyboard picked and waits for its lowest key, then its highest (MEASURE, read by the screen).
    run: this measure's number. Measure pressed again while one ran set "cancel" and at once "low"
    again, so the first thread never saw the cancel and both wrote their keys into the same MEASURE; a thread whose
    number is no longer MEASURE's now stops and writes nothing."""
    port = None
    try:
        ins = [n for n in mido.get_input_names() if name in n]
        if not ins:
            raise OSError(tr("The keyboard is not connected"))
        port = mido.open_input(ins[0])
        for step in ("low", "high"):
            with MEASURE_LOCK:
                if MEASURE.get("run") != run:
                    return
                MEASURE.update(state=step, at=time.time())
            end = time.time() + MEASURE_WAIT
            got = None
            while time.time() < end and got is None:
                with MEASURE_LOCK:
                    if MEASURE["state"] == "cancel" or MEASURE.get("run") != run:
                        return
                for msg in port.iter_pending():
                    if msg.type == "note_on" and msg.velocity > 0:
                        got = msg.note
                        break
                time.sleep(0.02)
            if got is None:
                with MEASURE_LOCK:
                    if MEASURE.get("run") == run:
                        MEASURE.update(state="failed", why=tr("No key arrived"))
                return
            with MEASURE_LOCK:
                if MEASURE.get("run") != run:
                    return
                MEASURE[step] = got
            time.sleep(0.4)                     # the same key let go and pressed again is not the second one
            for _ in port.iter_pending():
                pass
        with MEASURE_LOCK:
            if MEASURE.get("run") != run:
                return
            lo, hi = sorted((MEASURE["low"], MEASURE["high"]))
            # 11: an octave of 12 keys, C to B, as a small 12-key MIDI controller has; it was 12, a C to the next C,
            # and a 12-key keyboard failed here though reconfigure took it
            if hi - lo < 11:
                MEASURE.update(state="failed", why=tr("Less than an octave apart: press the lowest key, then the highest"))
            else:
                MEASURE.update(state="done", low=lo, high=hi)
    except Exception as e:
        with MEASURE_LOCK:
            if MEASURE.get("run") == run:
                MEASURE.update(state="failed", why=str(e))
    finally:
        if port is not None:
            try:
                port.close()
            except Exception:
                pass


def measure_start(name):
    if name not in keyboard_names():
        return False
    with MEASURE_LOCK:
        if MEASURE["state"] in ("low", "high"):
            MEASURE["state"] = "cancel"
        run = MEASURE.get("run", 0) + 1
        MEASURE.update(port=name, low=None, high=None, state="low", at=time.time(), why="", run=run)
    threading.Thread(target=_measure_run, args=(name, run), name="kb_measure", daemon=True).start()
    return True


def keyboard_info():
    with MEASURE_LOCK:
        m = dict(MEASURE)
    return {"current": PIANO_NAME, "low": LOW, "high": HIGH, "connected": keyboard_names(),
            "measure": m, "requested": KEYBOARD_REQUEST.exists() and not IN_APP, "device": IS_DEVICE, "app": IN_APP,
            "win": MIDI_MQTT}


def keyboard_request(name, low, high):
    """The keyboard picked and its range, for the root unit to write into the configuration (keyboard_apply.sh).
    One line each, checked here and again there."""
    if not (isinstance(name, str) and re.fullmatch(r"[\w .()\-+]{1,60}", name)):
        return False
    if not all(isinstance(x, int) and not isinstance(x, bool) and 0 <= x <= 127 for x in (low, high)):
        return False
    if high - low < 12:
        return False
    write_atomic(KEYBOARD_REQUEST, f"{name}\n{low}\n{high}\n")
    return True


FAILS = {}                  # address -> times of wrong screen codes
ALL_FAILS = []              # times of wrong screen codes from every address, the last 10 minutes
FOUND = {}                  # search id -> [(name, url, credit)], one per screen
FOUND_LOCK = threading.Lock()   # two screens searching at once kept overwriting each other
UPLOAD_MAX = 4 * 1024 * 1024


def piano_arrangement(path):
    """A song's file made a piano arrangement (piano_numbers.to_piano), once: a file already one is left alone."""
    try:
        if to_piano(path):
            log(f"{Path(path).name}: every instrument moved to the piano, the drums taken out")
    except Exception as e:                     # an unreadable file says so where it is read
        log(f"{Path(path).name}: not made a piano arrangement: {e}")


def song_check(path):
    """What the screen says about a new song file: its name, notes and parts, or why it is no use."""
    _SONG_CACHE.clear()
    piano_arrangement(path)
    try:
        song, notes, rhythm, *_ = load_song(path.stem)
    except Exception as e:
        return {"name": path.stem, "ok": False, "why": tr("The file could not be read: {e}", e=e)}
    if not notes:
        return {"name": path.stem, "ok": False, "why": tr("No melody was found in it")}
    if IS_DEVICE and too_wide(*song_width(path.stem)):
        # kept all the same: Vivaldi's Winter came as a zip of its movements, and the first one, too
        # wide for the 13 keys, was deleted on download, so it was never found. The songs' list marks it (song_info)
        return {"name": path.stem, "ok": False, "wide": True, "why": tr(WIDE_WHY)}
    return {"name": path.stem, "ok": True, "notes": len(notes), "parts": len(phrases(notes, rhythm))}


def save_upload(filename, blob):
    """A MIDI file sent from the screen, saved in the songs folder under a safe name."""
    if not blob.startswith(b"MThd"):
        raise ValueError(tr("This is not a MIDI file"))
    # the spaces go before the extension is taken off: "x.mid " was saved as "x.mid.mid"
    stem = re.sub(r"\.(mid|midi|kar)$", "", Path(filename).name.strip(), flags=re.I)
    safe = re.sub(r"[^\w \-().\u0590-\u05ff]", "_", stem).strip(" ._") or "uploaded"
    # a file name holds 255 bytes: a longer one was a 500 with the folder's path in it (260 Latin letters, 130 Hebrew)
    safe = safe.encode("utf-8")[:180].decode("utf-8", "ignore").strip(" ._") or "uploaded"
    path = MIDI_DIR / f"{safe}.mid"
    n = 2
    while path.exists():                       # never overwrite a song that is already there
        path = MIDI_DIR / f"{safe} ({n}).mid"
        n += 1
    path.write_bytes(blob)
    return path
ENGINE = None               # the engine, for the screen's actions
_SONG_CACHE = {}


def has_band(path):
    """Does the file have other instruments besides the melody? Only then is there a band.

    A shortcut, or a file with the melody alone, has one track: the full run is then the
    player alone, and nothing on the screen should promise a band.
    """
    if not path:
        return False
    try:
        mid = mido.MidiFile(str(path))
        if len(mid.tracks) < 2:
            return False
        skip = melody_track(mid)
        return any(msg.type == "note_on" and msg.velocity
                   for i, tr in enumerate(mid.tracks) if i != skip for msg in tr)
    except Exception:
        return False


_SONG_LOCK = threading.Lock()          # one song is read at a time: parsing a big MIDI file takes seconds on the Pi
_SONG_WARM = {"started": False, "done": False}
_SONG_DISK = DATA_DIR / "songs_cache.json"
_CODE_TAG = str(Path(__file__).stat().st_mtime_ns) if Path(__file__).exists() else "0"   # new code, new answers


def _song_disk_key(key):
    return f"{_CODE_TAG}|{key[0]}|{key[1]}"


def _song_disk_load():
    """What was worked out about each song before the last restart: the work is not repeated at every start."""
    try:
        data = json.loads(_SONG_DISK.read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _song_disk_save(key, value):
    data = {k: v for k, v in _song_disk_load().items() if k.startswith(_CODE_TAG + "|")}
    data[_song_disk_key(key)] = list(value)
    tmp = _SONG_DISK.with_name(_SONG_DISK.name + ".tmp")
    try:
        tmp.write_text(json.dumps(data))
        tmp.replace(_SONG_DISK)
    except OSError:
        pass


def _song_compute(name, f, key):
    """A song that cannot be a lesson keeps the reason, so the screens and "armonico status" can say why it
    is missing instead of hiding it. One reader at a time (the lock); a thread that waited finds it done."""
    with _SONG_LOCK:
        if key in _SONG_CACHE:
            return _SONG_CACHE[key]
        saved = _song_disk_load().get(_song_disk_key(key))
        if isinstance(saved, list) and len(saved) == SONG_INFO_LEN:
            _SONG_CACHE[key] = tuple(saved)
            return _SONG_CACHE[key]
        try:
            if f:
                piano_arrangement(f)           # a song from before the rule, or copied in by hand: a piano one now
            song, notes, rhythm, *_ = load_song(name)
            parts = len(phrases(notes, rhythm)) if notes else 0
            change, span = song_width(name) if notes and IS_DEVICE else (0.0, 0)
            res = (parts, has_band(f), None if notes else "no melody notes in the file",
                   learner.song_level(notes, rhythm, parts)[0] if notes else None, change, span)
        except Exception as e:
            res = (0, False, str(e) or type(e).__name__, None, 0.0, 0)
        _SONG_CACHE[key] = res
        _song_disk_save(key, res)
        return res


def _song_warm():
    """In the background, once: every song worked out one after the other, so the first overview after a start
    does not read them all at once (the lesson screen asked again every 2 seconds, each ask started the same
    work again, and the engine sat at full processor for minutes with port 8099 not answering)."""
    try:
        for f in sorted(MIDI_DIR.glob("*.mid"), key=lambda f: f.stem.lower()):
            _song_compute(f.stem, find_midi(f.stem) or f, (f.stem, f.stat().st_mtime))
    except Exception as e:
        log(f"The songs were not all read ahead: {e}")
    _SONG_WARM["done"] = True


def song_info(name, f, key):
    """(parts, has a band, why it cannot be a lesson, level, the share of the tune's steps changed on the 13 keys,
    the tune's span in semitones) of one song. A song not worked out yet while the
    background reading still runs is shown at once as a song with its first lesson to come, and its real
    numbers follow in the next overview."""
    got = _SONG_CACHE.get(key)
    if got is not None:
        return got
    if not _SONG_WARM["done"]:
        saved = _song_disk_load().get(_song_disk_key(key))
        if isinstance(saved, list) and len(saved) == SONG_INFO_LEN:
            _SONG_CACHE[key] = tuple(saved)
            return _SONG_CACHE[key]
        if not _SONG_WARM["started"]:
            _SONG_WARM["started"] = True
            threading.Thread(target=_song_warm, daemon=True, name="songs-warm").start()
        return (1, False, None, None, 0.0, 0)
    return _song_compute(name, f, key)


_SECS = {}                 # (file, mtime) -> the song's length in seconds, as it plays at its own tempo
_SECS_BUSY = {"on": False}


def _secs_warm(files):
    try:
        for f, key in files:
            if key not in _SECS:
                try:
                    _SECS[key] = round(mido.MidiFile(str(f)).length)
                except Exception:
                    _SECS[key] = None
    finally:
        _SECS_BUSY["on"] = False


def band_voices_reset(setup, events):
    """The messages that set every band channel a song uses back to the grand piano before its own setup: the
    controllers reset (CC 121) does not touch a channel's instrument, so Eine kleine Nachtmusik's violins stayed on
    channels 1-4 and every song after it, whose file sets no instrument there (Ode to Joy, Für Elise...), had a
    violin for a band. Channel 1 (the player's piano) and the drums are left alone."""
    out = []
    for ch in sorted({d[0] & 0x0F for d in list(setup) + list(events)}):
        out.append(bytes([0xB0 | ch, 121, 0]))
        if ch not in (0, 9):
            out += [bytes([0xB0 | ch, 0, 0]), bytes([0xB0 | ch, 32, 0]), bytes([0xC0 | ch, 0])]
    return out


def song_secs(f, key):
    """How long the song plays (seconds), for the song cards; None while it is measured (on a thread, once per file:
    reading every file on each list would cost seconds on a Pi 3) or when the file cannot be read."""
    return _SECS.get(key)


def song_list():
    """Every song, with how far the lessons got: for the song cards on the screen."""
    progress = load_progress()
    settings, now = load_settings(), time.time()
    # Only real songs (MIDI files) belong on the screen. A shortcut is a trigger, not a song,
    # so it never appears here even when it has no matching file.
    names, taken = [], set()
    for f in sorted(MIDI_DIR.glob("*.mid"), key=lambda f: f.stem.lower()):
        if _song_norm(f.stem) not in taken:
            names.append(f.stem)
            taken.add(_song_norm(f.stem))
    out = []
    for name in names:
        f = find_midi(name)
        # "System" is a shipped classical file; any other file in the songs folder is user-uploaded.
        is_system = f is not None and f.stem in SYSTEM_SONGS
        key = (name, f.stat().st_mtime if f else 0)
        # not read yet while the songs are read in the background: shown as being read, not as "1 part · new"
        reading = key not in _SONG_CACHE and not _SONG_WARM["done"]
        total, band, problem, level, change, span = song_info(name, f, key)
        reading = reading and key not in _SONG_CACHE
        wide = bool(total and too_wide(change, span))
        if wide:
            total, problem = 0, tr(WIDE_WHY)           # not a lesson, and not in the game, until a keyboard is measured
        got = progress.get(progress_key(name))
        got = got if isinstance(got, dict) else progress.get(name)     # kept under the file's name before
        rec = dict(got) if isinstance(got, dict) else {}
        plan = song_plan(rec, total, settings, now) if total else None
        out.append({"name": name, "total": total, "learned": len(plan["known"]) if plan else 0,
                    "system": is_system, "problem": problem, "wide": wide,
                    "last": rec.get("last"), "score": rec.get("score"), "band": band,
                    "due": len(plan["due"]) if plan else 0, "new_next": len(plan["new"]) if plan else 0,
                    "states": plan["states"] if plan else {"settling": 0, "steady": 0},
                    "faded": learner.comeback(rec.get("parts"), now),     # parts gone too far, to be learned again
                    "level": level, "credit": song_credit(f), "secs": song_secs(f, key), "reading": reading})
    todo = [(find_midi(o["name"]), (o["name"], find_midi(o["name"]).stat().st_mtime)) for o in out
            if o["secs"] is None and find_midi(o["name"]) is not None and (o["name"], find_midi(o["name"]).stat().st_mtime) not in _SECS]
    if todo and not _SECS_BUSY["on"]:
        _SECS_BUSY["on"] = True
        threading.Thread(target=_secs_warm, args=(todo,), daemon=True, name="songs-secs").start()
    return out


def lesson_refusal(name):
    """(HTTP status, why, the reason in words) when a song is known not to be a lesson, or None. The same
    checks as song_list and Engine._lesson, read from what song_info already worked out (the memory, then the file it
    keeps), so the normal start reads no MIDI file: a song not worked out yet goes on to the engine, which checks it
    there as before. 404 no_song: no file and no shortcut of that name. 422 no_melody, unreadable or wide: the song is
    there and cannot be a lesson on this keyboard."""
    f = find_midi(name)
    want = name.lower().replace("_", " ")
    if f is None:
        if any(k.lower().replace("_", " ") == want for k in load_shortcuts()):
            return None                        # a shortcut with no file: its notes are in shortcuts.conf
        return 404, "no_song", tr("No song named: {name}", name=name)
    try:
        mtime = f.stat().st_mtime
    except OSError:
        return None
    info = None
    for key in dict.fromkeys(((name, mtime), (f.stem, mtime))):
        info = _SONG_CACHE.get(key)
        if info is None:
            saved = _song_disk_load().get(_song_disk_key(key))
            info = tuple(saved) if isinstance(saved, list) and len(saved) == SONG_INFO_LEN else None
        if info is not None:
            break
    if info is None:
        return None
    total, _band, problem, _level, change, span = info
    if problem == "no melody notes in the file" or (not problem and not total):
        return 422, "no_melody", tr("No melody was found in it")
    if problem:
        return 422, "unreadable", tr("The file could not be read: {e}", e=problem)
    if too_wide(change, span):
        return 422, "wide", tr(WIDE_WHY)
    return None


def lesson_blocked():
    """(why, the reason in words) when a lesson cannot start now, or None: the alarm is ringing, or the
    USB keyboard a lesson needs is unplugged. POST /lesson refuses at once with it (409); before, the lesson was queued
    and failed in the engine, and only Telegram was told. The Armonico Pi's own keys are never unplugged: there only
    the alarm counts."""
    if FLAG_ALARM.exists():
        return "alarm", tr("The alarm is playing, the lesson did not start")
    if not IS_DEVICE and ENGINE is not None and ENGINE.unplugged.is_set():
        return "keyboard", tr("The keyboard is not connected, the lesson did not start")
    return None


GAME_NOTES = 48           # the game plays at least this much of a song, then on to where a phrase ends (game_cut)
GAME_WHOLE = 200          # a song up to this many notes is played whole: it ends where the song ends, not in the middle
GAME_MAX = 400            # the most any run of the game can hold (the band takes as many)
GAME_STEP = 0.02          # seconds: the least time between two notes in the game. The file's own time is kept: before,
                          # every gap was squeezed into 0.25 to 2 s, so a song with fast notes or long rests lost its
                          # rhythm and the band, fitted to the squeezed time, ran at a different speed in every stretch


def game_song(rnd=None, skip="", song=""):
    """The song of the device's game (views_game.py): a started song that is fading, at random among
    them; with none fading, the started song remembered least. A song never started is not played in
    the game. With no song started at all, the easiest song (by level, then by length).
    skip: the song on screen when "Other song" is asked; it is passed over while there is another
    that the rules allow, and "only" says there was none (it plays again).
    song: a song picked on the screen: that one, whatever the rules ("why": "chosen").
    {"ok", "name", "why": "fading" / "least" / "easiest" / "chosen", "recall", "only", "notes": [[midi, seconds to the next]]}"""
    import random
    rnd = rnd or random
    progress, now = load_progress(), time.time()
    songs = [s for s in song_list() if s.get("total") and not s.get("problem")]
    started, weak = [], []
    for s in songs:
        got = progress.get(progress_key(s["name"]))
        got = got if isinstance(got, dict) else progress.get(s["name"])
        parts = got.get("parts") if isinstance(got, dict) else None
        if not isinstance(parts, dict):
            continue
        rs = [r for r in (learner.recall_now(p, now) for p in parts.values() if isinstance(p, dict)) if r is not None]
        if rs:
            r = sum(rs) / len(rs)
            started.append((r, s["name"]))
            if r < learner.FADING:
                weak.append((r, s["name"]))
    other = lambda xs: [x for x in xs if x[1] != skip] or xs
    only = False
    if song:
        if not any(s["name"] == song for s in songs):
            return {"ok": False}
        name, why = song, "chosen"
        r = next((x[0] for x in started if x[1] == song), None)
    elif weak or started:
        weak2, started2 = [x for x in weak if x[1] != skip], [x for x in started if x[1] != skip]
        if weak2:
            (r, name), why = rnd.choice(weak2), "fading"
        elif started2:
            (r, name), why = min(started2), "least"
        else:                                    # the one started song is the one on screen
            (r, name), why = min(other(weak) or other(started)), ("fading" if weak else "least")
            only = bool(skip)
    elif songs:
        order = {lv: i for i, lv in enumerate(learner.LEVELS)}
        ranked = sorted(songs, key=lambda s: (order.get(s.get("level"), len(order)), s["total"]))
        nxt = [s for s in ranked if s["name"] != skip]
        s = nxt[0] if nxt else ranked[0]         # "Other song" with none started: the next easiest
        name, r, why = s["name"], None, "easiest"
        only = not nxt and bool(skip)
    else:
        return {"ok": False}
    song_key, notes, rhythm, starts, _src, shift = load_song(name)
    if not notes:
        return {"ok": False}
    if rhythm and len(rhythm) == len(notes):
        steps = [max(GAME_STEP, d + g) for d, g in rhythm]     # the song's own time; the screen picks the speed
    else:
        steps = [0.5] * len(notes)
    # From one note's start in the file to the next one's: the file's own time exactly. A note held into the next
    # (legato) made length + gap longer than that, and the game ran slower than the file there
    if starts and len(starts) == len(notes) and all(isinstance(x, (int, float)) for x in starts):
        steps = [max(GAME_STEP, starts[i + 1] - starts[i]) if i + 1 < len(starts) else steps[i] for i in range(len(starts))]
    f = find_midi(song_key or name) or find_midi(name)
    heights = game_heights(name, notes, shift)
    # [the note on the keys, seconds to the next, the note's height]: the song as the lesson places it on the 13 keys
    # (fit_device: the whole song moved to the height and key where it fits, Ode to Joy on 1 to 5 as it is learned).
    # Only a note that still does not fit is shown on the key of its name, and it sounds where the song has it, in that
    # same key: nothing is moved that fits. Before, the game played every song at the file's own height
    # and key, and a song that sat right on the keys came out somewhere else
    return {"ok": True, "name": name, "why": why, "recall": None if r is None else round(r, 3), "only": only,
            "beat": file_beat(f),
            "notes": [[int(n), round(st, 3), int(h)] for n, st, h in zip(notes[:game_cut(notes, rhythm)], steps, heights)]}


def next_part_teaser(notes, rhythm, groups, learned):
    """What the next lesson brings, for the screen's "next time" (the anime theme's preview): the next part's first
    notes and their times, the notes in it that no part before it has, its biggest leap, and whether it is quicker
    than the song so far. None when the song is learned to its end."""
    if not groups or learned >= len(groups):
        return None
    idx = list(groups[learned])
    if not idx:
        return None
    step = lambda j: (rhythm[j][0] + rhythm[j][1]) if rhythm and j < len(rhythm) and rhythm[j] else 0.4
    seen = {notes[j] % 12 for g in groups[:learned] for j in g}
    part = [notes[j] for j in idx]
    leap = max((abs(b - a) for a, b in zip(part, part[1:])), default=0)
    before = [step(j) for g in groups[:learned] for j in g]
    mine = [step(j) for j in idx]
    quick = bool(before) and sorted(mine)[len(mine) // 2] < 0.8 * sorted(before)[len(before) // 2]
    return {"n": learned + 1, "notes": [int(n) for n in part[:12]], "steps": [round(step(j), 3) for j in idx[:12]],
            "new": sorted({n % 12 for n in part} - seen) if learned else [], "leap": int(leap), "quick": quick,
            "count": len(part)}


def game_heights(name, notes, shift):
    """Each note's height in the key the song was moved to (shift, which the band follows too): the notes before
    fit_device folded parts or single notes by octaves onto the keys, moved with the whole song. A note that fits
    is the same note; one folded onto the keys sounds an octave away from its key, where the song has it. The fitted
    notes when the two cannot be matched (not the same names apart from octaves)."""
    if not IS_DEVICE:
        return list(notes)
    try:
        _, raw, _r, _s, _src, raw_shift = load_song(name, fit=False)
    except Exception:
        return list(notes)
    if not raw or len(raw) != len(notes):
        return list(notes)
    move = shift - raw_shift
    out = [int(n) + move for n in raw]
    if any((a - b) % 12 for a, b in zip(out, notes)):
        # a white-key tune placed white key for white key (fit_relative): each key sounds the note of the song it
        # stands for, at the song's own height (the screen hands the keys' program the map, views_game.game_keymap)
        rel = fit_relative(list(raw))
        return out if rel is not None and rel[1] == [int(n) for n in notes] else list(notes)
    # Every note at the song's own height: the tune is heard as it is, and only the
    # key a note is played on folds onto the 13 keys (the side shows the octave, game_octave). Heard where it was
    # played, Bella Ciao's melody broke into octave jumps in 8 places. A tune that fits the keys is placed whole in one
    # octave (fit_device), so it has no fold and nothing here changes it. A C is on key 1 or on the high C by its own
    # height (views_game.game_start), so the high C never sounds under key 1
    return out


def file_beat(path):
    """Seconds of one beat at the start of a MIDI file (its first set_tempo; 120 a minute when it has none): the
    game counts in at the song's own beat, at the tempo chosen. None with no file."""
    if not path:
        return None
    try:
        for track in mido.MidiFile(str(path)).tracks:
            t = 0
            for msg in track:
                t += msg.time
                if msg.type == "set_tempo":
                    return round(msg.tempo / 1e6, 4)
                if t > 0 and msg.type == "note_on":
                    break
    except Exception:
        return None
    return 0.5


def game_cut(notes, rhythm):
    """How many notes of a song the game plays. It ended at note 48 wherever that fell, in the middle of a line of
    the tune. Now a song of up to GAME_WHOLE notes is played to its end (every song in the project), and a longer one
    to the end of the phrase note 48 is in (phrases: where the music itself breathes)."""
    n = len(notes)
    if n <= GAME_WHOLE:
        return n
    try:
        for part in phrases(notes, rhythm):
            if part and part[-1] >= GAME_NOTES - 1:
                return min(part[-1] + 1, GAME_MAX)
    except Exception:
        pass
    return min(n, GAME_MAX)


def lesson_count():
    """Lessons in the active profile's history: how much the player's level has to go on."""
    try:
        return len(load_history())
    except Exception:
        return 0


def player_level(settings=None):
    """The level the lessons follow: the one chosen in the settings, or with "auto" the player's
    own, from the skills (piano_learner.player_level)."""
    chosen = (settings or load_settings()).get("level", "auto")
    if chosen in learner.LEVELS:
        return chosen
    try:
        skills = load_learner().get("skills") or {}
    except Exception:
        skills = {}
    return learner.player_level(skills, lesson_count())


REC_UI = ("mode", "title", "seq", "midi", "show", "fing", "expect", "demo", "msg", "pos", "total")


def ui(**kw):
    at = kw.pop("at", None)                    # where kw["midi"] starts in the tune (fold_octs)
    if IS_DEVICE and "midi" in kw:
        kw["octs"] = fold_octs(kw["midi"], at)  # the device sounds a folded note where the tune has it (screen.py)
    with UI_LOCK:
        UI.update(kw)
        rec = RECORDER                 # read once: the lesson's end sets it to None from its own thread
        snap = {k: UI[k] for k in REC_UI} if rec is not None else None
    if snap is not None:
        rec.screen(snap)


class MqttInput:
    """Stands in for a mido input port when MIDI_TRANSPORT=mqtt: the same iter_pending() and
    close(), or a callback like mido.open_input(callback=...). Fed from <root>/midi/in."""
    _open = set()
    _lock = threading.Lock()

    def __init__(self, callback=None):
        self.callback = callback
        self.q = queue.Queue()
        with MqttInput._lock:
            MqttInput._open.add(self)

    def iter_pending(self):
        while True:
            try:
                yield self.q.get_nowait()
            except queue.Empty:
                return

    def close(self):
        with MqttInput._lock:
            MqttInput._open.discard(self)

    @classmethod
    def feed(cls, payload):
        """One message from <root>/midi/in, handed to every open stand-in port."""
        try:
            msg = mido.Message.from_bytes(bytes.fromhex(payload.decode("ascii", "replace")))
        except ValueError:
            return
        with cls._lock:
            ports = list(cls._open)
        for p in ports:
            if p.callback:
                p.callback(msg)
            else:
                p.q.put(msg)


def mqtt_midi_out(data):
    """Raw MIDI bytes for the keyboard, to the program that owns it (MIDI_TRANSPORT=mqtt)."""
    if ENGINE is not None:
        ENGINE.mq.publish(TOPIC_MIDI_OUT, bytes(data).hex(" "), qos=0)


# =========================
# Recording and history
# =========================
RECORDER = None             # the recorder of the lesson running now


class Recorder:
    """Records a whole lesson: every key the player presses, every demo note, every screen.

    It listens on its own input port, next to the one the lesson reads from, so each key is
    stamped the moment it arrives and the lesson itself is not touched. Saved as JSON for the
    screen's replay and as a MIDI file (player on track 1, demos on track 2) to download.
    """

    def __init__(self, song):
        self.song = song
        self.rdir = rec_dir()
        self.t0 = time.time()
        self.events = []
        self.lock = threading.Lock()
        self.port = None
        self.last_screen = None

    def start(self):
        # a pedal held since before the lesson sends nothing new: start from the state the bridge knows
        if UI.get("pedal"):
            self.add("p", 127)
        if MIDI_MQTT:
            self.port = MqttInput(callback=self.key)
            return
        ins = [n for n in mido.get_input_names() if PIANO_NAME in n] if PIANO_NAME else []
        if not ins:
            return
        try:
            self.port = mido.open_input(ins[0], callback=self.key)
        except Exception as e:                      # no recording is better than no lesson
            log(f"Recording did not start: {e}")

    def add(self, *event):
        with self.lock:
            self.events.append([round(time.time() - self.t0, 3), *event])

    def key(self, msg):
        if msg.type == "note_on":
            self.add("k", msg.note, msg.velocity)
        elif msg.type == "note_off":
            self.add("k", msg.note, 0)
        elif msg.type == "control_change" and msg.control == 64:
            self.add("p", msg.value)          # the sustain pedal

    def screen(self, snap):
        """A screen that changed. The notes of the piece (seq, midi) are written only when they
        change: a screen moves with every key, and a whole piece kept with each move made a long
        lesson's recording grow with the square of its length. A replay carries them on from the
        screen before (an older recording has them in every screen, and plays as it did)."""
        if snap != self.last_screen:
            last, self.last_screen = self.last_screen, snap
            if last is not None:
                snap = {k: v for k, v in snap.items() if k not in ("seq", "midi") or v != last.get(k)}
            self.add("u", snap)

    def stop(self):
        if self.port is not None:
            try:
                self.port.close()
            except Exception:
                pass
            self.port = None

    def save(self):
        """Writes the recording; returns its id, or None when nothing was played."""
        with self.lock:
            events = list(self.events)
        if not any(e[1] == "k" for e in events):
            return None
        # The date and time made two recordings a second apart collide, and made every
        # recording's name guessable from the hour a lesson was played.
        rid = time.strftime("%Y%m%d-%H%M%S", time.localtime(self.t0)) + "-" + secrets.token_hex(4)
        rdir = self.rdir               # the profile the lesson was for, even if it changes later
        try:
            rdir.mkdir(parents=True, exist_ok=True)
            data = {"id": rid, "song": self.song, "start": int(self.t0),
                    "length": events[-1][0] if events else 0, "events": events}
            (rdir / f"{rid}.json").write_text(json.dumps(data, ensure_ascii=False))
            mid_path = rdir / f"{rid}.mid"
            try:
                self.to_midi(events).save(str(mid_path))
            except Exception:
                mid_path.unlink(missing_ok=True)     # never leave a half-written file that no player opens
                raise
            for old in sorted(rdir.glob("*.json"))[:-REC_KEEP]:
                old.unlink(missing_ok=True)
                old.with_suffix(".mid").unlink(missing_ok=True)
        except Exception as e:        # a recording that cannot be written never ends the lesson with an error
            log(f"The recording was not saved: {e}")
            (rdir / f"{rid}.json").unlink(missing_ok=True)
            return None
        return rid

    @staticmethod
    def to_midi(events):
        """Two tracks that never mix: "You" on channel 1 with a grand piano and your pedal,
        "The lesson" on channel 2 with an electric piano, so the two sound and look different in
        any MIDI player. Markers say who plays when: "The lesson plays", "Your turn"."""
        tpb, tempo = 480, 500000                   # 120 bpm: one second is 960 ticks
        tick = lambda sec: int(sec * tpb * 1_000_000 / tempo)
        mid = mido.MidiFile(ticks_per_beat=tpb)
        you, lesson = mido.MidiTrack(), mido.MidiTrack()
        you.append(mido.MetaMessage("track_name", name="You", time=0))
        you.append(mido.MetaMessage("set_tempo", tempo=tempo, time=0))
        you.append(mido.Message("program_change", channel=0, program=0, time=0))       # grand piano
        lesson.append(mido.MetaMessage("track_name", name="The lesson (demo)", time=0))
        lesson.append(mido.Message("program_change", channel=1, program=4, time=0))    # electric piano
        last = {"you": 0, "lesson": 0}
        who = None

        def put(track, key, sec, msg):
            t = tick(sec)
            msg.time = max(0, t - last[key])
            last[key] = t
            track.append(msg)

        for e in events:
            sec, kind = e[0], e[1]
            if kind == "k":
                put(you, "you", sec, mido.Message("note_on" if e[3] else "note_off", channel=0, note=e[2], velocity=e[3]))
            elif kind == "p":
                put(you, "you", sec, mido.Message("control_change", channel=0, control=64, value=e[2]))
            elif kind == "d":
                put(lesson, "lesson", sec, mido.Message("note_on" if e[3] else "note_off", channel=1, note=e[2], velocity=e[3]))
            elif kind == "u":
                mode = e[2].get("mode")
                now = "lesson" if mode == "demo" else "you" if mode == "wait" else who
                if now != who and now is not None:
                    who = now
                    # a MIDI text event is Latin-1: a Hebrew title or an emoji made the file unwritable
                    text = "The lesson plays" if now == "lesson" else "Your turn"
                    put(you, "you", sec, mido.MetaMessage("marker", text=text))
        mid.tracks += [you, lesson]
        return mid


def load_history():
    try:
        data = json.loads(history_file().read_text())
        return [h for h in data if isinstance(h, dict)] if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def add_history(entry):
    data = load_history() + [entry]
    save_history(data)


def save_history(data):
    f = history_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(f, json.dumps(data[-1000:], ensure_ascii=False))


def _song_norm(name):
    return str(name or "").lower().replace("_", " ").strip()


def forget_history(song):
    """A song that starts over loses its lessons in the history too, so the progress list does not
    show lessons of a song that is back at the beginning. Recordings are left alone."""
    key = _song_norm(song)
    hist = load_history()
    kept = [h for h in hist if _song_norm(h.get("song")) != key]
    if len(kept) != len(hist):
        save_history(kept)


def existing_songs():
    """Every song still on disk, normalized the way the app matches names (case- and _-insensitive):
    the ones a person added and the shipped classical pieces."""
    try:
        stems = {_song_norm(p.stem) for p in MIDI_DIR.glob("*.mid")}
    except OSError:
        stems = set()
    # shortcuts are playable songs too (they may have no .mid), so their history and recordings
    # are not orphans: keep them, or prune_orphans would wipe a shortcut's rows on every restart
    return stems | {_song_norm(s) for s in SYSTEM_SONGS} | {_song_norm(s) for s in load_shortcuts()}


def prune_orphans(valid=None):
    """Clears ONLY the history rows and recordings a deleted song left behind, so no ghost rows
    remain. Progress is never touched here (a song's progress is removed, scoped, when the song
    itself is deleted). Best-effort, on the active profile. Returns the number of history rows removed."""
    valid = existing_songs() if valid is None else valid
    if not valid:
        return 0                    # an empty or unreadable songs folder: never delete anything
    removed = 0
    try:
        hist = load_history()
        kept = [h for h in hist if _song_norm(h.get("song")) in valid]
        if len(kept) != len(hist):
            removed = len(hist) - len(kept)
            save_history(kept)
    except (OSError, ValueError):
        pass
    try:
        for f in rec_dir().glob("*.json"):
            try:
                song = json.loads(f.read_text()).get("song")
            except (OSError, ValueError):
                continue
            if _song_norm(song) not in valid:
                f.unlink(missing_ok=True)
                f.with_suffix(".mid").unlink(missing_ok=True)
    except OSError:
        pass
    return removed


def stats():
    """Practice numbers for the screen: streak of days, this week, the last score."""
    hist = load_history()
    days = {time.strftime("%Y-%m-%d", time.localtime(h.get("start", 0))) for h in hist}
    streak, day = 0, time.time()
    if time.strftime("%Y-%m-%d", time.localtime(day)) not in days:
        day -= 86400                               # today not played yet: the streak is still alive
    while time.strftime("%Y-%m-%d", time.localtime(day)) in days:
        streak += 1
        day -= 86400
    week = [h for h in hist if h.get("start", 0) > time.time() - 7 * 86400]
    last = next((h for h in reversed(hist) if h.get("score") is not None), None)
    return {"streak": streak,
            "week_minutes": round(sum(h.get("secs") or 0 for h in week) / 60),
            "week_pieces": sum(h.get("new") or 0 for h in week),
            "week_lessons": len(week),
            "last_score": last.get("score") if last else None,
            "lessons": len(hist)}


def practice_state():
    """Today in numbers, for reminders in Home Assistant: published on piano/practice."""
    today = time.strftime("%Y-%m-%d")
    every = load_history()
    hist = [h for h in every if time.strftime("%Y-%m-%d", time.localtime(h.get("start", 0))) == today]
    # the minutes of each of the last 7 days, the oldest first and today last: the status screen draws the week
    days = [time.strftime("%Y-%m-%d", time.localtime(time.time() - d * 86400)) for d in range(6, -1, -1)]
    secs = dict.fromkeys(days, 0)
    for h in every:
        d = time.strftime("%Y-%m-%d", time.localtime(h.get("start", 0)))
        if d in secs:
            secs[d] += h.get("secs", 0)
    songs = [s for s in song_list() if s["total"]]
    due = sum(s["due"] for s in songs)
    # the song to suggest: the one with most parts due, then the one played last
    pick = max(songs, key=lambda s: (s["due"], s["last"] or 0), default=None)
    return {"lessons_today": len(hist), "minutes_today": round(sum(h.get("secs", 0) for h in hist) / 60),
            "due": due, "streak": stats()["streak"], "song": pick["name"] if pick and (pick["due"] or pick["last"]) else "",
            "week": [round(secs[d] / 60) for d in days]}


def recent_lessons(limit=5):
    """The last lessons, newest first, for the progress list on the screen."""
    keep = ("song", "start", "secs", "score", "stopped")
    return [{k: h.get(k) for k in keep} for h in reversed(load_history()[-limit:])]


def lesson_secs():
    """How long a lesson of each song usually takes: the median of its last 5 finished lessons."""
    by_song = {}
    for h in load_history():
        if not h.get("stopped") and h.get("secs"):
            by_song.setdefault(h.get("song"), []).append(h["secs"])
    return {s: sorted(v[-5:])[len(v[-5:]) // 2] for s, v in by_song.items()}


def recordings(limit=40):     # the screen shows these in numbered pages, 8 to a page
    out = []
    for f in sorted(rec_dir().glob("*.json"), reverse=True)[:limit]:
        try:
            d = json.loads(f.read_text())
            out.append({"id": d["id"], "song": d["song"], "start": d["start"],
                        "length": round(d.get("length", 0))})
        except (OSError, ValueError, KeyError, TypeError):      # a damaged file is passed over, not the whole page
            pass
    return out


# Names the screen may be reached by. Anything else in the Host header is refused, which
# stops DNS rebinding: a web page on the internet whose name points at this machine
# could otherwise read and control it from any browser in the home network.
EXTRA_HOSTS = {h.strip().lower() for h in ENV.get("LESSON_HOSTS", "").split(",") if h.strip()}


def host_allowed(host):
    import ipaddress, socket
    name = host.strip().lower()
    if name.startswith("["):                      # [ipv6]:port
        name = name[1:].split("]")[0]
    elif name.count(":") == 1:
        name = name.split(":")[0]
    try:
        ipaddress.ip_address(name)
        return True                               # an address typed by hand
    except ValueError:
        pass
    me = socket.gethostname().lower()
    return name in {"localhost", me, me + ".local"} | EXTRA_HOSTS


def private_address(addr):
    """This machine, or a local network: 10/8, 172.16/12, 192.168/16, link-local, IPv6 ULA. Not the carrier's shared
    space (100.64/10), not a public address."""
    import ipaddress
    try:
        ip = ipaddress.ip_address(str(addr).split("%")[0])
    except ValueError:
        return False
    if getattr(ip, "ipv4_mapped", None):
        ip = ip.ipv4_mapped
    if ip.is_loopback or ip.is_link_local:
        return True
    if ip.version == 4:
        return any(ip in ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
    return ip in ipaddress.ip_network("fc00::/7")


def shown_version(v=None):
    """The version as the footer shows it: 1.0 and not 1.0.0, a trailing zero patch dropped."""
    parts = str(APP_VERSION if v is None else v).split(".")
    return ".".join(parts[:2]) if len(parts) == 3 and parts[2] == "0" else ".".join(parts)


def install_id():
    """Changes with every fresh install (the data folder is new), so a browser that remembers the
    language or look of an earlier install on this address does not carry it over."""
    f = DATA_DIR / "install_id"
    try:
        return f.read_text().strip()
    except (OSError, ValueError):            # not text: written again, or every page of the screen fell on it
        pass
    # an install that already holds lessons is an update, not a new install: its browsers keep their settings
    if (DATA_DIR / "lessons.json").exists() or (DATA_DIR / "history.json").exists():
        new = "legacy"
    else:
        new = secrets.token_hex(6)
    try:
        f.write_text(new)
    except OSError:
        return "unsaved"                # the same every time, so a read-only folder does not clear the browser on each visit
    return new


# On the Armonico Pi the stop is a button chosen in its settings, not a key of the keyboard:
# the About text says so there (the English is also the Hebrew's key, so both change together).
DEVICE_TEXT = (("stopped by the stop key.", "stopped by the stop button."),
               ("וקליד העצירה עוצר אותו.", "וכפתור העצירה עוצר אותו."))


def inline_json(obj):
    """JSON to write inside the page's <script>. Every <, > and & is written as its \\u escape,
    which JavaScript reads back as the same letter: so no </script>, <!-- or <script in the
    wording can end the script or change how the browser reads the rest of it."""
    return (json.dumps(obj, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e")
            .replace("&", "\\u0026").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))


# each mark stands on a line of its own, and that line goes with it
ADDON_MARK = re.compile(r"(?:/\*addon:([a-z-]+)\*/|<!--addon:([a-z-]+)-->)\n")


def addon_page(page):
    """The add-ons' pieces of the lesson screen at its marked places (/*addon:NAME*/ in the style and the script,
    <!--addon:NAME--> in the HTML), asked at every render so they can follow a switch; a mark with nothing for
    it goes away. Then their (old, new) replacements, for a few words of the page that change with them."""
    parts, swaps = {}, []
    for got in piano_addons.call(ADDONS, "page", log=log):
        if not isinstance(got, dict):
            continue
        for k, v in got.items():
            if k == "replace" and isinstance(v, (list, tuple)):
                swaps += [x for x in v if isinstance(x, (list, tuple)) and len(x) == 2]
            elif isinstance(v, str):
                parts[k] = parts.get(k, "") + v
    page = ADDON_MARK.sub(lambda m: parts.get(m.group(1) or m.group(2), ""), page)
    for old, new in swaps:
        page = page.replace(str(old), str(new))
    return page


def addon_get(handler, path):
    """An add-on's answer to a GET of its own address: a status number, or (body, type, headers); None when
    no add-on has the address, or the one that has it failed (logged; the address is then not found)."""
    for got in piano_addons.call(ADDONS, "get", handler, path, log=log):
        if isinstance(got, int) or (isinstance(got, tuple) and len(got) == 3):
            return got
    return None


def addon_post(handler, path, data):
    """True once an add-on answered a POST of its own address. One that failed is logged and passed over, so
    the engine goes on with the address as if there were no add-on (a bug there never stops the other actions)."""
    return any(piano_addons.call(ADDONS, "post", handler, path, data, log=log))


def addon_cap(path, default):
    """The largest body an add-on takes on its own addresses (POST_CAPS), else the default."""
    for prefix, cap in piano_addons.merged(ADDONS, "POST_CAPS").items():
        if path.startswith(str(prefix)) and isinstance(cap, int):
            return cap
    return default


def render_page():
    """The lesson screen with everything the server fills in. The version goes into the page itself,
    so the footer is right on the first visit, before the code is entered and before any request."""
    page = addon_page(PAGE)
    if IS_DEVICE:
        for old, new in DEVICE_TEXT:
            page = page.replace(old, new)
    return (page.replace("/*FIRST*/36", str(FIRST_WHITE))
                .replace("/*LAST*/96", str(HIGH))
                .replace("/*DEVICE*/false", "true" if IS_DEVICE else "false")
                .replace("/*OCTAVE*/4", str(device_octave() or 4) if IS_DEVICE else "4")
                .replace("__CODE_PATH__", str(SCREEN_CODE_FILE))
                .replace("__OVERRIDES__", inline_json(load_overrides()))
                .replace("__EDITMODE__", "true" if EDIT_FLAG.exists() else "false")
                .replace("__VERSION__", shown_version())
                .replace("__INSTALL__", install_id())
                .replace("__REPO__", APP_REPO or "vestacorelabs/armonico")
                .replace("__SONG_TITLES_JS__", song_titles.js()))


def _no_constant(name):
    """NaN and Infinity are not JSON, though Python reads them: a speed or a volume of NaN
    failed deep inside an action instead of being refused."""
    raise ValueError(f"not a number: {name}")


def _finite_float(text):
    v = float(text)
    if v != v or v in (float("inf"), float("-inf")):   # 1e999 is read as infinity
        raise ValueError(f"not a finite number: {text}")
    return v


class StatusRelay:
    """The status screen's link to the broker, through this engine. The page used to get
    the broker's login and connect to it by itself over websockets: with Home Assistant's broker that was Home
    Assistant's own MQTT login, in the browser of anyone with the screen code. Now no login leaves this machine: the
    engine reads the piano's branch for the page (/api/status-stream) and sends only the screen's own few commands
    (/api/status-send). It starts on the first screen that asks."""
    SENDS = {"stop": None, "game/cmd": {"lessonstop||"}, "log/control": {"start", "stop"}}

    def __init__(self):
        self.lock = threading.Lock()
        self.last, self.subs, self.up, self.mq = {}, set(), False, None
        self.tokens = {}                    # token -> end time, handed by /api/status-login

    def token(self):
        now = time.time()
        for t, end in list(self.tokens.items()):
            if end < now:
                self.tokens.pop(t, None)
        t = secrets.token_urlsafe(24)
        self.tokens[t] = now + 12 * 3600
        while len(self.tokens) > 50:        # a few screens, not every visit ever
            self.tokens.pop(next(iter(self.tokens)), None)
        return t

    def token_ok(self, t):
        end = self.tokens.get(t or "")
        return bool(end and end > time.time())

    def start(self):
        with self.lock:
            if self.mq is not None:
                return
            c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"piano-status-{os.getpid()}-{os.urandom(3).hex()}")
            if MQTT_USER:
                c.username_pw_set(MQTT_USER, MQTT_PASS)
            c.on_connect, c.on_disconnect, c.on_message = self._conn, self._gone, self._msg
            c.connect_async(MQTT_HOST, MQTT_PORT)
            c.loop_start()
            self.mq = c

    def _conn(self, c, u, flags, rc, props=None):
        self.up = not getattr(rc, "is_failure", bool(rc))
        c.subscribe(TOPICS + "/#")
        self._push(("broker", "1" if self.up else "0"))

    def _gone(self, c, u, *a):
        self.up = False
        self._push(("broker", "0"))

    def _msg(self, c, u, m):
        if not m.topic.startswith(TOPICS + "/"):
            return
        k, v = m.topic[len(TOPICS) + 1:], m.payload[:4000].decode("utf-8", "replace")
        if k not in ("notes", "log") and (k in self.last or len(self.last) < 300):
            self.last[k] = v
        self._push(("m", k, v))

    def _push(self, item):
        for q in list(self.subs):
            try:
                q.put_nowait(item)
            except queue.Full:
                pass

    def reset(self):
        """The broker's settings changed (the Android app starts the engine again): the next screen connects anew."""
        with self.lock:
            c, self.mq, self.up = self.mq, None, False
            self.last = {}
        if c is not None:
            try:
                c.loop_stop()
                c.disconnect()
            except Exception:
                pass

    def listen(self):
        q = queue.Queue(1000)
        self.subs.add(q)
        return q

    def send(self, k, v):
        allowed = self.SENDS.get(k, False)
        if allowed is False or (allowed is not None and v not in allowed) or len(v) > 80 or not self.up:
            return False
        self.mq.publish(TOPICS + "/" + k, v)
        return True


RELAY = StatusRelay()


class UIHandler(BaseHTTPRequestHandler):
    timeout = 20            # a client that stops sending mid-request cannot hold a thread forever
    server_version = "Armonico"     # the Server header names no Python version
    sys_version = ""

    def refused(self):
        """Wrong Host, or a POST sent by a page from another site (cross-site request forgery)."""
        if not host_allowed(self.headers.get("Host", "")):
            self.answer(403)
            return True
        if UI_PRIVATE_ONLY and not private_address(self.client_address[0]):
            self.answer(403)
            return True
        return False

    def cross_site(self):
        from urllib.parse import urlparse
        origin = self.headers.get("Origin")
        if not origin:
            return False                          # not a browser: curl, Home Assistant, scripts
        return urlparse(origin).netloc.lower() != self.headers.get("Host", "").lower()

    # Everything a screen reads or changes sits behind the same door. The page itself, the
    # fonts and the recorded piano stay open, so a screen that was never let in still draws
    # enough to ask for the code.
    OPEN_GETS = ("/sounds/", "/fonts/", "/art/")

    def peer(self):
        """The client's address. With LESSON_PROXIED, a request from 127.0.0.1 may name the real
        client in X-Forwarded-For (the first one, which the front door puts before any the
        client sent itself). Without it, the address of the connection, as always."""
        ip = self.client_address[0]
        if UI_PROXIED and ip in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
            fwd = (self.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
            if fwd:
                return fwd
        return ip

    def local(self):
        """The client is this machine itself (LESSON_LOCAL_OPEN only)."""
        return UI_LOCAL_OPEN and self.peer() in ("127.0.0.1", "::1", "::ffff:127.0.0.1")

    def open_get(self, path):
        # the status screen's page too: it holds nothing of this install and asks for the code itself before it gets
        # the broker's login (/api/status-login). Behind the code, its address from the Android app opened in a
        # browser that was never let in as a bare "HTTP ERROR 401"
        return path in ("/", "/status", "/api/status-stream") or path.startswith(self.OPEN_GETS)

    def slow_down(self):
        """Five wrong codes from one address in a minute, then that address waits. And from every address together:
        30 wrong codes in 10 minutes and no code is looked at for 10 minutes more. Per address alone, many addresses
        (or IPv6, where one device has as many as it wants) could try the million codes side by side
       . A screen that already holds a pass is not asked, so it is not shut out.
        At most 30 tries in 10 minutes from the whole network: half the codes would take about eight months."""
        ip, now = self.peer(), time.time()
        fails = [t for t in FAILS.get(ip, []) if now - t < 60]
        FAILS[ip] = fails
        ALL_FAILS[:] = [t for t in ALL_FAILS if now - t < 600]
        if len(ALL_FAILS) >= 30:
            return True
        return len(fails) >= 5

    def wrong_code(self):
        ip, now = self.peer(), time.time()
        FAILS[ip] = [t for t in FAILS.get(ip, []) if now - t < 60] + [now]
        ALL_FAILS.append(now)
        if len(FAILS) > 5000:                     # addresses that came and went: not kept for ever
            for k in [k for k, v in FAILS.items() if not v or now - v[-1] > 60]:
                FAILS.pop(k, None)

    def authed(self):
        """A pass in the cookie, or the code in a header for a script that has it."""
        if not code_on() or self.local():
            return True
        token = cookie_value(self.headers.get("Cookie", ""), COOKIE_NAME)
        if token and pass_ok(token):
            self.renew = True                     # every visit pushes the end date out again
            return True
        got = self.headers.get("X-Screen-Code", "")
        if got and self.slow_down():
            # refused while the address waits, and not counted: the code was not looked at. Counted, every request
            # of the device's own screen (it sends the right code each time, from 127.0.0.1) was one more wrong
            # try, so after 5 wrong codes from this machine the minute never ended and the screen stayed shut out
            # until the engine was restarted
            return False
        if got and same_secret(got, screen_code()):
            return True
        if got:
            self.wrong_code()
        return False

    def pass_cookie(self):
        token = issue_pass()
        return (f"{COOKIE_NAME}={token}; Max-Age={COOKIE_DAYS * 86400}; Path=/; "
                "HttpOnly; SameSite=Strict")

    def do_GET(self):
        path = self.path.split("?")[0]
        if self.refused():
            return
        if not self.open_get(path) and not self.authed():
            return self.answer(401)
        if path.startswith("/state"):
            # the page asks every 100 ms and says when it is in view; the bridge reads the flag's
            # age, so it is touched at most every 2 seconds and goes stale soon after the page does.
            # Not on the Armonico Pi: its own screen asks for /state all the time, on the rest screen
            # too, so the flag never went stale and /seqlearn and every shortcut were refused. There
            # only a running lesson counts, and the bridge already knows it from the lesson's own flag.
            if not IS_DEVICE and "seen" in self.path and time.time() - _page_seen[0] > 2:
                _page_seen[0] = time.time()
                try:
                    FLAG_PAGE.touch()
                except OSError:
                    pass
            if IS_DEVICE:
                ui(octave=device_octave())
            with UI_LOCK:
                state = dict(UI)
            if IS_DEVICE:
                state["ext"] = device_keyboard()
            heard = PREVIEW.playing()
            state["preview"] = heard[1] if heard and heard[0] == "song" else None
            # Extra fields are ignored by the browser lesson screen, but keep the
            # physical device's labels, colors and lesson stages in lockstep with it.
            state.update(device_display_state())
            body = json.dumps(state).encode()
            ctype = "application/json"
        elif path == "/api/overview":
            body = json.dumps({"songs": song_list(), "stats": stats(), "version": APP_VERSION,
                               "recordings": recordings(), "settings": load_settings(), "pace_speed": PACE_SPEED,
                               "history": recent_lessons(), "lesson_secs": lesson_secs(),
                               "profiles": profiles_public(), "device": device_info(),
                               "city": sky_city(),
                               "shortcuts": [{"name": n, "notes": v} for n, v in load_shortcuts().items()],
                               "learner": {"skills": load_learner()["skills"], "level": player_level()}}).encode()
            ctype = "application/json"
        elif re.fullmatch(r"/sounds/piano/(A0|C8|(C|Ds|Fs|A)[1-7])\.mp3", path):
            body, ctype = (SOUND_DIR / path.rsplit("/", 1)[1]).read_bytes(), "audio/mpeg"
            self.extra = {"Cache-Control": "max-age=2592000"}      # the recordings never change
        elif re.fullmatch(r"/fonts/heebo-(hebrew|latin|latin-ext)\.woff2", path):
            body, ctype = (FONT_DIR / path.rsplit("/", 1)[1]).read_bytes(), "font/woff2"
            self.extra = {"Cache-Control": "max-age=604800"}
        elif path.startswith("/art/"):
            f = art_file(path)
            if f is None:
                return self.answer(404)
            body, ctype = f.read_bytes(), ART_TYPES[f.suffix.lower()]
            self.extra = {"Cache-Control": "max-age=86400"}
        elif path in ("/api/art/balcony", "/api/art/relight", "/api/art/stars", "/api/art/cities"):
            data = art_json(path.rsplit("/", 1)[1])
            if data is None:
                return self.answer(404)
            body, ctype = json.dumps(data, separators=(",", ":")).encode(), "application/json"
            self.extra = {"Cache-Control": "max-age=86400"}
        elif path == "/api/home":
            body, ctype = json.dumps(home_states()).encode(), "application/json"
            self.extra = {"Cache-Control": "no-store"}
        elif path == "/api/keyboard":
            body, ctype = json.dumps(keyboard_info()).encode(), "application/json"
            self.extra = {"Cache-Control": "no-store"}
        elif re.fullmatch(r"/media/[A-Za-z0-9._-]+", path):
            f = MEDIA_DIR / path.rsplit("/", 1)[1]
            # a file only: "/media/." and "/media/.." fit the pattern too and are folders, and reading one was an
            # error in the journal instead of a 404
            if not f.is_file():
                return self.answer(404)
            body, ctype = f.read_bytes(), MEDIA_TYPES.get(f.suffix.lower(), "application/octet-stream")
            self.extra = {"Cache-Control": "max-age=604800"}      # named by content hash, so it never changes
        elif path == "/api/game":
            from urllib.parse import parse_qs, urlparse
            q = parse_qs(urlparse(self.path).query)
            skip, song = (q.get("skip") or [""])[0][:200], (q.get("song") or [""])[0][:200]
            body = json.dumps(game_song(skip=skip, song=song)).encode()
            ctype = "application/json"
        elif (got := addon_get(self, path)) is not None:
            # an add-on's own address (addons/, piano_addons.py): a status, or what to send
            if isinstance(got, int):
                return self.answer(got)
            body, ctype, self.extra = got
        elif path == "/api/code":
            body = json.dumps({"on": code_on(),
                               "code": screen_code() if "show=1" in self.path else None}).encode()
            ctype = "application/json"
        elif path == "/api/update":
            body, ctype = json.dumps(update_info("force" in self.path)).encode(), "application/json"
        elif path == "/api/backup":
            body, ctype = backup_zip(), "application/zip"
            self.extra = {"Content-Disposition": attachment(backup_name())}
        elif path == "/api/city":
            from urllib.parse import parse_qs, urlparse
            qs = parse_qs(urlparse(self.path).query)
            try:
                found = city_search((qs.get("q") or [""])[0], (qs.get("lang") or ["en"])[0])
            except Exception as e:                  # no network: the page searches the list it has
                log(f"City search did not answer: {e}")
                found = None
            body, ctype = json.dumps({"found": found}).encode(), "application/json"
        elif path == "/api/search":
            from urllib.parse import parse_qs, urlparse
            q = (parse_qs(urlparse(self.path).query).get("q") or [""])[0].strip()[:80]
            if not q:
                return self.answer(400)
            try:
                hits, missing, failed = search_midi(q)
            except Exception as e:
                log(f"Search failed: {e!r}")
                body = json.dumps({"error": tr("No archive answered")}).encode()
            else:
                token = secrets.token_hex(8)
                with FOUND_LOCK:
                    FOUND[token] = hits
                    for old in list(FOUND)[:-8]:      # the last few searches, not every search ever
                        FOUND.pop(old, None)
                body = json.dumps({"search": token,
                                   "results": [{"id": i, "name": n, "source": c["source"], "license": c["license"]}
                                               for i, (n, _, c) in enumerate(hits)],
                                   "missing": missing, "failed": failed}).encode()
            ctype = "application/json"
        elif path == "/api/status-login":
            # the broker address and login for the status screen, handed only to a screen that is signed in, so the
            # address stays /status with nothing in it. (security review): with the code off it went to
            # anyone on the network, and with Home Assistant's broker that was Home Assistant's own MQTT login. Now
            # the code is asked for this one answer even when the screen code is off (the page asks it once), and only
            # this machine itself gets it without
            if not code_on() and self.peer() not in ("127.0.0.1", "::1"):
                got = self.headers.get("X-Screen-Code", "")
                if not got or self.slow_down() or not same_secret(got, screen_code()):
                    if got:
                        self.wrong_code()
                    return self.answer(401)
            RELAY.start()
            body = json.dumps({"token": RELAY.token(), "prefix": TOPICS + "/",
                               # the sky theme's city, so the status screen's sky and rooftops follow its Sun
                               "city": sky_city() or {"name": "Tel Aviv", "lat": 32.0809, "lon": 34.7806}}).encode()
            ctype = "application/json"
            self.extra = {"Cache-Control": "no-store"}
        elif path == "/api/status-stream":
            return self.status_stream()
        elif path == "/status":
            # the status screen reads the piano through this engine (/api/status-stream), so the
            # page connects only here, and its fonts are inlined as data
            try:
                body = STATUS_PAGE.read_bytes().replace(b"/*__SONG_TITLES__*/", song_titles.js().encode("utf-8"))
            except OSError:
                return self.answer(404)
            ctype = "text/html; charset=utf-8"
            self.csp = ("frame-ancestors 'none'; default-src 'self'; img-src 'self' data:; "
                        "style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; "
                        "font-src 'self' data:; connect-src 'self'; object-src 'none'; "
                        "base-uri 'none'; form-action 'none'")
        elif re.fullmatch(r"/api/recording/[0-9a-f-]{1,40}", path):
            f = rec_dir() / (path.rsplit("/", 1)[1] + ".json")
            if not f.exists():
                return self.answer(404)
            body, ctype = f.read_bytes(), "application/json"
        elif re.fullmatch(r"/recordings/[0-9a-f-]{1,40}\.mid", path):
            f = rec_dir() / path.rsplit("/", 1)[1]
            if not f.exists() or f.stat().st_size < 40:
                # a recording made before the fix may hold only the 14 byte header: rebuilt from its events
                try:
                    events = json.loads(f.with_suffix(".json").read_text())["events"]
                    Recorder.to_midi(events).save(str(f))
                except Exception:
                    return self.answer(404)
            body, ctype = f.read_bytes(), "audio/midi"
            try:
                song = json.loads(f.with_suffix(".json").read_text()).get("song", "lesson")
            except (OSError, ValueError):
                song = "lesson"
            song = re.sub(r'[^\w \-().]', "_", str(song))[:80] or "lesson"   # nothing that can break the header
            self.extra = {"Content-Disposition": attachment(f"{song}-{f.stem}.mid")}
        else:
            body = render_page().encode()
            ctype = "text/html; charset=utf-8"
            # the page is about 350 KB and sent again on every visit (no-store); gzip makes it about a third
            if "gzip" in self.headers.get("Accept-Encoding", ""):
                import gzip
                body = gzip.compress(body, compresslevel=6)
                self.extra = {"Content-Encoding": "gzip", "Vary": "Accept-Encoding"}
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        for k, v in getattr(self, "extra", {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        if "Cache-Control" not in getattr(self, "extra", {}):
            self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")                 # no framing by another page
        self.send_header("Content-Security-Policy", getattr(self, "csp", None) or
                         "frame-ancestors 'none'; default-src 'self'; img-src 'self' data:; "
                         "style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; "
                         "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Permissions-Policy", "geolocation=(), camera=(), microphone=(), interest-cohort=()")
        self.renew_header()
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass                       # the screen gave up waiting: nothing to answer, and no traceback in the journal

    def do_POST(self):
        # a full disk (the memory card) made a save raise out of the handler: the screen got no
        # answer at all and the journal a traceback. Now it is told, and nothing was written
        # (write_atomic keeps the old file whole).
        try:
            self._post()
        except OSError as e:
            if e.errno != 28:              # ENOSPC
                raise
            log("A save failed: the disk is full")
            try:
                self.json({"ok": False, "error": "The disk is full, so nothing was saved", "why": "disk_full"}, 507)
            except OSError:
                pass

    def _post(self):
        """The screen's actions. Keys and replays are refused while a lesson runs.

        /key {"note": 60, "down": true}   a key on the screen, played on the keyboard
        /lesson {"song": "ode_to_joy"}    starts a lesson, as /lesson does in Telegram; 404 or 422 {"why", "error"}
                                          when the song is known not to be one (lesson_refusal), 409 while one runs,
                                          409 {"why": "alarm" or "keyboard", "error"} when it cannot start now (lesson_blocked)
        /lessonstop                       stops the lesson and saves it
        /lesson/answer                    Armonico Pi: a button in the ear step, {"a": "down", "up" or "ok"}
        /lesson/hold {"secs": 1.8}        Armonico Pi: an add-on speaks; the lesson's next sound waits (at most 5 s)
        /replay {"id": "..."}             plays a recorded lesson back; /replay/stop ends it
        /summary/close                    the end-of-lesson card was closed
        /game/band {"song", "ats", "zero", "id"}   the device's game: the song's band in the game's time; /game/band/stop ends it
        /game/band/prepare {"song", "count"}      the band's plan built ahead, while the song waits for its first key
        """
        path = self.path.split("?")[0]
        if self.refused():
            return
        if self.cross_site():
            return self.answer(403)
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return self.answer(400)
        if length < 0:
            return self.answer(400)                # a negative length would read until the client stops
        if path in ("/songs/upload", "/media-upload", "/backup/inspect"):
            if length > (RESTORE_MAX if path == "/backup/inspect" else UPLOAD_MAX):
                return self.answer(413)
            if not self.authed():
                # before the body is read: all 3 need the code anyway, and without it 6 bodies of 64 MB sent at once
                # were each read whole into memory before the 401 (the engine went from 63 MB to 401 MB)
                self.close_connection = True       # the body is left unread, so nothing more is read from this connection
                return self.answer(401)
            raw = self.rfile.read(length)
            data = {}
        else:
            # edited wording can be a full block of HTML, past the tiny body every other action sends
            # and the game's band carries the time of every note of the song it plays (up to GAME_MAX of them): at 500
            # bytes a song of 48 notes was already refused (413), and the game played on with no band
            cap = 420000 if path == "/text-edit" else 24000 if path == "/game/band" else addon_cap(path, 500)
            if length > cap:
                return self.answer(413)
            try:
                data = json.loads(self.rfile.read(min(length, cap)) or b"{}",
                                  parse_constant=_no_constant, parse_float=_finite_float)
            except (ValueError, RecursionError):
                return self.answer(400)
            if not isinstance(data, dict):
                return self.answer(400)            # every action sends an object
        if path == "/api/status-send":
            # the status screen's few commands, with the token from /api/status-login (its own door, like the stream)
            if not RELAY.token_ok(self.headers.get("X-Status-Token", "")):
                return self.answer(401)
            ok = RELAY.send(str(data.get("topic", "")), str(data.get("payload", "")))
            return self.json({"ok": ok}, 200 if ok else 409)
        if path == "/summary/close":               # closing a card needs no code
            ui(summary=None)
            return self.answer(204)
        if path == "/code":
            # The one door. A right code is answered with a pass the screen keeps, so the
            # code is typed once on a device and not again. Wrong guesses are slowed down:
            # after 5 in a minute that address waits a minute.
            if not code_on():
                return self.json({"ok": True})
            if self.slow_down():
                return self.answer(429)
            got = str(data.get("code", "")) or self.headers.get("X-Screen-Code", "")
            if not same_secret(got, screen_code()):
                self.wrong_code()
                return self.answer(401)
            FAILS.pop(self.peer(), None)
            self.grant = True
            return self.json({"ok": True})
        if not self.authed():
            return self.answer(401)
        # The code and its switches are answered before this: a screen must be able to let
        # itself in while the keyboard is still starting, or after the engine restarted.
        if path.startswith("/code/"):
            pass
        elif LIVE_OUT is None or ENGINE is None:
            return self.answer(503)
        busy = lesson_busy()                       # running, or queued or starting
        if addon_post(self, path, data):
            return                                 # an add-on's own action, answered by it
        if path == "/code/off":
            set_code_on(False)
            return self.json({"ok": True, "on": False})
        elif path == "/code/on":
            set_code_on(True)
            self.grant = True                      # the screen that turned it on stays in
            return self.json({"ok": True, "on": True, "code": screen_code()})
        elif path == "/code/new":
            code = screen_code(fresh=True)
            return self.json({"ok": True, "code": code})
        elif path == "/code/signout":
            # every pass ever handed out is signed with the old key, so all of them end here
            screen_secret(fresh=True)
            self.grant = True                      # except this one, which is signed again now
            return self.json({"ok": True})
        elif path == "/backup/inspect":
            try:
                return self.json(restore_inspect(raw))
            except (ValueError, OSError) as e:
                return self.json({"error": tr(str(e))}, 400)
        elif path == "/backup/restore":
            if busy or REPLAY.thread is not None and REPLAY.thread.is_alive():
                return self.answer(409)
            ip, now = self.peer(), time.time()
            fails = [t for t in PIN_FAILS.get(ip, []) if now - t < 60]
            if len(fails) >= 5:
                return self.answer(429)
            source = str(data.get("source", ""))
            try:
                with PROFILE_LOCK:
                    prof = load_profiles()
                    target = next((p for p in prof["list"] if p["id"] == source), None)
                    # a locked profile needs its PIN to be written over, like switching to it does
                    if target is not None and prof["active"] != source and not pin_ok(target, data.get("pin")):
                        PIN_FAILS[ip] = fails + [now]
                        return self.json({"error": "Wrong PIN", "why": "wrong_pin"}, 403)
                    PIN_FAILS.pop(ip, None)
                    wrote = restore_into(source, bool(data.get("songs", True)))
            except (ValueError, OSError, KeyError) as e:
                return self.json({"error": tr(str(e))}, 400)
            try:
                ENGINE.publish_profile()
                ENGINE.publish_practice()
            except Exception:
                pass
            return self.json({"ok": True, **wrote, "profiles": profiles_public()})
        elif path == "/key":
            try:
                note, down = int(data["note"]), bool(data["down"])
            except (ValueError, KeyError, TypeError):
                return self.answer(400)
            # the device's keys reach octaves 1 to 7 (C1 is 24, the high C of octave 7 is 108), past the engine's own range
            if not (DEVICE_LOW <= note <= DEVICE_HIGH if IS_DEVICE else FIRST_WHITE <= note <= HIGH):
                return self.answer(400)
            if down and (keyboard_busy() or REPLAY.thread is not None and REPLAY.thread.is_alive()):
                return self.answer(409)
            if not LIVE_OUT.key(note, down) and down:
                return self.answer(503)            # nothing to play on: the screen says so, not silence
        elif path == "/pedal":
            if data.get("down") and keyboard_busy():
                return self.answer(409)
            LIVE_OUT.set_pedal(bool(data.get("down")))
        elif path == "/volume":
            try:
                vol = max(0, min(100, int(data["value"])))
            except (ValueError, KeyError, TypeError):
                return self.answer(400)
            msg = master_volume(vol)
            if busy and (ENGINE.raw is not None or ENGINE.amidi):
                ENGINE.send_raw(msg)               # the lesson holds the output: send through it
            else:
                LIVE_OUT.raw(msg)
            try:
                VOLUME_FILE.write_text(f"{vol}\n")
            except OSError:
                pass
            ui(volume=vol)
        elif path == "/lesson":
            song = str(data.get("song", "")).strip()
            if not song:
                return self.answer(400)
            if busy:
                return self.answer(409)            # one is already queued, starting or running
            # a song known not to be a lesson is refused here, before it is queued. It was answered 204,
            # the engine then told only Telegram, and the device's screen and the load test waited for nothing
            refused = lesson_refusal(song)
            if refused:
                code, why, text = refused
                return self.json({"ok": False, "why": why, "error": text}, code)
            blocked = lesson_blocked()
            if blocked:
                return self.json({"ok": False, "why": blocked[0], "error": blocked[1]}, 409)
            if not claim_lesson():
                return self.answer(409)            # one is already queued, starting or running
            REPLAY.stop()
            try:
                ready = max(0.0, min(5.0, float(data.get("ready", 0) or 0)))
            except (TypeError, ValueError, OverflowError):
                ready = 0.0
            LESSON_READY_AT[0] = time.time() + ready if ready else 0.0
            ENGINE.cmds.put(("lesson", "", song + (" reset" if data.get("reset") else "")))
        elif path == "/progress/reset":
            # the song starts over: its parts, schedule, scores and lessons in the history go; recordings stay
            song = str(data.get("song", "")).strip()
            if busy:
                return self.answer(409)
            progress = load_progress()
            keys = [k for k in dict.fromkeys((progress_key(song), song)) if k in progress]
            if not keys:
                return self.answer(404)
            for k in keys:
                del progress[k]
            try:
                save_progress(progress)
                for k in keys:
                    forget_history(k)
                    forget_learner(k)
            except OSError:
                return self.answer(500)
        elif path == "/lessonstop":
            ENGINE.stop_lesson()
        elif path == "/lesson/answer":         # Armonico Pi: a button in the ear step (Engine.hear)
            a = str(data.get("a", ""))
            if a not in ("down", "up", "ok", "menu"):
                return self.answer(400)
            if not UI.get("hear"):
                return self.answer(409)
            HEAR_ANSWERS.put(a)
        elif path == "/lesson/hold":           # Armonico Pi: an add-on speaks; the next sound waits for it
            try:
                secs = float(data.get("secs", 0))
            except (TypeError, ValueError, OverflowError):
                return self.answer(400)
            hold_for(secs)
        elif path == "/replay":
            try:
                at = float(data.get("at", 0))
            except (TypeError, ValueError, OverflowError):
                at = 0.0
            if keyboard_busy():
                return self.answer(409)
            if not REPLAY.start(str(data.get("id", "")), at):
                return self.answer(404)
        elif path == "/replay/stop":
            REPLAY.stop()
            ui(replay=None)
        elif path == "/game/band":             # the device's game started a song: its band, in the game's time
            if keyboard_busy() or REPLAY.thread is not None and REPLAY.thread.is_alive():
                return self.answer(409)
            return self.json({"ok": GAME_BAND.start(str(data.get("song", ""))[:200], data.get("ats"), data.get("zero"),
                                                    str(data.get("id", ""))[:40])})
        elif path == "/game/band/prepare":     # the song came up: its band built ahead, started by /game/band
            return self.json({"ok": GAME_BAND.prepare(str(data.get("song", ""))[:200], data.get("count"))})
        elif path == "/game/band/stop":
            GAME_BAND.stop(str(data.get("id", ""))[:40])
        elif path == "/device/octave":
            try:
                step = max(-7, min(7, int(data["delta"])))
            except (ValueError, KeyError, TypeError):
                return self.answer(400)
            if not IS_DEVICE or not step:
                return self.answer(400)
            ENGINE.pub(TOPICS + "/device/octave/set", f"{step:+d}")
            _OCT[0] = 0
        elif path == "/device/stop":
            stop = str(data.get("stop", ""))
            if not IS_DEVICE or stop not in DEVICE_STOPS:
                return self.answer(400)
            try:
                # under the device's lock: its keys and its screen write this file too
                with open(DEVICE_SETTINGS.with_suffix(".lock"), "a") as lock:
                    fcntl.flock(lock, fcntl.LOCK_EX)
                    info = device_settings()
                    info["stop_button"] = stop
                    tmp = DEVICE_SETTINGS.with_suffix(".engine.tmp")
                    tmp.write_text(json.dumps(info, indent=1))
                    tmp.replace(DEVICE_SETTINGS)
            except OSError:
                return self.answer(500)
        elif path == "/device/alarm":
            # the Armonico Pi's alarm clock from the lesson page in a browser on the device itself. Written
            # into its settings.json under the same lock as the stop button; the screen reads it again within 3 seconds
            if not IS_DEVICE:
                return self.answer(400)
            ch = {}
            if isinstance(data.get("on"), bool):
                ch["on"] = data["on"]
            if "time" in data:
                m = re.fullmatch(r"(\d{1,2}):(\d{2})", str(data["time"]))
                if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
                    return self.answer(400)
                ch["time"] = f"{int(m.group(1)):02d}:{m.group(2)}"
            if "days" in data:
                if data["days"] not in DEVICE_ALARM_DAYS:
                    return self.answer(400)
                ch["days"] = data["days"]
            if "song" in data:
                ok = {x.get("name") for x in song_list() if x.get("name") and x.get("total") and not x.get("problem")}
                if not isinstance(data["song"], str) or data["song"] not in ok:      # a list or an object: 400, not a TypeError
                    return self.answer(400)
                ch["song"] = data["song"]
            if not ch:
                return self.answer(400)
            try:
                with open(DEVICE_SETTINGS.with_suffix(".lock"), "a") as lock:
                    fcntl.flock(lock, fcntl.LOCK_EX)
                    info = device_settings()
                    alarm = device_alarm(info)
                    alarm.update(ch)
                    info["alarm"] = alarm
                    tmp = DEVICE_SETTINGS.with_suffix(".engine.tmp")
                    tmp.write_text(json.dumps(info, indent=1))
                    tmp.replace(DEVICE_SETTINGS)
            except OSError:
                return self.answer(500)
        elif path == "/settings":
            cur = load_settings()
            if isinstance(data.get("pace"), str) and data["pace"] in PACES:   # a list here is not hashable
                cur["pace"] = data["pace"]
                if "speed" not in data:        # a new pace also moves the fixed speed to its own start
                    cur["speed"] = PACE_SPEED[data["pace"]]
            if isinstance(data.get("auto_tempo"), bool):
                cur["auto_tempo"] = data["auto_tempo"]
            if isinstance(data.get("speed"), (int, float)):
                cur["speed"] = max(SPEED_MIN, min(SPEED_MAX, int(data["speed"])))
            if data.get("lang") in LANGS:
                cur["lang"] = data["lang"]
            if data.get("labels") in LABELS:
                cur["labels"] = data["labels"]
            if data.get("colors") in COLORS:
                cur["colors"] = data["colors"]
            for k, allowed in LOOKS.items():
                if data.get(k) in allowed:
                    cur[k] = data[k]
            if valid_city(data.get("city")):
                cur["city"] = valid_city(data["city"])
            if isinstance(data.get("scale"), (int, float)) and not isinstance(data.get("scale"), bool) and 0.6 <= data["scale"] <= 2:
                cur["scale"] = round(float(data["scale"]), 1)
            lesson_prefs(data, cur, fresh=True)
            try:
                save_settings(cur)
            except OSError:
                return self.answer(500)
            if ENGINE is not None and "lang" in data:
                ENGINE.pub(TOPICS + "/lang", cur["lang"], retain=True)   # Home Assistant answers in it too
        elif path.startswith("/profiles/"):
            return self.profiles_action(path, data)
        elif path == "/recordings/delete":
            rid = str(data.get("id", ""))
            if not re.fullmatch(r"[0-9a-f-]{1,40}", rid):
                return self.answer(400)
            if REPLAY.thread is not None and REPLAY.thread.is_alive():
                REPLAY.stop()
            for ext in (".json", ".mid"):
                (rec_dir() / f"{rid}{ext}").unlink(missing_ok=True)
        elif path == "/songs/upload":
            from urllib.parse import unquote
            try:
                saved = save_upload(unquote(self.headers.get("X-Filename", "song.mid")), raw)
            except ValueError as e:
                return self.json({"ok": False, "why": str(e)}, 400)
            except OSError as e:
                return self.json({"ok": False, "why": tr("The file was not saved: {e}", e=e)}, 500)
            check = song_check(saved)
            if not check.get("ok") and not check.get("wide"):
                drop_song_file(saved)           # no melody to learn: not kept, as a download
            return self.json(check)
        elif path == "/media-upload":
            from urllib.parse import unquote
            try:
                url = save_media(unquote(self.headers.get("X-Filename", "image")), raw)
            except ValueError as e:
                return self.json({"ok": False, "why": str(e)}, 400)
            except OSError as e:
                return self.json({"ok": False, "why": tr("The file was not saved: {e}", e=e)}, 500)
            return self.json({"ok": True, "url": url})
        elif path == "/update":
            info = update_info()
            if busy:
                return self.answer(409)            # not in the middle of a lesson
            if not info["available"]:
                return self.json({"ok": False, "why": tr(info["error"] or "This is already the newest version")}, 409)
            UPDATE_REQUEST.write_text(info["latest"] + "\n")
            return self.json({"ok": True, "version": info["latest"]}, 202)
        elif path == "/songs/preview":
            # a song found online heard first: fetched into memory, never saved (Preview)
            try:
                with FOUND_LOCK:
                    hits = FOUND[str(data.get("search", ""))]
                rid = int(data.get("id", -1))
                name, url, credit = hits[rid]
            except (KeyError, ValueError, IndexError, TypeError):
                return self.answer(404)
            if not url.startswith(DOWNLOAD_PREFIXES):
                return self.answer(400)
            if keyboard_busy():
                return self.answer(409)
            try:
                blob = _get(url)
                if url.lower().endswith(".zip"):
                    blob = zip_movements(blob)[0]
                if not blob.startswith(b"MThd"):
                    raise ValueError("the file is not a MIDI file")
                PREVIEW.start(blob, (str(data.get("search", "")), rid))
                notes = song_notes(blob, Preview.PREVIEW_SECONDS) if data.get("notes") else None   # the screen too
            except Exception as e:
                return self.json({"ok": False, "why": tr("The download failed: {e}", e=e)}, 502)
            answer = {"ok": True, "seconds": Preview.PREVIEW_SECONDS}
            if notes is not None:
                answer["notes"] = notes
            return self.json(answer)
        elif path == "/songs/preview/stop":
            PREVIEW.stop()
        elif path == "/songs/listen":
            # a song of this piano heard before its lesson: its own MIDI file, whole, through the piano's sound
            name = str(data.get("name", ""))[:200]
            f = find_midi(name) if name else None
            if f is None or not Path(f).exists():
                return self.answer(404)
            if keyboard_busy():
                return self.answer(409)
            try:
                blob = Path(f).read_bytes()
                PREVIEW.start(blob, ("song", name), seconds=SONG_LISTEN_MAX)
                # the screen plays it too when its own sound is on: a computer has no keyboard's speaker
                notes = song_notes(blob) if data.get("notes") else None
            except Exception as e:
                return self.json({"ok": False, "why": str(e)}, 502)
            return self.json({"ok": True, "notes": notes} if notes is not None else {"ok": True})
        elif path == "/keyboard/measure":
            if IS_DEVICE or MIDI_MQTT or lesson_busy():
                return self.answer(409)
            if not measure_start(str(data.get("name", ""))[:80]):
                return self.answer(404)
        elif path == "/keyboard/measure/stop":
            with MEASURE_LOCK:
                if MEASURE["state"] in ("low", "high"):
                    MEASURE["state"] = "cancel"
        elif path == "/keyboard/save":
            if IS_DEVICE or IN_APP or MIDI_MQTT:
                return self.answer(409)
            if not keyboard_request(data.get("name"), data.get("low"), data.get("high")):
                return self.answer(400)
        elif path == "/songs/fetch":
            PREVIEW.stop()
            try:
                with FOUND_LOCK:
                    hits = FOUND[str(data.get("search", ""))]
                name, url, credit = hits[int(data.get("id", -1))]
            except (KeyError, ValueError, IndexError, TypeError):
                return self.answer(404)
            if not url.startswith(DOWNLOAD_PREFIXES):
                return self.answer(400)          # only the archives that are searched
            try:
                saved = download_midi(url, name, credit)
            except Exception as e:
                return self.json({"ok": False, "why": tr("The download failed: {e}", e=e)}, 502)
            checks = [song_check(p) for p in saved]
            for p, c in zip(saved, checks):
                if not c.get("ok") and not c.get("wide"):
                    drop_song_file(p)           # no melody to learn: not kept among the songs
            good = [c for c in checks if c.get("ok")]
            kept = [c for c in checks if c.get("ok") or c.get("wide")]
            return self.json(dict(good[0], count=len(kept)) if good else dict(kept[0], count=len(kept)) if kept else checks[0])
        elif path == "/text-edit":
            if not EDIT_FLAG.exists():         # the screen is not offering this now
                return self.json({"ok": False, "why": ""}, 403)
            err = save_override(data.get("lang", ""), data.get("key", ""), data.get("value", ""))
            return self.json({"ok": not err, "why": err}, 400 if err else 200)
        elif path == "/songs/delete":
            # any song; a shipped classical piece is noted, so an update does not put it back
            name = str(data.get("name", "")).strip()
            if busy:
                return self.answer(409)
            if not name:
                return self.answer(400)
            f = find_midi(name)
            if f:
                stem = f.stem
                if stem in SYSTEM_SONGS:
                    # a song that came with Armonico: the installer does not put it back on an update
                    try:
                        # built-in songs deleted by hand, one file name a line: install.sh skips them
                        with open(DATA_DIR / "songs_removed.txt", "a", encoding="utf-8") as fh:
                            fh.write(f.name + "\n")
                    except OSError:
                        return self.answer(500)
                try:
                    f.unlink(missing_ok=True)
                    f.with_suffix(".credit.json").unlink(missing_ok=True)
                except OSError:
                    return self.answer(500)
                # a song can also carry a shortcut of the same name (shortcut + rhythm): clear it too
                delete_shortcut(stem)
            else:
                # no file: a shortcut kept only in shortcuts.conf (the bridge reloads on change)
                try:
                    if not delete_shortcut(name):
                        return self.answer(404)
                except OSError:
                    return self.answer(500)
                stem = name
            _SONG_CACHE.clear()
            # remove the deleted song's own progress, scoped to it exactly, then clear any
            # ghost history and recordings. Progress of other songs is never touched.
            try:
                progress = load_progress()
                for k in [k for k in progress if _song_norm(k) == _song_norm(stem)]:
                    del progress[k]
                save_progress(progress)
            except (OSError, ValueError):
                pass
            forget_learner(stem)                   # a song uploaded again later starts with no old steps
            prune_orphans()
        else:
            return self.answer(404)
        self.answer(204)

    def profiles_action(self, path, data):
        """/profiles/switch {id, pin}, /profiles/add {name, pin}, /profiles/edit {name, pin, new_pin},
        /profiles/delete {id, pin}. Nothing changes while a lesson or a replay runs."""
        if lesson_busy() or REPLAY.thread is not None and REPLAY.thread.is_alive():
            return self.answer(409)
        ip, now = self.peer(), time.time()
        fails = [t for t in PIN_FAILS.get(ip, []) if now - t < 60]
        if len(fails) >= 5:
            return self.answer(429)

        def wrong_pin():
            PIN_FAILS[ip] = fails + [now]
            return self.json({"ok": False, "why": "wrong_pin"}, 403)

        with PROFILE_LOCK:
            prof = load_profiles()
            by_id = {p["id"]: p for p in prof["list"]}
            target = by_id.get(str(data.get("id", "")))
            if path == "/profiles/switch":
                if target is None:
                    return self.answer(404)
                if not pin_ok(target, data.get("pin")):
                    return wrong_pin()
                PIN_FAILS.pop(ip, None)
                switch_profile(prof, target)
            elif path == "/profiles/add":
                import secrets
                name, pin = valid_name(data.get("name")), data.get("pin") or ""
                if name is None or (pin and not valid_pin(pin)):
                    return self.answer(400)
                if len(prof["list"]) >= PROFILES_MAX:
                    return self.json({"ok": False, "why": "full"}, 409)
                if any((p.get("name") or "").lower() == name.lower() for p in prof["list"]):
                    return self.json({"ok": False, "why": "taken"}, 409)
                new = {"id": "p" + secrets.token_hex(4), "name": name, "pin": pin_hash(pin) if pin else None,
                       "created": int(now), "lang": load_settings()["lang"]}
                prof["list"].append(new)
                save_profiles(prof)
                profile_dir(new["id"]).mkdir(parents=True, exist_ok=True)
                cur = load_settings()                  # starts in the piano's language, at the usual pace
                (profile_dir(new["id"]) / "settings.json").write_text(
                    json.dumps(dict(DEFAULT_SETTINGS, lang=cur["lang"], palette="vesta", voice="grand", scale=1.0,
                                    colors="notes", labels="num")))
            elif path == "/profiles/edit":             # only the active profile, with its PIN
                me = by_id[prof["active"]]
                if not pin_ok(me, data.get("pin")):
                    return wrong_pin()
                PIN_FAILS.pop(ip, None)
                if "name" in data:
                    name = valid_name(data.get("name"))
                    if name is None and me["id"] != "main":
                        return self.answer(400)
                    if name and any(p is not me and (p.get("name") or "").lower() == name.lower() for p in prof["list"]):
                        return self.json({"ok": False, "why": "taken"}, 409)
                    me["name"] = name or ""
                if "new_pin" in data:
                    new_pin = data.get("new_pin") or ""
                    if new_pin and not valid_pin(new_pin):
                        return self.answer(400)
                    me["pin"] = pin_hash(new_pin) if new_pin else None
                save_profiles(prof)
            elif path == "/profiles/delete":           # never the main one, never the one at the piano
                if target is None or target["id"] in ("main", prof["active"]):
                    return self.answer(400)
                if not pin_ok(target, data.get("pin")):
                    return wrong_pin()
                PIN_FAILS.pop(ip, None)
                try:
                    kept = archive_profile(target)      # a copy first: no copy, nothing deleted
                except (OSError, ValueError, zipfile.BadZipFile) as e:
                    log(f"Profile not deleted, its backup failed: {e}")
                    return self.json({"ok": False, "why": "backup"}, 500)
                prof["list"] = [p for p in prof["list"] if p is not target]
                save_profiles(prof)
                shutil.rmtree(profile_dir(target["id"]), ignore_errors=True)
                log(f"Profile deleted: {target.get('name')}, its backup in {kept}")
            else:
                return self.answer(404)
        if ENGINE is not None:
            ENGINE.publish_profile()
        return self.json({"ok": True, "profiles": profiles_public()})

    def status_stream(self):
        """Server-sent events for the status screen: what the piano's branch holds now, then every message, and
        whether the engine reaches the broker. The token comes from /api/status-login, behind the screen code."""
        from urllib.parse import parse_qs
        t = (parse_qs(self.path.partition("?")[2]).get("t") or [""])[0]
        if not RELAY.token_ok(t):
            return self.answer(401)
        RELAY.start()
        q = RELAY.listen()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        ev = lambda name, data: ("event: %s\ndata: %s\n\n" % (name, json.dumps(data))).encode()
        try:
            self.wfile.write(ev("broker", "1" if RELAY.up else "0"))
            for k, v in list(RELAY.last.items()):
                self.wfile.write(ev("m", [k, v]))
            self.wfile.flush()
            while RELAY.token_ok(t):
                try:
                    item = q.get(timeout=15)
                except queue.Empty:
                    self.wfile.write(b": keep\n\n")      # a quiet line, so a proxy or the browser does not close it
                else:
                    self.wfile.write(ev("broker", item[1]) if item[0] == "broker" else ev("m", [item[1], item[2]]))
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            RELAY.subs.discard(q)
            self.close_connection = True

    def renew_header(self):
        if getattr(self, "renew", False) or getattr(self, "grant", False):
            self.send_header("Set-Cookie", self.pass_cookie())

    def answer(self, code):
        self.send_response(code)
        self.send_header("Content-Length", "0")
        self.renew_header()
        self.end_headers()

    def json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.renew_header()
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass                       # the screen gave up waiting: nothing to answer, and no traceback in the journal

    def log_message(self, *a):
        pass


def local_ip():
    """The address other machines reach this one on, for the log line."""
    import socket
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        return sock.getsockname()[0]
    except OSError:
        return "0.0.0.0"
    finally:
        sock.close()


def start_ui():
    try:
        srv = ThreadingHTTPServer((UI_BIND, UI_PORT), UIHandler)
    except OSError as e:
        log(f"The lesson screen did not start: {e}")
        return
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    log(f"Lesson screen: http://{local_ip()}:{UI_PORT}")
    try:
        gone = prune_orphans()         # clear any rows left by songs deleted before this version
        if gone:
            log(f"Cleared {gone} lesson rows from songs no longer present")
    except Exception as e:
        log(f"Cleanup of old lesson rows skipped: {e}")


def fit_by_parts(pitches, rhythm):
    """A melody wider than the keyboard: each part keeps its own notes as they are, and only
    the part as a whole moves by an octave to fit, the way a pianist plays a passage an octave
    higher on a small keyboard. Squeezing single notes into the range changes the tune, so it is
    left for the rare part that is wider than the keyboard by itself.
    Returns the shift the band follows and the notes."""
    median = sorted(pitches)[len(pitches) // 2]
    shift = min(range(-11, 13), key=lambda s: (sum(is_black(p + s) for p in pitches), abs(median + s - 60)))
    notes = [p + shift for p in pitches]
    for part in phrases(notes, rhythm):
        seg = [notes[i] for i in part]
        fits = [k for k in range(-4, 5) if min(seg) + 12 * k >= LOW and max(seg) + 12 * k <= HIGH]
        k = min(fits, key=abs) if fits else round((LOW + HIGH) / 2 - (min(seg) + max(seg)) / 2) // 12
        for i in part:
            n = notes[i] + 12 * k
            while n < LOW:
                n += 12
            while n > HIGH:
                n -= 12
            notes[i] = n
    log(f"The melody is wider than the keyboard ({HIGH - LOW + 1} keys): its parts were moved by octaves to fit")
    return shift, notes


DEVICE_FIT_OCTAVE = 4      # Armonico Pi: a lesson's keys are C4 to C5 (key 1 to the high C), and never move
# Armonico Pi: a tune whose steps change in more than this share to fit the 13 keys is too wide for
# them. It is not added, and one already there is not a lesson or in the game, unless a USB keyboard is connected
# and its range was measured (Settings › Playing › Keyboard and touch); then it is played on that range, unchanged.
# 12%: Bella Ciao (11%) and the Minuet are in, Für Elise (13%) needs the keyboard
WIDE_STEPS = 0.12
WIDE_WHY = "Too wide for the 13 keys. It can be learned on a USB keyboard whose range was measured"
SONG_INFO_LEN = 6


def steps_changed(before, after):
    """The share of the tune's steps (note to note) that are not the same after it was placed on the keys.
    A tune of white keys placed on white keys (fit_relative) is counted in white keys: B to C and D to E are both
    the next white key, as the hand plays them."""
    n = len(before) - 1
    if n <= 0:
        return 0.0
    if all_white(before) and all_white(after):
        before, after = [white_index(x) for x in before], [white_index(x) for x in after]
    return sum(1 for i in range(n) if after[i + 1] - after[i] != before[i + 1] - before[i]) / n


# ---------------------------------------------------------------- a tune of white keys, as on a full keyboard
# As close as possible to a regular piano: on the big keyboard the tune is a row of white keys from
# where its 1 is (Hatikva from A: 1 2 3 4 5 5 6 5 6 8), and the 13 keys start at C. Until now the tune was moved by
# semitones to the C keys, which keeps its sound but breaks its row of white keys (A B on the right, then C D on
# the left: "6 7 then 1 2", and key 8 never came), or keeps the row with black keys the tune never had. Now a tune
# with no black key is placed white key for white key, its 1 on key 1, so the hand plays the same row as on the
# big keyboard; and each key sounds the note of the big keyboard it stands for (relative_keymap), so the tune is
# heard at its own height and in its own key, not moved into C.
WHITE_PCS = (0, 2, 4, 5, 7, 9, 11)
DEVICE_WHITES = (60, 62, 64, 65, 67, 69, 71, 72)       # keys 1 to 8 in a lesson (DEVICE_FIT_OCTAVE)


def all_white(notes):
    return bool(notes) and all(n % 12 in WHITE_PCS for n in notes)


def white_index(n):
    o, s = divmod(n, 12)
    return o * 7 + WHITE_PCS.index(s)


def white_note(i):
    o, k = divmod(i, 7)
    return o * 12 + WHITE_PCS[k]


def relative_base(notes):
    """The white key of the full keyboard that goes on key 1. As one learns a tune on a full keyboard, its 1 is the
    tune's home note, the one it ends on (Hatikva and Bella Ciao: A; Ode to Joy, Twinkle: G), when that costs at
    most a few steps more than the best height; else the height where the fewest of the tune's steps change (a
    note past the 8 white keys is played on the key of its name an octave away). Ties: the most notes as they
    are, then nearest the tune's middle."""
    idx = [white_index(n) for n in notes]
    mid = sorted(idx)[len(idx) // 2]
    home = idx[-1] % 7

    def score(b):
        placed = [relative_fold(i, b) for i in idx]
        changed = sum(1 for j in range(len(idx) - 1) if placed[j + 1] - placed[j] != idx[j + 1] - idx[j])
        inside = sum(1 for i in idx if b <= i <= b + 7)
        return (changed, -inside, abs(b + 3.5 - mid), b)

    every = sorted(score(b) for b in range(min(idx) - 7, max(idx) + 1))
    homes = [sc for sc in every if sc[3] % 7 == home]
    if homes and homes[0][0] <= every[0][0] + max(2, len(idx) // 30):
        return homes[0][3]
    return every[0][3]


def relative_fold(i, b):
    while i < b:
        i += 7
    while i > b + 7:
        i -= 7
    return i


# A white-key tune placed white key for white key from key 1, each key heard as the song's note it stands for
#. Off since key 1 is C, and Hatikvah's A on it was confusing. A white-key tune sits as on
# the 61 keys instead: every note on the key of its own name and height, and
# only a note past the 13 keys moved an octave, alone (fit_device). Hatikvah from A, key 6, as the 61's key 13.
RELATIVE_WHITE = False


def fit_relative(notes):
    """(the white key on key 1, the notes on the 13 keys), or None for a tune with a black key, and for every tune
    while RELATIVE_WHITE is off."""
    if not RELATIVE_WHITE or not all_white(notes):
        return None
    b = relative_base(notes)
    return b, [DEVICE_WHITES[relative_fold(white_index(n), b) - b] for n in notes]


LESSON_FOLD = None          # Armonico Pi, a white-key tune's lesson: (its notes on the keys, each one's octave from its key)
MAP_CH = 11                 # the lesson's melody on the device while the keys' map holds: the device maps this channel only
OCT_CC = 20                 # sent on MAP_CH before a note heard an octave (or more) from its key: 64 + octaves


def fold_octs(seq, start=None):
    """For a part of the lesson's tune as it lies on the keys: how many octaves each note is heard from its key's
    sound (Bella Ciao's low E before "bella": on key 5, heard below the A of key 1, as on the big keyboard). None
    when every note is heard on its key, or with no map.
    start: where the part begins in the tune. The same keys can come twice an octave apart (Eine kleine
    Nachtmusik, part 94 against an earlier one), so the place decides when it is known; the first place with
    the same keys only when it is not (a part was heard an octave off)."""
    if not LESSON_FOLD or not seq:
        return None
    placed, octs = LESSON_FOLD
    seq, n = list(seq), len(seq)
    if isinstance(start, int) and not isinstance(start, bool) and 0 <= start and placed[start:start + n] == seq:
        part = octs[start:start + n]
        return part if any(part) else None
    for i in range(len(placed) - n + 1):
        if placed[i:i + n] == seq:
            part = octs[i:i + n]
            return part if any(part) else None
    return None


def relative_keymap(notes):
    """What each of the 13 keys sounds in a lesson of a white-key tune (C4 to C5 in order), or None: key 1 the
    tune's 1 at its own height, and so on along the white keys; a black key the note a semitone above the white
    key on its left."""
    fit = fit_relative(notes)
    if fit is None:
        return None
    b = fit[0]
    whites = {DEVICE_WHITES[k]: white_note(b + k) for k in range(8)}
    return [whites[m] if m in whites else whites[m - 1] + 1 for m in range(60, 73)]


def kb_range():
    """The measured range of the USB keyboard that plays now, as the device's screen keeps it (Settings ›
    Playing › Keyboard and touch): (lowest, highest), or None with no keyboard, or one never measured."""
    r = device_settings().get("kb_range")
    if isinstance(r, list) and len(r) == 2 and all(isinstance(x, int) and not isinstance(x, bool) and 0 <= x <= 127
                                                   for x in r) and r[1] - r[0] >= 12:
        return r[0], r[1]
    return None


def range_shift(notes, lo, hi):
    """The move that puts the whole tune on the keys lo to hi: by octaves first (its key kept), else by
    semitones; None when it is wider than they are."""
    a, b = min(notes), max(notes)
    if b - a > hi - lo:
        return None
    for step in (12, 1):
        for sh in sorted(range(-120, 121, step), key=abs):
            if lo <= a + sh and b + sh <= hi:
                return sh
    return None


def too_wide(change, span):
    """Too wide for the 13 keys, with no measured keyboard that takes it whole."""
    if change <= WIDE_STEPS:
        return False
    r = kb_range()
    return not (r and span <= r[1] - r[0])


def lesson_change(notes, rhythm, placed):
    """The share of the tune's steps changed on the 13 keys, as WIDE_STEPS reads it. A white-key tune placed white
    key for white key (fit_relative) has its folded notes heard at their own height through the keys' map, so it is
    too wide only when it would be moved by semitones as well: Frère Jacques spans 9 white keys, every
    white placement folds 4 of its 31 steps, and the device refused its lesson (by semitones it changes one)."""
    ch = steps_changed(notes, placed)
    if ch > WIDE_STEPS and (fit_relative(list(notes)) is not None or all_white(list(notes))):
        # a white-key tune sits as on the 61 keys, a note past them an octave away: too wide only
        # when it would be by semitones as well, as with the key-1 placement before it
        ch = min(ch, steps_changed(notes, fit_device(list(notes), rhythm, relative=False, by_semitones=True)[1]))
    return ch


def song_width(name):
    """(the share of the tune's steps changed on the 13 keys, its span in semitones)."""
    _song, notes, rhythm, *_ = load_song(name, fit=False)
    if not notes:
        return 0.0, 0
    _extra, placed = fit_device(list(notes), rhythm)
    return lesson_change(notes, rhythm, placed), max(notes) - min(notes)


def device_place(notes, rhythm):
    """Armonico Pi: the tune on the 13 keys (fit_device); a tune too wide for them, while a measured keyboard that
    takes it whole plays, goes on that keyboard's range as it is, every step kept."""
    extra, placed = fit_device(list(notes), rhythm)
    if lesson_change(notes, rhythm, placed) > WIDE_STEPS:
        r = kb_range()
        sh = range_shift(notes, *r) if r else None
        if sh is not None:
            log(f"Armonico Pi: too wide for the 13 keys, played on the keyboard's {r[0]}-{r[1]} as it is")
            return sh, [n + sh for n in notes]
    return extra, placed


def past_the_keys(notes):
    """Armonico Pi: True for a tune placed on the connected keyboard's range and not on the 13 keys (device_place):
    the page then names its notes by that keyboard's own numbers."""
    lo = 12 * (DEVICE_FIT_OCTAVE + 1)
    return bool(IS_DEVICE and notes and (min(notes) < lo or max(notes) > lo + 12))


def key_at(note, octave=DEVICE_FIT_OCTAVE):
    """Armonico Pi: the key a note is played on, as a MIDI note of the keys (C4 to C5 in a lesson).
    A note past the keys is played on the key of its name, so "higher" and "lower" after a miss
    point along the keys, never off them."""
    if not IS_DEVICE:
        return note
    lo = 12 * (octave + 1)
    if lo <= note <= lo + 12:
        return note
    return lo + 12 if note % 12 == 0 and note > lo else lo + note % 12


def fit_device(notes, rhythm, octave=DEVICE_FIT_OCTAVE, relative=True, by_semitones=False):
    """Armonico Pi: the melody placed on the 13 keys, C to the high C, with no octave change to play.

    The song is moved as a whole to the height where the fewest of its steps change: a note past the keys is
    played (and heard) an octave away, on the key of its name, and each such note changes the step into it and the
    step out of it, a jump of an octave the song does not have. Two ways are weighed at each height: each note
    past the keys alone on the key of its name, or a whole part (a phrase) moved an octave and only what is still
    past the keys then folded; the one with fewer changed steps wins, so a part is moved only when that keeps more
    of the tune as it is. Then the fewest black keys, then the smallest move.
    White keys come first all the same (below): a tune with a height that is all white keys, and still a lesson
    there, is played at that height; the fewest changed steps decide among the white heights, and decide alone
    for a tune with no white height.
    Learning by ear needs the sound and the keys to agree, so a folded note is heard where it is played.
    Returns the move of the whole song (the band follows it) and the notes."""
    if not notes:
        return 0, notes
    rel = fit_relative(notes) if octave == DEVICE_FIT_OCTAVE and relative else None
    if rel is not None:
        return 0, rel[1]                 # heard at its own height through the keys' map (relative_keymap)
    lo = 12 * (octave + 1)
    hi = lo + 12

    def fold(n):
        return n if lo <= n <= hi else (hi if n % 12 == 0 and n > hi else lo + n % 12)

    if relative and octave == DEVICE_FIT_OCTAVE and all_white(notes):
        # "exactly as on the 61": a white-key tune keeps every note on its own key, at the octave where
        # the most of it is on the keys; only a note past them goes an octave, alone. Moved by whole parts before,
        # Hatikvah's two Cs in a row went on key 1 and key 8, and key 8 came where the song has no high C
        # the songs are as on 61 keys. The move to another white height is gone: only whole octaves, so every note keeps the
        # name it has on the 61 (Twinkle from G, key 8), and a note past the 13 keys goes an octave, alone
        # the move to another white height of
        # is back: any height where the whole tune is still on white keys (Twinkle and Ode to Joy on C,
        # Ode starting 3 3 4 5), the one with the most notes on the keys, then the smallest move
        whites = [k for k in range(-36, 37) if all_white([n + k for n in notes])]
        k = max(whites, key=lambda k: (sum(lo <= n + k <= hi for n in notes), -abs(k)))
        return k, [fold(n + k) for n in notes]

    parts = phrases(notes, rhythm)
    steps = [b - a for a, b in zip(notes, notes[1:])]

    def changed(out):
        return sum(1 for i, st in enumerate(steps) if out[i + 1] - out[i] != st)

    def by_parts(sh):
        out, moved = [n + sh for n in notes], 0
        for part in parts:
            seg = [out[i] for i in part]
            if all(lo <= n <= hi for n in seg):
                continue
            k = max(range(-3, 4), key=lambda k: (sum(lo <= n + 12 * k <= hi for n in seg), -abs(k)))
            if k:
                moved += 1
                for i in part:
                    out[i] += 12 * k
        return [fold(n) for n in out], moved

    # only the heights that put the middle of the tune near the keys can be best (a few dozen, not 97: every song
    # card asks for this at once, and on a Pi 4 the lesson screen timed out waiting)
    mid = sorted(notes)[len(notes) // 2]
    best = white = None
    # Exactly as on a full keyboard: never a move by semitones, for any song. Only whole octaves, so
    # every note keeps its own name and its black keys stay black; a note or a part past the 13 keys goes an octave
    # by_semitones: only to measure how wide a tune is (lesson_change), never to place it
    for sh in (s for s in range(lo - 6 - mid, hi + 7 - mid) if by_semitones or s % 12 == 0):
        for out, moved in (([fold(n + sh) for n in notes], 0), by_parts(sh)):
            key = (changed(out), sum(1 for n in out if is_black(n)), moved, abs(sh))
            if best is None or key < best[0]:
                best = (key, sh, out, moved)
            if key[1] == 0 and (white is None or key < white[0]):
                white = (key, sh, out, moved)
    # White keys first (Hatikvah must not start with a black key). A tune that can be all on white keys is on white keys, whatever octave jumps that
    # costs: of the white heights, the one with the fewest changed steps. The steps come first only for a tune
    # that has no white height at all (its own black keys stay). The rule of the morning put Hatikvah on C with
    # 3 black keys to save 16 jumps; black keys are what is not played here, a jump is.
    # Not at any price: a white height that changes more of the steps than WIDE_STEPS would make the tune too wide
    # to be a lesson at all (Eine kleine Nachtmusik: 24%), so there the steps still come first.
    if white is not None and white[0][0] <= WIDE_STEPS * max(1, len(steps)):
        best = white
    (jumps, _black, moved, _), shift, out, _m = best
    left = sum(1 for n in notes if not lo <= n + shift <= hi)
    log(f"Armonico Pi: the song moved {shift:+d} semitones to the keys, {moved} part(s) by an octave, "
        f"{left} note(s) past the keys, {jumps} step(s) of {len(steps)} changed")
    return shift, out


def phrases(notes, rhythm):
    """Splits a song where the music itself breathes, not every N notes.

    A rest between notes ends a phrase. Phrases longer than MAX_PHRASE are cut at
    their own longest inner rest, and phrases shorter than MIN_PHRASE join the one
    before them, so a lesson never jumps from 3 notes to 20.
    """
    # a phrase ends where the music rests: either a real gap, or a note held long.
    # both are the same signal to the ear, so they are measured together.
    gaps = [0.0] * len(notes)
    if rhythm:
        for i, r in enumerate(rhythm):
            if r:
                gaps[i] = r[0] + r[1]
    if not any(gaps):                      # no rhythm to go by: even groups of 4
        step = 4
        out = [list(range(i, min(i + step, len(notes)))) for i in range(0, len(notes), step)]
        if len(out) > 1 and len(out[-1]) < MIN_PHRASE:
            tail = out.pop()                 # a short tail joins the piece before it
            out[-1] += tail
        return out

    ordered = sorted(g for g in gaps if g > 0)
    typical = ordered[len(ordered) // 2]
    cut = max(typical * 1.6, 0.12)

    groups, cur = [], []
    for i in range(len(notes)):
        cur.append(i)
        if gaps[i] >= cut and len(cur) >= MIN_PHRASE:
            groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)

    # anything still too long is cut again at its own biggest inner rest
    out = []
    queue = list(groups)
    while queue:
        g = queue.pop(0)
        if len(g) <= MAX_PHRASE:
            out.append(g)
            continue
        inner = g[MIN_PHRASE - 1:len(g) - MIN_PHRASE]
        split = max(inner, key=lambda i: gaps[i]) if inner else g[len(g) // 2 - 1]
        at = g.index(split) + 1
        queue.insert(0, g[at:])
        out.append(g[:at]) if len(g[:at]) <= MAX_PHRASE else queue.insert(0, g[:at])

    # a stray tail of one or two notes belongs to the phrase before it
    merged = []
    for g in out:
        if merged and len(g) < MIN_PHRASE and len(merged[-1]) + len(g) <= MAX_PHRASE + 2:
            merged[-1] = merged[-1] + g
        else:
            merged.append(g)
    return merged


class GameBand:
    """The band behind the device's game (device/ui/views_game.py): the song's own accompaniment, in the game's time.

    The game does not wait for the player, so the band does not follow anyone: the screen says when each note
    of the tune is due (seconds on its clock) and what time.monotonic() was at the clock's zero, and what the file
    plays from one note of the tune to the next is stretched to the game's time between them. Both programs run on
    the same machine, so the clock is one. The band is the lesson's: Engine.prepare_band and Engine.band_plan,
    in the key the tune was moved to and without a second copy of the tune. A song whose file has no band has
    none here, and nothing else is played in its place. It goes through the screen's output (LIVE_OUT), as a
    recording played back does, and stops when a lesson, the alarm or a song takes the keyboard."""
    LATE = 0.3              # a note this far past when the band is ready is left out (the file was slow to read)
    # How loud the band plays, as a share of the file's own touch. Many files are written at one touch, the loudest
    # (Ode to Joy: every note 127): the bass and its chord on every beat at full strength, on the same piano as the
    # player's keys, sounded like a steady ticking over the tune. The lesson keeps its band to the player's
    # touch (BAND_LEVEL); in the game the device's keys always play at full, so the band sits under them
    LEVEL = 0.55

    def __init__(self):
        self.stop_flag = threading.Event()
        self.thread = None
        self.run_id = ""
        self.ready = None                # (name, count, plan): built ahead by prepare, used by start
        self.ready_lock = threading.Lock()
        self.building = None             # (name, count, Event set when done): a plan prepare is building now

    def prepare(self, name, count):
        """The band's plan built ahead, as the song comes up. Since the game waits for the first key, the
        band starts with that key, and building the plan then (reading the file, its harmony) took the Pi's time at
        the very moment the song began: its first notes came in jumps. Built here, off the request, and kept."""
        try:
            count = max(1, min(GAME_MAX, int(count)))
        except (TypeError, ValueError):
            return False

        with self.ready_lock:
            b = self.building
            if b and b[0] == name and b[1] == count and not b[2].is_set():
                return True                      # already being built: never two at once
            if self.ready and self.ready[0] == name and self.ready[1] == count:
                return True                      # built already (the same song again)
            done = threading.Event()
            self.building = (name, count, done)

        def go():
            try:
                plan = self.plan(name, count)
            except Exception as e:               # a broken file: start() builds it again, or plays no band
                log(f"The game's band could not be prepared: {e}")
                plan = None
            else:
                with self.ready_lock:
                    self.ready = (name, count, plan)
                # Python's look through the memory, now and not in the middle of the song, where the band's notes waited
                import gc
                gc.unfreeze()
                gc.collect()
                gc.freeze()
            finally:
                done.set()
        threading.Thread(target=go, daemon=True).start()
        return True

    def ready_plan(self, name, count):
        """The plan prepare built for this song and length, or None. A plan still being built is waited for (a few
        seconds at most): building it a second time at once, on a song with a band (Bella ciao), took the Pi from
        the game, its keys and its sound as the first key ended the wait."""
        with self.ready_lock:
            b = self.building
        if b and b[0] == name and b[1] == count:
            b[2].wait(5)
        with self.ready_lock:
            r = self.ready
        if r and r[0] == name and r[1] == count:
            return r[2] if r[2] else False       # False: prepared, and the file has no band
        return None

    def plan(self, name, count):
        """band_plan for the first count notes of the song, or None when its file has no band."""
        import types
        song, notes, _rhythm, starts, _source, shift = load_song(name)
        if not song or not notes or not starts:
            return None
        box = types.SimpleNamespace(band=None, starts=starts)
        src = find_midi(song) or find_midi(name)
        Engine.prepare_band(box, song, src, shift)
        if not box.band:
            return None
        # the second voice on the melody's own staff (a hymn's alto), which the band left out with the whole track:
        # with it the band is a choir under the tune, not a bass on every beat
        try:
            mid = mido.MidiFile(str(src))
            more = harmony_events(str(src), melody_track(mid), shift, starts, notes, DOUBLE_WINDOW)
            if more:
                box.band = sorted(box.band + more, key=lambda e: e[0])
        except Exception as e:                 # the band plays as before without it
            log(f"The game's band: the melody's second voice was not added ({e})")
        return Engine.band_plan(box, notes[:count], 0)

    def timeline(self, plan, ats, zero):
        """[(time.monotonic() to send at, bytes)]: each stretch of the file between two notes of the tune, fitted
        to the game's time between the same two. The last stretch keeps the stretch before it."""
        # One speed for the whole song: the game's notes keep the file's time at one speed, so the band does too.
        # Before, each stretch was fitted on its own (between 0.25 and 4 times), and a band whose notes fall
        # between the tune's sounded uneven, faster in one bar and slower in the next.
        # Each stretch starts on its own note of the game (ats[k]): the game's steps are the file's with the shortest
        # held to GAME_STEP, so laid end to end at one speed the band drifted from the falling notes by those bits
        # (a quarter second by the end of Eine kleine Nachtmusik). The speed inside every stretch is still the one
        # speed of the whole song. The speed is no longer held to 0.25 to 4 times: at 10% the game is 10 times slower.
        segs = plan["segs"][:len(ats)]
        span = sum(plan["gaps"][:len(ats) - 1])
        scale = (ats[-1] - ats[0]) / span if len(ats) > 1 and span > 0 else 1.0
        scale = max(0.05, min(20.0, scale))
        out = []
        for k, seg in enumerate(segs):
            at = ats[k] if k < len(ats) else ats[-1]
            out += [(zero + at + dt * scale, self.soft(data)) for dt, data in seg]
        out.sort(key=lambda e: e[0])
        return out

    def soft(self, data):
        """A note-on at LEVEL of its own touch, never silent; anything else as it is."""
        data = bytes(data)
        if len(data) > 2 and (data[0] & 0xF0) == 0x90 and data[2]:
            return bytes([data[0], data[1], max(1, min(127, round(data[2] * self.LEVEL)))])
        return data

    def start(self, name, ats, zero, run_id=""):
        """True when the song has a band and it started. run_id: the screen's name for this run of the game."""
        self.stop()
        try:
            ats = [float(a) for a in ats][:GAME_MAX]
            zero = float(zero)
        except (TypeError, ValueError, OverflowError):
            return False
        if not ats or abs(zero - time.monotonic()) > 600:
            return False
        try:
            plan = self.ready_plan(name, len(ats))
            if plan is None:                   # not prepared (an older screen, or it is still being built)
                plan = self.plan(name, len(ats))
        except Exception as e:                 # a broken file must not stop the game
            log(f"The game's band could not be built: {e}")
            return False
        if not plan:
            return False
        self.run_id = str(run_id)
        self.stop_flag.clear()
        self.thread = threading.Thread(target=self._run, args=(plan["setup"], self.timeline(plan, ats, zero)), daemon=True)
        self.thread.start()
        return True

    def _run(self, setup, timeline):
        sounding, used = set(), set()
        # Each channel of this band starts from the file's own instrument: a voice left on a channel by the song before
        # (Eine kleine Nachtmusik's violins on channel 2) played the next song's band too, and every band came out in
        # whatever voices were left. A channel the file sets no instrument for is the grand piano, as in General MIDI
        for data in band_voices_reset(setup, [d for _, d in timeline]):
            LIVE_OUT.raw(list(data))
        for data in setup:
            LIVE_OUT.raw(list(data))
        for at, data in timeline:
            kind, ch = data[0] & 0xF0, data[0] & 0x0F
            on = kind == 0x90 and len(data) > 2 and data[2]
            wait = at - time.monotonic()
            if on and wait < -self.LATE:
                continue
            if wait > 0 and self.stop_flag.wait(wait):
                break
            if self.stop_flag.is_set() or keyboard_busy():
                break
            if on:
                sounding.add((ch, data[1]))
            elif kind in (0x80, 0x90):
                sounding.discard((ch, data[1]))
            used.add(ch)
            LIVE_OUT.raw(list(data))
        if keyboard_busy():
            return                             # a lesson holds the output now: it silences what it needs itself
        for ch, note in sounding:
            LIVE_OUT.raw([0x80 | ch, note, 0])
        for ch in used:
            LIVE_OUT.raw([0xB0 | ch, 64, 0])
            LIVE_OUT.raw([0xB0 | ch, 123, 0])
            LIVE_OUT.raw([0xB0 | ch, 121, 0])
            if ch not in (0, 9):
                LIVE_OUT.raw([0xC0 | ch, 0])       # and its instrument back to the grand piano, for what plays next

    def stop(self, run_id=""):
        """Stops the band. With run_id: only that run, so a late "stop" of the run before never ends the next."""
        if run_id and str(run_id) != self.run_id:
            return
        self.stop_flag.set()
        if self.thread is not None:
            self.thread.join(timeout=2)
        self.thread = None


GAME_BAND = GameBand()


class Stop(Exception):
    def __init__(self, reason):
        self.reason = reason


# =========================
# Songs and progress
# =========================
def load_shortcuts():
    songs = {}
    if SHORTCUTS_FILE.exists():
        for line in SHORTCUTS_FILE.read_text().splitlines():
            if not line.strip() or line.startswith("#") or "|" not in line:
                continue
            notes, name = line.rsplit("|", 1)
            try:
                songs[name.strip()] = [int(x) for x in notes.split()]
            except ValueError:
                continue
    return songs


def delete_shortcut(name):
    """Removes one shortcut line from shortcuts.conf, matched by name the way the screen shows it.

    Uses the same lock and atomic replace the bridge uses (flock on shortcuts.conf.lock, write a
    .tmp then rename), so the two never race and the bridge always reloads a whole file. Comments,
    blank lines and every other shortcut are kept exactly as they were. Returns True when a line
    was removed.
    """
    if not SHORTCUTS_FILE.exists():
        return False
    want = name.lower().replace("_", " ")
    lock = SHORTCUTS_FILE.parent / (SHORTCUTS_FILE.name + ".lock")   # the same lock the bridge takes
    tmp = SHORTCUTS_FILE.parent / (SHORTCUTS_FILE.name + ".tmp")
    with open(lock, "w") as lf:
        if fcntl:
            fcntl.flock(lf, fcntl.LOCK_EX)
        kept, removed = [], False
        for line in SHORTCUTS_FILE.read_text().splitlines():
            if line.strip() and not line.startswith("#") and "|" in line:
                _, ln_name = line.rsplit("|", 1)
                if ln_name.strip().lower().replace("_", " ") == want:
                    removed = True
                    continue
            kept.append(line)
        if removed:
            tmp.write_text("\n".join(kept) + "\n")
            os.replace(tmp, SHORTCUTS_FILE)
    return removed


def find_midi(name):
    want = name.lower().replace("_", " ")
    for f in MIDI_DIR.glob("*.mid"):
        if f.stem.lower().replace("_", " ") == want:
            return f
    return None


def progress_key(name):
    """The name a song's progress is kept under: the lesson saves it under the name load_song gives,
    which for a song with a shortcut is the shortcut's ("Ode to joy"), not the file's ("ode_to_joy")."""
    want = str(name).lower().replace("_", " ")
    for key in load_shortcuts():
        if key.lower().replace("_", " ") == want:
            return key
    return name


def load_song(name, fit=True):
    """Shortcuts first, since they are exactly what you play. Otherwise a MIDI file.

    Either way the rhythm comes from a MIDI file when one is there, so the demo
    sounds like the song instead of a row of equal beeps. starts is each note's
    second inside that file, which is what lets practice begin in the middle with
    the accompaniment starting from the same place.
    """
    for key, notes in load_shortcuts().items():
        if key.lower().replace("_", " ") == name.lower().replace("_", " "):
            f = find_midi(key) or find_midi(name)
            rhythm, starts, shift = rhythm_and_starts(notes, str(f)) if f else (None, None, 0)
            source = "shortcut + rhythm from the file" if rhythm else "shortcut"
            if IS_DEVICE and fit:
                extra, notes = device_place(list(notes), rhythm)
                shift += extra
            return key, notes, rhythm, starts, source, shift
    f = find_midi(name)
    if not f:
        return None, None, None, None, None, 0
    events = melody_events(str(f))
    timed = timed_melody(str(f))
    if not timed:
        return None, None, None, None, None, 0
    pitches = [n for n, _, _ in timed]
    rhythm = [(d, g) for _, d, g in timed]
    try:
        shift, _ = best_shift(pitches)
        notes = [p + shift for p in pitches]
    except ValueError:
        shift, notes = fit_by_parts(pitches, rhythm)
    starts = [s for s, _, _ in events]
    if IS_DEVICE and fit:
        extra, notes = device_place(notes, rhythm)
        shift += extra
    return f.stem, notes, rhythm, starts, "MIDI file", shift


class _NoRedirect(HTTPRedirectHandler):
    """The address is checked against the archives before it is fetched. Following a
    redirect would fetch a different address than the one that was checked, and the
    archives could then be used to reach anything this machine can reach."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not str(newurl).startswith(DOWNLOAD_PREFIXES + SEARCH_PREFIXES):
            raise ValueError(f"the archive redirected somewhere else: {newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = build_opener(_NoRedirect)


GET_MAX = 4 * 1024 * 1024     # the largest answer taken from an archive


def _get(url, timeout=None, search=False):
    """An archive's answer, whole. One larger than GET_MAX is refused: cut at the limit, a MIDI file was
    saved half and later found damaged."""
    if not str(url).startswith(DOWNLOAD_PREFIXES + (SEARCH_PREFIXES if search else ())):
        raise ValueError("only the archives that are searched")
    req = Request(url, headers={"User-Agent": USER_AGENT})
    with _OPENER.open(req, timeout=timeout or HTTP_TIMEOUT) as r:
        blob = r.read(GET_MAX + 1)
    if len(blob) > GET_MAX:
        raise ValueError("the file is too large")
    return blob


# Hebrew words of a search, in the archives' own words: they hold titles and composers in Latin letters
HE_WORDS = {
    "ויוואלדי": "vivaldi", "ויואלדי": "vivaldi", "ויבלדי": "vivaldi", "באך": "bach", "בך": "bach",
    "מוצרט": "mozart", "בטהובן": "beethoven", "שופן": "chopin", "היידן": "haydn", "הנדל": "handel",
    "שוברט": "schubert", "שומאן": "schumann", "ברהמס": "brahms", "צ'ייקובסקי": "tchaikovsky",
    "צייקובסקי": "tchaikovsky", "דביסי": "debussy", "סאטי": "satie", "גריג": "grieg", "ליסט": "liszt",
    "מנדלסון": "mendelssohn", "פכלבל": "pachelbel", "פאכלבל": "pachelbel", "קלמנטי": "clementi",
    "סקרלטי": "scarlatti", "בורודין": "borodin", "דבוז'ק": "dvorak", "דבורק": "dvorak", "ורדי": "verdi",
    "רוסיני": "rossini", "ביזה": "bizet", "סן-סאנס": "saint-saens", "טלמן": "telemann", "קופרן": "couperin",
    "חורף": "winter", "אביב": "spring", "קיץ": "summer", "סתיו": "autumn", "עונות": "seasons",
    "סונטה": "sonata", "סונטינה": "sonatina", "ואלס": "waltz", "מינואט": "minuet", "מרש": "march",
    "מארש": "march", "נוקטורן": "nocturne", "פרלוד": "prelude", "אטיוד": "etude", "פוגה": "fugue",
    "קנון": "canon", "אריה": "aria", "קונצ'רטו": "concerto", "קונצרטו": "concerto", "סימפוניה": "symphony",
    "רונדו": "rondo", "שיר": "song", "ערש": "lullaby", "ירח": "moonlight", "אליזה": "elise",
    "אודה": "ode", "שמחה": "joy", "חג": "christmas", "סילנט": "silent", "בלה": "bella", "צ'או": "ciao",
    "צאו": "ciao", "צ׳או": "ciao",
}


def search_words(query):
    """The words of a search as the archives are searched: a Hebrew word that has an English name becomes it
    (also with up to two of ה ו ב ל in front, as in והחורף), any other word stays."""
    out = []
    for w in query.split():
        low, hit = w.lower(), None
        for cut in range(3):
            if cut and (len(low) - cut < 2 or low[cut - 1] not in "הובל"):
                break
            hit = HE_WORDS.get(low[cut:])
            if hit:
                break
        out.append(hit or w)
    return " ".join(out)


def _get_again(url, tries=2):
    """A search page, asked once more when the archive answered "too many requests" (429) or "busy" (503):
    Wikimedia answers 429 to a burst of searches, and a second ask a moment later usually goes through. The wait
    is the archive's own Retry-After when it says one, at most 3 seconds."""
    from urllib.error import HTTPError
    for i in range(tries):
        try:
            return _get(url, search=True)
        except HTTPError as e:
            if e.code not in (429, 503) or i == tries - 1:
                raise
            try:
                wait = float(e.headers.get("Retry-After") or 1)
            except (TypeError, ValueError):
                wait = 1.0
            time.sleep(max(0.5, min(3.0, wait)))
    raise OSError("no answer")


def search_mutopia(query, pages=SEARCH_PAGES):
    """Mutopia Project: public domain and Creative Commons editions, one .mid per piece, or a zip of the
    movements (-mids.zip) for a longer piece (Vivaldi's Four Seasons, Beethoven's Moonlight sonata):
    download_midi saves each movement as a song of its own.
    """
    import html as htmlmod
    blocks = []
    for n in range(pages):
        page = _get(MUTOPIA_SEARCH.format(quote(query)) + (f"&startat={n * 10}" if n else ""), search=True).decode("utf-8", "replace")
        blocks += page.split('class="table-bordered result-table"')[1:]
        if f"startat={(n + 1) * 10}&" not in page:
            break                                 # no next page
    out = []
    for block in blocks:
        cells = [htmlmod.unescape(re.sub(r"<[^>]+>", "", c)).strip()
                 for c in re.findall(r"<td[^>]*>(.*?)</td>", block, flags=re.S)]
        mid = re.search(r'href="(https://www\.mutopiaproject\.org/ftp/[^"]+\.mid)"', block) or \
            re.search(r'href="(https://www\.mutopiaproject\.org/ftp/[^"]+-mids\.zip)"', block)
        lic = re.search(r'legal\.html#[a-z]+">([^<]+)<', block)
        info = re.search(r'piece-info\.cgi\?id=(\d+)', block)
        if not (mid and cells):
            continue
        title = cells[0]
        composer = re.sub(r"^by\s+", "", cells[1]) if len(cells) > 1 else ""
        out.append((f"{title} - {composer.split(' (')[0]}".strip(" -"), mid.group(1), {
            "source": "Mutopia Project", "license": lic.group(1).strip() if lic else "see source",
            "author": composer,
            "page": f"https://www.mutopiaproject.org/cgibin/piece-info.cgi?id={info.group(1)}" if info else ""}))
    return out


def search_commons(query):
    """Wikimedia Commons: every file there is under a free license, recorded per file."""
    from urllib.parse import urlencode
    q = urlencode({"action": "query", "format": "json", "generator": "search", "gsrnamespace": 6,
                   "gsrsearch": f"filemime:audio/midi {query}", "gsrlimit": 50,
                   "prop": "imageinfo", "iiprop": "url|extmetadata"})
    data = json.loads(_get_again(f"{COMMONS_API}?{q}").decode("utf-8", "replace"))
    out = []
    for p in (data.get("query", {}).get("pages") or {}).values():
        info = (p.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata", {})
        # Commons hangs tracking parameters on the file address, so the name of the file
        # is the path and not the whole address: without this every result is thrown away
        url = (info.get("url") or "").split("?")[0]
        if not url.lower().endswith((".mid", ".midi")):
            continue
        val = lambda k: re.sub(r"<[^>]+>", "", (meta.get(k) or {}).get("value", "")).strip()
        name = re.sub(r"^File:|\.midi?$", "", p.get("title", ""), flags=re.I).replace("_", " ")
        out.append((name, url, {"source": "Wikimedia Commons", "license": val("LicenseShortName") or "see source",
                                "author": val("Artist"), "page": info.get("descriptionurl", "")}))
    return out


SEARCHERS = (("Mutopia Project", search_mutopia), ("Wikimedia Commons", search_commons))


SEARCH_SOFT = {"the", "and", "for", "song", "songs", "piece", "music", "midi", "piano", "von", "der", "die", "das",
               "les", "del", "op.", "no."}     # words a name need not have to be a hit (search_midi)


def search_midi(query):
    """Searches every archive and returns ([(name, url, credit)], words found nowhere, archives that failed).

    Hits with the most query words in the name come first; a word no hit contains at all is
    reported back, since it is usually a typo. One archive failing still leaves the others.
    """
    query = search_words(query)
    words = [w for w in re.split(r"[\s_\-]+", query.lower()) if w]
    hits, failed = [], []
    for label, fn in SEARCHERS:
        try:
            hits += fn(query)
        except Exception as e:
            log(f"search in {label} failed: {e}")
            failed.append(label)
    if failed and len(failed) == len(SEARCHERS):
        raise OSError("no archive answered")
    # Mutopia looks for the words as one phrase: "winter vivaldi" can find nothing where "vivaldi" finds the
    # piece. With few hits, each longer word on its own (one page each) and the score puts the best first
    if len(hits) < 5 and len(words) > 1 and "Mutopia Project" not in failed:
        for w in sorted({w for w in words if len(w) >= 3}, key=len, reverse=True)[:3]:
            try:
                hits += search_mutopia(w, pages=1)
            except Exception as e:
                log(f"search in Mutopia Project for {w} failed: {e}")

    def score(name):
        low = name.lower()
        tokens = re.split(r"[^\w]+", low)
        total = 0.0
        for w in words:
            if w in low:
                total += 1
            elif difflib.get_close_matches(w, tokens, n=1, cutoff=0.8):
                total += 0.7               # one letter off still counts, a little less
        return total

    seen, unique = set(), []
    scored = [(score(h[0]), h) for h in hits]
    # Only hits whose name has every word searched for (or each one a letter off): "bella ciao" listed pieces with
    # "bella" or "ciao" alone, or with neither (the archives' own loose matching), nothing like the song asked for
    #. Small words (the, of, op, no ...) need not be there. None that has them all: none at all, and
    # the screen says nothing was found and to try another spelling
    need = [w for w in words if len(w) > 2 and w not in SEARCH_SOFT] or words

    def has_all(name):
        low = name.lower()
        tokens = re.split(r"[^\w]+", low)
        return all(w in low or difflib.get_close_matches(w, tokens, n=1, cutoff=0.8) for w in need)
    scored = [(sc, h) for sc, h in scored if has_all(h[0])]
    for sc, h in sorted(scored, key=lambda t: (-t[0], t[1][0].lower())):
        if h[1] not in seen:
            seen.add(h[1]); unique.append(h)
    names = " ".join(h[0] for h in unique).lower()
    missing = [w for w in words if w not in names]
    return unique[:SEARCH_RESULTS], missing, failed


ZIP_MOVEMENTS = 12          # movements taken from one zip at most
ZIP_MEMBER_MAX = 2 * 1024 * 1024


def zip_movements(blob):
    """The MIDI files of a Mutopia -mids.zip in the order of the piece: LilyPond names the first movement
    piece.mid and the next ones piece-1.mid, piece-2.mid ... Each is checked as a MIDI file."""
    import io
    try:
        zf = zipfile.ZipFile(io.BytesIO(blob))
    except zipfile.BadZipFile as e:
        raise ValueError("the zip is damaged") from e

    def order(info):
        m = re.search(r"-(\d+)\.midi?$", info.filename, re.I)
        return (int(m.group(1)) if m else 0, info.filename.lower())
    out = []
    for info in sorted((i for i in zf.infolist() if re.search(r"\.midi?$", i.filename, re.I)
                        and not i.is_dir() and 0 < i.file_size <= ZIP_MEMBER_MAX), key=order)[:ZIP_MOVEMENTS]:
        data = zf.read(info)
        if data.startswith(b"MThd"):
            out.append(data)
    if not out:
        raise ValueError("no MIDI file in the zip")
    return out


def download_midi(url, name, credit=None):
    """Saves a downloaded song next to the others, with its credit beside it, and returns the paths saved:
    one, or one per movement of a piece that comes as a zip ("<name> - 1", "<name> - 2" ...).

    The credit (archive, license, author, page) goes to "<song>.credit.json": Creative Commons
    Attribution licenses require the author and source to travel with the file. Each file is written whole
    under a temporary name and then renamed, so a cut in the power never leaves half a song.
    """
    if not url.startswith(DOWNLOAD_PREFIXES):
        raise ValueError("not an archive this program downloads from")
    blob = _get(url)
    if url.lower().endswith(".zip"):
        files = zip_movements(blob)
    elif blob.startswith(b"MThd"):
        files = [blob]
    else:
        raise ValueError("the file is not a MIDI file")
    base = re.sub(r"[^\w \-().\u0590-\u05ff]", "_", name).strip() or "downloaded"
    if base.lower().endswith(".mid"):
        base = base[:-4]
    saved = []
    for i, data in enumerate(files, 1):
        stem = base if len(files) == 1 else f"{base} - {i}"
        path = MIDI_DIR / f"{stem}.mid"
        n = 2
        while path.exists():                       # never overwrite a song that is already there
            path = MIDI_DIR / f"{stem} ({n}).mid"
            n += 1
        tmp = path.with_name(path.name + ".part")
        tmp.write_bytes(data)
        os.replace(tmp, path)
        if credit:
            path.with_suffix(".credit.json").write_text(json.dumps(dict(credit, file=url), ensure_ascii=False, indent=1))
        saved.append(path)
    return saved


def drop_song_file(path):
    """A downloaded file that cannot be a lesson: taken away again with its credit, so nothing is left in the
    songs that the device cannot use."""
    for f in (path, path.with_suffix(".credit.json")):
        try:
            f.unlink()
        except OSError:
            pass
    _SONG_CACHE.clear()


def song_credit(path):
    """The credit saved with a downloaded song, or None for the user's own files."""
    try:
        return json.loads(path.with_suffix(".credit.json").read_text())
    except (OSError, ValueError, AttributeError):
        return None


# ---------- settings chosen on the screen ----------
SETTINGS_FILE = DATA_DIR / "settings.json"
PACES = {"relaxed": 1, "steady": 2, "fast": 3}     # new parts in each lesson
PACE_SPEED = {"relaxed": 50, "steady": 60, "fast": 75}   # where the demo starts for each pace, percent
DEFAULT_LANG = ENV.get("UI_LANG", "en") if ENV.get("UI_LANG") in LANGS else "en"   # from the setup screen
# Armonico Pi: how a part is learned by ear (the device's Settings › Playing › Lessons). Four rounds from the easiest:
# a demo (the keys light as the part plays), the gold key leads, by ear (Engine.hear: each note found by listening,
# higher or lower, and with no help by how much), from memory; the level picks them for each part (a new part from
# where the level starts, a part known before by ear); and the helps inside a round. "Note by note" went on
# the ear step finds the part a note at a time itself
EAR_ROUNDS = ("demo", "lead", "ear", "memory")
EAR_DEFAULTS = {"ear_auto": True, "ear_demo": True, "ear_lead": True, "ear_ear": True,
                "ear_memory": True, "ear_first_gold": True, "ear_direction": True, "ear_gold": True}
# how a part starts, by the level (auto): the rounds a new part goes through, and a part known before that slipped
LEVEL_ROUNDS = {"beginner": (("demo", "lead", "ear", "memory"), ("lead", "ear", "memory")),
                "intermediate": (("lead", "ear", "memory"), ("ear", "memory")),
                "advanced": (("ear", "memory"), ("memory",))}
# the ear step (Engine.hear): the scale a move is counted in, and its three sizes. A step is to the next note of the
# scale, a skip over one (C to E), a leap over two or more
MAJOR = (0, 2, 4, 5, 7, 9, 11)
MOVE_SIZES = ("step", "skip", "leap")
HEAR_GAP = 0.8             # seconds between an answer (and the word on it) and the next sound in the ear step.
                           # (the next sound must not jump in right after a press: half a second to a second):
                           # right after an answer the pair of the next question or the replay started with no breath
HEAR_GAP_ASKED = 0.4       # the same before a sound asked for on a button (hear again, a hint): shorter, it was asked
HEAR_WAIT = 20             # seconds with no answer to a question in the ear step before the pair is played again
HOLD = {"until": 0.0}          # /lesson/hold: no sound of the lesson starts before this time (an add-on speaks)
HOLD_MAX = 5.0                 # seconds one hold may ask for at most


def hold_for(secs):
    """The lesson's next sound waits secs (at most HOLD_MAX) from now: her voice is never played over."""
    if secs != secs or secs <= 0:           # not a number, or nothing to wait
        return
    HOLD["until"] = max(HOLD["until"], time.time() + min(HOLD_MAX, secs))


def wait_hold(engine):
    """While an add-on speaks on the device (/lesson/hold), the next sound waits: a stop still cuts it short (the
    engine's pause). Nothing to wait, nothing done: the tests' engines need no part of it."""
    while time.time() < HOLD["until"]:
        pause = getattr(engine, "pause", None) or time.sleep
        pause(min(0.05, max(0.0, HOLD["until"] - time.time())))


HEAR_ANSWERS = queue.Queue()   # the device's buttons in the ear step (/lesson/answer): "down", "up", "ok", "menu"


def scale_pcs(notes):
    """The major scale (of the 12) that holds most of a song's notes, as pitch classes: a minor song gets its
    relative major, the same notes. A tie goes to the scale whose first note comes most."""
    count = {}
    for n in notes:
        if isinstance(n, int):
            count[n % 12] = count.get(n % 12, 0) + 1
    if not count:
        return set(MAJOR)
    root = max(range(12), key=lambda r: (sum(count.get((r + s) % 12, 0) for s in MAJOR), count.get(r, 0), -r))
    return {(root + s) % 12 for s in MAJOR}


def notes_between(a, b, pcs):
    """The notes of the scale between two notes, from a towards b."""
    lo, hi = sorted((a, b))
    mid = [m for m in range(lo + 1, hi) if m % 12 in pcs]
    return mid if b >= a else mid[::-1]


def move_size(a, b, pcs):
    """step, skip or leap: how far b is from a, counted in the notes of the scale between them."""
    return MOVE_SIZES[min(2, len(notes_between(a, b, pcs)))]
LEVEL_CHOICES = ("auto",) + learner.LEVELS
# The help, one setting (the level and the rounds of a new part were two settings for one thing): the level
# picks the songs that suit you, the rounds a new part goes through here, and on the Armonico Pi how a part starts
# (LEVEL_ROUNDS). Auto follows the player's skills (player_level)
LEVEL_STEPS = {"beginner": ("numbers", "memory"), "intermediate": ("keys", "memory"), "advanced": ("memory",)}
COUNT_IN = 0                         # no drum clicks before a round: the count-in went from the whole project;
                                     # the Armonico Pi keeps its own opt-in (Settings › Playing › Lessons, "Clicks")
DEFAULT_SETTINGS = {"pace": "steady", "auto_tempo": True, "speed": SPEED, "lang": DEFAULT_LANG, "level": "auto",
                    "count_in": COUNT_IN, **EAR_DEFAULTS}


def level_steps(level):
    """The rounds a new part goes through at a level, in their fixed order."""
    return LEVEL_STEPS.get(level, LESSON_STEP_NAMES)


def lesson_prefs(data, out, fresh=False):
    """The lesson's own settings from the screen: the help (the level), and the Armonico Pi's rounds of a part by
    ear and its clicks before a round (0 to 8). Anything out of range is left as it was.
    On Armonico Pi the clicks are off unless chosen on its screen (fresh: a change just sent, marked
    count_chosen): the 4 saved with every other setting before were never a choice, and the
    screen counts down 3 seconds before a lesson instead (pianoDevice/screen, Engine ready_at). The lesson
    screen in a browser has no clicks at all (COUNT_IN), also when an older count was saved."""
    c = data.get("count_in")
    if isinstance(c, int) and not isinstance(c, bool) and 0 <= c <= 8:
        if IS_DEVICE and (fresh or data.get("count_chosen") is True):
            out["count_in"] = c
            if IS_DEVICE:
                out["count_chosen"] = True
    if not IS_DEVICE:
        out.pop("count_in", None)          # a count saved before it went (the screen saved 4 with every setting)
    for k in EAR_DEFAULTS:
        if isinstance(data.get(k), bool):
            out[k] = data[k]
    if isinstance(data.get("level"), str) and data["level"] in LEVEL_CHOICES:
        out["level"] = data["level"]
    if not any(out.get("ear_" + r, True) for r in EAR_ROUNDS):
        out["ear_memory"] = True             # one round at least: a part is done when it is played from memory
    return out
LABELS = ("num", "abc", "do", "pc", "none")        # what the keys show: kept per profile, like the pace
COLORS = ("notes", "simple")
# the screen's theme, as the Armonico Pi's screens have it: anime (her rooftops and her room), classic (a dark sky
# with its stars) or sky (the real sky over the city chosen, worked out on the screen). The dark and light of before became them (THEME_WAS), so a profile keeps the look it had
LOOKS = {"theme": ("anime", "classic", "classicLight", "auto", "sky"), "palette": ("vesta", "ember", "forest", "slate", "plum"),
         "voice": ("grand", "epiano", "organ", "musicbox", "synth")}   # also kept per profile, so they follow it to every device
THEME_WAS = {"light": "anime", "dark": "classic"}


# any city in the world for the sky theme, found by name (Open-Meteo's free geocoding, no key): the list that comes
# with Armonico is only the first answer, and the search works with that list alone when there is no network
GEO_URL = "https://geocoding-api.open-meteo.com/v1/search"
_CITY_CACHE = {}


def city_search(q, lang="en"):
    """Up to 8 places named like q: [{"name", "where", "lat", "lon", "tz"}], "where" the region and the country."""
    q = " ".join(str(q).split())[:60]
    lang = "he" if lang == "he" else "en"
    if len(q) < 2:
        return []
    key = (q.lower(), lang)
    if key in _CITY_CACHE:
        return _CITY_CACHE[key]
    from urllib.parse import urlencode
    req = Request(GEO_URL + "?" + urlencode({"name": q, "count": 8, "language": lang, "format": "json"}),
                  headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urlopen(req, timeout=6) as r:            # typed in a box: a short wait, not HTTP_TIMEOUT's 20 s
        data = json.loads(r.read(500000).decode("utf-8", "replace"))
    out = []
    for g in data.get("results") or []:
        c = valid_city({"name": g.get("name"), "lat": g.get("latitude"), "lon": g.get("longitude"), "tz": g.get("timezone")})
        if c:
            where = ", ".join(str(x)[:40] for x in (g.get("admin1"), g.get("country")) if x)
            out.append({**c, "where": where})
    if len(_CITY_CACHE) > 200:
        _CITY_CACHE.clear()
    _CITY_CACHE[key] = out
    return out


def valid_city(c):
    """The sky theme's city, as the device keeps it ({"name", "lat", "lon", "tz"}), checked; None when it is not one."""
    if not isinstance(c, dict):
        return None
    try:
        lat, lon = float(c["lat"]), float(c["lon"])
    except (KeyError, TypeError, ValueError):
        return None
    name, tz = c.get("name"), c.get("tz")
    if not (-90 <= lat <= 90 and -180 <= lon <= 180 and isinstance(tz, str) and re.fullmatch(r"[A-Za-z_+\-/0-9]{1,40}", tz)):
        return None
    if not isinstance(name, str) or not name.strip():
        name = tz.rsplit("/", 1)[-1].replace("_", " ")
    return {"name": name.strip()[:60], "lat": round(lat, 4), "lon": round(lon, 4), "tz": tz}


def sky_city():
    """The city of the sky theme: on the Armonico Pi the one chosen on its own screen, elsewhere the profile's."""
    if IS_DEVICE:
        c = valid_city(device_settings().get("city"))
        if c:
            return c
    return load_settings().get("city")


def device_settings():
    try:
        return json.loads(DEVICE_SETTINGS.read_text())
    except (OSError, ValueError):
        return {}


_OCT = [0.0, None]


def device_octave():
    """The octave of the Pi's keys, from the file its daemon keeps; read once a second at most."""
    if time.time() - _OCT[0] > 1:
        _OCT[0] = time.time()
        _OCT[1] = device_settings().get("octave")
    return _OCT[1]


_KBX = [0.0, None]


def device_keyboard():
    """The USB keyboard connected to the Armonico Pi and measured, as its screen keeps it (views_extra.follow_range):
    {name, low, high}, or None. Read once a second at most: the page asks ten times a second."""
    if time.time() - _KBX[0] > 1:
        _KBX[0], _KBX[1] = time.time(), None
        k = device_settings().get("kb_shown")
        r = k.get("range") if isinstance(k, dict) else None
        if isinstance(r, list) and len(r) == 2 and all(isinstance(x, int) and not isinstance(x, bool) and 0 <= x <= 127
                                                       for x in r) and r[1] - r[0] >= 11:
            _KBX[1] = {"name": str(k.get("name") or "")[:60], "low": r[0], "high": r[1]}
    return _KBX[1]


DEVICE_ALARM_DAYS = ("sun-thu", "all", "mon-fri", "fri-sat", "sat-sun")   # the order of the device's screen (views_extra)


def device_alarm(info=None):
    """The Armonico Pi's alarm clock as its screen keeps it in settings.json: {on, time, days, song}, with the
    screen's own defaults for anything missing or not understood (views_extra.alarm)."""
    a = (info if info is not None else device_settings()).get("alarm")
    a = dict(a) if isinstance(a, dict) else {}
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", str(a.get("time", "")))
    ok_time = m and int(m.group(1)) <= 23 and int(m.group(2)) <= 59
    return {"on": a.get("on") is True, "time": f"{int(m.group(1)):02d}:{m.group(2)}" if ok_time else "07:00",
            "days": a.get("days") if a.get("days") in DEVICE_ALARM_DAYS else "sun-thu",
            "song": a.get("song") if isinstance(a.get("song"), str) else ""}


def device_info():
    """What the screen shows of the Armonico Pi: None on any other machine."""
    if not IS_DEVICE:
        return None
    info = device_settings()
    return {"stop": info.get("stop_button", "ok"), "octave": device_octave(), "alarm": device_alarm(info)}


def load_settings():
    """The active profile's pace and tempo, and the language the whole piano speaks."""
    out = dict(DEFAULT_SETTINGS)
    try:
        data = json.loads(settings_file().read_text())
        if data.get("pace") in PACES:
            out["pace"] = data["pace"]
        if isinstance(data.get("auto_tempo"), bool):
            out["auto_tempo"] = data["auto_tempo"]
        if isinstance(data.get("speed"), (int, float)):
            out["speed"] = max(SPEED_MIN, min(SPEED_MAX, int(data["speed"])))
        if data.get("labels") in LABELS:
            out["labels"] = data["labels"]
        if data.get("colors") in COLORS:
            out["colors"] = data["colors"]
        if data.get("theme") in THEME_WAS:
            data["theme"] = THEME_WAS[data["theme"]]
        for k, allowed in LOOKS.items():
            if data.get(k) in allowed:
                out[k] = data[k]
        if valid_city(data.get("city")):
            out["city"] = valid_city(data["city"])
        if isinstance(data.get("scale"), (int, float)) and not isinstance(data.get("scale"), bool) and 0.6 <= data["scale"] <= 2:
            out["scale"] = round(float(data["scale"]), 1)
        lesson_prefs(data, out)
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    try:
        lang = json.loads(SETTINGS_FILE.read_text()).get("lang")   # the bridge reads it here too
        if lang in LANGS:
            out["lang"] = lang
    except (OSError, ValueError, AttributeError):
        pass
    return out


_UMASK = os.umask(0)
os.umask(_UMASK)                   # read once, at import, before any thread runs


def write_atomic(path, text, mode=None):
    """Writes a whole file or nothing: into a temporary file of its own beside it, then moved into
    place. A fixed name for the temporary file (settings.json.tmp, lessons.tmp) was shared by two
    saves at once, so one could move the other's half-written file into place, or find it gone."""
    import tempfile
    path = Path(path)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.chmod(tmp, (0o666 & ~_UMASK) if mode is None else mode)   # as a new file gets it: mkstemp makes 0600
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def tr(text, **kw):
    """The text in the language chosen on the screen (English or Hebrew)."""
    return translate(load_settings()["lang"], text, **kw)


def trn(n, one, many, **kw):
    return _plural(load_settings()["lang"], n, one, many, **kw)


def save_settings(data):
    """The profile keeps its own copy of everything, the language included, so switching to it
    brings its language back. The piano's language stays in the main settings file."""
    f = settings_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    # Written aside and moved into place, the way the profiles already are. Two screens
    # saving at once used to be able to leave half a file behind, and half a file of
    # settings does not load.
    write_atomic(f, json.dumps(data))
    if f != SETTINGS_FILE:
        try:
            root = json.loads(SETTINGS_FILE.read_text())
        except (OSError, ValueError):
            root = {}
        if root.get("lang") != data.get("lang"):
            root["lang"] = data.get("lang")
            SETTINGS_FILE.write_text(json.dumps(root))
    # the main profile shares the piano's file, so each profile's language is also kept in its entry
    with PROFILE_LOCK:                 # re-entered when a profile switch saves the settings
        prof = load_profiles()
        me = next(p for p in prof["list"] if p["id"] == prof["active"])
        if me.get("lang") != data.get("lang") and data.get("lang") in LANGS:
            me["lang"] = data["lang"]
            save_profiles(prof)


# ---------- profiles: everyone who learns on this piano ----------
# One keyboard, several people. The active profile is whoever sits at the piano now, and it
# is the same for every screen and for Telegram. Each profile has its own progress, history,
# recordings, pace and language. The songs, the shortcuts and the volume are the piano's.
# The first profile ("main") keeps its files where they always were, so nothing moves.
# A PIN is optional. It stops others from switching into a profile and playing over its
# progress; it is not a lock on the network (that is the screen code's job).
PROFILES_MAX = 12
PIN_ITER = 60000                  # PBKDF2 rounds: a fraction of a second even on a small Pi
PIN_FAILS = {}                    # address -> times of wrong PINs
# Re-entrant: save_settings and save_profiles take it themselves, and run inside it when a profile
# switches. Before, save_settings read and wrote profiles.json under a lock of its own, beside a
# switch or an edit under this one, and either could write over the other.
PROFILE_LOCK = threading.RLock()


def load_profiles():
    try:
        data = json.loads(PROFILES_FILE.read_text())
        items = [p for p in data.get("list", []) if isinstance(p, dict) and re.fullmatch(r"main|p[0-9a-f]{8}", str(p.get("id")))]
    except (OSError, ValueError, AttributeError):
        data, items = {}, []
    if not any(p["id"] == "main" for p in items):
        items.insert(0, {"id": "main", "name": "", "pin": None, "created": 0})
    active = data.get("active") if any(p["id"] == data.get("active") for p in items) else "main"
    return {"active": active, "list": items}


def save_profiles(data):
    with PROFILE_LOCK:
        write_atomic(PROFILES_FILE, json.dumps(data, ensure_ascii=False, indent=1),
                     mode=0o600)                  # the PIN hashes stay with the service


# Edit mode keeps corrected wording here, in the writable data folder, the way an app keeps content
# apart from its code. The code file stays fixed, so a system update never wipes an edit, and the
# service (which runs with the rest of the disk read-only) can still save it.
TEXT_OVERRIDE_LOCK = threading.Lock()
_PLACEHOLDER_RE = re.compile(r"\{[a-zA-Z_][a-zA-Z0-9_]*\}")


def _read_overrides(path):
    try:
        d = json.loads(path.read_text())
    except (OSError, ValueError):
        return {"en": {}, "he": {}}
    if not isinstance(d, dict):
        return {"en": {}, "he": {}}                     # a file that is not an object: no edits, the page still draws
    return {"en": dict(d.get("en") or {}), "he": dict(d.get("he") or {})}


def load_overrides():
    """{"en": {...}, "he": {...}}: for each English source text, the wording that replaces it.

    Two layers. What came with the code is the ground; what this machine edited sits on top,
    line by line rather than file by file, so editing one sentence here does not throw away
    the rest of what the release shipped."""
    out = _read_overrides(TEXT_DEFAULTS_FILE)
    here = _read_overrides(TEXT_OVERRIDES_FILE)
    for lang in ("en", "he"):
        # this machine's edits go through the cleaner again on the way in: wording saved by a version
        # before the cleaner was made safe could still carry a tag it now refuses
        out[lang].update({k: clean_html(v) if isinstance(v, str) else v for k, v in here[lang].items()
                          if not retired_wording(v)})
    return out


# Wording an edit saved on a machine may still carry after the page itself changed: such an edit is not applied.
# An add-on may fill it (setup in its engine.py).
RETIRED_WORDING = ()


def retired_wording(v):
    return isinstance(v, str) and any(w in v for w in RETIRED_WORDING)


import html as htmlmod


# Edited wording is real HTML, because editing is how the page is laid out. What it may
# not carry is anything that runs: the text is written once and then drawn on every screen
# from then on, so a script saved here would outlive the editing session and follow every
# visitor. Everything that shapes and styles is kept; everything that executes is dropped.
EDIT_TAGS = {
    "a", "abbr", "b", "big", "blockquote", "br", "caption", "center", "cite", "code", "col",
    "colgroup", "dd", "details", "div", "dl", "dt", "em", "figcaption", "figure", "h1", "h2",
    "h3", "h4", "h5", "h6", "hr", "i", "img", "kbd", "li", "mark", "ol", "p", "pre", "q", "s",
    "samp", "section", "small", "span", "strong", "sub", "summary", "sup", "table", "tbody",
    "td", "tfoot", "th", "thead", "tr", "u", "ul", "wbr",
}
EDIT_ATTRS = {"class", "style", "id", "title", "dir", "lang", "align", "colspan", "rowspan",
              "width", "height", "alt", "src", "href", "target", "rel", "data-tkey"}
# no bare < inside a tag: a tag that never closes stops at the next one instead of reading on to
# the end of the text, which made the cleaning quadratic (80 KB of "<a x " took half a minute)
_TAG_RE = re.compile(r"<(/?)([A-Za-z][A-Za-z0-9]*)((?:[^<>\"']|\"[^\"]*\"|'[^']*')*?)(/?)\s*>")
_DROP_BLOCKS = ("script", "style", "iframe", "object", "embed", "svg", "math", "template", "noscript")
_BLOCK_END = {n: re.compile(r"<\s*/\s*" + n + r"\s*>", re.I) for n in _DROP_BLOCKS}
_ATTR_RE = re.compile(r"""([A-Za-z_:][-\w:.]*)\s*=\s*("[^"]*"|'[^']*'|[^\s"'>]+)""")
_URL_ATTRS = ("src", "href")


def _safe_url(value):
    """Only a plain address. javascript: runs, and a data: address can carry a whole page."""
    got = value.strip().replace("\x00", "")
    # A browser drops tabs and line breaks anywhere in an address, and control characters and
    # spaces at its start, before it reads the scheme: "java<tab>script:" runs as javascript:.
    # The check reads the address the same way.
    seen = re.sub(r"^[\x00-\x20]+", "", re.sub(r"[\t\n\r]", "", got))
    if re.match(r"^(javascript|vbscript|data|file)\s*:", seen, re.I):
        return None
    return got


def clean_html(raw):
    """Keeps the shape and the styling, drops anything that can execute: script and style
    blocks with their contents, every tag that is not in the list, every on... handler, and
    addresses that are really code.

    One pass from left to right. A < that does not open a whole tag the list allows is written
    as &lt;, so a tag the reading cannot make out (an unclosed quote: <img src=x onerror=f() '>)
    is shown as text and never reaches the browser as a tag it would read its own way. A comment
    is dropped, and one that never closes is text as well."""
    text, out, i, n = str(raw), [], 0, len(str(raw))
    no_end = set()                         # blocks with no closing tag after some point: none later either

    def one_tag(m):
        closing, name, attrs, selfclose = m.group(1), m.group(2).lower(), m.group(3), m.group(4)
        if name not in EDIT_TAGS:
            return ""
        if closing:
            return f"</{name}>"
        kept = []
        for attr in _ATTR_RE.finditer(attrs or ""):
            key = attr.group(1).lower()
            val = attr.group(2).strip("\"'")
            if key.startswith("on") or key not in EDIT_ATTRS:
                continue
            if key in _URL_ATTRS:
                val = _safe_url(val)
                if val is None:
                    continue
            kept.append(f'{key}="{htmlmod.escape(val, quote=True)}"')
        return f"<{name}{(' ' + ' '.join(kept)) if kept else ''}{'/' if selfclose else ''}>"

    while i < n:
        j = text.find("<", i)
        if j < 0:
            out.append(text[i:])
            break
        out.append(text[i:j])
        if text.startswith("<!--", j):
            k = text.find("-->", j + 4) if "<!--" not in no_end else -1
            if k < 0:
                no_end.add("<!--")
            else:
                i = k + 3                  # a comment: gone, with whatever is inside it
                continue
            out.append("&lt;")
            i = j + 1
            continue
        m = _TAG_RE.match(text, j)
        if m is None:
            out.append("&lt;")             # not a tag that can be read: text
            i = j + 1
            continue
        name = m.group(2).lower()
        i = m.end()
        if name in _BLOCK_END:
            if not m.group(1) and name not in no_end:
                end = _BLOCK_END[name].search(text, i)
                if end is None:
                    no_end.add(name)
                else:
                    i = end.end()          # the block and everything in it
            continue                       # the tag itself is never kept
        out.append(one_tag(m))
    return "".join(out)


def save_override(lang, key, value):
    """Sets one piece of wording, or clears it back to the built-in text. Returns None, or a reason."""
    if lang not in ("en", "he"):
        return "bad language"
    key, value = str(key), str(value)
    if not key.strip() or len(key) > 2000 or len(value) > 400000:
        return "bad text"
    # {word} markers only matter for the built-in strings keyed by their English text; a block
    # keyed by its data-tkey (e.g. "content.about.p1") is free HTML and carries no such markers.
    if _PLACEHOLDER_RE.search(key) and set(_PLACEHOLDER_RE.findall(key)) != set(_PLACEHOLDER_RE.findall(value)):
        return "the {word} markers have to stay, exactly as they are"
    value = clean_html(value)
    with TEXT_OVERRIDE_LOCK:
        d = load_overrides()
        if not value.strip() or value == key:
            d[lang].pop(key, None)
        else:
            d[lang][key] = value
        write_atomic(TEXT_OVERRIDES_FILE, json.dumps(d, ensure_ascii=False, indent=1))
    return None


# Images placed on the screen from edit mode: kept in the writable data folder, never in the code,
# and named by their content hash so the same picture is stored once and can be cached forever.
MEDIA_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".gif": "image/gif",
               ".webp": "image/webp"}
MEDIA_MAX = 3 * 1024 * 1024


def _image_kind(raw):
    """The file extension for the picture in these bytes, or None if it is not an image we accept."""
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if raw[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if raw[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return ".webp"
    # SVG is not accepted: it can carry script, and it is served from the same origin as the screen
    return None


def save_media(name, raw):
    """Stores one uploaded image and returns the path the page loads it from. Raises ValueError on a bad file."""
    if not raw:
        raise ValueError(tr("The file is empty"))
    if len(raw) > MEDIA_MAX:
        raise ValueError(tr("The image is larger than {n} MB", n=MEDIA_MAX // (1024 * 1024)))
    ext = _image_kind(raw)
    if ext is None:
        raise ValueError(tr("Only PNG, JPEG, GIF or WebP images can be used"))
    import hashlib
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    fname = hashlib.sha256(raw).hexdigest()[:16] + ext
    dest = MEDIA_DIR / fname
    if not dest.exists():
        tmp = dest.with_suffix(ext + ".tmp")
        tmp.write_bytes(raw)
        tmp.replace(dest)
    return "/media/" + fname


def active_profile():
    return load_profiles()["active"]


# The lesson's own thread keeps the profile the lesson started for: its progress, history and what
# was learned about the player are saved there, even if the profile at the piano changes meanwhile
_PIN = threading.local()


def profile_dir(pid=None):
    pid = pid or getattr(_PIN, "pid", None) or active_profile()
    return DATA_DIR if pid == "main" else DATA_DIR / "profiles" / pid


def progress_file():
    return profile_dir() / "lessons.json"


def learner_file():
    return profile_dir() / "learner.json"          # what piano_learner.py learned about this player


def load_learner():
    try:
        data = json.loads(learner_file().read_text())
        if isinstance(data, dict) and isinstance(data.get("skills"), dict):
            return data
    except (OSError, ValueError):
        pass
    return {"skills": {}}


def save_learner(data):
    f = learner_file()
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(f, json.dumps(data, indent=1))
    except OSError as e:
        log(f"What was learned about the player was not saved: {e}")


def forget_learner(song):
    """A song that starts over, or is deleted, loses what learner.json kept of its parts: their
    showings ("song#3") and its tricky steps by their place in the song. Otherwise a song reset, or
    uploaded again under the same name, drilled the steps of the old one. The steps kept by their
    two notes ("0>4+4") belong to every song and stay."""
    key = _song_norm(song)
    mine = lambda pid: isinstance(pid, str) and "#" in pid and _song_norm(pid.rsplit("#", 1)[0]) == key
    brain = load_learner()
    rows = brain.get("reviews") if isinstance(brain.get("reviews"), list) else []
    steps = brain.get("transitions") if isinstance(brain.get("transitions"), dict) else {}
    kept_rows = [r for r in rows if not (isinstance(r, list) and r and mine(r[0]))]
    gone_steps = [k for k in steps if mine(k)]
    if len(kept_rows) == len(rows) and not gone_steps:
        return
    if "reviews" in brain:
        brain["reviews"] = kept_rows
    for k in gone_steps:
        del steps[k]
    save_learner(brain)


def history_file():
    return profile_dir() / "history.json"          # one line per lesson: when, how long, what came of it


def rec_dir():
    return profile_dir() / "recordings"            # every lesson, recorded as it was played


def settings_file():
    return profile_dir() / "settings.json"


# ---- the ghost run: the previous full run of a song, raced on the device's screen
# Kept per song and per kind of run (on your own, with the band): the times of the right keys
# from the first one, of the last run that reached the end. A shorter run of the same song
# races the beginning of a longer one, since a song's first notes are always the same.
def ghost_file():
    return profile_dir() / "ghosts.json"


def load_ghosts():
    try:
        data = json.loads(ghost_file().read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def load_ghost(song, band, n):
    """The times (seconds from the first right key) of notes 0..n-1, or None."""
    g = load_ghosts().get(f"{song}|{'band' if band else 'alone'}")
    if not isinstance(g, dict) or not isinstance(g.get("t"), list) or len(g["t"]) < n or n < 2:
        return None
    return [float(x) for x in g["t"][:n]]


def save_ghost(song, band, times):
    data = load_ghosts()
    data[f"{song}|{'band' if band else 'alone'}"] = {"t": [round(x, 3) for x in times], "at": int(time.time())}
    f = ghost_file()
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(f, json.dumps(data))
    except OSError as e:
        log(f"The ghost run was not saved: {e}")


def forget_ghost(song):
    data = load_ghosts()
    gone = [k for k in data if k.split("|")[0] == song]
    if gone:
        for k in gone:
            data.pop(k)
        try:
            write_atomic(ghost_file(), json.dumps(data))      # whole or not at all, as save_ghost writes it
        except OSError as e:
            log(f"The ghost run of {song} was not cleared: {e}")


_ghost_id = 0


def same_key(key, note):
    """Whether a pressed key is the note the lesson waits for.

    On Armonico Pi the keys are one octave that stays put in a lesson, and the note counts by its name. The one
    exception is C, which has two keys there: key 1 and the high C (key 13) are not the same sound, so the lesson
    waits for the one it placed the note on. A note placed past
    the keys is waited for on the key it is played on (key_at). A full keyboard is judged on the exact key.
    """
    if key is None or note is None:
        return False
    if not IS_DEVICE:
        return key == note
    if key % 12 != note % 12:
        return False
    if note % 12:
        return True
    lo = 12 * (DEVICE_FIT_OCTAVE + 1)
    if lo <= key <= lo + 12:
        return key == key_at(note)
    return True                       # a C off the 13 keys (a USB keyboard): by its name, as before


def ghost_position(times, elapsed):
    """How many notes the ghost had played this long after its first one."""
    return sum(1 for t in times if t <= elapsed)


def pin_hash(pin, salt=None):
    import hashlib, secrets
    salt = salt or secrets.token_hex(16)
    return {"salt": salt, "hash": hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt), PIN_ITER).hex()}


def pin_ok(profile, pin):
    import hmac
    saved = profile.get("pin")
    if not saved:
        return True
    return isinstance(pin, str) and hmac.compare_digest(pin_hash(pin, saved["salt"])["hash"], saved["hash"])


def valid_name(name):
    # text only: true, 1.5 or a list sent as a name became "True" and "1.5". The direction
    # overrides go too (U+202A-202E, U+2066-2069): a name could otherwise show as another name
    if not isinstance(name, str):
        return None
    name = re.sub(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]", "", name).strip()
    return name[:24] if name else None


def valid_pin(pin):
    return isinstance(pin, str) and re.fullmatch(r"\d{4,8}", pin) is not None


def switch_profile(prof, target):
    """Makes target the profile at the piano. Called with PROFILE_LOCK held."""
    by_id = {p["id"]: p for p in prof["list"]}
    by_id[prof["active"]]["lang"] = load_settings()["lang"]   # the one leaving keeps its language
    prof["active"] = target["id"]
    save_profiles(prof)
    lang = target.get("lang")                                  # the profile's own language comes back with it
    if lang in LANGS and lang != load_settings()["lang"]:
        save_settings(dict(load_settings(), lang=lang))
    log(f"Profile: {target.get('name') or 'main'}")


def profile_label(p):
    return p.get("name") or tr("Main")


DELETED_DIR = DATA_DIR / "deleted-profiles"     # a copy of each deleted profile, made before it goes


def archive_profile(profile):
    """A backup of one profile before it is deleted, in the same format as the lesson screen's backup, so
    its Restore makes the profile again (restore_into). Written beside, checked by reading it back, then
    moved into place. Returns the path. Raises OSError or ValueError when the copy could not be made, and
    then nothing is deleted."""
    data = backup_zip(profile["id"])
    restore_inspect(data)                          # the same check a restore runs: it raises when it fails
    DELETED_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    stem = re.sub(r"[^\w.-]+", "-", profile.get("name") or profile["id"]).strip("-") or profile["id"]
    when = time.strftime("%Y-%m-%d-%H%M")
    target, k = DELETED_DIR / f"armonico-backup-{stem}-{when}.zip", 2
    while target.exists():
        target, k = DELETED_DIR / f"armonico-backup-{stem}-{when}-{k}.zip", k + 1
    write_atomic_bytes(target, data)
    if target.read_bytes() != data:
        target.unlink(missing_ok=True)
        raise OSError("the copy did not read back the same")
    return target


def write_atomic_bytes(path, data):
    tmp = path.with_name("." + path.name + ".part")
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def profiles_public():
    data = load_profiles()
    return {"active": data["active"],
            "list": [{"id": p["id"], "name": p.get("name", ""), "locked": bool(p.get("pin"))} for p in data["list"]]}


# ---------- every part of a song keeps its own record ----------
# No clock and no daily allowance: the player decides when to play and how much. Every lesson
# brings the pace's number of new parts, and another lesson can start right after it. A part
# is reviewed from memory at the start of each lesson until its count of clean showings in a row
# reaches 3, the lesson it was learned in being the first of them; a slip sends the count back to
# 0, so the part keeps coming back until it holds.
STEADY_STREAK = 3                          # clean showings in a row until a part counts as steady
DRILL_AFTER_RUN = 2                        # parts practiced again after a run, the first that slipped
DRILLS_MAX = 3                             # tricky steps drilled alone in one lesson, at most
END_RUN_PAUSE = 1.5                        # after the last full run of a lesson, with a message on the screen
# Armonico Pi: the run that opens a lesson is one, on your own, of the last parts learned only; the run
# with the band is at the end, as a reward. Two runs from the first note opened every lesson: in a long song,
# hundreds of notes before anything new came
OPEN_PARTS = 3
BEFORE_BAND_RUN = 2                        # shorter: the same song twice in a row wants little wait
SPEED_MIN, SPEED_MAX, SPEED_STEP = 40, 100, 5


def new_part(now, adj=0):
    return {"streak": 1, "attempts": 1, "errors": 0, "first": now, "last": now, "adj": adj}


def schedule(part, clean, now):
    """Keeps the count of one part after a review from memory."""
    part["attempts"] = part.get("attempts", 0) + 1
    part["last"] = now
    if clean:
        part["streak"] = part.get("streak", 0) + 1
    else:
        part["streak"] = 0
        part["errors"] = part.get("errors", 0) + 1


def needs_review(part):
    return part.get("streak", 0) < STEADY_STREAK


def part_state(part):
    """What the screen shows: "settling" until a part's count of clean showings reaches 3, then "steady"."""
    return "settling" if needs_review(part) else "steady"


def base_speed(settings):
    """The speed a lesson starts from. With the tempo adapting, the pace chooses it; with it
    off, the slider's fixed speed is used for everything."""
    return PACE_SPEED[settings["pace"]] if settings["auto_tempo"] else settings["speed"]


def clamp_speed(sp):
    return max(SPEED_MIN, min(SPEED_MAX, int(sp)))


def ensure_parts(rec, total, speed, now):
    """Songs learned before the schedule existed: every learned part is due once, then goes on.

    Parts saved before the pace chose the speed kept an absolute speed that started from the
    slider. What they learned is the distance from that start, so it becomes their offset."""
    if "parts" not in rec:
        learned = min(int(rec.get("learned", 0)), total)
        when = rec.get("last") or now
        rec["parts"] = {str(k): {"streak": 1, "attempts": 1, "errors": 0, "first": when, "last": when, "adj": 0}
                        for k in range(learned)}
    for part in rec["parts"].values():
        if "adj" not in part:
            old = part.pop("speed", speed)
            part["adj"] = int(old) - speed if isinstance(old, (int, float)) else 0
        part.pop("speed", None)
        if "due" in part:                  # saved while the parts had a clock: a long gap meant it held
            if part.get("stage") == "review" and part.get("interval", 0) >= 7:
                part["streak"] = max(part.get("streak", 0), STEADY_STREAK)
            for key in ("stage", "step", "due", "interval"):
                part.pop(key, None)
    return rec["parts"]


def song_plan(rec, total, settings, now):
    """What a lesson of this song does now: the new parts, and the parts not steady yet.
    A lesson can start right after another one. The number of new parts starts from the pace and
    follows the memory of the parts already learned (piano_learner.new_count): one fewer while
    parts are fading, one more when all of them hold well."""
    parts = ensure_parts(rec, total, settings["speed"], now)
    known = sorted(int(k) for k in parts if int(k) < total)
    allowed, why = learner.new_count(PACES[settings["pace"]], parts, known, now)
    nxt = known[-1] + 1 if known else 0
    due = [k for k in known if needs_review(parts[str(k)])]
    new = list(range(nxt, min(nxt + allowed, total)))
    states = {"settling": 0, "steady": 0}
    for k in known:
        states[part_state(parts[str(k)])] += 1
    return {"known": known, "due": due, "new": new, "states": states,
            "new_left": allowed, "new_why": why if new else None}


def load_progress():
    try:
        data = json.loads(progress_file().read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}      # a list here broke the songs' list and every lesson


def save_progress(data):
    f = progress_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(f, json.dumps(data, ensure_ascii=False, indent=1))


# =========================
# Engine
# =========================
class Engine:
    def __init__(self):
        self.cmds = queue.Queue()
        self.stop_event = threading.Event()
        self.chat = None
        self.inp = self.out = None
        self.amidi = None
        self.raw = None           # file descriptor of the raw MIDI output
        self.raw_warned = False
        self.last_key_time = 0
        self.rhythm = None
        self.starts = None
        self.band = None
        self.band_level = BAND_LEVEL
        self.touch = PLAYER_START
        self.speed = SPEED
        self.found = []
        self.unplugged = threading.Event()   # set by the watchdog while the piano is gone
        self.piano_online = False  # MIDI_TRANSPORT=mqtt: <root>/status says "online"
        self.hands = None         # which hand and finger plays each note, from piano_hands.py
        self.mistakes = {}        # piece title -> mistakes in this lesson, for the summary
        self.piece = None         # what a mistake is counted under, when the title is not it
        self.auto_tempo = True    # from the settings, per lesson
        self.count_beats = COUNT_IN          # no clicks (the Armonico Pi's own choice in its settings), and the rounds by the help
        self.steps = LESSON_STEP_NAMES
        self.trace_skip = 0          # notes at the head of a round that belong to the part before (a join)
        self.ear = dict(EAR_DEFAULTS)
        self.run_detail = None    # rhythm and hesitations of the last full run
        self.run_slips = []       # notes of the last full run that came out wrong or were skipped
        self.run_reached = 0      # how far that run got, so an abandoned tail is not judged
        self.run_held = None      # its speed, percent of the file, for the pace model
        self.run_wrong = {}       # its notes where a wrong key came, and how many
        self.run_skipped = set()  # its notes passed over to the next one
        self.run_named = []       # its notes that had to be named
        self.run_hits = []        # (index in the song, time) of its right keys
        self.trace = None         # while a lesson wants it, what answer() saw: rounds, hits, misses
        self.last_round = None    # what the last round from memory came to: True, "fixed" or False
        self.outcomes = []        # every round of the lesson, True when it had a mistake
        self.ghost_song = None    # the song of the lesson running, for its ghost runs

        self.mq = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"piano-game-{os.getpid()}-{os.urandom(3).hex()}")
        if MQTT_USER:
            self.mq.username_pw_set(MQTT_USER, MQTT_PASS)
        self.mq.on_connect = self.on_connect
        self.mq.on_message = self.on_message
        # each message goes out at once (TCP_NODELAY): without it a second small message within 40 ms of
        # the first waits for the first's answer (the 8-hour load test of 28% of the keys took 40 to 50 ms
        # to the bridge, 53% of those played less than half a second after another, and almost none in between)
        self.mq.on_socket_open = lambda cl, u, sock: _mqtt_nodelay(sock)

    # ---------- MQTT ----------
    def on_connect(self, client, userdata, flags, rc, props=None):
        client.subscribe(TOPICS + "/game/cmd")
        client.subscribe(TOPICS + "/game/event")
        client.subscribe(TOPICS + "/notes")         # every key pressed, for the live screen
        client.subscribe(TOPICS + "/pedal")         # the sustain pedal, shown on the screen
        if MIDI_MQTT:
            client.subscribe(TOPIC_MIDI_IN)         # the keyboard itself, from the program that owns it
            client.subscribe(TOPICS + "/status")    # retained: whether the keyboard is there
        client.publish(TOPICS + "/lang", load_settings()["lang"], retain=True)   # Home Assistant answers in it
        self.publish_profile()
        self.status("idle")

    def on_message(self, client, userdata, msg):
        # paho runs this on its network thread and re-raises what escapes it out of the loop,
        # which ends that thread: one bad message would leave the engine deaf until a restart
        try:
            self._on_message(client, userdata, msg)
        except Exception as e:
            log(f"MQTT: a message on {getattr(msg, 'topic', '?')} failed: {e!r}")

    def _on_message(self, client, userdata, msg):
        if MIDI_MQTT and msg.topic == TOPIC_MIDI_IN:
            MqttInput.feed(msg.payload)
            return
        if MIDI_MQTT and msg.topic == TOPICS + "/status":
            self.piano_online = msg.payload.decode("utf-8", "replace").strip() == "online"
            return
        if msg.topic == TOPICS + "/game/event":
            self.keyboard_event(msg)
            return
        if msg.topic == TOPICS + "/pedal":
            ui(pedal=msg.payload.decode("utf-8", "replace").strip() in ("down", "hold"))
            return
        if msg.topic == TOPICS + "/notes":
            try:
                live_press(int(msg.payload))
            except ValueError:
                pass
            return
        parts = msg.payload.decode("utf-8", "replace").split("|", 2)
        action = parts[0].strip()
        chat = parts[1].strip() if len(parts) > 1 else ""
        args = parts[2].strip() if len(parts) > 2 else ""
        if action == "lessonstop":
            busy = lesson_busy()
            self.stop_lesson()         # handled right away, even in the middle of a lesson
            if busy:
                self.reply(tr("⏹ Stopping the lesson..."), chat)
            else:
                self.reply(tr("ℹ️ No lesson is running"), chat)
            return
        if action in GUARDED_ACTIONS and not admin_ok(args, action):
            log(f"MQTT: {action} refused, no valid secret")
            self.reply(tr("🚫 That command needs the admin secret from the settings file"), chat)
            return
        if action in GUARDED_ACTIONS:
            args = strip_admin(args)
        if action == "textexport":
            # data, not a message: as it is (no Telegram marks, which broke the JSON in Hebrew),
            # and not on the lesson screens
            self.reply(json.dumps(_read_overrides(TEXT_OVERRIDES_FILE),
                                  ensure_ascii=False, indent=1), chat, raw=True)
            return
        if action == "code":
            what = args.strip().lower()
            if what == "off":
                set_code_on(False)
                self.reply(tr("🔓 The screens are no longer asked for a code. Everyone on the network can use the piano"), chat)
            elif what == "on":
                set_code_on(True)
                self.reply(tr("🔒 The screens are asked for a code again: {code}", code=screen_code()), chat)
            elif what == "new":
                self.reply(tr("🔑 A new code was drawn: {code}\nThe screens already signed in stay in", code=screen_code(fresh=True)), chat)
            elif code_on():
                self.reply(tr("🔑 Lesson screen code: {code}\nEnter it once on each screen, it is remembered there",
                              code=screen_code()), chat)
            else:
                self.reply(tr("🔓 The lesson screen has no code. Turn it on with: code on"), chat)
            return
        if action == "editmode":
            if args == "off":
                EDIT_FLAG.unlink(missing_ok=True)
            else:
                EDIT_FLAG.parent.mkdir(parents=True, exist_ok=True)
                EDIT_FLAG.touch()
            self.reply(tr("Editing is on, reload the screen" if EDIT_FLAG.exists()
                          else "Editing is off, reload the screen"), chat)
            return
        if any(piano_addons.call(ADDONS, "command", self, action, args, chat, log=log)):
            return                     # an add-on's own command (its GUARDED ones passed the secret above)
        if action == "profile":
            self.profile_cmd(chat, args)
            return
        if action == "lesson" and not claim_lesson():      # running, or already queued or starting
            self.reply(tr("ℹ️ A lesson is already running. To stop it: /lessonstop"), chat)
            return
        self.cmds.put((action, chat, args))

    def stop_lesson(self):
        """A stop, also for a lesson still queued or starting: that one then does not start.
        The cancel is set before the stop, so a lesson that clears the stop as it starts still sees it."""
        if LESSON_PENDING.is_set():
            LESSON_CANCEL.set()
        self.stop_event.set()

    def profile_cmd(self, chat, args):
        """/pianoprofile lists the profiles; /pianoprofile <name> switches to one without a PIN.
        A PIN is never typed into a chat, so a locked profile is chosen on the screen."""
        with PROFILE_LOCK:
            prof = load_profiles()
            if not args:
                lines = [tr("👥 Profiles:")]
                for p in prof["list"]:
                    mark = "▶" if p["id"] == prof["active"] else "•"
                    lines.append(f"{mark} {profile_label(p)}" + (" 🔒" if p.get("pin") else ""))
                lines.append(tr("To switch: /pianoprofile <name>"))
                self.reply("\n".join(lines), chat)
                return
            want = args.strip().lower()
            target = next((p for p in prof["list"] if profile_label(p).lower() == want
                           or (p["id"] == "main" and want in ("main", "ראשי"))), None)
            if target is None:
                self.reply(tr("❓ No profile named {name}. The list: /pianoprofile", name=args.strip()), chat)
                return
            if target["id"] == prof["active"]:
                self.reply(tr("ℹ️ {name} is already at the piano", name=profile_label(target)), chat)
                return
            if lesson_busy() or REPLAY.thread is not None and REPLAY.thread.is_alive():
                self.reply(tr("ℹ️ Not while a lesson or a replay is playing"), chat)
                return
            if target.get("pin"):
                self.reply(tr("🔒 {name} has a PIN: switch on the lesson screen", name=profile_label(target)), chat)
                return
            switch_profile(prof, target)
        self.publish_profile()
        self.reply(tr("👋 {name} is at the piano now", name=profile_label(target)), chat)

    def keyboard_event(self, msg):
        """The bridge's own view of the USB link: connected or disconnected.

        It notices a cut from the key listener side, often before the watchdog here does,
        so a lesson stops at once. A retained message is only the last known state from
        before this engine started, not an event, and is ignored: taking an old
        "disconnected" at start would block every lesson until the next reconnect.
        """
        if msg.retain:
            return
        event = msg.payload.decode("utf-8", "replace").strip()
        if event == "disconnected":
            self.unplugged.set()
            self.stop_event.set()           # wakes any wait at once
            ui(piano=False)
            log("🔴 The bridge reports the keyboard disconnected")
        elif event == "connected":
            self.unplugged.clear()
            ui(piano=True)
            log("🟢 The bridge reports the keyboard connected")

    def pub(self, topic, msg, retain=False):
        if IS_DEVICE and topic in (TOPICS + "/game/keymap", TOPICS + "/device/octave/set"):
            # to the device's keys on this machine too (armonico_pi.py, control_local), so a lesson's keys' map and
            # a move of the octave reach them with the broker away; the daemon takes each once
            try:
                import socket
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                    sock.sendto(f"T\t{topic}\t{msg}".encode(), ("127.0.0.1", DEVICE_TOUCH_PORT))
            except OSError:
                pass
        info = self.mq.publish(topic, msg, qos=1, retain=retain)
        if info.rc != mqtt.MQTT_ERR_SUCCESS:
            log(f"MQTT publish failed on {topic}: rc={info.rc}")

    def publish_profile(self):
        """Who is at the piano, their language and their day, for Home Assistant."""
        prof = load_profiles()
        me = next(p for p in prof["list"] if p["id"] == prof["active"])
        self.pub(TOPICS + "/profile", me.get("name") or "main", retain=True)
        self.pub(TOPICS + "/lang", load_settings()["lang"], retain=True)
        self.publish_practice()

    def publish_practice(self):
        """Today's practice for Home Assistant's reminder. Retained, so a restart of either side keeps it."""
        try:
            self.pub(TOPICS + "/practice", json.dumps(practice_state()), retain=True)
        except Exception as e:
            log(f"The practice state was not published: {e}")

    def practice_clock(self):
        """Parts come due as time passes, and a new day starts at midnight: published every 10 minutes."""
        while True:
            time.sleep(600)
            if not FLAG_GAME.exists():
                self.publish_practice()

    def reply(self, text, chat=None, raw=False):
        chat = chat or self.chat
        if not raw:
            text = piano_topics.commands_in(text)    # /pianocode is /devicecode on the Armonico Pi
        if chat:
            self.pub(TOPICS + "/shortcut/reply", f"{chat}|{text if raw or load_settings()['lang'] != 'he' else telegram(text)}")
        if raw:
            return
        with UI_LOCK:
            UI["notice"] = [UI["notice"][0] + 1, text]      # the screen shows it too

    def lesson_refused(self, text):
        """A lesson that did not start, said where it was asked (Telegram, the lesson page) and on the topic the device's
        screen and the load test follow. A song whose width was not worked out yet passed /lesson's quick
        check (lesson_refusal) and was turned away here: only Telegram heard it, the screen said "no response" after 8
        seconds and the load test waited 2 minutes (a Vivaldi movement, twice in one run)."""
        self.reply(text)
        plain = re.sub(r"^[^\w(]+", "", piano_topics.commands_in(text)).strip()
        self.pub(TOPICS + "/lesson/refused", plain or text)

    def status(self, state, song=None):
        self.pub(TOPICS + "/game/status", state, retain=True)
        if song is not None:
            self.pub(TOPICS + "/game/song", song, retain=True)
        elif state == "idle":
            self.pub(TOPICS + "/game/song", "", retain=True)     # no stale song after a lesson
        if state != "lesson":
            self.stage("")
            if IS_DEVICE:                 # also after a restart that left a lesson's map retained
                self._keymap = None
                global LESSON_FOLD
                LESSON_FOLD = None
                self.pub(TOPICS + "/game/keymap", "", retain=True)

    def keymap(self, song):
        """Armonico Pi: what each of the 13 keys sounds in this lesson, for a tune of white keys
        placed white key for white key (relative_keymap), so it is heard at its own height and in its own key;
        empty for any other tune, whose keys sound as they are."""
        try:
            raw = load_song(song, fit=False)[1]
        except Exception as e:
            log(f"Keys' map: {e}")
            raw = None
        km = relative_keymap(list(raw)) if raw else None
        self._keymap = km
        global LESSON_FOLD
        LESSON_FOLD = None
        if km:
            placed = fit_relative(list(raw))[1]
            LESSON_FOLD = (placed, [(t - km[p - 60]) // 12 for t, p in zip(raw, placed)])
        self.pub(TOPICS + "/game/keymap", " ".join(str(n) for n in km) if km else "", retain=True)

    def stage(self, name):
        """Where a lesson is, for the status screen: review, new or together, empty
        outside a lesson. A drill keeps the stage before it, as on the lesson screen."""
        if getattr(self, "_stage", None) != name:
            self._stage = name
            self.pub(TOPICS + "/game/stage", name, retain=True)

    # ---------- MIDI ----------
    def amidi_device(self):
        """The raw MIDI device of the piano, e.g. hw:0,0,0, straight from amidi -l."""
        if MIDI_MQTT:
            return "mqtt"            # a marker only: every write goes to <root>/midi/out
        if AMIDI_DEVICE:
            return AMIDI_DEVICE
        if not shutil.which("amidi"):
            return None
        try:
            out = subprocess.run(["amidi", "-l"], capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            return None
        for line in out.splitlines():
            parts = line.split()
            if PIANO_NAME and len(parts) >= 2 and parts[0] in ("IO", "O") and PIANO_NAME in line:
                return parts[1]
        return None

    def open_ports(self):
        if MIDI_MQTT:
            if not self.piano_present():
                log("The keyboard is not connected (" + TOPICS + "/status)")
                return False
            # amidi holds the marker so every check that asks "is there an output" says yes
            self.inp, self.out, self.amidi = MqttInput(), None, "mqtt"
            log(f"Ports: input {TOPIC_MIDI_IN} | output {TOPIC_MIDI_OUT}")
            self.piano_voice()
            return True
        ins = [n for n in mido.get_input_names() if PIANO_NAME in n] if PIANO_NAME else []
        if not ins:
            log("The keyboard is not on the ALSA sequencer")
            return False
        self.inp = mido.open_input(ins[0])

        self.out = None
        self.amidi = None
        if OUT_BACKEND in ("auto", "rtmidi"):
            outs = [n for n in mido.get_output_names() if PIANO_NAME in n]
            if outs:
                self.out = mido.open_output(outs[0])
                time.sleep(PORT_WARMUP)   # without this the first notes go out before ALSA subscribes
        if OUT_BACKEND in ("auto", "amidi") and self.out is None:
            self.amidi = self.amidi_device()
            self.raw = self.open_raw(self.amidi)
        if self.out is None and self.amidi is None:
            # The sequencer sees the keyboard (the input opened), so the raw MIDI device is what is missing:
            # no /dev/snd/midiC*D* node (a container that was not given it), or no right to open it
            self.port_problem = "output"
            log("No output port found for the keyboard: the ALSA sequencer lists it, but amidi -l does not "
                "list it for this user (no /dev/snd/midiC*D* node, or no permission to it)")
            self.close_ports()
            return False
        log(f"Ports: input {ins[0]} | output {'rtmidi' if self.out else 'amidi ' + self.amidi}")
        self.piano_voice()
        return True

    def piano_voice(self):
        """Puts channel 1 back on the piano voice.

        Channel 1 is the one the instrument's own keys play on, and the one demos and hints
        use. A song file that sets its melody track to strings or an organ would otherwise
        leave that voice on the keyboard, in the lesson and after it.
        """
        data = bytes([0xB0, 0, 0, 0xB0, 32, 0, 0xC0, MELODY_PROGRAM])
        if self.out is not None:
            for i in range(0, len(data), 3):
                msg = mido.Message.from_bytes(list(data[i:i + 3]))
                self.out.send(msg)
        else:
            self.send_raw(data)

    def open_raw(self, device):
        """Opens the piano's raw MIDI output once for the whole lesson, without blocking.

        amidi starts a new process for every message, which is fine for a click and far too
        slow for a band. Writing to the device file is what amidi does inside, only kept open.
        O_NONBLOCK means a stuck USB link drops a message instead of freezing the lesson,
        so the stop command and the control keys always keep working.
        """
        m = re.match(r"hw:(\d+),(\d+)", device or "")
        if not m:
            return None
        path = f"/dev/snd/midiC{m.group(1)}D{m.group(2)}"
        try:
            return os.open(path, os.O_WRONLY | os.O_NONBLOCK)
        except OSError as e:
            log(f"Direct output did not open ({path}): {e}, falling back to amidi")
            return None

    def send_raw(self, data):
        """Raw MIDI bytes to the piano. Never waits."""
        if MIDI_MQTT:
            mqtt_midi_out(data)
            return
        if self.raw is not None:
            try:
                os.write(self.raw, data)
                return
            except (BlockingIOError, OSError) as e:
                if not self.raw_warned:
                    self.raw_warned = True
                    log(f"The keyboard is not taking data right now ({e}), messages are dropped instead of waiting")
                return
        if self.amidi:
            try:
                subprocess.run(["amidi", "-p", self.amidi, "-S", data.hex(" ")],
                               capture_output=True, timeout=2)
            except (OSError, subprocess.SubprocessError):
                pass

    def send(self, note, velocity, channel=0, octs=0):
        """One note on or off, through whichever output backend is open. On Armonico Pi in a lesson of a white-key
        tune the melody goes on MAP_CH, which the device hears through the keys' map, with the note's octave from
        its key sent first (OCT_CC)."""
        rec = RECORDER                 # read once, as in ui()
        if rec is not None and channel == 0:
            rec.add("d", note, velocity)
        if channel == 0 and IS_DEVICE and getattr(self, "_keymap", None):
            channel = MAP_CH
            if velocity:
                cc = max(0, min(127, 64 + int(octs)))
                if self.out is not None:
                    self.out.send(mido.Message("control_change", control=OCT_CC, value=cc, channel=channel))
                else:
                    self.send_raw(bytes([0xB0 | channel, OCT_CC, cc]))
        if self.out is not None:
            kind = "note_on" if velocity else "note_off"
            self.out.send(mido.Message(kind, note=note, velocity=velocity, channel=channel))
            return
        status = (0x90 if velocity else 0x80) | channel
        self.send_raw(bytes([status, note, velocity]))

    def prepare_band(self, song, src, shift):
        """Loads the accompaniment of the song as single messages, moved to the melody's key."""
        self.band = None
        if not src:
            return
        try:
            mid = mido.MidiFile(str(src))
            if len(mid.tracks) < 2:
                log("A single-track file: no accompaniment apart from the melody")
                return
            skip = melody_track(mid)
            # the band never changes the voice of channel 1: that channel is the player's piano
            events = [(t, b) for t, b in band_events(str(src), skip, shift)
                      if not ((b[0] & 0x0F) == 0 and ((b[0] & 0xF0) == 0xC0 or
                                                     ((b[0] & 0xF0) == 0xB0 and b[1] in (0, 32))))]
            if any((b[0] & 0xF0) == 0x90 and b[2] for _, b in events):
                self.band = events
                log(f"Accompaniment: {len(events)} messages, shift {shift:+d}")
            # the tune at the song's own height, moved with the band (band_plan: a folded note's copy is there)
            self.band_tune = None
            try:
                _, raw, _r, _s, _src, raw_shift = load_song(song, fit=False)
                self.band_tune = [int(n) + shift - raw_shift for n in raw] if raw else None
            except Exception:
                pass
        except Exception as e:                 # a broken file must not block the lesson
            log(f"The accompaniment could not be built: {e}")

    def band_plan(self, notes, offset):
        """Splits the band into the stretch that belongs to each melody note of this run.

        Segment k holds what the file plays from melody note k until the next one, timed
        from note k. Everything before the first note of the run is left out, except how the
        instruments are set up: the band starts with the player's first key, never before it.

        Many arrangements double the tune on another instrument. That copy is dropped, with
        its note-off: the player is the one playing the tune, and a second copy a few
        milliseconds off from the hand is what makes the sound smear.
        """
        if not self.band or not self.starts:
            return None
        count = len(notes)
        starts, last = [], None
        for k in range(count):
            t = self.starts[offset + k] if offset + k < len(self.starts) else None
            last = t if t is not None else (last if last is not None else 0.0)
            starts.append(last)
        after = self.starts[offset + count] if offset + count < len(self.starts) else None
        edges = starts + [after if after is not None else starts[-1] + FINAL_RING]
        setup_last, intro = {}, []             # intro stays empty: see below
        segs = [[] for _ in range(count)]
        tune = getattr(self, "band_tune", None)
        real = [tune[offset + i] if tune and offset + i < len(tune) else notes[i] for i in range(count)]
        km = getattr(self, "_keymap", None)    # Armonico Pi, a white-key tune: the keys sound the song's own notes
        if km:
            # each note at the height it is heard: a folded one an octave or more from its key's sound (fold_octs),
            # so the band's copy of it is found and dropped too (it was kept and doubled the note)
            octs = fold_octs(notes, offset) or [0] * count
            notes = [km[n - 60] + 12 * octs[i] if 60 <= n <= 72 else n for i, n in enumerate(notes)]
        k = 0
        doubled = set()                      # (channel, note) of a dropped copy, until its note-off
        for t, data in self.band:
            kind, ch = data[0] & 0xF0, data[0] & 0x0F
            if kind == 0x90 and data[2] and ch != 9:
                j = max(0, min(count - 1, k))
                near = [i for i in (j - 1, j, j + 1) if 0 <= i < count]
                # the note as played, or as the song has it: a part folded onto the keys is heard where it is
                # played, and its copy in the band at the song's own height doubled it an octave away
                if any(abs(t - starts[i]) <= DOUBLE_WINDOW and data[1] in (notes[i], real[i]) for i in near):
                    doubled.add((ch, data[1]))
                    continue
            elif kind in (0x80, 0x90) and (ch, data[1]) in doubled:
                doubled.discard((ch, data[1]))
                continue
            if t < edges[0]:
                # Whatever the file plays before the player's first note is never played: the band follows
                # the player and never starts on its own (an arrangement may play a whole verse before the
                # melody track comes in). Only how the instruments are set up is kept, the last value of each.
                if (data[0] & 0xF0) in (0xB0, 0xC0, 0xE0):
                    setup_last[(data[0] & 0xF0, ch, data[1] if kind == 0xB0 else 0)] = data
                continue
            if t >= edges[-1]:
                break
            while k + 1 < count and t >= edges[k + 1]:
                k += 1
            segs[k].append((t - edges[k], data))
        return {"setup": list(setup_last.values()), "intro": intro, "segs": segs,
                "gaps": [edges[i + 1] - edges[i] for i in range(count)]}

    def band_off(self, sounding):
        """Silences whatever the band left sounding, on every channel it used."""
        for ch, note in list(sounding):
            self.send_raw(bytes([0x80 | ch, note, 0]))
        for ch in {c for c, _ in sounding} | {CLICK_CHANNEL}:
            self.send_raw(bytes([0xB0 | ch, 64, 0, 0xB0 | ch, 123, 0]))
        sounding.clear()

    def beat(self):
        """The song's beat length in seconds, taken from its own note lengths."""
        spans = sorted(d + g for d, g in (r for r in (self.rhythm or []) if r))
        if not spans:
            return 0.5
        return min(MAX_BEAT, max(MIN_BEAT, spans[len(spans) // 2]))

    def wait_hold(self):
        wait_hold(self)

    def count_in(self):
        """Clicks on the drum channel, so a segment starts in tempo instead of on a guess."""
        wait_hold(self)
        if self.count_beats <= 0:
            return
        gap = self.beat()
        ui(msg=tr("Count-in"), counting=True)
        for _ in range(self.count_beats):
            self.check_abort()
            self.send(CLICK_NOTE, CLICK_VELOCITY, CLICK_CHANNEL)
            time.sleep(0.06)
            self.send(CLICK_NOTE, 0, CLICK_CHANNEL)
            time.sleep(max(0.05, gap - 0.06))
        ui(msg="", counting=False)

    def close_ports(self):
        try:
            if self.out is not None or self.raw is not None or self.amidi:
                self.piano_voice()
        except Exception:
            pass
        for p in (self.inp, self.out):
            try:
                if p:
                    p.close()
            except Exception:
                pass
        self.inp = self.out = None
        self.amidi = None
        if self.raw is not None:
            try:
                os.close(self.raw)
            except OSError:
                pass
        self.raw = None
        self.raw_warned = False

    def piano_present(self):
        """Is the piano on the ALSA bus, the same check the bridge's watchdog makes.

        A check that fails counts as absent: a hung aconnect usually means a stuck USB
        link. One miss is never enough to stop a lesson, WATCH_MISSES in a row are.
        """
        if MIDI_MQTT:
            return self.piano_online
        if not PIANO_NAME:                  # none set up (skipped at install): "" is in every name, so nothing matches
            return False
        if not shutil.which("aconnect"):
            try:
                return any(PIANO_NAME in n for n in mido.get_input_names())
            except Exception:
                return False
        try:
            p = subprocess.run(["aconnect", "-i"], capture_output=True, text=True, timeout=5)
        except (OSError, subprocess.SubprocessError):
            return False
        return p.returncode == 0 and PIANO_NAME in p.stdout

    def watchdog(self):
        """Watches the USB link all the time, shows it on the screen, and stops a lesson on a cut.

        One failed check is not enough, the bus can blink during a reconnect; WATCH_MISSES
        in a row are. Coming back is taken at once.
        """
        if not PIANO_NAME:
            # no keyboard set up (skipped at install): the screen says so, not "connected" and not "disconnected".
            # Picking one (Settings › Keyboard, or reconfigure) restarts the services, and this with them
            ui(piano="none")
            return
        misses, state = 0, None
        while True:
            ok = self.piano_present()
            misses = 0 if ok else misses + 1
            now = True if ok else (False if misses >= WATCH_MISSES else state)
            if now is not None and now != state:
                state = now
                ui(piano=state)
                if state:
                    self.unplugged.clear()
                    if LIVE_OUT is not None:     # the screen's keys open the new device on their next note
                        with LIVE_OUT.lock:
                            LIVE_OUT._drop()
                    log("🟢 Keyboard connected")
                else:
                    self.unplugged.set()
                    self.stop_event.set()        # wakes any wait at once
                    log("🔴 Keyboard disconnected")
                self.pub(TOPICS + "/game/piano", "connected" if state else "disconnected", retain=True)
            time.sleep(WATCH_EVERY)

    def check_abort(self):
        if self.unplugged.is_set():
            raise Stop("unplugged")
        if FLAG_ALARM.exists():
            raise Stop("alarm")
        if self.stop_event.is_set():
            raise Stop("stop")
        if time.time() - self.last_key_time > IDLE_LIMIT:
            raise Stop("idle")

    def pause(self, seconds):
        """time.sleep that a stop, a disconnect or the alarm cuts short."""
        if self.stop_event.wait(seconds):
            self.check_abort()
        if FLAG_ALARM.exists():
            self.check_abort()

    def drain(self):
        for _ in self.inp.iter_pending():
            pass

    def tempo_scale(self):
        """Seconds of playing per second of the file: 60% speed plays everything 1.67 times longer."""
        return 100 / max(20, min(100, getattr(self, "speed", SPEED)))

    def timing(self, index):
        """(length, gap) for the note at this position in the song, in seconds."""
        if not self.rhythm or index is None or index >= len(self.rhythm) or not self.rhythm[index]:
            return NOTE_SECS, NOTE_GAP
        dur, gap = self.rhythm[index]
        scale = self.tempo_scale()
        return (min(MAX_NOTE * scale / TEMPO_SCALE, max(MIN_NOTE, dur * scale)),
                min(MAX_GAP * scale / TEMPO_SCALE, gap * scale))

    def play(self, notes, velocity=80, follow=False, start=None, ui_at=None, listen=False):
        """Plays the segment, and gives up the moment a key is pressed.

        Returns the keys that came in while it played: they are the start of an
        answer, not noise, so the demo never talks over someone already playing.
        listen=True (by ear): played to its end whatever is pressed, and nothing pressed meanwhile
        counts. A key touched while listening stopped the part after a note or two, and was then
        taken as the first note of the answer: "Lower" came before anything was played back.
        """
        wait_hold(self)
        log(f"Playing {labels(notes)} (velocity {velocity})")
        self.drain()
        caught = []
        octs = fold_octs(notes, start) or [0] * len(notes)
        for i, n in enumerate(notes):
            if follow:
                self.pub(TOPICS + "/game/note", f"{i + 1}/{len(notes)} {label(n)}")
            ui(mode="demo", demo=(i if ui_at is None else ui_at), expect=-1)
            self.check_abort()
            dur, gap = self.timing(None if start is None else start + i)
            self.send(n, velocity, octs=octs[i])
            caught += self.wait_quiet(dur)
            self.send(n, 0)
            if listen:
                caught = []
                self.wait_quiet(gap)
                continue
            if caught:
                log(f"The player came in, the demo stops ({labels(caught)})")
                ui(mode="wait", demo=-1)
                return caught
            caught += self.wait_quiet(gap)
            if caught:
                log(f"The player came in, the demo stops ({labels(caught)})")
                ui(mode="wait", demo=-1)
                return caught
        caught += self.wait_quiet(0.2)
        ui(mode="wait", demo=-1)
        return [] if listen else caught

    def wait_quiet(self, seconds):
        """Sleeps, and collects any keys pressed during that time."""
        end = time.time() + seconds
        hits = []
        while time.time() < end:
            self.check_abort()
            for msg in self.inp.iter_pending():
                if msg.type == "note_on" and msg.velocity > 0:
                    self.last_key_time = time.time()
                    hits.append(msg.note)
            if self.stop_event.wait(0.01):
                self.check_abort()
        return hits

    def next_key(self, timeout):
        """Returns the next pressed note, or None after timeout seconds of silence."""
        end = time.time() + timeout
        while time.time() < end:
            self.check_abort()
            for msg in self.inp.iter_pending():
                if msg.type == "note_on" and msg.velocity > 0:
                    self.last_key_time = time.time()
                    log_key(f"Key {label(msg.note)}")
                    return msg.note
            time.sleep(0.01)
        return None

    def poll_key(self):
        """The next pressed key if there is one, without waiting."""
        for msg in self.inp.iter_pending():
            if msg.type == "note_on" and msg.velocity > 0:
                self.last_key_time = time.time()
                self.touch += (msg.velocity - self.touch) * PLAYER_SMOOTH
                log_key(f"Key {label(msg.note)}")
                return msg.note
        return None

    def run_with_band(self, notes, offset=0, band=True, title=None):
        """The whole song, or one part of it, in one go, with the band following the player.

        The band never runs ahead: its part between two melody notes is released when the
        first of them is played, and stretched to the pace the player has been keeping.
        Waiting on a note makes the band wait too. The run ends on the last note of the
        song, or after TEST_END_SILENCE without a key.

        No numbers on the screen: this is the part that is played from memory, for fun.
        offset is where these notes start in the song. band=False leaves the accompaniment
        out, so what is heard is the player alone: that is the run a part is measured by,
        because a chord under the melody is itself a reminder of what comes next.
        """
        wait_hold(self)                              # an add-on's line first (/lesson/hold)
        n = len(notes)
        with_band = bool(self.band) and band
        ui(fing=[], title=title or tr("🎻 Everything in one go, with the band" if with_band else "▶ Everything learned so far, in one go"), seq=[label(x) for x in notes], midi=list(notes),
           at=offset, show=False, total=n, pos=0)
        plan = self.band_plan(notes, offset) if with_band else None
        self.count_in()

        pending, sounding = [], set()        # pending: (due time, bytes), kept in time order
        held = []                            # note-offs put off while you hesitate: (deadline, bytes)
        pace = self.tempo_scale()            # player's seconds per second of the file
        # the band follows your touch: its typical note is kept at band_level percent of how
        # hard you play, and every note keeps its place relative to the others, so accents stay
        self.touch = PLAYER_START
        vels = sorted(d[2] for seg in ((plan or {}).get("segs") or []) + [(plan or {}).get("intro") or []]
                      for _, d in seg if (d[0] & 0xF0) == 0x90 and d[2])
        band_typical = vels[len(vels) // 2] if vels else 0
        played, pos, last_hit = [], 0, None
        hits = []                            # (index in the song, time) of every right key
        slips = set()                        # notes where a wrong key came, or that were skipped
        wrong_at = {}                        # notes where a wrong key came, and how many
        skipped_at = set()                   # notes passed over: the player went on to the next one
        hinted = set()                       # notes already named, so the help is said once
        end_at = None
        # the ghost: the previous run of the same notes. It starts with your first right key
        ghost = load_ghost(self.ghost_song, with_band, n) if self.ghost_song and offset == 0 else None
        first_hit = None
        mine = [None] * n                    # this run's times, the next run's ghost
        ghost_seen = None                    # your position when the ghost played its last note
        ui(ghost=None)

        def show_note(at):
            """Names the note the run is waiting for.

            A run measures what is remembered, and being stuck with no way forward measures
            nothing: the player sits in silence until the run times out and learns none of it.
            So the note is named by itself after a few seconds of silence, and it counts as a note that was not remembered, exactly like a wrong key.
            """
            if at >= n or at in hinted:
                return
            hinted.add(at)
            slips.add(at)
            ui(msg=tr("Note {i} is {key}", i=at + 1, key=label(notes[at])))
            log(f"Stuck at note {at + 1}: it is {label(notes[at])}")

        def release(items, at):
            for dt, data in items:
                pending.append((at + dt * pace, data))
            pending.sort(key=lambda e: e[0])

        def is_on(data):
            return (data[0] & 0xF0) == 0x90 and data[2] > 0

        def out(data):
            kind, ch = data[0] & 0xF0, data[0] & 0x0F
            if is_on(data):
                # a note struck again must not be cut by an old release still waiting in held
                held[:] = [h for h in held if not ((h[1][0] & 0x0F) == ch and h[1][1] == data[1])]
                if (ch, data[1]) in sounding:            # struck again before it was released
                    self.send_raw(bytes([0x80 | ch, data[1], 0]))
                sounding.add((ch, data[1]))
                if band_typical:
                    scale = self.touch * self.band_level / 100 / band_typical
                    data = bytes([data[0], data[1], max(1, min(127, round(data[2] * scale)))])
            elif kind in (0x80, 0x90):
                sounding.discard((ch, data[1]))
            self.send_raw(data)

        if plan:
            for data in band_voices_reset(plan["setup"], [d for seg in plan["segs"] for _, d in seg]):
                self.send_raw(data)                  # each channel from the grand piano, then the file's own voice
            for data in plan["setup"]:
                self.send_raw(data)
            if plan["intro"]:
                # intro times are negative, counted back from the first note
                release([(dt - plan["intro"][0][0], d) for dt, d in plan["intro"]], time.time())
            log(f"Following band: {sum(len(x) for x in plan['segs'])} messages")
        last_key = time.time()
        try:
            while True:
                self.check_abort()
                now = time.time()
                while pending and pending[0][0] <= now:
                    due, data = pending.pop(0)
                    # while the next melody key is still to come, the band does not let go of its
                    # chord: a short hesitation is bridged instead of dropping into silence.
                    # Drums are not held, a held drum means nothing.
                    if (pos < n and (data[0] & 0xF0) in (0x80, 0x90) and not is_on(data)
                            and (data[0] & 0x0F) != 9):
                        held.append((due + BAND_HOLD, data))
                        continue
                    out(data)
                if held and held[0][0] <= now:
                    late = [h for h in held if h[0] <= now]
                    held[:] = [h for h in held if h[0] > now]
                    for _, data in late:
                        out(data)
                if end_at is not None and now >= end_at:
                    break
                g = None
                if ghost and first_hit is not None:
                    g = ghost_position(ghost, now - first_hit)
                    if g >= n and ghost_seen is None:
                        ghost_seen = pos
                    g = min(g, n - 1)
                # the note reached in the run is not the lesson's part: "pos" is the part (learned so far), and it set
                # to the note made the screen say "part 8 of 8" during a run of parts 1 and 2, and every key played
                # right in the run looked like a part learned (the anime theme's girl came up on each one)
                ui(mode="wait", expect=min(pos, n - 1), demo=-1, run_pos=pos, ghost=g)
                key = self.poll_key()
                if key is None:
                    if end_at is None and played and now - last_key > TEST_END_SILENCE:
                        log("Silence, the run is over")
                        break
                    if end_at is None and now - last_key > HINT_SILENCE:
                        show_note(pos)
                    time.sleep(0.004)
                    continue
                last_key = now
                played.append(key)
                if pos >= n:
                    continue
                hit = pos if same_key(key, notes[pos]) else \
                    pos + 1 if pos + 1 < n and same_key(key, notes[pos + 1]) else None
                if hit is None:
                    slips.add(pos)           # the run is what measures a part now
                    wrong_at[pos] = wrong_at.get(pos, 0) + 1
                    ui(msg=tr("Not that one"))   # without this a run says nothing about a wrong key
                    continue                 # a wrong key: the band waits for the right one
                if last_hit is not None and plan:
                    t_prev, k_prev = last_hit
                    file_gap = sum(plan["gaps"][k_prev:hit])
                    if file_gap > 0.08:
                        ratio = min(FOLLOW_MAX, max(FOLLOW_MIN, (now - t_prev) / file_gap))
                        pace = pace * (1 - FOLLOW_SMOOTH) + ratio * FOLLOW_SMOOTH
                if UI.get("msg"):
                    ui(msg="")               # the right key clears the warning
                last_hit = (now, hit)
                hits.append((offset + hit, now))
                if first_hit is None:
                    first_hit = now
                mine[hit] = now - first_hit
                for skipped in range(pos, hit):
                    slips.add(skipped)
                    skipped_at.add(skipped)
                if plan:
                    # whatever is still waiting from earlier notes belongs to a moment that has
                    # passed: its note-ons are dropped, and its note-offs go out right now, so
                    # the old chord ends when the new melody note comes instead of ringing over it
                    old, pending[:] = pending[:], []
                    for _, data in held + old:
                        if not is_on(data):
                            out(data)
                    held.clear()
                    # a skipped note's stretch still holds the releases of notes struck earlier;
                    # without them those notes would hang until the end of the run
                    for skipped in range(pos, hit):
                        for _, data in plan["segs"][skipped]:
                            if not is_on(data):
                                out(data)
                    release(plan["segs"][hit], now)
                pos = hit + 1
                if pos >= n:
                    log("The last note was played")
                    end_at = now + (min(FINAL_RING, plan["gaps"][-1] * pace) if plan else 0.3)
        finally:
            self.band_off(sounding)
            ui(ghost=None)
        log(f"Run finished: {pos}/{n} notes, {len(played)} key presses")
        if pos >= n and self.ghost_song and offset == 0:
            if ghost and first_hit is not None:
                # who reached the end first, and where the other one was at that moment
                if ghost_seen is not None and ghost[-1] < mine[-1]:
                    ahead = ghost_seen - n           # the ghost finished first: keys behind
                else:
                    ahead = n - ghost_position(ghost, mine[-1])
                global _ghost_id
                _ghost_id += 1
                ui(ghost_result={"id": _ghost_id, "ahead": ahead})
                log(f"Ghost run: {ahead:+d} keys")
            # a skipped note has no time of its own: it takes the time of the note after it
            nxt = mine[-1]
            for i in range(n - 1, -1, -1):
                if mine[i] is None:
                    mine[i] = nxt
                nxt = mine[i]
            save_ghost(self.ghost_song, with_band, mine)
        heard = (lambda xs: [x % 12 for x in xs]) if IS_DEVICE else list   # the device judges the note, not its octave
        score = round(difflib.SequenceMatcher(None, heard(notes), heard(played), autojunk=False).ratio() * 100)
        self.run_detail = self.run_scores(score, hits, played, n)
        self.run_held = learner.held_speed(hits, self.starts)       # the speed this run was played at
        # for the grades, each note by its place in the song (hits already are): a run that starts in the middle
        # (the opening run of the last parts, OPEN_PARTS) is judged on the song's own parts
        self.run_slips, self.run_reached = sorted(offset + j for j in slips), offset + pos
        self.run_wrong, self.run_named, self.run_hits = ({offset + j: c for j, c in wrong_at.items()},
                                                         sorted(offset + j for j in hinted), hits)
        self.run_skipped = {offset + j for j in skipped_at}
        wrong = max(0, len(played) - len(hits))
        if wrong:
            # a key that missed in a run is a mistake of the lesson like any other. All the runs
            # share one line: four of them would take the whole list and leave no room for the parts
            piece = tr("▶ The full runs")
            self.mistakes[piece] = self.mistakes.get(piece, 0) + wrong
        return score

    def run_scores(self, accuracy, hits, played, n):
        """The full run in more than one number: right notes, rhythm, hesitations, wrong keys.

        Rhythm compares the time between each two notes you played with the time between
        them in the song, after taking out your overall tempo: playing the whole song slower
        is fine, playing one note late is not. A gap more than twice as long as it should be
        counts as a hesitation.
        """
        ratios = []
        for (k1, t1), (k2, t2) in zip(hits, hits[1:]):
            if k2 != k1 + 1 or not self.starts or k2 >= len(self.starts):
                continue
            a, b = self.starts[k1], self.starts[k2]
            if a is None or b is None or b - a < 0.08:
                continue
            ratios.append((t2 - t1) / (b - a))
        rhythm = hesitations = None
        if len(ratios) >= 3:
            mid = sorted(ratios)[len(ratios) // 2]
            norm = [r / mid for r in ratios if mid > 0]
            if norm:
                rhythm = round(100 * sum(1 for r in norm if 0.7 <= r <= 1.3) / len(norm))
                hesitations = sum(1 for r in norm if r > 2.0)
        return {"accuracy": accuracy, "rhythm": rhythm, "hesitations": hesitations,
                "wrong": max(0, len(played) - len(hits)), "reached": len(hits), "notes": n}

    def get_midi(self, chat, args):
        """Searches a public archive for a full song, and downloads the chosen hit."""
        args = args.strip()
        if not args:
            self.reply(tr("❌ A name is needed. Example: /getmidi bella ciao"), chat)
            return
        if args.isdigit():
            pick = int(args)
            if not self.found or pick < 1 or pick > len(self.found):
                self.reply(tr("❌ No result with that number. Search first: /getmidi <name>"), chat)
                return
            name, url, credit = self.found[pick - 1]
            saved = download_midi(url, name, credit)
            good = []
            for p in saved:                        # each movement of a zip is kept when it has a melody
                c = song_check(p)
                if c.get("ok"):
                    good.append(p)
                elif not c.get("wide"):            # too wide for the 13 keys: kept, marked in the songs' list
                    drop_song_file(p)
            if not good:
                self.reply(tr("⬇️ Downloaded: {name}\nNo melody could be found in it", name=saved[0].name), chat)
                return
            path = good[0]
            song, notes, rhythm, starts, source, shift = load_song(path.stem)
            groups = phrases(notes, rhythm)
            self.reply(tr("⬇️ Downloaded: {name}\nFrom {source}, {license}\n{notes} notes, {parts} phrases\n"
                          "Opening: {opening}\nTo start: /lesson {stem}", name=path.name, source=credit['source'],
                          license=credit['license'], notes=len(notes), parts=len(groups),
                          opening=labels(notes[:8]), stem=path.stem), chat)
            return

        hits, missing, failed = search_midi(args)
        hits = hits[:TELEGRAM_RESULTS]
        self.found = hits
        typo = (tr("\n⚠️ The word {words} is in no name in the archives. A typo?", words=', '.join(missing))
                if missing else "")
        if failed:
            typo += tr("\n⚠️ Not answering right now: {names}", names=', '.join(failed))
        if not hits:
            self.reply(tr("❌ Nothing found for: {q}{typo}", q=args, typo=typo), chat)
            return
        lines = [tr("🔎 Results for {q}:", q=args)]
        lines += [f"{i}. {n} · {c['source']}" for i, (n, _, c) in enumerate(hits, 1)]
        lines.append(tr("\nTo download: /getmidi <number>") + typo)
        self.reply("\n".join(lines), chat)

    # ---------- The method ----------
    def fingers(self, start, count):
        """["Right 3", "Left 1 (stretch)", ...] for the notes of a piece, or [] with no hand plan."""
        if not self.hands or start is None:
            return []
        out = []
        for f in self.hands["fingers"][start:start + count]:
            hand, rest = hand_label(f, full=True).split(" ", 1)
            out.append(tr(hand + " {f}", f=rest.replace("↔", tr(" (stretch)"))))
        return out

    def answer(self, seg, early=None):
        """True = played clean, "fixed" = finished after one slip, False = failed.

        A wrong key first gets one more try without the answer: memory often finds the key
        on the second go, and finding it yourself is what makes it stick. A second wrong key,
        or being stuck, shows the expected note, only that one, so the help lands exactly
        where memory failed.
        """
        pending = list(early or [])
        i, tried, clean = 0, False, True
        if self.trace is not None:
            self.trace.append(("round",))
        while i < len(seg):
            ui(mode="wait", expect=i, demo=-1)
            key = pending.pop(0) if pending else self.next_key(WAIT_FIRST if i == 0 else WAIT_NEXT)
            if key is None or not same_key(key, seg[i]):
                if key is not None and i > 0 and same_key(key, seg[0]):
                    i, tried = 1, False      # starting over from the top is a new try, not a mistake
                    continue
                if key is not None:          # no key at all is a pause, not a mistake: it is not counted
                    piece = self.piece or UI.get("title", "").split(" · ")[0]
                    self.mistakes[piece] = self.mistakes.get(piece, 0) + 1
                clean = False
                if self.trace is not None and i >= self.trace_skip:
                    self.trace.append(("miss", i - self.trace_skip))   # the step into note i: piano_learner remembers it
                if key is not None and not tried:
                    tried = True
                    ui(msg=tr("Not that one. Try again"))
                    log(f"Not that one, one more try at note {i + 1}")
                    continue
                why = "Stuck" if key is None else "Not that one"
                ui(msg=tr(why + ". Note {i} is {key}", i=i + 1, key=label(seg[i])))
                log(f"{why}: note {i + 1} is {label(seg[i])}")
                self.pause(PAUSE_AFTER)
                self.drain()
                self.outcomes.append(True)
                return False
            if self.trace is not None and i >= self.trace_skip:
                self.trace.append(("hit", i - self.trace_skip, time.time()))   # its time, for the hesitations
            i, tried = i + 1, False
            if UI.get("msg", "") == tr("Not that one. Try again"):
                ui(msg="")
        time.sleep(0.3)
        self.outcomes.append(not clean)          # every round, for the fatigue of the lesson
        return True if clean else "fixed"

    def with_numbers(self, seg, start, title):
        """Numbers on the screen and the piano plays it first. Repeated until it comes out right.
        On Armonico Pi this round is by ear: see hear."""
        if IS_DEVICE:
            return self.hear(seg, start, title)
        while True:
            ui(title=tr("{title} · with numbers", title=title), seq=[label(n) for n in seg], midi=list(seg), at=start,
               show=True, msg="", fing=self.fingers(start, len(seg)))
            self.count_in()
            early = self.play(seg, start=start)
            ok = self.answer(seg, early)
            if ok is True or ok == "fixed":
                ui(mode="ok", msg=tr("Right"))
                self.pause(PAUSE_AFTER)
                self.drain()
                return

    def ear_on(self, name):
        # the steps themselves are not a setting any more: the level (how much help) picks them, and
        # every step is there to fall back on, so a part never goes round one step for ever. A choice kept from
        # before is passed over; the 3 helps inside the steps stay settings
        if name == "auto" or name in EAR_ROUNDS:
            return True
        return bool(getattr(self, "ear", EAR_DEFAULTS).get("ear_" + name, EAR_DEFAULTS["ear_" + name]))

    # ---------- Armonico Pi: the ear step (the approved demo ear_step_demo_171, by the method of) ----------
    # The part is played once. Its first note alone, with no name: you find it on the keys, told after a miss
    # whether your key was too high or too low, with the keys it cannot be dimmed. Then for each next note the
    # note before it and the next one are played, and you answer on the buttons whether the next one is higher,
    # lower or the same note (with no help: and by how much, a step, a skip or a leap, the notes on the way lit
    # and played after the answer). Then you find it, the side it cannot be on dimmed, ✓ a hint of how many notes
    # are on the way. Last, the whole part in a row from memory. The screen draws it from UI["hear"]

    @staticmethod
    def key_pc(note):
        """The device key (0 to 12, 12 the high C) that a note is played on."""
        k = key_at(note) - 12 * (DEVICE_FIT_OCTAVE + 1)
        return k if 0 <= k <= 12 else note % 12

    def next_input(self, timeout, keys=True):
        """("key", note) or ("btn", name) from the device's buttons (/lesson/answer), or None after timeout.
        keys=False: the keys pressed meanwhile are passed over (a question is answered on the buttons)."""
        end = time.time() + timeout
        while time.time() < end:
            self.check_abort()
            try:
                a = HEAR_ANSWERS.get_nowait()
            except queue.Empty:
                a = None
            if a:
                self.last_key_time = time.time()
                return "btn", a
            for msg in self.inp.iter_pending():
                if msg.type == "note_on" and msg.velocity > 0:
                    self.last_key_time = time.time()
                    if keys:
                        log_key(f"Key {label(msg.note)}")
                        return "key", msg.note
            time.sleep(0.01)
        return None

    def hear_show(self, **kw):
        h = dict(UI.get("hear") or {})
        h.update(kw)
        ui(hear=h)

    def hear_pair(self, seg, i, start):
        """The note before and the next one, each with its label lit on the screen as it sounds."""
        for k, j in ((1, i - 1), (2, i)):
            self.hear_show(playing=k)
            self.play([seg[j]], start=None if start is None else start + j, ui_at=j, listen=True)
            self.pause(0.25)
        self.hear_show(playing=0)

    def hear_again(self, seg, i, start):
        if i == 0:
            self.play([seg[0]], start=start, ui_at=0, listen=True)
        else:
            self.hear_pair(seg, i, start)

    def hear_way(self, a, b, pcs):
        """The notes on the way from a to b lit in light blue and played, from a to b."""
        mid = notes_between(a, b, pcs)
        self.hear_show(way=sorted({self.key_pc(m) for m in mid}))
        self.play([a] + mid + [b], listen=True)
        self.hear_show(way=[])

    def hear_direction(self, seg, i, start, pcs, sizes):
        """The question on the buttons: higher, lower or the same note, and with no help by how much. True when
        every answer was right."""
        a, b = seg[i - 1], seg[i]
        way = (b > a) - (b < a)
        self.hear_show(q="dir", i=i, prev=self.key_pc(a), dim=[], gold=None, way=[], tone="",
                       text=tr("The next note: higher, lower or the same?"),
                       btn={"down": tr("Lower"), "up": tr("Higher"), "ok": tr("The same")})
        ui(msg="", mode="ask", expect=-1, demo=-1)
        self.hear_pair(seg, i, start)
        right = True
        while True:
            got = self.next_input(HEAR_WAIT, keys=False)
            if got is None or got[1] not in ("down", "up", "ok"):
                self.hear_pair(seg, i, start)
                continue
            if {"up": 1, "down": -1, "ok": 0}[got[1]] == way:
                ui(msg=tr("Right"))
                self.hear_show(tone="ok")
                break
            right = False
            ui(msg=tr("No, it goes higher. Listen again" if way > 0 else "No, it goes lower. Listen again"
                      if way < 0 else "No, it is the same note. Listen again"))
            self.hear_show(tone="bad")
            log(f"Note {i + 1}: the way answered wrong")
            self.pause(HEAR_GAP)                     # the word "No..." first, then the pair again
            self.hear_pair(seg, i, start)
            break
        if way == 0 or not sizes:
            return right
        self.hear_show(q="size", text=tr("By how much does it go up?" if way > 0 else "By how much does it go down?"),
                       btn={"down": tr("Step"), "ok": tr("Skip"), "up": tr("Leap")})
        while True:
            got = self.next_input(HEAR_WAIT, keys=False)
            if got is not None and got[1] in ("down", "ok", "up"):
                break
            self.hear_pair(seg, i, start)
        size, n = move_size(a, b, pcs), len(notes_between(a, b, pcs))
        said = {"down": "step", "ok": "skip", "up": "leap"}[got[1]]
        why = tr("That is a step: to the next note") if n == 0 else tr("That is a skip: over one note") if n == 1 \
            else tr("That is a leap: over {n} notes", n=n)
        ui(msg=(tr("Right") if said == size else tr("No")) + ". " + why)
        self.hear_show(tone="ok" if said == size else "bad", btn={})
        if said != size:
            right = False
        self.pause(HEAR_GAP)                         # the answer's word first, then the way played
        self.hear_way(a, b, pcs)
        return right

    def hear_find(self, seg, i, start, pcs):
        """Note i found on the keys. A miss says too high or too low and dims the keys it cannot be, then plays your
        key and the right one; the second miss (the first on the part's first note, with that help on) lights it in
        gold. ▲ hears it again, ✓ a hint. True when found at once."""
        target, tk = seg[i], key_at(seg[i])
        keys = range(13)
        lo = 12 * (DEVICE_FIT_OCTAVE + 1)
        dim = set()
        if i:
            prev = seg[i - 1]
            way, kway = (target > prev) - (target < prev), (tk > key_at(prev)) - (tk < key_at(prev))
            pk = self.key_pc(prev)
            if way == 0:
                dim = {k for k in keys if k != pk}
            elif way == kway:                        # the keys go the way the notes do (a note past them may not)
                dim = {k for k in keys if (lo + k <= key_at(prev) if way > 0 else lo + k >= key_at(prev))}
        self.hear_show(q="first" if i == 0 else "find", i=i, prev=None if i == 0 else self.key_pc(seg[i - 1]),
                       dim=sorted(dim), gold=None, way=[], tone="",
                       text=tr("Find the first note") if i == 0 else tr("Now find it on the keys"),
                       btn={"up": tr("Hear again"), "ok": tr("Hint") if i else ""})
        if i == 0:
            ui(msg="", mode="ask", expect=-1, demo=-1)
            self.play([seg[0]], start=start, ui_at=0, listen=True)
        ui(mode="wait", expect=i, demo=-1, show=False)
        direction, gold = self.ear_on("direction"), self.ear_on("gold")
        first_gold = i == 0 and self.ear_on("first_gold")
        tries, lit = 0, False
        while True:
            got = self.next_input(WAIT_FIRST if i == 0 else WAIT_NEXT * 2)
            if got is None:
                self.hear_again(seg, i, start)
                ui(mode="wait", expect=i, demo=-1)
                continue
            kind, v = got
            if kind == "btn":
                if v == "up":
                    self.pause(HEAR_GAP_ASKED)
                    self.hear_again(seg, i, start)
                elif v == "ok" and i:
                    n = len(notes_between(seg[i - 1], target, pcs))
                    ui(msg=tr("Hint: it is the note next to the one before") if n == 0 else
                       tr("Hint: one note on the way. It lights and plays") if n == 1 else
                       tr("Hint: {n} notes on the way. They light and play", n=n))
                    self.hear_show(tone="")
                    self.pause(HEAR_GAP_ASKED)
                    self.hear_way(seg[i - 1], target, pcs)
                ui(mode="wait", expect=i, demo=-1)
                continue
            if same_key(v, target):
                if self.trace is not None:
                    self.trace.append(("hit", i, time.time()))
                ui(msg=tr("Right"))
                self.hear_show(tone="ok")
                self.pause(HEAR_GAP)                 # "Right" stays a moment before the next question's pair
                return tries == 0
            piece = self.piece or UI.get("title", "").split(" · ")[0]
            self.mistakes[piece] = self.mistakes.get(piece, 0) + 1
            if self.trace is not None:
                self.trace.append(("miss", i))
            tries += 1
            vk = key_at(v)
            high = vk > tk
            if direction:
                msg = tr("Too high. The note is lower" if high else "Too low. The note is higher")
                dim |= {k for k in keys if (lo + k >= vk if high else lo + k <= vk)}
            else:
                msg = tr("Not that one")
            if not lit and ((gold and tries >= 2) or (first_gold and tries >= 1) or tries >= 5):
                lit = True                           # with no gold key, the fifth miss lights it all the same
                self.helped = getattr(self, "helped", 0) + 1
            if lit:
                msg += " · " + tr("Its key is in gold")
            ui(msg=msg)
            self.hear_show(dim=sorted(dim - {self.key_pc(target)}), gold=self.key_pc(target) if lit else None,
                           tone="bad")
            log(f"Note {i + 1}: {'too high' if high else 'too low'}, your key and the right one played")
            self.pause(HEAR_GAP)
            self.play([v, target], start=None if start is None else start + i, ui_at=i, listen=True)
            ui(mode="wait", expect=i, demo=-1)

    def hear_whole(self, seg, start):
        """The whole part in a row from memory: each right note a green dot, a wrong one from the start of the
        part, the part played again after 3 of those. ▲ hears it again."""
        self.hear_show(q="whole", i=0, prev=None, dim=[], gold=None, way=[], tone="", hits=0,
                       text=tr("Now the whole part in a row, from memory"), btn={"up": tr("Hear again")})
        ui(msg=tr("Each right note turns green"), mode="wait", expect=0, demo=-1)
        k, misses, clean = 0, 0, True
        while k < len(seg):
            got = self.next_input(WAIT_FIRST if k == 0 else WAIT_NEXT)
            if got is not None and got[0] == "btn":
                if got[1] == "up":
                    self.pause(HEAR_GAP_ASKED)
                    self.play(seg, start=start, listen=True)
                    k = 0
                    self.hear_show(hits=0, tone="")
                    ui(mode="wait", expect=0, demo=-1)
                continue
            if got is not None and same_key(got[1], seg[k]):
                if self.trace is not None:
                    self.trace.append(("hit", k, time.time()))
                k += 1
                self.hear_show(hits=k, tone="")
                ui(msg="", expect=k if k < len(seg) else -1)
                continue
            if got is None and k == 0:
                self.play(seg, start=start, listen=True)
                ui(mode="wait", expect=0, demo=-1)
                continue
            clean = False
            if got is not None:
                piece = self.piece or UI.get("title", "").split(" · ")[0]
                self.mistakes[piece] = self.mistakes.get(piece, 0) + 1
            if self.trace is not None:
                self.trace.append(("miss", k))
            misses += 1
            k = 0
            ui(msg=tr("Stuck. From the start of the part") if got is None else
               tr("Not that note. From the start of the part"), expect=0)
            self.hear_show(hits=0, tone="bad")
            if misses >= 3:
                misses = 0
                self.pause(HEAR_GAP)
                self.play(seg, start=start, listen=True)
                ui(mode="wait", expect=0, demo=-1)
        self.hear_show(q="done", hits=len(seg), tone="ok", text=tr("The part, by ear"), btn={})
        ui(msg=tr("The whole part, from memory"), mode="ok")
        return clean

    def hear(self, seg, start, title):
        """Armonico Pi, the ear step: each note of the part found by listening (see above). With no help (the
        advanced level) every move is asked by how much too."""
        sizes = getattr(self, "level", "intermediate") == "advanced"
        pcs = getattr(self, "song_scale", None) or scale_pcs(seg)
        while True:                                  # a button pressed before the step is no answer in it
            try:
                HEAR_ANSWERS.get_nowait()
            except queue.Empty:
                break
        ui(title=tr("{title} · by ear", title=title), seq=[label(n) for n in seg], midi=list(seg), at=start,
           show=False, fing=[], msg=tr("The part is played. Listen"), mode="ask", expect=-1, demo=-1)
        self.hear_show(q="listen", i=0, n=len(seg), prev=None, dim=[], gold=None, way=[], playing=0, tone="",
                       hits=0, text=tr("Listen to the part"), btn={}, pair=[tr("Before"), tr("Next")])
        try:
            self.count_in()
            self.play(seg, start=start, listen=True)
            self.pause(HEAR_GAP)                     # the part, a breath, then its first note asked for
            clean = True
            for i in range(len(seg)):
                if i and not self.hear_direction(seg, i, start, pcs, sizes):
                    clean = False
                if not self.hear_find(seg, i, start, pcs):
                    clean = False
            if not self.hear_whole(seg, start):
                clean = False
            self.pause(PAUSE_AFTER)
            self.drain()
        finally:
            ui(hear=None)
        self.outcomes.append(not clean)
        return True if clean else "fixed"

    def demo(self, seg, start, title):
        """Armonico Pi, the first round for a beginner: the part plays twice while its keys light up one
        after the other, numbers and all, so it is seen and heard together; then you play it with each
        key lit in gold as you go. Repeated until it comes out right."""
        first = True
        while True:
            ui(title=tr("{title} · watch and listen", title=title), seq=[label(n) for n in seg], midi=list(seg), at=start,
               show=True, msg=tr("Watch and listen"), fing=self.fingers(start, len(seg)) if getattr(self, "hands", None) else [])
            self.count_in()
            self.play(seg, start=start, listen=True)
            if first:
                self.pause(0.7)
                ui(msg=tr("Once more"))
                self.play(seg, start=start, listen=True)
            first = False
            self.hear_inside()
            ui(msg=tr("Your turn · the gold key"))
            ok = self.echo(seg, start, lit=True)
            if ok is True or ok == "fixed":
                ui(mode="ok", show=False, msg=tr("Right"))
                self.pause(PAUSE_AFTER)
                self.drain()
                return

    def hear_inside(self):
        """The quiet moment between the part played to you and your turn (HEAR_INSIDE), then the keys pressed in it
        let go, as after the part itself."""
        ui(msg=tr("Hear it again in your head"))
        self.pause(HEAR_INSIDE)
        self.drain()

    def lead(self, seg, start, title):
        """Armonico Pi, the easiest round: the part is played once, then the gold key leads, one key at
        a time, waiting for you. Repeated until it comes out right."""
        while True:
            ui(title=tr("{title} · the key leads", title=title), seq=[label(n) for n in seg], midi=list(seg), at=start,
               show=False, msg=tr("Listen"), fing=[])
            self.count_in()
            self.play(seg, start=start, listen=True)
            self.hear_inside()
            ui(msg=tr("Your turn · the gold key"))
            ok = self.echo(seg, start, lit=True)
            if ok is True or ok == "fixed":
                ui(mode="ok", show=False, msg=tr("Right"))
                self.pause(PAUSE_AFTER)
                self.drain()
                return

    def round_marks(self, now, seg, done=()):
        """The line on the device's lesson screen of the rounds this part goes through, the one now marked."""
        rounds = list(getattr(self, "_rounds", []))
        ui(rounds=rounds, round_now=now, round_done=list(done), round_sub="")

    def anchor(self, seg, i, start):
        """Note i played again, slower, after the note before it, so it is heard as a step from
        there. Keys pressed meanwhile are the answer going on."""
        saved = getattr(self, "speed", SPEED)
        self.speed = max(SPEED_MIN, int(saved * 0.75))
        try:
            notes = seg[max(0, i - 1):i + 1]
            at = None if start is None else start + max(0, i - 1)
            return self.play(notes, start=at, ui_at=i)
        finally:
            self.speed = saved

    def echo(self, seg, start, early=None, lit=False, first_gold=False):
        """The answer by ear. True = clean, "fixed" = done with help, False = failed.

        A wrong key: higher or lower is said, and the note is played again after the one before
        it, nothing shown. A second miss on the same note says higher or lower again and lights its
        key in gold. A third, even with the gold key, ends the round and the part is played to you again.
        The first note of the part played in the middle is a wrong key like any other: it was taken
        for a start over, without a word, and the next right note was then judged against note 2."""
        pending = list(early or [])
        i, tries, clean = 0, 0, True
        if self.trace is not None:
            self.trace.append(("round",))
        direction, gold = self.ear_on("direction"), self.ear_on("gold")
        while i < len(seg):
            shown = lit or (first_gold and i == 0) or (gold and tries >= 2)
            ui(mode="wait", expect=i, demo=-1, show="keys" if shown else False)
            key = pending.pop(0) if pending else self.next_key(WAIT_FIRST if i == 0 else WAIT_NEXT)
            if key is not None and same_key(key, seg[i]):
                if self.trace is not None:
                    self.trace.append(("hit", i, time.time()))
                i, tries = i + 1, 0
                ui(msg="")
                continue
            if key is not None:
                piece = self.piece or UI.get("title", "").split(" · ")[0]
                self.mistakes[piece] = self.mistakes.get(piece, 0) + 1
            clean = False
            tries += 1
            if self.trace is not None:
                self.trace.append(("miss", i))
            way = None if key is None or not direction else ("Higher" if key_at(key) < key_at(seg[i]) else "Lower")
            if lit and key is not None:
                ui(msg=tr("The gold key"))
                continue                         # the gold key shows it already: no round is lost while it leads
            if tries == 1 or (tries == 2 and not gold):
                ui(msg=tr(way) if way else tr("Listen again"))
                log(f"Note {i + 1}: {'stuck' if key is None else 'not that one'}, played again after the one before it")
                if key is not None:
                    self.pause(HEAR_GAP)             # "Higher" or "Lower" read first, then the two notes
                self.drain()
                pending = self.anchor(seg, i, start)
                continue
            if tries == 2:
                ui(msg=tr(way + " · the gold key") if way else tr("The gold key"))
                log(f"Note {i + 1}: its key lit in gold")
                self.helped = getattr(self, "helped", 0) + 1      # the part's start in memory is graded by it
                continue
            ui(msg=tr("Listen again"))
            log(f"Note {i + 1}: missed with the gold key, the part is played again")
            self.pause(PAUSE_AFTER)
            self.drain()
            self.outcomes.append(True)
            return False
        time.sleep(0.3)
        self.outcomes.append(not clean)
        return True if clean else "fixed"

    def without_numbers(self, seg, title, start=None):
        """Nothing on the screen and no demo: straight from memory. One try. start: where seg begins in the tune."""
        ui(fing=[], title=tr("{title} · without numbers", title=title), seq=[label(n) for n in seg], midi=list(seg),
           at=start, show=False, msg=tr("From memory"))
        self.count_in()
        ok = self.answer(seg)
        self.last_round = ok                     # "fixed" too, for a grade that tells a slip from a note forgotten
        if ok is True:
            ui(mode="ok", msg=tr("Right, from memory"))
            self.pause(PAUSE_AFTER)
            self.drain()
        return ok is True

    def keys_only(self, seg, title, start=None):
        """The middle step: the key to play is lit, with no number and no demo. One try."""
        ui(fing=[], title=tr("{title} · keys lit", title=title), seq=[label(n) for n in seg], midi=list(seg),
           at=start, show="keys", msg="")
        self.count_in()
        ok = self.answer(seg)
        if ok is True:
            ui(mode="ok", msg=tr("Right"))
            self.pause(PAUSE_AFTER)
            self.drain()
        return ok is True

    def ear_rounds(self, seg, new):
        """Armonico Pi: the rounds this part goes through, by the level (LEVEL_ROUNDS): a new part from where
        the level starts (a beginner from the demo, an advanced player straight by ear), a part known before from
        later rounds."""
        fresh, known = LEVEL_ROUNDS.get(getattr(self, "level", "intermediate"), LEVEL_ROUNDS["intermediate"])
        want = fresh if new else known
        return list(want) or ["memory"]

    # Armonico Pi: one line under the rounds that says what this round is for and why a round comes again, so a
    # repeat never looks like the lesson going round in circles (ui "why", shown by the device's lesson screen)
    ROUND_WHY = {"demo": "Watch and listen: the part is played for you first",
                 "lead": "The gold key leads: play it each time",
                 "ear": "By ear: each note found by listening, higher or lower",
                 "memory": "From memory: the part with no help at all"}

    def ear_cycle(self, seg, start, title, new):
        """Armonico Pi: the part through its rounds, from the easiest to memory. The rounds with a demo repeat
        until right; a slip from memory goes back one round. Returns how many rounds from memory failed."""
        rounds = self._rounds = self.ear_rounds(seg, new)
        log(f"Rounds for this part: {', '.join(rounds)}")
        i, fails, in_row = 0, 0, 0
        back = None
        while True:
            name = rounds[i]
            self.round_marks(name, seg, rounds[:i])
            # the steps' row over it shows where the part is: "step 1 of 5" under it was a third count
            step = tr(self.ROUND_WHY.get(name, ""))
            if back:
                step = tr("A note slipped from memory, so one step back, then from memory again") + " · " + step
                back = None
            ui(why=step)
            if name == "demo":
                self.demo(seg, start, title)
                ok = True
            elif name == "lead":
                self.lead(seg, start, title)
                ok = True
            elif name == "ear":
                self.hear(seg, start, title)
                ok = True
            else:
                ok = self.without_numbers(seg, title, start)
            if ok:
                if i == len(rounds) - 1:
                    ui(rounds=[], round_now="", round_done=[], round_sub="", why="")
                    return fails
                if name == "memory":
                    in_row = 0
                i += 1
                continue
            fails += 1
            in_row += 1
            i = max(0, i - 1)
            back = True
            if in_row >= 2 and self.auto_tempo and self.speed > SPEED_MIN:
                self.speed = max(SPEED_MIN, self.speed - SPEED_STEP)
                ui(msg=tr("A little slower: {speed}%", speed=self.speed))
                log(f"Two slips in a row, tempo down to {self.speed}%")
                in_row = 0

    def cycle(self, seg, start, title, new=False, join=None):
        """Your method, with the help taken away in steps: numbers and a demo (or only the key lit, by the help),
        then from memory. A slip from memory goes back one step, not to the start. Done when a round from
        memory is clean.

        Returns how many rounds from memory failed. With auto tempo, two failures in a row
        slow the demo down a step.

        Which of the rounds are used follows the help (LEVEL_STEPS); a slip goes back to the
        round before it among those, and the part is done when the last of them is clean.

        join: the notes of the part before. Then the round from memory is played with them in front, so the new
        part is joined to the song in the same round, with no round of its own after it. The notes
        of the part before are not this part's trace.
        """
        steps = self.steps or LESSON_STEP_NAMES
        if IS_DEVICE:
            return self.ear_cycle(seg, start, title, new)
        i, fails, in_row = 0, 0, 0
        while True:
            level = steps[i]
            if level == "numbers":
                self.with_numbers(seg, start, title)
                ok = True
            elif level == "keys":
                ok = self.keys_only(seg, title, start)
            elif join:
                self.trace_skip = len(join)
                try:
                    ok = self.without_numbers(list(join) + list(seg), title, start - len(join))
                finally:
                    self.trace_skip = 0
            else:
                ok = self.without_numbers(seg, title, start)
            if ok:
                if i == len(steps) - 1:
                    return fails
                if level != "numbers":
                    in_row = 0
                i += 1
                continue
            fails += 1
            in_row += 1
            i = max(0, i - 1)
            if in_row >= 2 and self.auto_tempo and self.speed > SPEED_MIN:
                self.speed = max(SPEED_MIN, self.speed - SPEED_STEP)
                ui(msg=tr("A little slower: {speed}%", speed=self.speed))
                log(f"Two slips in a row, tempo down to {self.speed}%")
                in_row = 0

    def lesson(self, chat, args):
        """A lesson, from the moment it is taken off the queue: marked as starting before anything
        slow, and kept to the profile at the piano now for everything it saves."""
        global RECORDER
        LESSON_PENDING.set()
        _PIN.pid = active_profile()
        try:
            if LESSON_CANCEL.is_set():
                log("The lesson was stopped before it started")
                self.reply(tr("⏹ The lesson was stopped before it started"), chat or None)
                return
            return self._lesson(chat, args)
        finally:
            # an error after FLAG_GAME is written and before the lesson's own try (its finally takes the
            # flag down) left the flag up, and no lesson could start until a restart. Ours still up here means that
            # finally never ran: down with it, and the keyboard and the status back
            try:
                if FLAG_GAME.exists() and FLAG_GAME.read_text().strip() == str(os.getpid()):
                    log("The lesson ended with an error before it began: its flag is taken down")
                    FLAG_GAME.unlink(missing_ok=True)
                    rec, RECORDER = RECORDER, None
                    self.close_ports()
                    self.status("idle")
                    if rec is not None:
                        rec.stop()
            except Exception as e:               # nothing here may keep the claim below from being let go
                log(f"Clearing after a lesson that failed: {e}")
            _PIN.pid = None
            LESSON_READY_AT[0] = 0.0
            LESSON_CANCEL.clear()
            LESSON_PENDING.clear()

    def _lesson(self, chat, args):
        global RECORDER
        if chat:
            try:
                LAST_CHAT_FILE.write_text(chat)
            except OSError:
                pass
        else:                                   # started from the screen
            try:
                chat = LAST_CHAT_FILE.read_text().strip()
            except OSError:
                chat = ""
        self.chat = chat
        m = re.match(r"^(.*?)(?:\s+(reset))?$", args.strip())
        name, reset = (m.group(1).strip(), bool(m.group(2))) if m else (args.strip(), False)
        if not name:
            self.lesson_refused(tr("❌ A song name is needed. Example: /lesson ode_to_joy"))
            return
        if FLAG_ALARM.exists():
            self.lesson_refused(tr("⏰ The alarm is playing, the lesson did not start"))
            return
        song, notes, rhythm, starts, source, shift = load_song(name)
        if not notes:
            self.lesson_refused(tr("❌ No song named: {name}", name=name))
            return
        if IS_DEVICE and too_wide(*song_width(name)):
            self.lesson_refused("❌ " + tr(WIDE_WHY))
            return
        self.ghost_song = song
        progress = load_progress()
        rec = progress.get(song)
        if not isinstance(rec, dict) or reset:
            rec = {}
        progress[song] = rec
        groups = phrases(notes, rhythm)
        settings = load_settings()
        self.auto_tempo = settings["auto_tempo"]
        self.ear = {k: settings.get(k, v) for k, v in EAR_DEFAULTS.items()}
        self.level = player_level(settings)
        self.count_beats = settings.get("count_in", COUNT_IN) if IS_DEVICE else COUNT_IN
        self.steps = level_steps(self.level)
        self.song_scale = scale_pcs(notes)          # the ear step counts a move in it (step, skip, leap)
        log(f"Level: {self.level}" + (" (by the skills)" if settings.get("level", "auto") == "auto" else ""))
        now = time.time()
        parts = ensure_parts(rec, len(groups), settings["speed"], now)
        today = time.strftime("%Y-%m-%d", time.localtime(now))
        if rec.get("day") != today:
            rec["day"], rec["new_today"] = today, 0
        plan = song_plan(rec, len(groups), settings, now)
        learned = len(plan["known"])
        if reset:
            save_progress(progress)
            try:
                forget_history(song)
            except OSError as e:
                log(f"The history of {song} was not cleared: {e}")
            forget_ghost(song)
            forget_learner(song)
            self.reply(tr("🔄 {song} starts over", song=song))
        REPLAY.stop()                          # a replay keeps opening the raw MIDI device the lesson needs
        if LIVE_OUT is not None:
            LIVE_OUT.close()                   # the screen's keys give the output back
        self.port_problem = None
        if self.unplugged.is_set() or not self.open_ports():
            if self.port_problem == "output":
                self.lesson_refused(tr("🔌 The keyboard is connected, but this program cannot open its raw MIDI port, so the lesson did not start. amidi -l must list it for the user that runs the lessons"))
            else:
                self.lesson_refused(tr("🔌 The keyboard is not connected, the lesson did not start"))
            return

        self.rhythm, self.starts = rhythm, starts
        try:
            self.hands = plan_hands(notes)
        except Exception as e:                 # without a plan the lesson runs on numbers alone
            log(f"The hand plan failed: {e}")
            self.hands = None
        self.prepare_band(song, find_midi(song) or find_midi(name), shift)
        self.stop_event.clear()
        if LESSON_CANCEL.is_set():             # stopped while it was starting: it does not start
            self.close_ports()
            log("The lesson was stopped before it started")
            self.lesson_refused(tr("⏹ The lesson was stopped before it started"))
            return
        # the screen's count down: ready now, the first sound when it ends (at most 5 s, stopped like the rest)
        while time.time() < LESSON_READY_AT[0] and not LESSON_CANCEL.is_set():
            time.sleep(min(0.05, max(0.0, LESSON_READY_AT[0] - time.time())))
        if LESSON_CANCEL.is_set():
            self.close_ports()
            log("The lesson was stopped before it started")
            self.lesson_refused(tr("⏹ The lesson was stopped before it started"))
            return
        self.last_key_time = time.time()
        FLAG_GAME.write_text(str(os.getpid()))
        self.status("lesson", song)
        if IS_DEVICE:
            self.keymap(song)
        self.mistakes = {}
        self.piece = None
        self.run_detail = None
        began = time.time()
        ui(summary=None, replay=None, why="")
        RECORDER = Recorder(song)
        RECORDER.start()
        due, new = plan["due"], plan["new"]
        brain = load_learner()
        skills = brain["skills"]
        learner.age_skills(brain, time.time())      # skills unused for a while drift back a little
        skills_before = dict(skills)                 # the summary names only a skill this lesson moved
        skill_seen = set()                           # each part moves its skills once a lesson

        def skills_of(k):
            g = groups[k]
            return learner.part_skills([notes[j] for j in g], [rhythm[j] for j in g] if rhythm else None)

        # what piano_learner.py adds around the method: the grades of the showings, the player's
        # own curve, the tricky steps, fluency and fatigue
        w = learner.weights(brain)
        self.trace, self.outcomes = None, []
        drills, tired_said, tired_look = 0, False, 0
        ui(drill=None, stop_hint=None)

        def pid(s, k):
            return f"{s}#{k}"                  # a part in the player's history

        def file_times(starts, idx):
            return [starts[j] if 0 <= j < len(starts) else None for j in idx] if starts else None

        def missed_steps(s, s_notes, start, trace, starts=None, flow=None):
            """Every wrong key or named note of the rounds, as an error of the step into it; and in the
            last round, a right note after a hesitation as half of one (piano_learner.step_pause)."""
            for e in trace:
                if e[0] == "miss" and start + e[1] > 0:
                    learner.step_error(brain, learner.step_keys(s, s_notes, start + e[1]), time.time())
            at = max((i for i, e in enumerate(trace) if e[0] == "round"), default=-1)
            hits = {e[1]: e[2] for e in trace[at + 1:] if e[0] == "hit"}
            if len(hits) >= 3:
                n = max(hits) + 1
                for i in learner.hesitant_notes([hits.get(j) for j in range(n)],
                                                file_times(starts, range(start, start + n)), flow):
                    if start + i > 0:
                        learner.step_pause(brain, learner.step_keys(s, s_notes, start + i), time.time())

        def round_flow(trace, start, n, starts, flow=None):
            """(hesitations, even, middle gap) of the last round of a trace; None when it had a mistake."""
            at = max((i for i, e in enumerate(trace) if e[0] == "round"), default=-1)
            last = trace[at + 1:]
            hits = {e[1]: e[2] for e in last if e[0] == "hit"}
            if any(e[0] == "miss" for e in last) or len(hits) < 2:
                return None
            pairs = learner.gaps([hits.get(i) for i in range(n)], file_times(starts, range(start, start + n)))
            return learner.hesitations(pairs, flow)

        def run_grade(k, slips, times):
            """Part k in the run that opens the lesson, graded 1 to 4 for memory: a named or skipped
            note is a note forgotten, wrong keys found again are slips (piano_learner.recall_grade),
            and the hesitations. The pause into the part's first note is not one: that is where a
            part is called up from memory. Its fluency moves on the way."""
            g, part = groups[k], parts[str(k)]
            named = any(j in self.run_named for j in g)
            # a note passed over is a note forgotten, wrong keys before it or not; a slip with no
            # wrong key recorded (from before the skips were kept) is one too
            gone = getattr(self, "run_skipped", set())
            skipped = sum(1 for j in g if j in slips and j not in self.run_named
                          and (j in gone or j not in self.run_wrong))
            wrong = sum(self.run_wrong[j] for j in g if j in slips and j not in self.run_named
                        and j in self.run_wrong and j not in gone)
            idx = list(g)
            pairs = learner.gaps([times.get(j) for j in idx], file_times(self.starts, idx))
            hes, even, mid = learner.hesitations(pairs, part.get("flow"))
            if pairs and not wrong and not named and not skipped:
                learner.update_fluency(skills, hes)
                learner.update_flow(part, mid)
            return learner.recall_grade("memory", wrong, named, hes, even, skipped)[0]

        def check_tired():
            """After a round that went right: once the mistakes clearly rose since the start of the
            lesson, it says this is a good place to stop. Once, and only says it."""
            nonlocal tired_said, tired_look
            if tired_said or len(self.outcomes) - tired_look < learner.TIRED_EVERY:
                return
            tired_look = len(self.outcomes)
            if learner.tired(self.outcomes):
                tired_said = True
                log("The mistakes are rising: a good place to stop. No more new parts, and a step slower")
                ui(stop_hint=tr("Good place to stop: end on this one"))
                self.reply(tr("Good place to stop: end on this one"))
                if self.auto_tempo and self.speed > SPEED_MIN:
                    self.speed = max(SPEED_MIN, self.speed - SPEED_STEP)

        def micro_drill(k, i):
            """The step into note i, which keeps going wrong, alone: the note before it, note i, and
            the one after it when that is still in the part. With the numbers, then once from memory."""
            nonlocal drills
            drills += 1
            idx = [j for j in (i - 1, i, i + 1) if j < len(notes) and (j <= i or j in groups[k])]
            seg = [notes[j] for j in idx]
            # the move is named by the numbers on the two keys, as the screen shows them
            title = tr("🎯 Part {k}: practicing the move between note {a} and note {b}",
                       k=k + 1, a=label(notes[i - 1]), b=label(notes[i]))
            ui(drill={"part": k + 1, "notes": [j + 1 for j in idx]})
            try:
                if IS_DEVICE:
                    self.lead(seg, idx[0], title)          # the device learns by ear: the step heard, then led in gold
                else:
                    self.with_numbers(seg, idx[0], title)
                if self.without_numbers(seg, title, idx[0]):
                    learner.step_drilled(brain, learner.step_keys(song, notes, i), time.time())
            finally:
                ui(drill=None)

        def practise(k, title, drill=True, new=True, join=None):
            """cycle() for part k, with its tricky step drilled alone first when it has one (unless
            drills_first already did). What the rounds showed is kept: the steps that went wrong,
            the hesitations, and how fluent the last round was. new: a part learned now; a part
            known before that slipped starts from later rounds (ear_rounds)."""
            g = groups[k]
            i = learner.weak_step(brain, song, notes, g, time.time()) if drill else None
            if i is not None and drills < DRILLS_MAX:
                micro_drill(k, i)
            self.trace, self.helped = [], 0
            try:
                fails = self.cycle([notes[j] for j in g], g[0], title, new=new, join=join)
            finally:
                trace, self.trace = self.trace, None
                self.part_helped = self.helped           # the joined parts after it are not this part's help
            missed_steps(song, notes, g[0], trace, self.starts, parts.get(str(k), {}).get("flow"))
            got = round_flow(trace, g[0], len(g), self.starts, parts.get(str(k), {}).get("flow"))
            if got:
                learner.update_fluency(skills, got[0])
            check_tired()
            return fails

        def drills_first(ks):
            """The tricky steps of the parts about to be practiced, one of each in turn (A, B), then
            the parts themselves: steps mixed with each other are kept longer than steps repeated in
            a block (interleaved practice)."""
            for k in ks:
                i = learner.weak_step(brain, song, notes, groups[k], time.time())
                if i is not None and drills < DRILLS_MAX:
                    micro_drill(k, i)

        # No warm-up: a lesson opens on the song it was started for. The warm-up played a part of another song
        # first, and a lesson stopped during it left that part fading, so every lesson opened on the same other song.
        # Parts of other songs at the end ("Before it fades") went too: it did not help
        items = []
        if learned:
            items.append(tr("the last parts learned, on your own" if learned > OPEN_PARTS else
                            "everything learned so far, on your own"))
        if new:
            items.append(trn(len(new), "{n} new part", "{n} new parts"))
            if plan.get("new_why") == "fading":
                items.append(tr("one new part fewer than usual: some parts are starting to fade, and the lesson makes room for them"))
            elif plan.get("new_why") == "solid":
                items.append(tr("one new part more than usual: everything learned so far is holding well"))
        if learned or new:
            items.append(tr("all of it again at the end, with today's part in it"))
        if due:
            items.append(trn(len(due), "{n} part is not steady yet, and the run at the start is what settles it",
                             "{n} parts are not steady yet, and the run at the start is what settles them"))
        where = start_position_text(self.hands["opening"]) if self.hands else ""
        today_txt = "\n".join(f"• {item}" for item in items)
        self.reply(tr("🎹 Piano lesson: {song}\n📚 Learned: {learned} of the song's {total} parts\n\n"
                      "Today:\n{today}{where}",
                      song=song, learned=learned, total=len(groups), today=today_txt, where=where))
        ui(song=song, pos=learned, total=len(groups), msg="", wide=past_the_keys(notes))
        done_new, fixed, score, stopped = 0, [], None, False
        reviewed = 0
        run_before = run_after = None   # the two measured runs: before the new parts, and after them

        base = base_speed(settings)
        log(f"Tempo: {'adapts, starting from the pace' if self.auto_tempo else 'fixed'} at {base}%")

        def part_speed(k):
            if not self.auto_tempo:
                return base
            # a tired lesson goes on a step slower
            return clamp_speed(base + parts.get(str(k), {}).get("adj", 0) - (SPEED_STEP if tired_said else 0))

        def keep_speed(k, fails, started):
            """The part's speed for next time: a little faster only after two practices in a row
            clean at the first try, a little slower after two failed rounds or more (unless cycle()
            already slowed down during them), else the same."""
            if not self.auto_tempo:
                return
            sp, part = self.speed, parts[str(k)]
            if fails == 0:
                part["clean_in_row"] = part.get("clean_in_row", 0) + 1
                if part["clean_in_row"] >= 2:
                    sp = min(SPEED_MAX, sp + SPEED_STEP)
                    part["clean_in_row"] = 0
            else:
                part["clean_in_row"] = 0
                if fails >= 2 and sp >= started:
                    sp = clamp_speed(sp - SPEED_STEP)
            part["adj"] = sp - base

        def measure(upto, first):
            """One pass of the song so far: the player alone, then the same with the band.

            The run without the band is the one that is read. The band does not lead the
            player, but the chords under the melody are themselves a reminder of what comes
            next, so a part is measured where nothing is helping it. The run with the band
            follows right after, for the music, and is the one that gets the score.

            Only the run at the start of the lesson moves a part's count. It is the honest
            one: the part was last played a day or a week ago and nothing has warmed it up.
            The run at the end comes minutes after practicing the same notes, so it says
            how the lesson went, not whether the part will still be there tomorrow.
            """
            nonlocal score
            end = groups[upto - 1][-1] + 1
            adjs = sorted(parts[k].get("adj", 0) for k in parts)
            self.speed = clamp_speed(base + adjs[len(adjs) // 2]) if self.auto_tempo else base
            heading = learner.next_speed(rec.get("pace"))
            if self.auto_tempo and heading is not None:
                self.speed = clamp_speed(heading)      # where the player's runs are heading, not the last one
            short = first                # one opening run, on your own, of the last parts only (the
                                         # lesson screen too, as on the Armonico Pi; the band plays in the run at the end)
            from_k = max(0, upto - OPEN_PARTS) if short else 0
            if short:
                # an older part that is not steady yet, or is fading, is still read in the opening run: from the
                # first such part on, so a part that left the last 3 is not left without its count
                weak = [k for k in range(from_k) if needs_review(parts.get(str(k), {})) or
                        (learner.recall_now(parts.get(str(k), {}), time.time()) or 1.0) < learner.TARGET]
                from_k = min([from_k] + weak)
            off = groups[from_k][0] if from_k else 0
            alone = (tr("▶ The last parts learned, on your own") if from_k else
                     tr("▶ Everything learned so far, on your own")) if first else \
                tr("▶ Everything, with today's part, on your own")
            stage = "recap" if first else "final"
            ui(phase=stage, band=bool(self.band))
            self.stage("review" if first else "together")
            self.run_with_band(notes[off:end], offset=off, band=False, title=alone)
            rec["pace"] = learner.update_pace(rec.get("pace"), self.run_held)
            slips, reached = set(self.run_slips), self.run_reached     # by their places in the song
            judged = [k for k, g in enumerate(groups[:upto]) if k >= from_k and g[-1] < reached]
            slipped = [k for k in judged if any(j in slips for j in groups[k])]
            clean = len(judged) - len(slipped)
            if first:
                times = dict(self.run_hits)
                for k in judged:
                    gr = learner.update_memory(parts[str(k)], run_grade(k, slips, times), time.time(), w)
                    learner.log_review(brain, pid(song, k), time.time(), gr)
                    learner.update_skills(skills, skills_of(k), k not in slipped, skill_seen, pid(song, k))
                    schedule(parts[str(k)], k not in slipped, time.time())
                save_progress(progress)
            for j in slips:                  # the steps into the notes that went wrong
                if 0 < j < reached:
                    learner.step_error(brain, learner.step_keys(song, notes, j), time.time())
            if judged:
                self.reply(tr("On your own: {clean} of {n} parts clean", clean=clean, n=len(judged)))
            if self.band and not short:
                # a breath between the two runs: the next one used to start the moment this
                # one ended, with nothing on the screen to say what had just happened
                if judged:
                    ui(msg=tr("{clean} of {n} parts clean. The same again, with the band",
                              clean=clean, n=len(judged)))
                ui(phase=stage + "_breath")
                self.pause(BEFORE_BAND_RUN)
                self.drain()                 # a key pressed in the breath is not part of the next run
                ui(phase=stage + "_band")
                with_band = tr("🎻 The same with the band") if first else \
                    tr("🎻 Everything in one go, with the band")
                score = self.run_with_band(notes[:end], band=True, title=with_band)
            if first:
                ui(msg="")                  # the first new part follows the opening run at once (its pause went)
            else:
                # the run that ends the lesson: a short, named pause, so the screen does not look stuck
                ui(msg=tr("The full run is done. Well done"))
                self.pause(END_RUN_PAUSE)
            self.drain()
            return {"parts": len(judged), "clean": clean, "slipped": slipped}

        try:
            # 1. what is still there from the last lessons, before anything new is added
            run_before = measure(learned, True) if learned else None
            ks = learner.drill_order((run_before or {}).get("slipped", []), parts, time.time())[:DRILL_AFTER_RUN]
            ui(phase="drill")
            drills_first(ks)
            for k in ks:
                fixed.append(k + 1)
                self.speed = part_speed(k)
                started = self.speed
                fails = practise(k, tr("🔁 Part {k}", k=k + 1), drill=False, new=False)
                learner.update_skills(skills, skills_of(k), fails == 0, skill_seen, pid(song, k))
                keep_speed(k, fails, started)
                save_progress(progress)
            # 2 and 3. new parts, each one connected to the one before it; none once the lesson is tired
            for k in new:
                if tired_said:
                    log(f"Tired: part {k + 1} waits for the next lesson")
                    break
                g = groups[k]
                seg = [notes[j] for j in g]
                fing = self.fingers(g[0], len(seg))
                self.reply(tr("🔹 Part {k} of {n}: {keys}", k=k + 1, n=len(groups), keys=labels(seg))
                           + (tr("\nSuggested fingers: {fingers}", fingers=', '.join(fing)) if fing else ""))
                self.speed = part_speed(k - 1) if k > 0 else base
                started = self.speed
                ui(phase="new")
                self.stage("new")
                self.piece = tr("🔁 Part {k}", k=k + 1)
                # the lesson screen joins it to the part before in its round from memory; the Armonico Pi learns
                # it by ear and joins the two in a round of their own after it
                join = [notes[j] for j in groups[k - 1]] if k > 0 and not IS_DEVICE else None
                fails = practise(k, tr("🔹 Part {k} of {n}", k=k + 1, n=len(groups)), join=join)
                self.piece = None                # what follows joins two parts, and is its own row
                if k > 0 and IS_DEVICE:
                    both = groups[k - 1] + g
                    pair = [notes[j] for j in both]
                    if not self.without_numbers(pair, tr("🔗 Parts {a} and {b}", a=k, b=k + 1), both[0]):
                        self.cycle(pair, both[0], tr("🔗 Parts {a} and {b}", a=k, b=k + 1))
                learner.update_skills(skills, skills_of(k), fails == 0, skill_seen, pid(song, k))
                parts[str(k)] = new_part(time.time())
                learner.start_memory(parts[str(k)], learner.weakness(skills, skills_of(k)), time.time(), fails,
                                     getattr(self, "part_helped", 0))
                learner.log_review(brain, pid(song, k), time.time(), 0, parts[str(k)]["D"], parts[str(k)]["S"])
                keep_speed(k, fails, started)
                learned += 1
                done_new += 1
                rec["new_today"] = rec.get("new_today", 0) + 1
                rec["learned"] = learned
                save_progress(progress)
                ui(pos=learned)
            # 4. the same song again, now with what was learned today in it. A melody is
            #    remembered forward, from its first note, so a part is judged where it is
            #    really played, in order, and never as a piece pulled out of the middle.
            run_after = measure(learned, False) if learned else None
            reviewed = (run_before or run_after or {}).get("parts", 0)
            ks = [k for k in learner.drill_order((run_after or {}).get("slipped", []), parts, time.time())[:DRILL_AFTER_RUN]
                  if k + 1 not in fixed]     # not the ones already practiced before the new parts
            ui(phase="drill")
            drills_first(ks)
            for k in ks:
                fixed.append(k + 1)
                self.speed = part_speed(k)
                started = self.speed
                fails = practise(k, tr("🔁 Part {k}", k=k + 1), drill=False, new=False)
                learner.update_skills(skills, skills_of(k), fails == 0, skill_seen, pid(song, k))
                keep_speed(k, fails, started)
                save_progress(progress)
        except Stop as s:
            stopped = s.reason
            self.reply(tr({"alarm": "⏰ The alarm took over, the lesson stopped",
                           "stop": "⏹ The lesson stopped",
                           "idle": "⌛ Nothing was played, the lesson closed",
                           "unplugged": "🔌 The keyboard disconnected, the lesson stopped. Progress is saved"}[s.reason]))
        except (OSError, IOError) as e:
            stopped = "unplugged"
            self.reply(tr("❌ The keyboard disconnected in the middle: {e}", e=e))
        finally:
            rec_id = None
            if RECORDER is not None:
                RECORDER.stop()
                rec_id = RECORDER.save()
                RECORDER = None
            secs = int(time.time() - began)
            self.trace = None
            try:
                if learner.refit(brain, time.time()):     # the player's own curve, at most once a day
                    log(f"Memory curve fitted to the player: {brain['fit']}")
            except (TypeError, ValueError, KeyError, OverflowError) as e:
                log(f"The memory curve was not fitted: {e}")
            save_learner(brain)
            try:
                add_history({"song": song, "start": int(began), "secs": secs, "new": done_new,
                             "fixed": len(fixed), "score": score, "learned": learned,
                             "total": len(groups), "mistakes": sum(self.mistakes.values()),
                             "reviewed": reviewed, "run": self.run_detail,
                             "stopped": stopped or None})
            except OSError as e:
                log(f"The history was not saved: {e}")
            after = song_plan(dict(rec), len(groups), settings, time.time())
            ui(mode="idle", song="", wide=False, title="", seq=[], midi=[], demo=-1, expect=-1, rounds=[], round_now="", round_done=[], round_sub="",
               pos=0, total=0, msg="", fing=[], drill=None, stop_hint=None,
               phase="", band=False, counting=False, why="", run_pos=0,     # why: a lesson stopped mid-part kept its
               # line, and the next lesson's opening run showed it on the device
               summary={"id": int(time.time()), "song": song, "learned": learned, "total": len(groups),
                        "new": done_new, "new_today": rec.get("new_today", done_new),
                        "fixed": fixed, "score": score, "secs": secs,
                        "reviewed": reviewed, "run": self.run_detail,
                        "run_before": run_before and {k: v for k, v in run_before.items() if k != "slipped"},
                        "run_after": run_after and {k: v for k, v in run_after.items() if k != "slipped"},
                        "band": bool(self.band), "states": after["states"],
                        "mistakes": self.mistakes, "stopped": stopped or None, "recording": rec_id,
                        "weakest": learner.weakest(skills, {n for n in learner.SKILLS if skills.get(n) != skills_before.get(n)}
                                                   & ({"fluency"} | {n for k in range(len(groups)) for n in skills_of(k)})),
                        "drills": drills, "tired": tired_said,
                        "next_part": next_part_teaser(notes, rhythm, groups, learned),
                        "complete": learned >= len(groups) and not stopped})
            rec["learned"] = learned
            rec["last"] = int(time.time())
            if score is not None:
                rec["score"] = score
                self.pub(TOPICS + "/game/score", str(score), retain=True)
            try:
                save_progress(progress)
            except OSError as e:
                log(f"Saving failed: {e}")
            FLAG_GAME.unlink(missing_ok=True)
            self.close_ports()
            self.status("idle")
            self.publish_practice()             # after the save: the parts due follow the new schedule
            trim_heap()                         # the lesson's song, trace and plans are gone: their memory back to the system
            piano_addons.call(ADDONS, "lesson_done", self, score, stopped, secs, log=log)   # the add-ons' step after a lesson
        if stopped:
            return                      # the stop message already said it all; a summary would mislead
        lines = [tr("🏁 {song}: {learned} of the song's {total} parts learned", song=song, learned=learned, total=len(groups))]
        if run_before:
            lines.append(tr("At the start, on your own: {clean} of {n} parts clean",
                            clean=run_before["clean"], n=run_before["parts"]))
        if run_after:
            lines.append(tr("At the end, on your own: {clean} of {n} parts clean",
                            clean=run_after["clean"], n=run_after["parts"]))
        if done_new:
            lines.append(tr("New parts in this lesson: {n}", n=done_new))
        if fixed:
            lines.append(tr("Slipped and practiced again: parts {parts}", parts=', '.join(map(str, fixed))))
        if tired_said:
            lines.append(tr("Mistakes rose toward the end: next time, a good place to stop is right after a success"))
        if score is not None:
            d = self.run_detail or {}
            extra_txt = tr(", rhythm {rhythm}%", rhythm=d['rhythm']) if d.get("rhythm") is not None else ""
            lines.append(tr("In one go with the band: notes {score}%" if self.band else "In one go: notes {score}%",
                            score=score) + extra_txt)
        if learned >= len(groups):
            lines.append(tr("🎉 The whole song is learned. Every lesson from now on plays it through and works on the weak parts"))
        elif done_new:
            lines.append(tr("The next lesson can start right away, with the next parts"))
        self.reply("\n".join(lines))

    def list_lessons(self, chat):
        """Every song there is: the shortcuts and every MIDI file in the folder.

        Songs already started come first with how far they got; the rest are listed by name
        only, on as few lines as possible.
        """
        progress = load_progress()
        names = list(load_shortcuts())
        taken = {n.lower().replace("_", " ") for n in names}
        for f in sorted(MIDI_DIR.glob("*.mid"), key=lambda f: f.stem.lower()):
            if f.stem.lower().replace("_", " ") not in taken:
                names.append(f.stem)
                taken.add(f.stem.lower().replace("_", " "))
        started, fresh = [], []
        for name in names:
            rec = progress.get(name)
            if isinstance(rec, dict) and rec.get("learned"):
                song, notes, rhythm, *_ = load_song(name)
                total = len(phrases(notes, rhythm)) if notes else "?"
                started.append(tr("• {name}: {learned} of {total} parts learned", name=name, learned=rec['learned'], total=total))
            else:
                fresh.append(name)
        lines = [tr("🎹 {n} songs", n=len(names))]
        if started:
            lines += [tr("\nIn progress:")] + started
        if fresh:
            lines += [tr("\nNot started yet:"), " · ".join(fresh)]
        lines.append(tr("\nTo start: /lesson <name>"))
        self.reply("\n".join(lines), chat)

    def run(self):
        log("Lesson engine started")
        if not _SONG_WARM["started"]:
            _SONG_WARM["started"] = True
            threading.Thread(target=_song_warm, daemon=True, name="songs-warm").start()
        if hasattr(signal, "SIGUSR1"):         # not on Windows
            faulthandler.register(signal.SIGUSR1, all_threads=True)
        global LIVE_OUT, ENGINE
        LIVE_OUT = LiveOut(self)
        ENGINE = self
        ui(volume=load_volume())
        if code_on():
            log("The lesson screen asks for a code. It is shown by: armonico code, /pianocode in Telegram")
        start_ui()
        threading.Thread(target=self.watchdog, daemon=True).start()
        threading.Thread(target=self.practice_clock, daemon=True).start()
        FLAG_GAME.unlink(missing_ok=True)
        self.mq.connect_async(MQTT_HOST, MQTT_PORT)
        self.mq.loop_start()
        while True:
            action, chat, args = self.cmds.get()
            try:
                if action == "lesson":
                    self.lesson(chat, args)
                elif action == "lessons":
                    self.list_lessons(chat)
                elif action == "getmidi":
                    self.get_midi(chat, args)
            except Exception as e:
                log(f"Command {action} failed: {e!r}")
                self.reply(tr("❌ {action} did not go through. The log has the details", action=action), chat)


PAGE = """<!DOCTYPE html>
<html lang="en" data-theme="anime">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Armonico</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20viewBox%3D%220%200%20120%20120%22%20width%3D%22120%22%20height%3D%22120%22%3E%3Cdefs%3E%3ClinearGradient%20id%3D%22ailight%22%20gradientUnits%3D%22userSpaceOnUse%22%20x1%3D%2212%22%20y1%3D%2217%22%20x2%3D%22108%22%20y2%3D%2258%22%3E%3Cstop%20offset%3D%220%22%20stop-color%3D%22%238AD6FF%22%2F%3E%3Cstop%20offset%3D%221%22%20stop-color%3D%22%231D6BE0%22%2F%3E%3C%2FlinearGradient%3E%3C%2Fdefs%3E%3Cpath%20d%3D%22M4%2050%20L60%203%20L116%2050%22%20fill%3D%22none%22%20stroke%3D%22%23E2B04A%22%20stroke-width%3D%225%22%20stroke-linecap%3D%22round%22%20stroke-linejoin%3D%22round%22%2F%3E%3Cpath%20d%3D%22M21%2060h17.25v46a5%205%200%200%201-5%205h-7.25a5%205%200%200%201-5-5z%22%20fill%3D%22%23EEF6FF%22%20stroke%3D%22%230E2A47%22%20stroke-width%3D%222.4%22%2F%3E%3Cpath%20d%3D%22M41.85%2060h17.25v40a5%205%200%200%201-5%205h-7.25a5%205%200%200%201-5-5z%22%20fill%3D%22%23E2B04A%22%20stroke%3D%22%230E2A47%22%20stroke-width%3D%222.4%22%2F%3E%3Cpath%20d%3D%22M62.7%2060h17.25v46a5%205%200%200%201-5%205h-7.25a5%205%200%200%201-5-5z%22%20fill%3D%22%23EEF6FF%22%20stroke%3D%22%230E2A47%22%20stroke-width%3D%222.4%22%2F%3E%3Cpath%20d%3D%22M83.55%2060h17.25v46a5%205%200%200%201-5%205h-7.25a5%205%200%200%201-5-5z%22%20fill%3D%22%23EEF6FF%22%20stroke%3D%22%230E2A47%22%20stroke-width%3D%222.4%22%2F%3E%3Cpath%20d%3D%22M34.05%2060h12v26a3%203%200%200%201-3%203h-5a3%203%200%200%201-3-3z%22%20fill%3D%22%230B1A30%22%2F%3E%3Cpath%20d%3D%22M54.9%2060h12v26a3%203%200%200%201-3%203h-5a3%203%200%200%201-3-3z%22%20fill%3D%22%230B1A30%22%2F%3E%3Cpath%20d%3D%22M75.75%2060h12v26a3%203%200%200%201-3%203h-5a3%203%200%200%201-3-3z%22%20fill%3D%22%230B1A30%22%2F%3E%3Cpath%20d%3D%22M12%2058%20L60%2017%20L108%2058%22%20fill%3D%22none%22%20stroke%3D%22url%28%23ailight%29%22%20stroke-width%3D%2210%22%20stroke-linecap%3D%22round%22%20stroke-linejoin%3D%22round%22%2F%3E%3C%2Fsvg%3E">
<link rel="apple-touch-icon" href="data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAALQAAAC0CAIAAACyr5FlAAAvB0lEQVR4nO19eYBcVbF+1Tl37WW2ZLLv+waBgIgoIAKKgiyKyCYgKoqoD4HA++lzR58mIIsPUPCBiuKCyqI8FFlkR5A9K0nISrbJ7L3c7VT9/ri3e7p7pieTpJOZTvpL/ujp7jlz7r3frfNVnaq62J0NoIYa+oIY7AnUMHRRI0cNZVEjRw1lUSNHDWVRI0cNZVEjRw1lUSNHDWVRI0cNZVEjRw1lUSNHDWVRI0cNZaEN9gQGH8wKUZLXSW2vAqJoOlTodeGbgz21QcaBTQ5mBkKU3o7X1KpbpNfKwL7erM28TB82n1khCEAc7FkOGvAA3pVlAABAb+PD/qrbBXLWZwCwdUEM2vRLzPEfzn9nEGc5iDhgycHhJXfeulPf/lBXOmBg7PkA6+Ka13yyPfPiwi8faDgQycGkUEj2M86ym+z0y+0pxUSI3PMFRhSiMSGdxOHm7K+gHgt/ZRDnPCg48MjBClCq9BZ36SLb39CeIgQVfQIIABgtJcAgGxMiq0+w5l0jYqPCXxy0aQ8GDjBysAKUftsSf9n1GnWmMowYMYMYJAIgKAKRW0OYZSKGgajX51ypN8070Phx4JCDmRlRuO88plbfxipwfBY5I0EAli5cnxDR1NDxGXs+QktHlJqcdqk59nhmQsQDRIIcIOTIyc/Vv9a2/DmVJcUkej6TMRNA2nLuNQAyWPpDQem0A/nlhgA0FHFbqNEfM6edXzjg/o0DgBxMgIKU6y6/2e76V3vKZ4K8/CSQDXHhyZH63Ku1ukkAEHRvCJYtNoLN7SkSeTnCiAIaE3o2+W5zzleENMNhB+uY9g32c3KEgU6VbfGWLra8Ne3dBfKTAVA2JWXWnmPOvVIY9cwKABAled3O0h/Hsm+2dyvmHkeGQTYmhWNMNeYulHbzfh9F3a/JwQpQBh0rvGWLddXeleG8JSAGIbAhoTn1x1mzL0Uh85aAmRAFM7kr7jDbHulMBwSc93MJZH0MPdlozFmoNczavyXq/koOBmZA4W15Olj5E2Av6xXJT12gaQiYcL45+eMADAz5lQYhDKszonDXP0Bv/yJQ5CnOLyEEaBsCUNdmfMkYcwwwwX4qUfdHcnAUsHDX/B7f+X3WVQEVXdqYIUCYctZXjJFHARMDEqMQPZdXEQhkCLddtr8YLL9RcDbjFktUgbYpefzZ5uSz8vTa54e6d7HfkSOSn4G74n/szqfb04oUFcYt6uLoa8O1OQv1+unAilHmL6mnAJgNLXqDATBcmLre9pcsMqilM0WFcREhRWNcZhuONWdeKqS+/0nU/YscrAAlue3uksW2u7KtmwBUfscEQDYlRdaYYcy7SlrDgBWBFAhuwM9s5De2c0sqAKIRdca8Zjh6PJq6IAYBClAqt91dcn3MXdHWrXqPmTZnWvOukmbTfiZB9iNyhNHPzjX+skVmsKMjTQILHFEJjXEtW3e0Ofuy8C5XICTC+g76zVJuIyNwSQU+M6DUpS6GSe/8g3hyo6YYJBCgYFLOilusjic7UgER560RcegMN+tzF2r1U/cnfuwf5GAmQiG9bc+plT9B5WS8Un0QM6Uad5Y15ezo2yykgNe3qt8sA5815aQVMxCwQCRmYDQSGvgXHYyHjtEUgcAoMOqsvVdsuMfxyC/QMWEYjdDUZ12ujzySSaEQ+4FErX5y5JwFd/19vPZXnl902QjQ1hGEoc28zBh9LDAxCmBAhH+uDR5cK5XnMwXEyAzMzAwQKlomFhpK42Mz1InTdWJABGQCFN6WZ4JVN4Mq8oAYURegawImXWBNOiMfrR+cc1IhVDc5opgEKXfFz8z2xzrSxQYfZJ2Nvmg05i3UGmYxKwYhEAHgvhXquRbDTac5UIyCmUOHgxmYI+eDSYEQml139KjsOfMNACBmAQQo/c6VwdLrdNXamWZRJFGxIaa5w04wZ34+DJZUNT+qmRyh/PQ63SU/tp0lbd0EvaKZWX2KMXehFhvRIz99+s0yXpEyvO4UKWZAhpzNiPjBzAihESEGBC1eP6c++7nDdFPHHonq7HCXLLa91e2FspcRUDQlZdaeZ869Qhh1VS1BqpYcoZPZvc5bsshU2wqdzKJ9kNlfEZoJTARCILRl6Rdv8lbPcLu7GcKlBJghCnv18Tr6QYs3jLGcLx4hhselIpAYOsyet/wnVtdz7SnFxD28ZFmfEK42yph7tZacWL38qEJy5LOCW/6tVtyIlM4U7KAygEBM2DIYfYY17VMAwBzGymF9B/1qKXQp3U93E4jQNuR4ULKs5D+K3gcmadUlteDSd8G04ZoikCK307vmN9rmP6WySnGRRI1boDCuzf6q0XxYleYqVxk5mAkBAdHd8Fe1+n8Vsa965V6g1GZcaow9oScMDvDaNvWHt9ALULlZAhGuI7mlhIukRv6jHD/C10AK9Zgu4OIFcMQEnRgQGIEhzBFZdRtTUY4IA+oaCkRt2mfNCScXzKVqUE3kyOu77Irbzda/d2UCIs7fjAQyaaMSSW32Vfqwg4AVgwQARHhig3p4nRa4HpHPLEpsAzOWWVYYAIu5ogB1oZlnzlEfmWXk+EGA0m9b6i+7TqfOrmzP9h4DCIF1tuY3f9ic+dnCQ6gKVA05wv1x9tPO0hvszGttKR8K0jKifE9tvHnQNTI2Oh8XZ+b73+IX23Q3lSZFAKKXbSh5jQVLTC8TAgBEIIRmNRwzNnvh4QZEOzn5vNTFtr++KC81zFVOykzsEGv2V4URr6KN/iohR5gVnNrkLl1sBZvau4uinyCgKaFn4wusOZejHsvLT8fn3yxXa7Km25VmYgKMbEaPvGBg7FlWCglRyo8C08IsEESscW5j9otHarYRRtkJUHCQdZbdZKf+XcJdAtmYEI4+3py7UMbHVotErQZyhHHx1teDZddLSqUcLpKfgMniGhNiFAitGbp7GWwPdLcrlaNFz/UukJ9cYBsIAJjzXgzn3i95DQwsmESsaYyVvfx92oikLJKoq+7St/21O0wEyR8EyISFgUjoc67Shx1cFfwY4uTIFaVt+nuw6nYi5QVcUDqAhoZCoDbtEmP8hyM3BlAirOugX6+AlNL9TIpZFEvOPmwDMCATGDFmIDdDhVIj+hWMWJTjCgMIJjTrkpr3lfdqM0eEUXbGMFtg49/UmttJkRsU5pGgpSEKKWd8wRx74tAvpxvK5MjfiL/Qtz3YnVHERTdi3AIScTnrCqN5QVQMzSAQXttGf1wFvkLlOaFjUsZNLfJU9UT9KJEi5q0q6XV1ECOXMRs9SwwAkELN1gR8/t3yqMl6OIHQKng7XlPLrxeUSvfpaY863Zp+QeFhDkEMVXIwAQr2s87ym+3USyVZwQyyISFcOUafu1BLTggdkzCI8M916pHNhu84RAGw4AIq9G02iBFBj9dNjbufP1wC4s9e8ld2WV5XJzFzZEKwgB+RZMmZEGBQAJrQ7bMOotPnGeGwYZQ9SG30ly42g3f6zlVOvMua8xXU7CGbCDIkyRHKz8wWb8l1lr+uD/GfkFn7YHPeFUJPMClGKRCI+YFV/Eqn7qWyKtoxKYxulUoNAAy3TzU7eUSze848KUSUInjP68EzW6wg3aVUtPPSO/IRWZCQH0QohLQb3j8++5kjTYGoiAUQCkl+t7v0RjvzWnuKCosuo1xlbZIxb6EcquV0Q48cYVy8fZm3dHFJ2IAIpIZ1Mc0b/kFzxiWImJefWZ9/txLWOprTlaFoc6Q3J0r4oQA1adgnT/ZOmq5HlgGRGQTCw2/5963QAi9LymcQPXai3BITujB207ym9H8cY8ZNQRzmGiIzOytvN1sf6coEKmCRsxHEsi6GgWzQ51ylNc4ZgvwYUuSIsoLdzY+rt24FCrJ+6Z64JoWYfJE56bTcRRECYUda3fMWtgS625XObaTlbEZfagMYABRqtkQ+fx4cPlaLduSjSUDIjxc3+ne9Ap4C5WYIQ3704fTmlhhmBoGEVuPYmLvw/dqo+lyUnQEQ3fUP0tt3Bor9yHcC6Mko0OWML5pjjhtqucpDhhzM4daDu+YesfmPmWwQMJRm0whbn3W5PuIIZoUoQpuxtoN+uwoySvcz6R75Wd4ryW2UJBPCu3g+Th0mVVglW4zwzdWt6pYXqMvXVLZLsSiMdkT/epkQgQR6Mqn7Vxyrzx2th/xgDnOVXwpW3CCoV64yYsyWNOYT5tRzCk/FoGNokINzm5wrbrE6ny0tSmPZkCgoSgt36hkEwqvb1H1vY0BCeQ7vRH5Gr5FJi9eNNNzPHiKGx0WfzAgRftSSUj95PngnGwtSbYqxQHmUBkLyKhVYgWZrEr74Hu3Y6UYuUSjMVV7nL11kqG0dqd5ZjHqm7ihr9peHTq7yECAH59Ij3lwc81e3dRf1REAQjUmZsWabc6+UZgOzgpxj8vhG+ucW3XccUopze2lFkrNgWcnf4FoiOTPuXniwsAyhiKXo7x4Nv+D4fNsL3pvtMZVqV4oJsEiN9vEaQ0EjdPvsg+kTCyzORdkRpXI7/KXXW87y9m7FQBitS5DLf55uzLtKWsOHggQZbHJEWcGr/KWLDNXalS7uiSBFfUy6TceZM6OitDAuTgz3r6Y3U7rbnVWKGRCKbEZhgDxHF1IghG4njmp2zpyrw4DDC/mv3f2y9/gG28+0kyIGUbCsFAbHergCRIBC2A3HTXS+eLQlBOYTQZiUu/I2s/2JklzlsHLCk8OMeVdrddMHnR+DSI5Ifnrbng1W/ATJzXjUT1EaMxMIiZDx6Q+rYL2nu51ZFXqkfcjPQg8WmRUKXWj6R6eo46dozAC4C6ovvPaI8H/LvN8tEcp3SXnMolCKFgVPC1SqQEZr2MHDs1cebyYtQQwIuVzldX/E9b9xvdKk15ghWJjarC8bI987uBJ1kMjBUVGas/aPuKH0BDFI24CSExTKz5Y0/W41tinN7c707JjsRH4qocc0pPPmwiGjZNibZVcFHzMQsxT44nrvpy+yG4RRdtHLcylQqcDAGAXErMYxcfdrJ+jjmvScC8OAwt/+nL/8ZiQ3W5wuH94YPOE8a/KZ0WEMhkQdDHJwvgzkNquj1LQSy/q48LVh2pyr9fppwIpBMKBAWN1O976NDml+JlOcypW3EyWvAZmknUwI9+KDxcQGEYW3dxeRC7MjuPHpoN0zyOlUJAqWFWbGkuUm5CgCgZ5I6sHVxxvzxxvRLkyUq7zKX7LIoF65ymGdd8Nx1qyiOu99iX1NjqgnQk6UtXUrYJW/KzgUZeZMY95V0mxiVoAyjDq8vI3+sgFVgOS7VCg/c0Hu3iYEmPREcrThffpgbLT7c0wGDkUgBbSk1I1PB+u7rSDTpgh7y9KeueWWGGACaUrELx+rnzDbpNB0hhLVafWWXme5b/XZIaJQjO/jRJB9S47Qnet8219+nRFs7UgX9kRA0asojUGE4uCxDerZVsNLO0Q5+VnghvQR6SJGRD0Rn53wzp2LpranNqMQ4VCOT7c8473SEgsybRRwtJELULysQAFdGICAJRrxcw+l846wo2gbhG687664xe58uj0VUFTGDRD1lkFPG6XP6XHjK3MYA8C+IgeHoUvhb3/RL1+0TmPPsqaeHV7k0DEJiB9YCysymtPlFFYSlJcaGGoUzY4f1eyeMUuDATsmu3Y0CADwy385f3vb8rMdrBSDLF5iioKn0Y95F2aS89XjYzLnwjAgIjprfivfuTdT3BagJAAIQMC7Lpp2C/uCHGESDaJw1z9Ib98VKPIVFGYF2wYC9hSl5eVnyqN71+DmQHM6s8TAPTk7fUS3gJkBo0o1IU+bSsdM1MK/sTdOZI8Ls9T9xctMgc/KjyrnSk1aqSclkNFsmtvsfP0kqyEmFbEUEPluW54MVt4C5GVLcpUlaFKIKZ82J56aP5974bCKsPfJEclPclfdYewo3XxilskY+qLRmLtQa5xVGP3cmqJ712Gn0tzuLAEWmoqS6Fb+NbJCI2YKOncmzx0pw3V9791jzEAMUsBL67ybn1HZAJWbzofj+l5i8oFaIDQbxsTcb55sThpuhFImivq0L/eXXaer9u7CTpgFm47WjEsAcR/kKu9dckQ5OH63s6Rsi63CorQ8M95qp/vXCYdlkM1SLpWrWGr0uAN5+anFEnXSu3AOjquvpMjoH+F1Xd0SXPeEv8PRe1yYvlVqzyEIJJbxuK6+fpJ1+KQifqjsdnfJIttbW5qugKIxKTP2Qda8K4We2NsSdW+SIypK2+gt/ZGltpRkBfcuSgszMATCS9v4b5tQKabAJxb92GfoOelkJBJjDO+CuVhv7TtmhAiva2taLXrMW9NpqUxbQOVMXdGPwATCQBSXH6efPN8mCjeHo/aH3rKbrO4XSxOdWDYkhauN0edcrSXH71WJunfIESpzlF7LK2rFDWVT5Uafbk27AAByWRkAAI9upBc7dC/tKUWQcwFKTEXReY8ck9ishHfObKFL3MfMCBH+UTfgm//pvLDZ9tOtTMD5XFTI77lwiQkBYCBEM3nOofSZo2PhmwIpfE6Ss+qX2tYHUtk+UyQTctZXjeYFwAr2Tjnd3iBHFNFzN/6fWnMHKS7MCo6K0oSU0y81x55QKD99ggfX8SpHc7scUkCIJaai2GvNreQodMt+7wj3lGkaFPgR+x75P33n85m/rDADp4tYAeVy2YGj+uxeVhCIAFFYTcdNdhaeFDM0kdvoZ0ThbvqHWvVTJuUERRI1TK6W0z5njv9IqGIqrrwrTI6eorS37jS3P9RZ8KgKAGCQiYKitMKs4G6P/7gWtinN6XTKy88iriATSB0RT5tCR40vStgZLIQhFiHwoSXOz55VREHowvRl9kodcoEMZtOcYc53T481xUMXBsNT5Le9GSy7TlJ3KltUloGA9XHNzZVlVFyiVpIcOfmZcZfdaKdf7p012ZAQjjbenHe1jI8pckzS/Kf12EXS7XbyqVy9JWchV4BJmDET/bNn4uzhYm87JgNH3oV5cZ13/eNB2gf2M4qKAnc9wbr869DaMoFZPzrhf+9Ua9rIYomafsddssgKNnX0mVEbX2DOvlwYscpK1MqRIzqGze7SRZa/scwxHGLNuSL/+JKcY8IPbkSXZZAtsBmlZqNYxxHp8XiD8M+fDaOT+1p+DgThdX27xf/BI97WtEFuRxhlL6OceqiDQCxjcZ2/eYr1nmlmOE50ury0u/wGO/1ayQNieu66XClopSRqZchRav0KHPS89fOaP2LN/AyEMTEUAIAA/97Oj2xBFTAHivrSa7nX+aJFRmYjGR+re+fNxqRZmR2TvYHwural1X//zVneZqlsW7/86InjAROjLqS84njz9MMiFwYgWjLclT/XWx7uyhYVkYeP/ihZr/f8EPacHJFucjb9g1b9lFmVtiGQYVFa1IYAEPKS8dFN/EpKc7s9Usz9yc+c2SBGAXoiNifufWKm0MTgOCYDRzg9L6AfP+Y8vd4KMq1MXJzoCn28DlNUQLCRPGdBcNnxydxQOaW//q/Bmv+l/ttPVCIRZA/JwbmitF9pW+8v43FFRWmFIsNT/NcN8LavOV2eUtzLZS25tyKqIKBm20c3ux8KE3aGhsjoH3n63vlc9t7XpXK7iVRYjlvWOc+JKkBEs+nYKdlvnJq0dFEoQbyWl4PlN0hKp90+YwRR45r8Bdo97AE5wqzgwHWX32x3l3lUhT5an3N1WJSWZ0aXx/etxxaW2U43qlrOn5ReGo2ZIdxL0wyBcNpkOmKMHAqOycARXmgh4KE3nJuf9EgRBx5FaQY9d0UvlQrMjMhgNs5tdn9wZrw5qUVJr1F0cb2/dJERbO1Il3n0Ry66uNuJILtLjnB+me3+0sWW93YfUd46mbXnmXOuEEZdocu6JQP3bYA0SzfllpGfXJyfAUAkrZiF/ienw/SmoSg/dwpmJgYp8KV13g/+5qZcwUFaEZYETAtjvlEsJ3RhjPqRcf+HZ8ZmjTECxZrE3IOSu9ylP7adJe1dvfYlEiJrTDHnLZT2iN2WqLtFDiZA0ff+UK7dojPsBGvm5xFFZGBCx6SD//oOeiR914WeDcz+Il1IrCdiDeifNwtGxKuSGXmE68LaluBbf81uSRnkdiiFPUfdy2mPfgxdGBGzDf7uafYxs6zc+pLLVX7rdrP10c50oIpzlaMdzXnhoz92x37sBjkYAN0tT6qVt/TxqAqJhiZg0oXWpNOj65xzTF7azk+0SOWTClSRbShcd3t0e3S6zGRsnO6fPQPixtB1TAaOcF1oz6jv/iX7ZotF2dYcPwoX1pJFloERkQh0QHnlB82z3xOP4jqQa9C77n5e90svIL/00R8IaMgZl5ljjt0N/bGL5GAK+6Npa2/tzqjeT0ojtLRZ/2GMPDLsn8cYScbH3uHXM5rT7SsVPuomv+NQRn4SC4F63Jqb8M+YKqSAqrYZhSACIcBXvPjvmcfWGCrTzooIC+tuuE8TEvZPBqPunMPUFR+ug9BOA4e9Ff1tL/grb0JysqXldCIRk8Hky8yxH9hV+7GrloNBue1Pfs6AlBtQT80ny4YEeqJZn3t1vjl8SFRPwUObYL2S2U4/l8qVtxllfDliFEJa5rEj/A9MCJ+eVAWOycCRj+fe+Uz67pcEOSlmRbm+qIVLTMmPCMQAaDYdO8W99uN1tlnkwgRda7wli0xqKcy/ZERTEz4mGo6+AzRzl4zHrq5DSE4r+p2up0L1w4wMclid8OzZ5uE/zDMjPP5Oj3+/HtYHMtvpEUPY9iYymNGrSIKFYwEgAAvD0HR52nj/AxNEFDfcj5gBACJcEggufl984QkodQOkiUyhLc0b0RAM+ddMLIiQs21PrDY+d1fn1o5AClAEgBJYaXVTzcN+6MdmD0sKBhlGFZDB9RR7ncpt3dVlZRfJwYxmE+r1tilYCAaJAhqTwmk41jr0O8JoBKa8y7o5A79djy2BzHZ5YU+EAh7kXxfSBZFIs+y4ThfOhAUjRXW5rLsEBBACFMFHDrIWn2knbQQ9gdjTRSxvMnKv82+DYgSnbekWedEdXUs2eFJAEPGDpNlozP92tv7YpqRAAQyShbBNKfR6YTblRxnoJHdPc+CaWzSJCOD6hBPPyT3KivOOycoO/ts24ZPwHa8n97NfqQHMRsJuRP/s6Tg8NtSjn5VCuC6s3+F/7b7Mhk6DnA6ini4SHJnn3ioVEBSLmKXD9z9un3BQLCDWBOYDo86a38PG35m6YIBAMU+9zBx7/N7WHBDuC/vty6nlOWCSI96nNc6OZo0YLgwvtfDTbVrgKeUrKJCfZb1WYgQw6qzx0j9rBtragcKMEKEL05lV37w//fI7FmVbFQFw315MuPLkJSqhDsJYeJJxwTGJnJQJzQMGHctp2zOMQo54r9Ywazc29Hc/ztHzU/FffXQLLnNFKD8B8+mfpeHhSGxw1DNJj5sHJYJTJyPi/uOYDByhCxMoWvRw5qFlOjntRMQFTet6BT/yHg0BCDDqzz5cff30esg5rKVU2C1Jv5sRUuZ87wAMJ8EAAcFDm2ATy0xnUFR91LOUcNFrCJ/NKDTTOHaEf+y4/dAxGTiIGRER4K6n07c/w8pLIwVh2IKZCyhSusQAMAKw0fj+ad7ic+stPaoE632NdhUV2LLn6Njgz2thuy4zbX7eKyvwWkuD4qFVRN2QQB+dyPObBQEMoZZHg4HwzAiEh9/IXPsXx1fMyiEqesBDr1hqxBUpgY1hR45P33bxMCmxIqlPFcgqYwYEeKUVWiyZbfej3ibRZ3mvFSOS595FJs224hp9agbMbw47RB/QzAAARBAIiuDDB8f+57x4Y0yilhQYNuCPvlPgueTtLwCAUiDd1n9tSt79TEogqF10TPrEnpIjXAUChld2kNcNFE6Ji5gA+SPIvQFMRtIapvkXz4SJdQeW/NwpwtDFoZPMn386Pnm4AqNRABVwIuyH2fs1KGLwun77bMoLWCLyHvND28PfD5e3Dhe7A0GkODIbHPVUyX8tP1NiBDDrrTHofXwKx03N85UQQLv796UQAKBotwcoHQ0RA6UqMppAFELs3miux+OH6T/9VPzrf0y99M5wTm8HEGFCYfiF/LZcHgSIyt3cietb/OmjDeI9XVj2lByh5cgokIakrA/hLjxgwQLS8yMToRRG3DgkySeNjzaRDb0CCW2arGRhz1AYTZMAAI0J49aLmm59ku9+ttnLtJMiBT0BU4BSfiAzaFZbOvfRnrFjT8kRktOWpHxg6EkoKJQd0SEQo5TS1I8bTtNky/W3/wOBmWm3j0AIQYCfPOUD9cn47fc8gAXmafdGUwynnfi+8WNH3nLXHwEY98Ayh6N96Ogj5s2eetPPf6cUIe7G9DisvjdEYG+1nMYPEWWRPQJZbiRG4MBviCFUQpDu8bICwABNJiZQZU3ddfz8u1xIcSZpmgLVyaO9g5vlE89tuPGuP7HyEYWUAgZy0hCIiJQqIBOjNGZMHD1+zMgbfn4vcOHKwogoBZYbGAGIgajgc2bUjBENCYSDb/j5H6BoToxCSCnLzhOBiZUKeubGjJphCB4+rO66n94DKAoGZEQhtfKjFYOYiYGcjmNOoc2JD3emdVSZ6HlTxRDAKO3R9f7kEQZzBdR9BVzZUE6+1ML/crRMq696BciRWbNNC4KPT4TxSWSG519+49zLvoWCPMfPpDMDOw4h2bXBLzpqRMsyESGbcYqOCtiVcV/WQfnrKVQmpjpLRzMNIWQmkykZzQPdQxPKSiNE9uPgc/F7pmFompZOp4tHAx+ki2b5uRWAwbDMRCLukfivL5z+gY986nM/b2nLaBikA1VqiXQBZA1feGJwwdGJKJq+Z6iA5QgFxYLh8PbaYHuTnmrzkaO7GJGZwKwz6yn4xGRotNBXpEvBzIrJy2Ynjx//ydNP8P184kffICLb1F555c0H77vfsm0qOCupVCj3et4RCI5L75qjTnwXZ13qfYqIwTLE8vV8/1PKNLDwFKeCAPKCKRoNnWz20MMPO+20j2TdQIhS/46ILVOuXr3unl/fYxhG4RULeo2GiK7jzJk39xNnneG4SvR7/YgoZsp/vvD6sy+8YtixjixOH8G//Fzyit+mV+1oxGwr5pq4hMqPrBHvGtt13nubqUJZUZUgBwIACMAzJsEj79ByU5c6UAAMgAJ8B6abwUnjwNKQC1xnRHTdYPLEsd+47Hy1M5daAWgA9/71yT/9/l47HocC/Z8/O4Xv+B4cMRm//THR3gW95aAiaIyL+/8l730CLCz5XSwdTQjfcQ+ZN+trXzw3AOitLQlAAjz/6lt3//LXJTKl92hCCN91Z0+f/PUyoxUiANABQBiPP/GsFU/oEohhYrP5y8/p1z7Q/ZfXbJQWswIAEJIC9+RZ2e+cOTzkW/832wBRAXJEQDAQThnPh6bVW924PcWIMDyGM8fx2BhCLuZf9BsIvh+kApXOcP/3kFKqMSEDpUCKEoHet8pDyPrQloL2NMhevFMEgWJPgZSlpr3MaOi6nqdUW0rJXlwjokRcOJ6v6RoVe9TlRvM831GqI0Wy9+QKECg1PCEzWSevLQWCF6iELX94dv05R/mPLnHXbldK8dTR8oS5yUMm5h5IWKGgUcXIkbeeY+MwNt4jviDnU/U5YUTUpNTkTsiBAELKWCyGKAao+AWCJkCKPsgR5lLEDJQ4QFGYnyf0QQ5EKUTMtgbusuZGw/7JAQCalCVnRmAUZZ8/QZ8/QS+aSaULhitnOXKGgXqd7wpEPxEZwLJMIcSAdNxORgNmMHUUAvfA+e0BMZimKaUMgkAIseehyf4RJkApCm1EbmsNdtLHfTdQSXKE2BuB8NAsmaYhtbIu/i4hJIcmYPfDLPm5ITKDYeiapvm+v/NfqBByVMhPv/LnffCf2zBAMIBpmpqUe35fhkEOXQNNYkXiAcxg6Lqh63vbZuxjVA85CEzTkFIy7/GeAQADGBpqsgIx5nBuuq7rhkY1cux7ICIxhDElrsT1ZGZDQ61CNVLEoBu6XrMcgwVm0HVd17WKXADmsDgPKnKvM4OuaYZu8J7vhA4lVBM5KrauIzCDJsHQKuCthOEmKaVpGhWxakMH1UQOXa+Y6WYATaKuVUyQahqapsFcmbSSIYLqIodmGHphf5jdA0LecuxqmU+5ubEmwTTNmiAdDCAyg5SaYZhMFYgPM4AUYOpl9/R3bTRmIcEyTaiEJzV0UB3kwCLTXZGbHaRAU0eqkEgQAJZlVsYzHjKoDnJAj+muDDkYQAgwdYTKaA6OyNF776CaUU3kCE03M1XAdDMIBEvHyoiOyHJYlRptiKBqyAEAAitmuhlAIFpGJZcAy7Jgf1pUqogczBW+OzGyHBUYKmSrbQ0s8696UDXkAGABkUdQkeEQoGKWgwEAbNvqI6OpmlFF5AAEsMILUKHhLKMylgMiy2FVZqwhg6ohBxdcgErdnJZesducQ+LCfrWwVA05Ckx3JbxPAKjgshJWdllWTwfn/QLVQ44e0Vcx2BUiR5ioFpKjIgMOEVQTOTjnLlZqOMuoWDu6aG41cgwOQtNtW+E+y56DASy9YvolzH+GvZ9dvC9RNeQoMN2VGZAZLKNSD1UsTI7ff1BlB1NB083Alo5QCWc2LBCwLFOICrRMGTqoJnJEphtLi952AxhVJ4DEyjifYXJ875KnqkY1kYMALMtCOdCit/4Rlq4MsP/DTlGc/7yfoHrIUVD0Vqk0UlNHWZmiN2QG0zQ0Layc2E98lqohR77obSAlqfneBP0gIscA1gFE7P96IwIzGIY5EMuBu9sVdN+jOmYJAIjoBzBm9Kh4PE5EovzVkgKYYOKI/io9EcBXPKJe1sWEov5KODUpOQgmT5ogejXgKkQQQPPwhqbGBqVUf3OTkoNg4sRxcs+aVO0bVBM5HIemjB92zic/ltm2nQHCGIUQotCBFALaO2nSWP2jR8RS2T46t+RGAy+AUY3y3GNiTqfKJ3AhYvFoom1H66iJE84+85SUz+WK4hHR91VT0vjMRed5bR2BUqGl6T1ae1t7Q3Pzp879WDaA/hsLDAVUDTkAQAhMO/y9b3z10iu+hADABMBhy6yoDTiz6/ERs8y7/mNYc53wg/4WFyGgO0tXnFb/5U/UawLyXaryozGR67gLFsz//d23Thg/wvH664gipezK8pe/8Kn/+v7XTcNgotA09IzG5DrOvLmzfnf3rbNnTMi4NPSDIpWvst97QERFAKjduvhrWzszDzz8WH1d/TVfPG94U8OV373J9Xn6CP7x+drs8bohMe1w/yc/FDGe4usvbmj1Yr9/PqiLi8suPHPuzClfuOaHjudPGjf6p4u/ecj8ubYFqfRAGhxg2lHfu+bSzqy69Y6765saLzjjQ8e857DPXnlt1nVHDG/62XXffNdhB8djsjvNcsgzA6qLHACACIEil1A3TNQNNOx3H37ohHGjhPEzUtRQx4dPl10ZzqidMCMaDUAxpLKk6RJ1HQ25YP7B7333fDQsDiDZ2HTku+c6DqTSu3CXKyJN11E30YjNO2jOice9Fw2LFceSdUe++1AE6EqpyvY53XuoAv6WIFzIc09joFQ609XVHZruQHHaYdiVHiFhl5/8aOlspqs7FS1SQZBKKWbYJftfOLdsJptKZ8MFi0ilUg5RddiMEFUz0XIQYYdQAMg1lt/j0XLnBFGIfjyPAY0mejRsONpQF6GFqHpy1LD3UCNHDWVRI0cNZVEjRw1lUSNHDWVRI0cNZVEjRw1lUSNHDWVRI0cNZVEjRw1lUfXkYIZ8W2NXAdEuly4Qg+sDIyGioes7/4UDBlVPDj8Imoc1aprQJWxsxe1dED60ZiBgAIGQcWHlVtYFK6XGjGoOgv2qXeSeoNrJwZ7n25Y5e9pky5RtabjzKWqIATMEBESgyvwPPwoUjKiD+17mZZshZor6RGzGlAmu6+5XpfJ7gGonB4R9YS866xRfYV1M3PFPvvHv3BCDpjgkbagr8z9pQ0MMRiThzy/zt+6juCEJtTNPOd4yDcf1KlZBW+WosmSf3giTLc48+fgH/v7UUy+9mbDhG39Sjy/HUw/FkXVRKWzJpQ7NQmcGHl3KD77KpiZB4LiRTZd/9mwA2OnTkw4cVD05QjDzrf999Xlf/tbry99O2vTUCvH4ctL7vcoBAYJIWIqFGDms8Zc3fquhLgllHzh2IGI/uUuIuT6ZuPe275/70Q+g0OIxUR+Xttnf/7qYTMYFgTj+qMPuv/NHM6ZMqNQj7PcbDI7lyCdEMe9O9UbuacY9Q4UVzLZt/ei/vvyZc0979KkX31ixpr2ri1WZ0QUmY/aMqRNPOPpdhx00CwCIWKDoNbdd7gDHXDS3gtSv3TvU0iPdlxgccsRsm4mkkC2t7a4Hu1QAhoCBwu072qQQzJxMxAAAGFAgMxPxjCkTZkyZMPABw7MvBBIRANq2pema5sv2jq50JltfFyMa+IVBQtza0ho26ojHbVPXLVN3fa+zK5VKpZMJYxfMEwMjbt3eGrIsEYsN/KAqgn29rISVPJMnjI7HLNu2V6x6+9UlK+ts9PwBPTXdD4JkDJeu3Pj60pWWZekSp04aB7nnZSKilIKIA6UUERH3818pCpRSivL3d/jI4BHDG8eNarYsa9PmrU//65V6c6BzC5SKmbhpW/cz/3rVtEwV+FMnjhMCJ4wbZZrmjta2x599MakPdDSlyDTE9k73iWdfNG0zCPw5M6fAvpVE+5ociKiI6pOJ9x91GEqNif7ftTd1drvD6jRmpv7B3JDUXE9dc+0NrutqunnkgoNGNQ8j4uLCMtSklEIIgf38l1JoUhb6JuHcNCk/eOyRDMIyje9c99M177SNrNeZgajf6TEnYtLS8Ws/uHlbyw7TtKZPHjd7+mQAOOXE9ynGmGX/4Mafv7lmy6h6nWHno9m2qDPxmz+6be2GTbYdGz2iccG8mcw7eQBvZTEIghQBmfmrn/kkkorHY6+8sfTUi656/uXlmoR4TCTiff+Px4Sh4atvrDr94mueev7lZDIZBP6VXzgPKlp0Gi5Vl5x/RsI2DdPa+M7mUy+64uGnXhao4jHsZ26mjqvf3nj2Zd/9w4OPNNTVK+KFn/+UoWtEfNGZJzc3JqSh72hrO+PiK//8j+eRg/5GiwvLwA0bt1xw5aI77/lzY2O9r+DKS86zLZP2bQk/dmcHZOUqC2IWiL+696GvLb5DImUyWSm1uTOnNDXWlzt4Zujo7Fy6cq3nuYl4LGD5n5ee+6VPf0KpnTz0e1ehiKQQjzz5wqev/IEU4LleQDRnxuSRw4dh+bu2O5Ve9tbaru7uhro6n8WFH/vg96/5glIECFKI5/79xjmXfZOZA993PG/OjMmjRgzvpxwmnc4sX72+vb29oa7eB/HxE4+66dqrwolV8Eh3isEhBwCEF/XO3z34nRvuYkQKvKzjEvWn1gQKy7akppNS/3nZ+V+66Ky9dL7CYf/y6NMLr70l43is/EzW6X9uiMIyTd0wlKLPnn3yt6+8RCkSAhExPNLHnnnp8m/f0JlymIJsJqv6Hw3QtEzDMBXRuaed8N//eVmoi/axwzJo5IAcP95cvubWu//87Iuvtnel+m9cwUz1icSRC+ZceuGZhx00i2gvLsDh3NZt3Hzrr/706DMvtezowP5ZyByzrQUHzbrkvNPe/54FJS1cwtE2bd1+26/+/Mg/X9ja0oqi34pIZsvS58+e8ZlzTj3p/UeG6+a+d2UHkxyQO2sA0NHVvf6drd3dmX4ERDJhjx8zalhjfeEv7oO5pdPZtRs3d3anicpu2MZi1rjRI0YOb4IwZNKLtfnRslln7cbN7Z0plevU0Bu2bY4d1Tx6xPBwtH1vM0IMMjkAgIiZy7a+6PP7APuouQURMcDAV67+j2VXR2Nm4sGsrR18coQI41c78eEZwlV8H80p/2c5LI3ud3oDntsAR0PctQLuvYGhsvGGiLJCDw+vOPJBsiE42l7FfrLxVsPeQI0cNZRFjRw1lEWNHDWURY0cNZRFjRw1lEWNHDWURY0cNZRFjRw1lEWNHDWURY0cNZRFjRw1lEWNHDWURY0cNZRFjRw1lEWNHDWURY0cNZRFjRw1lEWNHDWURY0cNZRFjRw1lEWNHDWURY0cNZRFjRw1lMX/B8Z0enrdf2ZxAAAAAElFTkSuQmCC">
<style>
  /* no scrollbars anywhere; scrolling itself still works */
  * { scrollbar-width: none !important; }
  *::-webkit-scrollbar { display: none !important; width: 0 !important; height: 0 !important; }
  /* Heebo, kept with the project so the screen looks the same with no internet */
  @font-face { font-family: "Heebo"; font-style: normal; font-weight: 100 900; font-display: swap;
               src: url(/fonts/heebo-hebrew.woff2) format("woff2");
               unicode-range: U+0307-0308, U+0590-05FF, U+200C-2010, U+20AA, U+25CC, U+FB1D-FB4F; }
  @font-face { font-family: "Heebo"; font-style: normal; font-weight: 100 900; font-display: swap;
               src: url(/fonts/heebo-latin-ext.woff2) format("woff2");
               unicode-range: U+0100-02BA, U+02BD-02C5, U+02C7-02CC, U+02CE-02D7, U+02DD-02FF, U+0304, U+0308, U+0329, U+1D00-1DBF, U+1E00-1E9F, U+1EF2-1EFF, U+2020, U+20A0-20AB, U+20AD-20C0, U+2113, U+2C60-2C7F, U+A720-A7FF; }
  @font-face { font-family: "Heebo"; font-style: normal; font-weight: 100 900; font-display: swap;
               src: url(/fonts/heebo-latin.woff2) format("woff2");
               unicode-range: U+0000-00FF, U+0131, U+0152-0153, U+02BB-02BC, U+02C6, U+02DA, U+02DC, U+0304, U+0308, U+0329, U+2000-206F, U+20AC, U+2122, U+2191, U+2193, U+2212, U+2215, U+FEFF, U+FFFD; }

  /* The panels see-through as much as the device's own (its palettes), so the scene stays behind every page.
     The language of the Armonico Pi's screens: the scene of the hour behind every page, see-through panels on it,
     a tile is a small label, a value and a line of detail, and what is chosen has a gold frame. The seven note
     colors stay the same in every theme: every C is red, as on color-coded learning keyboards. */
  :root {
    --c: #d9656b; --d: #e38f4f; --e: #e2bf4f; --f: #86b56a; --g: #3f9f98; --a: #6f8fd6; --b: #a07cc8;
    --gold: #e2b04a; --gold2: #c9962f; --navy: #0e2a47; --navy2: #0a1b31; --sky: #a8d4f0;
    --ok: #2c9c5e; --bad: #cf4b45; --you: #e2b04a; --them: #7cc4f5;
  }
  /* how see-through the panels are, from Settings > Look: --glass scales their alpha in anime and sky */
  html { --glass: 1; } html[data-glass="clear"] { --glass: .6; } html[data-glass="solid"] { --glass: 1.7; }
  /* anime: her rooftops and her room behind light panels */
  html[data-theme="anime"] {
    --pane: rgba(255,250,244,min(1,calc(.62 * var(--glass)))); --pane2: rgba(255,250,244,min(1,calc(.42 * var(--glass)))); --solid: #fffaf5; --head: rgba(255,248,240,min(1,calc(.6 * var(--glass))));
    --ink: #2f2a33; --mut: #6b6170; --line: rgba(60,40,50,.12); --sel: #d9843f; --acc: #d9843f; --accInk: #fff;
    --link: #a95a22; --chip: rgba(60,40,50,.07); --track: rgba(60,40,50,.13); --frame: #2a2430;
    --shadow: 0 1rem 2.4rem -1.4rem rgba(40,25,30,.45); --dueBg: #fff1d8; --dueInk: #8a5a00; --sceneBg: #c9d6e6;
  }
  /* anime after the Sun is down: light letters on dark panels, as the device's screens turn from the blue hour on */
  html[data-theme="anime"][data-dusk="dark"] {
    --pane: rgba(20,22,46,min(1,calc(.54 * var(--glass)))); --pane2: rgba(20,22,46,min(1,calc(.36 * var(--glass)))); --solid: #1b1f3a; --head: rgba(14,16,36,min(1,calc(.5 * var(--glass))));
    --ink: #f3f1fa; --mut: #bcb8d2; --line: rgba(255,255,255,.1); --sel: #ffc27a; --acc: #f0a25a; --accInk: #1d1606;
    --link: #ffcf8a; --chip: rgba(255,255,255,.08); --track: rgba(255,255,255,.14); --frame: #0a0c1c;
    --shadow: 0 1rem 2.4rem -1.4rem rgba(0,0,0,.7); --dueBg: #3a2c0c; --dueInk: #f3d78a; --sceneBg: #141a33;
  }
  html[data-dusk="dark"] .setsel option { background: #1b1f3a; }
  /* sky: the real sky over the city; light panels by day, see-through ones from the blue hour on (sky.palette) */
  html[data-theme="sky"] {
    --pane: rgba(255,255,255,min(1,calc(.32 * var(--glass)))); --pane2: rgba(255,255,255,min(1,calc(.22 * var(--glass)))); --solid: #f4f8ff; --head: rgba(255,255,255,min(1,calc(.35 * var(--glass))));
    --ink: #14213d; --mut: rgba(20,33,61,.74); --line: rgba(20,33,61,.13); --sel: #b9781a; --acc: #c98a26; --accInk: #fff;
    --link: #8a5400; --chip: rgba(20,33,61,.07); --track: rgba(20,33,61,.14); --frame: #1a2440;
    --shadow: 0 1rem 2.4rem -1.4rem rgba(20,33,61,.45); --dueBg: #fff1d8; --dueInk: #8a5a00; --sceneBg: #3460a8;
  }
  html[data-theme="sky"][data-dusk="dark"] {
    --pane: rgba(255,255,255,min(1,calc(.1 * var(--glass)))); --pane2: rgba(255,255,255,min(1,calc(.07 * var(--glass)))); --solid: #18203a; --head: rgba(10,14,34,min(1,calc(.3 * var(--glass))));
    --ink: #ffffff; --mut: rgba(255,255,255,.78); --line: rgba(255,255,255,.14); --sel: #ffd27a; --acc: #ffd27a; --accInk: #1d1606;
    --link: #ffd27a; --chip: rgba(255,255,255,.08); --track: rgba(255,255,255,.16); --frame: #070b1a;
    --shadow: 0 1rem 2.4rem -1.4rem rgba(0,0,0,.7); --dueBg: #3a2c0c; --dueInk: #f3d78a; --sceneBg: #0a0f26;
  }
  /* classic light: cream, white panels (sky.palette, not dark) */
  html[data-theme="classicLight"] {
    --pane: #ffffff; --pane2: #f6f2ea; --solid: #ffffff; --head: #fbf9f4;
    --ink: #1d2433; --mut: #565e6d; --line: #e4dccb; --sel: #c8902e; --acc: #c8902e; --accInk: #fff;
    --link: #9a6a12; --chip: rgba(29,36,51,.06); --track: rgba(29,36,51,.12); --frame: #2a3148;
    --shadow: 0 1rem 2.4rem -1.4rem rgba(29,36,51,.3); --dueBg: #fff1d8; --dueInk: #8a5a00; --sceneBg: #f5f1e8;
  }
  /* classic: a dark sky with its stars */
  html[data-theme="classic"] {
    --pane: #161f33; --pane2: #1c2740; --solid: #161f33; --head: #0e1626;
    --ink: #e9eef7; --mut: #a2b2ca; --line: rgba(255,255,255,.09); --sel: #e2b04a; --acc: #e2b04a; --accInk: #1d1606;
    --link: #e8c06a; --chip: rgba(255,255,255,.07); --track: rgba(255,255,255,.12); --frame: #050a14;
    --shadow: 0 1rem 2.4rem -1.4rem rgba(0,0,0,.7); --dueBg: #3a2c0c; --dueInk: #f3d78a; --sceneBg: #0c1630;
  }
  /* the names the dialogs and the keyboard were written with, in the theme's colors */
  html { --surface: var(--solid); --surface2: var(--pane2); --title: var(--ink); --muted: var(--mut); --blue: var(--acc);
         --chip2: var(--chip); --card: var(--solid); --cardShadow: none; --bg: var(--sceneBg);
         --t-bg: var(--chip); --t-fg: var(--mut); --t-on-bg: var(--acc); --t-on-fg: var(--accInk); --t-strong: var(--ink); }
  /* Simple colors: every key sticker in one blue, the key to play in gold */
  html[data-colors="simple"] { --c: #3b6fb8; --d: #3b6fb8; --e: #3b6fb8; --f: #3b6fb8; --g: #3b6fb8; --a: #3b6fb8; --b: #3b6fb8; }
  html[data-colors="simple"] .lit { background: var(--gold) !important; box-shadow: 0 0 1.5rem 0.2rem var(--gold), inset 0 -0.375rem 0 rgba(0,0,0,.18) !important; }
  html[data-colors="simple"] .sticker:not(.neutral) { --col: var(--gold) !important; color: var(--navy); }
  html[data-colors="simple"] .bead.cur:not(.blank) { --col: var(--gold) !important; color: var(--navy); }

  * { box-sizing: border-box; }
  html, body { margin: 0; }
  body { color: var(--ink); background: var(--sceneBg); font: 500 0.9375rem/1.45 "Heebo", "Segoe UI", system-ui, -apple-system, Roboto, Arial, sans-serif; min-height: 100vh; }
  a { color: var(--link); }
  button, input, select { font: inherit; color: inherit; }
  button { cursor: pointer; }
  :focus-visible { outline: 2px solid var(--sel); outline-offset: 2px; }
  [hidden] { display: none !important; }
  svg.ic { width: 1em; height: 1em; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; vertical-align: -0.125em; flex: none; }
  svg.ic.fill { fill: currentColor; stroke: none; }

  /* ---------- the scene of the hour, behind every page ---------- */
  #scene { position: fixed; inset: 0; z-index: 0; background: var(--sceneBg); overflow: hidden; }
  #scene i { position: absolute; inset: 0; background-size: cover; background-position: 30% 100%; transition: opacity 1.2s; }
  #scene::after { content: ""; position: absolute; inset: 0; background: linear-gradient(180deg, rgba(0,0,0,0) 40%, rgba(0,0,0,.12)); }
  html[data-theme="classic"] #scene i, html[data-theme="classicLight"] #scene i { display: none; }
  html[data-theme="classic"] #scene, html[data-theme="classicLight"] #scene { background: #0d1424; }
  #stars { position: fixed; inset: 0; z-index: 0; pointer-events: none; display: none; }
  html[data-theme="classic"] #stars, html[data-theme="classicLight"] #stars, html[data-theme="sky"] #stars { display: block; }
  html[data-theme="sky"] #scene i { display: none; }
  .app { position: relative; z-index: 1; min-height: 100vh; display: flex; flex-direction: column; }

  /* ---------- the bar on top ---------- */
  header.top { position: sticky; top: 0; z-index: 20; background: var(--head); backdrop-filter: blur(12px); -webkit-backdrop-filter: blur(12px); border-bottom: 1px solid var(--line); }
  header.top .bar { max-width: 96rem; margin: auto; display: flex; align-items: center; gap: 0.8rem; height: 3.6rem; padding: 0 1.25rem; }
  .logo { display: flex; align-items: center; flex: none; }
  .logo img { height: 2.1rem; width: auto; display: block; }
  nav { display: flex; gap: 0.15rem; min-width: 0; overflow-x: auto; }
  nav a { padding: 0.4rem 0.55rem; border-radius: 0.55rem; font-weight: 600; color: var(--mut); text-decoration: none; border: 2px solid transparent; white-space: nowrap; font-size: 0.9375rem; }
  nav a:hover { color: var(--ink); }
  /* on a wide window nothing in the header is cut: with bigger text (A+) the tools go down a row instead */
  @media (min-width: 62.01rem) {
    header.top .bar { flex-wrap: wrap; height: auto; min-height: 3.6rem; row-gap: 0.4rem; padding-top: 0.4rem; padding-bottom: 0.4rem; }
    nav { flex: none; overflow: visible; }
  }
  nav a.on { color: var(--ink); border-color: var(--sel); background: var(--pane2); }
  /* in English the words are longer and the header broke into 2 rows where Hebrew had one: under
     100rem the keyboard's state is its dot alone (its words in the tooltip), so one row still holds both */
  @media (max-width: 100rem) and (min-width: 62.01rem) { .pill > span { display: none; } }
  .tools { margin-inline-start: auto; display: flex; align-items: center; gap: 0.3rem; flex: none; }
  .tools > button:not(.whobtn) { border: 1px solid var(--line); background: var(--pane2); color: var(--ink); font-weight: 700; font-size: 0.8125rem;
                                 min-width: 2.1rem; height: 2.1rem; padding: 0 0.5rem; border-radius: 0.55rem; display: inline-flex; align-items: center; justify-content: center; gap: 0.3rem; }
  .tools > button:not(.whobtn):hover { border-color: var(--sel); }
  #setBtn.on { border: 2px solid var(--sel); }
  .pill { display: inline-flex; align-items: center; gap: 0.4rem; padding: 0.35rem 0.6rem; font-size: 0.8125rem; font-weight: 600; color: var(--mut); white-space: nowrap; }
  .pill i { width: 0.5rem; height: 0.5rem; border-radius: 50%; background: #9aa8bb; }
  .pill.on i { background: var(--ok); } .pill.off i { background: var(--bad); } .pill.off { color: var(--bad); }

  main { flex: 1; width: 100%; max-width: 86rem; margin: 0 auto; padding: 0.9rem 1.25rem 1.5rem; }
  .page { display: none; } .page.on { display: block; animation: pageIn .25s ease-out; }
  @keyframes pageIn { from { opacity: 0; } }

  /* ---------- panels, tiles and the bits in them ---------- */
  .ptitle { display: flex; align-items: center; flex-wrap: wrap; gap: 0.4rem 0.75rem; margin: 0 0 0.7rem; padding: 0.65rem 0.9rem; background: var(--head); border-radius: 0.75rem; backdrop-filter: blur(10px); }
  .ptitle h1 { font-size: 1.15rem; margin: 0; font-weight: 800; color: var(--ink); }
  .ptitle .sub { color: var(--mut); font-size: 0.875rem; }
  .ptitle .r { margin-inline-start: auto; display: flex; align-items: center; flex-wrap: wrap; gap: 0.4rem; }
  .grid { display: grid; gap: 0.7rem; align-content: start; }
  .pane { background: var(--pane); border: 1px solid var(--line); border-radius: 0.8rem; padding: 0.8rem 0.95rem; backdrop-filter: blur(6px); -webkit-backdrop-filter: blur(6px); min-width: 0; }
  .pane.sel { border: 2px solid var(--sel); padding: calc(0.8rem - 1px) calc(0.95rem - 1px); }
  .lbl { font-size: 0.75rem; color: var(--mut); font-weight: 700; letter-spacing: .01em; }
  .val { font-size: 1.05rem; font-weight: 800; margin: 0.1rem 0 0.05rem; color: var(--ink); }
  .det { font-size: 0.8125rem; color: var(--mut); }
  .det.ok { color: var(--ok); }
  .row { display: flex; align-items: center; gap: 0.6rem; }
  .sp { flex: 1; }
  .kv { display: grid; grid-template-columns: 1fr auto; gap: 0.2rem 0.75rem; font-size: 0.875rem; margin-top: 0.35rem; }
  .kv b { text-align: end; font-weight: 800; }
  .chip { background: var(--pane2); border: 1px solid var(--line); border-radius: 0.5rem; padding: 0.25rem 0.65rem; font-size: 0.8125rem; font-weight: 600; }
  .empty { color: var(--mut); padding: 0.6rem 0; font-size: 0.875rem; }
  .ib { width: 2.2rem; height: 2.2rem; border-radius: 0.55rem; border: 1px solid var(--line); background: var(--pane2); display: inline-grid; place-items: center; flex: none; padding: 0; color: var(--ink); }
  .ib:hover { border-color: var(--sel); }
  .ib.on { background: var(--acc); color: var(--accInk); border-color: transparent; }
  .ib .ic { width: 1rem; height: 1rem; }
  .btn { border: 0; border-radius: 0.6rem; padding: 0.6rem 1.05rem; font-weight: 700; font-size: 0.9rem; text-decoration: none; display: inline-flex; align-items: center; gap: 0.4rem;
         background: var(--acc); color: var(--accInk); }
  .btn:hover { filter: brightness(1.06); }
  .btn.gold { background: var(--acc); color: var(--accInk); }
  .btn.ghost, .btn.s { background: var(--pane2); color: var(--ink); border: 1px solid var(--line); }
  .btn.ghost:hover, .btn.s:hover { border-color: var(--sel); filter: none; }
  .btn.red { background: var(--bad); color: #fff; }
  .seg, .pseg { display: inline-flex; border: 1px solid var(--line); border-radius: 0.55rem; overflow: hidden; background: var(--pane2); padding: 0; }
  .seg button, .pseg button { border: 0; background: transparent; color: var(--mut); padding: 0.35rem 0.65rem; font-size: 0.8125rem; font-weight: 700; white-space: nowrap; border-radius: 0; }
  .seg button.on, .pseg button.on { background: var(--acc); color: var(--accInk); }
  .seg button:disabled { opacity: 1; cursor: default; }
  .sw { width: 2.4rem; height: 1.4rem; border-radius: 0.7rem; background: rgba(127,127,127,.42); position: relative; border: 0; flex: none; padding: 0; }
  .sw::after { content: ""; position: absolute; top: 0.2rem; inset-inline-start: 0.2rem; width: 1rem; height: 1rem; border-radius: 50%; background: #fff; transition: inset-inline-start .15s; }
  .sw.on { background: var(--ok); } .sw.on::after { inset-inline-start: 1.2rem; }
  input[type=range] { accent-color: var(--acc); }
  .tin, .addrow input, .frow input {
    font: inherit; font-size: 0.9rem; padding: 0.5rem 0.7rem; border-radius: 0.55rem; border: 1px solid var(--line); background: var(--pane2); color: var(--ink); min-width: 0; }
  .setsel { font: inherit; font-weight: 700; font-size: 0.85rem; padding: 0.4rem 0.55rem; border-radius: 0.55rem; border: 1px solid var(--line); background: var(--pane2); color: var(--ink); min-width: 9rem; }
  html[data-theme="classic"] .setsel option { background: #16213a; }
  table { width: 100%; border-collapse: collapse; font-size: 0.875rem; }
  td, th { padding: 0.45rem 0.35rem; border-bottom: 1px solid var(--line); text-align: start; vertical-align: middle; }
  th { font-size: 0.75rem; color: var(--mut); font-weight: 700; }
  tr:last-child td { border-bottom: 0; }
  .bar7 { height: 0.45rem; border-radius: 0.25rem; background: var(--track); overflow: hidden; min-width: 4rem; }
  .bar7 i { display: block; height: 100%; background: var(--ok); }
  html[dir="rtl"] .bar7 i { margin-inline-start: 0; }
  .beads { display: flex; gap: 0.25rem; margin: 0.55rem 0; flex-wrap: wrap; }
  .beads i { flex: 1 0 0.8rem; max-width: 2.4rem; height: 0.55rem; border-radius: 0.2rem; background: var(--track); }
  .beads i.d { background: var(--ok); } .beads i.n { background: var(--acc); } .beads i.w { background: #e0a43c; }
  .key { display: inline-block; min-width: 2.2rem; text-align: center; border-radius: 0.3rem; padding: 0.05rem 0.3rem; background: #fff; color: #222; border: 1px solid #bbb; font: 700 0.75rem system-ui; direction: ltr; unicode-bidi: isolate; }

  /* ---------- home: as the rest screen ---------- */
  .home { grid-template-columns: 19rem minmax(0, 1fr) 21rem; grid-template-areas: "clock char now" "stats char now" "kb kb kb"; }
  .clock .t { font-size: 3.2rem; font-weight: 800; line-height: 1; direction: ltr; unicode-bidi: isolate; display: inline-block; }
  .clock .d { color: var(--mut); margin-top: 0.3rem; }
  .ring { --p: 0; width: 3.6rem; height: 3.6rem; border-radius: 50%; flex: none; display: grid; place-items: center;
          background: conic-gradient(var(--ok) calc(var(--p) * 1%), var(--track) 0); }
  .ring > div, .ring > span { width: calc(100% - 0.6rem); height: calc(100% - 0.6rem); border-radius: 50%; background: var(--solid); display: grid; place-items: center; }
  .ring b { font-size: 0.8rem; font-weight: 800; line-height: 1; }
  .today .song { font-size: 1.3rem; font-weight: 800; margin: 0.1rem 0; }
  .today p { margin: 0; color: var(--mut); font-size: 0.875rem; }
  .today .go { display: flex; align-items: center; gap: 0.5rem; flex-wrap: wrap; margin-top: 0.4rem; }
  .today .go a { font-size: 0.85rem; font-weight: 600; text-decoration: none; margin-inline-start: auto; cursor: pointer; }
  .statline { font-size: 0.875rem; color: var(--mut); line-height: 1.85; }
  .statline b { color: var(--ink); font-weight: 800; }
  .statline span { display: block; }
  #sSkills span { display: inline-block; margin-inline-end: 0.75rem; }
  .tempo { display: flex; align-items: center; flex-wrap: wrap; gap: 0.4rem 0.75rem; font-size: 0.8125rem; color: var(--mut); margin-top: 0.55rem; }
  .tempo label { display: inline-flex; align-items: center; gap: 0.45rem; cursor: pointer; }
  .tempo input[type=range] { width: 6.5rem; }
  .tempo b { color: var(--ink); }
  .opts { display: flex; flex-wrap: wrap; gap: 0.5rem; margin-top: 0.3rem; }

  /* her, on the balcony at home and in her room in a lesson; the house in the classic theme */
  .char { position: relative; padding: 0; overflow: hidden; min-height: 20rem; }
  .char canvas { position: absolute; inset: 0; width: 100%; height: 100%; display: block; }
  .home .char { grid-area: char; cursor: pointer; }
  .mas { display: none; position: absolute; inset: 0; place-items: center; }
  .mas svg { width: min(11rem, 60%); height: auto; }
  html:not([data-theme="anime"]) .mas { display: grid; }
  .bubble { position: absolute; bottom: 0.75rem; inset-inline-end: 0.75rem; background: #fff; color: #2b2b2b; border-radius: 0.8rem; padding: 0.35rem 0.8rem;
            font-size: 0.875rem; font-weight: 600; box-shadow: 0 0.4rem 1rem -0.6rem rgba(0,0,0,.6); z-index: 2; max-width: 80%; animation: bubIn .3s ease-out; }
  .bubble:empty { display: none; }
  @keyframes bubIn { from { transform: translateY(0.4rem); opacity: 0; } }
  .mascot .eye { transform-box: fill-box; transform-origin: center; animation: blink 4.6s infinite; }
  @keyframes blink { 0%, 93%, 100% { transform: scaleY(1); } 96% { transform: scaleY(.1); } }
  .mascot.happy { animation: hop .5s; } .mascot.oops { animation: shakeX .4s; }
  @keyframes hop { 40% { transform: translateY(-0.75rem); } }
  @keyframes shakeX { 25% { transform: translateX(-0.4rem); } 75% { transform: translateX(0.4rem); } }

  /* ---------- the keyboard, moved to the page that shows it ---------- */
  .kbslot:empty { display: none; }
  /* the Armonico Pi with a USB keyboard measured: its keys beside the device's own 13, under them when there is no room */
  .kbslot.two { display: flex; flex-wrap: wrap; justify-content: center; align-items: flex-end; gap: 0.9rem 1.1rem; }
  .kbslot.two > * { flex: none; margin: 0; max-width: 100%; }
  .kbext .kblbl { text-align: center; font-size: 0.8125rem; font-weight: 700; color: var(--mut); margin: 0 0 0.4rem; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .kbext .kblbl b { color: var(--ink); }
  .kbframe { direction: ltr; background: var(--frame); border-radius: 0.8rem; padding: 0.35rem; max-width: 100%; margin: 0 auto; }
  .kbwrap { direction: ltr; border-radius: 0.5rem; overflow: hidden; }
  .kbwrap.scroll { overflow-x: auto; }
  .kb { --k: 2.5rem; position: relative; width: 100%; user-select: none; -webkit-user-select: none; touch-action: manipulation; margin: 0 auto; }
  .w { position: absolute; top: 0; bottom: 0; border-radius: 0 0 0.5rem 0.5rem;
       background: linear-gradient(180deg, #e8e2d4, #fbf8f1 10%, #fbf8f1 86%, #efe8da);
       box-shadow: inset 0 -0.4375rem 0 #d8cfbd, inset -1px 0 0 #cfc6b4;
       display: flex; align-items: flex-end; justify-content: center; padding-bottom: calc(var(--k) * .3); transition: background .07s, transform .07s; }
  .b { position: absolute; top: 0; height: 62%; z-index: 2; border-radius: 0 0 0.4375rem 0.4375rem;
       background: linear-gradient(180deg, #2c3446, #151a26 70%, #0b0e15);
       box-shadow: inset 0 -0.375rem 0 #04060a, 0 0.25rem 0.375rem rgba(0,0,0,.4); transition: background .07s, transform .07s;
       display: flex; align-items: flex-end; justify-content: center; padding-bottom: 0.5rem; color: #fff; font-size: 0.7rem; font-weight: 700; }
  .dot { --col: #999; width: min(calc(var(--k) * .72), 2.25rem); height: min(calc(var(--k) * .72), 2.25rem); border-radius: 50%;
         background: var(--col); color: #fff; font-weight: 800; display: grid; place-items: center;
         font-size: clamp(0.5rem, calc(var(--k) * .36), 0.9375rem); letter-spacing: -0.02em; box-shadow: inset 0 -2px 0 rgba(0,0,0,.18); }
  .dot.dark { color: #1d1d1d; }
  .dot.small { width: calc(var(--k) * .3); height: calc(var(--k) * .3); font-size: 0; }
  .b .dot { display: none; }
  .labels-none .dot { display: none; }
  .kb.blind .dot { visibility: hidden; }
  .kb.keysonly .lit { background: var(--gold) !important; box-shadow: 0 0 1.5rem 0.2rem var(--gold), inset 0 -0.375rem 0 rgba(0,0,0,.18) !important; }
  .lit { background: var(--col) !important; box-shadow: 0 0 1.5rem 0.1875rem var(--col), inset 0 -0.375rem 0 rgba(0,0,0,.18) !important; transform: translateY(0.1875rem); }
  .w.lit .dot { background: #fff; color: #1d1d1d; }
  .lit.target { animation: glow 1s ease-in-out infinite; }
  .lit.demo { box-shadow: 0 0 0 0.1875rem #fff inset, 0 0 1.5rem 0.1875rem var(--col) !important; }
  .lit.wrong { background: var(--bad) !important; box-shadow: 0 0 1.625rem 0.25rem var(--bad) !important; animation: shake .25s; }
  .lit.them { background: var(--them) !important; box-shadow: 0 0 1.5rem 0.1875rem var(--them), inset 0 -0.375rem 0 rgba(0,0,0,.18) !important; }
  .kb.live .w, .kb.live .b { cursor: pointer; }
  .kbhead { display: flex; align-items: center; gap: 0.6rem; flex-wrap: wrap; margin-bottom: 0.45rem; }
  .heard { display: inline-flex; align-items: center; gap: 0.45rem; color: var(--mut); font-size: 0.85rem; font-weight: 600; white-space: nowrap; min-height: 1.9rem; }
  .pchint { margin: 0.5rem 0 0; font-size: 0.8125rem; color: var(--mut); }
  .pchint b { color: var(--ink); direction: ltr; unicode-bidi: isolate; }

  /* ---------- a lesson ---------- */
  .lgrid { display: grid; grid-template-columns: minmax(0, 1fr) 22rem; gap: 0.7rem; }
  .rounds { display: flex; gap: 0.35rem; margin: 0 0 0.6rem; }
  .rounds:empty { display: none; }
  .rounds span { flex: 1; text-align: center; padding: 0.35rem 0.3rem; border-radius: 0.55rem; background: var(--pane2); font-size: 0.8125rem; font-weight: 700; color: var(--mut); border: 2px solid transparent; }
  .rounds span.d { color: var(--ok); } .rounds span.on { border-color: var(--sel); color: var(--ink); }
  .rounds.trail { gap: 1rem; } .rounds.trail span { flex: none; background: none; border: 0; padding: 0; }
  .rounds.trail span.on { color: var(--sel); }
  .now { position: relative; display: flex; align-items: center; justify-content: center; gap: 1rem; flex-wrap: wrap; text-align: center; min-height: 5.5rem; }
  .what { color: var(--ink); font-weight: 800; font-size: 1.2rem; margin: 0; }
  .sticker { --col: #34507a; width: 4.6rem; height: 4.6rem; border-radius: 50%; display: grid; place-items: center; flex: none;
             font-size: 2.2rem; font-weight: 900; color: #fff;
             background: radial-gradient(circle at 35% 30%, rgba(255,255,255,.35), transparent 55%), var(--col);
             box-shadow: 0 0.6rem 1.4rem -0.5rem var(--col), inset 0 -0.4rem 0 rgba(0,0,0,.18); }
  .sticker.dark { color: #1d1d1d; }
  .sticker.neutral { --col: #5b6d8c; color: #eef3fb; font-size: 1.6rem; }
  .sticker.pulse { animation: pop .9s ease-in-out infinite; }
  .tag { padding: 0.2rem 0.6rem; border-radius: 0.5rem; font-weight: 700; font-size: 0.8125rem; background: var(--pane2); border: 1px solid var(--line); }
  .tag.hand { color: var(--link); } .tag:empty { display: none; }
  .seq { display: flex; flex-wrap: wrap; gap: 0.45rem; direction: ltr; max-height: 9rem; padding: 0.6rem 0.3rem;
         align-content: safe center; justify-content: safe center; overflow-y: auto; }
  .bead { --col: #34507a; min-width: 2.6rem; padding: 0.35rem 0.5rem 0.3rem; border-radius: 0.7rem; text-align: center; font-size: 1.1rem; font-weight: 800;
          color: #fff; background: var(--col); box-shadow: inset 0 -0.2rem 0 rgba(0,0,0,.2); transition: transform .15s; }
  .bead.dark { color: #1d1d1d; }
  .bead small { display: block; font-size: 0.7rem; font-weight: 700; opacity: .85; }
  .bead.done { background: transparent; color: var(--col); box-shadow: inset 0 0 0 2px var(--col); transform: scale(.9); }
  .bead.cur { transform: translateY(-0.2rem) scale(1.1); box-shadow: 0 0 0 0.18rem var(--sel), 0 0.5rem 1.2rem -0.3rem var(--col); }
  .bead.blank { --col: #5b6d8c; color: #eef3fb; min-width: 1.9rem; font-size: 0.95rem; }
  .bead.blank.cur { --col: var(--acc); color: var(--accInk); }
  .progress { height: 0.4rem; border-radius: 0.2rem; background: var(--track); overflow: hidden; margin: 0.2rem 0 0.7rem; }
  .progress i { display: block; height: 100%; width: 0; transition: width .4s; background: var(--acc); }
  .plan td:first-child { width: 1.6rem; color: var(--mut); font-weight: 800; }
  .plan tr.on td { font-weight: 800; color: var(--ink); }
  .plan tr.d td:first-child { color: var(--ok); }
  .lside .char { min-height: 0; aspect-ratio: 16 / 9; }
  body.focus .lidle, body.replaying .lidle { display: none; }
  body:not(.focus):not(.replaying) .lrun { display: none; }
  .lidle { grid-template-columns: minmax(0, 1fr) 22rem; }
  .who { display: none; font-weight: 800; font-size: 0.95rem; padding: 0.3rem 0.75rem; border-radius: 0.6rem; }
  body.replaying .who { display: inline-block; }
  .who.you { background: var(--you); color: var(--navy); } .who.them { background: var(--them); color: var(--navy); }
  .pedal { display: none; font-size: 0.8125rem; font-weight: 700; padding: 0.2rem 0.6rem; border-radius: 0.5rem; background: var(--pane2); color: var(--mut); }
  body.replaying .pedal { display: inline-block; } .pedal.down { background: var(--you); color: var(--navy); }
  body.replaying #stopBtn { display: none; }
  .replaybar { display: none; align-items: center; gap: 0.75rem; background: var(--pane); border: 1px solid var(--line); padding: 0.6rem 0.8rem; border-radius: 0.8rem; font-weight: 700; margin-bottom: 0.7rem; flex-wrap: wrap; }
  body.replaying .replaybar { display: flex; }
  .replaybar .name { font-size: 0.875rem; color: var(--mut); }
  .rbtn { border: 0; width: 2.5rem; height: 2.5rem; border-radius: 50%; background: var(--acc); color: var(--accInk); display: grid; place-items: center; flex: none; }
  .scrub { position: relative; flex: 1; min-width: 12rem; height: 2.1rem; direction: ltr; }
  .lanes { position: absolute; left: 0; right: 0; top: 0.25rem; height: 1.6rem; border-radius: 0.5rem; background: var(--chip); overflow: hidden; }
  .lanes i { position: absolute; height: 0.65rem; border-radius: 0.18rem; }
  .lanes i.you { top: 2px; background: var(--you); } .lanes i.them { bottom: 2px; background: var(--them); }
  .scrub input { position: absolute; inset: 0; width: 100%; height: 100%; margin: 0; opacity: 0; cursor: pointer; }
  .head { position: absolute; top: 0; bottom: 0; width: 0.18rem; margin-left: -1px; background: var(--ink); border-radius: 2px; pointer-events: none; }
  .legend { display: inline-flex; gap: 0.7rem; font-size: 0.8125rem; color: var(--mut); }
  .legend b { display: inline-block; width: 0.7rem; height: 0.7rem; border-radius: 0.18rem; margin-inline-end: 0.3rem; vertical-align: -1px; }
  #replayTime { direction: ltr; unicode-bidi: isolate; }

  /* ---------- free play ---------- */
  .toolbar { display: flex; align-items: center; gap: 0.5rem; flex-wrap: wrap; margin-bottom: 0.7rem; }
  .live { border: 1px solid var(--line); border-radius: 0.55rem; padding: 0.4rem 0.7rem; font-weight: 700; font-size: 0.8125rem; background: var(--pane2); color: var(--mut);
          display: inline-flex; align-items: center; gap: 0.45rem; }
  .live i { width: 0.55rem; height: 0.55rem; border-radius: 50%; background: #8595ad; }
  .live.on { color: var(--accInk); background: var(--acc); border-color: transparent; }
  .live.on i { background: var(--accInk); }
  #soundBtn.on { color: #fff; background: var(--ok); } #soundBtn.on i { background: #fff; }
  #pedalBtn.on { color: var(--navy); background: var(--gold); } #pedalBtn.on i { background: var(--navy); }
  #pedalBtn.feet i { background: var(--gold); box-shadow: 0 0 0 0.25rem rgba(226,176,74,.35); }
  #recBtn.on { background: var(--bad); color: #fff; } #recBtn.on i { background: #fff; animation: beat 1s infinite; }
  .vol { display: inline-flex; align-items: center; gap: 0.45rem; background: var(--pane2); border: 1px solid var(--line); border-radius: 0.55rem; padding: 0.3rem 0.65rem; color: var(--mut); font-weight: 700; font-size: 0.8125rem; }
  .vol input { width: 5rem; } .vol b { min-width: 2.6rem; text-align: end; }
  .fall { position: relative; height: 8rem; border-radius: 0.6rem; background: rgba(0,0,0,.14); overflow: hidden; margin: 0 auto 0.4rem; }
  html[data-theme="anime"] .fall { background: rgba(40,30,40,.12); }
  .fall i { position: absolute; bottom: 0; height: 1.4rem; border-radius: 0.25rem; opacity: .9; background: var(--col, var(--acc)); }

  /* ---------- songs ---------- */
  .songs2 { grid-template-columns: minmax(0, 1fr) 22rem; }
  .songrow { display: grid; grid-template-columns: minmax(0, 1fr) auto 9rem 12.5rem; gap: 0.6rem 0.75rem; align-items: center; padding: 0.6rem 0.2rem; border-bottom: 1px solid var(--line); }
  .songrow:last-child { border-bottom: 0; }
  .songrow .nm { font-weight: 800; font-size: 0.975rem; }
  .songrow .nm .ic { color: var(--mut); margin-inline-start: 0.3rem; }
  .songrow .meta { font-size: 0.8125rem; color: var(--mut); }
  .songrow .due { color: var(--dueInk); background: var(--dueBg); font-weight: 700; padding: 0 0.35rem; border-radius: 0.3rem; }
  .songrow .done { color: var(--ok); font-weight: 700; }
  .songrow .acts { display: flex; gap: 0.35rem; align-items: center; }
  /* every row lines up (the buttons at the end of a fixed column), and the time as on the device: the
     length next to ▶, and while it plays the bar is the player's, time played and length under it, left to right */
  .songrow .acts.tail { justify-content: flex-end; }
  .songrow .len { font-size: 0.8125rem; font-weight: 700; color: var(--gold, #f0a45a); min-width: 2.6rem; font-variant-numeric: tabular-nums; }
  .songrow .bar7 { position: relative; overflow: visible; direction: ltr; }
  .songrow .bar7 .tm { display: none; position: absolute; inset-inline: 0; top: 0.7rem; font-size: 0.72rem; font-weight: 700;
                       justify-content: space-between; font-variant-numeric: tabular-nums; color: var(--mut); }
  .songrow .bar7 .tm b:first-child { color: var(--gold, #f0a45a); }
  .songrow .bar7 .knob { display: none; position: absolute; top: 50%; width: 0.65rem; height: 0.8rem; margin: -0.4rem 0 0 -0.32rem;
                         border-radius: 0.3rem; background: var(--gold, #f0a45a); }
  .songrow.playing .bar7 .tm { display: flex; }
  .songrow.playing .bar7 .knob { display: block; }
  .songrow.playing .bar7 i { background: var(--gold, #f0a45a); border-radius: 0.25rem; }
  .songrow.playing .len { visibility: hidden; }
  .songrow .tags { display: flex; gap: 0.3rem; flex-wrap: wrap; margin-top: 0.25rem; }
  .songrow .tg { font-size: 0.7rem; font-weight: 700; color: var(--mut); background: var(--chip); padding: 0.02rem 0.45rem; border-radius: 0.35rem; }
  .songrow .tg.up { color: var(--link); }
  .songrow .credit { font-size: 0.75rem; color: var(--mut); text-decoration: none; }
  a.credit:hover { color: var(--link); }
  .lvfilter { flex-wrap: wrap; }
  .lvfilter small { opacity: .7; font-weight: 700; margin-inline-start: 0.25rem; }
  .addsong.over { outline: 2px dashed var(--sel); outline-offset: -0.4rem; }
  .addrow { display: flex; gap: 0.5rem; flex-wrap: wrap; align-items: center; margin-top: 0.45rem; }
  .addrow input { flex: 1; min-width: 9rem; }
  .addrow label.btn { cursor: pointer; }
  .hit { display: flex; align-items: center; gap: 0.6rem; padding: 0.45rem 0; border-top: 1px solid var(--line); }
  #qRes:not(:empty) { margin-top: 0.55rem; }
  .hit span { flex: 1; min-width: 0; } .hit .btn { padding: 0.35rem 0.75rem; font-size: 0.8rem; }
  .hit b { display: block; font-weight: 700; } .hit small { display: block; font-size: 0.75rem; color: var(--mut); }
  .hitcount { font-size: 0.8125rem; color: var(--mut); padding-bottom: 0.4rem; }
  .pager { display: flex; justify-content: center; gap: 0.3rem; padding-top: 0.6rem; flex-wrap: wrap; }
  .pager button { min-width: 2rem; height: 2rem; border: 1px solid var(--line); background: var(--pane2); color: var(--ink); border-radius: 0.45rem; font-weight: 700; font-size: 0.8125rem; }
  .pager button.on { background: var(--acc); border-color: var(--acc); color: var(--accInk); }
  .pager button:disabled:not(.on) { opacity: .4; cursor: default; }
  .pager .gap { color: var(--mut); padding: 0 0.15rem; font-size: 0.8125rem; align-self: center; }

  /* ---------- progress ---------- */
  .kpi4 { grid-template-columns: repeat(4, minmax(0, 1fr)); }
  .kpi4 .val { font-size: 1.8rem; }
  .prog2 { grid-template-columns: minmax(0, 1.25fr) minmax(0, 1fr); margin-top: 0.7rem; }
  .item { display: flex; align-items: center; gap: 0.55rem; padding: 0.5rem 0; border-top: 1px solid var(--line); font-size: 0.875rem; }
  .list > div > .item:first-child { border-top: 0; }
  .item .grow { flex: 1; min-width: 0; } .item b { margin-inline-end: 0.5rem; } .item small { color: var(--mut); font-size: 0.8125rem; }
  /* a song's name in English and a date beside it ran into each other and swapped sides in Hebrew: the
     name on its line, the details under it, each piece kept whole */
  .item .grow > b { display: block; margin: 0; unicode-bidi: isolate; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .item .grow > small { display: block; margin-top: 0.1rem; }
  .item .grow > small bdi { unicode-bidi: isolate; }
  .item .midi { color: var(--link); font-weight: 800; font-size: 0.72rem; text-decoration: none; letter-spacing: .03em; }
  .item .play, .item .del { width: 2rem; height: 2rem; }

  /* ---------- smart home and settings: tiles in two columns, as on the device ---------- */
  .smart2 { grid-template-columns: minmax(0, 1.2fr) minmax(0, 1fr); }
  .tiles { display: grid; grid-template-columns: 1fr 1fr; gap: 0.7rem; align-content: start; }
  .tile { min-height: 4.6rem; }
  a.tile, button.tile { display: block; text-align: start; color: inherit; text-decoration: none; font: inherit; cursor: pointer; width: 100%; }
  a.tile:hover, button.tile:hover { border-color: var(--sel); }
  details.tile > summary { list-style: none; cursor: pointer; display: flex; align-items: flex-start; gap: 0.5rem; }
  details.tile > summary::-webkit-details-marker { display: none; }
  details.tile > summary > div { flex: 1; min-width: 0; }
  details.tile > summary::after { content: ""; width: 0.5rem; height: 0.5rem; margin-top: 0.4rem; border: solid var(--mut); border-width: 0 2px 2px 0; transform: rotate(45deg); flex: none; transition: transform .15s; }
  details.tile[open] > summary::after { transform: rotate(-135deg); }
  details.tile[open] { border: 2px solid var(--sel); padding: calc(0.8rem - 1px) calc(0.95rem - 1px); grid-column: 1 / -1; }
  .setrows { margin-top: 0.45rem; }
  .setrow { display: flex; align-items: center; justify-content: space-between; gap: 0.75rem; padding: 0.6rem 0; border-top: 1px solid var(--line); flex-wrap: wrap; }
  .setrow > span { font-weight: 700; font-size: 0.9rem; flex: 1 1 14rem; }
  .setrow small { display: block; font-weight: 400; color: var(--mut); font-size: 0.8125rem; margin-top: 0.1rem; }
  .setrow > b { font-size: 0.9rem; }
  .setrow .live { flex: none; min-width: 4.5rem; justify-content: center; }
  #setSize b { align-self: center; min-width: 3.2rem; text-align: center; font-size: 0.8125rem; }
  #setSize button { direction: ltr; unicode-bidi: isolate; }
  .setnote { color: var(--mut); font-size: 0.8125rem; line-height: 1.6; margin: 0 0 1rem; }
  .kbm { display: flex; gap: 0.5rem; align-items: center; flex-wrap: wrap; }
  .kbm .big { font-size: 1.2rem; font-weight: 800; direction: ltr; unicode-bidi: isolate; }
  /* the city: a search box, and what it finds under it */
  .cityPick { position: relative; min-width: min(20rem, 60vw); }
  .cityPick input { width: 100%; }
  #cityRes { position: absolute; z-index: 30; inset-inline: 0; top: calc(100% + 0.3rem); list-style: none; margin: 0; padding: 0.3rem;
             background: var(--solid); border: 1px solid var(--line); border-radius: 0.7rem; box-shadow: 0 1rem 2rem -1rem rgba(0,0,0,.5); max-height: 18rem; overflow: auto; }
  #cityRes li { padding: 0.45rem 0.6rem; border-radius: 0.5rem; cursor: pointer; display: flex; flex-direction: column; }
  #cityRes li:hover, #cityRes li:focus { background: var(--pane2); outline: none; }
  #cityRes li span { font-size: 0.8rem; color: var(--mut); }
  #cityRes li.none { cursor: default; color: var(--mut); }
  .kbm .big.none { font-size: 0.9rem; font-weight: 500; color: var(--mut); direction: inherit; }

  /* ---------- about ---------- */
  .about2 { grid-template-columns: minmax(0, 1.5fr) minmax(0, 1fr); }
  .story .ahead { display: flex; align-items: center; gap: 0.9rem; margin-bottom: 0.4rem; }
  .story .ahead img { width: 3.2rem; height: 3.2rem; }
  .story .ahead h1 { margin: 0; font-size: 1.5rem; font-weight: 800; }
  .story .ahead .det { font-size: 0.9rem; }
  .story > p, .story .ablk p { margin: 0; padding: 0.8rem 0; border-top: 1px solid var(--line); line-height: 1.75; font-size: 0.95rem; }
  .story > p b, .story .ablk p b { display: block; font-size: 0.95rem; margin-bottom: 0.15rem; }
  .story > p br { display: none; }
  .methodtext p { margin: 0 0 0.7rem; line-height: 1.75; font-size: 0.95rem; }
  details.method { margin-top: 0.4rem; }
  details.method summary { cursor: pointer; color: var(--link); font-weight: 700; font-size: 0.875rem; list-style: none; display: inline-block; }
  details.method summary::-webkit-details-marker { display: none; }
  details.method[open] summary .arr { display: inline-block; transform: rotate(90deg); }
  html[dir="rtl"] details.method[open] summary .arr { transform: rotate(-90deg); }
  .deep { counter-reset: step; margin-top: 0.8rem; line-height: 1.7; font-size: 0.9rem; }
  .deep h4 { margin: 0 0 0.2rem; font-size: 0.95rem; font-weight: 800; }
  .deep p { margin: 0; }
  .deep .lead { padding-bottom: 0.8rem; }
  .deep .step { border-top: 1px solid var(--line); padding: 0.8rem 0 0.8rem 0; display: grid; grid-template-columns: 2.4rem 1fr; gap: 0 0.6rem; }
  .deep .step::before { counter-increment: step; content: counter(step, decimal-leading-zero); grid-row: 1 / span 2; font-size: 1.2rem; font-weight: 800; color: var(--mut); }
  .note { border-inline-start: 3px solid var(--gold); padding-inline-start: 0.9rem; margin-top: 0.8rem; line-height: 1.7; }
  .note b { color: var(--link); }
  .credits { list-style: none; margin: 0; padding: 0; }
  .credits li { border-top: 1px solid var(--line); padding: 0.6rem 0; font-size: 0.85rem; }
  .credits li:first-child { border-top: 0; }
  .credits b { display: block; }
  .credits p { margin: 0.1rem 0 0.2rem; color: var(--mut); line-height: 1.55; }
  .credits .links { display: flex; flex-wrap: wrap; gap: 0.2rem 0.9rem; font-weight: 700; }
  .credits .links a { text-decoration: none; unicode-bidi: isolate; }
  .vclcard { background: rgba(10,14,22,.88) !important; color: #cfd6e2; border-color: transparent !important; }
  .vclcard img { width: 100%; max-width: 19rem; display: block; }
  .vclcard p { margin: 0.6rem 0 0; font-size: 0.85rem; line-height: 1.6; color: #b9c4d6; }
  .vclcard a { color: #e8c06a; }

  /* ---------- footer ---------- */
  footer { width: 100%; max-width: 86rem; margin: 0 auto; padding: 0 1.25rem 1.1rem; }
  footer .fpane { display: flex; align-items: center; gap: 0.6rem 1.2rem; flex-wrap: wrap; background: var(--head); color: var(--mut); border-radius: 0.8rem; padding: 0.75rem 1rem; font-size: 0.8125rem; }
  footer .fpane ul { list-style: none; display: flex; flex-wrap: wrap; gap: 0.2rem 0.9rem; margin: 0; padding: 0; }
  footer .fpane a { color: var(--ink); text-decoration: none; }
  footer .fpane a:hover { text-decoration: underline; }
  footer .fpane .vcl { height: 2.1rem; margin-inline-start: auto; }

  /* ---------- language: a flag that opens the list of languages ---------- */
  .langPick { position: relative; }
  .langCur { display: inline-flex; align-items: center; gap: 0.3rem; height: 2.1rem; padding: 0 0.45rem; border: 1px solid var(--line); background: var(--pane2); color: var(--mut); border-radius: 0.55rem; font-size: 0.75rem; }
  .langCur:hover, .langPick.open .langCur { border-color: var(--sel); }
  .flag { width: 1.35rem; height: 0.95rem; border-radius: 2px; box-shadow: 0 0 0 1px rgba(0,0,0,.12); display: block; }
  .langList { position: absolute; top: calc(100% + 0.35rem); inset-inline-end: 0; z-index: 30; margin: 0; padding: 0.3rem; list-style: none;
              background: var(--solid); border: 1px solid var(--line); border-radius: 0.6rem; box-shadow: var(--shadow); min-width: 9rem; display: none; }
  .langPick.open .langList { display: block; }
  .langList li { display: flex; align-items: center; gap: 0.6rem; padding: 0.45rem 0.6rem; border-radius: 0.45rem; cursor: pointer; font-weight: 600; font-size: 0.875rem; }
  .langList li:hover, .langList li:focus { background: var(--chip); outline: none; }
  .langList li.on::after { content: "✓"; margin-inline-start: auto; color: var(--link); }

  /* ---------- who is playing ---------- */
  .whobtn { display: inline-flex; align-items: center; gap: 0.4rem; border: 1px solid var(--line); background: var(--pane2); color: var(--ink);
            border-radius: 99px; padding: 0.15rem 0.7rem 0.15rem 0.15rem; font-weight: 700; font-size: 0.85rem; max-width: 10rem; }
  html[dir="rtl"] .whobtn { padding: 0.15rem 0.15rem 0.15rem 0.7rem; }
  .whobtn:hover { border-color: var(--sel); }
  .whobtn .nm { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .av { width: 1.7rem; height: 1.7rem; border-radius: 50%; display: inline-grid; place-items: center; flex: none; background: var(--avc, var(--acc)); color: #fff; font-weight: 800; font-size: 0.85rem; }
  .proflist { display: grid; grid-template-columns: repeat(auto-fill, minmax(8.5rem, 1fr)); gap: 0.55rem; margin: 0.9rem 0; }
  .prof { position: relative; display: flex; flex-direction: column; align-items: center; gap: 0.35rem; padding: 0.9rem 0.5rem 0.7rem;
          border: 2px solid var(--line); border-radius: 0.9rem; background: var(--pane2); color: var(--ink); cursor: pointer; }
  .prof:hover { border-color: var(--sel); }
  .prof.on { border-color: var(--sel); cursor: default; }
  .prof .av { width: 2.8rem; height: 2.8rem; font-size: 1.2rem; }
  .prof b { font-size: 0.9rem; max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .prof small { font-size: 0.75rem; color: var(--mut); min-height: 1em; }
  .prof.on small { color: var(--link); font-weight: 700; }
  .prof .del { position: absolute; top: 0.3rem; inset-inline-end: 0.3rem; width: 1.6rem; height: 1.6rem; border-radius: 50%; border: 0; background: transparent; color: var(--mut); font-size: 1rem; }
  .prof .del:hover { background: var(--bad); color: #fff; }
  .profpin { background: var(--chip); border-radius: 0.8rem; padding: 0.8rem; margin-bottom: 0.7rem; }
  .profpin label { display: block; font-weight: 700; margin-bottom: 0.45rem; }
  .frow { display: flex; gap: 0.5rem; flex-wrap: wrap; margin-top: 0.45rem; }
  .frow input { flex: 1 1 9rem; }
  .profform { border-top: 1px solid var(--line); padding: 0.7rem 0; }
  .profform summary { cursor: pointer; font-weight: 700; color: var(--link); }
  .chk { display: flex; align-items: center; gap: 0.4rem; margin-top: 0.45rem; font-size: 0.875rem; color: var(--mut); }

  /* ---------- dialogs ---------- */
  .modal { position: fixed; inset: 0; background: rgba(10,16,30,.55); display: none; place-items: center; z-index: 50; padding: 1.2rem; }
  .modal.show { display: grid; }
  #restoreBox { z-index: 60; }
  .sheet { background: var(--solid); color: var(--ink); border: 1px solid var(--line); border-radius: 1rem; width: min(35rem, 100%); padding: 1.4rem; position: relative; overflow: hidden; max-height: 90vh; overflow-y: auto; box-shadow: var(--shadow); }
  .sheet h2 { margin: 0.3rem 0 0.25rem; font-size: 1.45rem; }
  .sheet h3 { font-size: 0.95rem; }
  .sheet .kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(7.5rem, 1fr)); gap: 0.55rem; margin: 1rem 0; }
  .sheet .kpis div { background: var(--chip); border-radius: 0.7rem; padding: 0.65rem; text-align: center; }
  .sheet .kpis b { display: block; font-size: 1.4rem; } .sheet .kpis span { font-size: 0.75rem; color: var(--mut); }
  .sheet ul { margin: 0 0 1rem; padding-inline-start: 1.1rem; color: var(--mut); line-height: 1.7; }
  .sheet .actions { display: flex; gap: 0.55rem; flex-wrap: wrap; }
  .eyebrow { display: inline-block; font-size: 0.75rem; font-weight: 800; color: var(--link); background: var(--chip); padding: 0.25rem 0.65rem; border-radius: 0.45rem; }
  #codeIn { font: inherit; font-size: 2rem; letter-spacing: 0.5rem; text-align: center; width: 100%; padding: 0.55rem; border-radius: 0.8rem; border: 2px solid var(--line); background: var(--pane2); color: var(--ink); }
/*addon:css*/
  .toast { position: fixed; left: 50%; bottom: 1.5rem; transform: translateX(-50%) translateY(1.2rem); opacity: 0; transition: .25s; z-index: 60; pointer-events: none;
           background: #1b2236; color: #fff; padding: 0.7rem 1.15rem; border-radius: 0.7rem; font-weight: 600; box-shadow: 0 0.8rem 2.4rem rgba(0,0,0,.3); max-width: 90vw; }
  .toast.show { opacity: 1; transform: translateX(-50%); }
  .toast.warn { background: #b45309; } .toast.good { background: var(--ok); }
  .burst i { position: absolute; left: 50%; top: 50%; width: 0.6rem; height: 0.6rem; border-radius: 50%; animation: fly .5s ease-out forwards; }
  .confetti { position: absolute; inset: 0; pointer-events: none; }
  .confetti i { position: absolute; top: -0.75rem; width: 0.55rem; height: 0.85rem; border-radius: 2px; animation: fallDown 2.2s linear forwards; }

  /* edit mode: whole blocks are edited as free HTML, in the language on screen */
  #edToggleBtn.edtool { background: var(--gold) !important; color: #1d1606 !important; border: 0 !important; }
  #edToggleBtn.edtool .edtxt { font-size: 0.8rem; }
  body.edMode #edToggleBtn.edtool { background: var(--navy) !important; color: #fff !important; }
  #edBar { position: fixed; top: 50%; left: 0.8rem; transform: translateY(-50%); z-index: 75; display: none; flex-direction: column; gap: 0.4rem; width: 8.5rem;
           background: var(--solid); border: 1px solid var(--line); border-radius: 0.9rem; padding: 0.7rem; box-shadow: var(--shadow); }
  body.edMode #edBar { display: flex; }
  #edBar .edBarLbl { font-weight: 800; font-size: 0.8rem; text-align: center; padding-bottom: 0.15rem; border-bottom: 1px solid var(--line); }
  #edBar .edSpacer { display: none; }
  #edBar button { width: 100%; border: 1px solid var(--line); background: var(--chip); color: var(--ink); border-radius: 0.6rem; padding: 0.4rem 0.6rem; font-weight: 700; font-size: 0.82rem; }
  #edBar button.on { background: var(--acc); color: var(--accInk); border-color: var(--acc); }
  #edBar .edDone { background: var(--gold); color: #1d1606; border-color: var(--gold); margin-top: 0.15rem; }
  body.edMode [data-tkey].edPick { outline: 2px dashed var(--gold2); outline-offset: 3px; border-radius: 0.25rem; cursor: pointer; }
  body.edMode [data-tkey].edPick:hover { background: rgba(226,176,74,.16); }
  #edModal { position: fixed; inset: 0; background: rgba(10,16,30,.55); display: none; place-items: center; z-index: 90; padding: 1.1rem; }
  #edModal.show { display: grid; }
  #edModal .edBox { background: var(--solid); color: var(--ink); border: 1px solid var(--line); border-radius: 1rem; width: min(46rem, 100%); max-height: 92vh; display: flex; flex-direction: column; overflow: hidden; box-shadow: var(--shadow); }
  #edModal .edTop { display: flex; align-items: baseline; gap: 0.6rem; padding: 0.9rem 1.1rem; border-bottom: 1px solid var(--line); }
  #edModal .edTop .edKey { font-size: 0.78rem; color: var(--mut); direction: ltr; unicode-bidi: isolate; }
  #edModal .edTop .edLang { margin-inline-start: auto; font-size: 0.8rem; font-weight: 700; color: var(--link); }
  #edModal .edPrev { padding: 0.9rem 1.1rem; border-bottom: 1px dashed var(--line); overflow: auto; max-height: 34vh; }
  #edModal .edPrevLbl { font-size: 0.72rem; color: var(--mut); padding: 0.5rem 1.1rem 0; }
  #edModal textarea { border: 0; border-top: 1px solid var(--line); resize: vertical; min-height: 8rem; padding: 0.8rem 1.1rem; font-family: ui-monospace, Menlo, Consolas, monospace; font-size: 0.82rem;
                      line-height: 1.5; direction: ltr; text-align: left; background: var(--solid); color: var(--ink); outline: none; }
  #edModal .edImgTools { display: none; flex-wrap: wrap; align-items: center; gap: 0.35rem; padding: 0.6rem 1.1rem; border-top: 1px solid var(--line); }
  #edModal .edImgTools.show { display: flex; }
  #edModal .edImgTools .edImgLbl { font-size: 0.78rem; font-weight: 700; color: var(--mut); margin-inline: 0.3rem 0.1rem; }
  #edModal .edImgTools button { border: 1px solid var(--line); background: var(--pane2); border-radius: 0.5rem; padding: 0.3rem 0.6rem; font-weight: 700; font-size: 0.78rem; }
  #edModal .edBtns { display: flex; flex-wrap: wrap; gap: 0.4rem; align-items: center; padding: 0.75rem 1.1rem; border-top: 1px solid var(--line); }
  #edModal .edBtns .edSpacer { flex: 1; }
  #edModal .edBtns button { border: 0; border-radius: 0.55rem; padding: 0.45rem 0.9rem; font-weight: 700; font-size: 0.82rem; }
  #edModal .edBtns .save { background: var(--gold); color: #1d1606; }
  #edModal .edBtns .ghost { background: var(--chip); color: var(--mut); }
  #edModal .edBtns .warn { background: #fbe4e4; color: #9a2020; }

  /* labels made of Latin letters and digits only: they would otherwise read backwards (3 2 1, −A) */
  #labels [data-l="num"], #labels [data-l="abc"], #smaller, #bigger, #kLearned { direction: ltr; unicode-bidi: isolate; }

  @keyframes pop  { 50% { transform: scale(1.06); } }
  @keyframes glow { 50% { filter: brightness(1.2); } }
  @keyframes beat { 50% { opacity: .35; } }
  @keyframes shake { 25% { transform: translate(-2px, 0.1875rem); } 75% { transform: translate(2px, 0.1875rem); } }
  @keyframes fly  { from { transform: translate(-50%, -50%); opacity: 1; } to { transform: translate(calc(-50% + var(--x)), calc(-50% + var(--y))) scale(.4); opacity: 0; } }
  @keyframes fallDown { to { transform: translateY(110vh) rotate(540deg); } }

  /* ---------- narrower screens and phones ---------- */
  @media (max-width: 75rem) {
    .home { grid-template-columns: 17rem minmax(0, 1fr); grid-template-areas: "clock now" "stats now" "char char" "kb kb"; }
    .home .char { min-height: 18rem; }
  }
  @media (max-width: 62rem) {
    .home, .lgrid, .lidle, .songs2, .prog2, .smart2, .about2, .kpi4 { grid-template-columns: 1fr !important; grid-template-areas: none !important; }
    .home > * { grid-area: auto !important; }
    .home .homeNow { order: 1; } .home .char { order: 2; } .home .homeStats { order: 3; } .home > :last-child { order: 4; }
    .kpi4 { grid-template-columns: 1fr 1fr !important; }
    header.top .bar { flex-wrap: wrap; height: auto; padding-top: 0.5rem; padding-bottom: 0.4rem; row-gap: 0.4rem; }
    nav { order: 3; width: 100%; }
    .tools { flex: 0 1 auto; flex-wrap: wrap; justify-content: flex-end; }
    .pill span { display: none; }
  }
  @media (max-width: 40rem) {
    .tiles { grid-template-columns: 1fr; }
    .songrow { grid-template-columns: minmax(0, 1fr) auto; }
    .songrow .bar7 { display: none; }
    .whobtn .nm { display: none; }
    html[dir] .whobtn { padding: 0.15rem; }
    main { padding: 0.6rem 0.7rem 1rem; }
    .clock .t { font-size: 2.4rem; }
    /* the menu on a phone: two rows of tabs. In one row that scrolled, "Smart home" and "About" were past the edge
       with nothing to say they were there */
    nav { flex-wrap: wrap; overflow: visible; row-gap: 0.25rem; }
    nav a { padding: 0.35rem 0.5rem; }
  }
  html[data-theme="classicLight"] .setsel option { background: #fff; }

  /* ===== the layout of demo 2: one column in the middle, the scene across it, the card floating on it ===== */
  main, header.top .bar { max-width: 96rem; }
  /* on a computer the page was a narrow column in the middle, the keyboard pushed up over the scene and
     the three cards under it. A wide window now holds the scene and the keyboard side by side with the cards, close
     to the edges but not on them */
  @media (min-width: 90rem) {
    main, header.top .bar { max-width: min(116rem, calc(100vw - 5rem)); }
    .home2 { grid-template-columns: minmax(0, 1fr) clamp(19rem, 22vw, 25rem); grid-template-areas: "stage side" "kb side"; align-items: start; }
    .home2 > .stage { grid-area: stage; }
    .home2 > .kbpane { grid-area: kb; margin: 0; }
    .home2 > .tiles3 { grid-area: side; grid-template-columns: 1fr; align-content: start; }
    .home2 .char.scene { min-height: clamp(20rem, 25vw, 30rem); }
  }
  .app { padding-bottom: 3.6rem; }
  /* the picture behind the pages is the same rooftops, soft, so she is drawn once: in the scene, sharp */
  html[data-theme="anime"] #scene i { filter: blur(6px) saturate(1.05); transform: scale(1.04); }   /* 9px */
  html[data-theme="anime"] #scene::after { background: rgba(255,255,255,.08); }
  html[data-theme="anime"][data-dusk="dark"] #scene::after { background: rgba(8,10,24,.22); }
  .home2 { display: grid; gap: 0.8rem; }
  .stage { position: relative; }
  .char.scene { min-height: clamp(22rem, 44vw, 34rem); padding: 0; cursor: pointer; border-radius: 1.1rem; }
  .lidle .char.scene { min-height: clamp(20rem, 40vw, 30rem); }
  /* on the right in both languages: the picture is not mirrored, and her balcony is on its left */
  .float { position: absolute; z-index: 2; right: 1.3rem; bottom: 4.4rem; width: min(23rem, 42%);
           background: var(--pane); backdrop-filter: blur(14px) saturate(1.1); -webkit-backdrop-filter: blur(14px) saturate(1.1);
           box-shadow: 0 1rem 2.4rem -1.4rem rgba(0,0,0,.55); }
  .lidle .float { bottom: auto; top: 1.3rem; max-height: calc(100% - 2.6rem); overflow: auto; width: min(26rem, 44%); }
  .float .tlist:not(:empty) { margin-top: 0.75rem; padding-top: 0.6rem; border-top: 1px solid var(--line); font-size: 0.85rem; }
  .float .tlist #todayList:empty { display: none; }
  .kbpane { position: relative; z-index: 3; margin: -3.2rem 2.2rem 0; box-shadow: 0 1rem 2.4rem -1.6rem rgba(0,0,0,.6); }
  .tiles3 { grid-template-columns: repeat(3, minmax(0, 1fr)); align-items: stretch; }
  .tiles3 .clock .t { font-size: 2.6rem; }
  /* who is in the scene: a small label in its corner, where she is and what she does */
  .scene .whois { position: absolute; top: 1rem; left: 1.1rem; z-index: 2; background: rgba(255,255,255,.9); color: #2b2b2b;
                border-radius: 0.8rem; padding: 0.4rem 0.8rem; font-size: 0.8rem; line-height: 1.35; pointer-events: none; }
  .scene .whois b { display: block; font-size: 0.92rem; }
  .scene .whois:empty { display: none; }
  .scene .bubble { top: 1rem; bottom: auto; right: 1.1rem; left: auto; }
  /* between lessons the card floats at the top right and hid her line under it: there the line goes to
     the free side, under the label, and any bubble stays over a card */
  .scene .bubble { z-index: 3; }
  .lidle .scene .bubble:not(.byprimo) { right: auto; left: 1.1rem; top: 5.2rem; }
  .scene .bubble.byprimo, .bubble.byprimo { right: auto; bottom: auto; inset-inline-end: auto; border-bottom-left-radius: 0.2rem; }
  /* the character: her (the anime pictures, in any theme), Primo (the grand with the bow tie, as the device draws it), or none */
  .char .primo { display: none; position: absolute; left: 50%; bottom: 7%; width: min(50%, 25rem); transform: translateX(-50%);
                 user-select: none; pointer-events: none; animation: primoBob 4.2s ease-in-out infinite; }
  .lside .char .primo { width: 70%; bottom: 4%; }
  html[data-char="primo"] .char .primo { display: block; }
  /* a soft light where he stands, so the dark grand reads on a dark sky too */
  html[data-char="primo"] .char { background-image: radial-gradient(ellipse 38% 42% at 50% 62%, rgba(255,236,196,.42), rgba(255,236,196,0) 100%); }
  html[data-char="primo"][data-theme="classic"] .char, html[data-char="primo"][data-dusk="dark"] .char { background-image: radial-gradient(ellipse 38% 42% at 50% 62%, rgba(150,170,230,.34), rgba(150,170,230,0) 100%); }
  html:not([data-char="girl"]) .char canvas { display: none; }
  html[data-char="none"] .scene, html[data-char="none"] #roomChar { display: none; }
  html[data-char="none"] .float { position: static; width: auto; }
  html[data-char="none"] .kbpane { margin: 0; }
  @keyframes primoBob { 0%, 100% { transform: translateX(-50%) translateY(0); } 50% { transform: translateX(-50%) translateY(-0.4rem); } }
  @media (prefers-reduced-motion: reduce) { .char .primo { animation: none; } }
  /* the footer: one bar, fixed at the bottom */
  footer { position: fixed; left: 0; right: 0; bottom: 0; z-index: 15; max-width: none; padding: 0; }
  footer .fpane { border-radius: 0; flex-wrap: nowrap; padding: 0.5rem max(1.25rem, calc((100vw - 96rem) / 2 + 1.25rem)); gap: 0.4rem 1.1rem;
                  background: var(--head); color: var(--mut); border-top: 1px solid var(--line);
                  backdrop-filter: blur(10px); -webkit-backdrop-filter: blur(10px); white-space: nowrap; }
  footer .fpane ul { flex-wrap: nowrap; overflow: hidden; }
  @media (min-width: 90rem) { footer .fpane { padding-inline: max(3.75rem, calc((100vw - 116rem) / 2 + 1.25rem)); } }
  footer .fpane ul { gap: 0.2rem 1.4rem; }
  footer .fpane ul a { color: var(--ink); }
  footer .fpane ul a:hover { color: var(--ink); }
  footer .fpane a:focus-visible { outline: 2px solid var(--acc); outline-offset: 2px; border-radius: 0.25rem; }
  /* the signature: the logo alone at the end, the one that reads on the theme's panels */
  footer .fsig { margin-inline-start: auto; display: flex; align-items: center; }
  footer .fpane .vcl { height: 1.5rem; margin-inline-start: 0; }
  footer .vcl-d { display: none; }
  html[data-theme="classic"] footer .vcl-d, html[data-dusk="dark"] footer .vcl-d { display: block; }
  html[data-theme="classic"] footer .vcl-l, html[data-dusk="dark"] footer .vcl-l { display: none; }
  /* about: one sheet, as the device's about screen */
  .aboutsheet { max-width: 54rem; margin: 0 auto; padding: 1.5rem 1.9rem 1.6rem; }
  .ahead2 { display: flex; align-items: center; justify-content: space-between; gap: 1rem; flex-wrap: wrap; padding-bottom: 1rem; }
  .ahead2 .ahead { display: flex; align-items: center; gap: 0.9rem; }
  .ahead2 .ahead img { width: 3.4rem; height: 3.4rem; }
  .ahead2 h1 { margin: 0; font-size: 1.6rem; font-weight: 800; }
  .aver { display: flex; align-items: center; gap: 0.9rem; text-align: end; }
  .aver .val { font-size: 1rem; }
  .aboutsheet .story > p { padding: 0.9rem 0; }
  .methodbox { border-top: 1px solid var(--line); padding: 0.9rem 0 0.4rem; }
  .credlbl { border-top: 1px solid var(--line); padding-top: 0.9rem; margin-top: 0.6rem; }
  .aboutsheet .credits { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 0.55rem; margin-top: 0.5rem; }
  .aboutsheet .credits li { border: 1px solid var(--line); border-radius: 0.7rem; padding: 0.55rem 0.75rem; background: var(--pane2); }
  .aboutsheet .credits li:first-child { border-top: 1px solid var(--line); }
  /* the logo, a line under it and the link, one column in the middle */
  .aboutsheet .vclcard { margin-top: 1.3rem; border-radius: 0.9rem; padding: 1.4rem 1.3rem 1.3rem; display: flex; flex-direction: column; align-items: center; text-align: center; gap: 0.55rem; }
  .aboutsheet .vclcard img { width: 13rem; max-width: 70%; height: auto; }
  .aboutsheet .vclcard .vgh { font-size: 0.9rem; }
  .aboutsheet .vclcard p { margin: 0; }
  .house { margin-bottom: 0.7rem; }
  .htiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(13.5rem, 1fr)); gap: 0.7rem; }
  .htiles .htile { position: relative; padding: 0.9rem 1rem 0.9rem 3.9rem; border-radius: 1rem; min-height: 5.6rem; }
  html[dir="rtl"] .htiles .htile { padding: 0.9rem 3.9rem 0.9rem 1rem; }
  .htile .hic { position: absolute; top: 0.95rem; inset-inline-start: 0.95rem; width: 2.3rem; height: 2.3rem; border-radius: 50%;
                display: grid; place-items: center; background: rgba(140,150,170,.2); color: var(--mut); }
  .htile.hon .hic { background: rgba(226,176,74,.25); color: var(--gold); }
  .htile .hic .ic { width: 1.25rem; height: 1.25rem; }
  .htile .val { font-size: 1.15rem; }
  .hrecent { list-style: none; margin: 0.2rem 0 0; padding: 0; font-size: 0.82rem; line-height: 1.55; }
  /* the smart home: one column; every tile as Home Assistant draws its cards, an icon in a round, the name, the state */
  #p-smart .shead { font-size: 0.95rem; font-weight: 700; margin: 1.1rem 0.2rem 0.55rem; color: var(--ink); }
  #p-smart .ptitle + .shead { margin-top: 0.4rem; }
  .smtiles .tile { position: relative; padding: 0.9rem 1rem 0.9rem 3.9rem; border-radius: 1rem; text-align: start; min-height: 5.6rem; }
  html[dir="rtl"] .smtiles .tile { padding: 0.9rem 3.9rem 0.9rem 1rem; }
  .smtiles .tile .hic { position: absolute; top: 0.95rem; inset-inline-start: 0.95rem; width: 2.3rem; height: 2.3rem; border-radius: 50%;
                       display: grid; place-items: center; background: rgba(226,176,74,.22); color: var(--gold); }
  .smtiles .tile .hic .ic { width: 1.25rem; height: 1.25rem; }
  .smtiles .tile .val { font-size: 1.05rem; }
  .hempty { display: flex; align-items: center; gap: 0.9rem; padding: 0.9rem 1rem; border-radius: 1rem; }
  .hempty[hidden] { display: none; }
  .hempty .hic { flex: none; width: 2.3rem; height: 2.3rem; border-radius: 50%; display: grid; place-items: center;
                 background: rgba(140,150,170,.2); color: var(--mut); }
  .hempty .hic .ic { width: 1.25rem; height: 1.25rem; }
  .hempty p { margin: 0; font-size: 0.9rem; line-height: 1.5; }
  #p-smart .melody { margin-top: 1.1rem; }
  #p-smart .melody #scList:empty { display: none; }
  @media (max-width: 62rem) {
    .float, .lidle .float { position: static; width: auto; margin-top: 0.7rem; }
    .kbpane { margin: 0; }
    .char.scene { min-height: 18rem; }
    .tiles3 { grid-template-columns: 1fr 1fr; }
    .tiles3 .homePace { grid-column: 1 / -1; }
    /* the footer's links on a narrow screen: on more rows, never hidden (they were gone on every phone) */
    footer .fpane ul { flex-wrap: wrap; overflow: visible; }
  }
  #charBtn { display: inline-flex; align-items: center; gap: 0.3rem; }
  #charBtn .ic { width: 1rem; height: 1rem; }
  @media (max-width: 40rem) {
    #charBtn .nm { display: none; }
    .tiles3 { grid-template-columns: 1fr; }
    .tiles3 .homePace { grid-column: auto; }
    footer { position: static; }
    .app { padding-bottom: 0; }
    footer .fpane { flex-wrap: wrap; white-space: normal; }
    .aboutsheet { padding: 1rem; }
    .aboutsheet .credits { grid-template-columns: 1fr; }
  }
</style>
</head>
<body>
<div id="scene"><i id="sceneA"></i><i id="sceneB"></i></div><canvas id="stars"></canvas>
<div class="app">
<header class="top"><div class="bar">
  <a class="logo" href="#home" aria-label="Armonico"><img id="logoImg" alt="Armonico" src="/art/logos/armonico-logo-light.svg"></a>
  <nav id="nav">
    <a href="#home" data-go="home" data-tkey="nav.home">Home</a>
    <a href="#lesson" data-go="lesson" data-tkey="nav.lesson">Lesson</a>
    <a href="#play" data-go="play" data-tkey="nav.play">Play</a>
    <a href="#songs" data-go="songs" data-tkey="nav.songs">Songs</a>
    <a href="#progress" data-go="progress" data-tkey="nav.progress">Progress</a>
    <a href="#smart" data-go="smart" data-tkey="nav.smart">Smart home</a>
    <a href="#about" data-go="about" data-tkey="nav.about">About</a>
  </nav>
  <div class="tools">
    <span class="pill" id="pill"><i></i><span>Checking…</span></span>
    <button id="smaller" title="Smaller text">A−</button><button id="bigger" title="Bigger text">A+</button>
    <button id="theme" title="Theme"></button><button id="charBtn" title="Character"></button>
    <button id="setBtn" title="Settings" aria-label="Settings"><svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 6h9M17 6h3M4 12h3M11 12h9M4 18h11M19 18h1"/><circle cx="15" cy="6" r="2"/><circle cx="9" cy="12" r="2"/><circle cx="17" cy="18" r="2"/></svg></button>
    <button id="edToggleBtn" class="edtool" title="Edit the page">✎ <span class="edtxt">Edit</span></button>
    <button class="whobtn" id="whoBtn" title="Who is playing" aria-haspopup="dialog"><span class="av" id="whoAv"></span><span class="nm" id="whoName"></span></button>
    <div class="langPick"></div>
  </div>
</div></header>

<main>
<!-- ===== home: as the rest screen ===== -->
<section class="page" id="p-home"><div class="home2">
  <!-- the scene across the page, the lesson card floating on it -->
  <div class="stage">
    <div class="pane char scene" id="homeChar"><canvas id="balconyCv"></canvas><img class="primo" alt="" src="/art/primo/idle.png" draggable="false"><div class="whois" id="homeWho"></div><div class="bubble" id="homeSay"></div></div>
    <div class="pane sel today float">
        <div class="lbl" id="todayHead">Today</div>
        <div class="row" style="margin-top:0.3rem">
          <div class="ring" id="todayRing"><div><b id="todayPct">0%</b></div></div>
          <div style="min-width:0"><div class="song" id="todaySong">…</div><p id="todayText">Loading your songs…</p></div>
        </div>
        <div class="beads" id="todayBeads"></div>
        <div class="go"><button class="btn gold" id="todayGo">Start the first lesson</button><button class="ib" id="todayListen" title="Listen to the song"><svg class="ic fill" viewBox="0 0 24 24" aria-hidden="true"><path d="M7 4.5v15l12-7.5z"/></svg></button><a data-go="songs" href="#songs">All songs</a></div>
      <div class="tlist"><div id="todayList"></div></div>
    </div>
  </div>
  <div class="pane kbpane">
    <div class="kbhead"><span class="lbl" data-tkey="head.home.keyboard">The keyboard, live</span><span class="heard idleonly" id="heard"></span><span class="sp"></span><button class="live idleonly" id="live"><i></i><span id="liveTxt">Live</span></button></div>
    <div class="kbslot" data-slot="home"><div class="kbframe"><div class="kbwrap" id="kbwrap"><div class="kb" id="kb"></div></div></div></div>
  </div>
  <div class="grid tiles3">
    <div class="pane clock">
    <div class="t" id="clockT">--:--</div>
    <div class="d" id="clockD"></div>
    <div class="det" id="clockH"></div>
    <div id="skyWeek" hidden><div class="lbl" style="margin-top:0.7rem">This week in the sky</div><div id="skyWeekList"></div></div>
    </div>
    <div class="pane homeStats">
      <div class="lbl" data-tkey="head.home.stand">Where you stand</div>
    <div class="statline"><span><b id="sStreak">0</b> day streak</span><span><b id="sMin">0</b> minutes this week</span><span><b id="sPieces">0</b> new parts this week</span><span>last full run <b id="sScore">–</b></span></div>
    <div class="statline" id="sSkills" hidden></div>
    </div>
    <div class="pane homePace">
      <div class="lbl" data-tkey="head.home.pace">Pace</div>
    <div class="opts" id="pace">
      <div class="pseg" id="paceSeg"><button data-p="relaxed" title="1 new part in each lesson, and a slower demo">Relaxed</button><button data-p="steady" title="2 new parts in each lesson, and a medium demo">Steady</button><button data-p="fast" title="3 new parts in each lesson, and a faster demo">Fast</button></div>
    </div>
    <div class="tempo">
      <label title="Slower after two slips in a row, faster when a part comes out clean"><input type="checkbox" id="autoTempo"> Tempo adapts to you</label>
      <span id="speedAuto"></span>
      <label id="speedBox"><span>Demo speed</span><input type="range" id="speed" min="40" max="100" step="5"><b id="speedTxt"></b></label>
    </div>
    </div>
  </div>
</div></section>

<!-- ===== a lesson ===== -->
<section class="page" id="p-lesson">
  <div class="ptitle lrun"><h1 id="stageTitle">Lesson</h1><span class="sub" id="pieceTitle"></span>
    <div class="r"><span class="tag" id="noteTag"></span><span class="tag hand" id="hand"></span><span class="pedal" id="pedal">Pedal</span><button class="btn red" id="stopBtn"><svg class="ic fill" viewBox="0 0 24 24" aria-hidden="true"><rect x="5.5" y="5.5" width="13" height="13" rx="2"/></svg> Stop lesson</button></div></div>
  <div class="replaybar" id="replaybar">
    <button class="rbtn" id="replayPlay" title="Play or pause (space)"><svg class="ic fill" viewBox="0 0 24 24" aria-hidden="true"><rect x="6" y="4.5" width="4" height="15" rx="1"/><rect x="14" y="4.5" width="4" height="15" rx="1"/></svg></button>
    <div class="scrub"><div class="lanes" id="lanes"></div><div class="head" id="replayHead"></div><input type="range" id="seek" min="0" max="1" step="0.1" value="0" aria-label="Position"></div>
    <span id="replayTime">0:00 / 0:00</span>
    <span class="legend"><span><b style="background:var(--you)"></b>You</span><span><b style="background:var(--them)"></b>The lesson</span></span>
    <span class="name" id="replayName"></span>
    <button class="btn ghost" id="replayStop">Close</button>
  </div>
  <div class="grid lgrid lrun">
    <div class="pane">
      <div class="rounds" id="rounds"></div>
      <div class="now" id="now"><span class="who" id="who"></span><div class="sticker neutral" id="sticker">♪</div><p class="what" id="what"></p></div>
      <div class="seq" id="seq"></div>
      <div class="progress"><i id="fill"></i></div>
      <div class="kbslot" data-slot="lesson"></div>
    </div>
    <div class="grid lside">
      <div class="pane char" id="roomChar"><canvas id="roomCv"></canvas><img class="primo" alt="" src="/art/primo/idle.png" draggable="false"><div class="bubble" id="roomSay"></div></div>
    </div>
  </div>
  <div class="lidle stage">
    <div class="pane char scene" id="roomIdle"><canvas id="roomIdleCv"></canvas><img class="primo" alt="" src="/art/primo/idle.png" draggable="false"><div class="whois" id="roomIdleWho"></div><div class="bubble" id="roomIdleSay"></div></div>
    <div class="pane sel float">
      <div class="lbl">No lesson right now</div>
      <div class="val" id="lessonSong">…</div>
      <div class="det" id="lessonText"></div>
      <div class="beads" id="lessonBeads"></div>
      <div class="row" style="flex-wrap:wrap"><button class="btn gold" id="lessonGo">Start</button><button class="ib" id="lessonListen" title="Listen to the song"><svg class="ic fill" viewBox="0 0 24 24" aria-hidden="true"><path d="M7 4.5v15l12-7.5z"/></svg></button><span class="sp"></span><a class="det" data-go="songs" href="#songs">Another song</a></div>
      <div class="lbl" style="margin-top:0.9rem" data-tkey="head.lesson.how">How a lesson goes</div>
      <table class="plan" data-tkey="content.lesson.how"><tr><td>1</td><td>The last parts learned, on your own</td></tr>
        <tr><td>2</td><td>The new parts: listen and play, then from memory with the part before</td></tr>
        <tr><td>3</td><td>Everything at the end, with the band</td></tr></table>
    </div>
</div>
</section>

<!-- ===== free play ===== -->
<section class="page" id="p-play">
  <div class="ptitle"><h1 data-tkey="head.play">Play</h1><span class="sub" data-tkey="content.play.sub">The keyboard on the screen follows the real one.</span>
    <div class="r"><button class="live" id="recBtn" title="Record what you play here"><i></i><span id="recTxt">Record</span></button><button class="live" id="recPlay" title="Play back the recording" disabled><svg class="ic fill" viewBox="0 0 24 24" aria-hidden="true"><path d="M7 4.5v15l12-7.5z"/></svg> <span>Play back</span></button></div></div>
  <div class="pane">
    <div class="toolbar">
      <div class="seg" id="colors" title="Key colors"><button data-c="notes">Colors</button><button data-c="simple">Simple</button></div>
      <div class="seg" id="labels"><button data-l="num" class="on">1 2 3</button><button data-l="abc">C D E</button><button data-l="do">Do Re Mi</button><button data-l="pc" title="The computer key that plays each note"><svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="6" width="18" height="12" rx="2"/><path d="M7 10h1M11 10h1M15 10h1M7 14h10"/></svg></button><button data-l="none">None</button></div>
      <div class="seg" id="octDev" style="display:none" title="Octave of the device's keys"><button id="octDn">−</button><button id="octVal" disabled></button><button id="octUp">+</button></div>
      <span class="sp"></span>
      <button class="live idleonly" id="pedalBtn" title="Sustain pedal for the screen's keys"><i></i><span>Pedal</span></button>
      <button class="live" id="soundBtn" title="Play the notes on this device's speakers too"><i></i><span>Sound on this device</span></button>
      <label class="vol" title="Keyboard volume"><svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 9v6h4l5 4V5L8 9z"/><path d="M17 9a4 4 0 0 1 0 6"/></svg><input type="range" id="vol" min="0" max="100" step="1" value="100"><b id="volTxt">100%</b></label>
    </div>
    <div class="fall" id="fall"></div>
    <div class="kbslot" data-slot="play"></div>
    <p class="pchint idleonly" id="pcHint" hidden><span>Computer keys: Z to M and Q to P play, the space bar is the pedal, ← and → move an octave. Q is key</span> <b id="pcOct"></b></p>
    <p class="pchint idleonly">While this screen is open, keys on the keyboard trigger no shortcuts or automations. The stop key still works.</p>
  </div>
</section>

<!-- ===== songs ===== -->
<section class="page" id="p-songs">
  <div class="ptitle"><h1 data-tkey="head.songs">Your songs</h1><span class="sub" data-tkey="content.songs.sub">The bar shows how much of each song you have learned.</span>
    <div class="r"><div class="seg lvfilter" id="lvFilter" hidden></div></div></div>
  <div class="grid songs2">
    <div class="pane"><div id="songList"></div></div>
    <div class="grid">
      <div class="pane addsong" id="drop">
        <div class="lbl" data-tkey="head.songs.add">Add a song</div>
        <div class="addrow"><label class="btn ghost" title="A MIDI file (.mid) from this computer or phone. It can also be dropped here."><svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 16V4M7 9l5-5 5 5M5 20h14"/></svg> Upload a MIDI file<input type="file" id="upload" accept=".mid,.midi,.kar,audio/midi" multiple hidden></label></div>
        <div class="det" style="margin-top:0.45rem" data-tkey="content.songs.drop">Or drop a file here.</div>
      </div>
      <div class="pane">
        <div class="lbl" data-tkey="head.songs.search">Search free archives</div>
        <div class="addrow"><input id="q" placeholder="For example: minuet" aria-label="Search free archives"><button class="btn gold" id="qGo">Search</button></div>
        <div id="qRes"></div>
        <div class="det" style="margin-top:0.45rem" data-tkey="content.songs.searched">From Mutopia Project and Wikimedia Commons, archives whose files may be kept. The same search as /getmidi in Telegram.</div>
      </div>
    </div>
  </div>
</section>

<!-- ===== progress ===== -->
<section class="page" id="p-progress">
  <div class="ptitle"><h1 data-tkey="head.progress">Your progress</h1><span class="sub" data-tkey="content.progress.sub">Every lesson you played, and its recording.</span>
    <div class="r"><a class="btn ghost" href="/api/backup" data-save="piano-backup.zip" download><svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4v12M7 11l5 5 5-5M5 20h14"/></svg> Download a backup</a></div></div>
  <div class="grid kpi4">
    <div class="pane"><div class="lbl">Day streak</div><div class="val" id="pStreak">0</div><div class="det">days in a row with a lesson</div></div>
    <div class="pane"><div class="lbl">Minutes this week</div><div class="val" id="pMin">0</div><div class="det" id="pMinD"></div></div>
    <div class="pane"><div class="lbl">New parts this week</div><div class="val" id="pPieces">0</div><div class="det" id="pPiecesD"></div></div>
    <div class="pane"><div class="lbl">Skills measured</div><div class="kv" id="pSkills"></div></div>
  </div>
  <div class="grid prog2">
    <div class="pane list"><div class="lbl" data-tkey="head.progress.lessons">Recent lessons</div><div id="histList"></div></div>
    <div class="pane list"><div class="lbl" data-tkey="head.progress.recordings">Recordings</div><div id="recList"></div></div>
  </div>
</section>

<!-- ===== smart home ===== -->
<section class="page" id="p-smart">
  <div class="ptitle"><h1 data-tkey="head.smart">Smart home</h1><span class="sub" data-tkey="content.smart.sub">Outside a lesson, the same keys run things at home.</span></div>
  <!-- one column, three parts in their order of use: the house now, Armonico's own tiles, the melody shortcuts -->
  <h2 class="shead" data-tkey="head.smart.house">The house now</h2>
  <div class="house" id="house"><div class="htiles" id="houseTiles"></div>
    <div class="pane hempty" id="houseNote" hidden><span class="hic"><svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 11l9-8 9 8v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z"/></svg></span><p id="houseNoteText"></p></div></div>
  <h2 class="shead">Armonico</h2>
  <div class="htiles smtiles">
<!--addon:smart-->
      <a class="pane tile" href="/status" target="_blank" rel="noopener"><span class="hic"><svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 12h4l3-7 4 14 3-7h4"/></svg></span><div class="lbl">Status screen</div><div class="val">Show status</div><div class="det">The touch status screen, already signed in to the broker</div></a>
      <button class="pane tile" id="smCode" data-go="settings" data-open="tConn"><span class="hic"><svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/></svg></span><div class="lbl">The lesson screen's code</div><div class="val" id="smCodeV">…</div><div class="det">A screen is asked once on each device, and holds for 14 days</div></button>
      <button class="pane tile" data-go="settings" data-open="tKbd"><span class="hic"><svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><rect x="2" y="7" width="20" height="10" rx="1.5"/><path d="M7 7v6M12 7v6M17 7v6"/></svg></span><div class="lbl">The keyboard</div><div class="val" id="smKbd">…</div><div class="det">Which keyboard, and its range</div></button>
  </div>
    <div class="pane melody"><div class="lbl" data-tkey="head.smart.melody">Melody shortcuts</div>
      <div class="det" style="margin:0.2rem 0 0.4rem" data-tkey="content.smart.melody">A short melody played on the keyboard runs an automation. They are taught in Telegram with /seqlearn.</div>
      <div id="scList"></div></div>
</section>

<!-- ===== about ===== -->
<section class="page" id="p-about">
  <!-- one sheet, as the device's about screen: the story, the method, the credits, the logo at the end -->
  <div class="pane aboutsheet">
    <div class="ahead2"><div class="ahead"><img src="/art/logos/armonico-icon-light.png" id="aboutIcon" alt=""><div><h1 data-tkey="head.about.name">Armonico</h1><div class="det" data-tkey="content.about.tagline">Your piano talks back</div></div></div>
      <div class="aver"><div><div class="val">Armonico <span id="aboutVer"></span></div><div class="det">Open source · Vesta Core Labs</div>
        </div></div></div>
    <div class="story">
      <p data-tkey="content.about.what"><b>What it does</b><br>Armonico teaches songs: each song is cut into short parts, the screen lights the next key, and every part comes back until you know it. The characters and the sky on the Armonico Pi screen are there for fun and do not affect the lessons.</p>
        <p data-tkey="content.about.home"><b>And the house</b><br>The same keyboard controls the house over MQTT. A short run of keys starts a scene, and the morning alarm is the piano playing until you press the stop key.</p>
        <p data-tkey="content.about.p2"><b>Where it came from</b><br>It started as one automation, a wake-up song every morning, and grew into a lesson engine. The method came from numbers written on the keys, played until the hands knew them.</p>
        <p data-tkey="content.about.p1"><b>Vesta Core Labs</b><br>Armonico was built at Vesta Core Labs, a lab for networks, servers and home automation. Some of the code was written with AI tools, and all of it runs on real hardware every day.</p>
    </div>
    <div class="methodbox" id="method">
        <div class="lbl" data-tkey="head.method">How a lesson works</div>
        <div class="methodtext" data-tkey="content.method.intro"><p>A lesson opens with the last parts learned, played once on your own. That run is what decides which parts are steady.</p><p>Then come the new parts. Each is played to you, then you play it with the help on the screen, then from memory together with the part before it. The lesson ends with everything learned so far, on your own and then with the band.</p></div>
        <details class="method">
        <summary data-tkey="content.method.more">More about the method <span class="arr">›</span></summary>
        <div class="deep">
          <div class="lead" data-tkey="content.method.deep1"><h4>The method in detail</h4><p>The lessons teach the melody of a song, cut into short parts where the music breathes. A few new parts in each lesson, at the pace you choose, and another lesson can start right after. Each part comes back until it holds. A mode for the full piano part, with the left hand's accompaniment, is planned.</p></div>
          <div class="step" data-tkey="content.method.deep2"><h4>The run that opens a lesson</h4><p>The last 3 parts learned, in order and on your own, and from further back when an older part is not steady yet or is starting to fade. It opens the lesson on purpose, when the parts were last played a day or a week ago and nothing has warmed them up, so it is the run that decides which parts are steady.</p></div>
          <div class="step" data-tkey="content.method.deep3"><h4>New parts</h4><p>A new part is played to you first, then you play it with the numbers and the colors, then from memory together with the part before it, so the song grows as one line. How much help a new part starts with follows Help in the settings. A wrong key gets one more try before the answer shows, because finding it yourself is what makes it stick.</p></div>
          <div class="step" data-tkey="content.method.deep4"><h4>The run at the end</h4><p>Everything learned so far with today's part in it, on your own and then with the band, scored on the right notes, the rhythm and the hesitations. It comes minutes after practicing those same notes, so it says how the lesson went rather than what will still be there tomorrow, and it does not move a part's count.</p></div>
          <div class="step" data-tkey="content.method.deep5"><h4>When a part counts as steady</h4><p>A melody is remembered forward, from its beginning, not from the middle, so there is no separate test of a part on its own. The runs are the test: a part played clean in the run at the start counts clean, a part that slipped there starts counting from 0. A part counts as steady after 3 clean opening runs in a row. Whatever slipped in either run is practiced again right after it, with the numbers back on, up to two parts per run. The beginning of a song is played in every run and settles first, and the newest parts get the most work. That's the order people learn songs in anyway.</p></div>
          <div class="note" data-tkey="content.method.deep6"><b>Why colors, when a real piano has none?</b> They are training wheels. Every C has the same color, so while a part is new you find its keys at a glance and your attention stays on the music. A teacher in a lesson does the same by pointing at the keys. The rounds from memory take the colors and numbers away together, so what stays with you is where the key is on the piano, not its color. Learners who only ever practiced with colors tend to lean on them, and these rounds are what prevent that.</div>
        </div>
      </details>
      </div>
    <div class="lbl credlbl" data-tkey="head.credits">Credits</div>
    <ul class="credits">
      <li data-tkey="content.about.cred.songs"><b>Songs</b><p>Free archives whose files may be kept. The source and license of each song are on its card.</p><span class="links"><a href="https://www.mutopiaproject.org/" target="_blank" rel="noopener">Mutopia Project</a><a href="https://commons.wikimedia.org/" target="_blank" rel="noopener">Wikimedia Commons</a></span></li>
      <li data-tkey="content.about.cred.sound"><b>Piano sound</b><p>The grand piano on this screen is the Salamander Grand Piano by Alexander Holm, a Yamaha C5 recorded note by note, under Creative Commons Attribution 3.0. The files are the subset prepared by the Tone.js project.</p><span class="links"><a href="https://archive.org/details/SalamanderGrandPianoV3" target="_blank" rel="noopener">Salamander Grand Piano</a><a href="https://creativecommons.org/licenses/by/3.0/" target="_blank" rel="noopener">CC BY 3.0</a><a href="https://github.com/Tonejs/audio" target="_blank" rel="noopener">Tone.js</a></span></li>
      <li data-tkey="content.about.cred.keys"><b>Computer keys</b><p>Playing with the computer's keys follows the layout of Virtual Piano.</p><span class="links"><a href="https://virtualpiano.net/" target="_blank" rel="noopener">virtualpiano.net</a></span></li>
      <li data-tkey="content.about.cred.method"><b>Method</b><p>Each part comes back until it holds, an idea borrowed from flashcard apps such as Anki.</p><span class="links"><a href="https://apps.ankiweb.net/" target="_blank" rel="noopener">Anki</a></span></li>
      <li data-tkey="content.about.cred.font"><b>Font</b><p>Heebo, by the Heebo Project Authors, under the SIL Open Font License 1.1. Included with the project, so the screen needs no internet.</p><span class="links"><a href="https://github.com/OdedEzer/heebo" target="_blank" rel="noopener">Heebo</a></span></li>
      <li data-tkey="content.about.cred.libs"><b>Libraries</b><p>mido for MIDI files, and Eclipse Paho for MQTT.</p><span class="links"><a href="https://github.com/mido/mido" target="_blank" rel="noopener">mido</a><a href="https://github.com/eclipse-paho/paho.mqtt.python" target="_blank" rel="noopener">Eclipse Paho</a></span></li>
    </ul>
    <div class="vclcard"><img src="/art/logos/vcl-dark.png" alt="Vesta Core Labs"><p data-tkey="content.about.vcl">Armonico is built at Vesta Core Labs.</p>
      <a class="vgh" dir="ltr" href="https://github.com/vestacorelabs" target="_blank" rel="noopener">github.com/vestacorelabs</a></div>
  </div>
</section>

<!-- ===== settings: tiles in two columns, as on the device ===== -->
<section class="page" id="p-settings">
  <div class="ptitle"><h1>Settings</h1><span class="sub">Each tile opens its own details</span><div class="r"><button class="btn gold" id="setClose">Done</button></div></div>
  <div class="tiles" id="settings">
    <details class="pane tile" id="tLook"><summary><div><div class="lbl">Look</div><div class="val" id="vLook"></div><div class="det">Theme, character, language and text size</div></div></summary>
      <div class="setrows">
        <div class="setrow"><span>Theme<small>Anime: her rooftops, by the hour. Sky: the real sky over your city. Classic: light or dark, as this device is set</small></span><div class="seg" id="setTheme"><button data-v="anime">Anime</button><button data-v="sky">Sky</button><button data-v="classic">Classic</button></div></div>
        <div class="setrow"><span>Character<small>Who is in the picture: her, Primo the grand, or nobody</small></span><div class="seg" id="setChar"><button data-v="girl">Her</button><button data-v="primo">Primo</button><button data-v="none">No character</button></div></div>
        <div class="setrow" id="cityRow"><span>City<small id="cityNote">The sky theme shows the real sky over it: its stars, the Moon and the planets</small></span><div class="cityPick"><input id="cityQ" class="setsel" type="search" autocomplete="off" spellcheck="false" aria-label="City"><ul id="cityRes" role="listbox" hidden></ul></div></div>
        <div class="setrow"><span>Language</span><div class="seg" id="setLang"><button data-v="en">English</button><button data-v="he">עברית</button></div></div>
        <div class="setrow"><span>Panels<small>How much of the picture shows through them, in the anime and sky themes</small></span><div class="seg" id="setGlass"><button data-v="clear">See-through</button><button data-v="normal">Normal</button><button data-v="solid">Solid</button></div></div>
        <div class="setrow"><span>Text size</span><div class="seg" id="setSize"><button data-v="-">A−</button><b id="setSizeTxt">100%</b><button data-v="+">A+</button></div></div>
      </div></details>
    <details class="pane tile" id="tSound"><summary><div><div class="lbl">Sound</div><div class="val" id="vSound"></div><div class="det">The sound on this device's speakers</div></div></summary>
      <div class="setrows">
        <div class="setrow"><span>Sound on this device<small>The notes also play on this device's speakers</small></span><button class="live" id="setSound"><i></i><span class="onoff"></span></button></div>
        <div class="setrow"><span>Sound<small>The instrument you hear on this device</small></span><select id="setVoice" class="setsel">
          <option value="grand">Grand piano</option><option value="epiano">Electric piano</option><option value="organ">Organ</option>
          <option value="musicbox">Music box</option><option value="synth">Soft synth</option></select></div>
        <div class="setrow"><span>Live<small>Keys on the screen play the keyboard, and the keyboard lights them</small></span><button class="live" id="setLive"><i></i><span class="onoff"></span></button></div>
        <div class="setrow"><span>Play with the computer's keys<small>Z to M and Q to P, the space bar is the pedal, ← and → move an octave</small></span><button class="live" id="setPcKeys"><i></i><span class="onoff"></span></button></div>
      </div></details>
    <details class="pane tile" id="tLesson"><summary><div><div class="lbl">The lesson</div><div class="val" id="vLesson"></div><div class="det">How much help a new part gets</div></div></summary>
      <div class="setrows">
        <div class="setrow"><span>Help<small>How a new part starts, and which songs suit you. Auto follows your skills</small></span><select id="setLevel" class="setsel"><option value="auto">Auto</option><option value="beginner">A lot of help</option><option value="intermediate">Some help</option><option value="advanced">No help</option></select></div>
        <div class="setrow"><span id="helpWhat" class="det" style="font-weight:500"></span></div>
      </div></details>
    <details class="pane tile" id="tKbd"><summary><div><div class="lbl">The keyboard</div><div class="val" id="vKbd"></div><div class="det">Which keyboard, and its range</div></div></summary>
      <div class="setrows">
        <div class="setrow"><span>Keyboard</span><b id="setKbd"></b></div>
        <div class="setrow" id="kbPickRow"><span>Pick a keyboard<small>The MIDI keyboards connected now</small></span><span class="kbm"><select id="kbSel" class="setsel"></select><button class="btn ghost" id="kbFind">Look again</button></span></div>
        <div class="setrow" id="kbMeasureRow"><span>Its range<small>Press its lowest key, then its highest</small></span><span class="kbm"><span class="big" id="kbRange">Not measured yet</span><button class="btn ghost" id="kbMeasure">Measure</button><button class="btn gold" id="kbSave" disabled>Save</button></span></div>
        <div class="setrow" id="kbNote"><span class="det" id="kbMsg" style="font-weight:500"></span></div>
        <div class="setrow" id="setStopRow" style="display:none"><span>Stop button<small>On the Armonico Pi: while the alarm rings or a song plays, it stops them and does nothing else</small></span><select id="setStop" class="setsel">
          <option value="ok">✓ button</option><option value="up">▲ button</option><option value="down">▼ button</option><option value="menu">☰ button</option>
          <option value="key:0">C key</option><option value="key:1">C# key</option><option value="key:2">D key</option><option value="key:3">D# key</option>
          <option value="key:4">E key</option><option value="key:5">F key</option><option value="key:6">F# key</option><option value="key:7">G key</option>
          <option value="key:8">G# key</option><option value="key:9">A key</option><option value="key:10">A# key</option><option value="key:11">B key</option><option value="key:12">High C key</option></select></div>
      </div></details>
    <details class="pane tile" id="tAlarm" style="display:none"><summary><div><div class="lbl">Alarm clock</div><div class="val" id="vAlarm"></div><div class="det">On this Armonico Pi</div></div></summary>
      <div class="setrows">
        <div class="setrow"><span>Alarm<small>The piano plays the song until the stop button is pressed</small></span><select id="alOn" class="setsel"><option value="on">On</option><option value="off">Off</option></select></div>
        <div class="setrow"><span>Time</span><input id="alTime" class="setsel" type="time" aria-label="Time"></div>
        <div class="setrow"><span>Days</span><select id="alDays" class="setsel"><option value="sun-thu">Sun to Thu</option><option value="all">Every day</option><option value="mon-fri">Mon to Fri</option><option value="fri-sat">Fri and Sat</option><option value="sat-sun">Sat and Sun</option></select></div>
        <div class="setrow"><span>Song</span><select id="alSong" class="setsel"></select></div>
      </div></details>
    <details class="pane tile" id="tProf"><summary><div><div class="lbl">Players</div><div class="val" id="vProf"></div><div class="det">Profiles, each with its own progress</div></div></summary>
      <div class="setrows">
        <div class="setrow"><span>Profile<small>Progress, pace, language, colors and labels</small></span><button class="btn ghost" id="setProf"></button></div>
      </div></details>
    <details class="pane tile" id="tConn"><summary><div><div class="lbl">Connections</div><div class="val" id="vConn"></div><div class="det">The screen code and the status screen</div></div></summary>
      <div class="setrows">
        <div class="setrow"><span>Ask for a code<small>Each device is asked once, and stays in for 14 days. Off: anyone on the network can use the piano</small></span><button class="live" id="setCode"><i></i><span class="onoff"></span></button></div>
        <div class="setrow"><span>The code<small>Show it, or draw a new one. A new code keeps the screens already in</small></span><span class="kbm"><b id="setCodeVal">······</b><button class="btn ghost" id="setCodeShow">Show</button><button class="btn ghost" id="setCodeNew">New code</button></span></div>
        <div class="setrow"><span>Sign every screen out<small>Ends the pass on every other device, for a lost phone or a code that was seen</small></span><button class="btn ghost" id="setSignOut">Sign out</button></div>
        <div class="setrow"><span>Status screen<small>The touch status screen, already signed in to the broker</small></span><a class="btn ghost" id="setStatus" href="/status" target="_blank" rel="noopener">Show status</a></div>
<!--addon:connections-->
      </div></details>
    <details class="pane tile" id="tBackup"><summary><div><div class="lbl">Backup and restore</div><div class="val">One file</div><div class="det">Progress, recordings, settings and the songs you added</div></div></summary>
      <div class="setrows">
        <div class="setrow"><span>Download a backup</span><a class="btn ghost" href="/api/backup" data-save="piano-backup.zip" download><svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4v12M7 11l5 5 5-5M5 20h14"/></svg> Download</a></div>
        <div class="setrow"><span>Restore from a backup</span><button class="btn ghost" id="setRestore"><svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 16V4M7 9l5-5 5 5M5 20h14"/></svg> Restore</button></div>
      </div></details>
    <details class="pane tile" id="tSys"><summary><div><div class="lbl">System</div><div class="val" id="vSys">Armonico</div><div class="det">Version and updates</div></div></summary>
      <div class="setrows">
        <div class="setrow"><span>Version<small id="setUpdState"></small></span><button class="btn ghost" id="setUpd">Check for updates</button></div>
        <div class="setrow"><span>Edit the page<small>Turns on edit mode: pick a part at the top, then tap a block to rewrite it as HTML, in the language shown</small></span><button class="live" id="setEditMode"><i></i><span class="onoff"></span></button></div>
      </div></details>
  </div>
</section>
</main>

<footer>
  <!-- a thin bar in the theme's own
       panel colors, a hairline above it, 3 links, and the Vesta Core Labs logo at the end, light or dark by the theme -->
  <div class="fpane">
    <ul>
      <li data-tkey="foot.link.docs"><a href="https://github.com/__REPO__/tree/main/docs" target="_blank" rel="noopener">Documentation</a></li>
      <li data-tkey="foot.link.issues"><a href="https://github.com/__REPO__/issues" target="_blank" rel="noopener">Report a problem</a></li>
      <li data-tkey="foot.link.code"><a href="https://github.com/__REPO__" target="_blank" rel="noopener">Source code</a></li>
    </ul>
    <div class="fsig">
      <img class="vcl vcl-d" src="/art/logos/vcl-dark.png" alt="Vesta Core Labs">
      <img class="vcl vcl-l" src="/art/logos/vcl-light.png" alt="Vesta Core Labs">
    </div>
  </div>
</footer>
</div>

<div class="modal" id="summary"><div class="sheet" id="sheet">
  <span class="eyebrow" id="sumEyebrow">Lesson done</span>
  <h2 id="sumSong"></h2>
  <p id="sumWhy" style="margin:.2rem 0 .8rem;color:var(--gold);font-weight:600"></p>
  <div class="kpis"><div><b id="kLearned"></b><span>parts of the song learned</span></div><div><b id="kNew"></b><span>new today</span></div><div><b id="kScore"></b><span>full run</span></div>
    <div><b id="kTime"></b><span>minutes</span></div><div><b id="kMist"></b><span>mistakes</span></div><div><b id="kFixed"></b><span>parts practiced again</span></div></div>
  <ul id="sumList"></ul>
  <div class="actions"><button class="btn gold" id="sumReplay"><svg class="ic fill" viewBox="0 0 24 24" aria-hidden="true"><path d="M7 4.5v15l12-7.5z"/></svg> Watch the replay</button><a class="btn ghost" id="sumMidi" data-save="lesson.mid" style="text-decoration:none" download>Download MIDI</a><button class="btn ghost" id="sumClose">Close</button></div>
</div></div>
<div class="modal" id="codeBox"><div class="sheet">
  <h2>Enter the screen code</h2>
  <p style="color:var(--muted);line-height:1.6;margin:.5rem 0 1rem">Only a screen with the code can start lessons, play the keyboard or change its volume. Each device is asked once, and it holds for 14 days, renewed with every use.<br>
  Get it in Telegram with <b>/pianocode</b>, or on the machine with <code>armonico code</code></p>
  <p style="color:var(--muted);line-height:1.6;margin:0 0 1rem;font-size:.9rem">This device keeps one pass in the browser: an end date and a signature, nothing about who is holding it. It stays on this device, is never sent anywhere else, and "Sign every screen out" in the settings ends it.</p>
  <input id="codeIn" inputmode="numeric" maxlength="6" autocomplete="off" placeholder="000000"
    style="font:inherit;font-size:2rem;letter-spacing:.5rem;text-align:center;width:100%;padding:.6rem;border-radius:.9rem;border:2px solid var(--line);background:var(--surface2);color:var(--title)">
  <div class="actions" style="margin-top:1rem"><button class="btn gold" id="codeGo">Unlock</button><button class="btn ghost" id="codeCancel">Cancel</button></div>
</div></div>
<div class="modal" id="restoreBox" role="dialog" aria-modal="true"><div class="sheet">
  <h2>Restore from a backup</h2>
  <p class="setnote">Choose a backup file downloaded here before. It goes back into the profile it was made from, which becomes the active one, made again if it was deleted. Its progress, history and settings are replaced; recordings and songs are added, and nothing here is deleted.</p>
  <label class="setnote" for="restFile">Backup file (.zip)</label>
  <input type="file" id="restFile" accept=".zip,application/zip">
  <div id="restPick" style="display:none;margin-top:1rem">
    <p class="setnote" id="restWhat"></p>
    <div id="restSrcBox" style="display:none">
      <label class="setnote" for="restSrc">This backup holds several profiles. Take the data of</label>
      <select id="restSrc" style="width:100%;padding:.5rem;border-radius:.6rem;background:var(--surface2);color:var(--title);border:1px solid var(--line)"></select>
    </div>
    <p class="setnote" id="restInto" style="font-weight:700"></p>
    <input id="restPin" type="password" inputmode="numeric" maxlength="8" autocomplete="off" placeholder="PIN" style="display:none;width:100%;padding:.5rem;border-radius:.6rem;background:var(--surface2);color:var(--title);border:1px solid var(--line)">
    <p class="setnote" id="restSongs"></p>
  </div>
  <div class="actions" style="margin-top:1rem"><button class="btn gold" id="restGo" disabled>Restore</button><button class="btn ghost" id="restCancel">Cancel</button></div>
</div></div>
<div class="modal" id="profiles" role="dialog" aria-modal="true" aria-labelledby="profTitle"><div class="sheet">
  <h2 id="profTitle">Who is playing?</h2>
  <p class="setnote">Each profile has its own progress, recordings, pace and language. The songs are shared.</p>
  <div class="proflist" id="profList"></div>
  <div class="profpin" id="profPin" hidden>
    <label for="profPinIn"><span id="profPinWhy">PIN for</span> <b id="profPinName"></b></label>
    <div class="frow"><input id="profPinIn" type="password" inputmode="numeric" maxlength="8" autocomplete="off" placeholder="••••">
      <button class="btn gold" id="profPinGo">Continue</button><button class="btn ghost" id="profPinCancel">Cancel</button></div>
  </div>
  <details class="profform" id="profAdd"><summary>Add a profile</summary>
    <div class="frow"><input id="addName" maxlength="24" autocomplete="off" placeholder="Name" aria-label="Name">
      <input id="addPin" type="password" inputmode="numeric" maxlength="8" autocomplete="new-password" placeholder="PIN (optional)" aria-label="PIN (optional)">
      <button class="btn gold" id="addGo">Add</button></div>
  </details>
  <details class="profform" id="profEdit"><summary>Edit my profile</summary>
    <div class="frow"><input id="editName" maxlength="24" autocomplete="off" placeholder="Name" aria-label="Name">
      <input id="editNewPin" type="password" inputmode="numeric" maxlength="8" autocomplete="new-password" placeholder="New PIN (empty: keep it)" aria-label="New PIN (empty: keep it)"></div>
    <label class="chk"><input type="checkbox" id="editNoPin"> Remove the PIN</label>
    <div class="frow"><input id="editPin" type="password" inputmode="numeric" maxlength="8" autocomplete="off" placeholder="Current PIN" aria-label="Current PIN">
      <button class="btn gold" id="editGo">Save</button></div>
  </details>
  <div class="actions" style="margin-top:1rem"><button class="btn ghost" id="profClose">Close</button></div>
</div></div>
<!--addon:modals-->
<div id="edBar">
  <span class="edBarLbl">Editing</span>
  <button type="button" data-scope="content.">Content</button>
  <button type="button" data-scope="head.">Headings</button>
  <button type="button" data-scope="nav.">Menu</button>
  <button type="button" data-scope="foot.">Footer</button>
  <span class="edSpacer"></span>
  <button type="button" class="edDone" data-scope="">Done</button>
</div>
<div id="edModal"><div class="edBox">
  <div class="edTop"><b>Edit block</b><span class="edKey" id="edKey"></span><span class="edLang" id="edLang"></span></div>
  <div class="edPrevLbl">Preview</div>
  <div class="edPrev" id="edPrev"></div>
  <textarea id="edSrc" spellcheck="false" aria-label="HTML source"></textarea>
  <div class="edImgTools" id="edImgTools">
    <span class="edImgLbl">Align</span>
    <button type="button" data-al="right">Right</button>
    <button type="button" data-al="center">Center</button>
    <button type="button" data-al="left">Left</button>
    <span class="edImgLbl">Size</span>
    <button type="button" data-w="30">Small</button>
    <button type="button" data-w="60">Medium</button>
    <button type="button" data-w="100">Full</button>
  </div>
  <div class="edBtns">
    <button class="ghost" id="edImg" type="button">Add image</button>
    <input type="file" id="edFile" accept="image/png,image/jpeg,image/gif,image/webp" hidden>
    <span class="edSpacer"></span>
    <button class="warn" id="edReset" type="button">Reset to default</button>
    <button class="ghost" id="edCancel" type="button">Cancel</button>
    <button class="save" id="edSave" type="button">Save</button>
  </div>
</div></div>
<div class="toast" id="toast"></div>

<script>
const IC = {'play': '<svg class="ic fill" viewBox="0 0 24 24" aria-hidden="true"><path d="M7 4.5v15l12-7.5z"/></svg>', 'pause': '<svg class="ic fill" viewBox="0 0 24 24" aria-hidden="true"><rect x="6" y="4.5" width="4" height="15" rx="1"/><rect x="14" y="4.5" width="4" height="15" rx="1"/></svg>', 'stop': '<svg class="ic fill" viewBox="0 0 24 24" aria-hidden="true"><rect x="5.5" y="5.5" width="13" height="13" rx="2"/></svg>', 'gear': '<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 6h9M17 6h3M4 12h3M11 12h9M4 18h11M19 18h1"/><circle cx="15" cy="6" r="2"/><circle cx="9" cy="12" r="2"/><circle cx="17" cy="18" r="2"/></svg>', 'upload': '<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 16V4M7 9l5-5 5 5M5 20h14"/></svg>', 'download': '<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4v12M7 11l5 5 5-5M5 20h14"/></svg>', 'trash': '<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/></svg>', 'again': '<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="M4.5 12a7.5 7.5 0 1 0 2.2-5.3M4.5 4v4h4"/></svg>', 'band': '<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 18V5l11-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="17" cy="16" r="3"/></svg>', 'speaker': '<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 9v6h4l5 4V5L8 9z"/><path d="M17 9a4 4 0 0 1 0 6"/></svg>', 'keys': '<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="6" width="18" height="12" rx="2"/><path d="M7 10h1M11 10h1M15 10h1M7 14h10"/></svg>', 'lock': '<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/></svg>'};

// a browser that kept the language or look of an earlier install of this address starts clean
try {
  if (localStorage.getItem('pianoInstall') !== '__INSTALL__') {
    Object.keys(localStorage).filter(k => k.indexOf('piano') === 0).forEach(k => localStorage.removeItem(k));
    localStorage.setItem('pianoInstall', '__INSTALL__');
  }
} catch (e) { /* no storage: nothing to clean */ }
// FIRST and LAST are filled in by the engine from the keyboard's measured range
const FIRST_ALL = /*FIRST*/36, LAST_ALL = /*LAST*/96;   // the engine's range: it numbers the keys by it
const DEVMODE = /*DEVICE*/false;      // the Armonico Pi: always its own keys, in the octave the device is set to
const DEVKEYS = 13;                   // the device's keys: C to the high C
let devOct = /*OCTAVE*/4;
let FIRST = FIRST_ALL, LAST = LAST_ALL;
if (DEVMODE) { FIRST = 12 * (devOct + 1); LAST = FIRST + DEVKEYS - 1; }
const $ = id => document.getElementById(id);
const pc = m => ((m % 12) + 12) % 12;
const isBlack = m => [1, 3, 6, 8, 10].includes(pc(m));
// on the device the keys stay in one octave in a lesson: a note above or below is lit on its key, and the
// C one octave above the first key is the high C's own key (as on the device's screen)
const keyAt = m => keyEl[DEVMODE && m != null ? (m === FIRST + 12 ? m : FIRST + pc(m)) : m];
// a black key takes the color of the white on its left, as its number does (10# is right of 10)
const LETTER = ['C', 'C', 'D', 'D', 'E', 'F', 'F', 'G', 'G', 'A', 'A', 'B'];
const NAME = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
const SOLFA = { C: 'Do', D: 'Re', E: 'Mi', F: 'Fa', G: 'Sol', A: 'La', B: 'Si' };
const colOf = m => 'var(--' + LETTER[pc(m)].toLowerCase() + ')';
let colorMode = (() => { try { return localStorage.getItem('pianoColors'); } catch (e) { return null; } })() || 'notes';
document.documentElement.dataset.colors = colorMode;
const darkText = m => colorMode === 'notes' && ['D', 'E'].includes(LETTER[pc(m)]);
const DEFAULT_LOOK = { theme: 'anime', voice: 'grand', scale: 1, colors: 'notes', labels: 'num' };
let lookTouched = 0;     // when this device last changed the look: the piano's older answer does not undo it
const store = (k, v) => { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (e) { return null; } };
__SONG_TITLES_JS__
const nice = s => songTitle(s);      // the songs' real titles, one table (lessons/song_titles.py)
// messages from the engine name songs by their file name (ode_to_joy): shown as titles, except
// in a line with a command such as /lesson, where the file name is what has to be typed
const titles = t => /\\//.test(t) ? t : t.replace(/(^|[^\\w])([a-z0-9]+(?:_[a-z0-9]+)+)/gi, (m, pre, name) => pre + nice(name));

// ---------- language: English or Hebrew, one choice for the whole piano ----------
// Deliberately small: the English text is the key and HE holds its Hebrew. Text written in the
// page is translated where it stands; text built here goes through t(). In Hebrew the page
// mirrors, except the keyboard, which is a real keyboard and never flips.
const HE = {
  // the Armonico Pi's stop button
  'Alarm clock': 'שעון מעורר', 'On this Armonico Pi': 'ב-Armonico Pi הזה', 'Alarm': 'השעון', 'The piano plays the song until the stop button is pressed': 'הפסנתר מנגן את השיר עד שלוחצים על כפתור העצירה',
  'Time': 'שעה', 'Days': 'ימים', 'Song': 'שיר', 'Sun to Thu': "א' עד ה'", 'Every day': 'כל יום', 'Mon to Fri': "ב' עד ו'", 'Fri and Sat': "ו' ושבת", 'Sat and Sun': "שבת וא'",
  'Off · {t}': 'כבוי · {t}', '{t} · {d}': '{t} · {d}',
  'Stop button': 'כפתור עצירה', 'On the Armonico Pi: while the alarm rings or a song plays, it stops them and does nothing else': 'ב-Armonico Pi: כשהשעון המעורר מצלצל או ששיר מתנגן, הוא עוצר אותם ולא עושה שום דבר אחר',
  '✓ button': 'כפתור ✓', '▲ button': 'כפתור ▲', '▼ button': 'כפתור ▼', '☰ button': 'כפתור ☰',
  'C key': 'קליד דו', 'C# key': 'קליד דו דיאז', 'D key': 'קליד רה', 'D# key': 'קליד רה דיאז', 'E key': 'קליד מי',
  'F key': 'קליד פה', 'F# key': 'קליד פה דיאז', 'G key': 'קליד סול', 'G# key': 'קליד סול דיאז', 'A key': 'קליד לה',
  'A# key': 'קליד לה דיאז', 'B key': 'קליד סי', 'High C key': 'קליד דו גבוה',
  // header, hero, today
  'Play': 'נגינה', 'Songs': 'שירים', 'Progress': 'התקדמות', 'About': 'אודות', 'Vesta Core Labs': 'Vesta Core Labs',
  
  'What it does': 'מה הוא עושה', 'And the house': 'וגם הבית', 'Where it came from': 'מאיפה זה התחיל',
  'Armonico teaches songs: each song is cut into short parts, the screen lights the next key, and every part comes back until you know it. The characters and the sky on the Armonico Pi screen are there for fun and do not affect the lessons.':
    'Armonico מלמד שירים: כל שיר מחולק לחלקים קצרים, המסך מאיר את הקליד הבא, וכל חלק חוזר עד שהוא יושב. הדמויות והשמיים במסך של Armonico Pi הם לכיף, והם לא משפיעים על השיעורים.',
  'The same keyboard controls the house over MQTT. A short run of keys starts a scene, and the morning alarm is the piano playing until you press the stop key.':
    'אותה מקלדת שולטת גם בבית דרך MQTT. רצף קצר של קלידים מפעיל תרחיש, והשעון המעורר הוא הפסנתר שמנגן עד שלוחצים על קליד העצירה.',
  'It started as one automation, a wake-up song every morning, and grew into a lesson engine. The method came from numbers written on the keys, played until the hands knew them.':
    'זה התחיל באוטומציה אחת, שיר השכמה כל בוקר, וגדל למנוע שיעורים. השיטה באה ממספרים שנכתבו על הקלידים וחזרו עד שהידיים זכרו.',
  'Armonico was built at Vesta Core Labs, a lab for networks, servers and home automation. Some of the code was written with AI tools, and all of it runs on real hardware every day.':
    'Armonico נבנה ב-Vesta Core Labs, מעבדה לרשתות, שרתים ואוטומציה ביתית. חלק מהקוד נכתב בעזרת כלי AI, והכל רץ על חומרה אמיתית כל יום.',
  
  'Smaller text': 'טקסט קטן יותר', 'Bigger text': 'טקסט גדול יותר', 'Checking…': 'בודק…', 'Keyboard connected': 'המקלדת מחוברת', 'The house now': 'הבית עכשיו', 'No keyboard set up': 'לא הוגדרה מקלדת', 'No city by that name': 'אין עיר בשם הזה', 'Not measured yet': 'עוד לא נמדד', 'Keyboard disconnected': 'המקלדת לא מחוברת',
  'All songs': 'כל השירים', 'Start the first lesson': 'התחלת השיעור הראשון',
  'Continue {song}': 'המשך {song}', 'Start {song}': 'התחלת {song}',
  'Where you stand': 'המצב שלך',
  'black keys': 'קלידים שחורים', 'leaps': 'קפיצות', 'long parts': 'חלקים ארוכים', 'rhythm': 'קצב', 'playing from memory': 'נגינה מהזיכרון', 'fluency': 'שטף',
  'Tricky steps practiced alone: {n}': 'מעברים מסובכים שתורגלו לבד: {n}',
  
  'Weakest skill now: {s} ({p}%)': 'המיומנות הכי חלשה כרגע: {s} ({p}%)',
  'day streak': 'ימים ברצף', 'minutes this week': 'דקות השבוע', 'new parts this week': 'חלקים חדשים השבוע', 'last full run': 'נגינה מלאה אחרונה',
  'Today': 'היום', 'Your first lesson': 'השיעור הראשון שלך', 'Loading your songs…': 'טוען את השירים…',
  'Pace': 'קצב', 'Relaxed': 'רגוע', 'Steady': 'יציב', 'Fast': 'מהיר',
  '1 new part in each lesson, and a slower demo': 'חלק חדש אחד בכל שיעור, והדגמה איטית',
  '2 new parts in each lesson, and a medium demo': '2 חלקים חדשים בכל שיעור, והדגמה בינונית',
  '3 new parts in each lesson, and a faster demo': '3 חלקים חדשים בכל שיעור, והדגמה מהירה יותר',
  
  
  'Tempo adapts to you': 'הטמפו מתאים את עצמו אליך', 'Demo speed': 'מהירות ההדגמה',
  // play
  'The keyboard on the screen follows the real one.': 'המקלדת במסך עוקבת אחרי המקלדת האמיתית.',
  'Play or pause (space)': 'ניגון או השהיה (רווח)', 'Position': 'מיקום', 'You': 'שלך', 'The lesson': 'השיעור', 'Close': 'סגירה',
  'Pedal': 'פדל', 'Stop lesson': 'עצירת השיעור', 'Key colors': 'צבעי הקלידים', 'Colors': 'צבעים', 'Simple': 'פשוט',
  'Do Re Mi': 'דו רה מי', 'None': 'בלי', "Sustain pedal for the screen's keys": 'פדל המשך לקלידים שבמסך', 'Keyboard volume': 'עוצמת המקלדת', 'Octave': 'אוקטבה', "Octave of the device's keys": 'האוקטבה של קלידי המכשיר',
  'Live': 'לייב', 'Live on': 'לייב פועל', 'Live off': 'לייב כבוי',
  'Sound on this device': 'צליל במכשיר הזה', "Play the notes on this device's speakers too": 'לנגן את התווים גם ברמקולים של המכשיר',
   'Play any key': 'אפשר לנגן על כל קליד',
  'You played ': 'ניגנת ', 'Lesson': 'שיעור',
  'Your turn, the key is lit': 'תורך, הקליד מואר', 'Your turn, from memory': 'תורך, מהזיכרון', 'Listen': 'מקשיבים', 'Right!': 'נכון!',
  'Your turn': 'תורך', 'Listen, the keyboard plays': 'מקשיבים, המקלדת מנגנת', 'Get ready': 'היכון',
  'Suggested finger: ': 'אצבע מומלצת: ', 
  // songs
  'Your songs': 'השירים שלך', 'Add a song': 'הוספת שיר', 'A MIDI file (.mid) from this computer or phone. It can also be dropped here.': 'קובץ MIDI מהמחשב או מהטלפון. אפשר גם לגרור אותו לכאן.',
  'Search free archives': 'חיפוש במאגרים חופשיים',
  'Search': 'חיפוש',
  
  '{n} part': 'חלק אחד', '{n} parts': '{n} חלקים', '{n} part not steady yet': 'חלק אחד עוד לא יציב', '{n} parts not steady yet': '{n} חלקים עוד לא יציבים',
  '{n} new part': 'חלק חדש אחד', '{n} new parts': '{n} חלקים חדשים', '{n} short part': 'חלק קצר אחד', '{n} short parts': '{n} חלקים קצרים',
  'about {n} minute': 'בערך דקה', 'about {n} minutes': 'בערך {n} דקות',
  'The whole song is learned': 'כל השיר נלמד', '{n} of {t} parts learned': 'נלמדו {n} מתוך {t} חלקים', '{n} of {t} parts': '{n} מתוך {t} חלקים',
  'Not started · ': 'עוד לא התחיל · ', 'Learned': 'נלמד', 'Practiced {ago}': 'תורגל {ago}', 'Start lesson': 'התחלת שיעור', 'Review now': 'חזרה עכשיו', 'Continue': 'המשך', 'Practice': 'תרגול',
  ' · {a} settling, {b} steady': ' · {a} מתייצבים, {b} יציבים', ' · last full run {s}%': ' · נגינה מלאה אחרונה {s}%',
  'Start this song over': 'התחלת השיר מחדש',
  'By {author}': 'מאת {author}', 'Source and license of the file': 'המקור והרישיון של הקובץ',
  
  '{song} starts over': '{song} מתחיל מחדש', 'Not during a lesson': 'לא באמצע שיעור', 'Starting {song}…': 'מתחיל את {song}…', 'The lesson did not start': 'השיעור לא התחיל',
  'not started': 'עוד לא התחיל', 'today': 'היום', 'yesterday': 'אתמול', '{n} days ago': 'לפני {n} ימים',
  'now': 'עכשיו', 'tomorrow': 'מחר',
  'practice on {n} part that is not steady yet': 'תרגול של חלק אחד שעוד לא יציב',
  'practice on {n} parts that are not steady yet': 'תרגול של {n} חלקים שעוד לא יציבים',
  
  
  'a full run on your own and then with the band': 'נגינה מלאה לבד ואז עם ליווי', 'a full run on your own': 'נגינה מלאה לבד',
  'the same run again at the end': 'אותה נגינה שוב בסוף',
  '{name} is too big for a MIDI file': '{name} גדול מדי בשביל קובץ MIDI', 
  'Added {name}: {n} parts to learn': '{name} נוסף: {n} חלקים ללמידה', 'External keyboard': 'מקלדת חיצונית', 'The file was not added': 'הקובץ לא נוסף', '{name} is saved in your songs, to listen to.': '{name} נשמר ברשימת השירים, להאזנה.',
  'Searching…': 'מחפש…', 'The search did not answer': 'החיפוש לא ענה', 'Nothing found': 'לא נמצא כלום',
  '. Is "{w}" spelled right?': '. האם "{w}" כתוב נכון?', 'Add': 'הוספה',
  '{n} results': '{n} תוצאות', 'page {p} of {n}': 'עמוד {p} מתוך {n}',
  // progress
  'Recent lessons': 'שיעורים אחרונים', 'Recordings': 'הקלטות', 'Your lessons will show up here.': 'השיעורים שלך יופיעו כאן.',
  
  'Download the MIDI file': 'הורדת קובץ ה-MIDI', 'Replay on the screen and the keyboard': 'ניגון חוזר במסך ובמקלדת', 'Delete this recording': 'מחיקת ההקלטה',
  'Delete the recording of {song} from {date}?': 'למחוק את ההקלטה של {song} מ-{date}?', 'Recording deleted': 'ההקלטה נמחקה',
  '{n} min': '{n} דק׳', 'stopped': 'נעצר', 'Yesterday': 'אתמול',
  // how a lesson works
  'How a lesson works': 'איך שיעור עובד',
  
  
  'More about the method': 'עוד על השיטה', '›': '‹',
  'The method in detail': 'השיטה בפירוט',
  
  
  
  "The run that opens a lesson": "הנגינה שפותחת שיעור",
  "New parts": "חלקים חדשים", "The run at the end": "הנגינה בסוף", 'When a part counts as steady': 'מתי חלק נחשב יציב',
  
  
  'Why colors, when a real piano has none?': 'למה צבעים, אם בפסנתר אמיתי אין?',
  
  // footer
  'Project': 'הפרויקט', 'Documentation': 'תיעוד', 'Help': 'עזרה',
  'Report a problem': 'דיווח על בעיה', 'Source code': 'קוד המקור', 'Download a backup': 'הורדת גיבוי',
  'Version': 'גרסה', 'Check for updates': 'בדיקת עדכונים',
  '· last update failed: {m}': '· העדכון האחרון נכשל: {m}', ' · Install {v}': ' · התקנת {v}',
  
  'Updating to {v}…': 'מעדכן לגרסה {v}…', ' · {v} is ready': ' · גרסה {v} מוכנה', 'Not now': 'לא עכשיו', '· this is the newest version': '· זו הגרסה העדכנית',
  'Downloading {x}': 'מוריד את {x}', 'Installing {x}': 'מתקין את {x}', 'No valid version to install': 'אין גרסה תקינה להתקנה',
  'The download of {x} failed': 'ההורדה של {x} נכשלה', 'The download was damaged': 'ההורדה פגומה',
  'The release has no installer': 'בגרסה הזאת אין מתקין', 'The installer stopped. Details: {x}': 'המתקין נעצר. פרטים: {x}',
  // end of lesson, replay, the code
  'Lesson done': 'השיעור הסתיים',
  'Restore from a backup': 'שחזור מגיבוי', 'Backup file (.zip)': 'קובץ גיבוי (.zip)', 'It will be restored into {p}, which becomes the active profile.': 'השחזור ייעשה לפרופיל {p}, והוא יהפוך לפרופיל הפעיל.', 'That profile was deleted: it will be created again.': 'הפרופיל הזה נמחק: הוא ייווצר מחדש.', 'PIN of {p}': 'קוד PIN של {p}', 'Restored into {p}': 'שוחזר לפרופיל {p}', 'The progress, history and settings of {p} are replaced, and {p} becomes the active profile. Continue?': 'ההתקדמות, ההיסטוריה וההגדרות של {p} יוחלפו, ו-{p} יהפוך לפרופיל הפעיל. להמשיך?', 'This backup was made by a newer version, or is not an Armonico backup': 'הגיבוי נוצר בגרסה חדשה יותר, או שאינו גיבוי של Armonico', 'This is not a backup this version can restore': 'זה לא גיבוי שהגרסה הזאת יכולה לשחזר', 'The backup holds a damaged file': 'בגיבוי יש קובץ פגום', 'There is room for 12 profiles': 'יש מקום ל-12 פרופילים', 'A backup of {p}{d}': 'גיבוי של {p}{d}', 'This backup holds several profiles. Take the data of': 'הגיבוי הזה מכיל כמה פרופילים. לקחת את הנתונים של',
  'Restore': 'שחזור', 'The restore failed': 'השחזור נכשל', 'The download failed': 'ההורדה נכשלה',
  'This is not a backup file': 'זה לא קובץ גיבוי', 'The backup is too large': 'הגיבוי גדול מדי', 'Choose the backup file again': 'צריך לבחור שוב את קובץ הגיבוי',
  'The backup holds a file with an unsafe name': 'בגיבוי יש קובץ עם שם לא בטוח', 'Unknown profile': 'פרופיל לא מוכר',
  'Armonico, about': 'Armonico, אודות', 'HTML source': 'קוד HTML',
  
  'The progress, history and settings of {p} are replaced. Continue?': 'ההתקדמות, ההיסטוריה וההגדרות של {p} יוחלפו. להמשיך?',
  '{n} song in the backup is added if it is not here yet': 'שיר אחד מהגיבוי יתווסף אם עדיין אין אותו כאן', '{n} songs in the backup are added if they are not here yet': '{n} שירים מהגיבוי יתווספו אם עדיין אין אותם כאן', 'The keyboard was disconnected or switched off in the middle of the lesson. Your progress is saved.': 'המקלדת התנתקה או כובתה באמצע השיעור. ההתקדמות נשמרה.', 'You learned the whole song': 'למדת את כל השיר', 'Lesson stopped': 'השיעור נעצר',
  'parts of the song learned': 'חלקים מהשיר נלמדו', 'new today': 'חדשים היום', 'full run': 'נגינה מלאה', 'minutes': 'דקות',
  'mistakes': 'טעויות', 'parts practiced again': 'חלקים שתורגלו שוב', 'Download MIDI': 'הורדת MIDI',
  'On your own at the start: {n} part, {c} clean': 'בהתחלה לבד: חלק אחד, {c} נקי',
  'On your own at the start: {n} parts, {c} clean': 'בהתחלה לבד: {n} חלקים, {c} נקיים',
  'On your own at the end: {n} part, {c} clean': 'בסוף לבד: חלק אחד, {c} נקי',
  'On your own at the end: {n} parts, {c} clean': 'בסוף לבד: {n} חלקים, {c} נקיים',
  'Full run: notes {a}%': 'נגינה מלאה: צלילים {a}%', 'Full run with the band: notes {a}%': 'נגינה מלאה עם ליווי: צלילים {a}%',
  ' · rhythm {r}%': ' · קצב {r}%', ' · {n} hesitation': ' · היסוס אחד', ' · {n} hesitations': ' · {n} היסוסים',
  ' · {n} wrong key': ' · קליד שגוי אחד', ' · {n} wrong keys': ' · {n} קלידים שגויים',
  'Parts: {a} settling, {b} steady': 'חלקים: {a} מתייצבים, {b} יציבים', '{p}: {n} mistake': '{p}: טעות אחת', '{p}: {n} mistakes': '{p}: {n} טעויות', 'No mistakes.': 'בלי טעויות.',
  'The recording could not be opened': 'אי אפשר לפתוח את ההקלטה', 'Pedal up': 'הפדל משוחרר',
  'Too many wrong codes. Wait a minute and try again': 'יותר מדי קודים שגויים. כדאי לחכות דקה ולנסות שוב',
  'The keyboard is busy: a lesson, a song or the alarm is playing': 'המקלדת תפוסה: שיעור, שיר או השעון המעורר מנגנים עכשיו',
  'The key was not sounded: the MIDI output of the keyboard is not available': 'הקליד לא הושמע: פלט ה-MIDI של המקלדת לא זמין',
  'This screen is unlocked': 'המסך פתוח', 'Too many wrong codes. Wait a minute': 'יותר מדי קודים שגויים. כדאי לחכות דקה', 'Wrong code': 'קוד שגוי',
  'This screen': 'המסך הזה', 'Enter the screen code': 'הזנת קוד המסך',
  'A new code was drawn': 'הוגרל קוד חדש',
  'Draw a new code? The old one stops working': 'להגריל קוד חדש? הקוד הישן מפסיק לעבוד',
  'Every other screen was signed out': 'כל שאר המסכים נותקו',
  'Sign every screen out? Every other device will be asked for the code again': 'לנתק את כל המסכים? כל מכשיר אחר יידרש לקוד מחדש',
  'Turn the code off? Every device on the network will be able to use the piano': 'לכבות את הקוד? כל מכשיר ברשת יוכל להשתמש בפסנתר',
  'Ask for a code': 'לבקש קוד',
  
  'The code': 'הקוד',
  
  'Show': 'הצגה', 'New code': 'קוד חדש',
  'Sign every screen out': 'לנתק את כל המסכים',
  
  'Sign out': 'ניתוק',
  
  
  'Get it in Telegram with': 'אפשר לקבל אותו בטלגרם עם', ', or on the machine with': ', או במחשב עצמו עם', 'Unlock': 'פתיחה', 'Cancel': 'ביטול',
  // profiles
  'Who is playing': 'מי מנגן', 'Who is playing?': 'מי מנגן?', 'Main': 'ראשי',
  'Each profile has its own progress, recordings, pace and language. The songs are shared.': 'לכל פרופיל התקדמות, הקלטות, קצב ושפה משלו. השירים משותפים לכולם.',
  'Playing now': 'מנגן עכשיו', 'Delete this profile': 'מחיקת הפרופיל', 'PIN for': 'קוד ה-PIN של', 'To delete, the PIN of': 'למחיקה, קוד ה-PIN של',
  'Add a profile': 'הוספת פרופיל', 'Name': 'שם', 'PIN (optional)': 'קוד PIN (לא חובה)',
  'Edit my profile': 'עריכת הפרופיל שלי', 'New PIN (empty: keep it)': 'קוד PIN חדש (ריק: בלי שינוי)', 'Remove the PIN': 'הסרת קוד ה-PIN',
  'Current PIN': 'קוד ה-PIN הנוכחי', 'Save': 'שמירה',
  'Delete {name}? Its progress and recordings are deleted too.': 'למחוק את {name}? גם ההתקדמות וההקלטות שלו יימחקו.',
  'Wrong PIN': 'קוד PIN שגוי', 'That name is already taken': 'השם הזה כבר תפוס',
  'Not while a lesson or a replay is playing': 'לא בזמן שיעור או הקלטה שמתנגנת', 'A name is needed, and a PIN is 4 to 8 digits': 'צריך שם, וקוד PIN הוא 4 עד 8 ספרות',
  'That did not work': 'הפעולה לא הצליחה', 'Hi, {name}': 'היי, {name}', 'Profile added': 'הפרופיל נוסף', 'Saved': 'נשמר',
  // credits on the about page
  'Piano sound': 'צליל הפסנתר',
  'The grand piano on this screen is the Salamander Grand Piano by Alexander Holm, a Yamaha C5 recorded note by note, under Creative Commons Attribution 3.0. The files are the subset prepared by the Tone.js project.':
    'פסנתר הכנף במסך הזה הוא Salamander Grand Piano של אלכסנדר הולם, פסנתר Yamaha C5 שהוקלט תו אחרי תו, ברישיון Creative Commons Attribution 3.0. הקבצים הם המבחר שהכין פרויקט Tone.js.',
  'Credits': 'קרדיטים', 'Computer keys': 'מקשי המחשב', 'Method': 'השיטה', 'Font': 'גופן', 'Libraries': 'ספריות',
  'Free archives whose files may be kept. The source and license of each song are on its card.': 'מאגרים חופשיים שמותר לשמור את הקבצים שלהם. המקור והרישיון של כל שיר מופיעים על הכרטיס שלו.',
  "Playing with the computer's keys follows the layout of Virtual Piano.": 'הנגינה במקשי המחשב בנויה לפי הפריסה של Virtual Piano.',
  'Each part comes back until it holds, an idea borrowed from flashcard apps such as Anki.': 'כל חלק חוזר עד שהוא נקלט, רעיון שנלקח מאפליקציות כרטיסיות כמו Anki.',
  'Heebo, by the Heebo Project Authors, under the SIL Open Font License 1.1. Included with the project, so the screen needs no internet.': 'הגופן Heebo של יוצרי פרויקט Heebo, ברישיון SIL Open Font License 1.1. הגופן כלול בפרויקט, כך שהמסך עובד גם בלי אינטרנט.',
  'mido for MIDI files, and Eclipse Paho for MQTT.': 'ספריית mido לקובצי MIDI, וספריית Eclipse Paho לחיבור MQTT.',
  // computer keys and settings
  'The computer key that plays each note': 'איזה מקש במחשב מנגן כל תו',
  'Settings': 'הגדרות', 'Language': 'שפה', 'Theme': 'ערכה', 'Light': 'בהירה', 'Text size': 'גודל טקסט',
  "The notes also play on this device's speakers": 'התווים מתנגנים גם ברמקולים של המכשיר',
  "Play with the computer's keys": 'נגינה במקשי המחשב', 'Z to M and Q to P, the space bar is the pedal, ← and → move an octave': 'שורת Z עד M ושורת Q עד P, רווח הוא הפדל, והחצים מזיזים אוקטבה',
  'Keys on the screen play the keyboard, and the keyboard lights them': 'הקלידים במסך מנגנים במקלדת, והמקלדת מאירה אותם במסך',
  'Numbers': 'מספרים',
  'From memory': 'מהזיכרון',
  'Level': 'רמה', 'All': 'הכל', 'Auto': 'אוטומטית', 'Beginner': 'מתחילים', 'Intermediate': 'בינוניים', 'Advanced': 'מתקדמים',
  'Auto, now {level}': 'אוטומטית, עכשיו {level}',
  'Keyboard': 'מקלדת', 'Profile': 'פרופיל', 'Progress, pace, language, colors and labels': 'התקדמות, קצב, שפה, צבעים וסימון הקלידים', '{n} keys, from {a} to {b}': '{n} קלידים, מ-{a} עד {b}', 'On': 'פועל', 'Off': 'כבוי', 'Done': 'סיום',
  
  
  'Sound': 'צליל', 'The instrument you hear on this device': 'הכלי שנשמע במכשיר הזה',
  'Grand piano': 'פסנתר כנף', 'Electric piano': 'פסנתר חשמלי', 'Organ': 'אורגן', 'Music box': 'תיבת נגינה', 'Soft synth': 'סינתיסייזר רך',
  'Status screen': 'מסך סטטוס', 'The touch status screen, already signed in to the broker': 'מסך המגע של הסטטוס, כבר מחובר לברוקר', 'Show status': 'הצגת סטטוס',
  'Edit the page': 'עריכת העמוד', 
  'Your progress': 'ההתקדמות שלך', 'Every lesson you played, and its recording.': 'כל שיעור שניגנת, וההקלטה שלו.',
  'System': 'מערכת', 'Uploaded': 'הועלה', 'Delete this song': 'מחיקת השיר',
  'Delete {song}? The file and its progress are removed.': 'למחוק את {song}? הקובץ וההתקדמות שלו יימחקו.',
  '{song} deleted': '{song} נמחק',
  // edit mode (a private tool, shown in both languages all the same)
  'Edit': 'עריכה', 'Content': 'תוכן', 'Headings': 'כותרות', 'Menu': 'תפריט', 'Footer': 'פוטר',
  'Edit block': 'עריכת בלוק', 'Preview': 'תצוגה מקדימה', 'Replace image': 'החלפת תמונה', 'Add image': 'הוספת תמונה',
  'Reset to default': 'איפוס לברירת מחדל', 'Uploading…': 'מעלה…', 'The upload failed': 'ההעלאה נכשלה', 'Editing': 'עריכה',
  'Page {n}': 'עמוד {n}',
  'Align': 'יישור', 'Size': 'גודל', 'Right': 'ימין', 'Center': 'מרכז', 'Left': 'שמאל',
  'Small': 'קטן', 'Medium': 'בינוני', 'Full': 'מלא',
/*addon:he*/
  // the new screen's words
  'Home': 'בית', 'Smart home': 'הבית החכם', 'Anime': 'אנימה', 'Classic': 'קלאסי', 'Classic · Light': 'קלאסי · בהיר', 'Classic · Auto': 'קלאסי · אוטומטי',
  'Look': 'מראה', 'Players': 'נגנים', 'Connections': 'חיבורים', 'Backup and restore': 'גיבוי ושחזור',
  'Each tile opens its own details': 'כל אריח פותח את הפרטים שלו', 'One file': 'קובץ אחד', 'Open': 'פתיחה',
  'Theme, language and text size': 'ערכת עיצוב, שפה וגודל טקסט', 'Theme, character, language and text size': 'ערכת עיצוב, דמות, שפה וגודל טקסט',
  "The sound on this device's speakers": 'הצליל ברמקולים של המכשיר הזה',
  'How much help a new part gets': 'כמה עזרה מקבל חלק חדש',
  'Which keyboard, and its range': 'איזו מקלדת, ומה הטווח שלה',
  'Profiles, each with its own progress': 'פרופילים, לכל אחד ההתקדמות שלו',
  'The screen code and the status screen': 'קוד המסך ומסך הסטטוס',
  'Progress, recordings, settings and the songs you added': 'התקדמות, הקלטות, הגדרות והשירים שהוספת',
  'Anime: her rooftops and her room, by the hour. Classic: a night sky with its stars': 'אנימה: הגגות והחדר שלה, לפי השעה. קלאסי: שמי לילה עם הכוכבים',
  'Off on this device': 'כבוי במכשיר הזה', 'Asks for a code': 'מבקש קוד', 'Open to the network': 'פתוח לכל הרשת',
  'A lot of help': 'הרבה עזרה', 'Some help': 'קצת עזרה', 'No help': 'בלי עזרה',
  
  'A new part is played to you, then with the numbers and the colors, then from memory': 'חלק חדש מתנגן לך, אחר כך עם המספרים והצבעים, ובסוף מהזיכרון',
  'A new part starts with the key lit, then from memory': 'חלק חדש מתחיל עם הקליד המואר, ואחר כך מהזיכרון',
  
  'Pick a keyboard': 'בחירת מקלדת', 'The MIDI keyboards connected now': 'מקלדות ה-MIDI שמחוברות עכשיו', 'Look again': 'חיפוש חוזר',
  'Its range': 'הטווח שלה', 'Press its lowest key, then its highest': 'ללחוץ על הקליד הכי נמוך שלה, ואז על הכי גבוה',
  'Measure': 'מדידה', 'Press its lowest key': 'ללחוץ על הקליד הכי נמוך', 'Now its highest key': 'עכשיו על הקליד הכי גבוה',
  '{n} keys': '{n} קלידים', 'No keyboard is connected': 'אין מקלדת מחוברת', 'No key arrived': 'לא הגיע אף קליד',
  'Connect a MIDI keyboard by USB and look again': 'לחבר מקלדת MIDI ב-USB ולחפש שוב',
  
  
  'Not saved': 'לא נשמר', 'The keyboard is not connected': 'המקלדת לא מחוברת',
  'Less than an octave apart: press the lowest key, then the highest': 'פחות מאוקטבה ביניהם: ללחוץ על הקליד הכי נמוך ואז על הכי גבוה',
  'On the Armonico Pi the keyboard is set on its own screen: Settings, Playing, Keyboard and touch': 'ב-Armonico Pi המקלדת נקבעת במסך שלו: הגדרות, נגינה, מקלדת ומגע',
  '{n} profile': 'פרופיל אחד', '{n} profiles': '{n} פרופילים',
  'The keyboard, live': 'המקלדת, בזמן אמת', 'Listen to the song': 'השמעת השיר', 'Listen first': 'האזנה קודם', 'Stop': 'עצירה',
   'No lesson yet today.': 'עוד אין שיעור היום.',
  'No lesson right now': 'אין שיעור עכשיו', 'Start': 'התחלה', 'Another song': 'שיר אחר', 'How a lesson goes': 'איך שיעור מתנהל',
  'The last parts learned, on your own': 'החלקים האחרונים שנלמדו, לבד',
  'The new parts: listen and play, then from memory with the part before': 'החלקים החדשים: מקשיבים ומנגנים, ואז מהזיכרון עם החלק שלפניהם',
  'Everything at the end, with the band': 'הכל בסוף, עם הליווי',
  'Review': 'חזרה', 'New': 'חדש', 'All together': 'הכל ביחד',
  
  'With numbers': 'עם מספרים', 'Key lit': 'קליד מואר', 'Watch and listen': 'צופים ומקשיבים',
  'The key leads': 'הקליד מוביל', 'By ear': 'לפי שמיעה',
  'You play': 'תורך', 'The lesson plays': 'השיעור מנגן', 'Pedal down': 'הפדל לחוץ',
  'Record': 'הקלטה', 'Stop recording': 'עצירת ההקלטה', 'Play back': 'השמעה', 'Record what you play here': 'הקלטה של מה שמנגנים כאן',
  'Play back the recording': 'השמעת ההקלטה', '{n} note recorded': 'צליל אחד הוקלט', '{n} notes recorded': '{n} צלילים הוקלטו',
  'Turn on Sound on this device to hear it here': 'כדי לשמוע כאן צריך להפעיל צליל במכשיר הזה',
  'The bar shows how much of each song you have learned.': 'הפס מראה כמה מכל שיר כבר למדת.',
  'Or drop a file here.': 'או לגרור קובץ לכאן.',
  'For example: minuet': 'למשל: minuet', 'Tap Lesson to start': 'ללחוץ על שיעור כדי להתחיל', 'With a band': 'עם ליווי',
  'No songs yet': 'עוד אין שירים', 'No songs yet. Upload a MIDI file, or find one in the free archives.': 'עוד אין שירים. אפשר להעלות קובץ MIDI או למצוא אחד בארכיונים החופשיים.',
  'Upload a MIDI file, or find one in the free archives.': 'אפשר להעלות קובץ MIDI או למצוא אחד בארכיונים החופשיים.',
  'Day streak': 'ימים ברצף', 'days in a row with a lesson': 'ימים ברציפות עם שיעור', 'Minutes this week': 'דקות השבוע',
  'New parts this week': 'חלקים חדשים השבוע', 'Skills measured': 'מיומנויות שנמדדו', 'After the first lessons': 'אחרי השיעורים הראשונים',
  'last full run {s}%': 'נגינה מלאה אחרונה {s}%', '{n} part learned in all': 'חלק אחד נלמד בסך הכל', '{n} parts learned in all': '{n} חלקים נלמדו בסך הכל',
  'Outside a lesson, the same keys run things at home.': 'מחוץ לשיעור, אותם קלידים מפעילים דברים בבית.',
  'Melody shortcuts': 'קיצורי מנגינה',
  'A short melody played on the keyboard runs an automation. They are taught in Telegram with /seqlearn.': 'מנגינה קצרה שמנוגנת על המקלדת מפעילה אוטומציה. מלמדים אותן בטלגרם עם /seqlearn.',
  'No melody shortcuts yet.': 'עוד אין קיצורי מנגינה.', 'Pick what plays, now or after a good lesson': 'לבחור מה מתנגן, עכשיו או אחרי שיעור טוב',
  "The lesson screen's code": 'הקוד של מסך השיעור', 
  'Open source · Vesta Core Labs': 'קוד פתוח · Vesta Core Labs', 'Armonico is built at Vesta Core Labs.': 'הפרויקט נבנה ב-Vesta Core Labs.',
  'Your piano talks back': 'Your piano talks back',
  'Her': 'היא', 'Primo': 'פרימו', 'No character': 'בלי דמות', 'Character': 'דמות',
  'Who is in the picture: her, Primo the grand, or nobody': 'מי בתמונה: היא, פרימו פסנתר הכנף, או אף אחד',
  'On the balcony': 'במרפסת', 'Playing for herself': 'מנגנת לעצמה',
  'In her room': 'בחדר שלה', 'Playing with you': 'מנגנת איתך', 'Listening to the keyboard': 'מקשיב למקלדת', 'Waiting for the lesson': 'מחכה לשיעור',
  'Anime: her rooftops, by the hour. Sky: the real sky over your city. Classic: light or dark, as this device is set': 'אנימה: הגגות שלה, לפי השעה. שמיים: השמיים האמיתיים מעל העיר שלך. קלאסי: בהיר או כהה, כמו שהמכשיר הזה מוגדר',
  'On the phone the keyboard is set in the Armonico app: Settings, Keyboard': 'בטלפון קובעים את המקלדת באפליקציה Armonico: הגדרות, מקלדת',
  'In Armonico for Windows the keyboard is set in the app: Settings, Keyboard': 'ב-Armonico לווינדוס קובעים את המקלדת באפליקציה: הגדרות, מקלדת',
  'In the app, updates are checked in Settings, Tools': 'באפליקציה בודקים עדכונים בהגדרות, כלים',
  'Lights': 'אורות', '{n} on': '{n} דולקים', 'All off': 'הכל כבוי', '{n} lights': '{n} מנורות', 'Now {v}°': 'עכשיו {v}°', 'Set to {v}°': 'מכוון ל-{v}°',
  'Lately': 'לאחרונה', 'Playing': 'מנגן', 'Paused': 'מושהה', 'Idle': 'ממתין', 'Standby': 'בהמתנה', 'Cooling': 'קירור',
  'Heating': 'חימום', 'Dry': 'ייבוש', 'Fan': 'מאוורר', 'Closed': 'סגור', 'Locked': 'נעול', 'Unlocked': 'פתוח',
  'Home Assistant refused the kept token. Connect it again from the installer or the device.': 'Home Assistant דחה את מפתח הגישה השמור. צריך לחבר אותו שוב מההתקנה או מהמכשיר.',
  'Home Assistant did not answer. The house shows here again when it does.': 'Home Assistant לא ענה. הבית יופיע כאן שוב כשיענה.',
  'With Home Assistant connected and its token kept, the house shows here: the lights, the air conditioner, the temperature and the TV.': 'כש-Home Assistant מחובר ומפתח הגישה שלו שמור, הבית מופיע כאן: האורות, המזגן, הטמפרטורה והטלוויזיה.',
  'Home Assistant is connected, and has no lights, air conditioner, temperature or TV to show.': 'Home Assistant מחובר, ואין בו אורות, מזגן, טמפרטורה או טלוויזיה להציג.',
  'Play me something?': 'אפשר שיר?', 'Listening…': 'מקשיבה…', 'Nice!': 'יפה!', 'Hi!': 'היי!', 'Hey!': 'נו!', 'That tickles': 'זה מדגדג', 'My keys are this way': 'הקלידים שלי מכאן', 'Careful, I am in tune': 'בזהירות, אני מכוון', 'Still here': 'עדיין כאן', 'I am a piano, not a button': 'אני פסנתר, לא כפתור', 'Enough, play something': 'די, תנגן משהו', 'Again?': 'עוד פעם?', 'I know that one': 'את זה אני מכיר', 'Not bad at all': 'בכלל לא רע',
  'Together, from the start': 'ביחד, מההתחלה', 'Ready when you are': 'אני מוכנה, מתחילים?',
  'The keyboard': 'המקלדת', 'Upload a MIDI file': 'העלאת קובץ MIDI',
  'Watch the replay': 'צפייה בהקלטה', 'Download': 'הורדה',
  'Panels': 'חלוניות', 'How much of the picture shows through them, in the anime and sky themes': 'כמה מהתמונה רואים דרכן, בערכות אנימה ושמיים', 'See-through': 'שקופות', 'Normal': 'רגילות', 'Solid': 'אטומות', 'Sky': 'שמיים', 'City': 'עיר', 'The sky theme shows the real sky over it: its stars, the Moon and the planets': 'ערכת השמיים מציגה את השמיים האמיתיים מעליה: הכוכבים, הירח וכוכבי הלכת',
  'On the Armonico Pi the city is chosen on its own screen': 'ב-Armonico Pi העיר נבחרת במסך שלו',
  
  'This week in the sky': 'השבוע בשמיים', 'Nothing special in the sky this week': 'אין השבוע משהו מיוחד בשמיים',
  'Version and updates': 'גרסה ועדכונים', 'github.com/vestacorelabs': 'github.com/vestacorelabs',
  'Almost, once more': 'כמעט, עוד פעם', 'You learned it': 'למדת את זה', 
  "Install version {v}? Armonico closes, updates itself and opens again. Settings, songs and progress stay.": "להתקין את גרסה {v}? Armonico ייסגר, יתעדכן וייפתח שוב. ההגדרות, השירים וההתקדמות נשמרים.",
  "Slower after two slips in a row, faster when a part comes out clean": "מאט אחרי 2 טעויות ברצף, ומאיץ כשחלק יוצא נקי",
  "Starts at {speed} by the pace, then follows you": "מתחיל ב-{speed} לפי הקצב, ומשם מתאים את עצמו אליך",
  "From Mutopia Project and Wikimedia Commons, archives whose files may be kept. The same search as /getmidi in Telegram.": "מ-Mutopia Project ומ-Wikimedia Commons, מאגרים שמותר לשמור את הקבצים שלהם. אותו חיפוש כמו ‎/getmidi בטלגרם.",
  "Each device is asked once, and stays in for 14 days. Off: anyone on the network can use the piano": "כל מכשיר מתבקש פעם אחת, והקוד תקף 14 יום. בלי קוד, כל מי שברשת יכול להשתמש בפסנתר",
  "Show it, or draw a new one. A new code keeps the screens already in": "להציג אותו או להגריל חדש. קוד חדש לא מנתק מסכים שכבר מחוברים",
  "Ends the pass on every other device, for a lost phone or a code that was seen": "מבטל את האישור בכל שאר המכשירים, למשל אם טלפון אבד או שמישהו ראה את הקוד",
  "Only a screen with the code can start lessons, play the keyboard or change its volume. Each device is asked once, and it holds for 14 days, renewed with every use.": "רק מסך עם הקוד יכול להתחיל שיעור, לנגן במקלדת או לשנות את העוצמה. מזינים אותו פעם אחת בכל מכשיר, והוא תקף 14 יום שמתחדשים בכל שימוש.",
  "This device keeps one pass in the browser: an end date and a signature, nothing about who is holding it. It stays on this device, is never sent anywhere else, and \\"Sign every screen out\\" in the settings ends it.": "המכשיר שומר בדפדפן אישור אחד: תאריך תפוגה וחתימה, בלי מידע על מי שמשתמש בו. הוא לא יוצא מהמכשיר, ו\\"לנתק את כל המסכים\\" בהגדרות מבטל אותו.",
  "Choose a backup file downloaded here before. It goes back into the profile it was made from, which becomes the active one, made again if it was deleted. Its progress, history and settings are replaced; recordings and songs are added, and nothing here is deleted.": "בוחרים קובץ גיבוי שהורד מכאן. הוא חוזר לפרופיל שממנו נוצר, שהופך לפעיל ונוצר מחדש אם נמחק. ההתקדמות, ההיסטוריה וההגדרות שלו מוחלפות, הקלטות ושירים מתווספים, ושום דבר שכבר כאן לא נמחק.",
  "Turns on edit mode: pick a part at the top, then tap a block to rewrite it as HTML, in the language shown": "מפעיל מצב עריכה: בוחרים חלק למעלה, ולוחצים על בלוק כדי לכתוב אותו מחדש כ-HTML בשפה שמוצגת",
  "A lesson that was not stopped, ran a minute or more and reached the score. Then what is picked above plays": "שיעור שלא נעצר, נמשך לפחות דקה והגיע לציון. אז מתנגן מה שנבחר למעלה",
  "No recordings yet. Every lesson is recorded from its first key.": "עוד אין הקלטות. כל שיעור מוקלט מהקליד הראשון.",
  "The computer with the keyboard did not answer": "המחשב של המקלדת לא ענה",
  "Install version {v}? The keyboard is unavailable for a minute or two, and settings, songs and progress stay.": "להתקין את גרסה {v}? המקלדת לא תהיה זמינה דקה או שתיים. ההגדרות, השירים וההתקדמות נשארים.",
  "Start {song} over? Its learned parts, review schedule and lessons in the history are cleared. Recordings stay.": "להתחיל את {song} מחדש? החלקים שנלמדו, לוח החזרות והשיעורים שלו בהיסטוריה יימחקו. ההקלטות נשארות.",
  "{n} part is not steady yet, and the run at the start is what settles it": "חלק אחד עוד לא יציב, והנגינה בהתחלה תייצב אותו",
  "{n} parts are not steady yet, and the run at the start is what settles them": "{n} חלקים עוד לא יציבים, והנגינה בהתחלה תייצב אותם",
  "Mistakes rose toward the end: next time, a good place to stop is right after a success": "הטעויות עלו לקראת הסוף. בפעם הבאה כדאי לעצור מיד אחרי הצלחה",
  "Computer keys: Z to M and Q to P play, the space bar is the pedal, ← and → move an octave. Q is key": "מקשי המחשב: שורת Z עד M ושורת Q עד P מנגנות, רווח הוא הפדל, והחצים מזיזים אוקטבה. Q הוא הקליד",
  "While this screen is open, keys on the keyboard trigger no shortcuts or automations. The stop key still works.": "כל עוד המסך פתוח, הקלידים לא מפעילים קיצורים ואוטומציות. קליד העצירה עדיין עובד.",
  "Turn on Live to see and play the keys": "צריך להפעיל לייב כדי לנגן ולראות את הקלידים",
  "The song could not be played": "השיר לא התנגן",
  "A wrong key gets one more try before the answer shows: finding it yourself is what makes it stick.": "קליד לא נכון מקבל עוד ניסיון לפני שהתשובה מופיעה: מה שמוצאים לבד נשאר.",
  "A screen is asked once on each device, and holds for 14 days": "כל מכשיר מתבקש פעם אחת, והקוד תקף 14 יום",
  "A new part is played from memory from the start, with the help there to fall back on": "חלק חדש מנוגן מהזיכרון כבר מההתחלה, והעזרה מחכה אם צריך",
  "How a new part starts, and which songs suit you. Auto follows your skills": "איך מתחיל חלק חדש ואילו שירים מתאימים לך. אוטומטית לפי המיומנויות שלך",
  "Saved. The piano restarts with the new keyboard, which takes a few seconds": "נשמר. הפסנתר מופעל מחדש עם המקלדת החדשה, וזה לוקח כמה שניות",
  "Use {name}, keys {a} to {b}? The piano restarts with it, which takes a few seconds": "להשתמש ב-{name}, קלידים {a} עד {b}? הפסנתר יופעל מחדש איתה, וזה לוקח כמה שניות",
  "A lesson opens with the last parts learned, played once on your own. That run is what decides which parts are steady.": "שיעור נפתח בחלקים האחרונים שנלמדו, בנגינה אחת לבד. הנגינה הזאת קובעת אילו חלקים יציבים.",
  "Then come the new parts. Each is played to you, then you play it with the help on the screen, then from memory together with the part before it. The lesson ends with everything learned so far, on your own and then with the band.": "אחר כך באים החלקים החדשים. כל חלק מתנגן לך, אחר כך מנגנים אותו עם העזרה במסך, ואז מהזיכרון יחד עם החלק שלפניו. השיעור נגמר בכל מה שנלמד עד עכשיו, לבד ואחר כך עם הליווי.",
  "The lessons teach the melody of a song, cut into short parts where the music breathes. A few new parts in each lesson, at the pace you choose, and another lesson can start right after. Each part comes back until it holds. A mode for the full piano part, with the left hand's accompaniment, is planned.": "השיעורים מלמדים את המנגינה של השיר, מחולקת לחלקים קצרים במקומות שבהם המוזיקה נושמת. בכל שיעור כמה חלקים חדשים, בקצב שבחרת, ואפשר להתחיל שיעור נוסף מיד. כל חלק חוזר עד שהוא נשאר. מצב לפסנתר המלא, עם הליווי של יד שמאל, מתוכנן.",
  "The last 3 parts learned, in order and on your own, and from further back when an older part is not steady yet or is starting to fade. It opens the lesson on purpose, when the parts were last played a day or a week ago and nothing has warmed them up, so it is the run that decides which parts are steady.": "3 החלקים האחרונים שנלמדו, לפי הסדר ולבד, ומוקדם יותר כשחלק ישן עוד לא יציב או מתחיל להישכח. היא פותחת את השיעור בכוונה, כשהחלקים נוגנו לאחרונה לפני יום או שבוע ושום דבר לא חימם אותם, ולכן היא זו שקובעת אילו חלקים יציבים.",
  "A new part is played to you first, then you play it with the numbers and the colors, then from memory together with the part before it, so the song grows as one line. How much help a new part starts with follows Help in the settings. A wrong key gets one more try before the answer shows, because finding it yourself is what makes it stick.": "חלק חדש מתנגן לך קודם, אחר כך מנגנים אותו עם המספרים והצבעים, ואז מהזיכרון יחד עם החלק שלפניו, כך שהשיר גדל כשורה אחת. כמה עזרה מקבל חלק חדש בהתחלה נקבע לפי העזרה בהגדרות. אחרי קליד לא נכון יש עוד ניסיון לפני שהתשובה מופיעה, כי מה שמוצאים לבד נשאר.",
  "Everything learned so far with today's part in it, on your own and then with the band, scored on the right notes, the rhythm and the hesitations. It comes minutes after practicing those same notes, so it says how the lesson went rather than what will still be there tomorrow, and it does not move a part's count.": "כל מה שנלמד עד עכשיו עם החלק של היום, לבד ואחר כך עם הליווי, עם ציון על הצלילים, הקצב וההיסוסים. היא באה דקות אחרי התרגול של אותם צלילים, ולכן היא אומרת איך השיעור הלך ולא מה יישאר מחר, והיא לא משנה את הספירה של אף חלק.",
  "A melody is remembered forward, from its beginning, not from the middle, so there is no separate test of a part on its own. The runs are the test: a part played clean in the run at the start counts clean, a part that slipped there starts counting from 0. A part counts as steady after 3 clean opening runs in a row. Whatever slipped in either run is practiced again right after it, with the numbers back on, up to two parts per run. The beginning of a song is played in every run and settles first, and the newest parts get the most work. That's the order people learn songs in anyway.": "מנגינה זוכרים קדימה, מההתחלה ולא מהאמצע, ולכן אין מבחן נפרד לכל חלק. הנגינות הן המבחן: חלק שיצא נקי בנגינה שבהתחלה נספר נקי, וחלק שנפלת בו מתחיל לספור מאפס. אחרי 3 נגינות פתיחה נקיות ברצף החלק נחשב יציב. מה שנפל בנגינה מתורגל מיד אחריה עם המספרים, עד 2 חלקים בכל פעם. ההתחלה של השיר מנוגנת בכל נגינה ומתייצבת ראשונה, והחלקים החדשים מקבלים הכי הרבה עבודה, וככה באמת לומדים שיר.",
  "They are training wheels. Every C has the same color, so while a part is new you find its keys at a glance and your attention stays on the music. A teacher in a lesson does the same by pointing at the keys. The rounds from memory take the colors and numbers away together, so what stays with you is where the key is on the piano, not its color. Learners who only ever practiced with colors tend to lean on them, and these rounds are what prevent that.": "אלה גלגלי עזר. לכל דו אותו צבע, אז כשחלק עוד חדש רואים את הקלידים שלו במבט אחד, והקשב נשאר על המוזיקה. מורה עושה אותו דבר כשהוא מצביע על הקלידים. בסבבים מהזיכרון הצבעים והמספרים יורדים יחד, כך שמה שנשאר הוא המקום של הקליד ולא הצבע שלו. מי שמתרגל רק עם צבעים נשען עליהם, והסבבים האלה מונעים את זה.",
  "Note {i} is {key}": "הצליל ה-{i} הוא {key}",
};
let LANG = store('pianoLang') === 'he' ? 'he' : 'en';   // English until this device picks a language itself
let VER_TEXT = '__VERSION__';        // filled in by the server: right on the first visit, before any request
function paintVersion() { const v = document.getElementById('ver'); if (v && VER_TEXT) v.textContent = VER_TEXT; }
const OV = __OVERRIDES__;   // wording edited on this screen, kept in the data folder, replacing the text below
const t = (s, v) => {
  const o0 = OV[LANG][s] !== undefined ? OV[LANG][s] : (LANG === 'he' && HE[s] !== undefined ? HE[s] : s);
  let o = o0;
  if (v) for (const k in v) o = o.split('{' + k + '}').join(v[k]);
  return o;
};
const tn = (n, one, many, v) => t(n === 1 ? one : many, Object.assign({ n }, v || {}));
const loc = () => LANG === 'he' ? 'he-IL' : undefined;
// "a, b and c": in Hebrew the "and" is a letter joined to the next word, with a hyphen before a digit
function joinAnd(bits) {
  if (bits.length < 2) return bits[0] || '';
  const last = bits[bits.length - 1];
  return bits.slice(0, -1).join(', ') + (LANG === 'he' ? ' ו' + (/^\\d/.test(last) ? '-' : '') : ' and ') + last;
}
// the text written in the page itself: each text node and label keeps its English, and shows it in the language
const SKIP = new Set(['SCRIPT', 'STYLE', 'svg', 'CODE']);
// Each [data-tkey] is one editable block. Its built-in HTML is kept in _def, and an edit for the
// current language (OV[LANG][key]) replaces the whole block as free HTML. A block with no edit for
// the current language falls back to its built-in wording, translated the usual way below.
function initBlocks() {
  document.querySelectorAll('[data-tkey]').forEach(el => { if (el._def === undefined) el._def = el.innerHTML; });
}
function applyOverrideBlocks() {
  initBlocks();
  document.querySelectorAll('[data-tkey]').forEach(el => {
    const ov = OV[LANG] ? OV[LANG][el.dataset.tkey] : undefined;
    if (ov !== undefined) { el.innerHTML = ov; el.dataset.ovOn = '1'; }
    else if (el.dataset.ovOn) { el.innerHTML = el._def; delete el.dataset.ovOn; }   // back to the built-in text
  });
}
function translatePage() {
  applyOverrideBlocks();
  const walk = el => {
    for (const n of el.childNodes) {
      if (n.nodeType === 3) {
        if (n._en === undefined) n._en = n.nodeValue;
        const core = n._en.trim();
        if (core) {
          const val = t(core);
          if (val.indexOf('<') !== -1) {                 // an edit that carries formatting: shown as HTML
            let h = n._holder;
            if (!h) { h = document.createElement('span'); h.className = 'ovHtml'; h.dataset.key = core; n.parentNode.insertBefore(h, n); n._holder = h; n.nodeValue = ''; }
            h.innerHTML = val;
            h.style.whiteSpace = val.indexOf('\\n') !== -1 ? 'pre-wrap' : '';
          } else {
            if (n._holder) { n._holder.remove(); n._holder = null; }
            n.nodeValue = n._en.replace(core, val);
            if (n.parentNode && n.parentNode.nodeType === 1) n.parentNode.style.whiteSpace = val.indexOf('\\n') !== -1 ? 'pre-wrap' : '';
          }
        }
      } else if (n.nodeType === 1 && !SKIP.has(n.nodeName) && n.id !== 'kb' && n.id !== 'edPrev' && n.id !== 'edSrc') {
        if (n.dataset && n.dataset.ovOn) continue;       // an edited block: its HTML is authored, leave it be
        for (const a of ['title', 'placeholder', 'aria-label']) {
          if (!n.hasAttribute(a)) continue;
          if (n['_en_' + a] === undefined) n['_en_' + a] = n.getAttribute(a);
          n.setAttribute(a, t(n['_en_' + a]));
        }
        walk(n);
      }
    }
  };
  walk(document.body);
  paintVersion();       // the footer line is rewritten with the text: the version goes back into it
}
// each language with the flag of its country and its own name, so it is found in any language
const FLAG = {
  en: 'data:image/svg+xml,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 60 30" preserveAspectRatio="none"><clipPath id="s"><path d="M0,0v30h60V0z"/></clipPath><clipPath id="t"><path d="M30,15h30v15zv15H0zH0V0zV0h30z"/></clipPath><g clip-path="url(#s)"><path d="M0,0v30h60V0z" fill="#012169"/><path d="M0,0L60,30M60,0L0,30" stroke="#fff" stroke-width="6"/><path d="M0,0L60,30M60,0L0,30" clip-path="url(#t)" stroke="#C8102E" stroke-width="4"/><path d="M30,0v30M0,15h60" stroke="#fff" stroke-width="10"/><path d="M30,0v30M0,15h60" stroke="#C8102E" stroke-width="6"/></g></svg>'),
  he: 'data:image/svg+xml,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 22 16" preserveAspectRatio="none"><rect width="22" height="16" fill="#fff"/><rect y="1.5" width="22" height="2.4" fill="#0038b8"/><rect y="12.1" width="22" height="2.4" fill="#0038b8"/><path d="M11 5 13.6 9.5H8.4Z M11 11 8.4 6.5H13.6Z" fill="none" stroke="#0038b8" stroke-width=".75"/></svg>'),
};
const LANG_NAME = { en: 'English', he: 'עברית' };
const flagImg = l => { const i = document.createElement('img'); i.className = 'flag'; i.src = FLAG[l]; i.alt = ''; return i; };
async function setLang(l) {
  if (l === LANG) return;
  LANG = l; store('pianoLang', LANG); applyLang();
  prevMsg = ''; paint(state);
  if (page === 'smart') homeLoad();             // the house's tiles are written in the language: again
  whoPaint(true);
  await post('/settings', { lang: LANG }).catch(() => {});    // saved first: the lesson messages and Telegram follow
  loadOverview(); showUpdate(false);
}
document.querySelectorAll('.langPick').forEach(box => {
  const cur = document.createElement('button'); cur.className = 'langCur'; cur.setAttribute('aria-haspopup', 'listbox');
  const list = document.createElement('ul'); list.className = 'langList'; list.setAttribute('role', 'listbox');
  for (const l of ['en', 'he']) {
    const li = document.createElement('li'); li.dataset.l = l; li.lang = l; li.tabIndex = 0; li.setAttribute('role', 'option');
    li.append(flagImg(l), LANG_NAME[l]);
    li.onclick = () => { box.classList.remove('open'); setLang(l); };
    li.onkeydown = e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); li.click(); } };
    list.appendChild(li);
  }
  cur.onclick = e => { e.stopPropagation(); document.querySelectorAll('.langPick.open').forEach(o => o !== box && o.classList.remove('open')); box.classList.toggle('open'); };
  box.append(cur, list);
});
document.addEventListener('click', e => { if (!e.target.closest('.langPick')) document.querySelectorAll('.langPick.open').forEach(o => o.classList.remove('open')); });
document.addEventListener('keydown', e => { if (e.key === 'Escape') document.querySelectorAll('.langPick.open').forEach(o => o.classList.remove('open')); });
function applyLang() {
  document.documentElement.lang = LANG;
  document.documentElement.dir = LANG === 'he' ? 'rtl' : 'ltr';
  document.querySelectorAll('.langPick').forEach(box => {
    const cur = box.querySelector('.langCur');
    cur.replaceChildren(flagImg(LANG), Object.assign(document.createElement('span'), { textContent: '▾' }));
    cur.title = 'Language · שפה';
    box.querySelectorAll('li').forEach(li => { li.classList.toggle('on', li.dataset.l === LANG); li.setAttribute('aria-selected', li.dataset.l === LANG); });
  });
  translatePage();
}
applyLang();


// ---------- which device: phone, tablet or desktop; ?device=phone forces one ----------
function detectDevice() {
  const forced = new URLSearchParams(location.search).get('device');
  if (['phone', 'tablet', 'desktop'].includes(forced)) return forced;
  const ua = navigator.userAgent || '';
  const touch = navigator.maxTouchPoints > 1;
  if (/iPad/.test(ua) || (/Macintosh/.test(ua) && touch)) return 'tablet';   // iPadOS says it is a Mac
  if (/iPhone|iPod/.test(ua)) return 'phone';
  if (/Android/.test(ua)) return /Mobile/.test(ua) ? 'phone' : 'tablet';
  if (navigator.userAgentData && navigator.userAgentData.mobile) return 'phone';
  if (/Tablet|Silk|Kindle|PlayBook/.test(ua)) return 'tablet';
  const touchOnly = matchMedia('(pointer: coarse)').matches && !matchMedia('(any-pointer: fine)').matches;
  if (touchOnly) return Math.min(screen.width, screen.height) < 600 ? 'phone' : 'tablet';
  return 'desktop';
}
const DEVICE = detectDevice();
document.documentElement.dataset.device = DEVICE;

// ---------- size: everything is in rem, and the root size follows the window ----------
// The same idea as the MFA screen: a scale from the real size of the window, width weighted
// more than height, so a 55" TV, a laptop at 75% zoom and a phone all get readable text.
// A- and A+ add a personal factor on top, remembered on this device.
let userScale = parseFloat(store('pianoScale')) || 1, SCALE = 1;
function applyScale() {
  const auto = 0.7 * (innerWidth / 1440) + 0.3 * (innerHeight / 900);
  SCALE = Math.min(2.6, Math.max(DEVICE === 'phone' ? 0.95 : 1, auto)) * userScale;
  document.documentElement.style.fontSize = (16 * SCALE).toFixed(2) + 'px';
}
applyScale();
function setScale(v, save) {
  userScale = v; store('pianoScale', userScale); applyScale(); layout();
  if (save) { lookTouched = Date.now(); post('/settings', { scale: v }).catch(() => {}); }
}
$('smaller').onclick = () => setScale(Math.max(0.6, +(userScale - 0.1).toFixed(1)), true);
$('bigger').onclick = () => setScale(Math.min(2, +(userScale + 0.1).toFixed(1)), true);

// ---------- dark or light: the system's choice first, then the button's ----------
const THEMES = ['anime', 'sky', 'classic', 'classicLight', 'auto'], THEME_WAS = { light: 'anime', dark: 'classic' };
const THEME_NAME = { anime: 'Anime', classic: 'Classic', classicLight: 'Classic', auto: 'Classic', sky: 'Sky' };
// three looks here: anime, sky and classic. A profile may hold the device's light or auto classic: here they are
// all classic, light or dark as this device is set (the system's dark mode), and they are kept as they are for the device
const SHOWN = ['anime', 'sky', 'classic'], themeGroup = v => (v === 'classicLight' || v === 'auto') ? 'classic' : v;
const DARK_MQ = matchMedia('(prefers-color-scheme: dark)');
let theme = (v => THEMES.includes(v) ? v : THEME_WAS[v] || 'anime')(store('pianoTheme'));
function applyTheme() {
  document.documentElement.dataset.theme = effectiveLook();
  $('theme').textContent = t(THEME_NAME[theme]);
  if (sceneReady) onTheme();
}
applyTheme();
function setTheme(v, save) {
  theme = THEME_WAS[v] || (THEMES.includes(v) ? v : 'anime'); store('pianoTheme', theme); applyTheme();
  if (save) { lookTouched = Date.now(); post('/settings', { theme }).catch(() => {}); }
}
$('theme').onclick = () => setTheme(SHOWN[(SHOWN.indexOf(themeGroup(theme)) + 1) % SHOWN.length], true);
DARK_MQ.addEventListener && DARK_MQ.addEventListener('change', () => { applyTheme(); if (sceneReady) scenePaint(); });

// ---------- how see-through the panels are, kept on this device; the status screen reads it too ----------
const GLASS = ['clear', 'normal', 'solid'];
let glass = (v => GLASS.includes(v) ? v : 'normal')(store('pianoGlass'));
const applyGlass = () => { document.documentElement.dataset.glass = glass; };
applyGlass();

// ---------- the character: her, Primo, or none, kept on this device ----------
const CHARS = ['girl', 'primo', 'none'], CHAR_NAME = { girl: 'Her', primo: 'Primo', none: 'No character' };
let charKind = (v => CHARS.includes(v) ? v : 'girl')(store('pianoChar'));
function applyChar() {
  document.documentElement.dataset.char = charKind;
  // a face and the name; on a phone only the face, so the header keeps to one row
  $('charBtn').innerHTML = '<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="8.5" r="3.6"/><path d="M5 20c.8-3.8 3.6-5.8 7-5.8s6.2 2 7 5.8"/></svg>';
  $('charBtn').append(Object.assign(document.createElement('span'), { className: 'nm', textContent: t(CHAR_NAME[charKind]) }));
  $('charBtn').title = t('Character') + ': ' + t(CHAR_NAME[charKind]);
  if (typeof girlsWake === 'function' && sceneReady) { whoPaint(true); girlsWake(); }
}
function setChar(v) { charKind = CHARS.includes(v) ? v : 'girl'; store('pianoChar', charKind); applyChar(); }
$('charBtn').onclick = () => { setChar(CHARS[(CHARS.indexOf(charKind) + 1) % CHARS.length]); if ($('setChar')) paintSettings(); };
applyChar();

// ---------- the keyboard ----------
const kb = $('kb'), kbwrap = $('kbwrap'), keyEl = {};
// the USB keyboard connected to the Armonico Pi, in its measured range (state.ext); none on any other machine
const extEl = {}; let ext = null, extWhites = 0, extBox = null, kbx = null;
const keysAt = m => [keyAt(m), extEl[m]].filter(Boolean);     // the same note on both keyboards
function buildExt(e) {
  if (JSON.stringify(e || null) === JSON.stringify(ext)) return;
  ext = e || null; extWhites = 0;
  for (const k of Object.keys(extEl)) delete extEl[k];
  if (extBox) { extBox.parentNode && extBox.parentNode.classList.remove('two'); extBox.remove(); extBox = kbx = null; }
  if (ext) {
    extBox = document.createElement('div'); extBox.className = 'kbext';
    extBox.innerHTML = '<p class="kblbl"></p><div class="kbframe"><div class="kbwrap"><div class="kb"></div></div></div>';
    kbx = extBox.querySelector('.kb');
    const all = []; for (let m = ext.low; m <= ext.high; m++) all.push(m);
    extWhites = all.filter(m => !isBlack(m)).length;
    const wide = 100 / extWhites; let k = 0;
    all.forEach(m => {
      const d = document.createElement('div'); d.dataset.m = m; d.style.setProperty('--col', colOf(m));
      if (isBlack(m)) { d.className = 'b'; d.style.left = 'calc(' + (k * wide) + '% - ' + (wide * 0.3) + '%)'; d.style.width = (wide * 0.6) + '%'; }
      else {
        d.className = 'w'; d.style.left = (k * wide) + '%'; d.style.width = wide + '%'; d.dataset.n = ++k;   // its own numbers, from its first white key to its last
        const dot = document.createElement('span'); dot.className = 'dot' + (darkText(m) ? ' dark' : ''); dot.style.setProperty('--col', colOf(m));
        d.appendChild(dot);
      }
      kbx.appendChild(d); extEl[m] = d;
    });
    bindKeys(kbx); extLabel();
  }
  placeKb();
}
function extLabel() {
  if (!extBox) return;
  const note = m => NAME[pc(m)] + (Math.floor(m / 12) - 1), p = extBox.querySelector('.kblbl'), b = document.createElement('b'), iso = x => '\u2068' + x + '\u2069';
  b.textContent = t('External keyboard');
  p.replaceChildren(b, ' · ' + iso(ext.name) + ' · ' + t('{n} keys, from {a} to {b}', { n: ext.high - ext.low + 1, a: iso(note(ext.low)), b: iso(note(ext.high)) }));
}
let whites = [], WHITES = 0;
const RATIO = 5.4, MAX_KEY = 56, SCROLL_KEY = 42;
let scrollMode = false, keyPx = 40, labelMode = store('pianoLabels') || 'num';
function buildKeys() {
  kb.textContent = '';
  for (const k of Object.keys(keyEl)) delete keyEl[k];
  whites = [];
  for (let m = FIRST; m <= LAST; m++) if (!isBlack(m)) whites.push(m);
  WHITES = whites.length;
  whites.forEach((m, k) => {
    const w = document.createElement('div');
    // on the device the keys' own numbers, 1 to 8 (the high C is 8), as on the device's screen
    w.className = 'w'; w.dataset.m = m; w.dataset.n = DEVMODE ? (k === 7 ? 8 : k % 7 + 1) : k + 1;
    w.style.left = (k * 100 / WHITES) + '%'; w.style.width = (100 / WHITES) + '%';
    w.style.setProperty('--col', colOf(m));
    const d = document.createElement('span');
    d.className = 'dot' + (darkText(m) ? ' dark' : ''); d.style.setProperty('--col', colOf(m));
    w.appendChild(d); kb.appendChild(w); keyEl[m] = w;
    if (isBlack(m + 1) && m + 1 <= LAST) {
      const b = document.createElement('div');
      b.className = 'b'; b.dataset.m = m + 1; b.style.setProperty('--col', colOf(m + 1));
      b.style.left = 'calc(' + ((k + 1) * 100 / WHITES) + '% - ' + (100 / WHITES * 0.3) + '%)';
      b.style.width = (100 / WHITES * 0.6) + '%';
      kb.appendChild(b); keyEl[m + 1] = b;
    }
  });
}
buildKeys();
const PC_ROWS = {
  KeyZ: 0, KeyS: 1, KeyX: 2, KeyD: 3, KeyC: 4, KeyV: 5, KeyG: 6, KeyB: 7, KeyH: 8, KeyN: 9, KeyJ: 10, KeyM: 11,
  Comma: 12, KeyL: 13, Period: 14, Semicolon: 15, Slash: 16,
  KeyQ: 12, Digit2: 13, KeyW: 14, Digit3: 15, KeyE: 16, KeyR: 17, Digit5: 18, KeyT: 19, Digit6: 20, KeyY: 21,
  Digit7: 22, KeyU: 23, KeyI: 24, Digit9: 25, KeyO: 26, Digit0: 27, KeyP: 28, BracketLeft: 29, BracketRight: 31,
};
let pcKeys = store('pianoPcKeys') !== 'off';
let pcBaseMin = Math.ceil(FIRST / 12) * 12, pcBaseMax = Math.max(pcBaseMin, Math.floor((LAST - 23) / 12) * 12);
let pcBase = Math.min(pcBaseMax, Math.max(pcBaseMin, 48));
if (DEVMODE) pcBaseMin = pcBaseMax = pcBase = FIRST;     // Q is middle C when the keyboard has it
// which computer key plays a note now; where two keys play the same note, the upper row's is shown
const PC_SIGN = { Comma: ',', Period: '.', Semicolon: ';', Slash: '/', BracketLeft: '[', BracketRight: ']' };
function pcLetter(m) {
  for (const [code, off] of Object.entries(PC_ROWS).reverse())
    if (pcBase + off === m) return PC_SIGN[code] || code.replace(/^(Key|Digit)/, '');
  return '';
}
// the label of a key in the chosen system: the key number (10, 10#), the letter, Do Re Mi, or the computer key
function keyLabel(m) {
  if (labelMode === 'pc') return pcLetter(m);
  // scientific pitch notation, as teachers and keyboard makers write it: middle C (MIDI 60) is C4
  if (labelMode === 'abc') return NAME[pc(m)] + (Math.floor(m / 12) - 1);
  if (labelMode === 'do') return SOLFA[LETTER[pc(m)]] + (isBlack(m) ? '#' : '');
  if (labelMode === 'none') return '';
  const el = keyEl[isBlack(m) ? m - 1 : m];
  return el ? el.dataset.n + (isBlack(m) ? '#' : '') : '';
}
// a note's number on the external keyboard, and a lesson's: a song played on that keyboard is said in its numbers
const extNum = m => { const el = extEl[isBlack(m) ? m - 1 : m]; return el ? el.dataset.n + (isBlack(m) ? '#' : '') : ''; };
const seqLabel = (s, i) => labelMode !== 'num' ? (keyLabel(s.midi[i]) || '•') : (s.wide && extNum(s.midi[i])) || s.seq[i];
function relabel() {
  kb.classList.toggle('labels-none', labelMode === 'none');
  kb.querySelectorAll('.w').forEach(w => {
    const dot = w.firstChild;
    // every key keeps its label at any width; until then a narrow keyboard showed every other one and dots
    dot.classList.remove('small');
    dot.textContent = keyLabel(+w.dataset.m);
  });
  kb.querySelectorAll('.b').forEach(b => { b.textContent = labelMode === 'pc' ? pcLetter(+b.dataset.m) : ''; });
  if (kbx) {
    kbx.classList.toggle('labels-none', labelMode === 'none'); extLabel();
    // numbered in one run, as the keyboard of a regular install: 1 to 36 on 61 keys
    for (const [m, el] of Object.entries(extEl)) {
      if (isBlack(+m)) el.textContent = labelMode === 'pc' ? pcLetter(+m) : '';
      else el.firstChild.textContent = labelMode === 'num' ? el.dataset.n : keyLabel(+m);
    }
  }
  document.querySelectorAll('#labels button').forEach(b => b.classList.toggle('on', b.dataset.l === labelMode));
}
function markColors() { document.querySelectorAll('#colors button').forEach(b => b.classList.toggle('on', b.dataset.c === colorMode)); }
markColors();
// the colors and the labels belong to the profile, so they follow it to every screen
function setColors(c, save) {
  colorMode = c; store('pianoColors', c); document.documentElement.dataset.colors = c; markColors();
  document.querySelectorAll('.kb .w').forEach(w => w.firstChild.classList.toggle('dark', darkText(+w.dataset.m)));
  paint(state);
  if (save) { lookTouched = Date.now(); post('/settings', { colors: c }).catch(() => {}); }
}
function setLabels(l, save) {
  labelMode = l; store('pianoLabels', l); relabel(); paint(state);
  if (save) { lookTouched = Date.now(); post('/settings', { labels: l }).catch(() => {}); }
}
$('colors').onclick = e => { const btn = e.target.closest('button'); const c = btn && btn.dataset.c; if (c) setColors(c, true); };
$('labels').onclick = e => { const btn = e.target.closest('button'); const l = btn && btn.dataset.l; if (l) setLabels(l, true); };
let lastFollowed = null;
function layout() {
  document.documentElement.dataset.orient = innerWidth > innerHeight ? 'landscape' : 'portrait';
  kb.style.width = ''; kbwrap.parentNode.style.width = '';
  const slot = kbwrap.parentNode.parentNode;
  slot.classList.toggle('two', !!(ext && extBox.parentNode === slot));
  const two = slot.classList.contains('two');
  const pad = 12 * SCALE, inner = two ? slot.clientWidth - pad : kbwrap.clientWidth;
  if (!inner) return;
  scrollMode = DEVICE === 'phone' || inner / WHITES < 20;
  kbwrap.classList.toggle('scroll', scrollMode);
  const flat = DEVICE === 'phone' && innerWidth > innerHeight;
  keyPx = scrollMode ? (flat ? 34 : SCROLL_KEY) * Math.min(SCALE, 1.3) : Math.min(MAX_KEY * SCALE, inner / WHITES);
  if (two) {
    // beside it with one key size for both; when that is too small, the external one goes under it at its own size
    const both = (slot.clientWidth - 2 * pad - 18 * SCALE) / (WHITES + extWhites);
    const beside = !scrollMode && both >= 24, k2 = beside ? Math.min(MAX_KEY * SCALE, both) : Math.min(MAX_KEY * SCALE, inner / extWhites);
    if (beside) keyPx = k2;
    const slide = !beside && k2 < 20, kx = slide ? SCROLL_KEY * Math.min(SCALE, 1.3) : k2, w2 = kbx.parentNode;
    w2.classList.toggle('scroll', slide);
    kbx.style.width = (extWhites * kx) + 'px'; kbx.style.height = Math.round(kx * (flat ? 4 : RATIO)) + 'px'; kbx.style.setProperty('--k', kx + 'px');
    extBox.style.width = slide ? '100%' : ''; extBox.querySelector('.kblbl').style.maxWidth = slide ? '' : (extWhites * kx) + 'px';
  }
  kb.style.width = (WHITES * keyPx) + 'px';
  kb.style.height = Math.round(keyPx * (flat ? 4 : RATIO)) + 'px';
  kb.style.setProperty('--k', keyPx + 'px');
  kbwrap.parentNode.style.width = scrollMode ? '' : 'fit-content';   // the frame hugs the keys
  lastFollowed = null;
  relabel();
  tallKeys();
}
// A tall window (fullscreen, a portrait monitor) left a band of empty page under the 1440x900 layout, which
// grows with the width only: the keys take that room, up to 60% longer. Not on a phone or a sliding keyboard,
// and only as far as the page still fits without scrolling.
function tallKeys() {
  if (DEVICE === 'phone' || scrollMode || !kb.offsetParent) return;
  const root = document.documentElement, foot = document.querySelector('body > footer'), main = document.querySelector('main');
  if (!main) return;
  let bottom = 0;
  for (const e of main.querySelectorAll('.page.on > *')) if (e.offsetParent) bottom = Math.max(bottom, e.getBoundingClientRect().bottom);
  if (!bottom) return;
  const used = bottom + scrollY + parseFloat(getComputedStyle(main).paddingBottom) + (foot ? foot.offsetHeight : 0);
  const spare = innerHeight - used - 8 * SCALE;
  const h = kb.offsetHeight;
  if (spare < 24 || !h) return;
  kb.style.height = Math.round(h + Math.min(spare, h * 0.6)) + 'px';
  if (root.scrollHeight > innerHeight + 1) kb.style.height = h + 'px';
}
function follow(el) {           // keep the lit key in the middle of a scrolling keyboard
  if (!scrollMode || !el || el === lastFollowed) return;
  lastFollowed = el;
  kbwrap.scrollTo({ left: Math.max(0, el.offsetLeft + el.offsetWidth / 2 - kbwrap.clientWidth / 2), behavior: 'smooth' });
}
layout();
addEventListener('resize', () => { applyScale(); layout(); });
addEventListener('load', () => { applyScale(); layout(); });   // the first fit, once the fonts and pictures are in

// ---------- live mode: keys from the keyboard light up, keys on the screen play ----------
let live = store('pianoLive') !== 'off';
let state = { mode: 'idle', live: [], notice: [0, ''] }, lastLiveId = null, lastNotice = null, lastSummary = null;
$('live').onclick = () => { live = !live; store('pianoLive', live ? 'on' : 'off'); paint(state); };
// ---------- sound on this device: 5 voices, one of them a recorded grand piano ----------
// The grand piano is the Salamander Grand Piano (Alexander Holm, CC BY 3.0): 30 recorded notes,
// every third semitone, each one stretched to its neighbors. The other four are built here.
// A key held on the screen or on the computer sounds until it is let go; the pedal keeps it
// ringing after that, as on a real piano. A note with no release (a demo, the real keyboard's
// keys) is let go after a moment, or when the pedal comes up.
const VOICES = ['grand', 'epiano', 'organ', 'musicbox', 'synth'];
const VOICE_NAME = { grand: 'Grand piano', epiano: 'Electric piano', organ: 'Organ', musicbox: 'Music box', synth: 'Soft synth' };
let soundOn = store('pianoSound') === 'on', audio = null, master = null;
let voice = VOICES.includes(store('pianoVoice')) ? store('pianoVoice') : 'grand';
const SAMPLE_NAME = { 0: 'C', 3: 'Ds', 6: 'Fs', 9: 'A' };
const SAMPLES = []; for (let m = 21; m <= 108; m += 3) SAMPLES.push(m);   // A0, C1, D#1 … C8
const buffers = {}; let samplesLoading = null;
function wake() {
  if (!audio) {
    audio = new (window.AudioContext || window.webkitAudioContext)();
    const squeeze = audio.createDynamicsCompressor();   // many notes at once never clip
    squeeze.threshold.value = -12; squeeze.ratio.value = 4;
    master = audio.createGain(); master.connect(squeeze); squeeze.connect(audio.destination);
  }
  if (audio.state === 'suspended') audio.resume();
  if (voice === 'grand') loadSamples();
}
function loadSamples() {
  if (samplesLoading || !audio) return;
  samplesLoading = Promise.all(SAMPLES.map(async m => {
    const r = await fetch('/sounds/piano/' + SAMPLE_NAME[pc(m)] + (Math.floor(m / 12) - 1) + '.mp3');
    if (!r.ok) throw new Error(r.status);
    buffers[m] = await audio.decodeAudioData(await r.arrayBuffer());
  })).catch(() => { samplesLoading = null; });
}
const hz = m => 440 * Math.pow(2, (m - 69) / 12);
// each voice returns the gain to fade out and how long its release takes
function build(m, vel, now) {
  const out = audio.createGain(); out.connect(master);
  const v = vel * (+$('vol').value / 100), f = hz(m);
  const osc = (type, freq, g, dest) => { const o = audio.createOscillator(), og = audio.createGain();
    o.type = type; o.frequency.value = freq; og.gain.value = g; o.connect(og); og.connect(dest || out); o.start(now); return o; };
  let nodes = [], release = 0.25;
  const near = SAMPLES.reduce((a, b) => Math.abs(b - m) < Math.abs(a - m) ? b : a);
  if (voice === 'grand' && buffers[near]) {
    const s = audio.createBufferSource(); s.buffer = buffers[near];
    s.playbackRate.value = Math.pow(2, (m - near) / 12);
    out.gain.value = v * 1.1; s.connect(out); s.start(now); nodes = [s]; release = 0.3;
  } else if (voice === 'epiano') {                       // two-operator FM, the tine sound of a Rhodes
    const mod = audio.createOscillator(), idx = audio.createGain(), car = audio.createOscillator();
    mod.frequency.value = f; car.frequency.value = f;
    idx.gain.setValueAtTime(f * 2.2, now); idx.gain.exponentialRampToValueAtTime(f * 0.25, now + 1.2);
    mod.connect(idx); idx.connect(car.frequency); car.connect(out); mod.start(now); car.start(now);
    nodes = [mod, car, osc('sine', f * 14, 0.04 * v)];
    out.gain.setValueAtTime(0.0001, now); out.gain.exponentialRampToValueAtTime(v * 0.45, now + 0.005);
    out.gain.exponentialRampToValueAtTime(v * 0.18, now + 1.5); out.gain.exponentialRampToValueAtTime(0.0001, now + 6);
    release = 0.35;
  } else if (voice === 'organ') {                        // drawbars 16', 8', 4', 2 2/3', 2'
    nodes = [[0.5, 0.45], [1, 1], [2, 0.6], [3, 0.3], [4, 0.22]].map(([mul, g]) => osc('sine', f * mul, g));
    out.gain.setValueAtTime(0.0001, now); out.gain.exponentialRampToValueAtTime(v * 0.16, now + 0.012);
    release = 0.08;
  } else if (voice === 'musicbox') {                     // a plucked steel tooth, two octaves up in character
    nodes = [osc('sine', f * 2, 1), osc('sine', f * 5.4, 0.18), osc('triangle', f * 2, 0.12)];
    out.gain.setValueAtTime(0.0001, now); out.gain.exponentialRampToValueAtTime(v * 0.3, now + 0.003);
    out.gain.exponentialRampToValueAtTime(0.0001, now + 1.6);
    release = 0.6;
  } else {                                               // the first voice of this screen: soft and round
    const tip = audio.createBiquadFilter(); tip.type = 'lowpass'; tip.frequency.value = Math.min(9000, f * 6); tip.connect(out);
    nodes = [[1, 'triangle', 1], [2, 'sine', 0.35], [3, 'sine', 0.12]].map(([mul, type, g]) => osc(type, f * mul, g, tip));
    out.gain.setValueAtTime(0.0001, now); out.gain.exponentialRampToValueAtTime(v * 0.28, now + 0.006);
    out.gain.exponentialRampToValueAtTime(v * 0.1, now + 0.25); out.gain.exponentialRampToValueAtTime(0.0001, now + 1.1 + (96 - Math.min(m, 96)) / 60);
  }
  return { out, nodes, release };
}
const sounding = new Map();       // note -> { out, nodes, release, held, timer }
let pedalDown = false;
function letGo(m) {
  const n = sounding.get(m); if (!n) return;
  sounding.delete(m); clearTimeout(n.timer);
  const now = audio.currentTime;
  n.out.gain.cancelScheduledValues(now);
  n.out.gain.setValueAtTime(Math.max(0.0001, n.out.gain.value), now);
  n.out.gain.exponentialRampToValueAtTime(0.0001, now + n.release);
  n.nodes.forEach(o => { try { o.stop(now + n.release + 0.05); } catch (e) { /* already stopped */ } });
}
// held: a release will come (screen, computer keys, a replay); otherwise it is let go after a moment
function noteOn(m, vel, held) {
  if (!soundOn || !audio) return;
  if (sounding.has(m)) letGo(m);                  // struck again: the old one stops, as the damper would
  const n = build(m, vel || 0.8, audio.currentTime);
  n.held = !!held;
  n.timer = setTimeout(() => noteOff(m), held ? 8000 : 700);   // held ones have a safety limit too
  sounding.set(m, n);
}
function noteOff(m) {
  const n = sounding.get(m); if (!n) return;
  if (pedalDown) { n.sustained = true; clearTimeout(n.timer); return; }
  letGo(m);
}
function setPedal(down) {
  if (down === pedalDown) return;
  pedalDown = down;
  if (!down) [...sounding.entries()].forEach(([m, n]) => { if (n.sustained || !n.held) letGo(m); });
}
// the screen's pedal, the keyboard's own pedal, or a replay's: any of them holds the notes
function paintPedal() { setPedal(!!(pedal || state.pedal || (replay && replay.pedal >= 64))); }
function tone(m, velocity, held) { noteOn(m, velocity, held); }
function paintSound() {
  $('soundBtn').classList.toggle('on', soundOn);
  $('soundBtn').title = t("Play the notes on this device's speakers too") + ' · ' + t(VOICE_NAME[voice]);
}
function setVoice(v, quiet) {
  voice = v; store('pianoVoice', v);
  if (quiet) { paintSound(); return; }
  lookTouched = Date.now(); post('/settings', { voice: v }).catch(() => {});
  [...sounding.keys()].forEach(letGo);
  if (!soundOn) { soundOn = true; store('pianoSound', 'on'); }
  wake(); paintSound();
  const demo = () => [60, 64, 67].forEach((m, i) => setTimeout(() => noteOn(m, 0.7), i * 130));
  if (v === 'grand' && samplesLoading) samplesLoading.then(demo); else demo();
}
paintSound();
$('soundBtn').onclick = () => {
  soundOn = !soundOn; store('pianoSound', soundOn ? 'on' : 'off');
  if (soundOn) wake(); else [...sounding.keys()].forEach(letGo);
  paintSound();
};
// a browser starts sound only after a click or a key on the page: the first one wakes it
['pointerdown', 'keydown'].forEach(ev => addEventListener(ev, () => { if (soundOn) wake(); }, { capture: true }));
function flash(m, cls, held) {
  tone(m, undefined, held);
  keysAt(m).forEach(el => {
    el.classList.remove('flash', 'wrong', 'them'); void el.offsetWidth;
    el.classList.add('lit', 'flash'); if (cls) el.classList.add(cls);
    clearTimeout(el._t);
    el._t = setTimeout(() => el.classList.remove('lit', 'flash', 'wrong', 'them'), 380);
  });
  follow(keyAt(m));
}
function heard(m, held) {
  flash(m, null, held);
  $('heard').innerHTML = '';
  const s = document.createElement('span'); s.className = 'dot' + (darkText(m) ? ' dark' : '');
  s.style.cssText = '--col:' + colOf(m) + ';width:1.9rem;height:1.9rem;font-size:.85rem';
  s.textContent = keyLabel(m) || (labelMode === 'num' && extNum(m)) || '♪';
  $('heard').append(t('You played '), s); heardPrompt = false;
  onHeard(m);
}
const down = new Map();
let heardPrompt = true;
let pendingAction = null, lastSearch = '';
function rawPost(path, body) {
  return fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });
}
// every read goes through here too: the pass travels in the cookie, and a screen that has
// none is asked for the code instead of quietly drawing an empty page
let unlockedAt = 0;
async function getJSON(path, opts) {
  const sent = Date.now();
  const r = await fetch(path, opts);
  if (r.status === 401) { if (sent > unlockedAt) openCode(); return null; }   // sent before the unlock: not a new refusal
  if (!r.ok) return null;
  return r.json();
}
// every action goes through here: asks for the code once, and says why the keyboard refused
async function post(path, body) {
  const sent = Date.now();
  const r = await rawPost(path, body);
  if (r.status === 401 && sent <= unlockedAt) return rawPost(path, body);   // left before the unlock: once more, with the pass
  if (r.status === 401) { pendingAction = () => post(path, body); openCode(); }
  else if (r.status === 429) toast(t('Too many wrong codes. Wait a minute and try again'), 'warn');
  else if (r.status === 409 && !/stop/.test(path)) toast(t('The keyboard is busy: a lesson, a song or the alarm is playing'), 'warn');
  else if (r.status === 503 && path === '/key') toast(t('The key was not sounded: the MIDI output of the keyboard is not available'), 'warn');
  return r;
}
async function refreshCode() {
  const o = await getJSON('/api/code', { cache: 'no-store' });
  if (!o) return;
  $('setCode').classList.toggle('on', !!o.on);
  $('setCodeVal').textContent = '······';
}
$('setCode').onclick = async () => {
  const on = $('setCode').classList.contains('on');
  if (on && !confirm(t('Turn the code off? Every device on the network will be able to use the piano'))) return;
  const r = await post(on ? '/code/off' : '/code/on');
  if (r.ok) { const j = await r.json(); $('setCode').classList.toggle('on', !!j.on); if (j.code) { $('setCodeVal').textContent = j.code; } }
};
$('setCodeShow').onclick = async () => {
  const o = await getJSON('/api/code?show=1', { cache: 'no-store' });
  if (o && o.code) $('setCodeVal').textContent = o.code;
};
$('setCodeNew').onclick = async () => {
  if (!confirm(t('Draw a new code? The old one stops working'))) return;
  const r = await post('/code/new');
  if (r.ok) { const j = await r.json(); $('setCodeVal').textContent = j.code; toast(t('A new code was drawn'), 'good'); }
};
$('setSignOut').onclick = async () => {
  if (!confirm(t('Sign every screen out? Every other device will be asked for the code again'))) return;
  const r = await post('/code/signout');
  if (r.ok) toast(t('Every other screen was signed out'), 'good');
};
function openCode() {
  const box = $('codeBox');
  if (box.classList.contains('show')) return;    // the loop asks ten times a second: ask once
  box.classList.add('show'); $('codeIn').value = '';
  setTimeout(() => $('codeIn').focus(), 50);
}
async function tryCode() {
  const code = $('codeIn').value.replace(/\\D/g, '');
  const r = await rawPost('/code', { code: code });
  if (r.ok) {
    unlockedAt = Date.now();
    $('codeBox').classList.remove('show'); toast(t('This screen is unlocked'), 'good');
    const a = pendingAction; pendingAction = null; if (a) a();
    loadOverview(); tick(); showUpdate(false);
  } else toast(t(r.status === 429 ? 'Too many wrong codes. Wait a minute' : 'Wrong code'), 'warn');
}
$('codeGo').onclick = tryCode;
$('codeIn').addEventListener('keydown', e => { if (e.key === 'Enter') tryCode(); });
$('codeCancel').onclick = () => { $('codeBox').classList.remove('show'); pendingAction = null; };

// A file is fetched by the page and saved from memory. A plain link to an http:// address makes
// Chrome call the download insecure and block it, a file saved from the page itself is not.
async function saveAs(url, fallback) {
  try {
    const r = await fetch(url, { cache: 'no-store' });
    if (r.status === 401) { pendingAction = () => saveAs(url, fallback); openCode(); return; }
    if (!r.ok) throw new Error(r.status);
    const cd = r.headers.get('Content-Disposition') || '';
    const u8 = /filename\\*=UTF-8''([^;]+)/i.exec(cd), m = /filename="([^"]+)"/.exec(cd);
    let name = m ? m[1] : fallback;
    try { if (u8) name = decodeURIComponent(u8[1]); } catch (e) { /* the plain name stays */ }
    const blob = await r.blob();
    if (window.ArmonicoApp && ArmonicoApp.save) {       // the Android app's window: Android asks where to keep it (LessonsActivity.kt)
      const rd = new FileReader();
      rd.onload = () => ArmonicoApp.save(name, String(rd.result).split(',')[1] || '');
      rd.readAsDataURL(blob);
      return;
    }
    const u = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = u; a.download = name; document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(u), 30000);
  } catch (e) { toast(t('The download failed'), 'warn'); }
}
document.addEventListener('click', e => {
  const a = e.target.closest && e.target.closest('a[data-save]');
  if (!a || !a.getAttribute('href')) return;
  e.preventDefault(); saveAs(a.getAttribute('href'), a.dataset.save);
});

// restoring: the backup is read and checked first; it goes back into the profile it was made from
let restoreInfo = null;
function openRestore() {
  restoreInfo = null; $('restFile').value = ''; $('restPick').style.display = 'none'; $('restGo').disabled = true;
  $('restPin').value = '';
  $('restoreBox').classList.add('show');
}
function restoreTarget() { return restoreInfo && restoreInfo.profiles.find(p => p.id === $('restSrc').value); }
function paintRestore() {
  const p = restoreTarget();
  if (!p) return;
  const name = p.name || t('Main');
  $('restInto').textContent = t('It will be restored into {p}, which becomes the active profile.', { p: name })
    + (p.exists ? '' : ' ' + t('That profile was deleted: it will be created again.'));
  $('restPin').style.display = p.locked ? '' : 'none';
  $('restPin').placeholder = t('PIN of {p}', { p: name });
}
$('setRestore').onclick = openRestore;
$('restCancel').onclick = () => $('restoreBox').classList.remove('show');
$('restSrc').onchange = paintRestore;
$('restFile').onchange = async () => {
  const f = $('restFile').files[0];
  if (!f) return;
  const r = await fetch('/backup/inspect', { method: 'POST', headers: { 'X-Filename': 'backup.zip' }, body: f });
  if (r.status === 401) { openCode(); return; }
  const j = await r.json().catch(() => ({}));
  if (!r.ok || !j.profiles) { restoreInfo = null; $('restPick').style.display = 'none'; $('restGo').disabled = true; toast(t(j.error || 'This is not a backup file'), 'warn'); return; }
  restoreInfo = j;
  $('restSrc').innerHTML = '';
  j.profiles.forEach(p => { const o = document.createElement('option'); o.value = p.id; o.textContent = p.name || t('Main'); $('restSrc').appendChild(o); });
  $('restSrcBox').style.display = j.profiles.length > 1 ? '' : 'none';
  $('restWhat').textContent = j.profiles.length === 1
    ? t('A backup of {p}{d}', { p: j.profiles[0].name || t('Main'), d: j.date ? ', ' + j.date : '' }) : '';
  $('restSongs').textContent = j.songs ? tn(j.songs, '{n} song in the backup is added if it is not here yet', '{n} songs in the backup are added if they are not here yet') : '';
  paintRestore();
  $('restPick').style.display = ''; $('restGo').disabled = !j.profiles.length;
};
$('restGo').onclick = async () => {
  const p = restoreTarget();
  if (!p) return;
  const name = p.name || t('Main');
  if (!confirm(t('The progress, history and settings of {p} are replaced, and {p} becomes the active profile. Continue?', { p: name }))) return;
  const r = await post('/backup/restore', { source: p.id, pin: $('restPin').value, songs: true });
  const j = await r.json().catch(() => ({}));
  if (r.ok && j.ok) {
    $('restoreBox').classList.remove('show'); toast(t('Restored into {p}', { p: j.name || t('Main') }), 'good');
    if (j.profiles) paintProfiles(j.profiles);
    lookTouched = 0; loadOverview(); tick();
  } else if (r.status === 403) toast(t('Wrong PIN'), 'warn');
  else if (r.status !== 409) toast(t(j.error || 'The restore failed'), 'warn');
};

// the screen's sustain pedal, and the keyboard's own pedal shown on the same button
// The sound on this device follows it at once; the keyboard follows when the piano accepts it.
let pedal = false, pedalBySpace = false;
function setScreenPedal(down, bySpace) {
  pedal = down; pedalBySpace = !!(down && bySpace);
  $('pedalBtn').classList.toggle('on', pedal); paintPedal();
  post('/pedal', { down }).catch(() => {});
}
$('pedalBtn').onclick = () => setScreenPedal(!pedal);
// master volume: sent a moment after the slider stops, remembered by the engine
let volTimer = null, volTouched = 0;
$('vol').addEventListener('input', () => {
  $('volTxt').textContent = $('vol').value + '%'; volTouched = Date.now();
  clearTimeout(volTimer); volTimer = setTimeout(() => post('/volume', { value: +$('vol').value }), 150);
});
function bindKeys(k) {
  k.addEventListener('pointerdown', keyDown);
  ['pointerup', 'pointercancel', 'pointerleave'].forEach(t => k.addEventListener(t, release));
}
function keyDown(e) {
  if (!(live && state.mode === 'idle' && !replay)) return;
  const el = e.target.closest('.w, .b'); if (!el) return;
  const m = +el.dataset.m; down.set(e.pointerId, m);
  post('/key', { note: m, down: true }).catch(() => {});
  heard(m, true);
}
function release(e) {
  if (!down.has(e.pointerId)) return;
  const m = down.get(e.pointerId);
  post('/key', { note: m, down: false }).catch(() => {}); down.delete(e.pointerId); noteOff(m);
}
bindKeys(kb);

// ---------- the computer's own keys play the screen's keys, the way Virtual Piano does ----------
// Two rows, each an octave with the black keys on the row above it. e.code is the key's place,
// not its letter, so it works the same with a Hebrew layout. ← and → move both rows an octave.
const pcDown = new Map();
function pcRelease(code) {
  if (!pcDown.has(code)) return;
  const m = pcDown.get(code);
  post('/key', { note: m, down: false }).catch(() => {});
  pcDown.delete(code); noteOff(m);
}
addEventListener('keydown', e => {
  if (!pcKeys || e.ctrlKey || e.metaKey || e.altKey) return;
  if (document.querySelector('.modal.show') || e.target.closest && e.target.closest('input, textarea, select, [contenteditable]')) return;
  if (!(live && state.mode === 'idle' && !replay)) return;
  if (e.code === 'ArrowLeft' || e.code === 'ArrowRight') {
    e.preventDefault();
    if (DEVMODE) { post('/device/octave', { delta: e.code === 'ArrowLeft' ? -1 : 1 }).catch(() => {}); return; }
    const b = Math.min(pcBaseMax, Math.max(pcBaseMin, pcBase + (e.code === 'ArrowLeft' ? -12 : 12)));
    if (b !== pcBase) { [...pcDown.keys()].forEach(pcRelease); pcBase = b; paintPcHint(); if (labelMode === 'pc') relabel(); }
    return;
  }
  if (e.code === 'Space') {                                 // the space bar is the sustain pedal while held
    e.preventDefault();
    if (!e.repeat && !pedal) setScreenPedal(true, true);
    return;
  }
  if (!(e.code in PC_ROWS)) return;
  e.preventDefault();
  if (e.repeat || pcDown.has(e.code)) return;
  const m = pcBase + PC_ROWS[e.code];
  if (!keyEl[m]) return;                                    // off the keyboard's range
  pcDown.set(e.code, m);
  post('/key', { note: m, down: true }).catch(() => {});
  heard(m, true);
});
addEventListener('keyup', e => { if (e.code === 'Space' && pedal && pedalBySpace) setScreenPedal(false); });
addEventListener('keyup', e => pcRelease(e.code));
addEventListener('blur', () => [...pcDown.keys()].forEach(pcRelease));   // a key held while the window lost focus
function paintPcHint() {
  $('pcHint').hidden = !pcKeys || DEVICE !== 'desktop';
  const q = pcBase + 12, el = keyEl[q];
  $('pcOct').textContent = 'C' + (Math.floor(q / 12) - 1) + (el ? ' · ' + el.dataset.n : '');
}
paintPcHint();

// ---------- settings: a page of tiles in two columns, as on the device; each tile opens its own details ----------
// The lesson's pace stays on the home page. Help is one setting: the level picks the songs that suit
// you and how a new part starts (its rounds here, the rounds by ear on the Armonico Pi). The count-in clicks,
// the pause after the opening run and the review of other songs at the end are gone.
const LEVEL_NAME = { auto: 'Auto', beginner: 'Beginner', intermediate: 'Intermediate', advanced: 'Advanced' };
const HELP_NAME = { auto: 'Auto', beginner: 'A lot of help', intermediate: 'Some help', advanced: 'No help' };
const HELP_WHAT = { beginner: 'A new part is played to you, then with the numbers and the colors, then from memory',
                    intermediate: 'A new part starts with the key lit, then from memory',
                    advanced: 'A new part is played from memory from the start, with the help there to fall back on' };
let LV_FILTER = store('pianoLvFilter') || 'all';          // the songs shown: all, or one level
let LEVEL_NOW = '';
function paintSettings() {
  const on = (id, v) => { const el = $(id); if (!el) return; el.classList.toggle('on', v); el.querySelector('.onoff').textContent = t(v ? 'On' : 'Off'); };
  $('setLang').querySelectorAll('button').forEach(b => b.classList.toggle('on', b.dataset.v === LANG));
  $('setTheme').querySelectorAll('button').forEach(b => b.classList.toggle('on', b.dataset.v === themeGroup(theme)));
  $('setGlass').querySelectorAll('button').forEach(b => b.classList.toggle('on', b.dataset.v === glass));
  $('setChar').querySelectorAll('button').forEach(b => b.classList.toggle('on', b.dataset.v === charKind));
  $('setSizeTxt').textContent = Math.round(userScale * 100) + '%';
  on('setSound', soundOn); on('setPcKeys', pcKeys); on('setLive', live); on('setEditMode', editOn);
  on('setCode', $('setCode').classList.contains('on'));
  $('setVoice').value = voice;
  const lv = settings && settings.level ? settings.level : 'auto';
  $('setLevel').value = lv;
  [...$('setLevel').options].forEach(o => {
    o.textContent = o.value === 'auto' && LEVEL_NOW ? t('Auto, now {level}', { level: t(HELP_NAME[LEVEL_NOW]) }) : t(HELP_NAME[o.value]);
  });
  const real = lv === 'auto' ? LEVEL_NOW : lv;
  $('helpWhat').textContent = HELP_WHAT[real] ? t(HELP_WHAT[real]) : '';
  [...$('setVoice').options].forEach(o => { o.textContent = t(VOICE_NAME[o.value]); });
  const me = profiles.list.find(p => p.id === profiles.active) || {};
  $('setProf').textContent = profName(me);
  const range = kbRange();
  $('setKbd').textContent = range;
  // what each tile holds now, in its value line
  $('vLook').textContent = t(THEME_NAME[theme]) + ' · ' + t(CHAR_NAME[charKind]) + ' · ' + LANG_NAME[LANG] + ' · ' + Math.round(userScale * 100) + '%';
  $('vSound').textContent = soundOn ? t(VOICE_NAME[voice]) : t('Off on this device');
  $('vLesson').textContent = lv === 'auto' && LEVEL_NOW ? t('Auto, now {level}', { level: t(HELP_NAME[LEVEL_NOW]) }) : t(HELP_NAME[lv]);
  $('vKbd').textContent = range;
  $('vProf').textContent = profName(me) + (profiles.list.length > 1 ? ' · ' + tn(profiles.list.length, '{n} profile', '{n} profiles') : '');
  $('vConn').textContent = t($('setCode').classList.contains('on') ? 'Asks for a code' : 'Open to the network');
  $('vSys').textContent = 'Armonico ' + VER_TEXT;
  const kv = $('smKbd'); if (kv) kv.textContent = range;
  const cv = $('smCodeV'); if (cv) cv.textContent = t($('setCode').classList.contains('on') ? 'Asks for a code' : 'Open to the network');
}
function openSettings() { go('settings'); }
$('cityNote').textContent = t(DEVMODE ? 'On the Armonico Pi the city is chosen on its own screen' : 'The sky theme shows the real sky over it: its stars, the Moon and the planets');
function closeSettings() { go(pageBefore || 'home'); }
$('setBtn').onclick = () => { if (page === 'settings') closeSettings(); else openSettings(); };
$('setProf').onclick = () => openProfiles();
$('setClose').onclick = closeSettings;
$('setLang').onclick = async e => { const v = e.target.dataset.v; if (v) { await setLang(v); paintSettings(); } };
$('setTheme').onclick = e => { const v = e.target.dataset.v; if (v && v !== themeGroup(theme)) { setTheme(v, true); paintSettings(); } };
$('setChar').onclick = e => { const v = e.target.dataset.v; if (v && v !== charKind) { setChar(v); paintSettings(); } };
$('setGlass').onclick = e => { const v = e.target.dataset.v; if (v && GLASS.includes(v)) { glass = v; store('pianoGlass', v); applyGlass(); paintSettings(); } };
$('setSize').onclick = e => { const v = e.target.dataset.v; if (v) { $(v === '+' ? 'bigger' : 'smaller').click(); paintSettings(); } };
$('setSound').onclick = () => { $('soundBtn').click(); paintSettings(); };
$('setVoice').onchange = () => { setVoice($('setVoice').value); paintSettings(); };
$('setLive').onclick = () => { $('live').click(); paintSettings(); };
$('setLevel').onchange = () => { if (settings) { saveSettings({ level: $('setLevel').value }); paintSettings(); } };
document.querySelectorAll('#settings details.tile').forEach(d => d.addEventListener('toggle', () => {
  if (d.open) document.querySelectorAll('#settings details.tile').forEach(o => { if (o !== d) o.open = false; });
  if (d.open && d.id === 'tKbd') kbLoad();
  if (d.open && d.id === 'tLook') cityLoad();
}));

/*addon:script*/
// ---------- edit mode: whole blocks edited as free HTML, in the language on screen ----------
// A block is any element with a data-tkey. Its edit for the current language replaces the whole
// block, as free HTML, kept in the data folder (OV[LANG][key]); the code file is never touched.
// The keys are separate per element, so the nav item and the page heading never share one.
let editOn = false, edScope = '', edTarget = null;
const EDIT_ALLOWED = __EDITMODE__;
const edBar = $('edBar'), edModal = $('edModal'), edToggle = $('edToggleBtn');
if (!EDIT_ALLOWED) {                      // the tools are not on the screen unless they were asked for
  edToggle.remove();
  const row = $('setEditMode') && $('setEditMode').closest('.setrow');
  if (row) row.remove();
}

function edMatches(el) { return !!edScope && !!el.dataset.tkey && el.dataset.tkey.slice(0, edScope.length) === edScope; }
function edPaintPicks() {
  document.querySelectorAll('[data-tkey]').forEach(el => el.classList.toggle('edPick', editOn && edMatches(el)));
}
function setEditScope(scope) {
  edScope = scope || '';
  editOn = !!edScope;
  document.body.classList.toggle('edMode', editOn);
  edBar.querySelectorAll('button[data-scope]').forEach(b => b.classList.toggle('on', editOn && b.dataset.scope === edScope && b.dataset.scope !== ''));
  if (!editOn) closeEditor();
  edPaintPicks();
  paintSettings();
}
edToggle.onclick = () => setEditScope(editOn ? '' : 'content.');
edBar.querySelectorAll('button[data-scope]').forEach(b => { b.onclick = () => setEditScope(b.dataset.scope); });

// click a highlighted block to open its editor; stop links inside it from navigating while editing
document.addEventListener('click', e => {
  if (!editOn || edModal.contains(e.target) || edBar.contains(e.target) || edToggle.contains(e.target)) return;
  const el = e.target.closest('[data-tkey]');
  if (el && edMatches(el)) { e.preventDefault(); openEditor(el); }
});

function curHtml(el) {
  const ov = OV[LANG] ? OV[LANG][el.dataset.tkey] : undefined;
  return ov !== undefined ? ov : el.innerHTML;         // the edit for this language, or what is shown now
}
function openEditor(el) {
  edTarget = el;
  $('edKey').textContent = el.dataset.tkey;
  $('edLang').textContent = (LANG === 'he' ? 'עברית' : 'English');
  const html = curHtml(el);
  $('edSrc').value = html;
  $('edPrev').innerHTML = html;
  syncImgTools();
  edModal.classList.add('show');
  $('edSrc').focus();
}
function closeEditor() { edModal.classList.remove('show'); edTarget = null; }

// image controls appear only when the block holds a picture
function syncImgTools() {
  const has = $('edSrc').value.toLowerCase().includes('<img');
  $('edImgTools').classList.toggle('show', has);
  $('edImg').textContent = t(has ? 'Replace image' : 'Add image');
}
function withFirstImg(fn) {
  const ta = $('edSrc'), box = document.createElement('div');
  box.innerHTML = ta.value;
  const img = box.querySelector('img');
  if (!img) return false;
  fn(img);
  ta.value = box.innerHTML; $('edPrev').innerHTML = ta.value; syncImgTools();
  return true;
}
function imgAlign(img, al) {                    // absolute left / center / right, not affected by text direction
  img.style.display = 'block'; img.style.height = 'auto';
  if (al === 'center') { img.style.marginLeft = 'auto'; img.style.marginRight = 'auto'; }
  else if (al === 'left') { img.style.marginLeft = '0'; img.style.marginRight = 'auto'; }
  else { img.style.marginLeft = 'auto'; img.style.marginRight = '0'; }
}
$('edImgTools').querySelectorAll('button[data-al]').forEach(b => { b.onclick = () => withFirstImg(img => imgAlign(img, b.dataset.al)); });
$('edImgTools').querySelectorAll('button[data-w]').forEach(b => { b.onclick = () => withFirstImg(img => { img.style.width = b.dataset.w + '%'; img.style.height = 'auto'; }); });

$('edSrc').addEventListener('input', () => { $('edPrev').innerHTML = $('edSrc').value; syncImgTools(); });

async function edSaveValue(value) {
  if (!edTarget) return;
  const key = edTarget.dataset.tkey;
  if (value.trim() === (edTarget._def || '').trim()) value = '';   // same as the built-in text: back to default
  const r = await post('/text-edit', { lang: LANG, key, value });
  if (!r.ok) { let why = ''; try { why = (await r.json()).why; } catch (e) {} toast(why || t('That did not work'), 'warn'); return; }
  if (!value) { if (OV[LANG]) delete OV[LANG][key]; } else { (OV[LANG] = OV[LANG] || {})[key] = value; }
  translatePage();                       // re-render with the change, in the language shown
  if (key.slice(0, 5) === 'foot.') {     // the footer holds the live year and version: refresh them
    const yr = $('year'); if (yr) yr.textContent = new Date().getFullYear();
    if (window.showUpdate) showUpdate(false);
  }
  edPaintPicks();
  toast(t('Saved'), 'good');
  closeEditor();
}
$('edSave').onclick = () => edSaveValue($('edSrc').value);
$('edReset').onclick = () => edSaveValue('');
$('edCancel').onclick = closeEditor;
edModal.addEventListener('click', e => { if (e.target === edModal) closeEditor(); });

// add a picture, or replace the one already in the block; the file goes to the piano's data folder
$('edImg').onclick = () => $('edFile').click();
$('edFile').onchange = async () => {
  const f = $('edFile').files[0]; $('edFile').value = '';
  if (!f) return;
  toast(t('Uploading…'));
  let url;
  try {
    const buf = await f.arrayBuffer();
    const r = await fetch('/media-upload', { method: 'POST',
      headers: { 'X-Filename': encodeURIComponent(f.name), 'Content-Type': 'application/octet-stream' },
      body: buf });
    const j = await r.json();
    if (!r.ok || !j.ok) throw new Error(j.why || '');
    url = j.url;
  } catch (e) { toast((e && e.message) ? e.message : t('The upload failed'), 'warn'); return; }
  const replaced = withFirstImg(img => { img.setAttribute('src', url); });   // keep its size and position
  if (!replaced) {
    const ta = $('edSrc');
    const tag = '<img src="' + url + '" alt="" style="display:block;height:auto;width:60%;margin-left:auto;margin-right:auto">';
    const a = ta.selectionStart, b = ta.selectionEnd;
    ta.value = ta.value.slice(0, a) + tag + ta.value.slice(b);
    ta.selectionStart = ta.selectionEnd = a + tag.length;
    $('edPrev').innerHTML = ta.value; ta.focus();
  }
  syncImgTools();
};

document.addEventListener('keydown', e => {
  if (!edModal.classList.contains('show')) return;
  if (e.key === 'Escape') { e.preventDefault(); closeEditor(); }
  else if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); edSaveValue($('edSrc').value); }
});

// the Settings toggle still turns edit mode on, now straight into content editing
if ($('setEditMode')) $('setEditMode').onclick = () => { setEditScope(editOn ? '' : 'content.'); };

// ---------- profiles: who is at the piano now. The piano keeps it, so every screen agrees ----------
let profiles = { active: 'main', list: [] }, pinFor = null;
const profName = p => p.name || t('Main');
function avatar(el, p) {
  const n = profName(p);
  let h = 0; for (const c of n) h = (h * 31 + c.codePointAt(0)) % 360;
  el.textContent = [...n.trim()][0] ? [...n.trim()][0].toUpperCase() : '♪';
  el.style.setProperty('--avc', 'hsl(' + h + ' 55% 42%)');
}
function paintProfiles(pr) {
  if (pr) profiles = pr;
  const me = profiles.list.find(p => p.id === profiles.active) || { id: 'main', name: '' };
  avatar($('whoAv'), me); $('whoName').textContent = profName(me);
  const box = $('profList'); box.replaceChildren();
  for (const p of profiles.list) {
    const b = document.createElement('div'); b.className = 'prof' + (p.id === profiles.active ? ' on' : '');
    b.tabIndex = 0; b.setAttribute('role', 'button');
    const av = document.createElement('span'); av.className = 'av'; avatar(av, p);
    const nm = document.createElement('b'); nm.textContent = profName(p); if (p.locked) nm.insertAdjacentHTML('beforeend', ' ' + IC.lock);
    const sm = document.createElement('small'); sm.textContent = p.id === profiles.active ? t('Playing now') : '';
    b.append(av, nm, sm);
    if (p.id !== 'main' && p.id !== profiles.active) {
      const d = document.createElement('button'); d.className = 'del'; d.textContent = '✕'; d.title = t('Delete this profile');
      d.onclick = e => { e.stopPropagation(); askDelete(p); };
      b.append(d);
    }
    b.onclick = () => { if (p.id !== profiles.active) p.locked ? askPin(p, 'switch') : profAct('switch', { id: p.id }); };
    b.onkeydown = e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); b.click(); } };
    box.append(b);
  }
  $('editName').value = me.name || '';
  $('editPin').hidden = !me.locked;
  $('editNoPin').parentNode.hidden = !me.locked;
}
function askPin(p, kind) {
  pinFor = { p, kind };
  $('profPinWhy').textContent = t(kind === 'delete' ? 'To delete, the PIN of' : 'PIN for');
  $('profPinName').textContent = profName(p);
  $('profPin').hidden = false; $('profPinIn').value = ''; setTimeout(() => $('profPinIn').focus(), 30);
}
function askDelete(p) {
  if (!confirm(t('Delete {name}? Its progress and recordings are deleted too.', { name: profName(p) }))) return;
  if (p.locked) askPin(p, 'delete'); else profAct('delete', { id: p.id });
}
// its own post: a 409 here can mean a taken name, not only a busy keyboard
async function profAct(kind, body) {
  let r;
  try { r = await rawPost('/profiles/' + kind, body); } catch (e) { return false; }
  if (r.status === 401) { pendingAction = () => profAct(kind, body); openCode(); return false; }
  if (r.status === 429) { toast(t('Too many wrong codes. Wait a minute and try again'), 'warn'); return false; }
  let j = {}; try { j = await r.json(); } catch (e) { /* no body */ }
  if (!r.ok) {
    const why = j.why === 'wrong_pin' ? 'Wrong PIN' : j.why === 'taken' ? 'That name is already taken'
      : j.why === 'full' ? 'There is room for 12 profiles' : r.status === 409 ? 'Not while a lesson or a replay is playing'
      : r.status === 400 ? 'A name is needed, and a PIN is 4 to 8 digits' : 'That did not work';
    toast(t(why), 'warn'); return false;
  }
  $('profPin').hidden = true; pinFor = null;
  paintProfiles(j.profiles);
  if (kind === 'switch') {
    lookTouched = 0;                 // the new profile's look is applied now, in this same window
    const me = profiles.list.find(p => p.id === profiles.active);
    closeProfiles(); toast(t('Hi, {name}', { name: profName(me) }), 'good');
  }
  loadOverview();
  return true;
}
function openProfiles() { $('profPin').hidden = true; paintProfiles(); $('profiles').classList.add('show'); }
function closeProfiles() { $('profiles').classList.remove('show'); }
$('whoBtn').onclick = openProfiles;
$('profClose').onclick = closeProfiles;
$('profiles').addEventListener('click', e => { if (e.target === $('profiles')) closeProfiles(); });
addEventListener('keydown', e => { if (e.key === 'Escape' && $('profiles').classList.contains('show')) closeProfiles(); });
$('profPinGo').onclick = () => { if (pinFor) profAct(pinFor.kind, { id: pinFor.p.id, pin: $('profPinIn').value }); };
$('profPinIn').addEventListener('keydown', e => { if (e.key === 'Enter') $('profPinGo').click(); });
$('profPinCancel').onclick = () => { $('profPin').hidden = true; pinFor = null; };
$('addGo').onclick = async () => {
  if (await profAct('add', { name: $('addName').value, pin: $('addPin').value })) {
    $('addName').value = ''; $('addPin').value = ''; $('profAdd').open = false; toast(t('Profile added'), 'good');
  }
};
$('editGo').onclick = async () => {
  const body = { name: $('editName').value, pin: $('editPin').value };
  if ($('editNoPin').checked) body.new_pin = '';
  else if ($('editNewPin').value) body.new_pin = $('editNewPin').value;
  if (await profAct('edit', body)) {
    $('editPin').value = ''; $('editNewPin').value = ''; $('editNoPin').checked = false; $('profEdit').open = false; toast(t('Saved'), 'good');
  }
};

$('octDn').onclick = () => post('/device/octave', { delta: -1 }).catch(() => {});
$('octUp').onclick = () => post('/device/octave', { delta: 1 }).catch(() => {});
$('setStop').onchange = () => post('/device/stop', { stop: $('setStop').value }).catch(() => {});
// the Armonico Pi's alarm clock, on the lesson page only when it runs on the device itself (o.device)
const AL_DAYS = { 'sun-thu': 'Sun to Thu', all: 'Every day', 'mon-fri': 'Mon to Fri', 'fri-sat': 'Fri and Sat', 'sat-sun': 'Sat and Sun' };
function paintAlarm(a, songs) {
  $('tAlarm').style.display = '';
  const busy = el => document.activeElement === $(el);
  if (!busy('alOn')) $('alOn').value = a.on ? 'on' : 'off';
  if (!busy('alTime')) $('alTime').value = a.time;
  if (!busy('alDays')) $('alDays').value = a.days;
  if (!busy('alSong')) {
    const ok = songs.filter(x => x.total > 0 && !x.problem);
    $('alSong').replaceChildren(...ok.map(x => { const op = document.createElement('option'); op.value = x.name; op.textContent = nice(x.name); return op; }));
    if (ok.some(x => x.name === a.song)) $('alSong').value = a.song;
  }
  $('vAlarm').textContent = a.on ? t('{t} · {d}', { t: a.time, d: t(AL_DAYS[a.days] || '') }) : t('Off · {t}', { t: a.time });
}
async function saveAlarm(ch) {
  const r = await post('/device/alarm', ch).catch(() => null);
  if (r && r.status < 300) loadOverview();
}
$('alOn').onchange = () => saveAlarm({ on: $('alOn').value === 'on' });
$('alTime').onchange = () => { if ($('alTime').value) saveAlarm({ time: $('alTime').value }); };
$('alDays').onchange = () => saveAlarm({ days: $('alDays').value });
$('alSong').onchange = () => saveAlarm({ song: $('alSong').value });
$('setPcKeys').onclick = () => {
  pcKeys = !pcKeys; store('pianoPcKeys', pcKeys ? 'on' : 'off');
  if (!pcKeys) [...pcDown.keys()].forEach(pcRelease);
  paintPcHint(); paintSettings();
};

// ---------- painting the lesson ----------
function setSticker(text, m, pulse) {
  const s = $('sticker'); s.textContent = text;
  s.className = 'sticker' + (m == null ? ' neutral' : '') + (m != null && darkText(m) ? ' dark' : '') + (pulse ? ' pulse' : '');
  s.style.setProperty('--col', m == null ? '#2b4468' : colOf(m));
}
function bead(text, m, cls, small) {
  const c = document.createElement('div');
  c.className = 'bead' + (m == null ? ' blank' : (darkText(m) ? ' dark' : '')) + (cls || '');
  if (m != null) c.style.setProperty('--col', colOf(m));
  c.textContent = text;
  if (small) { const sm = document.createElement('small'); sm.textContent = small; c.appendChild(sm); }
  return c;
}
function clearKeys() { Object.values(keyEl).concat(Object.values(extEl)).forEach(e => { if (!e.classList.contains('flash')) e.classList.remove('lit', 'target'); }); }
function burst() {
  const box = $('now'), wrap = document.createElement('div'); wrap.className = 'burst';
  ['var(--gold)', 'var(--sky)', 'var(--gold)', 'var(--sky)', 'var(--gold)', 'var(--sky)'].forEach((n, i) => {
    const d = document.createElement('i'), a = i / 6 * Math.PI * 2 + 0.5, r = 70;
    d.style.background = n; d.style.setProperty('--x', Math.cos(a) * r + 'px'); d.style.setProperty('--y', Math.sin(a) * r + 'px');
    wrap.appendChild(d);
  });
  box.appendChild(wrap); setTimeout(() => wrap.remove(), 600);
}
function toast(msg, kind) {
  const t = $('toast'); t.textContent = msg; t.className = 'toast show' + (kind ? ' ' + kind : '');
  clearTimeout(t._t); t._t = setTimeout(() => t.className = 'toast', 2200);
}
let prevMode = 'idle', prevMsg = '', prevHint = '', lastDemo = { idx: -1, title: '' };
function paintLesson(s) {
  $('stageTitle').textContent = nice(s.song) || t('Lesson');
  $('pieceTitle').textContent = noEmoji(s.title);
  const waiting = s.mode === 'wait', playing = s.mode === 'demo', ok = s.mode === 'ok';
  const idx = waiting ? s.expect : s.demo, keysOnly = s.show === 'keys', blind = s.show === false || keysOnly, n = (s.seq || []).length;
  [kb, kbx].forEach(k => { if (k) { k.classList.toggle('blind', blind); k.classList.toggle('keysonly', keysOnly); } });
  const seq = $('seq'); seq.innerHTML = '';
  clearKeys();
  if (blind) {
    // no numbers and no colors: they come off together, so the color does not become the crutch
    for (let i = 0; i < n; i++) seq.appendChild(bead(waiting && i < idx ? '●' : '○', null, waiting && i === idx ? ' cur' : (waiting && i < idx ? ' done' : '')));
    $('what').textContent = t(waiting ? (keysOnly ? 'Your turn, the key is lit' : 'Your turn, from memory') : playing ? 'Listen' : ok ? 'Right!' : '');
    setSticker(playing ? '♪' : ok ? '✓' : (waiting && idx >= 0 && n ? (idx + 1) + '/' + n : '…'), null);
    $('noteTag').textContent = ''; $('hand').textContent = '';
    const km = keysOnly && waiting && idx >= 0 ? s.midi[idx] : null;
    if (km != null && keyAt(km)) { keysAt(km).forEach(el => el.classList.add('lit', 'target')); follow(keyAt(km)); }
  } else {
    // every note of the run is drawn: a window with a "+7" at its edge hides where you are
    for (let i = 0; i < n; i++) seq.appendChild(bead(seqLabel(s, i), s.midi[i],
      i === idx ? ' cur' : (waiting && i < idx ? ' done' : ''), s.fing && s.fing[i]));
    const m = (idx >= 0 && s.midi[idx] !== undefined) ? s.midi[idx] : null;
    $('what').textContent = t(waiting ? 'Your turn' : playing ? 'Listen, the keyboard plays' : ok ? 'Right!' : 'Get ready');
    if (ok) setSticker('✓', null); else if (m != null) setSticker(seqLabel(s, idx), m, waiting); else setSticker('…', null);
    $('noteTag').textContent = m != null && labelMode === 'num' ? NAME[pc(m)] + (Math.floor(m / 12) - 1) : '';
    const f = (s.fing && idx >= 0 && s.fing[idx]) || '';
    $('hand').textContent = f ? t('Suggested finger: ') + f : '';
    if (m != null && keyAt(m)) { keysAt(m).forEach(el => { el.classList.add('lit'); if (waiting) el.classList.add('target'); }); follow(keyAt(m)); }
  }
  const curBead = seq.querySelector('.bead.cur');
  if (curBead && seq.scrollHeight > seq.clientHeight + 4) {
    const top = curBead.offsetTop - seq.offsetTop, bot = top + curBead.offsetHeight;
    if (top < seq.scrollTop || bot > seq.scrollTop + seq.clientHeight)
      seq.scrollTop = Math.max(0, top - seq.clientHeight / 2 + curBead.offsetHeight / 2);
  }
  if (ok && prevMode !== 'ok' && !replay) { burst(); girlReact('happy'); }
  paintRounds(s);
  // the demo on this computer's speakers too: each new note the lesson plays
  const demoKey = playing && idx >= 0 && s.midi ? s.midi[idx] : null;
  if (demoKey != null && (idx !== lastDemo.idx || s.title !== lastDemo.title) && !replay) tone(demoKey);
  lastDemo = { idx: playing ? idx : -1, title: s.title };
  $('fill').style.width = (s.total ? Math.round(100 * s.pos / s.total) : 0) + '%';
  // "Note 7 is 10": the engine names keys by number; say it in the labels chosen on the screen
  // the Hebrew is "הצליל ה-7 הוא 10" (piano_lang), not "תו 7 הוא": in Hebrew the key kept its number
  const said = (s.msg || '').replace(/(?:Note |הצליל ה-)(\\d+) (?:is|הוא) (\\S+)/, (all, i, lab) => {
    const m = s.midi && s.midi[+i - 1];
    return m == null || (labelMode === 'num' && !s.wide) ? all : t('Note {i} is {key}', { i, key: (labelMode === 'num' ? extNum(m) : keyLabel(m)) || NAME[pc(m)] });
  });
  if (s.msg && s.msg !== prevMsg && /^(Not that one|לא זה)/.test(s.msg) && !replay) girlReact('oops');
  if (s.msg && s.msg !== prevMsg) toast(noEmoji(said), /^(Right|נכון)/.test(s.msg) ? 'good' : /^(Stuck|Not that one|Note |אין לחיצה|לא זה|הצליל ה-)/.test(s.msg) ? 'warn' : '');
  prevMsg = s.msg || '';
  // the mistakes rose late in the lesson: the engine says once that this is a good place to stop
  if (s.stop_hint && s.stop_hint !== prevHint) toast(noEmoji(s.stop_hint), 'good');
  prevHint = s.stop_hint || '';
}
// the keyboard's range in words, or that none is set up (skipped at install): then the range is only the default
let kbNone = false;
function kbRange() {
  return kbNone ? t('No keyboard set up')
    : t('{n} keys, from {a} to {b}', { n: LAST - FIRST + 1, a: NAME[pc(FIRST)] + (Math.floor(FIRST / 12) - 1), b: NAME[pc(LAST)] + (Math.floor(LAST / 12) - 1) });
}
function paint(s) {
  if (kbNone !== (s.piano === 'none')) { kbNone = s.piano === 'none'; if (page === 'settings') paintSettings(); const kv = $('smKbd'); if (kv) kv.textContent = kbRange(); }
  const pill = $('pill');
  pill.className = 'pill' + (s.piano === true ? ' on' : s.piano === false ? ' off' : '');
  pill.lastChild.textContent = pill.title = t(s.piano === true ? 'Keyboard connected' : s.piano === false ? 'Keyboard disconnected'
    : s.piano === 'none' ? 'No keyboard set up' : 'Checking…');
  const lesson = s.mode !== 'idle' || !!replay;
  if (lesson && !document.body.classList.contains('focus')) go('lesson');
  document.body.classList.toggle('focus', lesson);
  $('stopBtn').style.display = replay ? 'none' : '';
  if (lesson) paintLesson(replay ? replay.screen : s);
  else {
    if (prevMode !== 'idle') { clearKeys(); [kb, kbx].forEach(k => k && k.classList.remove('blind', 'keysonly')); loadOverview(); }
    $('stageTitle').textContent = t('Lesson');
    $('live').classList.toggle('on', live);
    $('liveTxt').textContent = t(live ? 'Live on' : 'Live off');
    [kb, kbx].forEach(k => k && k.classList.toggle('live', live));
    if (!live) { $('heard').textContent = t('Turn on Live to see and play the keys'); heardPrompt = true; }
    else if (heardPrompt) $('heard').textContent = t('Play any key');
  }
  prevMode = replay ? 'replay' : s.mode;
}

// ---------- end of lesson ----------
function confetti(box) {
  const w = document.createElement('div'); w.className = 'confetti';
  for (let i = 0; i < 24; i++) {
    const c = document.createElement('i');
    c.style.left = Math.random() * 100 + '%'; c.style.background = ['var(--gold)', 'var(--sky)', 'var(--blue)', '#ffffff'][i % 4];
    c.style.animationDelay = Math.random() * .3 + 's'; c.style.animationDuration = 1.1 + Math.random() * .4 + 's';
    w.appendChild(c);
  }
  box.appendChild(w); setTimeout(() => w.remove(), 1900);
}
const SKILL_NAME = { black: 'black keys', leap: 'leaps', long: 'long parts', rhythm: 'rhythm', memory: 'playing from memory', fluency: 'fluency' };
const SKILL_ORDER = ['memory', 'black', 'leap', 'long', 'rhythm', 'fluency'];
function showSummary(sm) {
  $('sumSong').textContent = nice(sm.song);
  $('sumEyebrow').textContent = t(sm.complete ? 'You learned the whole song' : sm.stopped ? 'Lesson stopped' : 'Lesson done')
    + (profiles.list.length > 1 ? ' · ' + profName(profiles.list.find(p => p.id === profiles.active) || {}) : '');
  $('kLearned').textContent = sm.learned + ' / ' + sm.total;
  $('kNew').textContent = sm.new_today == null ? sm.new : sm.new_today;
  // with the band off no score is given, and the full run's notes are what the number is
  const runPct = sm.score != null ? sm.score : sm.run ? sm.run.accuracy : null;
  $('kScore').textContent = runPct == null ? '–' : runPct + '%';
  $('kTime').textContent = Math.max(1, Math.round(sm.secs / 60));
  const mist = Object.entries(sm.mistakes || {});
  $('sumWhy') && ($('sumWhy').textContent = sm.stopped === 'unplugged' ? t('The keyboard was disconnected or switched off in the middle of the lesson. Your progress is saved.') : '');
  $('kMist').textContent = mist.reduce((a, e) => a + e[1], 0);
  $('kFixed').textContent = (sm.fixed || []).length;
  const ul = $('sumList'); ul.innerHTML = '';
  const line = t => { const li = document.createElement('li'); li.textContent = t; ul.appendChild(li); };
  if (sm.run_before) line(tn(sm.run_before.parts, 'On your own at the start: {n} part, {c} clean', 'On your own at the start: {n} parts, {c} clean', { c: sm.run_before.clean }));
  if (sm.run_after) line(tn(sm.run_after.parts, 'On your own at the end: {n} part, {c} clean', 'On your own at the end: {n} parts, {c} clean', { c: sm.run_after.clean }));
  const r = sm.run;
  if (r) line(t(sm.band ? 'Full run with the band: notes {a}%' : 'Full run: notes {a}%', { a: r.accuracy })
    + (r.rhythm != null ? t(' · rhythm {r}%', { r: r.rhythm }) : '')
    + (r.hesitations != null ? tn(r.hesitations, ' · {n} hesitation', ' · {n} hesitations') : '')
    + tn(r.wrong, ' · {n} wrong key', ' · {n} wrong keys'));
  if (sm.states) line(t('Parts: {a} settling, {b} steady', { a: sm.states.settling, b: sm.states.steady }));
  // the part's emoji comes off; letters of any language stay
  mist.sort((a, b) => b[1] - a[1]).slice(0, 5).forEach(([p, c]) => line(tn(c, '{p}: {n} mistake', '{p}: {n} mistakes', { p: p.replace(/^[^\\p{L}\\p{N}]+/u, '') })));
  if (!mist.length) line(t('No mistakes.'));
  if (sm.drills) line(t('Tricky steps practiced alone: {n}', { n: sm.drills }));
  if (sm.tired) line(t('Mistakes rose toward the end: next time, a good place to stop is right after a success'));
  if (sm.weakest) line(t('Weakest skill now: {s} ({p}%)', { s: t(SKILL_NAME[sm.weakest.skill]), p: Math.round(sm.weakest.level * 100) }));
  $('sumReplay').style.display = sm.recording ? '' : 'none';
  $('sumMidi').style.display = sm.recording ? '' : 'none';
  $('sumReplay').onclick = () => { closeSummary(); startReplay(sm.recording); };
  $('sumMidi').href = '/recordings/' + sm.recording + '.mid';
  $('summary').classList.add('show');
  if (sm.complete) { confetti($('sheet')); girlReact('proud'); }
}
function closeSummary() { $('summary').classList.remove('show'); post('/summary/close').catch(() => {}); }
$('sumClose').onclick = closeSummary;

// ---------- replay: the recorded lesson on the screen and on the keyboard, like a video ----------
let replay = null;
const fmt = t => Math.floor(t / 60) + ':' + String(Math.floor(t % 60)).padStart(2, '0');
async function startReplay(id) {
  let data;
  try { data = await getJSON('/api/recording/' + id); if (!data) return; }
  catch (e) { return toast(t('The recording could not be opened'), 'warn'); }
  const len = Math.max(0.1, data.length || 0.1);
  // a screen keeps the notes of its piece (seq, midi) only when they changed: the ones before carry on
  let carry = { seq: [], midi: [] };
  data.events.forEach(e => { if (e[1] === 'u' && e[2]) {
    if (!('seq' in e[2])) e[2].seq = carry.seq;
    if (!('midi' in e[2])) e[2].midi = carry.midi;
    carry = e[2]; } });
  replay = { id, data, len, pos: 0, playing: false, i: 0, t0: 0, screen: { mode: 'idle', seq: [], midi: [] }, pedal: 0 };
  document.body.classList.add('replaying');
  $('replayName').textContent = nice(data.song) + ' · ' + new Date(data.start * 1000).toLocaleString(loc());
  $('seek').max = len.toFixed(1);
  // two lanes over the whole recording: where you played, and where the lesson played
  const lanes = $('lanes'); lanes.innerHTML = '';
  const mark = (t, cls) => { const i = document.createElement('i'); i.className = cls; i.style.left = (t / len * 100) + '%'; i.style.width = Math.max(0.35, 0.6 / len * 100) + '%'; lanes.appendChild(i); };
  data.events.forEach(e => { if (e[3] && e[1] === 'k') mark(e[0], 'you'); else if (e[3] && e[1] === 'd') mark(e[0], 'them'); });
  go('lesson');
  playFrom(0);
}
function screenAt(t) {          // the lesson screen as it was at t, and the pedal
  let sc = { mode: 'idle', seq: [], midi: [] }, pedal = 0, i = 0;
  const ev = replay.data.events;
  for (; i < ev.length && ev[i][0] < t; i++) { if (ev[i][1] === 'u') sc = ev[i][2]; else if (ev[i][1] === 'p') pedal = ev[i][2]; }
  return { sc, pedal, i };
}
function playFrom(t) {
  const at = screenAt(t);
  Object.assign(replay, { pos: t, i: at.i, screen: at.sc, pedal: at.pedal, playing: true, t0: performance.now() - t * 1000 });
  clearKeys();
  post('/replay', { id: replay.id, at: t }).then(r => { if (r.status !== 204 && replay) pauseReplay(); }).catch(() => {});
  $('replayPlay').innerHTML = IC.pause;
  paint(state); drawReplay();
  requestAnimationFrame(stepReplay);
}
function pauseReplay() {
  if (!replay || !replay.playing) return;
  replay.playing = false;
  if (audio) [...sounding.keys()].forEach(letGo);
  post('/replay/stop').catch(() => {});
  $('replayPlay').innerHTML = IC.play;
}
function drawReplay() {
  const r = replay;
  $('seek').value = r.pos.toFixed(1);
  $('replayHead').style.left = (r.pos / r.len * 100) + '%';
  $('replayTime').textContent = fmt(r.pos) + ' / ' + fmt(r.len);
  const you = r.screen.mode === 'wait', them = r.screen.mode === 'demo';
  $('who').className = 'who' + (you ? ' you' : them ? ' them' : '');
  $('who').textContent = you ? t('You play') : them ? t('The lesson plays') : '…';
  $('pedal').classList.toggle('down', r.pedal >= 64);
  $('pedal').textContent = t(r.pedal >= 64 ? 'Pedal down' : 'Pedal up');
}
function stepReplay() {
  if (!replay || !replay.playing) return;
  const t = (performance.now() - replay.t0) / 1000, ev = replay.data.events;
  while (replay.i < ev.length && ev[replay.i][0] <= t) {
    const e = ev[replay.i++];
    if (e[1] === 'u') { replay.screen = e[2]; paint(state); }
    else if (e[1] === 'p') { replay.pedal = e[2]; paintPedal(); }
    else if (!e[3] && (e[1] === 'd' || e[1] === 'k')) noteOff(e[2]);   // the key let go
    else if (e[1] === 'd') flash(e[2], 'them', true);
    else if (e[1] === 'k') {
      // a key you pressed: red when it was not the key the lesson waited for
      const sc = replay.screen, want = sc.mode === 'wait' && sc.midi ? sc.midi[sc.expect] : undefined;
      flash(e[2], want !== undefined && want !== e[2] ? 'wrong' : null, true);
    }
  }
  replay.pos = Math.min(t, replay.len);
  drawReplay();
  if (replay.i >= ev.length && t >= replay.len) { pauseReplay(); replay.pos = replay.len; drawReplay(); return; }
  requestAnimationFrame(stepReplay);
}
function stopReplay() {
  if (!replay) return;
  pauseReplay();
  replay = null;
  document.body.classList.remove('replaying'); clearKeys(); paint(state);
}
// dragging the slider: the screen follows the finger; letting go plays from there
let wasPlaying = false;
$('seek').addEventListener('input', () => {
  if (!replay) return;
  if (replay.playing) { wasPlaying = true; pauseReplay(); }
  const t = +$('seek').value, at = screenAt(t);
  Object.assign(replay, { pos: t, screen: at.sc, pedal: at.pedal, i: at.i });
  clearKeys(); paint(state); drawReplay();
});
$('seek').addEventListener('change', () => { if (replay && wasPlaying) { wasPlaying = false; playFrom(+$('seek').value); } });
$('replayPlay').onclick = () => { if (!replay) return; if (replay.playing) pauseReplay(); else playFrom(replay.pos >= replay.len - 0.2 ? 0 : replay.pos); };
$('replayStop').onclick = stopReplay;
addEventListener('keydown', e => {   // like a video player: space, and arrows for 5 seconds
  if (!replay || e.target.tagName === 'INPUT' && e.target.type !== 'range') return;
  if (e.code === 'Space') { e.preventDefault(); $('replayPlay').click(); }
  else if (e.code === 'ArrowLeft' || e.code === 'ArrowRight') {
    e.preventDefault();
    const t = Math.min(replay.len, Math.max(0, replay.pos + (e.code === 'ArrowLeft' ? -5 : 5)));
    if (replay.playing) playFrom(t); else { $('seek').value = t; $('seek').dispatchEvent(new Event('input')); }
  }
});
$('stopBtn').onclick = () => post('/lessonstop').catch(() => {});

// ---------- songs, stats and recordings ----------
function ago(ts) {
  if (!ts) return t('not started');
  const d = Math.floor((Date.now() / 1000 - ts) / 86400);
  return d <= 0 ? t('today') : d === 1 ? t('yesterday') : t('{n} days ago', { n: d });
}
function ring(el, pct) { el.style.setProperty('--p', pct); }
function todayPlan(s) {
  const bits = [];
  if (s.learned) bits.push(t(s.band ? 'a full run on your own and then with the band' : 'a full run on your own'));
  if (s.new_next) bits.push(tn(s.new_next, '{n} new part', '{n} new parts'));
  if (s.learned || s.new_next) bits.push(t('the same run again at the end'));
  if (s.due) bits.push(tn(s.due, 'practice on {n} part that is not steady yet', 'practice on {n} parts that are not steady yet'));
  return joinAnd(bits);
}
let settings = null;
function paintPace() {
  if (!settings) return;
  document.querySelectorAll('#paceSeg button').forEach(b => b.classList.toggle('on', b.dataset.p === settings.pace));
  $('autoTempo').checked = settings.auto_tempo;
  $('speedBox').style.display = settings.auto_tempo ? 'none' : '';
  $('speed').value = settings.speed; $('speedTxt').textContent = settings.speed + '%';
  // with the tempo adapting, the pace sets the start and the slider is out of the picture
  const start = paceSpeed[settings.pace];
  $('speedAuto').style.display = settings.auto_tempo && start ? '' : 'none';
  if (start) $('speedAuto').innerHTML = t('Starts at {speed} by the pace, then follows you', { speed: '<b>' + start + '%</b>' });
}
let paceSpeed = {};
async function saveSettings(ch) {
  Object.assign(settings, ch); paintPace();
  const r = await post('/settings', ch);
  if (r.status === 204) loadOverview();
}
$('paceSeg').onclick = e => {
  const btn = e.target.closest('button'); const p = btn && btn.dataset.p;
  if (!p) return;
  const ch = { pace: p };
  if (paceSpeed[p]) ch.speed = paceSpeed[p];   // the fixed speed moves to the pace's start too, the slider can fine-tune it
  saveSettings(ch);
};
$('autoTempo').onchange = e => saveSettings({ auto_tempo: e.target.checked });
$('speed').oninput = e => { $('speedTxt').textContent = e.target.value + '%'; };
$('speed').onchange = e => saveSettings({ speed: +e.target.value });
function startLesson(song) {
  // a song that cannot be a lesson is refused with its reason: said, not left in silence
  post('/lesson', { song }).then(async r => {
    if (r.status === 204) toast(t('Starting {song}…', { song: nice(song) }));
    else if (r.status === 404 || r.status === 422) {
      const j = await r.json().catch(() => ({}));
      toast(j.error || t('The lesson did not start'), 'warn');
    } else if (r.status === 409) {
      // the alarm rings or the keyboard is out: its reason; a 409 with none (one runs) stays silent
      const j = await r.json().catch(() => ({}));
      if (j.error) toast(j.error, 'warn');
    }
  });
}
async function loadOverview() {
  let o;
  try { o = await getJSON('/api/overview', { cache: 'no-store' }); } catch (e) { return; }
  if (!o) return;
  const st = o.stats;
  if (o.pace_speed) paceSpeed = o.pace_speed;
  if (o.settings) { settings = o.settings; paintPace(); }
  if (o.profiles) paintProfiles(o.profiles);
  if (o.device) {                               // the Armonico Pi: its stop button
    $('setStopRow').style.display = '';
    if (document.activeElement !== $('setStop')) $('setStop').value = o.device.stop;
    if (o.device.alarm) paintAlarm(o.device.alarm, o.songs || []);
  }
  // The look follows the profile to every device, in this same window. A profile that never chose one
  // gets the default (the blue set, the grand piano, normal size) and keeps it: it is saved for it now.
  const lookFresh = Date.now() - lookTouched > 8000;
  if (o.settings && lookFresh) {
    const look = {}, miss = {};
    for (const k in DEFAULT_LOOK) { look[k] = o.settings[k] || DEFAULT_LOOK[k]; if (!o.settings[k]) miss[k] = look[k]; }
    if (look.colors !== colorMode) setColors(look.colors);
    if (look.labels !== labelMode) setLabels(look.labels);
    if (look.theme !== theme) setTheme(look.theme);
    if (look.voice !== voice) setVoice(look.voice, true);
    if (look.scale !== userScale) setScale(look.scale, false);
    if (Object.keys(miss).length) post('/settings', miss).catch(() => {});
  }
  // the language lives on the piano: a screen that chose one follows it, and Telegram agrees
  // (a screen that never chose a language stays in English, whatever was saved on the piano)
  if (o.settings && o.settings.lang && o.settings.lang !== LANG && store('pianoLang')) { LANG = o.settings.lang; store('pianoLang', LANG); applyLang(); prevMsg = ''; paint(state); showUpdate(false); }
  $('sStreak').textContent = st.streak; $('sMin').textContent = st.week_minutes; $('sPieces').textContent = st.week_pieces;
  $('sScore').textContent = st.last_score == null ? '–' : st.last_score + '%';
  // what piano_learner.py learned: how much each skill is already the player's own, and the level from them
  const sk = (o.learner && o.learner.skills) || {};
  LEVEL_NOW = (o.learner && o.learner.level) || '';
  $('sSkills').hidden = !Object.keys(sk).length;
  $('sSkills').innerHTML = SKILL_ORDER.filter(k => k in sk).map(k => '<span><b>' + Math.round(sk[k] * 100) + '%</b> ' + t(SKILL_NAME[k]) + '</span>').join('');
  const songs = o.songs.filter(s => s.total > 0);
  // today's song: the one with the most parts due for review; else a song in progress,
  // the most recent first; else the first song not started yet
  const due = songs.filter(s => s.due > 0).sort((a, b) => b.due - a.due || (b.last || 0) - (a.last || 0))[0];
  const going = songs.filter(s => s.last && s.learned < s.total).sort((a, b) => b.last - a.last)[0];
  // a song not started yet: one at the player's level first
  const fresh = songs.filter(s => !s.last && s.total);
  const cur = due || going || fresh.find(s => s.level === LEVEL_NOW) || fresh[0] || songs[0];
  if (cur) {
    const pct = cur.total ? Math.round(100 * cur.learned / cur.total) : 0;
    $('todaySong').textContent = nice(cur.name); $('todayPct').textContent = pct + '%'; ring($('todayRing'), pct);
    $('todayHead').textContent = t(cur.last ? 'Today' : 'Your first lesson');
    // one short line: where the song stands, what today holds, and how long lessons of it usually take
    const bits = [cur.learned >= cur.total ? t('The whole song is learned')
      : cur.learned ? t('{n} of {t} parts learned', { n: cur.learned, t: cur.total }) : tn(cur.total, '{n} short part', '{n} short parts')];
    if (cur.due) bits.push(tn(cur.due, '{n} part not steady yet', '{n} parts not steady yet'));
    if (cur.new_next) bits.push(tn(cur.new_next, '{n} new part', '{n} new parts'));
    const secs = (o.lesson_secs || {})[cur.name];
    if (secs) bits.push(tn(Math.max(1, Math.round(secs / 60)), 'about {n} minute', 'about {n} minutes'));
    $('todayText').textContent = bits.join(' · ');
    $('todayText').title = todayPlan(cur);
    $('todayGo').textContent = t(cur.learned ? 'Continue {song}' : 'Start {song}', { song: nice(cur.name) });
    $('todayGo').onclick = () => startLesson(cur.name);
  }
  // the level filter: by the level worked out from each song (its melody and its length in parts); only levels
  // that have songs get a button, and a filter whose songs are gone falls back to all
  const lvs = ['beginner', 'intermediate', 'advanced'].filter(l => songs.some(s => s.level === l));
  if (LV_FILTER !== 'all' && !lvs.includes(LV_FILTER)) LV_FILTER = 'all';
  // a song you added that has no lesson here (too wide for the 13 keys) is kept in the folder: listed last with the
  // reason, to listen to or delete. It was saved and never shown, so it looked as if it was not added
  const kept = o.songs.filter(s => !s.total && s.problem && !s.system);
  const lf = $('lvFilter'); lf.hidden = lvs.length < 2; lf.innerHTML = '';
  ['all'].concat(lvs).forEach(l => {
    const b = document.createElement('button'); b.className = l === LV_FILTER ? 'on' : '';
    b.textContent = t(l === 'all' ? 'All' : LEVEL_NAME[l]);
    const n = document.createElement('small'); n.textContent = l === 'all' ? songs.length + kept.length : songs.filter(s => s.level === l).length;
    b.append(n); b.onclick = () => { LV_FILTER = l; store('pianoLvFilter', l); loadOverview(); };
    lf.append(b);
  });
  const list = $('songList'); list.innerHTML = '';
  const shown = songs.filter(s => LV_FILTER === 'all' || s.level === LV_FILTER).concat(LV_FILTER === 'all' ? kept : []);
  if (!shown.length) { list.innerHTML = '<div class="empty"></div>'; list.firstChild.textContent = t('No songs yet. Upload a MIDI file, or find one in the free archives.'); }
  shown.forEach(s => {
    const pct = s.total ? Math.round(100 * s.learned / s.total) : 0;
    const c = document.createElement('div'); c.className = 'songrow';
    c.innerHTML = '<div><div class="nm"></div><div class="meta"></div><div class="tags"></div></div><div class="acts lead"></div><div class="bar7"><i></i><span class="knob"></span><span class="tm"><b></b><b></b></span></div><div class="acts tail"></div>';
    c.dataset.song = s.name; c.dataset.secs = s.secs || 0; c.dataset.pct = pct;
    const nm = c.querySelector('.nm'); nm.textContent = nice(s.name);
    if (s.band) nm.insertAdjacentHTML('beforeend', IC.band.replace('class="ic"', 'class="ic" aria-label="' + t('With a band') + '"'));
    c.querySelector('.bar7 i').style.width = pct + '%';
    c.querySelector('.bar7').title = pct + '%';
    const meta = c.querySelector('.meta');
    if (!s.total) { meta.append(s.problem); c.querySelector('.bar7').style.visibility = 'hidden'; }
    else if (pct === 100) { const d = document.createElement('span'); d.className = 'done'; d.textContent = t('Learned'); meta.append(d); }
    else meta.append(s.learned ? t('{n} of {t} parts', { n: s.learned, t: s.total }) : (s.last ? '' : t('Not started · ')) + tn(s.total, '{n} part', '{n} parts'));
    if (s.total) meta.append(' · ');
    if (!s.total) ;
    else if (s.due) { const d = document.createElement('span'); d.className = 'due'; d.textContent = tn(s.due, '{n} part not steady yet', '{n} parts not steady yet'); meta.append(d); }
    else meta.append(s.last ? t('Practiced {ago}', { ago: ago(s.last) }) : t('Tap Lesson to start'));
    const tags = c.querySelector('.tags');
    const tag = (txt, cls) => { const g = document.createElement('span'); g.className = 'tg' + (cls ? ' ' + cls : ''); g.textContent = txt; tags.append(g); };
    tag(t(s.system ? 'System' : 'Uploaded'), s.system ? '' : 'up');                     // where the song came from
    if (LEVEL_NAME[s.level] && s.level !== 'auto') tag(t(LEVEL_NAME[s.level]));         // the song's level, from its melody
    // where a downloaded song came from, and under which license: the license asks for it
    if (s.credit && s.credit.source) {
      const page = /^https?:[/][/]/.test(s.credit.page || '') ? s.credit.page : '';
      const cr = document.createElement(page ? 'a' : 'span'); cr.className = 'credit';
      if (page) { cr.href = page; cr.target = '_blank'; cr.rel = 'noopener'; }
      cr.textContent = s.credit.source + (s.credit.license ? ' · ' + s.credit.license : '');
      const author = (s.credit.author || '').replace(/<[^>]*>/g, '').trim();
      cr.title = (author ? t('By {author}', { author }) + ' · ' : '') + t('Source and license of the file');
      tags.append(cr);
    }
    const lead = c.querySelector('.lead'), tail = c.querySelector('.tail');
    const ib = (html, title) => { const b = document.createElement('button'); b.className = 'ib'; b.innerHTML = html; b.title = title; return b; };
    const hear = ib(IC.play, t('Listen to the song')); hear.dataset.listen = s.name; lead.append(hear);
    const len = document.createElement('span'); len.className = 'len'; len.textContent = s.secs ? mmss(s.secs) : ''; lead.append(len);
    if (s.learned || s.last) {
      const rs = ib(IC.again, t('Start this song over'));
      rs.onclick = async () => {
        if (!confirm(t('Start {song} over? Its learned parts, review schedule and lessons in the history are cleared. Recordings stay.', { song: nice(s.name) }))) return;
        const r = await post('/progress/reset', { song: s.name });
        if (r.status === 204) { toast(t('{song} starts over', { song: nice(s.name) })); loadOverview(); }
        else if (r.status === 409) toast(t('Not during a lesson'), 'warn');
      };
      tail.append(rs);
    }
    if (!s.system) {                               // only a song you added can be removed
      const del = ib(IC.trash, t('Delete this song'));
      del.onclick = async () => {
        if (!confirm(t('Delete {song}? The file and its progress are removed.', { song: nice(s.name) }))) return;
        const r = await post('/songs/delete', { name: s.name });
        if (r.ok) { toast(t('{song} deleted', { song: nice(s.name) })); loadOverview(); }
        else if (r.status === 409) toast(t('Not during a lesson'), 'warn');
      };
      tail.append(del);
    }
    const goBtn = document.createElement("button"); goBtn.className = "btn ghost"; goBtn.textContent = t("Lesson");
    goBtn.title = t(!s.learned ? 'Start lesson' : s.due ? 'Review now' : s.new_next ? 'Continue' : 'Practice')
      + (s.states.settling || s.states.steady ? t(' · {a} settling, {b} steady', { a: s.states.settling, b: s.states.steady }) : '')
      + (s.score != null ? t(' · last full run {s}%', { s: s.score }) : '');
    goBtn.onclick = () => startLesson(s.name);
    if (s.total) tail.append(goBtn);
    list.appendChild(c);
  });
  paintListen();
  const hist = $('histList'); hist.innerHTML = '';
  // a line of details: each piece isolated (a date, a time, a length), joined by ·
  const parts = (el, bits) => { el.textContent = ''; bits.forEach((x, i) => { if (i) el.append(' · '); const d = document.createElement('bdi'); d.textContent = x; el.append(d); }); };
  const recs = $('recList'); recs.innerHTML = '';
  if (!o.recordings.length) { recs.innerHTML = '<div class="empty"></div>'; recs.firstChild.textContent = t('No recordings yet. Every lesson is recorded from its first key.'); }
  pages(recs, o.recordings, 'rec', r => {
    const it = document.createElement('div'); it.className = 'item';
    it.innerHTML = '<div class="grow"><b></b><small></small></div><a class="midi" data-save="lesson.mid" download>MIDI</a><button class="play ib">' + IC.play + '</button><button class="del ib">' + IC.trash + '</button>';
    it.querySelector('.midi').title = t('Download the MIDI file'); it.querySelector('.play').title = t('Replay on the screen and the keyboard');
    it.querySelector('.del').title = t('Delete this recording');
    it.querySelector('b').textContent = nice(r.song);
    parts(it.querySelector('small'), [dayTime(r.start), fmt(r.length)]);
    it.querySelector('.play').onclick = () => startReplay(r.id);
    it.querySelector('a').href = '/recordings/' + r.id + '.mid';
    it.querySelector('.del').onclick = async () => {
      if (!confirm(t('Delete the recording of {song} from {date}?', { song: nice(r.song), date: new Date(r.start * 1000).toLocaleString(loc()) }))) return;
      const res = await post('/recordings/delete', { id: r.id });
      if (res.status === 204) { toast(t('Recording deleted')); loadOverview(); }
    };
    recs.appendChild(it);
  });
  const lessons = o.history || [];
  if (!lessons.length) { hist.innerHTML = '<div class="empty"></div>'; hist.firstChild.textContent = t('Your lessons will show up here.'); }
  lessons.forEach(h => {
    const it = document.createElement('div'); it.className = 'item';
    it.innerHTML = '<div class="grow"><b></b><small></small></div>';
    it.querySelector('b').textContent = nice(h.song);
    const bits = [cap(ago(h.start)), t('{n} min', { n: Math.max(1, Math.round((h.secs || 0) / 60)) })];
    if (h.score != null) bits.push(h.score + '%');
    if (h.stopped) bits.push(t('stopped'));
    parts(it.querySelector('small'), bits);
    hist.appendChild(it);
  });
  // ---- what the new pages show of the overview ----
  if (o.city && (o.city.lat !== SKY_CITY.lat || o.city.lon !== SKY_CITY.lon) && Date.now() - lookTouched > 8000) { SKY_CITY = o.city; SKY = null; scenePaint(); }
  // today's song on the home page and on the lesson page: its parts as beads, and a button to hear it first
  const beads = (box, s) => {
    box.innerHTML = '';
    if (!s || !s.total) return;
    const n = Math.min(s.total, 40);
    for (let i = 0; i < n; i++) {
      const b = document.createElement('i');
      b.className = i < s.learned ? 'd' : i < s.learned + (s.new_next || 0) ? 'n' : '';
      box.appendChild(b);
    }
  };
  beads($('todayBeads'), cur);
  beads($('lessonBeads'), cur);
  $('todayListen').hidden = $('lessonListen').hidden = !cur;
  if (cur) {
    $('todayListen').dataset.listen = $('lessonListen').dataset.listen = cur.name;
    $('lessonSong').textContent = nice(cur.name);
    $('lessonText').textContent = $('todayText').textContent;
    $('lessonGo').textContent = $('todayGo').textContent;
    $('lessonGo').onclick = () => startLesson(cur.name);
  } else {
    $('lessonSong').textContent = t('No songs yet');
    $('lessonText').textContent = t('Upload a MIDI file, or find one in the free archives.');
    $('lessonGo').onclick = () => go('songs');
  }
  // the lessons of today, on the home page
  const tl = $('todayList'); tl.innerHTML = '';
  const today = (o.history || []).filter(h => new Date(h.start * 1000).toDateString() === new Date().toDateString());
  if (!today.length) { tl.innerHTML = '<div class="empty"></div>'; tl.firstChild.textContent = t('No lesson yet today.'); }
  else {
    const tb = document.createElement('table');
    today.forEach(h => {
      const tr = document.createElement('tr'), a = document.createElement('td'), b = document.createElement('td');
      a.className = 'det'; a.textContent = new Date(h.start * 1000).toLocaleTimeString(loc() || [], { hour: '2-digit', minute: '2-digit' });
      const bits = [nice(h.song), t('{n} min', { n: Math.max(1, Math.round((h.secs || 0) / 60)) })];
      if (h.score != null) bits.push(h.score + '%');
      if (h.stopped) bits.push(t('stopped'));
      // the song's name kept apart from the line's direction (U+2068, U+2069): after a Latin name in a Hebrew line
      // the minutes' number stood beside the name, far from its word
      b.textContent = '\\u2068' + bits[0] + '\\u2069 · ' + bits.slice(1).join(' · ');
      tr.append(a, b); tb.appendChild(tr);
    });
    tl.appendChild(tb);
  }
  // progress: the numbers, larger
  $('pStreak').textContent = st.streak; $('pMin').textContent = st.week_minutes; $('pPieces').textContent = st.week_pieces;
  $('pMinD').textContent = st.last_score == null ? '' : t('last full run {s}%', { s: st.last_score });
  const learnedAll = songs.reduce((a, s) => a + (s.learned || 0), 0);
  $('pPiecesD').textContent = tn(learnedAll, '{n} part learned in all', '{n} parts learned in all');
  const ps = $('pSkills'); ps.innerHTML = '';
  const skk = SKILL_ORDER.filter(k => k in sk);
  if (!skk.length) { const e = document.createElement('span'); e.className = 'det'; e.textContent = t('After the first lessons'); ps.append(e); }
  skk.forEach(k => { const a = document.createElement('span'), b = document.createElement('b'); a.textContent = cap(t(SKILL_NAME[k])); b.textContent = Math.round(sk[k] * 100) + '%'; ps.append(a, b); });
  // the smart home: the melody shortcuts, and what an add-on shows there
  const sc = $('scList'); sc.innerHTML = '';
  const cuts = o.shortcuts || [];
  if (!cuts.length) { sc.innerHTML = '<div class="empty"></div>'; sc.firstChild.textContent = t('No melody shortcuts yet.'); }
  else {
    const tb = document.createElement('table');
    cuts.forEach(x => {
      const tr = document.createElement('tr'), a = document.createElement('td'), b = document.createElement('td');
      b.textContent = x.name; a.dir = 'ltr'; a.style.textAlign = LANG === 'he' ? 'left' : 'right';
      x.notes.slice(0, 12).forEach(m => { const k = document.createElement('span'); k.className = 'key'; k.textContent = NAME[pc(m)] + (Math.floor(m / 12) - 1); a.append(k, ' '); });
      tr.append(b, a); tb.appendChild(tr);
    });
    sc.appendChild(tb);
  }
/*addon:paint*/
  if (page === 'settings') paintSettings();
  else { const kv = $('smKbd'); if (kv) kv.textContent = kbRange(); }
  refreshCode().then(() => { const cv = $('smCodeV'); if (cv) cv.textContent = t($('setCode').classList.contains('on') ? 'Asks for a code' : 'Open to the network'); }).catch(() => {});
  paintListen(); paintSkyWeek();
}
// ---------- a long list is read in numbered pages, not by scrolling ----------
const LIST_PAGE = 8;
const pageNo = {};                                   // the page each list is left on, while the screen is open
function pages(box, items, key, draw) {
  if (!items.length) return;                         // an empty list keeps the line that says so
  const last = Math.ceil(items.length / LIST_PAGE);
  const show = () => {
    const p = pageNo[key] = Math.min(Math.max(pageNo[key] || 1, 1), last);
    box.innerHTML = '';
    items.slice((p - 1) * LIST_PAGE, p * LIST_PAGE).forEach(draw);
    if (last < 2) return;                            // one page needs no numbers
    const nav = document.createElement('div'); nav.className = 'pager';
    const btn = (label, to, cur) => {
      const b = document.createElement('button');
      b.textContent = label;
      if (cur) b.className = 'on';
      if (to == null) b.disabled = true;
      else { b.title = t('Page {n}', { n: to }); b.onclick = () => { pageNo[key] = to; show(); }; }
      nav.appendChild(b);
    };
    btn(LANG === 'he' ? '›' : '‹', p > 1 ? p - 1 : null);
    let shown = 0;                                   // the first, the last, and the ones around the page being read
    for (let i = 1; i <= last; i++) {
      if (i !== 1 && i !== last && Math.abs(i - p) > 1) continue;
      if (shown && i > shown + 1) {
        const g = document.createElement('span'); g.className = 'gap'; g.textContent = '…'; nav.appendChild(g);
      }
      btn(String(i), i === p ? null : i, i === p);
      shown = i;
    }
    btn(LANG === 'he' ? '‹' : '›', p < last ? p + 1 : null);
    box.appendChild(nav);
  };
  show();
}
const cap = s => s ? s[0].toUpperCase() + s.slice(1) : s;
// "Today 18:40", "Yesterday 21:05", else the weekday within a week, else the date
function dayTime(ts) {
  const d = new Date(ts * 1000), now = new Date();
  const hm = d.toLocaleTimeString(loc() || [], { hour: '2-digit', minute: '2-digit' });
  const days = Math.round((new Date(now.toDateString()) - new Date(d.toDateString())) / 86400000);
  const day = days === 0 ? t('Today') : days === 1 ? t('Yesterday') : days < 7 ? d.toLocaleDateString(loc() || [], { weekday: 'long' }) : d.toLocaleDateString(loc());
  return day + ' ' + hm;
}

// ---------- adding songs: a file from this device, or a search in the online archive ----------
async function uploadFiles(files) {
  for (const f of files) {
    if (f.size > 4 * 1024 * 1024) { toast(t('{name} is too big for a MIDI file', { name: f.name }), 'warn'); continue; }
    const r = await fetch('/songs/upload', { method: 'POST', headers: { 'X-Filename': encodeURIComponent(f.name) },
                                             body: await f.arrayBuffer() }).catch(() => null);
    showAdded(r);
  }
  loadOverview();
}
async function showAdded(r) {
  if (!r) return toast(t('The computer with the keyboard did not answer'), 'warn');
  const j = await r.json().catch(() => ({}));
  if (j.ok) toast(t('Added {name}: {n} parts to learn', { name: nice(j.name), n: j.parts }), 'good');
  else if (j.wide) toast(t('{name} is saved in your songs, to listen to.', { name: nice(j.name) }) + ' ' + j.why, 'warn');   // kept: it read as a failure
  else toast((j.why || t('The file was not added')) + (j.name ? ' (' + j.name + ')' : ''), 'warn');
}
$('upload').onchange = e => { uploadFiles([...e.target.files]); e.target.value = ''; };
const drop = $('drop');
['dragenter', 'dragover'].forEach(t => drop.addEventListener(t, e => { e.preventDefault(); drop.classList.add('over'); }));
['dragleave', 'drop'].forEach(t => drop.addEventListener(t, e => { e.preventDefault(); drop.classList.remove('over'); }));
drop.addEventListener('drop', e => uploadFiles([...e.dataTransfer.files]));
async function search() {
  const q = $('q').value.trim(); if (!q) return;
  const box = $('qRes'); box.innerHTML = '<div class="empty"></div>'; box.firstChild.textContent = t('Searching…');
  let j;
  try { j = await getJSON('/api/search?q=' + encodeURIComponent(q)); if (!j) return; lastSearch = j.search || ''; }
  catch (e) { box.innerHTML = '<div class="empty"></div>'; box.firstChild.textContent = t('The search did not answer'); return; }
  box.innerHTML = '';
  if (j.error || !j.results.length) {
    box.innerHTML = '<div class="empty"></div>';
    box.firstChild.textContent = j.error || (t('Nothing found') + (j.missing && j.missing.length ? t('. Is "{w}" spelled right?', { w: j.missing.join(', ') }) : ''));
    return;
  }
  hits = j.results; added = new Set(); showHits(0);
}
// a result heard first: fetched into memory on the piano, its first 30 seconds, never saved
let hitOn = null;
function hitListen(b, h) {
  const paintB = () => { const on = hitOn === h.id; b.innerHTML = on ? IC.stop : IC.play; b.classList.toggle('on', on); b.title = t(on ? 'Stop' : 'Listen first'); };
  paintB();
  b.onclick = async () => {
    if (hitOn === h.id) { hitOn = null; post('/songs/preview/stop').catch(() => {}); stopHere(); paintB(); return; }
    b.disabled = true;
    if (soundOn) wake();                        // heard on this screen too when its sound is on (playHere)
    const r = await post('/songs/preview', { id: h.id, search: lastSearch, notes: soundOn });
    b.disabled = false;
    if (r.ok) { hitOn = h.id; document.querySelectorAll('#qRes .ib.on').forEach(x => { x.classList.remove('on'); x.innerHTML = IC.play; }); paintB();
      clearTimeout(hitListen._t); hitListen._t = setTimeout(() => { if (hitOn === h.id) { hitOn = null; paintB(); } }, 30000);
      stopHere();
      const o = soundOn ? await r.json().catch(() => null) : null;
      if (o && o.notes && o.notes.length) {
        if (voice === 'grand' && samplesLoading) await samplesLoading;
        if (hitOn === h.id) playHere('found:' + h.id, o.notes);
      }
    }
    else if (r.status === 409) toast(t('Not during a lesson'), 'warn');
    else if (r.status !== 401) { const j = await r.json().catch(() => ({})); toast(j.why || t('The song could not be played'), 'warn'); }
  };
}
// the results, 10 to a page, with page numbers under them like any search site
const PER_PAGE = 10;
let hits = [], added = new Set();
function showHits(page) {
  const box = $('qRes'); box.innerHTML = '';
  const pages = Math.ceil(hits.length / PER_PAGE);
  const head = document.createElement('div'); head.className = 'hitcount';
  head.textContent = t('{n} results', { n: hits.length }) + (pages > 1 ? ' · ' + t('page {p} of {n}', { p: page + 1, n: pages }) : '');
  box.appendChild(head);
  hits.slice(page * PER_PAGE, (page + 1) * PER_PAGE).forEach(h => {
    const row = document.createElement('div'); row.className = 'hit';
    row.innerHTML = '<span><b></b><small></small></span><button class="ib"></button><button class="btn gold"></button>';
    hitListen(row.querySelector('.ib'), h);
    row.querySelector('b').textContent = h.name;
    row.querySelector('small').textContent = h.source + (h.license ? ' · ' + h.license : '');
    const btn = row.querySelector('.btn');
    btn.textContent = added.has(h.id) ? '✓' : t('Add'); btn.disabled = added.has(h.id);
    btn.onclick = async () => {
      btn.disabled = true; btn.textContent = '…';
      const r = await post('/songs/fetch', { id: h.id, search: lastSearch });
      if (r.status !== 401) { await showAdded(r); btn.textContent = '✓'; added.add(h.id); loadOverview(); }
      else { btn.disabled = false; btn.textContent = t('Add'); }
    };
    box.appendChild(row);
  });
  if (pages < 2) return;
  const nav = document.createElement('div'); nav.className = 'pager';
  const btn = (label, p, on) => {
    const b = document.createElement('button'); b.textContent = label; b.disabled = p < 0 || p >= pages;
    if (on) b.className = 'on';
    b.onclick = () => { showHits(p); const top = $('drop').getBoundingClientRect().top; if (top < 80) scrollBy({ top: top - 80, behavior: 'smooth' }); };
    nav.appendChild(b);
  };
  btn(LANG === 'he' ? '›' : '‹', page - 1);
  for (let p = 0; p < pages; p++) btn(String(p + 1), p, p === page);
  btn(LANG === 'he' ? '‹' : '›', page + 1);
  box.appendChild(nav);
}
$('qGo').onclick = search;
$('q').addEventListener('keydown', e => { if (e.key === 'Enter') search(); });

// ---------- version, updates and backup (footer) ----------
// the updater writes its state in English: the known sentences are shown in the language
function updMsg(m) {
  for (const k of ['Downloading {x}', 'Installing {x}', 'The download of {x} failed', 'The installer stopped. Details: {x}',
                   'No valid version to install', 'The download was damaged', 'The release has no installer']) {
    const re = new RegExp('^' + k.replace(/[.]/g, '[.]').replace('{x}', '(.+)') + '$'), got = (m || '').match(re);
    if (got) return t(k, { x: got[1] || '' });
  }
  return m;
}
async function showUpdate(force) {
  let u; try { u = await getJSON('/api/update' + (force ? '?force' : ''), { cache: 'no-store' }); } catch (e) { return; }
  if (!u) return;
  { const p = String(u.version).split('.');   // the footer shows 1.0, not 1.0.0: a trailing zero patch is dropped
    VER_TEXT = (p.length === 3 && p[2] === '0') ? p[0] + '.' + p[1] : u.version; paintVersion(); }
  if ($('aboutVer')) $('aboutVer').textContent = VER_TEXT;
  // updates are checked in one place, Settings > System; its summary line says when a version waits
  if ($('vSys')) $('vSys').textContent = 'Armonico ' + VER_TEXT + (u.available ? t(' · {v} is ready', { v: u.latest }) : '');
  ['setUpdState'].forEach(id => {
    const st = $(id); if (!st) return;                 // the footer version line may have been rewritten in edit mode
    st.textContent = '';
    if (u.status && u.status.state === 'running') { st.textContent = '· ' + updMsg(u.status.message) + '…'; return; }
    if (u.status && u.status.state === 'failed') st.textContent = t('· last update failed: {m}', { m: updMsg(u.status.message) });
    if (u.available) {
      const b = document.createElement('a'); b.href = '#'; b.textContent = t(' · Install {v}', { v: u.latest });
      b.onclick = async ev => { ev.preventDefault();
        const ask = u.via === 'app'          // Armonico for Windows: the program itself is replaced and restarts
          ? 'Install version {v}? Armonico closes, updates itself and opens again. Settings, songs and progress stay.'
          : 'Install version {v}? The keyboard is unavailable for a minute or two, and settings, songs and progress stay.';
        if (!confirm(t(ask, { v: u.latest }))) return;
        const r = await post('/update', {}); const j = await r.json().catch(() => ({}));
        if (r.status === 202) { toast(t('Updating to {v}…', { v: j.version })); setTimeout(() => showUpdate(false), 4000); } else toast(j.why || t('Not now'), 'warn'); };
      st.appendChild(b);
    } else if (force) st.textContent = u.error ? '· ' + u.error : t('· this is the newest version');
  });
  if (u.status && u.status.state === 'running') setTimeout(() => showUpdate(false), 4000);
}
$('setUpd').onclick = () => showUpdate(true);
showUpdate(false);

{ const yr = $('year'); if (yr) yr.textContent = new Date().getFullYear(); }


// ======================================================================================================
// The new screen: seven pages from the menu on top, in the language of the Armonico Pi's
// screens. Everything above this line is the lesson screen as it was; what is below draws the pages, the
// scene of the hour, her (on her balcony at home, in her room in a lesson), and the keyboard settings.
// ======================================================================================================

// ---------- pages: one at a time, from the menu. The address keeps the page, so back and forward work ----------
// ---------- the house, for the smart home page: Home Assistant's states, read every 20 s while the page is open ----------
const HIC = {
  light: '<path d="M9 18h6M10 21h4M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.2 1 2.1h5c0-.9.4-1.6 1-2.1A6 6 0 0 0 12 3z"/>',
  climate: '<path d="M12 3v18M4.2 7.5l15.6 9M4.2 16.5l15.6-9"/>',
  temp: '<path d="M14 14.8V5a2 2 0 0 0-4 0v9.8a4 4 0 1 0 4 0z"/>',
  tv: '<rect x="3" y="5" width="18" height="12" rx="2"/><path d="M8 20h8"/>',
  recent: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>'
};
function homeTile(kind, name, val, det, on) {
  const b = document.createElement('div'); b.className = 'pane tile htile' + (on ? ' hon' : '');
  b.innerHTML = '<span class="hic"><svg class="ic" viewBox="0 0 24 24" aria-hidden="true">' + HIC[kind] + '</svg></span>';
  const l = document.createElement('div'); l.className = 'lbl'; l.textContent = name;
  const v = document.createElement('div'); v.className = 'val'; v.textContent = val; v.dir = 'auto';
  b.append(l, v);
  if (det) { const d = document.createElement('div'); d.className = 'det'; d.textContent = det; d.dir = 'auto'; b.append(d); }
  return b;
}
const HA_STATE = { on: 'On', off: 'Off', playing: 'Playing', paused: 'Paused', idle: 'Idle', standby: 'Standby', cool: 'Cooling', heat: 'Heating',
  heat_cool: 'Auto', auto: 'Auto', dry: 'Dry', fan_only: 'Fan', open: 'Open', closed: 'Closed', locked: 'Locked', unlocked: 'Unlocked' };
const haState = v => t(HA_STATE[v] || v);
let homeT = null;
async function homeLoad() {
  clearTimeout(homeT);
  if (page !== 'smart') return;
  homeT = setTimeout(homeLoad, 20000);
  let d;
  try { const r = await fetch('/api/home', { cache: 'no-store' }); d = r.ok ? await r.json() : null; } catch (e) { d = null; }
  const box = $('houseTiles'), note = $('houseNote'), noteT = $('houseNoteText');
  box.textContent = '';
  if (!d || !d.connected) {
    note.hidden = false;
    noteT.textContent = d && d.error === 'token' ? t('Home Assistant refused the kept token. Connect it again from the installer or the device.')
      : d && d.error === 'away' ? t('Home Assistant did not answer. The house shows here again when it does.')
      : t('With Home Assistant connected and its token kept, the house shows here: the lights, the air conditioner, the temperature and the TV.');
    return;
  }
  note.hidden = true;
  if (d.lights) box.append(homeTile('light', t('Lights'), d.lights.on.length ? t('{n} on', { n: d.lights.on.length }) : t('All off'),
    d.lights.on.slice(0, 3).join(', ') || t('{n} lights', { n: d.lights.count }), d.lights.on.length > 0));
  if (d.climate) box.append(homeTile('climate', d.climate.name, haState(d.climate.state),
    [d.climate.now != null ? t('Now {v}°', { v: d.climate.now }) : '', d.climate.target != null ? t('Set to {v}°', { v: d.climate.target }) : ''].filter(Boolean).join(' · '), d.climate.state !== 'off'));
  (d.temps || []).slice(0, 2).forEach(x => box.append(homeTile('temp', x.name, x.value + ' ' + x.unit, '', false)));
  if (d.tv) box.append(homeTile('tv', d.tv.name, haState(d.tv.state), d.tv.title, d.tv.state === 'playing' || d.tv.state === 'on'));
  if ((d.recent || []).length) {
    const r = homeTile('recent', t('Lately'), d.recent[0].name, '', false);
    const ul = document.createElement('ul'); ul.className = 'hrecent';
    d.recent.forEach(x => { const li = document.createElement('li');
      const at = x.at ? new Date(x.at) : null;
      // each part isolated, so a name in another language keeps the line in the page's order
      [x.name, haState(x.state), at && !isNaN(at) ? at.toLocaleTimeString(LANG === 'he' ? 'he-IL' : 'en-GB', { hour: '2-digit', minute: '2-digit' }) : '']
        .filter(Boolean).forEach((v, i) => { if (i) li.append(' · '); const p = document.createElement('bdi'); p.textContent = v; li.append(p); });
      ul.append(li); });
    r.querySelector('.val').remove(); r.append(ul); box.append(r);
  }
  if (!box.children.length) { note.hidden = false; noteT.textContent = t('Home Assistant is connected, and has no lights, air conditioner, temperature or TV to show.'); }
}
document.addEventListener('visibilitychange', () => { if (!document.hidden) homeLoad(); });
const PAGES = ['home', 'lesson', 'play', 'songs', 'progress', 'smart', 'about', 'settings'];
let page = '', pageBefore = 'home';
function go(p, push) {
  if (!PAGES.includes(p)) p = 'home';
  if (p === page) return;
  if (page && page !== 'settings') pageBefore = page;
  page = p;
  document.querySelectorAll('.page').forEach(x => x.classList.toggle('on', x.id === 'p-' + p));
  document.querySelectorAll('#nav a').forEach(a => a.classList.toggle('on', a.dataset.go === p));
  $('setBtn').classList.toggle('on', p === 'settings');
  // on a phone the row of pages is wider than the screen: the one that is open is brought into view
  const nv = $('nav'), at = nv.querySelector('a.on');
  if (at && nv.scrollWidth > nv.clientWidth) nv.scrollLeft += (at.getBoundingClientRect().left + at.getBoundingClientRect().right - nv.getBoundingClientRect().left - nv.getBoundingClientRect().right) / 2;
  if (push !== false && location.hash !== '#' + p) history.pushState(null, '', '/#' + p);
  placeKb();
  scrollTo({ top: 0 });
  layout();                                     // each page fills a tall window by its own height
  if (p === 'settings') { paintSettings(); refreshCode(); kbLoad(); }
  if (p === 'smart') homeLoad();
  girlsWake();
}
function routeNow() {
  const h = location.hash.slice(1);
  go(location.pathname === '/about' ? 'about' : PAGES.includes(h) ? h : 'home', false);
}
addEventListener('popstate', routeNow);
document.addEventListener('click', e => {
  const g = e.target.closest('[data-go]');
  if (!g || editOn) return;
  e.preventDefault();
  go(g.dataset.go);
  if (g.dataset.open && $(g.dataset.open)) { $(g.dataset.open).open = true; $(g.dataset.open).scrollIntoView({ block: 'nearest' }); }
});
// the keyboard is one: it moves to the page that shows it (home, a lesson, free play)
function placeKb() {
  const slot = document.querySelector('#p-' + page + ' .kbslot'), fr = kbwrap.parentNode;
  if (slot && fr.parentNode !== slot) { fr.parentNode.classList.remove('two'); slot.appendChild(fr); }
  if (slot && extBox && extBox.parentNode !== slot) slot.appendChild(extBox);
  requestAnimationFrame(() => layout());
}

// ---------- the clock on the home page ----------
function clockTick() {
  const d = new Date();
  $('clockT').textContent = d.toLocaleTimeString(loc() || [], { hour: '2-digit', minute: '2-digit' });
  $('clockD').textContent = d.toLocaleDateString(loc() || [], { weekday: 'long', day: 'numeric', month: 'long' });
}
clockTick(); setInterval(clockTick, 1000);

// messages of the engine are written for Telegram too, with a sign in front: the screen shows the words alone
const noEmoji = s => String(s || '').replace(/[\\u{1F000}-\\u{1FAFF}\\u{2600}-\\u{27BF}\\u{2B00}-\\u{2BFF}\\u{23E9}-\\u{23FA}]️?\\s*/gu, '').trim();

// ---------- the hour: the Sun's height from the clock, as the device has it with no city chosen (anime.sun_now) ----------
const MORNING = [[-90, 'bg_08'], [-14, 'bg_08'], [-7, 'bg_06'], [-2, 'bg_05'], [6, 'bg_02'], [12, 'bg_02'], [24, 'bg_03'], [90, 'bg_03']];
const EVENING = [[-90, 'bg_08'], [-14, 'bg_08'], [-7, 'bg_06'], [-1, 'bg_05'], [5, 'bg_04'], [10, 'bg_04'], [20, 'bg_03'], [90, 'bg_03']];
const easeIO = u => { u = Math.max(0, Math.min(1, u)); return u * u * (3 - 2 * u); };
// the Sun over the city of the sky theme, as the device's anime follows it: sunrise and sunset move with the
// season and the place. Until then the rooftops followed the clock, as if every day ran from 6 to 18. The clock stays
// the fallback, before the sky code below is ready
let sunMemo = null;
function sunNow(d) {
  d = d || new Date();
  try {
    const ms = d.getTime();
    if (!sunMemo || Math.abs(ms - sunMemo.ms) > 30000 || sunMemo.city !== SKY_CITY) {
      const J = ms / 86400000 + 2440587.5, dd = J - 2451545, T = dd / 36525, c = SKY_CITY;
      const eps = 23.439291 - 0.0130042 * T, lst = wrap360(280.46061837 + 360.98564736629 * dd + c.lon);
      const M = (357.52911 + 35999.05029 * T) * RAD;
      const lam = wrap360(280.46646 + 36000.76983 * T + (1.914602 - 0.004817 * T) * Math.sin(M) + 0.019993 * Math.sin(2 * M));
      const [az, alt] = eqToHz(...eclToEq(lam, 0, eps), c.lat, lst);
      sunMemo = { ms, city: SKY_CITY, v: [alt, az < 180] };
    }
    return sunMemo.v;
  } catch (e) {
    const h = d.getHours() + d.getMinutes() / 60 + d.getSeconds() / 3600;
    return [60 * Math.sin(Math.PI * (h - 6) / 12), h < 12];
  }
}
function skyMix(alt, morning) {
  const keys = morning ? MORNING : EVENING;
  for (let i = 0; i < keys.length - 1; i++) {
    const [a0, p0] = keys[i], [a1, p1] = keys[i + 1];
    if (a0 <= alt && alt <= a1) {
      if (p0 === p1) return [[p0, 1]];
      const w = easeIO((alt - a0) / (a1 - a0));
      return [[p0, 1 - w], [p1, w]];
    }
  }
  return [[alt > 0 ? keys[keys.length - 1][1] : keys[0][1], 1]];
}
function period(alt, morning) {
  if (alt < -6 || (morning && alt < -1)) return 'night';
  if (!morning && alt < 10) return 'evening';
  return 'day';
}

// ---------- the scene behind every page: her rooftops of the hour, two of them blending; or the night sky ----------
var sceneReady = false;
const ART = '/art/anime/';
function logoPaint() {
  const dark = document.documentElement.dataset.theme === 'classic' || document.documentElement.dataset.dusk === 'dark';
  $('logoImg').src = '/art/logos/' + (dark ? 'armonico-logo-dark.png' : 'armonico-logo-light.svg');
  ['aboutIcon', 'aboutIcon2'].forEach(id => { const i = $(id); if (i) i.src = '/art/logos/armonico-icon-' + (dark ? 'dark' : 'light') + '.png'; });
}
function scenePaint() {
  const [alt] = sunNow();
  document.documentElement.dataset.theme = effectiveLook();
  // dark panels from the blue hour on, as the device's palettes (anime.palette, sky.palette)
  document.documentElement.dataset.dusk = theme === 'anime' ? (alt <= 1 ? 'dark' : 'light') : theme === 'sky' ? (skyDusk() ? 'dark' : 'light') : 'light';
  logoPaint();
  if (theme !== 'anime') return;
  const mix = skyMix(...sunNow());
  const a = $('sceneA'), b = $('sceneB');
  const url = n => 'url(' + ART + n + '_wide.jpg)';
  if (a._n !== mix[0][0]) { a._n = mix[0][0]; a.style.backgroundImage = url(mix[0][0]); }
  a.style.opacity = 1;
  if (mix[1]) { if (b._n !== mix[1][0]) { b._n = mix[1][0]; b.style.backgroundImage = url(mix[1][0]); } b.style.opacity = mix[1][1].toFixed(3); }
  else b.style.opacity = 0;
}
// the classic theme: a night sky, its stars twinkling slowly
const STARS = [];
function starsInit() {
  STARS.length = 0;
  let seed = 7;
  const rnd = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
  for (let i = 0; i < 240; i++) STARS.push([rnd(), rnd() * 0.85, rnd() * 1.2 + 0.35, rnd() * 6.28, 0.6 + rnd() * 1.6]);
}
function starsDraw(now) {
  const c = $('stars');
  if (theme === 'sky') return skyDraw(now || performance.now());
  if (theme !== 'anime') return classicDraw(now || performance.now());
  if (theme !== 'classic') return;
  const dpr = Math.min(2, devicePixelRatio || 1);
  if (c.width !== Math.round(innerWidth * dpr) || c.height !== Math.round(innerHeight * dpr)) { c.width = Math.round(innerWidth * dpr); c.height = Math.round(innerHeight * dpr); }
  const x = c.getContext('2d'), t0 = (now || performance.now()) / 1000;
  x.clearRect(0, 0, c.width, c.height); x.fillStyle = '#fff';
  for (const [sx, sy, r, ph, sp] of STARS) {
    x.globalAlpha = 0.25 + 0.6 * (0.5 + 0.5 * Math.sin(t0 * sp * 0.5 + ph));
    x.beginPath(); x.arc(sx * c.width, sy * c.height, r * dpr, 0, 6.283); x.fill();
  }
  x.globalAlpha = 1;
}
function onTheme() {
  scenePaint(); starsDraw(); paintSkyWeek();
  document.querySelectorAll('[data-mascot]').forEach(e => { if (!e.firstChild) e.innerHTML = MASCOT; });
  girlsWake();
}

// ---------- the house: the classic theme's character, as the demo had it ----------
const MASCOT = '<svg class="mascot" viewBox="0 0 200 190" aria-hidden="true"><path d="M100 8 L192 80 L178 82 L100 22 L22 82 L8 80 Z" fill="#e2b04a"/><path d="M100 26 L176 86 L24 86 Z" fill="#a8d4f0"/>'
  + '<rect x="36" y="84" width="128" height="96" rx="10" fill="#fff" stroke="#0e2a47" stroke-width="4"/><g stroke="#0e2a47" stroke-width="3"><line x1="68" y1="84" x2="68" y2="180"/><line x1="100" y1="84" x2="100" y2="180"/><line x1="132" y1="84" x2="132" y2="180"/></g>'
  + '<g fill="#0e2a47"><rect x="59" y="84" width="18" height="46" rx="3"/><rect x="123" y="84" width="18" height="46" rx="3"/></g><rect x="91" y="84" width="18" height="46" rx="3" fill="#e2b04a"/>'
  + '<rect x="146" y="30" width="16" height="34" fill="#0e2a47"/><ellipse class="eye" cx="80" cy="150" rx="6" ry="8" fill="#0e2a47"/><ellipse class="eye" cx="120" cy="150" rx="6" ry="8" fill="#0e2a47"/>'
  + '<circle cx="66" cy="164" r="7" fill="#ffb3c1" opacity=".7"/><circle cx="134" cy="164" r="7" fill="#ffb3c1" opacity=".7"/><path data-mouth d="M88 164 Q100 174 112 164" stroke="#0e2a47" stroke-width="4" fill="none" stroke-linecap="round"/></svg>';
// Primo, as the device draws him (device/ui/characters.py): his face, a blink now and then, laughing when it goes well
const PRIMO = '/art/primo/';
function primoFace(f) { document.querySelectorAll('.char .primo').forEach(i => { const src = PRIMO + f + '.png'; if (!i.src.endsWith(src)) i.src = src; }); }
let primoLaugh = 0;
setInterval(() => {
  if (charKind !== 'primo' || document.hidden || Date.now() < primoLaugh) return;
  primoFace('blink'); setTimeout(() => { if (Date.now() >= primoLaugh) primoFace('idle'); }, 140);
}, 4200);
['idle', 'blink', 'happy'].forEach(f => { const i = new Image(); i.src = PRIMO + f + '.png'; });
// who is in the scene, and what they do: the small label in its corner
function whoPaint(force) {
  const set = (id, b, txt) => { const el = $(id); if (!el) return; const h = b ? '<b>' + b + '</b>' + txt : '';
    if (force || el._h !== h) { el._h = h; el.innerHTML = h; } };
  let home = null, room = null;
  if (charKind === 'girl') {
    let here = true; try { here = balHere(); } catch (e) {}
    home = here ? [t('On the balcony'), t('Playing for herself')] : null;    // no label once she has gone in
    room = [t('In her room'), t('Playing with you')];
  } else if (charKind === 'primo') {
    home = [t('Primo'), t('Listening to the keyboard')]; room = [t('Primo'), t('Waiting for the lesson')];
  }
  set('homeWho', home && home[0], home ? home[1] : ''); set('roomIdleWho', room && room[0], room ? room[1] : '');
}
function mascotMood(mood) {
  if (charKind === 'primo' && (mood === 'happy' || mood === 'proud' || mood === 'wave')) { primoLaugh = Date.now() + 1600; primoFace('happy'); setTimeout(() => { if (Date.now() >= primoLaugh) primoFace('idle'); }, 1650); }
  document.querySelectorAll('.mascot').forEach(m => {
    m.classList.remove('happy', 'oops'); void m.getBoundingClientRect();
    if (mood === 'happy' || mood === 'proud' || mood === 'wave') m.classList.add('happy');
    if (mood === 'oops' || mood === 'pout') m.classList.add('oops');
    m.querySelector('[data-mouth]').setAttribute('d', mood === 'oops' || mood === 'pout' ? 'M90 170 Q100 162 110 170' : mood === 'think' || mood === 'listen' ? 'M92 168 L108 168' : 'M86 162 Q100 178 114 162');
  });
  clearTimeout(mascotMood._t);
  mascotMood._t = setTimeout(() => document.querySelectorAll('[data-mouth]').forEach(p => p.setAttribute('d', 'M88 164 Q100 174 112 164')), 1800);
}
// her line in the bubble, and back to the plain one after a while
function say(id, text, plain) {
  const el = $(id); if (!el) return;
  el.textContent = text; el.style.animation = 'none'; void el.offsetWidth; el.style.animation = '';
  primoBubble(el);
  clearTimeout(el._t);
  // a line is a reaction, said for a moment: no line stays on the picture
  if (text) el._t = setTimeout(() => { el.textContent = ''; }, 3000);
}
// Primo's line sits by his lid, on the side away from the label, not in the far corner of the scene
function primoBubble(el) {
  const img = el.parentElement && el.parentElement.querySelector('img.primo');
  const on = charKind === 'primo' && img && img.offsetWidth;
  el.classList.toggle('byprimo', !!on);
  if (!on) { el.style.left = el.style.top = ''; return; }
  const box = el.parentElement.getBoundingClientRect(), r = img.getBoundingClientRect();
  const card = el.parentElement.parentElement && el.parentElement.parentElement.querySelector('.float');
  const edge = card && card.offsetWidth ? card.getBoundingClientRect().left - box.left - 8 : box.width - 8;   // not under the lesson card
  el.style.left = Math.max(8, Math.min(edge - el.offsetWidth, r.left - box.left + r.width * 0.62)) + 'px';
  el.style.top = Math.max(8, r.top - box.top + r.height * 0.02 - el.offsetHeight) + 'px';
}
// his lines: never the same one twice in a row
const PRIMO_SAYS = {
  tap: ['Hi!', 'That tickles', 'Play me something?', 'My keys are this way', 'Careful, I am in tune', 'Still here'],
  taps: ['Hey!', 'I am a piano, not a button', 'Enough, play something'],
  heard: ['Nice!', 'Again?', 'I know that one', 'Not bad at all'],
};
function primoLine(kind) {
  const all = PRIMO_SAYS[kind], last = primoLine[kind];
  const pickFrom = all.filter(x => x !== last);
  const got = pickFrom[Math.floor(Math.random() * pickFrom.length)];
  primoLine[kind] = got; return t(got);
}
let primoTaps = [];
function sayPlain() {
  ['homeSay', 'roomSay', 'roomIdleSay'].forEach(id => { const el = $(id); if (el) { clearTimeout(el._t); el.textContent = ''; } });
}

// ---------- pictures, loaded once ----------
const PICS = new Map();
function pic(src) {
  let p = PICS.get(src);
  if (!p) {
    const img = new Image(); img.decoding = 'async';
    p = { img, ok: false, bad: false };
    img.onload = () => { p.ok = true; girlsWake(); }; img.onerror = () => { p.bad = true; };
    img.src = src; PICS.set(src, p);
  }
  return p.ok ? p.img : null;
}
function coverRect(iw, ih, cw, ch, fx, fy) {    // the part of a picture that covers a box, as the device's blit_cover
  const k = Math.max(cw / iw, ch / ih), w = cw / k, h = ch / k;
  return [Math.max(0, (iw - w) * (fx == null ? 0.5 : fx)), Math.max(0, (ih - h) * (fy == null ? 0.5 : fy)), w, h];
}
function fitCanvas(cv) {
  const dpr = Math.min(2, devicePixelRatio || 1), w = Math.round(cv.clientWidth * dpr), h = Math.round(cv.clientHeight * dpr);
  if (w && h && (cv.width !== w || cv.height !== h)) { cv.width = w; cv.height = h; return true; }
  return false;
}

// ---------- her room in a lesson: pose 8's drawings, timed as anime.py's Girl, at full quality ----------
// In the evening and at night the drawings are relit as the device relights them (relight.npz, learned from pose
// 7's own evening and night) and pose 7's window goes over them (room_window.png): the device's own light, not a filter.
const BLINKS = { normal: [['half', 1], ['closed', 2], ['half', 3]], quick: [['half', 1], ['closed', 1], ['half', 2]],
                 long: [['half', 2], ['closed', 6], ['half', 4]], soft: [['half', 4]] };
const G_HAPPY = [['in', 4], ['peak', 5], ['s1', 3], ['s2', 5], ['s3', 4], ['s2', 4], ['s3', 4], ['s2', 4], ['s3', 4], ['s1', 3], ['peak', 8], ['in', 8]];
const G_OOPS = [['oops_in', 6], ['oops_peak', 42], ['oops_in', 8]];
const G_PROUD = [['proud_in', 5], ['proud', 54], ['proud_in', 8]];
const G_THINK = [['think_in', 6], ['think', 36]];
const G_LOOKS = [['base', 8, [5, 11]], ['relaxed', 3, [3, 6]], ['down', 1, [1.5, 3]]];
const G_QUIET = new Set(['base', 'relaxed', 'down']);
const G_DRAWINGS = ['base', 'relaxed', 'down', 'half', 'closed', 'in', 'peak', 's1', 's2', 's3', 'oops_in', 'oops_peak', 'proud_in', 'proud', 'think_in', 'think'];
const AFTERGLOW = 4.5, HAPPY_GAP = 30;
const nowS = () => performance.now() / 1000;
function pickW(list, w) { let r = Math.random() * list.reduce((a, x, i) => a + w(x, i), 0); for (let i = 0; i < list.length; i++) { r -= w(list[i], i); if (r < 0) return list[i]; } return list[0]; }
const girl = {
  look: 'base', lookUntil: 0, seq: [], seqAt: 0, nextBlink: 0, shown: 'base', prev: 'base', changed: 0, lastHappy: -99,
  gap() { const n = Math.sqrt(-2 * Math.log(1 - Math.random())) * Math.cos(6.283 * Math.random()); return Math.max(1.2, Math.min(9, Math.exp(Math.log(3.4) + 0.45 * n))); },
  play(seq, now, jitter) { this.seq = seq.map(([d, n]) => [d, (n + (jitter ? [0, 0, 1][Math.floor(Math.random() * 3)] : 0)) / 24]); this.seqAt = now; },
  react(seq, tail, now, look, hold) {
    this.play(seq.concat(tail), now, false);
    const len = this.seq.reduce((a, x) => a + x[1], 0);
    this.look = look; this.lookUntil = now + len + hold; this.nextBlink = this.lookUntil;
  },
  happy(now) { this.react(G_HAPPY, [['relaxed', 12]].concat(BLINKS.long), now, 'relaxed', AFTERGLOW); },
  oops(now) { this.react(G_OOPS, [['relaxed', 10]].concat(BLINKS.soft), now, 'relaxed', AFTERGLOW); },
  proud(now) { this.react(G_PROUD, [['relaxed', 12]].concat(BLINKS.long), now, 'relaxed', AFTERGLOW); },
  think(now) { this.react(G_THINK, [], now, 'think', 2); },
  drawing(now) {
    if (this.seq.length) {
      let t = now - this.seqAt;
      for (const [d, dur] of this.seq) { if (t < dur) return d; t -= dur; }
      this.seq = [];
    }
    if (now >= this.lookUntil) {
      const looks = G_LOOKS.filter(x => x[0] !== this.look), [look, , [lo, hi]] = pickW(looks, x => x[1]);
      this.look = look; this.lookUntil = now + lo + Math.random() * (hi - lo);
      if (Math.random() < 0.7) { this.play(BLINKS.normal, now, true); this.nextBlink = now + this.gap(); return this.drawing(now); }
    }
    if (now >= this.nextBlink) {
      if (this.nextBlink) {
        const kind = pickW(['normal', 'quick', 'long', 'soft'], (x, i) => [5, 2, 1, 2][i]);
        let seq = BLINKS[kind].slice();
        if (kind === 'normal' && Math.random() < 0.25) seq = seq.concat([[this.look, 5]], BLINKS.quick);
        this.play(seq, now, true);
      }
      this.nextBlink = now + this.gap();
      if (this.seq.length) return this.drawing(now);
    }
    return this.look;
  },
  frame(now) {
    const cur = this.drawing(now);
    if (cur !== this.shown) { this.prev = this.shown; this.shown = cur; this.changed = now; }
    const lid = ['half', 'closed'].includes(cur) || ['half', 'closed'].includes(this.prev);
    const quiet = G_QUIET.has(cur) && G_QUIET.has(this.prev);
    return [this.prev, cur, Math.max(0, Math.min(1, (now - this.changed) / (lid ? 0.035 : quiet ? 0.4 : 0.2)))];
  },
};
function girlReact(kind) {
  const now = nowS();
  if (kind === 'happy') { if (now - girl.lastHappy < HAPPY_GAP) return; girl.lastHappy = now; girl.happy(now); say('roomSay', t('Right!'), t('Together, from the start')); }
  else if (kind === 'oops') { girl.oops(now); say('roomSay', t('Almost, once more'), t('Together, from the start')); }
  else if (kind === 'proud') { girl.proud(now); say('roomSay', t('You learned it'), t('Together, from the start')); }
  mascotMood(kind);
  girlsWake();
}
// the evening's and the night's light of her room: relight.npz, as JSON (/api/art/relight)
let RELIGHT = null, relightAsked = false;
function relightData() {
  if (!relightAsked) { relightAsked = true; fetch('/api/art/relight').then(r => r.ok ? r.json() : Promise.reject()).then(j => { RELIGHT = j; girlsWake(); }).catch(() => setTimeout(() => { relightAsked = false; }, 3000)); }
  return RELIGHT;
}
const ROOM_LIT = new Map();      // 'name|when|width' -> a canvas of that drawing, relit
function roomPic(name, when, width) {
  const src = ART + 'g08_' + name + '.jpg';
  const img = pic(src);
  if (!img || when === 'day') return img;
  const R = relightData(), win = pic(ART + 'room_07_' + when + '.jpg'), mask = pic(ART + 'room_window.png');
  if (!R || !win || !mask) return null;
  const w = Math.min(img.naturalWidth, Math.max(320, Math.round(width))), key = name + '|' + when + '|' + w;
  let c = ROOM_LIT.get(key);
  if (c) return c;
  if (ROOM_LIT.size > 40) ROOM_LIT.delete(ROOM_LIT.keys().next().value);
  const h = Math.round(w * img.naturalHeight / img.naturalWidth);
  c = document.createElement('canvas'); c.width = w; c.height = h;
  const x = c.getContext('2d', { willReadFrequently: true });
  x.drawImage(img, 0, 0, w, h);
  const g = R[when + '_gain'], o = R[when + '_off'];
  if (g && o) {
    const [cy, cx] = g.shape, d = x.getImageData(0, 0, w, h), px = d.data;
    const axis = (n, cells) => { const i0 = new Int16Array(n), i1 = new Int16Array(n), f = new Float32Array(n);
      for (let i = 0; i < n; i++) { const q = Math.max(0, Math.min(cells - 1, (i + 0.5) / n * cells - 0.5)); i0[i] = Math.floor(q); i1[i] = Math.min(i0[i] + 1, cells - 1); f[i] = q - i0[i]; }
      return [i0, i1, f]; };
    const [x0, x1, fx] = axis(w, cx), [y0, y1, fy] = axis(h, cy), rg = new Float32Array(cx * 3), ro = new Float32Array(cx * 3);
    for (let y = 0; y < h; y++) {
      const a = y0[y] * cx * 3, b = y1[y] * cx * 3, f = fy[y];
      for (let k = 0; k < cx * 3; k++) { rg[k] = g.v[a + k] * (1 - f) + g.v[b + k] * f; ro[k] = o.v[a + k] * (1 - f) + o.v[b + k] * f; }
      let p = y * w * 4;
      for (let xx = 0; xx < w; xx++, p += 4) {
        const i = x0[xx] * 3, j = x1[xx] * 3, u = fx[xx];
        for (let ch = 0; ch < 3; ch++) {
          const gain = rg[i + ch] * (1 - u) + rg[j + ch] * u, off = ro[i + ch] * (1 - u) + ro[j + ch] * u;
          px[p + ch] = Math.max(0, Math.min(255, (px[p + ch] / 255 * gain + off) * 255 + 0.5));
        }
      }
    }
    x.putImageData(d, 0, 0);
  }
  // pose 7's own evening or night window, sharp, over the relit drawing
  const t2 = document.createElement('canvas'); t2.width = w; t2.height = h;
  const y2 = t2.getContext('2d'); y2.drawImage(win, 0, 0, w, h); y2.globalCompositeOperation = 'destination-in'; y2.drawImage(mask, 0, 0, w, h);
  x.drawImage(t2, 0, 0);
  ROOM_LIT.set(key, c);
  return c;
}
function drawRoom(cv) {
  fitCanvas(cv);
  const x = cv.getContext('2d'), now = nowS(), when = period(...sunNow());
  const [prev, cur, u] = girl.frame(now);
  const a = roomPic(prev, when, cv.width), b = roomPic(cur, when, cv.width);
  const draw = (img, alpha) => {
    if (!img) return false;
    const iw = img.naturalWidth || img.width, ih = img.naturalHeight || img.height, r = coverRect(iw, ih, cv.width, cv.height, 0.62, 0.3);
    x.globalAlpha = alpha; x.drawImage(img, r[0], r[1], r[2], r[3], 0, 0, cv.width, cv.height); x.globalAlpha = 1; return true;
  };
  if (u < 1 && a && b) { draw(a, 1); draw(b, u); } else if (!draw(b, 1)) draw(a, 1);
}

// ---------- her balcony at home: the approved Flow clips in their own order and anime timing (balcony.py) ----------
const IDLE = ['look', 'lean', 'dream'], LOOK_EVERY = 2, B_FADE = 0.16, SWAY = [84, 112];
const PIC_TINT = { bg_03: [255, 255, 255], bg_02: [255, 238, 216], bg_04: [255, 206, 186], bg_05: [208, 190, 222], bg_06: [150, 158, 205], bg_08: [96, 108, 160] };
const CAM_AT = [430, 470];       // the middle of the part of the wide picture shown, in its pixels: her and her keyboard
// asked once, and again 3 s after a refusal: the first ask goes out before the screen code is entered (401),
// and with no second ask the picture stayed empty until the page was reloaded
let BAL = null, balAsked = false;
const bal = { walk: { i: 0, until: 0, rounds: 0, idle: 0 }, seq: null, prev: null, shown: null, view: null, gone: null, goneAt: null, taps: [] };
function balInfo() {
  if (!balAsked) { balAsked = true; fetch('/api/art/balcony').then(r => r.ok ? r.json() : Promise.reject()).then(j => { BAL = j; balPreload(); girlsWake(); }).catch(() => setTimeout(() => { balAsked = false; }, 3000)); }
  return BAL;
}
const holds = n => (BAL.holds || {})[n] || [];
const clipOf = (c, f) => BAL.clips[c][String(f)];
function balPreload() { holds('play').forEach(([f]) => { const st = clipOf('play', f)[0]; pic(ART + 'balcony/' + st + '.jpg'); pic(ART + 'balcony/' + st + '_a.png'); }); }
// a day of her own: when she goes in, and when her light goes off (a moment seeded by the date, as on the device)
function dayPlan() {
  const d = new Date(), key = d.getFullYear() * 400 + d.getMonth() * 32 + d.getDate();
  let s = key * 7919 + 13; const r = () => { s = (s * 16807) % 2147483647; return s / 2147483647; };
  // inAt: she goes in not before a minute between 20:00 and 21:00, as on the device (balcony.py IN_AT):
  // in winter the Sun is down by 17:00, and the balcony stood empty for six hours before her bedtime
  return { day: key, inAlt: -5.5 + r() * 4, bed: 22 * 60 + 30 + Math.floor(r() * 61), inAt: 20 * 60 + Math.floor(r() * 61) };
}
function balHere() {
  const [alt, morning] = sunNow();
  if (morning) return period(alt, morning) !== 'night';
  if (bal.seq && bal.seq.name === 'door') return true;
  if (new Date().getHours() < 12) return false;
  return bal.gone !== dayPlan().day;
}
function balTint() {
  const [alt, morning] = sunNow(); let rgb = [0, 0, 0];
  for (const [n, w] of skyMix(alt, morning)) { const c = PIC_TINT[n] || [255, 255, 255]; rgb = rgb.map((v, i) => v + w * c[i]); }
  rgb = rgb.map(v => Math.min(255, Math.round(v / 8) * 8));
  const side = 0 < alt && alt < 14 ? (morning ? -1 : 1) : 0;
  return rgb.concat(side);
}
function balBuild(kind) {
  if (kind === 'pout') return [holds('pout').map(([f, h]) => ['pout', f, h]), 'pout:0'];
  if (kind === 'oops') return [holds('oops').map(([f, h]) => ['oops', f, h]), 'oops:190'];
  if (kind === 'listen') return [holds('listen').map(([f, h]) => ['listen', f, h]), 'listen:130'];
  if (IDLE.includes(kind)) return [holds(kind).map(([f, h]) => [kind, f, h]), kind + (kind === 'dream' ? ':238' : ':190')];
  return [holds('wave').map(([f, h]) => ['wave', f, h]), 'wave:190'];
}
function balBlendFrom(now) { if (bal.shown) bal.prev = [bal.shown[0], bal.shown[1], now + B_FADE]; }
function balReact(kind, now) {
  if (!BAL || !balHere() || !holds(kind === 'wave' ? 'wave' : kind).length) return false;
  now = now == null ? nowS() : now;
  const s = bal.seq;
  if (s && now < s.ends && !(kind === 'pout' && s.name !== 'pout') && !IDLE.includes(s.name)) return false;
  balBlendFrom(now);
  const [list, exit] = balBuild(kind);
  bal.seq = { name: kind, at: now, list, ends: now + list.reduce((a, x) => a + x[2], 0) / 24, exit };
  list.slice(0, 40).forEach(([c, f]) => { const st = clipOf(c, f)[0]; pic(ART + 'balcony/' + st + '.jpg'); pic(ART + 'balcony/' + st + '_a.png'); });
  girlsWake();
  return true;
}
function balHeard(now) {          // a key played at home: she stops and listens, and sways on while you play
  if (!BAL || !holds('listen').length || !balHere()) return false;
  now = now == null ? nowS() : now;
  const s = bal.seq;
  if (!s || s.name !== 'listen' || now >= s.ends) return balReact('listen', now);
  const out = s.list.findIndex(x => x[1] > SWAY[1]), cut = out < 0 ? s.list.length : out;
  const t = (now - s.at) * 24;
  if (s.list.slice(0, cut).reduce((a, x) => a + x[2], 0) - t >= 24) return false;
  const more = [];
  for (let f = SWAY[1] - 2; f >= SWAY[0]; f -= 2) more.push(['listen', f, 3]);
  for (let f = SWAY[0] + 2; f <= SWAY[1]; f += 2) more.push(['listen', f, 3]);
  s.list = s.list.slice(0, cut).concat(more, s.list.slice(cut));
  s.ends = s.at + s.list.reduce((a, x) => a + x[2], 0) / 24;
  return true;
}
function balEvening(now) {
  const [alt, morning] = sunNow();
  const d = new Date();
  if (morning || (bal.seq && bal.seq.name === 'door') || d.getHours() < 12) return;
  const plan = dayPlan();
  if (alt > plan.inAlt || d.getHours() * 60 + d.getMinutes() < plan.inAt || bal.gone === plan.day) return;
  bal.gone = plan.day;
  if (!bal.shown || !holds('door').length) { bal.goneAt = null; return; }
  balBlendFrom(now);
  const list = holds('door').map(([f, h]) => ['door', f, h]);
  bal.seq = { name: 'door', at: now, list, ends: now + list.reduce((a, x) => a + x[2], 0) / 24, exit: null };
}
function balCurrent(now) {
  const s = bal.seq;
  if (s) {
    let t = (now - s.at) * 24;
    for (const [c, f, h] of s.list) { if (t < h) return [c, f]; t -= h; }
    if (s.name === 'door') { bal.seq = null; bal.shown = null; bal.prev = null; bal.goneAt = now; return [null, null]; }
    balBlendFrom(now);
    Object.assign(bal.walk, { i: (BAL.exits || {})[s.exit] || 0, until: now, rounds: 0 });
    bal.seq = null;
  }
  const w = bal.walk, play = holds('play');
  if (w.until < now - 0.5) w.until = now;            // the page was away: no catching up
  for (let k = 0; now >= w.until && k < 12; k++) { w.i = (w.i + 1) % play.length; w.until += 2 / 24; if (w.i === 0) w.rounds++; }
  if (w.rounds >= LOOK_EVERY) {
    const have = IDLE.filter(k => holds(k).length);
    if (have.length && balReact(have[w.idle % have.length], now)) { w.idle++; return balCurrent(now); }
  }
  return ['play', play[w.i][0]];
}
function lightLevel(now) {
  if (!BAL || !BAL.night_light) return 0;
  const d = new Date();
  if (d.getHours() < 12) return 0;
  const past = ((d.getHours() * 60 + d.getMinutes()) - dayPlan().bed) * 60 + d.getSeconds();
  let lvl = past < 0 ? 1 : Math.max(0, 1 - past / 4);
  if (bal.goneAt != null) lvl *= Math.max(0, Math.min(1, (now - bal.goneAt - 0.3) / 2.5));
  return lvl;
}
// one drawing of her, see-through (the clip's picture and its alpha), in the hour's color, kept a while
const BAL_KEPT = new Map(); let balBytes = 0;
function balFrame(stem, k, tint) {
  const key = stem + '|' + k.toFixed(3) + '|' + tint.join(',');
  let c = BAL_KEPT.get(key);
  if (c) { BAL_KEPT.delete(key); BAL_KEPT.set(key, c); return c; }
  const rgb = pic(ART + 'balcony/' + stem + '.jpg'), al = pic(ART + 'balcony/' + stem + '_a.png');
  if (!rgb || !al) return null;
  const w = Math.max(1, Math.round(rgb.naturalWidth * k)), h = Math.max(1, Math.round(rgb.naturalHeight * k));
  c = document.createElement('canvas'); c.width = w; c.height = h;
  const x = c.getContext('2d', { willReadFrequently: true });
  x.drawImage(al, 0, 0, w, h);
  const a = x.getImageData(0, 0, w, h).data;
  x.clearRect(0, 0, w, h); x.drawImage(rgb, 0, 0, w, h);
  const d = x.getImageData(0, 0, w, h), p = d.data, [tr, tg, tb, side] = tint;
  for (let yy = 0, i = 0; yy < h; yy++) for (let xx = 0; xx < w; xx++, i += 4) {
    const f = side ? (side > 0 ? 0.84 + 0.16 * xx / w : 1 - 0.16 * xx / w) : 1;
    p[i] = p[i] * tr / 255 * f; p[i + 1] = p[i + 1] * tg / 255 * f; p[i + 2] = p[i + 2] * tb / 255 * f; p[i + 3] = a[i];
  }
  x.putImageData(d, 0, 0);
  BAL_KEPT.set(key, c); balBytes += w * h * 4;
  while (balBytes > 24e6 && BAL_KEPT.size > 1) { const [k0, old] = BAL_KEPT.entries().next().value; BAL_KEPT.delete(k0); balBytes -= old.width * old.height * 4; }
  return c;
}
function drawBalcony(cv) {
  fitCanvas(cv);
  const info = balInfo(), x = cv.getContext('2d'), now = nowS(), [alt, morning] = sunNow();
  if (!info) return;
  const [WW, WH] = info.wide, cw = cv.width, ch = cv.height;
  // the view: the part of the wide picture around her, as high as the picture allows
  let vh = Math.min(WH, 560), vw = vh * cw / ch;
  if (vw > WW) { vw = WW; vh = vw * ch / cw; }
  const vx = Math.max(0, Math.min(WW - vw, CAM_AT[0] - vw / 2)), vy = Math.max(0, Math.min(WH - vh, CAM_AT[1] - vh / 2)), k = cw / vw;
  bal.view = [vx, vy, k];
  for (const [i, [n, w]] of skyMix(alt, morning).entries()) {
    const img = pic(ART + n + '_wide.jpg');
    if (!img) continue;
    const s = img.naturalWidth / WW;
    x.globalAlpha = i ? w : 1; x.drawImage(img, vx * s, vy * s, vw * s, vh * s, 0, 0, cw, ch);
  }
  x.globalAlpha = 1;
  balEvening(now);
  const toCv = (bx, by) => [(bx - vx) * k, (by - vy) * k];
  // three marks drifting up out of her door with a slow sway, one after another, as on the device (draw_z)
  const doorDrift = (marks, color, fade) => {
    const [sx, sy] = toCv(250, 330);
    x.save(); x.fillStyle = color; x.textAlign = 'center';
    marks.forEach((m, i) => {
      const p = (now / 6 + i / 3) % 1, a = (p < 0.25 ? p / 0.25 : (1 - p) / 0.75) * 0.85 * fade;
      if (a <= 0) return;
      x.globalAlpha = a; x.font = '700 ' + Math.round((17 + 4 * i) * k) + 'px Heebo, "Segoe UI Symbol", sans-serif';
      x.fillText(m, sx + (10 + p * 36 + 6 * Math.sin(p * Math.PI * 3 + i)) * k, sy - (4 + p * 70) * k);
    });
    x.restore();
  };
  if (balHere()) {
    const [clip, f] = balCurrent(now);
    if (clip) {
      const tint = balTint(), [stem, box] = clipOf(clip, f);
      let img = balFrame(stem, k, tint), at = box;
      if (!img && bal.shown) { img = balFrame(bal.shown[0], k, tint); at = bal.shown[1]; }
      else if (img) bal.shown = [stem, box];
      if (img) { const [sx, sy] = toCv(at[0], at[1]); x.drawImage(img, sx, sy); }
      if (bal.prev && now < bal.prev[2]) {
        const pimg = balFrame(bal.prev[0], k, tint);
        if (pimg) { const [sx, sy] = toCv(bal.prev[1][0], bal.prev[1][1]); x.globalAlpha = (bal.prev[2] - now) / B_FADE; x.drawImage(pimg, sx, sy); x.globalAlpha = 1; }
      }
    }
  } else {
    bal.shown = null;
    const lvl = lightLevel(now), lp = pic(ART + 'night_light.png');
    if (lvl > 0 && lp && info.night_light) {
      const [lx, ly, lw, lh] = info.night_light, [sx, sy] = toCv(lx, ly);
      x.globalAlpha = lvl; x.drawImage(lp, sx, sy, lw * k, lh * k); x.globalAlpha = 1;
      doorDrift(['♪', '♪', '♫'], 'rgb(255,214,150)', lvl);   // she is awake in there, playing
    } else if (alt < 0) {                       // her light is off: she is asleep inside
      doorDrift(['z', 'z', 'Z'], 'rgb(143,205,246)', 1);
    }
  }
}
// touches on her: one is a wave, many quick ones the pout
// a touch only makes the one in the scene say something: it changes nothing on the page
$('roomIdle').addEventListener('click', () => { mascotMood('happy'); say('roomIdleSay', t('Ready when you are')); });
$('homeChar').addEventListener('click', () => {
  if (charKind !== 'girl') {                    // Primo: a touch is a word, many quick ones annoy him
    const at = Date.now(); primoTaps = primoTaps.filter(x => at - x < 2000).concat(at);
    if (primoTaps.length >= 5) { primoTaps = []; mascotMood('oops'); say('homeSay', primoLine('taps')); }
    else { mascotMood('happy'); say('homeSay', primoLine('tap')); }
    return;
  }
  const now = nowS(); bal.taps = bal.taps.filter(x => now - x < 2).concat(now);
  if (bal.taps.length >= 5) { bal.taps = []; if (balReact('pout', now)) say('homeSay', t('Hey!'), t('Play me something?')); }
  else if (balReact('wave', now)) say('homeSay', t('Hi!'), t('Play me something?'));
});

// ---------- drawing: only what is on screen, a few times a second, nothing when the page is hidden ----------
let drawQueued = false, lastDraw = 0;
function girlsWake() { if (!drawQueued && sceneReady) { drawQueued = true; requestAnimationFrame(girlsDraw); } }
function girlsDraw(ts) {
  drawQueued = false;
  if (document.hidden) return;
  if (ts - lastDraw >= 1000 / 24) {
    lastDraw = ts;
    // her pictures in the scene with any theme; the theme's own sky behind the page
    if (charKind === 'girl') {
      if (page === 'home') drawBalcony($('balconyCv'));
      if (page === 'lesson') drawRoom(document.body.classList.contains('focus') ? $('roomCv') : $('roomIdleCv'));
    }
    if (theme !== 'anime') { starsDraw(ts); if (theme === 'sky' && ts - (girlsDraw.dusk || 0) > 30000) { girlsDraw.dusk = ts; scenePaint(); } }
    whoPaint();
  }
  if ((charKind === 'girl' && (page === 'home' || page === 'lesson')) || theme !== 'anime') girlsWake();
}
document.addEventListener('visibilitychange', girlsWake);
setInterval(scenePaint, 60000);

// ---------- what was heard: her listening at home, the notes rising on free play, and its recording ----------
let heardT = null;
function onHeard(m) {
  if (page === 'home') {
    if (charKind === 'girl') balHeard(); else mascotMood('listen');
    say('homeSay', t('Listening…'));
    clearTimeout(heardT); heardT = setTimeout(() => { if (charKind !== 'girl') mascotMood('happy'); say('homeSay', charKind === 'girl' ? t('Nice!') : primoLine('heard')); }, 1600);
  }
  if (page === 'play') rise(m);
  if (REC.on) REC.notes.push([performance.now() - REC.t0, m]);
}
function rise(m) {
  const el = extEl[m] && !keyEl[m] ? extEl[m] : keyAt(m), box = $('fall');   // from the key itself, not from its copy an octave away
  if (!el || !box || !box.offsetParent) return;
  const a = el.getBoundingClientRect(), b = box.getBoundingClientRect();
  const n = document.createElement('i');
  n.style.left = (a.left - b.left + a.width * 0.15) + 'px'; n.style.width = (a.width * 0.7) + 'px'; n.style.setProperty('--col', colOf(m));
  box.appendChild(n);
  n.animate([{ transform: 'translateY(0)', opacity: 0.95 }, { transform: 'translateY(-' + b.height + 'px)', opacity: 0 }], { duration: 1800, easing: 'linear' });
  setTimeout(() => n.remove(), 1800);
}
// free play recorded on this screen, and played back on its keys and its sound
const REC = { on: false, t0: 0, notes: [], timers: [] };
function paintRec() {
  $('recBtn').classList.toggle('on', REC.on);
  $('recTxt').textContent = t(REC.on ? 'Stop recording' : 'Record');
  $('recPlay').disabled = REC.on || !REC.notes.length;
  $('recPlay').classList.toggle('on', REC.timers.length > 0);
}
$('recBtn').onclick = () => {
  REC.timers.forEach(clearTimeout); REC.timers = [];
  if (REC.on) { REC.on = false; toast(tn(REC.notes.length, '{n} note recorded', '{n} notes recorded')); }
  else { REC.on = true; REC.notes = []; REC.t0 = performance.now(); }
  paintRec();
};
$('recPlay').onclick = () => {
  if (REC.timers.length) { REC.timers.forEach(clearTimeout); REC.timers = []; paintRec(); return; }
  if (!soundOn) toast(t('Turn on Sound on this device to hear it here'));
  REC.timers = REC.notes.map(([at, m]) => setTimeout(() => { flash(m); rise(m); }, at));
  const end = REC.notes.length ? REC.notes[REC.notes.length - 1][0] + 600 : 0;
  REC.timers.push(setTimeout(() => { REC.timers = []; paintRec(); }, end));
  paintRec();
};

// ---------- a song heard before its lesson: its own MIDI file, played by the piano's own sound ----------
document.addEventListener('click', async e => {
  const b = e.target.closest('[data-listen]');
  if (!b || editOn) return;
  e.preventDefault();
  const name = b.dataset.listen;
  const ask = ++listenAsk;                      // a click while the sound loads: only the last one counts
  if (state.preview === name || (songHere && songHere.name === name) || listenPending === name) {
    listenPending = null;                       // a second click before it began: that is Stop too
    post('/songs/preview/stop').catch(() => {}); state.preview = null; stopHere(); paintListen(); return;
  }
  listenPending = name;
  stopHere();
  if (soundOn) wake();                          // the click lets the browser make sound
  const r = await post('/songs/listen', { name, notes: soundOn });
  if (ask !== listenAsk) {                      // stopped while it was asked: the keyboard may have begun after
    if (r.ok && !songHere && listenPending === null) post('/songs/preview/stop').catch(() => {});
    return;
  }
  listenPending = null;
  if (r.status === 409) toast(t('Not during a lesson'), 'warn');
  else if (!r.ok && r.status !== 401) toast(t('The song could not be played'), 'warn');
  else if (r.ok && soundOn) {
    const o = await r.json().catch(() => null);
    if (o && o.notes && o.notes.length) {
      if (voice === 'grand' && samplesLoading) await samplesLoading;   // the piano's own sound from the first note
      if (ask === listenAsk) playHere(name, o.notes);
    }
  }
});
// The song is heard here too, through this screen's own sound, when Sound on this device is on: on a computer
// the keyboard may be far away or not there at all. It ends with the keyboard's, or with Stop.
let songHere = null, listenAsk = 0, listenPending = null;
function playHere(name, notes) {
  songHere = { name, notes, i: 0, t0: performance.now() + 150, seen: false };
  songHere.tick = setInterval(() => {
    const h = songHere; if (!h) return;
    const now = (performance.now() - h.t0) / 1000;
    while (h.i < h.notes.length && h.notes[h.i][0] <= now + 0.03) {
      const [, m, v, len] = h.notes[h.i++];
      noteOn(m, v, true);
      setTimeout(() => { if (songHere === h) noteOff(m); }, Math.min(8, len) * 1000);
    }
    if (h.i >= h.notes.length && now > h.notes[h.notes.length - 1][0] + 2) { stopHere(); paintListen(); }
  }, 20);
  paintListen();
}
function stopHere() {
  if (!songHere) return;
  clearInterval(songHere.tick); songHere = null;
  if (audio) [...sounding.keys()].forEach(letGo);
}
function mmss(v) { v = Math.max(0, Math.floor(v)); return Math.floor(v / 60) + ':' + String(v % 60).padStart(2, '0'); }
const heardSince = {};                          // a song's name: when it was first heard playing here (ms)
function paintSongTime() {
  const now = performance.now();
  document.querySelectorAll('.songrow[data-song]').forEach(r => {
    const name = r.dataset.song, secs = +r.dataset.secs || 0;
    const on = secs > 0 && ((!!state.preview && state.preview === name) || (!!songHere && songHere.name === name));
    if (!on) { delete heardSince[name]; if (r.classList.contains('playing')) { r.classList.remove('playing'); r.querySelector('.bar7 i').style.width = r.dataset.pct + '%'; } return; }
    if (!(name in heardSince)) heardSince[name] = songHere && songHere.name === name ? songHere.t0 : now;
    const el = Math.min(secs, Math.max(0, (now - heardSince[name]) / 1000)), part = 100 * el / secs;
    r.classList.add('playing');
    r.querySelector('.bar7 i').style.width = part + '%';
    r.querySelector('.bar7 .knob').style.left = part + '%';
    const tm = r.querySelectorAll('.bar7 .tm b'); tm[0].textContent = mmss(el); tm[1].textContent = mmss(secs);
  });
}
setInterval(paintSongTime, 250);
function paintListen() {
  if (songHere) {                               // the keyboard stopped it (a lesson, the alarm): here too
    if (state.preview === songHere.name) songHere.seen = true;
    else if (songHere.seen) stopHere();
  }
  document.querySelectorAll('[data-listen]').forEach(b => {
    const on = (!!state.preview && state.preview === b.dataset.listen) || (!!songHere && songHere.name === b.dataset.listen);
    if (b._on === on) return;
    b._on = on; b.classList.toggle('on', on); b.innerHTML = on ? IC.stop : IC.play;
    b.title = t(on ? 'Stop' : 'Listen to the song');
  });
}

// ---------- a lesson: its rounds, its plan, and her ----------
const ROUND_NAME = { numbers: 'With numbers', keys: 'Key lit', memory: 'From memory',
                     demo: 'Watch and listen', lead: 'The key leads', ear: 'By ear' };
let TRAIL_AT = -1;                 // the stage a lesson is in; a drill stays in the stage before it
function paintRounds(s) {
  const box = $('rounds');
  let names = [], now = '', done = [], trail = false;
  if (s.rounds && s.rounds.length) { names = s.rounds; now = s.round_now; done = s.round_done || []; }   // the Armonico Pi's rounds
  else if (s.mode !== 'idle') {
    // one line, where the lesson is: the steps of a part are not listed any more
    const ph = String(s.phase || '');
    TRAIL_AT = ph.startsWith('recap') ? 0 : ph === 'new' ? 1 : ph.startsWith('final') ? 2 : TRAIL_AT < 0 ? 1 : TRAIL_AT;
    names = ['Review', 'New', 'All together']; now = names[TRAIL_AT]; done = names.slice(0, TRAIL_AT); trail = true;
  } else TRAIL_AT = -1;
  const key = names.join() + '|' + now + '|' + done.join() + '|' + LANG;
  if (box._k === key) return; box._k = key;
  box.innerHTML = ''; box.classList.toggle('trail', trail);
  names.forEach(n => { const sp = document.createElement('span'); sp.textContent = (done.includes(n) && !trail ? '✓ ' : '') + t(ROUND_NAME[n] || n);
    sp.className = n === now ? 'on' : done.includes(n) ? 'd' : ''; box.appendChild(sp); });
}

// ---------- the keyboard: picked and measured here instead of in reconfigure ----------
let kbInfo = null, kbPoll = null;
const noteName = n => NAME[pc(n)] + (Math.floor(n / 12) - 1);
async function kbLoad() {
  let k; try { k = await getJSON('/api/keyboard', { cache: 'no-store' }); } catch (e) { return; }
  if (!k) return;
  kbInfo = k; paintKbd();
}
function paintKbd() {
  const k = kbInfo; if (!k) return;
  const sel = $('kbSel'), m = k.measure || {};
  if (k.device || k.app || k.win) {
    $('kbPickRow').hidden = $('kbMeasureRow').hidden = true;
    $('kbMsg').textContent = t(k.win ? 'In Armonico for Windows the keyboard is set in the app: Settings, Keyboard' : k.app ? 'On the phone the keyboard is set in the Armonico app: Settings, Keyboard' : 'On the Armonico Pi the keyboard is set on its own screen: Settings, Playing, Keyboard and touch');
    return;
  }
  const keep = sel.value || (m.port || k.current);
  const names = k.connected.slice();
  sel.innerHTML = '';
  if (!names.length) { const o = document.createElement('option'); o.value = ''; o.textContent = t('No keyboard is connected'); sel.appendChild(o); }
  names.forEach(n => { const o = document.createElement('option'); o.value = n; o.textContent = n + (n === k.current ? ' · ' + t('now') : ''); sel.appendChild(o); });
  if (names.includes(keep)) sel.value = keep;
  const busy = m.state === 'low' || m.state === 'high';
  // nothing measured yet: say so, not a bare dash
  let txt = t('Not measured yet');
  if (busy && m.port === sel.value) txt = t(m.state === 'low' ? 'Press its lowest key' : 'Now its highest key');
  else if (m.state === 'done' && m.port === sel.value) txt = noteName(m.low) + ' – ' + noteName(m.high) + ' · ' + t('{n} keys', { n: m.high - m.low + 1 });
  else if (sel.value && sel.value === k.current) txt = noteName(k.low) + ' – ' + noteName(k.high);
  $('kbRange').textContent = txt;
  $('kbRange').classList.toggle('none', txt === t('Not measured yet'));
  $('kbMeasure').textContent = t(busy ? 'Cancel' : 'Measure');
  $('kbMeasure').disabled = !sel.value;
  $('kbSave').disabled = !(m.state === 'done' && m.port === sel.value);
  $('kbMsg').textContent = k.requested ? t('Saved. The piano restarts with the new keyboard, which takes a few seconds') :
    m.state === 'failed' ? (m.why || t('No key arrived')) : !names.length ? t('Connect a MIDI keyboard by USB and look again') : '';
  clearTimeout(kbPoll);
  if (busy || k.requested) kbPoll = setTimeout(kbLoad, busy ? 300 : 1500);
}
$('kbSel').onchange = paintKbd;
$('kbFind').onclick = kbLoad;
$('kbMeasure').onclick = async () => {
  const m = kbInfo && kbInfo.measure;
  if (m && (m.state === 'low' || m.state === 'high')) { await post('/keyboard/measure/stop'); return kbLoad(); }
  const r = await post('/keyboard/measure', { name: $('kbSel').value });
  if (r.status === 409) toast(t('Not during a lesson'), 'warn'); else if (r.status === 404) toast(t('The keyboard is not connected'), 'warn');
  kbLoad();
};
$('kbSave').onclick = async () => {
  const m = kbInfo.measure;
  if (!confirm(t('Use {name}, keys {a} to {b}? The piano restarts with it, which takes a few seconds', { name: m.port, a: noteName(m.low), b: noteName(m.high) }))) return;
  const r = await post('/keyboard/save', { name: m.port, low: m.low, high: m.high });
  if (r.status === 204) { toast(t('Saved'), 'good'); kbLoad(); setTimeout(() => location.reload(), 12000); }
  else toast(t('Not saved'), 'warn');
};

// ---------- the sky theme: the real sky over the city chosen, worked out here, as sky.py has it on the device ----------
// The stars of the catalog (stars.json, 519), the Sun, the Moon with its real lit side, the five bright planets and the
// meteors of an active shower. The positions come from short formulas (low precision, well under a degree here),
// worked out every 2 seconds. Looking south (north south of the equator), 180 degrees across, the horizon low on
// the screen and two hills in front of it, colored from the horizon.
const RAD = Math.PI / 180, SKY_H = 372 / 480;
const SKY_KEYS = [[-90, [6, 9, 26], [14, 20, 48]], [-18, [8, 12, 34], [20, 26, 62]], [-12, [18, 26, 78], [52, 52, 112]],
                  [-6, [44, 60, 140], [232, 140, 118]], [0, [70, 110, 196], [255, 186, 128]],
                  [6, [64, 132, 220], [176, 214, 246]], [90, [52, 120, 214], [170, 210, 244]]];
const PLANET_HE = { Mercury: 'כוכב חמה', Venus: 'נוגה', Mars: 'מאדים', Jupiter: 'צדק', Saturn: 'שבתאי' };
// JPL's Keplerian elements for 1800-2050: a, e, I, L, long. of perihelion, long. of the node, and their rates a century
const ORBITS = {
  Mercury: [0.38709927, 0.20563593, 7.00497902, 252.25032350, 77.45779628, 48.33076593, 0.00000037, 0.00001906, -0.00594749, 149472.67411175, 0.16047689, -0.12534081],
  Venus: [0.72333566, 0.00677672, 3.39467605, 181.97909950, 131.60246718, 76.67984255, 0.00000390, -0.00004107, -0.00078890, 58517.81538729, 0.00268329, -0.27769418],
  Earth: [1.00000261, 0.01671123, -0.00001531, 100.46457166, 102.93768193, 0, 0.00000562, -0.00004392, -0.01294668, 35999.37244981, 0.32327364, 0],
  Mars: [1.52371034, 0.09339410, 1.84969142, -4.55343205, -23.94362959, 49.55953891, 0.00001847, 0.00007882, -0.00813131, 19140.30268499, 0.44441088, -0.29257343],
  Jupiter: [5.20288700, 0.04838624, 1.30439695, 34.39644051, 14.72847983, 100.47390909, -0.00011607, -0.00013253, -0.00183714, 3034.74612775, 0.21252668, 0.20469106],
  Saturn: [9.53667594, 0.05386179, 2.48599187, 49.95424423, 92.59887831, 113.66242448, -0.00125060, -0.00050991, 0.00193609, 1222.49362201, -0.41897216, -0.28867794] };
// name, solar longitude at the peak, radiant RA and Dec, ZHR at the peak, days active either side (sky.py SHOWERS)
const SHOWERS = [['Quadrantids', 283.15, 230, 49, 80, 4], ['Lyrids', 32.32, 271, 34, 18, 3], ['Eta Aquariids', 45.5, 338, -1, 50, 5],
                 ['Perseids', 140.0, 48, 58, 100, 5], ['Draconids', 195.4, 262, 54, 5, 1], ['Orionids', 208, 95, 16, 20, 4],
                 ['Leonids', 235.27, 152, 22, 15, 3], ['Geminids', 262.2, 112, 33, 150, 4], ['Ursids', 270.7, 217, 76, 10, 2]];
const DEFAULT_CITY = { name: 'Tel Aviv', lat: 32.0809, lon: 34.7806, tz: 'Asia/Jerusalem' };
let SKY_CITY = DEFAULT_CITY, SKY_STARS = null, skyStarsAsked = false, SKY = null, skyAt = 0;
const wrap360 = x => ((x % 360) + 360) % 360;
function eclToEq(lam, beta, eps) {
  const l = lam * RAD, b = beta * RAD, e = eps * RAD;
  const ra = Math.atan2(Math.sin(l) * Math.cos(e) - Math.tan(b) * Math.sin(e), Math.cos(l));
  return [wrap360(ra / RAD), Math.asin(Math.sin(b) * Math.cos(e) + Math.cos(b) * Math.sin(e) * Math.sin(l)) / RAD];
}
function eqToHz(ra, dec, lat, lst) {
  const h = (lst - ra) * RAD, f = lat * RAD, d = dec * RAD;
  const alt = Math.asin(Math.sin(f) * Math.sin(d) + Math.cos(f) * Math.cos(d) * Math.cos(h));
  const az = Math.atan2(-Math.sin(h) * Math.cos(d), Math.cos(f) * Math.sin(d) - Math.sin(f) * Math.cos(d) * Math.cos(h));
  return [wrap360(az / RAD), alt / RAD];
}
function helio(name, T) {          // a planet's place around the Sun, ecliptic of J2000, in AU
  const o = ORBITS[name], a = o[0] + o[6] * T, e = o[1] + o[7] * T, I = (o[2] + o[8] * T) * RAD, L = o[3] + o[9] * T,
        pe = o[4] + o[10] * T, node = o[5] + o[11] * T;
  const M = wrap360(L - pe) * RAD, w = (pe - node) * RAD, N = node * RAD;
  let E = M + e * Math.sin(M);
  for (let i = 0; i < 6; i++) E -= (E - e * Math.sin(E) - M) / (1 - e * Math.cos(E));
  const xp = a * (Math.cos(E) - e), yp = a * Math.sqrt(1 - e * e) * Math.sin(E);
  const cw = Math.cos(w), sw = Math.sin(w), cn = Math.cos(N), sn = Math.sin(N), ci = Math.cos(I), si = Math.sin(I);
  return [(cw * cn - sw * sn * ci) * xp + (-sw * cn - cw * sn * ci) * yp,
          (cw * sn + sw * cn * ci) * xp + (-sw * sn + cw * cn * ci) * yp, sw * si * xp + cw * si * yp];
}
function skyCompute(ms) {
  const J = ms / 86400000 + 2440587.5, d = J - 2451545, T = d / 36525, c = SKY_CITY;
  const eps = 23.439291 - 0.0130042 * T, lst = wrap360(280.46061837 + 360.98564736629 * d + c.lon);
  const M = (357.52911 + 35999.05029 * T) * RAD;
  const sunLam = wrap360(280.46646 + 36000.76983 * T + (1.914602 - 0.004817 * T) * Math.sin(M) + 0.019993 * Math.sin(2 * M));
  const hz = (ra, dec) => eqToHz(ra, dec, c.lat, lst);
  const sun = hz(...eclToEq(sunLam, 0, eps));
  const Lm = 218.316 + 13.176396 * d, Mm = (134.963 + 13.064993 * d) * RAD, F = (93.272 + 13.229350 * d) * RAD,
        D = (297.850 + 12.190749 * d) * RAD, Ms = (357.529 + 0.98560028 * d) * RAD;
  const moonLam = wrap360(Lm + 6.289 * Math.sin(Mm) + 1.274 * Math.sin(2 * D - Mm) + 0.658 * Math.sin(2 * D) + 0.214 * Math.sin(2 * Mm) - 0.186 * Math.sin(Ms));
  const moon = hz(...eclToEq(moonLam, 5.128 * Math.sin(F), eps));
  const earth = helio('Earth', T), planets = [];
  for (const n of ['Mercury', 'Venus', 'Mars', 'Jupiter', 'Saturn']) {
    const p = helio(n, T), x = p[0] - earth[0], y = p[1] - earth[1], z = p[2] - earth[2];
    const [az, alt] = hz(...eclToEq(wrap360(Math.atan2(y, x) / RAD), Math.atan2(z, Math.hypot(x, y)) / RAD, eps));
    if (alt > 0) planets.push([n, az, alt]);
  }
  const stars = [];
  (SKY_STARS || []).forEach((s, i) => { const [az, alt] = hz(s[0], s[1]); if (alt > 0) stars.push([az, alt, s[2], i]); });
  let shower = null;
  for (const [n, peak, ra, dec, zhr, days] of SHOWERS) {
    const off = Math.abs(((sunLam - peak + 540) % 360) - 180);
    if (off <= days) { const [az, alt] = hz(ra, dec); shower = { n, zhr: zhr * (1 - off / (days + 1)), az, alt }; }
  }
  return { sun, moon, phase: wrap360(moonLam - sunLam), planets, stars, shower, lat: c.lat };
}
function skyNow() {
  if (!skyStarsAsked) { skyStarsAsked = true; fetch('/api/art/stars').then(r => r.ok ? r.json() : Promise.reject()).then(j => { SKY_STARS = j; skyAt = 0; }).catch(() => setTimeout(() => { skyStarsAsked = false; }, 3000)); }
  const now = Date.now();
  if (!SKY || now - skyAt > 2000) { SKY = skyCompute(now); skyAt = now; }
  return SKY;
}
function skyColors(alt) {
  const mixc = (a, b, k) => a.map((v, i) => Math.round(v + (b[i] - v) * Math.max(0, Math.min(1, k))));
  for (let i = 0; i < SKY_KEYS.length - 1; i++) {
    const [a0, z0, h0] = SKY_KEYS[i], [a1, z1, h1] = SKY_KEYS[i + 1];
    if (alt <= a1) { const k = (alt - a0) / (a1 - a0); return [mixc(z0, z1, k), mixc(h0, h1, k)]; }
  }
  return [SKY_KEYS[6][1], SKY_KEYS[6][2]];
}
const rgb = (c, a) => 'rgba(' + c[0] + ',' + c[1] + ',' + c[2] + ',' + (a == null ? 1 : a) + ')';
const STAR_TWK = []; for (let i = 0; i < 600; i++) STAR_TWK.push(Math.random() * 6.283);
const METEORS = []; let meteorT = 0;
function skyDraw(ts) {
  const c = $('stars'), dpr = Math.min(2, devicePixelRatio || 1);
  if (c.width !== Math.round(innerWidth * dpr) || c.height !== Math.round(innerHeight * dpr)) { c.width = Math.round(innerWidth * dpr); c.height = Math.round(innerHeight * dpr); }
  const x = c.getContext('2d'), W = c.width, Hh = c.height, hy = Hh * SKY_H, st = skyNow(), t = ts / 1000;
  const face = st.lat >= 0 ? 180 : 0;
  // the size of the Sun, the Moon, the stars and their names: the device's 800 px plan on a small window, and on a
  // big one close to how they look on the device, instead of growing with the window (2.4 times on a wide screen)
  const kpx = dpr * Math.max(0.8, Math.min(1.2, innerWidth / 1100));
  const proj = (az, alt) => [W / 2 + (((az - face + 540) % 360) - 180) / 180 * W, hy - alt / 62 * hy];
  const sa = st.sun[1], [zen, hor] = skyColors(sa);
  const g = x.createLinearGradient(0, 0, 0, hy); g.addColorStop(0, rgb(zen)); g.addColorStop(1, rgb(hor));
  x.fillStyle = g; x.fillRect(0, 0, W, Hh);
  if (-14 < sa && sa < 12) {                       // the glow on the horizon where the Sun is
    const [gx] = proj(st.sun[0], 0), k = 1 - Math.abs(sa + 1) / 13, r = Math.min(360 / 800 * W, 300 * kpx * 1.6);
    const rg = x.createRadialGradient(gx, hy, 4, gx, hy, r); rg.addColorStop(0, 'rgba(255,170,110,' + (0.55 * k) + ')'); rg.addColorStop(1, 'rgba(255,170,110,0)');
    x.fillStyle = rg; x.fillRect(0, 0, W, Hh);
  }
  const lim = sa < -18 ? 4 : sa < -12 ? 3 : sa < -8 ? 2 : sa < -4 ? 0.8 : -9;
  for (const [az, alt, mag, i] of st.stars) {
    if (mag > lim) continue;
    const [px, py] = proj(az, alt);
    if (px < 0 || px > W) continue;
    const b = Math.max(0.15, Math.min(1, (lim - mag + 0.6) / 3)) * (0.82 + 0.18 * Math.sin(t * 2 + STAR_TWK[i]));
    x.fillStyle = 'rgba(255,250,238,' + b + ')'; x.beginPath(); x.arc(px, py, Math.max(0.7, 2.4 - mag * 0.45) * kpx, 0, 6.283); x.fill();
  }
  if (lim > 0) {
    x.font = '600 ' + Math.round(11 * kpx) + 'px Heebo, sans-serif';
    for (const [n, az, alt] of st.planets) {
      const [px, py] = proj(az, alt);
      if (px < 0 || px > W) continue;
      x.fillStyle = 'rgb(255,246,216)'; x.beginPath(); x.arc(px, py, 3 * kpx, 0, 6.283); x.fill();
      // the name beside the dot, never over it: the canvas is RTL in Hebrew, so the side and the
      // alignment are set here; near the edge of the screen the name moves to the dot's other side
      const name = LANG === 'he' ? PLANET_HE[n] : n, nw = x.measureText(name).width, gap = 9 * kpx;
      let left = LANG !== 'he';
      if (left && px + gap + nw > W) left = false; else if (!left && px - gap - nw < 0) left = true;
      x.save(); x.direction = LANG === 'he' ? 'rtl' : 'ltr'; x.textAlign = left ? 'left' : 'right'; x.textBaseline = 'middle';
      x.fillStyle = 'rgba(255,246,216,.75)'; x.fillText(name, left ? px + gap : px - gap, py); x.restore();
    }
  }
  // meteors from the radiant of the active shower, at its real rate sped up 20 times to be seen
  const dt = meteorT ? Math.min(0.1, t - meteorT) : 0; meteorT = t;
  const sh = st.shower;
  if (sh && sa < -8 && sh.alt > 0 && Math.random() < sh.zhr * Math.sin(sh.alt * RAD) / 3600 * 20 * dt) {
    const [rx, ry] = proj(sh.az, sh.alt), ang = Math.random() * 6.3, d0 = (40 + Math.random() * 120) * kpx;
    METEORS.push([rx + Math.cos(ang) * d0, ry + Math.sin(ang) * d0, Math.cos(ang), Math.sin(ang), 0]);
  }
  for (let i = METEORS.length - 1; i >= 0; i--) {
    const m = METEORS[i]; m[4] += 1.8 * dt;
    if (m[4] >= 1) { METEORS.splice(i, 1); continue; }
    const L = 160 * kpx; x.strokeStyle = 'rgba(255,255,255,' + 0.9 * (1 - m[4]) + ')'; x.lineWidth = 1.6 * kpx;
    x.beginPath(); x.moveTo(m[0] + m[2] * (m[4] * L - 40 * kpx), m[1] + m[3] * (m[4] * L - 40 * kpx)); x.lineTo(m[0] + m[2] * m[4] * L, m[1] + m[3] * m[4] * L); x.stroke();
  }
  // the Sun and the Moon over the stars
  if (sa > -1) {
    const [px, py] = proj(st.sun[0], sa);
    const rg = x.createRadialGradient(px, py, 4, px, py, 70 * kpx); rg.addColorStop(0, 'rgba(255,244,200,.95)'); rg.addColorStop(1, 'rgba(255,220,150,0)');
    x.fillStyle = rg; x.fillRect(px - 80 * kpx, py - 80 * kpx, 160 * kpx, 160 * kpx);
    x.fillStyle = 'rgb(255,244,200)'; x.beginPath(); x.arc(px, py, 16 * kpx, 0, 6.283); x.fill();
  }
  if (st.moon[1] > -1) moonDraw(x, ...proj(st.moon[0], st.moon[1]), 15 * kpx, st.phase, Math.cos(face * RAD) > 0);
  // two hills in front, colored from the horizon (sky.hills, in the device's 800x480 plan)
  const mixc = (a, b, k) => a.map((v, i) => Math.round(v + (b[i] - v) * k)), sx = W / 800, sy = Math.min(Hh / 480, kpx * 1.1);
  x.fillStyle = rgb(mixc(hor, [18, 24, 52], 0.6)); x.beginPath(); x.moveTo(0, Hh);
  for (let px = 0; px <= W + 20 * sx; px += 20 * sx) x.lineTo(px, hy + (-24 + Math.sin(px / sx / 120 + 1) * 14) * sy);   // from the horizon, as on the device
  x.lineTo(W, Hh); x.fill();
  x.fillStyle = rgb(mixc(hor, [10, 14, 34], 0.78)); x.beginPath(); x.moveTo(0, Hh); x.quadraticCurveTo(W / 2, hy - 60 * sy, W, Hh); x.fill();
}
function moonDraw(x, mx, my, r, phase, north) {
  const k = Math.cos(phase * RAD), waxing = phase < 180, right = waxing !== north;
  x.fillStyle = 'rgba(200,210,230,.16)'; x.beginPath(); x.arc(mx, my, r, 0, 6.283); x.fill();
  x.fillStyle = 'rgb(240,246,244)'; x.beginPath();
  x.arc(mx, my, r, -Math.PI / 2, Math.PI / 2, !right);                 // the lit half
  const crescent = k > 0;                                             // less than half lit: the shadow eats into it
  x.ellipse(mx, my, r * Math.abs(k), r, 0, Math.PI / 2, -Math.PI / 2, right === crescent);
  x.fill();
}
function skyDusk() { return skyNow().sun[1] <= 2; }
// the city of the sky: chosen in the settings (on the Armonico Pi, on its own screen)
let CITIES = null;
// any city in the world: the list that comes with Armonico answers at once, the search in the world (/api/city) after it
async function cityLoad() {
  if (!CITIES) { try { const r = await fetch('/api/art/cities'); CITIES = r.ok ? await r.json() : []; } catch (e) { CITIES = []; } }
  const q = $('cityQ');
  q.placeholder = SKY_CITY.name; q.value = ''; q.disabled = DEVMODE;
  $('cityRes').hidden = true;
}
const cityKey = c => Math.round(c.lat * 20) + ':' + Math.round(c.lon * 20);
function cityPaint(list) {
  const ul = $('cityRes'); ul.textContent = '';
  list.slice(0, 8).forEach(c => {
    const li = document.createElement('li'); li.setAttribute('role', 'option'); li.tabIndex = 0;
    const b = document.createElement('b'); b.textContent = c.name; li.append(b);
    if (c.where) { const sp = document.createElement('span'); sp.textContent = c.where; li.append(sp); }
    const pick = () => {
      SKY_CITY = { name: c.name, lat: c.lat, lon: c.lon, tz: c.tz }; SKY = null;
      lookTouched = Date.now(); post('/settings', { city: SKY_CITY }).catch(() => {});
      scenePaint(); paintSkyWeek(); cityLoad(); $('cityQ').blur();
    };
    li.onclick = pick; li.onkeydown = e => { if (e.key === 'Enter') pick(); };
    ul.append(li);
  });
  if (!list.length) { const li = document.createElement('li'); li.className = 'none'; li.textContent = t('No city by that name'); ul.append(li); }
  ul.hidden = false;
}
let cityT = null, citySeq = 0;
$('cityQ').oninput = () => {
  clearTimeout(cityT);
  const q = $('cityQ').value.trim(), ql = q.toLowerCase();
  if (q.length < 2) { $('cityRes').hidden = true; return; }
  const local = (CITIES || []).filter(c => [c.en, c.he, c.cen, c.che].some(n => n && n.toLowerCase().includes(ql)))
    .map(c => ({ name: LANG === 'he' ? c.he : c.en, where: LANG === 'he' ? c.che : c.cen, lat: c.lat, lon: c.lon, tz: c.tz }));
  cityPaint(local);
  const seq = ++citySeq;
  cityT = setTimeout(async () => {
    let found = null;
    try { const r = await fetch('/api/city?q=' + encodeURIComponent(q) + '&lang=' + LANG); if (r.ok) found = (await r.json()).found; } catch (e) {}
    if (seq !== citySeq || !found) return;          // typed on, or no network: the list it has stays
    const seen = new Set(local.map(cityKey));
    cityPaint(local.concat(found.filter(c => !seen.has(cityKey(c)))));
  }, 350);
};
$('cityQ').onkeydown = e => { if (e.key === 'Escape') { $('cityQ').value = ''; $('cityRes').hidden = true; } };
document.addEventListener('click', e => { if (!e.target.closest('.cityPick')) $('cityRes').hidden = true; });


// ---------- the week in the sky and the Hebrew date, on the home page (sky.py events_week and hebrew_date) ----------
// The Moon's quarters, the peaks of the meteor showers and the lunar eclipses of the coming week, worked out here
// with the same short formulas as the sky. Solar eclipses are left out: whether one is seen from the city takes more
// than these formulas, and the device's own (astronomy-engine) is not in the browser.
const QUARTERS = [['New moon', 'ירח חדש'], ['First quarter', 'רבע ראשון'], ['Full moon', 'ירח מלא'], ['Last quarter', 'רבע אחרון']];
const SHOWER_HE = { Quadrantids: 'הקואדרנטידים', Lyrids: 'הלירידים', 'Eta Aquariids': 'האקוורידים-אטא', Perseids: 'הפרסאידים',
                    Draconids: 'הדרקונידים', Orionids: 'האוריונידים', Leonids: 'הליאונידים', Geminids: 'הג׳מינידים', Ursids: 'האורסידים' };
function moonSun(ms) {          // the Moon's elongation from the Sun, its ecliptic latitude, and the Sun's longitude
  const d = ms / 86400000 + 2440587.5 - 2451545, T = d / 36525, M = (357.52911 + 35999.05029 * T) * RAD;
  const sunLam = wrap360(280.46646 + 36000.76983 * T + (1.914602 - 0.004817 * T) * Math.sin(M) + 0.019993 * Math.sin(2 * M));
  const Lm = 218.316 + 13.176396 * d, Mm = (134.963 + 13.064993 * d) * RAD, F = (93.272 + 13.229350 * d) * RAD,
        D = (297.850 + 12.190749 * d) * RAD, Ms = (357.529 + 0.98560028 * d) * RAD;
  const lam = wrap360(Lm + 6.289 * Math.sin(Mm) + 1.274 * Math.sin(2 * D - Mm) + 0.658 * Math.sin(2 * D) + 0.214 * Math.sin(2 * Mm) - 0.186 * Math.sin(Ms));
  return { el: wrap360(lam - sunLam), beta: 5.128 * Math.sin(F), sunLam };
}
let WEEK = null;
function weekEvents(now) {
  if (WEEK && now - WEEK.at < 3600000 && WEEK.city === SKY_CITY.name) return WEEK.list;
  const out = [], H = 3600000, from = now - 86400000, to = now + 7 * 86400000;
  const cross = (f, target, a, b) => {           // the moment f(t) passes target between a and b, by halving
    for (let i = 0; i < 24; i++) { const m = (a + b) / 2; if (((f(m) - target + 540) % 360) - 180 < 0) a = m; else b = m; }
    return (a + b) / 2;
  };
  let prev = moonSun(from);
  for (let t = from + H; t <= to; t += H) {
    const cur = moonSun(t);
    for (let q = 0; q < 4; q++) {
      const target = q * 90, d0 = ((prev.el - target + 540) % 360) - 180, d1 = ((cur.el - target + 540) % 360) - 180;
      if (d0 < 0 && d1 >= 0) {
        const at = cross(x => moonSun(x).el, target, t - H, t);
        out.push([at, 'moon', { q }]);
        const b = Math.abs(moonSun(at).beta);
        if (q === 2 && b < 1.5) {               // a full Moon near the node: the Earth's shadow reaches it
          out.push([at, 'lunar', { kind: b < 0.4 ? 'total' : b < 0.9 ? 'partial' : 'penumbral', up: skyCompute(at).moon[1] > 0 }]);
        }
      }
    }
    for (const [n, peak, , , zhr] of SHOWERS) {
      const d0 = ((prev.sunLam - peak + 540) % 360) - 180, d1 = ((cur.sunLam - peak + 540) % 360) - 180;
      if (d0 < 0 && d1 >= 0) out.push([t, 'meteor', { n, zhr }]);
    }
    prev = cur;
  }
  out.sort((a, b) => a[0] - b[0]);
  WEEK = { at: now, city: SKY_CITY.name, list: out };
  return out;
}
const LUNAR_NAME = { total: ['Total lunar eclipse', 'ליקוי ירח מלא'], partial: ['Partial lunar eclipse', 'ליקוי ירח חלקי'], penumbral: ['Penumbral lunar eclipse', 'ליקוי ירח חצי-צל'] };
function eventText([when, kind, o]) {
  const he = LANG === 'he', d = new Date(when);
  const date = d.toLocaleDateString(loc() || [], { weekday: 'short', day: 'numeric', month: 'short' });
  let text = '';
  if (kind === 'moon') text = QUARTERS[o.q][he ? 1 : 0];
  else if (kind === 'lunar') text = LUNAR_NAME[o.kind][he ? 1 : 0] + (he ? (o.up ? ', נראה מכאן' : ', מתחת לאופק כאן') : (o.up ? ', visible here' : ', below the horizon here'));
  else if (kind === 'meteor') text = he ? 'שיא מטר ' + SHOWER_HE[o.n] + ', עד ' + o.zhr + ' מטאורים בשעה' : o.n + ' at their peak, up to ' + o.zhr + ' an hour';
  return [text, date];
}
// the Hebrew date from the browser's own Hebrew calendar; after sunset it is the next day's, as on the device
function gematria(n) {
  if (!(n > 0)) return '';
  const L = [[400, 'ת'], [300, 'ש'], [200, 'ר'], [100, 'ק'], [90, 'צ'], [80, 'פ'], [70, 'ע'], [60, 'ס'], [50, 'נ'], [40, 'מ'],
             [30, 'ל'], [20, 'כ'], [10, 'י'], [9, 'ט'], [8, 'ח'], [7, 'ז'], [6, 'ו'], [5, 'ה'], [4, 'ד'], [3, 'ג'], [2, 'ב'], [1, 'א']];
  let out = '';
  for (const [v, ch] of L) { while (n >= v) { if (n === 15 || n === 16) { out += 'ט' + (n === 15 ? 'ו' : 'ז'); n = 0; break; } out += ch; n -= v; } }
  return out.length > 1 ? out.slice(0, -1) + '״' + out.slice(-1) : out + '׳';
}
function hebrewDate() {
  const now = new Date(), sun = skyCompute(now.getTime()).sun[1];
  const day = new Date(now.getTime() + (now.getHours() >= 12 && sun < -0.833 ? 86400000 : 0));
  try {
    if (LANG !== 'he') return new Intl.DateTimeFormat('en-u-ca-hebrew', { day: 'numeric', month: 'long', year: 'numeric' }).format(day);
    // in Hebrew in letters, as the device writes it: י״ג בכסלו תשפ״ז
    const parts = new Intl.DateTimeFormat('he-IL-u-ca-hebrew', { day: 'numeric', month: 'long', year: 'numeric' }).formatToParts(day);
    const get = k => (parts.find(p => p.type === k) || {}).value || '';
    return gematria(parseInt(get('day'), 10)) + ' ב' + get('month').replace(/^ב/, '') + ' ' + gematria(parseInt(get('year'), 10) % 1000);
  } catch (e) { return ''; }
}
function paintSkyWeek() {
  const hd = $('clockH'); if (hd) hd.textContent = hebrewDate();
  const box = $('skyWeek'); if (!box) return;
  box.hidden = theme !== 'sky';
  if (theme !== 'sky') return;
  const now = Date.now(), list = weekEvents(now).filter(e => e[0] > now - 86400000).slice(0, 3), ul = $('skyWeekList');
  ul.innerHTML = '';
  if (!list.length) { const e = document.createElement('div'); e.className = 'det'; e.textContent = t('Nothing special in the sky this week'); ul.appendChild(e); return; }
  const tb = document.createElement('table');
  list.forEach(ev => { const [text, date] = eventText(ev), tr = document.createElement('tr'), a = document.createElement('td'), b = document.createElement('td');
    a.className = 'det'; a.textContent = date; b.textContent = text; tr.append(a, b); tb.appendChild(tr); });
  ul.appendChild(tb);
}
setInterval(paintSkyWeek, 60000);


// ---------- the classic look, as the device draws it (sky.classic): a plain night or cream color, a wide hill and
// stars that blink, spread over the whole screen; the same 300 places as the device's (_CSTARS, seeds 7, 1007, 2007)
const CSTARS = [[0.3238,0.8559,1.277],[0.2267,0.5198,5.607],[0.463,0.1802,1.715],[0.5714,0.671,0.877],[0.4524,0.3669,3.266],[0.4746,0.3385,0.607],[0.259,0.9055,2.679],[0.1068,0.5155,1.987],[0.9652,0.1038,4.579],[0.3615,0.3648,4.649],[0.522,0.4813,1.255],[0.1813,0.394,3.359],[0.6771,0.0343,5.244],[0.9056,0.1127,3.904],[0.1649,0.5311,5.269],[0.9582,0.1324,3.349],[0.9249,0.4886,2.412],[0.7123,0.7971,2.962],[0.377,0.2098,3.514],[0.7473,0.0256,0.75],[0.6485,0.0203,0.682],[0.113,0.4626,2.237],[0.5481,0.6044,4.537],[0.5391,0.9579,1.8],[0.0123,0.7009,4.184],[0.0774,0.3867,5.215],[0.5703,0.9586,2.587],[0.5289,0.8231,0.486],[0.5487,0.7607,5.127],[0.3287,0.4159,5.528],[0.682,0.0843,1.602],[0.6395,0.113,0.565],[0.2099,0.6759,6.008],[0.4586,0.3047,2.406],[0.381,0.4431,0.268],[0.6394,0.2495,4.914],[0.0386,0.9557,3.04],[0.4085,0.7979,5.832],[0.2719,0.9196,5.668],[0.8883,0.4611,3.505],[0.3518,0.079,3.993],[0.5482,0.2679,1.82],[0.0669,0.9984,3.294],[0.4975,0.322,3.73],[0.2435,0.047,1.299],[0.9784,0.9383,5.966],[0.6171,0.7528,1.84],[0.9136,0.1244,1.361],[0.0903,0.0863,1.074],[0.9659,0.1118,5.636],[0.0426,0.8365,5.989],[0.5808,0.3016,0.962],[0.2242,0.0416,2.631],[0.3078,0.2449,3.623],[0.4945,0.5339,2.281],[0.928,0.1161,5.559],[0.4451,0.1991,5.265],[0.4762,0.2484,4.461],[0.4147,0.8934,3.944],[0.0708,0.8883,4.486],[0.0748,0.0147,0.577],[0.7417,0.4208,4.895],[0.6842,0.9506,2.282],[0.9098,0.3475,2.461],[0.3238,0.1118,0.012],[0.0734,0.815,2.17],[0.2798,0.3211,5.557],[0.8597,0.8096,4.129],[0.4508,0.4364,5.849],[0.3706,0.3569,1.232],[0.7991,0.6734,2.174],[0.8145,0.0948,6.107],[0.1453,0.5369,2.87],[0.2715,0.7959,0.258],[0.5059,0.4746,2.987],[0.1447,0.19,4.695],[0.4962,0.2158,6.252],[0.7315,0.6455,2.737],[0.1996,0.6434,0.575],[0.7915,0.9154,3.964],[0.146,0.1998,0.809],[0.3975,0.5336,3.551],[0.0811,0.3126,5.849],[0.2037,0.4529,1.572],[0.0835,0.3595,1.853],[0.421,0.6022,4.957],[0.9123,0.3391,2.706],[0.5468,0.5433,0.324],[0.7602,0.2135,3.53],[0.3706,0.6331,0.122],[0.1945,0.5261,0.521],[0.3564,0.1766,1.486],[0.404,0.4044,5.298],[0.1457,0.9782,4.813],[0.5812,0.3582,4.544],[0.1482,0.7305,1.893],[0.9791,0.4013,4.902],[0.96,0.2539,1.155],[0.8781,0.7641,0.921],[0.7107,0.457,2.403],[0.2465,0.6622,4.886],[0.1305,0.2448,4.972],[0.2796,0.3878,2.492],[0.9343,0.4768,0.716],[0.8272,0.2176,2.187],[0.4812,0.2814,0.592],[0.0306,0.0278,0.069],[0.2409,0.5297,6.25],[0.8959,0.2696,2.229],[0.8214,0.8055,3.596],[0.2401,0.4591,1.207],[0.711,0.2298,2.708],[0.9263,0.0567,1.111],[0.5149,0.5966,5.976],[0.0873,0.6149,5.641],[0.51,0.4641,2.465],[0.0524,0.2802,4.436],[0.9608,0.9111,0.057],[0.9001,0.1513,1.974],[0.5726,0.2666,1.564],[0.0446,0.4979,0.775],[0.94,0.0749,0.736],[0.5861,0.8841,0.975],[0.5198,0.5424,1.424],[0.3154,0.9457,3.977],[0.4124,0.5404,2.812],[0.4938,0.4075,0.261],[0.4841,0.995,2.893],[0.6695,0.5445,3.824],[0.5757,0.033,1.061],[0.0724,0.3991,3.602],[0.1934,0.2887,3.549],[0.0015,0.8952,4.125],[0.7716,0.9401,3.607],[0.5173,0.403,5.732],[0.5826,0.067,5.886],[0.9064,0.6662,3.255],[0.4483,0.5105,5.523],[0.8705,0.1953,2.376],[0.1333,0.7153,5.525],[0.6052,0.884,1.054],[0.4035,0.4377,5.622],[0.0711,0.5709,4.966],[0.8238,0.1377,2.378],[0.7066,0.1391,3.767],[0.9777,0.563,6.102],[0.9934,0.0639,6.229],[0.2031,0.9717,5.734],[0.5809,0.1887,0.127],[0.4878,0.6081,4.024],[0.6116,0.5724,4.858],[0.6843,0.7572,3.447],[0.3945,0.1884,2.002],[0.1225,0.4439,1.779],[0.5182,0.9632,5.589],[0.0537,0.4724,3.477],[0.5414,0.0623,3.304],[0.0953,0.1665,1.874],[0.0168,0.8174,5.694],[0.1787,0.6538,0.806],[0.2288,0.8117,3.74],[0.7456,0.6081,5.155],[0.2555,0.8484,2.085],[0.7874,0.0457,5.357],[0.7816,0.7239,1.488],[0.3525,0.547,6.299],[0.3241,0.4172,4.237],[0.8041,0.2199,0.331],[0.444,0.4347,2.276],[0.0297,0.7824,1.069],[0.9678,0.3927,4.581],[0.9486,0.5944,4.522],[0.9015,0.5697,2.168],[0.1442,0.3851,1.04],[0.5809,0.3627,0.916],[0.4521,0.6745,1.738],[0.1079,0.3724,3.172],[0.2759,0.5117,0.292],[0.9002,0.2569,5.962],[0.3423,0.2637,0.661],[0.3512,0.7262,0.786],[0.7897,0.5827,4.942],[0.4834,0.5671,0.468],[0.0746,0.4504,3.664],[0.7592,0.414,1.052],[0.3733,0.7448,5.454],[0.5618,0.3082,6.145],[0.8149,0.6258,2.42],[0.5955,0.3051,4.229],[0.6494,0.1667,0.664],[0.5399,0.922,4.065],[0.053,0.3166,4.555],[0.3442,0.9251,6.0],[0.0456,0.9542,2.131],[0.0671,0.1938,4.799],[0.7639,0.3108,0.105],[0.0908,0.8139,3.377],[0.3969,0.3804,5.98],[0.4344,0.6528,3.567],[0.0086,0.3342,5.87],[0.506,0.7131,4.432],[0.2791,0.0284,0.762],[0.557,0.8281,0.398],[0.3847,0.0735,4.578],[0.5649,0.292,3.178],[0.3963,0.79,3.236],[0.1521,0.5143,1.892],[0.5173,0.9917,5.667],[0.044,0.441,1.385],[0.8588,0.5313,3.7],[0.9603,0.9601,1.122],[0.3004,0.543,0.539],[0.6982,0.8591,4.207],[0.7475,0.2685,3.722],[0.2455,0.0593,4.709],[0.7788,0.5691,1.345],[0.3321,0.949,4.699],[0.0638,0.1038,4.634],[0.7,0.376,1.159],[0.4841,0.4568,0.498],[0.3991,0.6141,5.149],[0.9196,0.1226,1.785],[0.5288,0.1272,2.796],[0.705,0.5534,1.048],[0.8545,0.3788,5.007],[0.281,0.5774,4.709],[0.6825,0.3142,3.164],[0.3419,0.9665,4.96],[0.3468,0.9086,1.631],[0.6732,0.5334,3.468],[0.6225,0.1487,0.386],[0.7959,0.0261,4.473],[0.1187,0.0747,1.606],[0.8639,0.6479,4.807],[0.6882,0.6018,3.749],[0.3354,0.0792,3.192],[0.978,0.7292,2.798],[0.9462,0.2748,3.474],[0.1258,0.5381,0.838],[0.9271,0.1664,4.137],[0.4583,0.7739,3.829],[0.8368,0.5679,1.844],[0.2711,0.5023,1.969],[0.3876,0.1461,2.976],[0.4448,0.6992,0.291],[0.7769,0.7896,0.954],[0.5382,0.7326,2.873],[0.3748,0.4343,1.18],[0.0553,0.3883,5.668],[0.4889,0.547,6.157],[0.3171,0.51,0.206],[0.6537,0.1372,0.415],[0.0396,0.3857,0.688],[0.2107,0.0905,1.64],[0.4334,0.0774,1.912],[0.3132,0.1919,5.742],[0.7421,0.9667,0.302],[0.6219,0.123,6.295],[0.8093,0.0061,0.301],[0.9661,0.9721,5.958],[0.1977,0.0651,3.367],[0.7554,0.0839,1.066],[0.0399,0.7388,3.593],[0.8469,0.5691,1.759],[0.4836,0.3473,2.688],[0.9789,0.2266,1.71],[0.1921,0.8665,6.261],[0.1445,0.1181,4.528],[0.7596,0.6525,5.997],[0.3729,0.249,2.493],[0.9014,0.2215,2.199],[0.9069,0.0606,0.89],[0.4104,0.7332,2.83],[0.3096,0.8891,4.82],[0.0199,0.2199,2.003],[0.6717,0.0542,1.078],[0.7249,0.327,0.47],[0.0328,0.4972,2.247],[0.5808,0.2519,4.083],[0.4918,0.3347,2.41],[0.556,0.4454,4.168],[0.9349,0.8495,3.925],[0.8494,0.5747,4.407],[0.5427,0.8513,4.054],[0.6584,0.5729,5.234],[0.768,0.4125,1.885],[0.4776,0.302,3.576],[0.1761,0.8942,5.448],[0.8621,0.0961,1.761],[0.0731,0.4747,3.139],[0.5254,0.4391,2.914],[0.2058,0.9537,3.812],[0.3641,0.3218,0.951],[0.5977,0.3607,2.957],[0.3987,0.8367,5.882],[0.9652,0.8384,5.364],[0.0317,0.366,0.766],[0.1339,0.3969,3.491],[0.1826,0.1707,1.157],[0.4298,0.7854,3.042]];
// classic, classic light, or (auto) one of them by the real sunset and sunrise over the city chosen (sky.is_dark)
function effectiveLook() {
  if (themeGroup(theme) !== 'classic') return theme;
  return DARK_MQ.matches ? 'classic' : 'classicLight';
}
function classicDraw(ts) {
  const c = $('stars'), dpr = Math.min(2, devicePixelRatio || 1);
  if (c.width !== Math.round(innerWidth * dpr) || c.height !== Math.round(innerHeight * dpr)) { c.width = Math.round(innerWidth * dpr); c.height = Math.round(innerHeight * dpr); }
  const x = c.getContext('2d'), W = c.width, Hh = c.height, k = Hh / 480, t = ts / 1000;
  const dark = document.documentElement.dataset.theme === 'classic';
  x.fillStyle = dark ? 'rgb(13,20,36)' : 'rgb(245,241,232)'; x.fillRect(0, 0, W, Hh);
  x.fillStyle = dark ? 'rgba(34,49,79,.55)' : 'rgba(226,216,196,.9)';
  x.beginPath(); x.ellipse(W / 2, Hh * 0.55 + Hh / 2, W / 2 + 200 * k, Hh / 2, 0, 0, 6.283); x.fill();
  const vw = W / k, n = Math.min(CSTARS.length, Math.round(110 * vw / 1120 * 380 / 440)), sz = Math.max(1, Math.round(2 * k));
  for (let i = 0; i < n; i++) {
    const [u, v, p] = CSTARS[i], px = u * W, py = (16 + v * (380 - 16)) * k;
    if (dark) { const val = Math.round(150 + 80 * Math.sin(t * 1.6 + p)); x.fillStyle = 'rgb(' + val + ',' + val + ',' + Math.min(255, val + 20) + ')'; }
    else x.fillStyle = 'rgba(200,160,90,' + (0.25 + 0.2 * Math.sin(t * 1.6 + p)) + ')';
    x.fillRect(Math.round(px), Math.round(py), sz, sz);
  }
}

// ---------- start ----------
starsInit();
sceneReady = true;
document.querySelectorAll('[data-mascot]').forEach(e => e.innerHTML = MASCOT);
sayPlain();
routeNow();
onTheme();
paintSkyWeek();
paintRec();
addEventListener('resize', () => girlsWake());


// ---------- the loop ----------
async function tick() {
  try {
    const s = await getJSON(document.visibilityState === 'visible' ? '/state?seen' : '/state', { cache: 'no-store' });
    if (!s) return;
    const ev = s.live || [];
    if (lastLiveId === null) lastLiveId = ev.length ? ev[ev.length - 1][0] : 0;   // no replay of old presses
    const fresh = ev.filter(e => e[0] > lastLiveId);
    if (fresh.length) lastLiveId = fresh[fresh.length - 1][0];
    state = s;
    if (live && s.mode === 'idle' && !replay) fresh.forEach(e => heard(e[1]));
    if (s.volume != null && Date.now() - volTouched > 2000) { $('vol').value = s.volume; $('volTxt').textContent = s.volume + '%'; }
    $('pedalBtn').classList.toggle('feet', !!s.pedal);
    if (s.octave != null) { $('octDev').style.display = ''; $('octVal').textContent = t('Octave') + ' ' + s.octave; }
    if (DEVMODE) buildExt(s.ext);
    if (DEVMODE && s.octave != null && s.octave !== devOct) {      // the device's keys moved: so does the keyboard on the screen
      devOct = s.octave; FIRST = 12 * (devOct + 1); LAST = FIRST + DEVKEYS - 1;
      pcBaseMin = pcBaseMax = pcBase = FIRST;
      buildKeys(); layout();
    }
    paintPedal();
    if (lastNotice === null) lastNotice = s.notice[0];
    else if (s.notice[0] !== lastNotice) { lastNotice = s.notice[0]; if (s.mode === 'idle' && !/^🏁/.test(s.notice[1])) toast(noEmoji(titles(s.notice[1].split('\\n')[0]))); }
    if (s.summary && (!lastSummary || s.summary.id !== lastSummary)) { lastSummary = s.summary.id; showSummary(s.summary); }
    paint(s); paintListen();
  } catch (e) { /* the engine restarted, the next tick catches up */ }
}
loadOverview();
setInterval(tick, 100);
setInterval(() => { if (state.mode === 'idle') loadOverview(); }, 30000);
tick();
</script>
</body>
</html>"""


if __name__ == "__main__":
    Engine().run()
