#!/usr/bin/env python3
"""armonico_pi.py - the keys and the sound of the Armonico Pi device.

One process, so a key sounds with no hop between programs:

  * 13 keys and 4 buttons on GPIO, read with gpiozero (pull-up inside the Pi,
    a press pulls the pin to ground).
  * One ALSA sequencer client named "Armonico Pi" (MIDI_DEVICE in config.env), with one
    port that sends the keys and takes notes in. The bridge and the lesson engine find
    it by that name, exactly like a USB keyboard. What is written to it is played and is
    never sent back out, so nothing hears its own notes.
  * The lesson engine plays through amidi on a virtual raw MIDI device (snd-virmidi,
    AMIDI_DEVICE in config.env). This process listens to that device too, so the demos,
    the band, the keys of the lesson screen, its pedal and its volume all sound here.
  * A small sampler with a mixer of its own on SDL's default output (class SdlOut), from the Salamander Grand samples in the project
    (lossless, device/samples), rendered once to one WAV per key by "armonico_pi.py prepare".
    The other voices and the drums (device/samples/gm, rendered from FluidR3_GM) play on the
    same mixer, so nothing else runs for them: one voice for each of the 16 General MIDI
    families, chosen by a song's program change, and the drum kit on channel 10.

The stop button: one of the 4 buttons or one of the 13 keys, chosen on the device's screen
or the lesson screen (settings.json "stop_button": ok, up, down, menu, or key:0 to key:12
from C, ✓ by default). While the alarm rings or a song plays it only stops them (pianoDevice/stop)
and does nothing else, so a key chosen for it does not sound then; the rest of the time it
is an ordinary button or key.

The buttons are not notes. They go to MQTT for the screen:
  pianoDevice/device/button        menu | down | up | ok, and menu:hold ... after 0.8 s
  pianoDevice/device/button/up     the name of a button let go (☰ and ✓ held together on About)
  pianoDevice/device/power         down / up: the power button went down or came up (the lock times its hold by them);
                                   press: a short press, the screen locks; hold: held 1.2 seconds, the power menu
  pianoDevice/device/octave        the octave of the keys, retained
Commands it takes:
  pianoDevice/device/octave/set    1 to 7, or +1 / -1
  pianoDevice/device/expect        the note a lesson waits for: its key sounds at its height. -1 in a lesson
                             that waits for none yet, empty when it is over; dropped after 10 s unsent
  pianoDevice/device/pedal/set     on | off: the sustain pedal, a switch in the settings
  pianoDevice/device/test          on | quiet | off: the hardware test is open. The keys then also say which key
                             they are (pianoDevice/device/test/key, 0 to 12), and a USB keyboard only says what
                             it played (pianoDevice/device/test/usb, JSON {"name", "note"}): it does not play.
                             quiet is the full check's guided steps: the same, and the keys play nothing
                             either, and the power button held 4 seconds does not shut down
  pianoDevice/device/keys/set      on | off, retained: the keys play or are silent (the screen's "Play with"
                             setting); the stop key still stops the alarm and songs when they are off
  pianoDevice/device/keyboard/set  retained JSON {"mode": internal|external|both, "name": "...",
                             "out": auto|device|keyboard|both}: which keyboard plays (the keys or a USB
                             MIDI keyboard by its ALSA name), and where the sound comes out while a USB
                             keyboard is chosen: these speakers, the keyboard's own, or both; auto is the
                             keyboard's own when it takes MIDI in (it has a sound), else these speakers
And it tells:
  pianoDevice/device/keyboards     retained JSON list of the USB MIDI keyboards connected now

  python3 armonico_pi.py            run (the armonico-device service)
  python3 armonico_pi.py prepare    render the samples and the fonts (the installer runs it)
"""
import collections
import shutil
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui.topics import TOPICS   # noqa: E402  pianoDevice on the device (lessons/piano_topics.py)
from ui.threads import name_threads   # noqa: E402  every thread named in the OS (top -H, the load test)

name_threads()

ENV = os.environ
APP_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(ENV.get("DATA_DIR", "/var/lib/armonico"))
DEV_DIR = DATA_DIR / "device"
SAMPLE_DIR = DEV_DIR / "samples"
FONT_DIR = DEV_DIR / "fonts"
SETTINGS_FILE = DEV_DIR / "settings.json"      # shared with the screen
SOURCE_SAMPLES = APP_DIR / "lessons" / "sounds" / "piano"
# The same recordings without loss (FLAC, 48 kHz, device/samples/SOURCE.md): the device renders
# from these, and from the lesson screen's MP3s only when one is missing
DEVICE_SAMPLES = APP_DIR / "device" / "samples"
GM_SAMPLES = DEVICE_SAMPLES / "gm"                 # the other voices and the drums (gm/SOURCE.md)
GM_DIR = DEV_DIR / "gm"                           # the same as WAV, written by prepare
# The 16 General MIDI families (programs 0-7, 8-15 ...): the folder of each, the grand piano first
FAMILIES = ("piano", "01-vibraphone", "02-organ", "03-guitar", "04-bass", "05-violin", "06-strings",
            "07-trumpet", "08-sax", "09-flute", "10-lead", "11-pad", "12-atmosphere", "13-kalimba",
            "14-steeldrums", "15-birds")
SOURCE_FONTS = APP_DIR / "lessons" / "fonts"

NAME = ENV.get("MIDI_DEVICE", "Armonico Pi")
MQTT_HOST = ENV.get("MQTT_HOST", "localhost")
MQTT_PORT = int(ENV.get("MQTT_PORT", "1883"))
MQTT_USER = ENV.get("MQTT_USER", "")
MQTT_PASS = ENV.get("MQTT_PASS", "")

# The wiring (the "Armonico Pi wiring" page): BCM numbers, the keys in the order C, C#, D ... B
def _env_int(key, default):
    """An optional number from config.env, which is edited by hand too: one that is not a number keeps
    the default and says so, instead of stopping the device's service in a loop."""
    try:
        return int(ENV.get(key) or default)
    except ValueError:
        print(f"{key}={ENV.get(key)!r} is not a number: {default} is used", flush=True)
        return default


TOUCH_PORT = _env_int("DEVICE_TOUCH_PORT", 47130)   # keys touched on the screen, from this machine
# the keys, the buttons and the power button straight to the screen on this machine (14.12.2026: they went only
# through the broker, so a broker away, refusing the login or slow, left every press unseen while Linux saw it)
EVENT_PORT = _env_int("DEVICE_EVENT_PORT", 47131)
POWER_ASK = 1.2              # seconds the power button is held before the screen asks to shut down (4: it shuts down)
LOCAL_TOPICS = ("/device/button", "/device/button/up", "/device/power", "/device/key", "/device/test/key", "/device/usbnote")
# ... and the screen's messages to this service, the other way (control_local)
CONTROL_TOPICS = ("/device/keys/set", "/device/test", "/device/keyboard/set", "/device/expect", "/game/keymap",
                  "/device/octave/set", "/device/pedal/set")
KEY_PINS = [int(p) for p in ENV.get("DEVICE_KEY_PINS", "15,23,27,24,10,7,9,5,25,13,11,17,18").split(",")]
BUTTON_PINS = dict(x.split(":") for x in ENV.get("DEVICE_BUTTON_PINS", "menu:21,down:8,up:6,ok:12").split(","))
VELOCITY = _env_int("DEVICE_VELOCITY", 127)   # tact switches have no touch: every press is this loud, full by default
OCTAVE = _env_int("DEVICE_OCTAVE", 4)          # 4: the first key is middle C (60)
# seconds the level must hold before a press or a release counts (lgpio's debounce). A tact switch usually
# settles in 1 to 6 ms, but a cheap or worn one, or a printed key that rocks on it, chatters up to 20 ms, and
# at 8 ms a key now and then played twice
BOUNCE = 0.020
REPRESS = 0.040                                      # a press this soon after the same key let go is its chatter
HOLD = 0.8                                           # a button held this long is a second action
BUTTON_SURE = 0.05                                   # a button still down this long is a press (button_pressed)
GPIO_RETRY = 5                                       # seconds between two tries of the pins not taken yet
GPIO_TRIES = 24                                      # ... for 2 minutes

LOW, HIGH = 21, 108                                  # A0 to C8, the range of the samples
RELEASE_MS = 220                                     # a released key fades this fast, like a damper
VOICES = 40
# The pedal. A key let go under the pedal rings on, but no longer to the end of its sample: the
# samples' tails are lifted for a key that is held (see prepare), and under a pedal that stays down
# (the device's pedal is a switch) every note piled up on the others. Such a note now dies away
# over PEDAL_DECAY seconds. And on the device's own channel the pedal is "smart": a note played
# after a pause of SMART_GAP seconds lets the notes left ringing go in SMART_FADE seconds, as a
# foot lifted and pressed again between two phrases. Notes played closer than that still ring together.
PEDAL_DECAY = 3.0
SMART_GAP = 0.6
SMART_FADE = 0.35
# Many notes at once are turned down together, so they never add up past the top and crackle:
# up to LIMIT_VOICES ringing notes nothing changes, above that the level goes down by the square root.
LIMIT_VOICES = 6
# The other voices and the drums: notes made from their samples when first played, kept in memory
# up to GM_BUDGET bytes, the least recently played let go first. The grand piano is not counted.
# 22.12.2026 ("everything for the Pi 3: comments only, not fitted to it"): the device is for a Pi 4 or 5
# try:
#     import lowpower                                       # device/lowpower.py
#     _LOW = lowpower.is_low()
# except ImportError:
#     _LOW = False
_LOW = False
# the other voices' notes kept in memory, least recently played given up first: 24 MB on a 1 GB Pi (a voice
# not played for a while is made again from its file, in a few ms, the next time), 64 MB elsewhere
GM_BUDGET = (24 if _LOW else 64) * 1024 * 1024
# The keys and the keys touched on the screen sound on a sampler channel of their own. The lesson
# engine's output comes in on channels 0 and up, and it ends lessons, replays and the band with
# "pedal up" on them: on channel 0 that let go of the device's pedal while the screen still said on,
# and the pedal was never heard. The MIDI the keys send out is still on channel 0.
DEV_CH = 13
MAP_CH, OCT_CC = 11, 20   # a lesson's melody heard through the keys' map, and the octave sent before a note (piano_game)
FX_CH = 14            # the anime theme's feeling sounds: heard here or on the USB keyboard, never sent on (fxon)
FX_VELOCITY = 72
# A USB keyboard sounds on sampler channels of its own, 16 + its MIDI channel: on channel 0 the lesson
# engine's "pedal up" and "all notes off" let go of the notes the player held, and a song's note at
# the same height cut the player's own.
USB_CH = 16
# The note a lesson waits for (pianoDevice/device/expect) is sent again every 3 s during a lesson (-1 while
# it waits for none): one not heard of for this long is a lesson that ended without its last word.
EXPECT_TTL = 10

def _mqtt_nodelay(sock):
    """The broker's connection sends each message at once. Never fails: a websocket or a closed socket is left as it is."""
    try:
        import socket
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    except Exception:
        pass



def edge_time(button=None, now=None):
    """When a key's level changed, on time.monotonic()'s clock (20.12.2026). lgpio stamps each edge in the kernel
    (nanoseconds since boot, the clock time.monotonic() reads on a current kernel), BOUNCE after the level settled,
    and gpiozero keeps it in the button's _last_changed before it calls when_pressed. The callback itself runs on
    a thread of this program, which the sound's thread can hold back a varying few milliseconds: stamped there, a
    key played on its note was judged now early, now late. A time that is not a recent past one (an older gpiozero,
    or a kernel whose edges carry the Unix time) is not believed: the callback's own time is used, as before."""
    now = time.monotonic() if now is None else now
    edge = getattr(button, "_last_changed", None)
    if isinstance(edge, (int, float)) and 0.0 <= now - edge <= 0.5:
        return float(edge)
    return now


def log(msg):
    print(msg, flush=True)


# The bridge's flags on this machine (bridge/piano_bridge.sh, RUN_DIR in its unit): they say whether the
# alarm or a song plays when the broker cannot. The folder belongs to the same user, so they can be read.
RUN_DIR = Path(ENV.get("RUN_DIR") or f"/run/{APP_DIR.name}")
PLAY_FLAGS = ("piano_alarm_active", "piano_song_active")


def local_playing():
    """True or False from the bridge's flags, None when they cannot be read (no bridge on this machine)."""
    try:
        if not RUN_DIR.is_dir():
            return None
        return any((RUN_DIR / f).exists() for f in PLAY_FLAGS)
    except OSError:
        return None


# Written by the screen program once its screen is open ("<pid> <driver>"), and as "exit <pid>" just
# before it ends on purpose (device/session.sh, screen.py): a pid that is gone without that word is a
# screen that crashed or was stopped.
SCREEN_READY = Path(ENV.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / f"{APP_DIR.name}-screen.ready"


def read_screen_ready():
    """(pid, ended on purpose) from the screen's file, (None, False) when there is none."""
    try:
        parts = SCREEN_READY.read_text().split()
    except OSError:
        return None, False
    if len(parts) >= 2 and parts[0] == "exit" and parts[1].isdigit():
        return int(parts[1]), True
    if parts and parts[0].isdigit():
        return int(parts[0]), False
    return None, False




def load_settings():
    try:
        return json.loads(SETTINGS_FILE.read_text())
    except (OSError, ValueError):
        return {}


def save_settings(**changes):
    """Read, change and write under one lock: the screen and the lesson engine write this file too,
    and without it an octave change could put back a stop button chosen a moment earlier."""
    import fcntl
    try:
        DEV_DIR.mkdir(parents=True, exist_ok=True)
        with open(SETTINGS_FILE.with_suffix(".lock"), "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            data = load_settings()
            data.update(changes)
            tmp = SETTINGS_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=1))
            tmp.replace(SETTINGS_FILE)
    except OSError as e:
        log(f"Settings not saved: {e}")


# ----------------------------------------------------------------------
# prepare: one WAV per key, and the fonts pygame can read
# ----------------------------------------------------------------------
SAMPLE_RATE = 48000                                  # the player's rate (Sampler: pre_init)
SAMPLE_PCS = {0: "C", 3: "Ds", 6: "Fs", 9: "A"}      # the recorded notes, every third semitone


def sample_for(note):
    """The recorded file closest to a note and the semitones to move it: never more than 1.
    The lossless FLAC when it is there, the MP3 otherwise."""
    best = None
    for n in range(note - 1, note + 2):
        if n % 12 in SAMPLE_PCS:
            name = f"{SAMPLE_PCS[n % 12]}{n // 12 - 1}"
            for f in (DEVICE_SAMPLES / f"{name}.flac", SOURCE_SAMPLES / f"{name}.mp3"):
                if f.exists():
                    if best is None or abs(note - n) < abs(note - best[1]):
                        best = (f, n)
                    break
    if best is None:
        return None, 0
    return best[0], note - best[1]


def prepare():
    if not shutil_which("ffmpeg"):
        sys.exit("ffmpeg is missing: sudo apt install ffmpeg")
    SAMPLE_DIR.mkdir(parents=True, exist_ok=True)
    # The recorded notes fall fast: middle C is 22 dB down after one second, so a key held down
    # sounded like a short tap that had stopped. The tail is lifted step by step (12 dB over the
    # first second, 3 more by the third), so a held key keeps ringing as on a piano; the strike
    # itself is untouched. The source is the lossless FLAC: on the lesson screen's MP3s (about
    # 39 kbps) the same lift raised their compression noise with the tail, and the notes sounded
    # harsh. The gain is updated every 64 samples (about 1.3 ms) and not once per decoded frame
    # (about 26 ms), so it rises smoothly, without steps heard as grain.
    # Files rendered by an older recipe are rendered again.
    sustain = "asetnsamples=n=64,volume='pow(10,(12*min(t,1)+3*max(0,min(t-1,2)))/20)':eval=frame"
    # 48 kHz, the rate the player runs at, so a file is loaded as it is (see Sampler._sound). The same
    # sound as before: only the last resampling moved from the player's load to ffmpeg's.
    recipe_text = sustain + " @48000 flac"
    recipe = SAMPLE_DIR / "recipe.txt"
    try:
        old = recipe.read_text()
    except OSError:
        old = ""
    if old != recipe_text:
        for f in SAMPLE_DIR.glob("*.wav"):
            f.unlink()
    jobs = []
    for note in range(LOW, HIGH + 1):
        out = SAMPLE_DIR / f"{note}.wav"
        if out.exists():
            continue
        src, shift = sample_for(note)
        if src is None:
            continue
        # Moving the pitch by resampling also changes the length a little (6% for a semitone),
        # which a piano note hides. 7 seconds, faded at the end, keeps the memory small:
        # 88 mono files are about 50 MB.
        rate = (48000 if src.suffix == ".flac" else 44100) * 2 ** (shift / 12)
        af = f"asetrate={rate:.2f},aresample={SAMPLE_RATE},atrim=0:7,{sustain},afade=t=out:st=5.5:d=1.5"
        jobs.append((src, out, ["-af", af]))
    made = _ffmpeg_all(jobs)
    tmp = recipe.with_name(".recipe.txt.part")
    tmp.write_text(recipe_text)
    tmp.replace(recipe)
    log(f"Samples: {made} rendered, {len(list(SAMPLE_DIR.glob('*.wav')))} in {SAMPLE_DIR}")
    prepare_gm()

    # pygame reads TrueType, not woff2, and the Heebo files are variable fonts: one fixed
    # weight each, Latin and Hebrew merged into one file per weight
    try:
        from fontTools.ttLib import TTFont
        from fontTools.varLib.instancer import instantiateVariableFont
        from fontTools.merge import Merger
    except ImportError:
        sys.exit("fontTools is missing in the venv: pip install fonttools brotli")
    FONT_DIR.mkdir(parents=True, exist_ok=True)
    # Medium and Bold are the weights of the new screens; Regular and ExtraBold stay for the
    # older views. The Hebrew letters are also kept in a file of their own for each new weight,
    # so Hebrew shows even when the two subsets refuse to merge into one file.
    for weight, label in ((400, "Regular"), (800, "ExtraBold"), (500, "Medium"), (700, "Bold")):
        target = FONT_DIR / f"Heebo-{label}.ttf"
        hebrew = FONT_DIR / f"Heebo-Hebrew-{label}.ttf"
        if target.exists() and (weight in (400, 800) or hebrew.exists()):
            continue
        parts = []
        for f in ("heebo-latin.woff2", "heebo-hebrew.woff2"):
            font = TTFont(SOURCE_FONTS / f)
            font = instantiateVariableFont(font, {"wght": weight})
            font.flavor = None
            part = FONT_DIR / f".{f}.{weight}.ttf"
            font.save(part)
            parts.append(str(part))
        if weight in (500, 700):
            shutil.copyfile(parts[1], hebrew)
        try:
            Merger().merge(parts).save(target)
        except Exception as e:                 # merging can refuse two subsets; Latin alone is enough
            log(f"Fonts: merging Heebo-{label} failed ({e}); Latin alone, Hebrew from its own file")
            Path(parts[0]).replace(target)
        for p in parts:
            Path(p).unlink(missing_ok=True)
    absent = [n for n in ("Heebo-Regular.ttf", "Heebo-Medium.ttf", "Heebo-Bold.ttf", "Heebo-Hebrew-Medium.ttf",
                          "Heebo-Hebrew-Bold.ttf") if not (FONT_DIR / n).exists()]
    if absent:
        sys.exit(f"Fonts were not created in {FONT_DIR}: {', '.join(absent)} (Hebrew would show as squares)")
    log(f"Fonts in {FONT_DIR}")


def _ffmpeg_all(jobs):
    """[(src, out, extra ffmpeg args)] made into 48 kHz mono 16-bit WAV, one ffmpeg per processor core at a time
    (one after another, a Pi 3 took minutes for the 361 voices' files). Each goes to a temp file first: an
    install stopped half way left a cut file the next one kept. Returns how many were made; stops at a failure."""
    from concurrent.futures import ThreadPoolExecutor

    def one(job):
        src, out, extra = job
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(f".{out.name}.part")
        r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), *extra, "-ac", "1",
                            "-ar", str(SAMPLE_RATE), "-sample_fmt", "s16", "-f", "wav", str(tmp)])
        if r.returncode != 0:
            tmp.unlink(missing_ok=True)
            return src
        tmp.replace(out)
        return None

    if not jobs:
        return 0
    with ThreadPoolExecutor(max_workers=max(1, min(4, os.cpu_count() or 1))) as pool:
        failed = [s for s in pool.map(one, jobs) if s is not None]
    if failed:
        sys.exit(f"ffmpeg failed on {failed[0]}")
    return len(jobs)


def _sha(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def prepare_gm():
    """The other voices and the drums, from FLAC to WAV as they are (the player reads WAV). The notes
    in between are made when they are first played, so this is quick and small.

    A WAV is made again only when its FLAC's content changed (GM_DIR/sources.json keeps each FLAC's SHA-256).
    It was by the files' times: the installer copies the program with new times, so every update made all
    361 again, minutes on a Pi 3. A WAV already there with no record yet is kept and recorded."""
    import json as _json
    known_file = GM_DIR / "sources.json"
    try:
        known = _json.loads(known_file.read_text())
        known = known if isinstance(known, dict) else {}
    except (OSError, ValueError):
        known = {}
    record, jobs = {}, []
    if GM_SAMPLES.is_dir():
        for src in sorted(GM_SAMPLES.glob("*/*.flac")):
            rel = f"{src.parent.name}/{src.name}"
            out = GM_DIR / src.parent.name / (src.stem + ".wav")
            digest = _sha(src)
            record[rel] = digest
            if out.exists() and known.get(rel, digest) == digest:
                continue
            jobs.append((src, out, []))
    made = _ffmpeg_all(jobs)
    if record:
        GM_DIR.mkdir(parents=True, exist_ok=True)
        tmp = known_file.with_name(".sources.json.part")
        tmp.write_text(_json.dumps(record, sort_keys=True))
        tmp.replace(known_file)
    log(f"Voices and drums: {made} prepared, {len(list(GM_DIR.glob('*/*.wav')))} in {GM_DIR}")


def shutil_which(cmd):
    from shutil import which
    return which(cmd)


# ----------------------------------------------------------------------
# The sampler
# ----------------------------------------------------------------------

def loudness(share):
    """A volume (0 to 1, as the screens set it) as the gain that sounds that loud. The ear hears level in
    decibels, so a straight share barely changed anything until the bottom: 50% was only 6 dB down.
    Cubed, as PulseAudio's own volumes are: 70% is about 9 dB down, 50% 18 dB, 25% 36 dB."""
    share = max(0.0, min(1.0, float(share)))
    return share ** 3

MIX_RATE = 48000                 # the mixer's rate and the samples' (prepare renders them at it)
MIX_BLOCK = 512                  # frames the sound card asks for at a time: about 11 ms from key to sound
SOUND_KEEP = 2000                # presses kept for the key-to-sound figures (Mixer.to_sound)


class Voice:
    """One mixer channel: the calls the sampler makes of a pygame Channel (play, set_volume, fadeout,
    stop, get_busy), with every change of level spread over the block it falls in.

    SDL's own mixer, which the keys once played through, holds one level for a whole
    block of 512 frames and jumps to the next at its border. Every key let go (a fade of 220 ms is
    20 such jumps), every key struck again and every move of the limiter was a row of small steps,
    heard as crackling, the more so the faster the notes and the louder the headphones. Measured on
    the sampler itself through SDL's file output: of the clicks in a fast passage, nearly all fell
    exactly on those borders. Here a level moves sample by sample from where it was to where it goes."""

    def __init__(self, mixer):
        self.m = mixer
        self.data = None             # the sound playing: int16 mono samples at MIX_RATE
        self.pos = 0
        self.vol = 1.0               # the level asked for
        self.cur = 0.0               # the level the last block ended on
        self.left = None             # frames left of a fade out, and its length
        self.total = 0

    def play(self, snd, asked=None):
        with self.m.lock:
            if self.data is not None and self.cur > 0:
                self.m.tail(self)    # a note cut for a new one dies away in a few ms, not at once
            self.data, self.pos, self.left, self.cur = snd, 0, None, self.vol
            self.asked = asked       # when its key was pressed (monotonic): measured at its first block (Mixer.render)

    def set_volume(self, v):
        self.vol = max(0.0, min(1.0, float(v)))

    def fadeout(self, ms):
        with self.m.lock:
            if self.data is not None:
                n = max(MIX_BLOCK // 4, int(MIX_RATE * ms / 1000))
                if self.left is None or n < self.left:
                    self.left, self.total = n, n

    def stop(self):
        self.fadeout(5)

    def get_busy(self):
        return self.data is not None


class Mixer:
    """The voices summed for the sound card, in the card's own callback, one block at a time."""

    def __init__(self, voices):
        self.lock = threading.Lock()
        self.voices = [Voice(self) for _ in range(voices)]
        self.tails = []              # [data, pos, level, frames left, length] of notes cut short
        # ms from a key pressed to its first block of sound handed to the card, and that block's own length after
        # it (14.12.2026, the load test's "key to sound"); the last SOUND_KEEP of them
        self.to_sound = collections.deque(maxlen=SOUND_KEEP)

    def tail(self, v):
        n = int(MIX_RATE * 0.005)
        self.tails.append([v.data, v.pos, v.cur, n, n])

    def render(self, n):
        import numpy as np
        acc = np.zeros(n, np.float32)
        ramp = np.arange(1, n + 1, dtype=np.float32) / n
        with self.lock:
            for v in self.voices:
                if v.data is None:
                    continue
                if v.pos == 0 and getattr(v, "asked", None) is not None:
                    self.to_sound.append(round((time.monotonic() - v.asked) * 1000 + n * 1000 / MIX_RATE, 1))
                    v.asked = None
                seg = v.data[v.pos:v.pos + n]
                end = v.vol
                if v.left is not None:
                    end *= max(0.0, v.left - n) / v.total
                g = v.cur + (end - v.cur) * ramp[:len(seg)]
                acc[:len(seg)] += seg * g
                v.cur, v.pos = end, v.pos + n
                if v.left is not None:
                    v.left -= n
                if v.pos >= len(v.data) or (v.left is not None and v.left <= 0):
                    v.data, v.left = None, None
            keep = []
            for t in self.tails:
                data, pos, lvl, left, total = t
                seg = data[pos:pos + n]
                k = min(len(seg), left)
                if k > 0:
                    g = lvl * (left - np.arange(k, dtype=np.float32)) / total
                    acc[:k] += seg[:k] * g
                t[1], t[3] = pos + n, left - n
                if t[3] > 0 and t[1] < len(data):
                    keep.append(t)
            self.tails = keep
        np.clip(acc, -32768, 32767, out=acc)
        return acc.astype("<i2")

    def block(self, nbytes):
        """The next block for the card, nbytes long: interleaved 16-bit stereo, the same on both sides.
        With nothing sounding it is the same block of silence every time, made once: the card asks about 94
        times a second, and summing nothing in numpy each time was work for no sound."""
        if not self.tails and all(v.data is None for v in self.voices):
            quiet = getattr(self, "_quiet", None)
            if quiet is None or len(quiet) != nbytes:
                quiet = self._quiet = bytes(nbytes)
            return quiet
        try:
            import numpy as np
            return np.repeat(self.render(nbytes // 4), 2).tobytes()
        except Exception:
            return bytes(nbytes)


_ALSA_HANDLER = None
_ALSA_SEEN = {"since": 0.0, "n": 0, "minute": 0.0, "kinds": {}, "known": set()}


def alsa_messages_counted():
    """ALSA's own messages (libasound prints them to stderr, the journal) counted here, and said once a minute.
    While the rest video plays, PipeWire runs the whole graph in 2048-frame blocks (device/pipewire/
    80-armonico-pulse.conf) and the keys' 512-frame stream, open and waiting, gets "underrun occurred" from
    snd_pcm_recover about 23 times a second: 148,000 lines in an 8-hour load test, nothing heard (a key stops
    the video and the blocks go back to 512). Now one line a minute with the count. Any other kind of ALSA
    message (SDL's look at the cards, every few seconds, names cards that are not there: "cannot find card")
    is written in full the first time, up to 30 kinds, and after that only counted in the same minute line.
    Set once, before SDL opens the card (the same libasound.so.2 it loads)."""
    global _ALSA_HANDLER
    if _ALSA_HANDLER is not None:
        return
    import ctypes
    try:
        asound = ctypes.CDLL("libasound.so.2")
    except OSError:
        return
    def said(function, err, fmt):
        seen = _ALSA_SEEN
        now = time.monotonic()
        if now - seen["minute"] >= 60:
            mins = max(1, round((now - seen["since"]) / 60))
            if seen["n"]:
                log(f"ALSA: {seen['n']} underruns in the last {mins} min "
                    f"(the keys' stream while the rest video holds 2048-frame blocks)")
            if seen["kinds"]:
                top = sorted(seen["kinds"].items(), key=lambda kv: -kv[1])[:3]
                log(f"ALSA: {sum(seen['kinds'].values())} other messages in the last {mins} min, each kind "
                    f"written once before (" + ", ".join(f"{k} ×{v}" for k, v in top) + ")")
            seen.update(since=now, n=0, minute=now, kinds={})
        text = (fmt or b"").decode(errors="replace").strip()
        name = (function or b"").decode(errors="replace")
        # alsa-lib 1.2.14 says it as SNDERR("%s occurred", "underrun") in snd_pcm_recover: the word is an
        # argument, not in the format (the 4-hour test of 135 counted 0 and wrote 528 of them as "other")
        if name == "snd_pcm_recover" or "underrun" in text:
            seen["n"] += 1
            return
        kind = f"{name}: {text}"
        if kind not in seen["known"] and len(seen["known"]) < 30:
            seen["known"].add(kind)
            log(f"ALSA: {kind}" + (f" ({os.strerror(-err)})" if err < 0 else "") + " (said once, then counted)")
        else:
            seen["kinds"][name] = seen["kinds"].get(name, 0) + 1

    c = ctypes
    try:
        if hasattr(asound, "snd_lib_log_set_handler"):
            # alsa-lib 1.2.15 and later: SNDERR goes through the log handler (prio, interface, file, line,
            # function, errcode, fmt, va_list), and the old handler's arguments were broken there until 1.2.15.2
            log_t = c.CFUNCTYPE(None, c.c_int, c.c_int, c.c_char_p, c.c_int, c.c_char_p, c.c_int, c.c_char_p,
                                c.c_void_p)
            _ALSA_HANDLER = log_t(lambda _p, _i, _f, _l, fn, err, fmt, _a: said(fn, err, fmt))
            asound.snd_lib_log_set_handler.restype = c.c_void_p
            asound.snd_lib_log_set_handler(_ALSA_HANDLER)
        else:
            # snd_lib_error_handler_t: (file, line, function, err, fmt, ...); the rest of the arguments not read
            err_t = c.CFUNCTYPE(None, c.c_char_p, c.c_int, c.c_char_p, c.c_int, c.c_char_p)
            _ALSA_HANDLER = err_t(lambda _f, _l, fn, err, fmt: said(fn, err, fmt))
            asound.snd_lib_error_set_handler(_ALSA_HANDLER)
        _ALSA_SEEN.update(since=time.monotonic(), minute=time.monotonic())
    except (AttributeError, TypeError, OSError):
        _ALSA_HANDLER = None


class SdlOut:
    """The sound card through SDL itself (libSDL2, which pygame.mixer used), opened as SDL's default
    output: on ALSA that is the device "default" (or $AUDIODEV), PipeWire's default output, which
    follows the output chosen on the screen.

    Only with no name: SDL opens a device by name only if the name is in its own list, and its ALSA
    backend lists just the best prefix it finds, hw: first, so on the Pi the list holds the cards
    themselves and not "default" (src/audio/alsa/SDL_alsa_audio.c, ALSA_HotplugIteration; the ALSA
    backend does not set AllowsArbitraryDeviceNames, src/audio/SDL_audio.c, open_audio_device). pygame's
    AudioDevice takes a name only, and versions 70 and 71 opened nothing: the keys and songs were silent.
    With NULL, SDL asks its backend for its default, as SDL_mixer did."""

    def __init__(self, block):
        import ctypes
        import ctypes.util
        alsa_messages_counted()
        lib = ctypes.CDLL(ctypes.util.find_library("SDL2-2.0") or "libSDL2-2.0.so.0")
        CB = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint8), ctypes.c_int)

        class Spec(ctypes.Structure):           # SDL_AudioSpec (SDL2)
            _fields_ = [("freq", ctypes.c_int), ("format", ctypes.c_uint16), ("channels", ctypes.c_uint8),
                        ("silence", ctypes.c_uint8), ("samples", ctypes.c_uint16), ("padding", ctypes.c_uint16),
                        ("size", ctypes.c_uint32), ("callback", CB), ("userdata", ctypes.c_void_p)]

        self.dead = False                       # replaced by a new output: silence, the mixer is not read
        self.last = time.monotonic()            # the last time SDL asked for a block

        self.rt = None                          # SDL's sound thread made real-time: None until its first block

        def fill(_userdata, stream, n):
            self.last = time.monotonic()
            if self.rt is None:
                self.rt = self.realtime()
            data = bytes(n) if self.dead else block(n)
            ctypes.memmove(stream, data if len(data) == n else bytes(n), n)

        self.cb = CB(fill)                      # kept: SDL calls it for as long as the card is open
        lib.SDL_GetError.restype = ctypes.c_char_p
        lib.SDL_InitSubSystem.argtypes = [ctypes.c_uint32]
        lib.SDL_OpenAudioDevice.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.POINTER(Spec),
                                            ctypes.POINTER(Spec), ctypes.c_int]
        lib.SDL_OpenAudioDevice.restype = ctypes.c_uint32
        lib.SDL_PauseAudioDevice.argtypes = [ctypes.c_uint32, ctypes.c_int]
        lib.SDL_GetAudioDeviceStatus.argtypes = [ctypes.c_uint32]
        lib.SDL_GetAudioDeviceStatus.restype = ctypes.c_int
        lib.SDL_CloseAudioDevice.argtypes = [ctypes.c_uint32]
        if lib.SDL_InitSubSystem(0x10) != 0:    # SDL_INIT_AUDIO
            raise RuntimeError((lib.SDL_GetError() or b"").decode(errors="replace"))
        want = Spec(freq=MIX_RATE, format=0x8010, channels=2, samples=MIX_BLOCK, callback=self.cb)
        have = Spec()
        # 48 kHz, 16-bit stereo, 512 frames: anything else the card wants, SDL converts to
        self.id = lib.SDL_OpenAudioDevice(None, 0, ctypes.byref(want), ctypes.byref(have), 0)
        if not self.id:
            raise RuntimeError((lib.SDL_GetError() or b"").decode(errors="replace"))
        self.lib = lib
        lib.SDL_PauseAudioDevice(self.id, 0)

    RT_PRIO = 80     # under PipeWire's own threads (88, and 83 for each client's), over everything else

    @classmethod
    def realtime(cls):
        """The thread that fills the card's blocks (SDL's sound thread, it calls fill) on SCHED_FIFO. SDL 2 asks for
        SDL_THREAD_PRIORITY_TIME_CRITICAL but on Linux makes it an ordinary thread unless the app opts in
        (SDL_HINT_THREAD_FORCE_REALTIME_TIME_CRITICAL, wiki.libsdl.org), and on the device that thread stayed TS
        (ps: SDLAudioP2) while the keys ran dry. Set here directly: the service allows it (LimitRTPRIO=95 in
        system/device.service). True when it took, False when the system refused (said once in the log)."""
        try:
            os.sched_setscheduler(threading.get_native_id(), os.SCHED_FIFO, os.sched_param(cls.RT_PRIO))
            log(f"The sound thread runs in real time (FIFO {cls.RT_PRIO})")
            return True
        except (AttributeError, OSError) as e:
            log(f"The sound thread stays an ordinary one: {e}")
            return False

    STALL = 3.0      # seconds with no block asked for: the output is stuck (it asks about 94 times a second)

    def alive(self):
        """False when the output is gone: SDL stopped it after a write error (PipeWire or WirePlumber
        restarted, SDL_GetAudioDeviceStatus is then SDL_AUDIO_STOPPED), or its callback has not run for
        STALL seconds. Two cheap reads, no system call into the sound stack."""
        try:
            if self.lib.SDL_GetAudioDeviceStatus(self.id) == 0:
                return False
        except Exception:
            pass
        return time.monotonic() - self.last < self.STALL

    def close(self):
        """Silent at once, then closed in a thread of its own: closing waits for SDL's audio thread,
        which can be stuck in a write to a sound server that went away."""
        self.dead = True
        threading.Thread(target=self.lib.SDL_CloseAudioDevice, args=(self.id,), daemon=True).start()


class Sampler:
    """Plays MIDI bytes on the samples. A channel's program change picks its voice by General MIDI
    family: the piano family (and a channel that never chose) on the grand piano, each other family
    on a voice of its own (device/samples/gm), and channel 10 on the drum kit."""

    def __init__(self):
        os.environ.setdefault("SDL_AUDIODRIVER", "alsa")
        self.mixer = Mixer(VOICES)
        self.device = None           # the sound card, opened by _load
        # the card's callback runs in Python: it gets the interpreter within 2 ms of asking, not the
        # default 5, so a block is never late while another thread works
        sys.setswitchinterval(0.002)
        self.sounds = {}
        self.lock = threading.RLock()  # re-entrant: Device.set_voice checks and lets go under it
        self.playing = {}            # (channel, note) -> mixer channel number
        self.sustained = set()       # released while the pedal was down
        self.pedal = {}              # MIDI channel -> pedal down
        self.master = 1.0
        self.chans = []              # the mixer's channels, made once: pygame gives a new object each time
        self.started = {}            # mixer channel number -> when its note started (the oldest gives way)
        self.level = {}              # mixer channel number -> its level from velocity and volume, before the limiter
        self.fade = {}               # mixer channel number -> (gain at start, start, seconds): dying away under the pedal
        self.gain = {}               # mixer channel number -> where its own fade is now (1 when none)
        self.limit = 1.0             # the level of everything together, under 1 when many notes ring
        self.program = {}            # MIDI channel -> program, from program changes
        self.cc_vol = {}             # MIDI channel -> its volume (CC 7), 100 when none came, as on a GM instrument
        self.cc_expr = {}            # MIDI channel -> its expression (CC 11), 127 when none came
        self.voice_of = {}           # MIDI channel -> family 0 to 15 chosen for it by the device (the keys)
        self.smart = set()           # MIDI channels with the smart pedal: the device's own
        self.last_on = {}            # MIDI channel -> when its last note started
        from collections import OrderedDict
        self.gm = OrderedDict()      # (folder, note) -> Sound, least recently played first
        self.gm_bytes = 0
        self.gm_size = {}            # (folder, note) -> its bytes
        self.gm_lock = threading.Lock()   # the keys, the songs and the warm-up all make notes
        self.gm_notes = {}           # folder -> the notes it has a sample for
        threading.Thread(target=self._load, daemon=True).start()
        threading.Thread(target=self._tick, daemon=True).start()

    def _load(self):
        # The sound card can be missing or busy at start. The keys still go out as MIDI meanwhile,
        # and the sound comes as soon as the card opens, without restarting the service.
        warned = False
        # 48 kHz stereo, 512 frames a block, on SDL's default output (PipeWire), as SDL's mixer had
        while self.device is None:
            try:
                self.device = SdlOut(self.mixer.block)
            except Exception as e:
                if not warned:
                    log(f"No sound card yet ({e}), trying again every 5 seconds. The keys still work as MIDI")
                    warned = True
                time.sleep(5)
        if warned:
            log("The sound card opened")
        self.chans = self.mixer.voices
        # middle C first, so the keys sound while the rest is still loading
        order = sorted(range(LOW, HIGH + 1), key=lambda n: abs(n - 66))
        for n in order:
            f = SAMPLE_DIR / f"{n}.wav"
            if f.exists():
                try:
                    self.sounds[n] = self._sound(f)
                except (OSError, EOFError, ValueError) as e:
                    log(f"Sample {f.name}: {e}")
        if not self.sounds:
            log(f"No samples in {SAMPLE_DIR}. Run: armonico_pi.py prepare")
        else:
            log(f"{len(self.sounds)} samples loaded")
            # what is loaded stays: set aside, so Python's look through the memory never holds up a block of sound
            import gc
            gc.collect()
            gc.freeze()
        self._watch_output()

    OUTPUT_CHECK = 2          # seconds between two looks at the sound output
    OUTPUT_RETRY_MAX = 30     # the longest wait between two tries to open it again

    def _watch_output(self, rounds=None):
        """The output opened once stays with the PipeWire that was running then: after PipeWire or
        WirePlumber restarts, SDL stops it and the keys went silent until the service restarted. Every
        OUTPUT_CHECK seconds it is looked at (SdlOut.alive, two reads), and a lost one is opened again,
        waiting 2, 4, 8 ... up to OUTPUT_RETRY_MAX seconds between tries while the sound server is away.
        rounds: for the tests, how many looks before it returns."""
        wait = 2
        while rounds is None or rounds > 0:
            if rounds is not None:
                rounds -= 1
            time.sleep(self.OUTPUT_CHECK)
            dev = self.device
            if dev is None or dev.alive():
                wait = 2
                continue
            log("The sound output was lost (PipeWire restarted?): opening it again")
            dev.close()
            said = False
            while True:
                try:
                    self.device = SdlOut(self.mixer.block)
                    log("The sound output is open again")
                    wait = 2
                    break
                except Exception as e:
                    if not said:
                        log(f"The sound output did not open ({e}), trying again (2 s, then up to {self.OUTPUT_RETRY_MAX} s apart)")
                        said = True
                    time.sleep(wait)
                    wait = min(wait * 2, self.OUTPUT_RETRY_MAX)
                    if rounds is not None:
                        return

    def _sound(self, f):
        """One sample as the mixer plays it: 16-bit mono at MIX_RATE, kept once (about 0.7 MB for 7 s;
        the two sides are made only as each block goes out). A file at another rate is resampled, a
        stereo one is made mono."""
        import wave
        import numpy as np
        with wave.open(str(f), "rb") as w:
            if w.getsampwidth() != 2:
                raise ValueError("not 16 bit")
            nch, file_rate = w.getnchannels(), w.getframerate()
            a = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
        if nch > 1:
            a = a.reshape(-1, nch).mean(axis=1).astype("<i2")
        if file_rate != MIX_RATE:
            pos = np.arange(0, len(a) - 1, file_rate / MIX_RATE)
            a = np.interp(pos, np.arange(len(a)), a.astype(np.float32)).astype("<i2")
        return a

    # ---- the other voices and the drums
    def family(self, ch):
        """The family a MIDI channel plays in: 0 is the grand piano, -1 the drums."""
        if ch in (9, USB_CH + 9):
            return -1
        if ch in self.voice_of:
            return self.voice_of[ch]
        return self.program.get(ch, 0) // 8

    def _gm_sound(self, folder, note):
        """A note of another voice, or of the drums: made from the nearest sample, moved in pitch by
        resampling, the first time it is played, and kept while memory allows. None when there is
        no sample near enough (an instrument does not play that high or low)."""
        with self.gm_lock:
            return self._gm_make(folder, note)

    def _gm_make(self, folder, note):
        key = (folder, note)
        snd = self.gm.get(key)
        if snd is not None:
            self.gm.move_to_end(key)
            return snd
        have = self.gm_notes.get(folder)
        if have is None:
            have = sorted(int(f.stem) for f in (GM_DIR / folder).glob("*.wav") if f.stem.isdigit())
            self.gm_notes[folder] = have
        if not have:
            return None
        if folder == "drums":
            if note not in have:
                return None
            src, shift = note, 0
        else:
            src = min(have, key=lambda n: abs(n - note))
            shift = note - src
            if abs(shift) > 12:
                return None
        try:
            import wave
            import numpy as np
            rate = MIX_RATE
            with wave.open(str(GM_DIR / folder / f"{src}.wav"), "rb") as w:
                if w.getsampwidth() != 2 or w.getnchannels() != 1:
                    log(f"Voice {folder} {src}: not 16 bit mono")
                    return None
                file_rate = w.getframerate()
                data = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
            # the pitch, and the mixer's own rate when the card opened at another (44.1 kHz)
            ratio = 2 ** (shift / 12) * file_rate / rate
            if abs(ratio - 1) > 1e-6:
                pos = np.arange(0, len(data) - 1, ratio)
                data = np.interp(pos, np.arange(len(data)), data.astype(np.float32)).astype("<i2")
            snd = np.ascontiguousarray(data, dtype="<i2")
        except (OSError, EOFError, ValueError, ImportError) as e:
            log(f"Voice {folder} {note}: {e}")
            return None
        self.gm[key] = snd
        self.gm_size[key] = data.nbytes
        self.gm_bytes += data.nbytes
        while self.gm_bytes > GM_BUDGET and len(self.gm) > 1:
            k, _old = self.gm.popitem(last=False)
            self.gm_bytes -= self.gm_size.pop(k, 0)
        return snd

    def sound_for(self, ch, note):
        fam = self.family(ch)
        if fam == 0:
            return self.sounds.get(note)
        if fam == -1:
            return self._gm_sound("drums", note)
        return self._gm_sound(FAMILIES[fam], note)

    # ---- notes
    def _free(self):
        """A mixer channel for a new note: a free one, or the one whose note started first."""
        free = next((i for i, c in enumerate(self.chans) if not c.get_busy()), None)
        if free is None:
            free = min(range(len(self.chans)), key=lambda i: self.started.get(i, 0))
        for key in [k for k, v in self.playing.items() if v == free]:
            self.playing.pop(key)
            self.sustained.discard(key)
        self.fade.pop(free, None)
        return free

    def _let_go(self, i, ms):
        """A note's own fade, handed to the mixer: no longer turned by the pedal or the limiter."""
        self.fade.pop(i, None)
        self.level.pop(i, None)
        self.gain.pop(i, None)
        self.chans[i].fadeout(ms)

    def note_on(self, ch, note, vel, pressed=None):
        if vel == 0:
            return self.note_off(ch, note)
        snd = self.sound_for(ch, note)
        if snd is None or not self.chans:
            return
        now = time.monotonic()
        with self.lock:
            # the smart pedal: a note after a pause lets go of the notes left ringing on the pedal
            if ch in self.smart and self.pedal.get(ch) and now - self.last_on.get(ch, 0) >= SMART_GAP:
                for key in [k for k in self.sustained if k[0] == ch]:
                    self.sustained.discard(key)
                    i = self.playing.pop(key, None)
                    if i is not None:
                        self._let_go(i, int(SMART_FADE * 1000))
            self.last_on[ch] = now
            old = self.playing.pop((ch, note), None)
            if old is not None:
                self._let_go(old, 30)            # the same key struck again
            self.sustained.discard((ch, note))
            i = self._free()
            lvl = (vel / 127) ** 1.6 * self.master * self.cc_gain(ch)
            self.level[i], self.gain[i], self.started[i] = lvl, 1.0, now
            mc = self.chans[i]
            mc.set_volume(lvl * self.limit)
            if pressed is not None and isinstance(mc, Voice):
                mc.play(snd, asked=pressed)
            else:
                mc.play(snd)
            if self.family(ch) == -1:
                self.level.pop(i, None)          # a drum is not held: it plays to its end
                self.gain.pop(i, None)
            else:
                self.playing[(ch, note)] = i

    def cc_gain(self, ch):
        """A channel's level from the file's own volume (CC 7) and expression (CC 11), 11.12.2026: a song's parts
        and its swells were all heard at one level. 1 at a GM instrument's start (volume 100, expression 127); a
        square law, as GM gives these controllers; at most 1.6, so a part set to full volume is not too loud."""
        v = self.__dict__.get("cc_vol", {}).get(ch, 100) / 100
        e = self.__dict__.get("cc_expr", {}).get(ch, 127) / 127
        return min(1.6, (v * v) * (e * e))

    def set_cc_level(self, ch, cc, value):
        """CC 7 or 11 on a channel: the notes ringing on it follow, from the next block of sound on."""
        with self.lock:
            before = self.cc_gain(ch)
            self.__dict__.setdefault("cc_vol" if cc == 7 else "cc_expr", {})[ch] = max(0, min(127, int(value)))
            after = self.cc_gain(ch)
            if before > 0 and after != before:
                for (c, _n), i in list(self.playing.items()):
                    if c == ch and i in self.level:
                        self.level[i] *= after / before
            elif before == 0:
                for (c, _n), i in list(self.playing.items()):
                    if c == ch and i in self.level:
                        self.level[i] = 0.0

    def note_off(self, ch, note):
        with self.lock:
            if self.pedal.get(ch):
                i = self.playing.get((ch, note))
                if i is not None and (ch, note) not in self.sustained:
                    self.sustained.add((ch, note))
                    self.fade[i] = (self.gain.get(i, 1.0), time.monotonic(), PEDAL_DECAY)
                return
            i = self.playing.pop((ch, note), None)
            if i is not None:
                self._let_go(i, RELEASE_MS)

    def set_pedal(self, ch, down):
        with self.lock:
            self.pedal[ch] = down
            if down:
                return
            for key in [k for k in self.sustained if k[0] == ch]:
                self.sustained.discard(key)
                i = self.playing.pop(key, None)
                if i is not None:
                    self._let_go(i, RELEASE_MS)

    def all_off(self, ch=None):
        with self.lock:
            for key in [k for k in self.playing if ch is None or k[0] == ch]:
                self._let_go(self.playing.pop(key), RELEASE_MS)
                self.sustained.discard(key)
            if ch in (None, 9):
                for i, c in enumerate(self.chans):   # the drums ring to their end: stopped here too
                    if i not in self.playing.values() and c.get_busy():
                        c.fadeout(RELEASE_MS)

    def _tick(self):
        """100 times a second while notes ring, 10 while none: the notes under the pedal die away, and
        the level of all of them follows how many ring together. Only the levels change here."""
        last_error = None
        while True:
            busy = False
            try:
                with self.lock:
                    if self.chans:
                        busy = any(c.get_busy() for c in self.chans)
                        # the notes held or ringing on the pedal; the short tails of keys let go and the drums
                        # are not counted, so a quick run without the pedal plays as it always did. Only the
                        # ones still sounding: a held key whose sample ended kept the rest turned down
                        ringing = sum(1 for i in self.level if self.chans[i].get_busy()) if busy else 0
                        want = 1.0 if ringing <= LIMIT_VOICES else (LIMIT_VOICES / ringing) ** 0.5
                        now = time.monotonic()
                        # down at once, back up over about half a second, so it is not heard pumping;
                        # with nothing held it is back at once
                        step = min(1.0, (now - getattr(self, "_ticked", now)) / 0.5)
                        self._ticked = now
                        self.limit = want if want < self.limit or not ringing else self.limit + (want - self.limit) * step
                        for i, (g0, t0, dur) in list(self.fade.items()):
                            x = (now - t0) / dur
                            if x >= 1:
                                self.fade.pop(i)
                                key = next((k for k, v in self.playing.items() if v == i), None)
                                if key is not None:
                                    self.playing.pop(key)
                                    self.sustained.discard(key)
                                self._let_go(i, 30)
                                continue
                            self.gain[i] = g0 * (1 - x) ** 2
                        for i, lvl in self.level.items():
                            self.chans[i].set_volume(lvl * self.gain.get(i, 1.0) * self.limit)
            except Exception as e:           # a sound card error must not end the levels for good
                if str(e) != last_error:
                    log(f"Sampler: {e}")
                    last_error = str(e)
                time.sleep(0.5)
                continue
            time.sleep(0.01 if busy else 0.1)

    def midi(self, data, base=0):
        """One complete MIDI message as bytes. base: USB_CH for a USB keyboard's, on channels of its own."""
        if not data:
            return
        st = data[0]
        if st == 0xF0:
            # Universal Master Volume, as the lesson screen's volume sends it
            if len(data) >= 8 and data[1:5] == bytes([0x7F, 0x7F, 0x04, 0x01]):
                self.master = loudness(((data[6] << 7) | data[5]) / 16383)
            return
        kind, ch = st & 0xF0, st & 0x0F
        if len(data) < 3 and kind not in (0xC0, 0xD0):
            return
        if ch == DEV_CH and not base:
            ch = 15                      # a song's own channel 14 sounds on 16: the device's keys keep theirs
        ch += base
        if kind == 0x90:
            self.note_on(ch, data[1], data[2])
        elif kind == 0x80:
            self.note_off(ch, data[1])
        elif kind == 0xC0 and len(data) >= 2:
            self.program[ch] = data[1] & 0x7F
        elif kind == 0xB0:
            if data[1] == 64:
                self.set_pedal(ch, data[2] >= 64)
            elif data[1] in (120, 123):
                self.all_off(ch)
            elif data[1] in (7, 11):     # the file's channel volume and expression (cc_gain)
                self.set_cc_level(ch, data[1], data[2])
            elif data[1] == 121:         # reset all controllers: back to the grand piano too
                self.program.pop(ch, None)
                self.__dict__.get("cc_expr", {}).pop(ch, None)   # GM: expression back to full; the volume is kept


def split_midi(buf):
    """Raw MIDI bytes into whole messages, running status included."""
    out, i, status = [], 0, None
    while i < len(buf):
        b = buf[i]
        if b == 0xF0:
            j = buf.find(b"\xF7", i)
            if j < 0:
                break
            out.append(bytes(buf[i:j + 1]))
            i = j + 1
            continue
        if b >= 0xF8:                    # clock, active sensing: nothing to play
            i += 1
            continue
        if b & 0x80:
            status, i = b, i + 1
        if status is None:
            i += 1
            continue
        if status >= 0xF1:               # System Common: F1 and F3 have 1 data byte, F2 has 2, the rest none
            size = {0xF1: 1, 0xF2: 2, 0xF3: 1}.get(status, 0)
        else:
            size = 1 if (status & 0xF0) in (0xC0, 0xD0) else 2
        if i + size > len(buf):
            break
        out.append(bytes([status]) + bytes(buf[i:i + size]))
        i += size
        if status >= 0xF1:
            status = None                # no running status after a System Common message
    return out


# ----------------------------------------------------------------------
# The ALSA port
# ----------------------------------------------------------------------
class Port:
    def __init__(self, sampler):
        from alsa_midi import SequencerClient, PortCaps, PortType
        self.am = __import__("alsa_midi")
        self.sampler = sampler
        # Without the ALSA sequencer (no snd-seq: a virtual machine or a container without it) alsa_midi
        # does not fail cleanly, the process dies (SIGSEGV) and systemd starts it again every 3 seconds.
        # Said once, then waited for: it comes with the module, and nothing here works without it.
        if not os.path.exists("/dev/snd/seq"):
            print("The ALSA sequencer (/dev/snd/seq) is missing, so the keys and the sound wait for it. "
                  "Load it with: sudo modprobe snd-seq", flush=True)
            while not os.path.exists("/dev/snd/seq"):
                time.sleep(10)
        self.client = SequencerClient(NAME)
        caps = PortCaps.READ | PortCaps.SUBS_READ | PortCaps.WRITE | PortCaps.SUBS_WRITE
        self.port = self.client.create_port(NAME, caps,
                                            PortType.MIDI_GENERIC | PortType.HARDWARE | PortType.APPLICATION)
        self.out_lock = threading.Lock()
        self.ext = set()                 # (client, port) of a USB keyboard connected in: its keys are forwarded
        self.on_external = None          # Device.external, for the messages from those
        # A second port, out to the USB keyboard's own sound: the lessons, the songs, the keys and
        # the touches go there too when its sound is chosen. Its own keys never go back to it (it
        # plays them itself), so it has a port of its own, apart from the one the bridge hears.
        self.out = self.client.create_port(NAME + " to keyboard", PortCaps.READ | PortCaps.SUBS_READ,
                                           PortType.MIDI_GENERIC | PortType.APPLICATION)
        self.ext_out = set()             # (client, port) of the USB keyboard's input, connected to self.out
        self.here, self.there = True, False   # the sound on these speakers, and on the keyboard
        # the keyboard chosen as the only place to hear and not plugged in: silent, but the alarm (18.12.2026)
        self.kb_wait, self.alarm_on = False, (lambda: False)
        log(f"ALSA client {self.client.client_id}: '{NAME}'")
        if not self.listen_virmidi():
            threading.Thread(target=self._virmidi_later, daemon=True).start()
        threading.Thread(target=self._input, daemon=True).start()

    def listen_virmidi(self, quiet=False):
        """The lesson engine's output (snd-virmidi) comes in here, to be played: the device AMIDI_DEVICE
        names (hw:7,0 is "Virtual Raw MIDI 7-0"), or the first one when it names none by number."""
        import re
        m = re.fullmatch(r"hw:(\d+),(\d+)(,\d+)?", ENV.get("AMIDI_DEVICE", "").strip())
        want = f"Virtual Raw MIDI {m.group(1)}-{m.group(2)}" if m else "Virtual Raw MIDI"
        try:
            for p in self.client.list_ports(input=True):
                if (p.client_name == want) if m else p.client_name.startswith(want):
                    self.port.connect_from(p)
                    log(f"Listening to {p.client_name} ({p.client_id}:{p.port_id}), the lesson engine's output")
                    return True
        except self.am.ALSAError as e:
            if not quiet:
                log(f"snd-virmidi: {e}")
        if not quiet:
            log(f"No {want} device yet: lessons will not sound here until it comes, looked for every 10 s. "
                "The installer loads it (modprobe snd-virmidi)")
        return False

    def _virmidi_later(self):
        """snd-virmidi loaded after this started: connected as soon as it is there."""
        while True:
            time.sleep(10)
            if self.listen_virmidi(quiet=True):
                return

    def send(self, data):
        """A key, out to everyone subscribed: the bridge and the lesson engine."""
        with self.out_lock:
            try:
                self.client.event_output(self.am.MidiBytesEvent(bytes(data)), port=self.port)
                self.client.drain_output()
            except self.am.ALSAError as e:
                log(f"Send failed: {e}")

    def _input(self):
        last_error = None
        while True:
            try:
                # alsa_midi (1.0.4) waits with select.poll().poll(seconds left), but poll() counts milliseconds:
                # timeout=1 woke the thread about 1000 times a second with nothing to read, 6.6% of a core at
                # rest in the load test. 1000 makes each wait about a second; nothing here needs it to return.
                ev = self.client.event_input(prefer_bytes=True, timeout=1000)
            except self.am.ALSAError as e:
                log(f"Input: {e}")
                time.sleep(0.5)
                continue
            except Exception as e:       # never the end of every note in
                if str(e) != last_error:
                    log(f"Input: {e}")
                    last_error = str(e)
                time.sleep(0.5)
                continue
            if ev is None:
                continue
            try:
                data = getattr(ev, "midi_bytes", None)
                if data:
                    src = getattr(ev, "source", None)
                    from_ext = src is not None and (src.client_id, src.port_id) in self.ext and self.on_external
                    for msg in split_midi(bytes(data)):
                        if from_ext:
                            self.on_external(msg)
                        else:            # the lesson engine's and the songs' notes
                            self.play(msg)
            except Exception as e:       # one message that failed to sound: the next ones still play
                if str(e) != last_error:
                    log(f"Input: {e}")
                    last_error = str(e)
                time.sleep(0.05)

    def play(self, msg):
        """A message to sound: on these speakers, on the USB keyboard, or both (here and there).
        In a lesson of a white-key tune the engine's melody (channel 1) is played on the keys and heard through
        the keys' map (pianoDevice/game/keymap), as the keys themselves are."""
        if len(msg) >= 3 and (msg[0] & 0x0F) == MAP_CH and (msg[0] & 0xF0) in (0x80, 0x90, 0xB0):
            kind = msg[0] & 0xF0
            if kind == 0xB0:
                if msg[1] == OCT_CC:            # the next note's octave from its key's sound (piano_game.send)
                    self.next_oct = msg[2] - 64
                    return
                msg = bytes([0xB0, msg[1], msg[2]])   # a controller of the melody: the melody's own channel 1
            else:
                down = kind == 0x90 and msg[2] > 0
                oct_ = getattr(self, "next_oct", 0) if down else 0
                self.next_oct = 0
                msg = bytes([kind, self.mapped(msg[1], down, oct_), msg[2]])
        if self.here or (getattr(self, "kb_wait", False) and self.alarm_on()):
            self.sampler.midi(msg)
        if self.there:
            self.to_keyboard(msg)

    def mapped(self, note, down, octs=0):
        """The note a key sounds through the lesson's keys' map: keys C4 to C5 (60 to 72) only, and octs octaves
        away for a note of the tune folded onto that key. A note let go is let go as it was sounded, even when the
        map changed in between, so nothing is left ringing."""
        held = self.__dict__.setdefault("map_held", {})
        if not down:
            return held.pop(note, note)
        km = getattr(self, "keymap", None)
        out = km[note - 60] if km and 60 <= note <= 72 else note
        out = max(LOW, min(HIGH, out + 12 * int(octs)))
        held[note] = out
        return out

    def to_keyboard(self, msg):
        if not self.ext_out or not msg or msg[0] >= 0xF0:
            return
        with self.out_lock:
            try:
                self.client.event_output(self.am.MidiBytesEvent(bytes(msg)), port=self.out)
                self.client.drain_output()
            except self.am.ALSAError as e:
                log(f"To the keyboard: {e}")

    def keyboard_inputs(self):
        """{name: (client, port)} of the ports that take MIDI in, for the sound of a USB keyboard."""
        found = {}
        try:
            for p in self.client.list_ports(output=True, include_midi_through=False):
                if p.client_id == self.client.client_id or p.client_name.startswith(self.SKIP):
                    continue
                found.setdefault(p.client_name, (p.client_id, p.port_id))
        except self.am.ALSAError as e:
            log(f"Keyboards: {e}")
        return found

    def follow_out(self, want):
        """self.out connected to exactly the keyboard inputs in want."""
        if self.ext_out - want:
            for ch in range(16):         # nothing left ringing on it
                self.to_keyboard([0xB0 | ch, 123, 0])
        for addr in list(self.ext_out - want):
            try:
                self.out.disconnect_to(addr)
            except self.am.ALSAError:
                pass
            self.ext_out.discard(addr)
            log(f"USB keyboard {addr[0]}:{addr[1]} no longer sounds")
        for addr in want - self.ext_out:
            try:
                self.out.connect_to(addr)
                self.ext_out.add(addr)
                log(f"USB keyboard {addr[0]}:{addr[1]} sounds")
            except self.am.ALSAError as e:
                log(f"USB keyboard {addr}: {e}")

    SKIP = ("Virtual Raw MIDI", "Midi Through", "System")

    def keyboards(self):
        """{name: (client, port)} of the MIDI keyboards that can play in: USB keyboards and the like,
        not this program, not the lesson engine's virtual output, not ALSA's own."""
        found = {}
        try:
            for p in self.client.list_ports(input=True, include_midi_through=False):
                if p.client_id == self.client.client_id or p.client_name.startswith(self.SKIP):
                    continue
                found.setdefault(p.client_name, (p.client_id, p.port_id))
        except self.am.ALSAError as e:
            log(f"Keyboards: {e}")
        return found

    def follow_external(self, want):
        """Connected in from exactly the keyboards in want ({(client, port)}), the rest let go.
        Returns the ones let go."""
        gone = self.ext - want
        for addr in list(gone):
            try:
                self.port.disconnect_from(addr)
            except self.am.ALSAError:
                pass
            self.ext.discard(addr)
            log(f"USB keyboard {addr[0]}:{addr[1]} let go")
        for addr in want - self.ext:
            try:
                self.port.connect_from(addr)
                self.ext.add(addr)
                log(f"USB keyboard {addr[0]}:{addr[1]} plays in")
            except self.am.ALSAError as e:
                log(f"USB keyboard {addr}: {e}")
        return gone


# ----------------------------------------------------------------------
# GPIO and MQTT
# ----------------------------------------------------------------------
POWER_LOOK = 10          # seconds between two looks for the power button's input device
INPUT_SYS = Path("/sys/class/input")


def find_power_button(sys_dir=None):
    """/dev/input/eventN of the power button, or None. Only a device with KEY_POWER counts, and of
    those the gpio-keys one of the gpio-shutdown overlay first. A Pi 4 also has the HDMI's CEC remote
    (vc4-hdmi, an rc device) with KEY_POWER, numbered before it at times: CEC and rc devices are never
    taken. Any other device with KEY_POWER is taken only when no gpio-keys one is there."""
    import struct
    KEY_POWER = 116
    hexw = struct.calcsize("l") * 2                  # the words are kernel longs, highest first
    best, other = None, None
    for d in sorted((sys_dir or INPUT_SYS).glob("event*"), key=lambda p: (len(p.name), p.name)):
        try:
            caps = (d / "device" / "capabilities" / "key").read_text().split()
        except OSError:
            continue
        try:
            bits = int("".join(f"{int(w, 16):0{hexw}x}" for w in caps), 16) if caps else 0
        except ValueError:
            continue
        if not bits >> KEY_POWER & 1:
            continue
        info = []
        for name in ("name", "phys"):
            try:
                info.append((d / "device" / name).read_text().strip().lower())
            except OSError:
                info.append("")
        try:
            where = str((d / "device").resolve()).lower()
        except OSError:
            where = ""
        text = " ".join(info)
        if "cec" in text or "hdmi" in text or "/rc/rc" in where:
            continue
        if "gpio" in text or "shutdown" in text or "gpio-keys" in where or "gpio_keys" in where:
            best = best or d
        else:
            other = other or d
    pick = best or other
    return Path("/dev/input") / pick.name if pick is not None else None


GPIOMEM = "/dev/gpiomem"
GPLEV0 = 0x34              # the level register of GPIO 0 to 31 in /dev/gpiomem (BCM2835/2837/2711: Pi 3 and Pi 4)
POWER_PIN = 3
LEVEL_LOOK = 0.05          # seconds between two readings of the pin's level
LEVEL_SAME = 2             # readings in a row of the same level before it counts (I2C's clock is low for microseconds)


def level_reader(pin=POWER_PIN, path=GPIOMEM, model_path="/proc/device-tree/model"):
    """A function that returns the pin's level (1 high, 0 low), read from the GPIO block's level register through
    /dev/gpiomem (the gpio group), or None where that cannot be done. Read only: the pin keeps its function, so I2C
    goes on working on it. Not on a Pi 5, whose GPIO is on another chip (it has a power button of its own)."""
    import mmap
    import struct
    try:
        model = Path(model_path).read_text(errors="replace")
    except OSError:
        model = ""
    if "Raspberry Pi 5" in model or "Raspberry Pi 500" in model:
        return None
    try:
        fd = os.open(path, os.O_RDWR | os.O_SYNC)
    except OSError:
        try:
            fd = os.open(path, os.O_RDONLY | os.O_SYNC)
        except OSError:
            return None
    try:
        mem = mmap.mmap(fd, 4096, mmap.MAP_SHARED, mmap.PROT_READ)
    except (OSError, ValueError):
        return None
    finally:
        os.close(fd)
    return lambda: struct.unpack_from("<I", mem, GPLEV0)[0] >> pin & 1


def debounce(levels, same=LEVEL_SAME, start=1):
    """The presses (1) and releases (0) in a run of readings: a level counts once it is read `same` times in a
    row. A generator, so the service feeds it the live readings and the tests a list."""
    held, run_of, last = start, 0, start
    for lv in levels:
        run_of = run_of + 1 if lv == last else 1
        last = lv
        if run_of >= same and lv != held:
            held = lv
            yield 1 if lv == 0 else 0


class Device:
    def __init__(self):
        self.sampler = Sampler()
        self.port = Port(self.sampler)
        self.octave = int(load_settings().get("octave", OCTAVE))
        self.held = {}               # key index -> the note it sent, so a release matches its press
        self.pedal_latched = bool(load_settings().get("pedal", False))
        self.alarm = self.song = False   # from the bridge: something the stop button can stop
        self.keys_on = True              # pianoDevice/device/keys/set: off when the screen plays by touch only
        self.kb = {"mode": "internal", "name": "", "out": "auto"}   # pianoDevice/device/keyboard/set
        self.kb_seen = None
        self.port.on_external = self.external
        self.testing = False             # pianoDevice/device/test: the hardware test is open
        self.test_quiet = False          # ... as "quiet", by the full check: the keys play nothing
        self.sampler.smart.add(DEV_CH)   # the smart pedal is for the device's own keys and touches
        # the keys are always the piano: the 16 voices to choose were taken out (21.11.2026)
        self.swallowed = None            # the stop button's press, kept from its hold and release
        self.mqtt = None
        self.touch_lock = threading.Lock()
        self.touch_seen = collections.deque(maxlen=256)   # the presses played already (touch_message)
        threading.Thread(target=self.listen_touch, daemon=True).start()
        self.start_mqtt()
        threading.Thread(target=self.watch_keyboards, daemon=True).start()
        self.start_gpio()
        threading.Thread(target=self.watch_power, daemon=True).start()
        threading.Thread(target=self.watch_screen, daemon=True).start()
        threading.Thread(target=self._volume_file, daemon=True).start()
        threading.Thread(target=self._sound_figures, daemon=True).start()
        if self.pedal_latched:
            self.set_pedal(True)

    def _sound_figures(self, rounds=None):
        """Every 30 s, when keys were played: the time from a press to its sound (Mixer.to_sound) to
        DATA_DIR/device/to_sound.json, for the load test's report (device/soak.py) and anyone who looks. Only the
        figures: a small file, written only when there is something new. rounds: for the tests."""
        import statistics
        seen = 0
        while rounds is None or rounds > 0:
            if rounds is not None:
                rounds -= 1
            else:
                time.sleep(30)
            try:
                m = getattr(self.sampler, "mixer", None)
                vals = list(getattr(m, "to_sound", ()) or ())
                if not vals or len(vals) == seen and len(vals) < SOUND_KEEP:
                    continue
                seen = len(vals)
                s = sorted(vals)
                out = {"at": int(time.time()), "n": len(s), "median": round(statistics.median(s), 1),
                       "p95": s[min(len(s) - 1, int(len(s) * 0.95))], "max": s[-1],
                       "block_ms": round(MIX_BLOCK * 1000 / MIX_RATE, 1)}
                d = DATA_DIR / "device"
                d.mkdir(parents=True, exist_ok=True)
                tmp = d / f".to_sound.{os.getpid()}.tmp"
                tmp.write_text(json.dumps(out))
                tmp.replace(d / "to_sound.json")
            except Exception as e:                       # figures only: never the end of anything
                log(f"Key to sound: {e}")

    def _volume_file(self):
        """The volume set on any screen is kept by the lesson engine in a file; this follows it, so the
        keys do not depend on a MIDI message getting through."""
        path, seen = DATA_DIR / "volume", None
        while True:
            try:
                stamp = path.stat().st_mtime
                if stamp != seen:
                    seen = stamp
                    vol = max(0, min(100, int(path.read_text().strip())))
                    self.sampler.master = loudness(vol / 100)
                    log(f"Volume {vol}%")
            except (OSError, ValueError):
                pass
            time.sleep(0.3)

    # ---- keys
    def base(self):
        return 12 * (self.octave + 1)

    def stop_now(self, reason):
        """The stop key or button: through the broker, and also through a file the bridge looks at every
        second, so the alarm stops even when the broker is gone (an external one restarting in the
        morning). Whichever comes second finds nothing playing."""
        self.pub(TOPICS + "/stop", reason)
        self.write_stop_request(reason)

    def write_stop_request(self, reason):
        try:
            tmp = DATA_DIR / f".stop-request.{os.getpid()}.tmp"
            tmp.write_text(reason + "\n")
            tmp.replace(DATA_DIR / "stop-request")
        except OSError as e:
            log(f"Stop: the local stop request could not be written ({e})")

    def broker_up(self):
        c = getattr(self, "mqtt", None)
        try:
            return bool(c is not None and c.is_connected())
        except Exception:
            return False

    def stop_press(self, reason):
        """A press of the stop key or button. True when it was taken as a stop (and does nothing else).
        The alarm and the song are known from the bridge over MQTT. With the broker away they are not, so
        the bridge's own flags on this machine are asked: something playing there, or flags that cannot
        be read, and the stop goes to the bridge through the local file (the bridge finds nothing to
        stop when nothing plays). No MQTT publish then: it would go nowhere, or come late."""
        if self.alarm or self.song:
            self.stop_now(reason)
            log(f"{reason}: stopping the {'alarm' if self.alarm else 'song'}")
            return True
        if self.broker_up():
            return False
        here = local_playing()
        if here is False:
            return False
        self.write_stop_request(reason)
        log(f"{reason}: the broker is not connected, the stop goes to the bridge through the local file")
        return here is True

    def bounced(self, i, down):
        """A key that chattered past the debounce: pressed again within REPRESS of letting go. No hand plays the
        same key that fast (about 10 times a second at most, 100 ms a press), so it is not a note. Counted, and
        said in the log at most once a minute with how many there were."""
        now = time.monotonic()
        let_go = self.__dict__.setdefault("let_go", {})
        dropped = self.__dict__.setdefault("dropped", set())
        if not down:
            let_go[i] = now              # also after a dropped press: a chatter of several is caught whole
            if i in dropped:
                dropped.discard(i)
                return True              # the release of a press that never sounded
            return False
        if now - let_go.get(i, -1.0) >= REPRESS:
            return False
        dropped.add(i)
        n = self.__dict__.setdefault("bounces", {})
        n[i] = n.get(i, 0) + 1
        if now - getattr(self, "bounce_said", -1e9) > 60:
            self.bounce_said = now
            log("Key bounce: second presses left out " + ", ".join(f"key {k} ×{v}" for k, v in sorted(n.items())))
        return True

    def key(self, i, down, button=None):
        # key 12 is the high C: base() + 12, one octave above key 0, and a different note from it (12.12.2026)
        at = edge_time(button)           # when the key went down: the game judges it at this time (device/key)
        if self.bounced(i, down):
            return                       # its release is ignored as well: the note it would match never sounded
        if down and getattr(self, "testing", False):   # the hardware test: which key, apart from the notes
            self.pub(TOPICS + "/device/test/key", str(i))
        if down and (self.alarm or self.song or not self.broker_up()) \
                and load_settings().get("stop_button") == f"key:{i}" and self.stop_press("Armonico Pi stop key"):
            return                       # not held, so its release is ignored as well
        if down and getattr(self, "test_quiet", False):
            return                       # the full check: the key is only named, no note and nothing sent on
        if down and not getattr(self, "testing", False) and (not self.keys_on or self.kb.get("mode") == "external"):
            return                       # the keys are off (touch only, both off, or a USB keyboard alone); a held key still lets go
        if down:
            note = self.at_height(self.base() + i)
            if not LOW <= note <= HIGH:
                return
            self.held[i] = note
            # which key (key 0 and the high C are two different notes), and when, on this machine's clock: the game judges
            # a key by it. Its copy on pianoDevice/notes goes through the bridge first and came a varying while later
            self.pub(TOPICS + "/device/key", f"{i} {at:.4f}")
            self.sound_note(note, True, pressed=at)
        else:
            note = self.held.pop(i, None)
            if note is None:
                return
            self.sound_note(note, False)

    def sound_note(self, note, down, pressed=None):
        """One of the keys or a touch: sounded where the sound was chosen, and sent on to the bridge."""
        # heard through the lesson's keys' map (a white-key tune at its own height, Port.mapped); the lesson engine
        # still gets the key itself, which it judges
        mapping = isinstance(getattr(self.port, "keymap", None), tuple) or isinstance(getattr(self.port, "map_held", None), dict)
        # the key the lesson waits for, when its note is folded onto it: heard where the tune has it (expect "67:-1")
        octs = getattr(self, "expect_oct", 0) if down and note == getattr(self, "expect", None) else 0
        heard = Port.mapped(self.port, note, down, octs) if mapping else note
        if self.port.here:
            if down:
                if pressed is None:
                    self.sampler.note_on(DEV_CH, heard, VELOCITY)
                else:                    # when it was pressed: the key-to-sound figure (Mixer.to_sound)
                    self.sampler.note_on(DEV_CH, heard, VELOCITY, pressed=pressed)
            else:
                self.sampler.note_off(DEV_CH, heard)
        if self.port.there:              # channel 1 on the keyboard: its own voice, not a song's part
            self.port.to_keyboard([0x90, heard, VELOCITY] if down else [0x80, heard, 0])
        self.port.send([0x90, note, VELOCITY] if down else [0x80, note, 0])

    def external(self, msg):
        """A message from the USB keyboard chosen: its notes, pedal and controls go on to the bridge and
        the lesson engine as the keys' do, and sound here unless its own sound was chosen."""
        if not msg or not 0x80 <= msg[0] <= 0xEF:
            return                       # clock, active sensing and the like stay with the keyboard
        kind = msg[0] & 0xF0
        on = kind == 0x90 and len(msg) > 2 and msg[2]
        if getattr(self, "testing", False) and on:   # the hardware test: it says what it played and plays nothing
            name = self.kb.get("name") if self.kb.get("name") in (self.kb_seen or []) else next(iter(self.kb_seen or []), "")
            self.pub(TOPICS + "/device/test/usb", json.dumps({"name": name, "note": msg[1]}))
            return                       # a key let go, or the pedal, still goes on, so nothing is left held
        if on and self.kb.get("mode") not in ("external", "both"):
            return                       # connected for the test only, until the next look lets it go
        if on and not self.keys_on:
            return                       # Play with: touch only, or off
        # the stop button on a key: the USB keyboard's key of the same name stops it too (21.11.2026, the first key
        # on the keyboard did not stop the alarm; only the device's own keys were looked at, in key()). Before the
        # octave follows the hand, so stopping does not move it; its release is dropped with it
        playing = on and (getattr(self, "alarm", False) or getattr(self, "song", False) or not self.broker_up())
        stop = load_settings().get("stop_button", "") if playing else ""
        if stop.startswith("key:") and stop[4:].isdigit() and msg[1] % 12 == int(stop[4:]) % 12 \
                and self.stop_press("Armonico Pi stop key (USB keyboard)"):
            self.__dict__.setdefault("ext_stopped", set()).add(msg[1])
            return
        if kind in (0x80, 0x90) and not on and len(msg) > 1 and msg[1] in self.__dict__.get("ext_stopped", ()):
            self.ext_stopped.discard(msg[1])
            return
        if on and self.current_expect() is None:   # the octave follows the hand (not in a lesson: there the keys stay put)
            o = max(1, min(7, msg[1] // 12 - 1))
            if o != self.octave:
                self.set_octave(o)
        self.track_external(msg)
        if on:
            # 21.12.2026: the note and when it came, on this machine's clock, straight to the screen as the device's
            # keys go (device/key): its copy on pianoDevice/notes goes through the bridge and the broker, a varying
            # while later, and the game judged the keyboard by that copy
            self.pub(TOPICS + "/device/usbnote", f"{msg[1]} {time.monotonic():.4f}")
        if self.port.here:               # the keyboard sounds its own keys itself, so never sent back to it
            self.sampler.midi(msg, base=USB_CH)
        self.port.send(list(msg))

    def track_external(self, msg):
        """The USB keyboard's notes held and pedals down, so an unplugged keyboard leaves none on."""
        held = getattr(self, "ext_held", None)
        if held is None:
            held = self.ext_held = set()
        if getattr(self, "ext_pedal", None) is None:
            self.ext_pedal = set()
        kind, ch = msg[0] & 0xF0, msg[0] & 0x0F
        if kind == 0x90 and len(msg) > 2 and msg[2]:
            held.add((ch, msg[1]))
        elif kind in (0x80, 0x90) and len(msg) > 1:
            held.discard((ch, msg[1]))
        elif kind == 0xB0 and len(msg) > 2 and msg[1] == 64:
            (self.ext_pedal.add if msg[2] >= 64 else self.ext_pedal.discard)(ch)
        elif kind == 0xB0 and len(msg) > 1 and msg[1] in (120, 123):
            held.difference_update({k for k in held if k[0] == ch})

    def release_external(self):
        """The USB keyboard went (unplugged, or no longer chosen): its notes and its pedal let go, here
        and for the bridge and the lesson engine, which would otherwise keep them on (pianoDevice/pedal)."""
        held, pedal = getattr(self, "ext_held", None) or set(), getattr(self, "ext_pedal", None) or set()
        self.ext_held, self.ext_pedal = set(), set()
        for ch in sorted(pedal):
            self.sampler.set_pedal(USB_CH + ch, False)
            self.port.send([0xB0 | ch, 64, 0])
        for ch, note in sorted(held):
            self.sampler.note_off(USB_CH + ch, note)
            self.port.send([0x80 | ch, note, 0])
        if held or pedal:
            log(f"USB keyboard gone: {len(held)} notes and {len(pedal)} pedals let go")

    def watch_keyboards(self):
        """Every 2 s: the list of USB keyboards for the screen (when it changes), and the one chosen
        connected in, again after it is unplugged and plugged back."""
        while True:
            try:
                found = self.port.keyboards()
                names = sorted(found)
                if names != self.kb_seen:
                    self.kb_seen = names
                    self.pub(TOPICS + "/device/keyboards", json.dumps(names), retain=True)
                want, out = set(), set()
                name = (self.kb.get("name") if self.kb.get("name") in found else names[0]) if names else None
                if (self.kb.get("mode") in ("external", "both") or getattr(self, "testing", False)) and name:   # the test hears it in any mode
                    want = {found[name]}
                if self.port.follow_external(want):
                    self.release_external()
                where = self.kb.get("out", "auto")
                if name and where != "device":
                    inputs = self.port.keyboard_inputs()
                    if name in inputs:
                        out = {inputs[name]}
                if where == "auto":
                    # one place: a keyboard chosen to play that takes MIDI in has a sound of its own, and everything
                    # goes there; otherwise these speakers. "both" played everything twice, here and on the keyboard
                    where = "keyboard" if out and self.kb.get("mode") in ("external", "both") else "device"
                    if where == "device":
                        out = set()
                self.port.follow_out(out)
                # the keyboard chosen as where the sound is heard: there only. Unplugged it is silent until it is
                # back (18.12.2026: it went to the device's output, a Bluetooth speaker, "why?"), but the alarm,
                # which is never silent. Automatic, with no keyboard to take it, stays here
                self.port.alarm_on = lambda: bool(self.alarm)
                self.port.kb_wait = where == "keyboard" and not out
                self.port.here = where != "keyboard"
                # its sound is for whichever plays: the keys, the screen, a song or a lesson
                self.port.there = bool(out)
            except Exception as e:           # never the end of the keys' program
                log(f"Keyboards: {e}")
            time.sleep(2)

    def touch_message(self, text):
        """ "on 64" or "off 64", from the broker or from the screen's local port (listen_touch), with the
        screen's number for the press after it ("on 64 812-17"): the same press arrives both ways and is
        played once, whichever comes first."""
        import re
        parts = text.strip().lower().split()
        if len(parts) not in (2, 3) or parts[0] not in ("on", "off", "fxon", "fxoff", "duelon", "dueloff") or \
                not re.fullmatch(r"[0-9]+", parts[1]):
            return
        with self.touch_lock:
            if len(parts) == 3:
                if parts[2] in self.touch_seen:
                    return
                self.touch_seen.append(parts[2])
            if parts[0].startswith("fx"):
                self.fx_note(int(parts[1]), parts[0] == "fxon")
                return
            if parts[0].startswith("duel"):
                self.duel_note(int(parts[1]), parts[0] == "duelon")
                return
            self.touch_note(int(parts[1]), parts[0] == "on")

    def fx_note(self, note, down):
        """A feeling sound of the anime theme's girl (device/ui/anime.py): a short motif on the device's own
        piano, on a channel of its own. It is only heard: it never goes on to the bridge or the lesson engine,
        so in a lesson it is never taken for a key played."""
        if not LOW <= note <= HIGH:
            return
        if self.port.here:
            self.sampler.voice_of[FX_CH] = 0      # always the grand piano, whatever a song chose for the channel
            if down:
                self.sampler.note_on(FX_CH, note, FX_VELOCITY)
            else:
                self.sampler.note_off(FX_CH, note)
        # the sound on the USB keyboard (Settings › Keyboard, its own sound): the motifs were silent there, the
        # lesson's opening, its end and "next time" with no sound at all (21.11.2026). Heard on it as the duel's
        # notes are (duel_note); the keyboard does not send back what it is sent, so it is never a key played
        if self.port.there:
            self.port.to_keyboard([0x90, note, FX_VELOCITY] if down else [0x80, note, 0])

    def listen_touch(self):
        """The keys touched on the screen, straight from it on this machine (127.0.0.1 only), so a touch
        never waits on the broker."""
        import socket
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.bind(("127.0.0.1", TOUCH_PORT))
        except OSError as e:
            log(f"Touch port {TOUCH_PORT} not open ({e}): touched keys come through the broker only")
            return
        while True:
            try:
                data, _ = sock.recvfrom(512)
                if data.startswith(b"T\t"):
                    self.control_local(data)
                    continue
                self.touch_message(data.decode(errors="replace"))
            except Exception as e:                    # one bad datagram never ends the listener
                log(f"Touch port: {type(e).__name__}: {e}")
                time.sleep(0.05)

    def control_local(self, data):
        """One of the screen's messages to this service (keys on or off, the test, the keyboard, a lesson's note,
        the keys' map, the octave, the pedal), straight from the screen on this machine as "T<tab>topic<tab>payload",
        beside the broker's copy (14.12.2026: with the broker away the screen could not set the device at all)."""
        import types
        _t, topic, payload = (data.split(b"\t", 2) + [b"", b""])[:3]
        topic = topic.decode(errors="replace")
        if not topic.startswith(TOPICS + "/") or topic[len(TOPICS):] not in CONTROL_TOPICS:
            return
        handle = getattr(self, "control_handle", None)
        if handle is None or self.control_twin(topic, payload, "local"):
            return
        handle(types.SimpleNamespace(topic=topic, payload=payload))

    def control_twin(self, topic, payload, way):
        """True for the broker's copy of a message the screen (or the lesson engine) already sent on this machine,
        within 5 s: it is dropped, not applied a second time. Both for a step ("+1" of the octave, taken once) and
        for a state: the screen sends a lesson's next note many times a second, and a broker's copy coming after
        the next local one set the keys back to the note before it (the game heard a key in the wrong octave).
        A local message is always applied; a broker's message with no local twin (another sender, or no local
        port) is applied as it was."""
        if not topic.startswith(TOPICS + "/") or topic[len(TOPICS):] not in CONTROL_TOPICS:
            return False
        with self.__dict__.setdefault("_twin_lock", threading.Lock()):
            now = time.monotonic()
            seen = self.__dict__.setdefault("_twins", [])
            seen[:] = [x for x in seen if now - x[2] < 5.0]
            if way == "local":
                seen.append((topic, payload, now))
                return False
            for i, (t, p, _at) in enumerate(seen):
                if t == topic and p == payload:
                    del seen[i]
                    return True
            return False

    def touch_note(self, note, down):
        """A key touched on the screen, sounded and sent on exactly like one of the keys."""
        if not LOW <= note <= HIGH:
            return
        touched = getattr(self, "touched", None)
        if touched is None:
            touched = self.touched = {}
        if down:
            played = touched[note] = self.at_height(note)
        else:
            played = touched.pop(note, note)      # let go as it was played, even if the lesson moved on
        self.sound_note(played, down, pressed=time.monotonic() if down else None)

    def duel_note(self, note, down):
        """A note the game's duel plays for the figure (device/ui/views_game.py): heard where the sound was chosen,
        as loud as the keys, on these speakers on the fx channel and on the USB keyboard as a key is. Never sent on
        to the bridge or the lesson engine, so it is never taken for a key the player played."""
        if not LOW <= note <= HIGH:
            return
        if self.port.here:
            self.sampler.voice_of[FX_CH] = 0
            if down:
                self.sampler.note_on(FX_CH, note, VELOCITY)
            else:
                self.sampler.note_off(FX_CH, note)
        if self.port.there:
            self.port.to_keyboard([0x90, note, VELOCITY] if down else [0x80, note, 0])

    def at_height(self, note):
        """In a lesson the keys stay in one octave, and the key of the note the lesson waits for
        sounds at the song's own height (pianoDevice/device/expect). The two C keys are told apart."""
        # A keys' map (a white-key song: Hatikva, Bella Ciao) already says what each key sounds. The game still sends
        # the coming notes at the song's own heights, and a key whose own name matched one of them was moved to that
        # height first and then through the map a second time: a wrong note, or the right one in the wrong octave
        # (14.12.2026, "it does not change octaves right"). With a map the key goes to it as it is; a note folded an
        # octave comes as "key:octaves" and is heard there (sound_note)
        if isinstance(getattr(getattr(self, "port", None), "keymap", None), tuple):
            return note
        want = self.current_expect()
        # C has two keys, and key 1 and the high C are not the same sound (12.12.2026: "fail it"): the lesson places
        # its C on one of them (60 or 72), and the other C key is sent as itself, at the lesson's height, so the
        # engine judges it wrong and it is heard as the other C
        k = note - self.base()

        def other_c(m):
            return note % 12 == 0 and k in (0, 12) and m in (60, 72) and m - 60 != k

        if want is not None and note % 12 == want % 12 and LOW <= want <= HIGH:
            return 60 + k if other_c(want) else want
        if want is not None:
            for m in getattr(self, "expect_more", ()):
                if m % 12 == note % 12 and LOW <= m <= HIGH and not other_c(m):
                    return m
        return note

    def current_expect(self):
        """The note the lesson waits for: -1 in a lesson that waits for none (a demo, the count-in, a
        pause), None out of one. One not sent again for EXPECT_TTL seconds is dropped, so a screen
        that restarted or a lost last "" never leaves the keys in a lesson."""
        want = getattr(self, "expect", None)
        at = getattr(self, "expect_at", None)
        if want is not None and at is not None and time.monotonic() - at > EXPECT_TTL:
            self.expect = want = None
        return want

    def set_octave(self, value):
        value = max(1, min(7, value))
        if value != self.octave:
            self.octave = value
            save_settings(octave=value)
            log(f"Octave {value}")
        self.pub(TOPICS + "/device/octave", str(self.octave), retain=True)

    def set_pedal(self, down):
        self.pedal_latched = down
        save_settings(pedal=down)
        self.sampler.set_pedal(DEV_CH, down)
        if self.port.there:
            self.port.to_keyboard([0xB0, 64, 127 if down else 0])
        self.port.send([0xB0, 64, 127 if down else 0])      # the bridge publishes it as pianoDevice/pedal
        self.pub(TOPICS + "/device/pedal", "on" if down else "off", retain=True)

    # ---- the buttons
    def button(self, name, action=""):
        if action == "hold" and self.swallowed == name:
            return                       # the same press that stopped something
        stop = load_settings().get("stop_button", "ok")
        if not action and name == stop and self.stop_press("Armonico Pi stop button"):
            self.swallowed = name
            return
        self.pub(TOPICS + "/device/button", name + (":" + action if action else ""))

    def button_pressed(self, name, b, wait=BUTTON_SURE):
        """A button counts only when it is still down BUTTON_SURE after it went down (18.12.2026: a lesson started by
        itself on an idle screen; the ✓ of the rest screen starts one). A spike on a long wire or from a cable nearby
        passes the 20 ms debounce, but no finger presses a button for less than a tenth of a second. The keys are not
        held back: the game judges them to the millisecond."""
        def check():
            try:
                down = bool(b.is_pressed)
            except Exception:
                down = True
            if down:
                self.button(name)
            else:
                n = self.__dict__.setdefault("button_noise", {})
                n[name] = n.get(name, 0) + 1
                log(f"Button noise: {name} was down for less than {wait * 1000:.0f} ms, left out (×{n[name]})")
        threading.Timer(wait, check).start()

    def button_up(self, name):
        if self.swallowed == name:
            self.swallowed = None
        self.pub(TOPICS + "/device/button/up", name)

    def watch_screen(self, rounds=None):
        """The automatic stop for the screen: the screen program that crashed, was killed or was stopped
        while the alarm or a song plays stops them, with no key pressed (as the units' ExecStopPost do for
        this service and the lesson engine). Once a second, and only while something plays it reads one
        small file and looks for one /proc entry; the bridge's flags otherwise (two stat calls).
        rounds: for the tests, how many looks before it returns."""
        seen = None                       # the screen's pid, seen alive while something played
        said = None
        while rounds is None or rounds > 0:
            if rounds is not None:
                rounds -= 1
            time.sleep(1)
            try:
                if not (self.alarm or self.song or local_playing() is True):
                    seen = None
                    continue
                pid, on_purpose = read_screen_ready()
                if seen is not None and not os.path.exists(f"/proc/{seen}"):
                    if not (on_purpose and pid == seen):
                        log(f"The screen program ({seen}) ended while the {'alarm' if self.alarm else 'song'} played: stopping it")
                        self.stop_now("Screen stopped")
                    seen = None
                if pid is not None and not on_purpose and os.path.exists(f"/proc/{pid}"):
                    seen = pid
            except Exception as e:
                if str(e) != said:
                    log(f"Screen watch: {e}")
                    said = str(e)

    def watch_power(self):
        """The power button (GPIO3, the gpio-shutdown overlay) is a key on an input device. logind
        leaves it alone on the device, so a press asks on the screen; held 4 seconds it shuts down
        without the screen, through the same root request the screen uses.

        Not found yet (or its device went away): looked for again every POWER_LOOK seconds, a few
        reads in /sys, instead of giving up for the life of the service. On a Pi 3 or 4 there is no overlay (I2C
        is on for the Argon fan, device/fan.py): the button is read by GPIO3's level."""
        import struct
        fmt = "llHHi"                                   # struct input_event: time, type, code, value
        size, KEY_POWER = struct.calcsize(fmt), 116
        self.power_down_at = None
        said = None                                     # the last thing logged, so a wait logs once
        while True:
            dev = find_power_button()
            if dev is None:
                # no overlay (a Pi 3 or 4: I2C is on for the Argon fan, device/fan.py): GPIO3's level
                level = level_reader()
                if level is not None:
                    log("Power button: read by the level of GPIO3 (I2C is on, so there is no gpio-shutdown overlay)")
                    said = None
                    self._read_power_level(level)
                    continue
            if dev is None:
                if said != "none":
                    log(f"Power button: no gpio-keys device with KEY_POWER yet, looking again every {POWER_LOOK} s")
                    said = "none"
                time.sleep(POWER_LOOK)
                continue
            try:
                f = open(dev, "rb", buffering=0)
            except OSError as e:
                if said != f"open {dev}":
                    log(f"Power button: {e} (the input group is needed), trying again every {POWER_LOOK} s")
                    said = f"open {dev}"
                time.sleep(POWER_LOOK)
                continue
            log(f"Power button on {dev}")
            said = None
            try:
                self._read_power(f, fmt, size, KEY_POWER)
            except OSError as e:
                log(f"Power button: {e}")
            finally:
                f.close()
            log("Power button: its input device went away, looking for it again")
            time.sleep(POWER_LOOK)

    def _read_power(self, f, fmt, size, KEY_POWER):
        import struct
        while True:
            data = f.read(size)
            if len(data) < size:
                return
            _, _, typ, code, value = struct.unpack(fmt, data)
            if typ != 1 or code != KEY_POWER:
                continue
            self._power_key(value)

    def _power_key(self, value):
        """1: the power button went down, 0: it came up. 21.12.2026: a short press locks the screen or opens it ("press",
        sent as it comes up), held POWER_ASK seconds the screen asks to shut down ("hold"), held 4 seconds it shuts
        down."""
        if value == 1:
            down_at = self.power_down_at = time.monotonic()
            self.power_asked = False
            # 22.12.2026 ("a long press, as long as the long press on the touch, exactly the same"): the screen times
            # the hold on the lock itself, from this "down" to the "up", with the same ring and the same seconds
            self.pub(TOPICS + "/device/power", "down")
            threading.Timer(POWER_ASK, self.power_ask, args=(down_at,)).start()
            threading.Timer(4.0, self.power_held, args=(down_at,)).start()
        elif value == 0:
            self.pub(TOPICS + "/device/power", "up")
            if self.power_down_at is not None and not getattr(self, "power_asked", False):
                self.pub(TOPICS + "/device/power", "press")
            self.power_down_at = None

    def power_ask(self, at):
        if getattr(self, "power_down_at", None) == at:
            self.power_asked = True
            self.pub(TOPICS + "/device/power", "hold")

    def _read_power_level(self, level):
        """The power button by GPIO3's level, while there is no gpio-shutdown overlay (I2C holds the pin).
        Ends when the overlay's input device is there again, so watch_power takes it."""
        def readings():
            checked = time.monotonic()
            while True:
                if time.monotonic() - checked > POWER_LOOK:
                    checked = time.monotonic()
                    if find_power_button() is not None:
                        return
                yield level()
                time.sleep(LEVEL_LOOK)
        for value in debounce(readings()):
            self._power_key(value)

    def power_held(self, at):
        if getattr(self, "test_quiet", False):
            log("Power button held during the full check: not shutting down")
            return
        if getattr(self, "power_down_at", None) == at:
            try:
                # whole or not at all: the root unit can start on the file's creation, and read it empty
                req = DATA_DIR / "device-request"
                tmp = req.with_name(f".device-request.{os.getpid()}.tmp")
                fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "w") as f:
                    f.write(json.dumps({"id": "0" * 12, "action": "shutdown", "args": {}}))
                os.replace(tmp, req)
                log("Power button held: shutting down")
            except OSError as e:
                log(f"Power button: {e}")

    def start_gpio(self):
        """The keys and buttons on GPIO. A pin that could not be taken (the GPIO chip not ready yet at boot,
        its group not applied yet, a pin held for a moment by another program) is tried again every
        GPIO_RETRY seconds for GPIO_TRIES rounds, instead of leaving the keys dead until a restart (14.12.2026:
        Linux saw the presses, Armonico none). What was taken and why the rest was not goes to
        DATA_DIR/device/gpio.json, which armonico check reads."""
        self.keys, self.buttons = [], []
        self.gpio_done = set()               # "key 3", "button ok": taken already
        self.gpio_why = {}                   # the same names: why not, the last time
        if not self._gpio_round():
            return
        if len(self.gpio_done) < len(KEY_PINS) + len(BUTTON_PINS):
            threading.Thread(target=self._gpio_retry, daemon=True).start()

    def _gpio_retry(self):
        for _ in range(GPIO_TRIES):
            time.sleep(GPIO_RETRY)
            if not self._gpio_round(again=True) or len(self.gpio_done) == len(KEY_PINS) + len(BUTTON_PINS):
                return
        log(f"GPIO: gave up after {GPIO_TRIES} more rounds: " + "; ".join(f"{k}: {v}" for k, v in self.gpio_why.items()))

    def _gpio_round(self, again=False):
        """One round over the pins not taken yet. False when another round cannot help (no gpiozero)."""
        try:
            from gpiozero import Button
        except ImportError:
            self._gpio_state("gpiozero is missing: sudo apt install python3-gpiozero python3-lgpio")
            log("gpiozero is missing: no keys. sudo apt install python3-gpiozero python3-lgpio")
            return False
        except Exception as e:
            self._gpio_state(f"gpiozero did not load: {type(e).__name__}: {e}")
            log(f"gpiozero did not load ({type(e).__name__}: {e}): no keys or buttons")
            return False
        # Any failure of gpiozero (no pin factory, a pin busy or claimed by an overlay, a GPIO chip
        # that is not there) costs only the keys or buttons it hit: the sound, MQTT and the USB
        # keyboard go on. A failure of the pin factory itself hits every pin, so it ends the round at once.
        before = len(self.gpio_done)
        error = ""

        def make(what, pin, **kw):
            try:
                b = Button(pin, pull_up=True, bounce_time=BOUNCE, **kw)
            except Exception as e:
                why = f"GPIO{pin}: {type(e).__name__}: {e}"
                if self.gpio_why.get(what) != why:
                    log(f"GPIO: {what} on GPIO{pin} skipped: {type(e).__name__}: {e}")
                self.gpio_why[what] = why
                if type(e).__name__ == "BadPinFactory":
                    raise
                return None
            self.gpio_why.pop(what, None)
            self.gpio_done.add(what)
            return b
        try:
            for i, pin in enumerate(KEY_PINS):
                if f"key {i}" in self.gpio_done:
                    continue
                b = make(f"key {i}", pin)
                if b is None:
                    continue
                b.when_pressed = lambda i=i, b=b: self.key(i, True, b)
                b.when_released = lambda i=i, b=b: self.key(i, False, b)
                self.keys.append(b)
            for name, pin in BUTTON_PINS.items():
                if f"button {name}" in self.gpio_done:
                    continue
                b = make(f"button {name}", int(pin), hold_time=HOLD)
                if b is None:
                    continue
                b.when_pressed = lambda n=name, b=b: self.button_pressed(n, b)
                b.when_held = lambda n=name: self.button(n, "hold")
                b.when_released = lambda n=name: self.button_up(n)
                self.buttons.append(b)
        except Exception as e:
            error = f"no pin factory: {type(e).__name__}: {e}"
            if not again:
                log(f"GPIO: no pin factory ({type(e).__name__}: {e}): no keys or buttons. "
                    "The sound, MQTT and a USB keyboard still work")
        failed = [k for k in self.gpio_why]
        if not again or len(self.gpio_done) != before:
            factory = ""
            try:
                from gpiozero import Device as _GD
                factory = type(_GD.pin_factory).__name__ if _GD.pin_factory is not None else ""
            except Exception:
                pass
            log(f"GPIO: {len(self.keys)} keys, {len(self.buttons)} buttons"
                + (f" ({factory})" if factory else "")
                + (f", {len(failed)} not taken ({', '.join(failed)})" if failed else ""))
        self._gpio_state(error)
        return True

    def _gpio_state(self, error=""):
        try:
            from gpiozero import Device as _GD
            factory = type(_GD.pin_factory).__name__ if _GD.pin_factory is not None else ""
        except Exception:
            factory = ""
        versions = self.__dict__.get("_gpio_versions")
        if versions is None:
            versions = {}
            try:
                from importlib.metadata import version, PackageNotFoundError
                for name in ("gpiozero", "lgpio", "rpi-lgpio"):
                    try:
                        versions[name] = version(name)
                    except PackageNotFoundError:
                        pass
            except Exception:
                pass
            self._gpio_versions = versions
        state = {"at": int(time.time()), "versions": versions,
                 "keys": len(getattr(self, "keys", [])), "keys_all": len(KEY_PINS),
                 "buttons": len(getattr(self, "buttons", [])), "buttons_all": len(BUTTON_PINS),
                 "factory": factory, "error": error, "not_taken": dict(getattr(self, "gpio_why", {}))}
        try:
            d = DATA_DIR / "device"
            d.mkdir(parents=True, exist_ok=True)
            tmp = d / f".gpio.{os.getpid()}.tmp"
            tmp.write_text(json.dumps(state, ensure_ascii=False))
            tmp.replace(d / "gpio.json")
        except OSError:
            pass

    def start_mqtt(self):
        try:
            import paho.mqtt.client as mqtt
        except ImportError:
            log("paho-mqtt is missing: no buttons on the screen")
            return
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"armonico-device-{os.getpid()}-{os.urandom(3).hex()}")
        if MQTT_USER:
            c.username_pw_set(MQTT_USER, MQTT_PASS)
        c.will_set(TOPICS + "/device/state", "offline", retain=True)
        # each message goes out at once (TCP_NODELAY): without it a second small message within 40 ms of
        # the first waits for the first's answer (the 8-hour load test of 24.12.2026: 28% of the keys took 40 to 50 ms
        # to the bridge, 53% of those played less than half a second after another, and almost none in between)
        c.on_socket_open = lambda cl, u, sock: _mqtt_nodelay(sock)

        def on_connect(cl, u, f, rc, p=None):
            failed = getattr(rc, "is_failure", False) if not isinstance(rc, int) else rc != 0
            if failed:
                log(f"MQTT: {MQTT_HOST}:{MQTT_PORT} refused the connection: {rc}. The keys still sound, and the screen "
                    "gets the presses on this machine")
                return
            log(f"MQTT: connected to {MQTT_HOST}:{MQTT_PORT}")
            cl.subscribe([(TOPICS + "/device/octave/set", 0),
                          (TOPICS + "/device/pedal/set", 0), (TOPICS + "/device/note", 0),
                          (TOPICS + "/device/keys/set", 0), (TOPICS + "/device/keyboard/set", 0),
                          (TOPICS + "/device/test", 0),
                          (TOPICS + "/device/expect", 0), (TOPICS + "/game/keymap", 0),
                          (TOPICS + "/alarm/status", 0), (TOPICS + "/play/status", 0)])   # retained, from the bridge
            cl.publish(TOPICS + "/device/state", "online", retain=True)
            self.kb_seen = None              # the keyboards' list again on this connection
            cl.publish(TOPICS + "/device/octave", str(self.octave), retain=True)
            cl.publish(TOPICS + "/device/pedal", "on" if self.pedal_latched else "off", retain=True)

        def on_message(cl, u, msg):
            # nothing a message holds may end paho's network thread (paho 2 lets the error out of it,
            # and the device then lost MQTT while the service still looked healthy)
            try:
                if self.control_twin(msg.topic, msg.payload, "mqtt"):
                    return
                handle(msg)
            except Exception as e:
                log(f"MQTT {msg.topic}: {e}")

        def handle(msg):
            import re
            text = msg.payload.decode(errors="replace").strip().lower()
            if msg.topic == TOPICS + "/device/octave/set":
                try:
                    self.set_octave(self.octave + int(text) if text[:1] in "+-" else int(text))
                except ValueError:
                    pass
            elif msg.topic == TOPICS + "/device/note":     # a key touched on the screen: "on 64" / "off 64"
                self.touch_message(text)
            elif msg.topic == TOPICS + "/device/pedal/set":
                self.set_pedal(text in ("on", "1", "true"))
            elif msg.topic == TOPICS + "/device/expect":   # the note a lesson waits for, -1 for none yet, or empty
                # one note (a lesson), or the game's next note and then the heights of the notes after it,
                # one for each key ("60 55 67"): each key sounds at its own note's height
                parts = text.split()
                # "67:-1": the key, and its note an octave below the key's sound (a folded note of a white-key tune)
                first = re.fullmatch(r"([0-9]+):(-?[0-9])", parts[0]) if parts else None
                self.expect_oct = int(first.group(2)) if first else 0
                if first:
                    parts[0] = first.group(1)
                ok = parts and re.fullmatch(r"-1|[0-9]+", parts[0]) and all(re.fullmatch(r"[0-9]+", p) for p in parts[1:])
                self.expect = int(parts[0]) if ok else None
                self.expect_more = tuple(int(p) for p in parts[1:]) if ok else ()
                self.expect_at = time.monotonic()
            elif msg.topic == TOPICS + "/game/keymap":    # a lesson's keys' map (piano_game.relative_keymap), or empty
                parts = text.split()
                ok = len(parts) == 13 and all(re.fullmatch(r"[0-9]{1,3}", p) and LOW <= int(p) <= HIGH for p in parts)
                self.port.keymap = tuple(int(p) for p in parts) if ok else None
            elif msg.topic == TOPICS + "/device/keys/set":
                self.keys_on = text != "off"
            elif msg.topic == TOPICS + "/device/test":
                self.testing = text in ("on", "quiet")
                self.test_quiet = text == "quiet"
            elif msg.topic == TOPICS + "/device/keyboard/set":
                try:
                    kb = json.loads(msg.payload.decode(errors="replace"))
                except ValueError:
                    kb = None
                if isinstance(kb, dict) and kb.get("mode") in ("internal", "external", "both"):
                    out = kb.get("out")
                    # "both" (the device and the keyboard, everything twice) was taken out (21.11.2026): automatic
                    if out not in ("auto", "device", "keyboard"):   # an older screen: "sound" on or off
                        out = "auto" if out == "both" or kb.get("sound", True) else "keyboard"
                    self.kb = {"mode": kb["mode"], "name": str(kb.get("name") or ""), "out": out}
                    self.kb_seen = None      # the list again with the next look, for a screen that just came
            elif msg.topic == TOPICS + "/alarm/status":
                self.alarm = text == "on"
            elif msg.topic == TOPICS + "/play/status":
                self.song = text == "playing"

        def on_disconnect(cl, u, f, rc=None, p=None):
            log(f"MQTT: disconnected from {MQTT_HOST}:{MQTT_PORT} ({rc})")

        self.control_handle = handle     # the screen's same messages on this machine (listen_touch, "T\t" lines)
        c.on_connect, c.on_message, c.on_disconnect = on_connect, on_message, on_disconnect
        c.reconnect_delay_set(1, 30)
        try:
            c.connect_async(MQTT_HOST, MQTT_PORT, keepalive=30)
            c.loop_start()
            self.mqtt = c
        except (OSError, ValueError) as e:
            log(f"MQTT: {e}")

    def pub(self, topic, payload, retain=False):
        if topic[len(TOPICS):] in LOCAL_TOPICS and topic.startswith(TOPICS):
            self.local_event(topic, payload)
        if getattr(self, "mqtt", None) is not None:
            try:
                self.mqtt.publish(topic, payload, retain=retain)
            except Exception as e:           # a press is never lost to the broker's client: the screen has its copy
                log(f"MQTT publish {topic}: {type(e).__name__}: {e}")

    def local_event(self, topic, payload):
        """A press, straight to the screen program on this machine (screen.py, listen_device), whatever the broker
        does. The broker's copy still goes out, for Home Assistant and the rest; the screen takes each press once."""
        import socket
        sock = getattr(self, "_event_sock", None)
        try:
            if sock is None:
                sock = self._event_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.sendto(f"{topic}\t{payload}".encode(), ("127.0.0.1", EVENT_PORT))
        except OSError:
            pass
        self.press_note(topic, payload)

    def press_note(self, topic, payload):
        """The first presses after a start, and then a count once a minute, in the log: a press that the screen
        did not show can be told from one that never came here."""
        if topic.endswith("/button/up"):
            return
        n = self.__dict__.setdefault("press_count", [0])
        n[0] += 1
        now = time.monotonic()
        if n[0] <= 5:
            log(f"Press: {topic[len(TOPICS) + 1:]} {payload} (broker {'connected' if self.broker_up() else 'NOT connected'})")
        elif now - self.__dict__.get("press_said", 0) > 60:
            self.press_said = now
            log(f"Presses so far: {n[0]} (broker {'connected' if self.broker_up() else 'NOT connected'})")


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "prepare":
        return prepare()
    Device()
    log("Armonico Pi is ready")
    threading.Event().wait()


if __name__ == "__main__":
    main()
