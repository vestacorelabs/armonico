"""views_game.py - the game on the device: the notes of a song fall onto the keys, in the song's own time.

The song runs at its tempo and does not wait: each note falls down the lane over its key and has to be
played as it touches the top of its key. A note played close to that moment says how close
(perfect, good or almost) and, when not perfect, whether it was early or late, so the player knows which
way to correct. A note that passes its key unplayed is a miss, and so is a wrong key: each costs one of
5 lives, and 10 in a row win one back. No lives left: out, and any key starts again. A song played to its
end can be played again. The tempo is the player's: chosen once (− + or ▼ ▲ before a song), kept in the
settings for every song until it is changed, never moved by the game itself.

The game plays on the rest screen: the time and the date stay where they are, the figure stands smaller
in the middle on a keyboard as wide as the screen, and the notes fall over the sky onto its keys. The song
and the tempo are in the corner: ‹ › change the song (the engine's pick first: a started song that is
fading, or the one remembered least, or the easiest: /api/game, game_song in piano_game.py, then all the
others), − + and ▼ ▲ the tempo (10% to 150% of the file's own speed, in steps of 10). Any key or ✓ plays the song shown; while it plays, ✓ stops it.
The keys are the device's own keys, on the screen and on the device, and the keys of a keyboard on USB.
A key is judged at the moment it was pressed, not at the frame that sees it: pianoDevice/notes carries the time
it came (screen.py), and a touch is judged as it lands (game_touched). Before, the presses came through the
engine's /state, asked every 0.1 s, so every key was late by up to a fifth of a second and the
judgement said late or early when the key was on time.
The sound is the lesson's: the keys stay in the octave every song is fitted to, and the key of the note coming
sounds at the song's own height (game_want, screen.follow_game, pianoDevice/device/expect). Before, the keys played
in whatever octave free play had left them, so the song was heard at the wrong height.
A song whose file has a band is played with it, in the game's time, so the ear has the beat and not only the
eye (game_band_sync). A song with the tune alone plays as before.

The duel (a chip in the corner before a song, kept in the settings): the song is cut into short phrases and the
figure plays every other one, the first, where the sound was chosen (armonico_pi.py duel_note: it is heard, never
taken for a key played). The player answers with the phrase after it. Each round is her phrase and the player's answer: the one
played more exactly takes it. Her hand is the game's own, a little uneven, and it follows the player: a round won
makes her surer, a round lost less sure (duel_skill in the settings). In a duel no lives are lost: a miss or a
wrong key costs the round instead. The anime theme's girl is "she"; in the other themes it is Armonico.
"""
import gc
import random
import threading
import time

from .canvas import W
from .widgets import alpha

from .widgets import BAR

# The keyboard, as wide as the screen. A little taller than it was (98 and 60), toward the lesson's keys (172 and
# 104, widgets.keyboard) but not as tall, so the notes still have the sky to fall in
KW, KH, GAP = 92, 124, 4
BW, BH = 54, 76
KEYS_Y = 480 - BAR - 8 - KH      # just over the bar
TOP = 140                        # the notes come into view under the date
LAND = KEYS_Y                    # a note is due as it touches the top of its key
SPEED = (LAND - TOP) / 1.5       # plan units a second: each note is in view for a second and a half
# seconds from the key's edge, early or late: the least they are. Perfect was 0.09 and good 0.18 until 18.11.2026: a
# key played right beside its note was told "good, early", while playing is never to the exact hundredth of a second
PERFECT, GOOD, ALMOST = 0.13, 0.22, 0.3
# Each note's window grows with the room around it (note_window): at a slow tempo the notes are a second or more
# apart, and a key played a little early by the hand's own feel was 0.3 s out, let be as "far too soon", and its
# note then counted as missed. Half the gap to the nearer neighbour, up to WINDOW_MAX; perfect and good grow with it.
WINDOW_SHARE, WINDOW_MAX = 0.45, 0.9
# A press is always seen a little after the hand made it, and the picture a little after it was drawn: a key of
# the device is held back 20 ms against chatter (BOUNCE, armonico_pi.py) and comes through the broker, a touch waits
# for the next frame, and a frame drawn is on the screen about a frame later (30 a second). Together about 60 ms,
# an estimate and not a measurement: without it a key played exactly on its note was told "late" every time.
SEEN_LATE = 0.06
# What the hand adds on top, learned from the player: a Bluetooth speaker plays about 0.2 s late, and a player who
# follows the sound then presses every key late by as much, and was told "late" or "missed" again and again. After
# each song the median of how far the keys came from their notes moves this halfway there (game_learn), kept in
# the settings ("game_latency"), within LATENCY_MAX. A player who is sometimes early and sometimes late moves it
# by nothing: only a steady lead or lag is taken away.
LATENCY_MAX = 0.15
TOUCH_LAG = 0.15   # a touch is read this much after the finger lands (18.12.2026, the device's log: +190 ms with none)
# Kept in the settings under a new name (game_lag): the old game_latency could grow to 0.3 s and then lock there. A
# key played on time was then judged 0.36 s early, past the window, so it was let be and its note counted as a miss,
# and a miss teaches nothing: the lag never came back down. Under ALMOST, a key played on time is always judged
# (early at worst), and that teaches the lag back toward 0.
LAG_KEY = "game_lag"
LAG_VERSION = 2                  # the lag learned is started again when this changes (game_latency)
# How late a Bluetooth device's sound comes out (15.12.2026): the band is played this much sooner on Bluetooth
# (game_band_sync). PipeWire's own estimate for a Bluetooth speaker here was about 0.14 s (14.11.2026); the AOC
# earbuds report no delay of their own (MediaTransport1 Delay), so the estimate stands for all of them.
BT_SOUND_LATE = 0.15
DECIDE = 0.1                     # seconds a note past its window waits before it is called a miss: a key pressed in
                                 # time whose message is still on its way (the broker, a busy Pi) is judged first
LEARN_MIN = 8                    # hits in a song before it teaches anything
LIVES, BACK_AFTER = 5, 10
# the file's own speed is 100%: every note keeps its time from the file, all of them multiplied by the same 1/tempo
TEMPOS = tuple(round(0.1 * k, 1) for k in range(1, 16))     # 10% to 150%
COUNT_BEATS = 4
COUNT_MAX = 1.0                  # seconds: the longest beat of the count-in (at 10% a beat of the song is seconds long)
GIRL_GAP = 25.0                  # seconds at least between two of the anime girl's reactions in the game (game_girl)
FIG_S = 0.66                     # the figure's size in the game, standing on the keys
# a key of the device or a touch comes back on pianoDevice/notes within this: the same press. 1.5 s until 12.12.2026,
# when a copy that came later through a slow broker (seen at 1.5 to 3 s on Wi-Fi) was judged again: a second press
TOUCH_COPY = 6.0
KEY_LATE = 5.0                   # a device key's own time is believed this far back (game_device_key): 1 s before
WHITES = (0, 2, 4, 5, 7, 9, 11, 12)
BLACKS = ((1, 0), (3, 1), (6, 3), (8, 4), (10, 5))
LABEL = {0: "1", 1: "1#", 2: "2", 3: "2#", 4: "3", 5: "4", 6: "4#", 7: "5", 8: "5#", 9: "6", 10: "6#", 11: "7", 12: "8"}   # as the keys under them are numbered
WRONG = (217, 72, 95)
HER = (238, 140, 190)            # the duel: her notes, her words over the keys
DUEL_MIN, DUEL_MAX = 4, 8        # notes in a phrase of the duel (duel_phrases)
SKILL_KEY, SKILL_LOW, SKILL_HIGH, SKILL_STEP = "duel_skill", 0.55, 0.97, 0.04
TIE = 0.03                       # a round whose two scores are this close is even
WRONG_COST = 0.5                 # a wrong key in the player's phrase takes this much off its score


def duel_phrases(steps):
    """Where the phrases of the duel start: DUEL_MIN to DUEL_MAX notes each, cut after the note with the longest
    step to the next one (a breath in the music) within that reach. An even number of phrases, the last the
    player's: a phrase left over is cut in two, or joined to the one before when too short for that. steps: each note's seconds to the next."""
    n = len(steps)
    starts, i = [], 0

    def breath(lo, hi):
        return max(range(lo, hi + 1), key=lambda j: (steps[j], -j))
    while True:
        starts.append(i)
        if n - i <= DUEL_MAX:
            break
        # this phrase ends DUEL_MIN to DUEL_MAX notes on, and leaves DUEL_MIN at least for the next
        i = breath(i + DUEL_MIN - 1, min(i + DUEL_MAX - 1, n - 1 - DUEL_MIN)) + 1
    if len(starts) % 2:
        a = starts[-1]
        if n - a >= 2 * DUEL_MIN:
            starts.append(breath(a + DUEL_MIN - 1, n - 1 - DUEL_MIN) + 1)     # the last one cut in two
        else:
            starts.pop()                                   # her last phrase goes into the player's before it
    return starts or [0]
SKY = (143, 205, 246)
GREEN = (122, 194, 154)
GOLD = (232, 182, 79)
X0 = (W - 8 * KW - 7 * GAP) / 2


def note_window(obs):
    """Each note's window (seconds early or late it is still judged): ALMOST at the least, else WINDOW_SHARE of the
    gap to the nearer note before or after it, up to WINDOW_MAX. In the song's time at the tempo chosen."""
    for j, o in enumerate(obs):
        gaps = [o["at"] - obs[j - 1]["at"]] if j else []
        if j + 1 < len(obs):
            gaps.append(obs[j + 1]["at"] - o["at"])
        gaps = [x for x in gaps if x > 0]
        o["w"] = min(WINDOW_MAX, max(ALMOST, WINDOW_SHARE * min(gaps))) if gaps else ALMOST


def game_base(notes):
    """The C under key 1: the one that puts the most notes on the 13 keys (then the lower). On the device the engine
    has fitted the song to them already (fit_device), so all are on them. Before, it was the C under the lowest
    note, and a song with one low note (a G under the keys) had all the rest an octave up, past the keys."""
    cs = range(min(notes) // 12 * 12, max(notes) // 12 * 12 + 1, 12)
    return max(cs, key=lambda c: (sum(c <= n <= c + 12 for n in notes), -c))


# The game's look (18.12.2026, game_look_demo.html, look 3 "colored lanes and beat", chosen by the user): each key has
# its colour, from red at the low C round to violet and red again at the high C. Its lane is lit in it faintly, its
# note is a bar of it falling onto its key, as on the lesson page in a browser and in every piano app on a computer
# (18.12.2026: no balls, "I never asked for circles"): a rounded bar 70% of the key's width, as long as the note lasts
# (to the next note), its key's name at its foot. Its place waits on the key as an outline that brightens as it comes
NOTE_COL = {0: (217, 101, 107), 1: (217, 101, 107), 2: (227, 143, 79), 3: (227, 143, 79), 4: (226, 191, 79),
            5: (134, 181, 106), 6: (134, 181, 106), 7: (63, 159, 152), 8: (63, 159, 152), 9: (111, 143, 214),
            10: (111, 143, 214), 11: (160, 124, 200), 12: (217, 101, 107)}
BAR_W = 0.7                      # a note's bar: its share of the key's width (the lesson page's .fall i)
BAR_MIN, BAR_MAX = 16, 150       # its length in plan units, at least (a quick note) and at most (a long one)
SHADOW_AHEAD = 1.0               # seconds before its time a note's shadow starts to show on the key
LANE_A, PULSE_A = 30, 18         # a lane's light (of 255), and how much more on each beat of the song


def key_tint(pc, k):
    """The key's colour mixed into white by k (0..1): the key coming, lit before it is played."""
    r, g, b = NOTE_COL.get(pc, GOLD)
    return (int(238 + (r - 238) * k), int(240 + (g - 240) * k), int(247 + (b - 247) * k))


def beat_pulse(g):
    """0..1, high on each beat of the song and falling within a quarter of it; 0 before the first note and after
    the end. The lanes' light follows it, so the beat is seen as well as heard (not a flicker: a soft rise)."""
    if not g or g.get("done") is not None or not g.get("obs"):
        return 0.0
    since = g["clock"] - g["obs"][0]["at"]
    if since < 0 or g.get("wait"):
        return 0.0
    ph = (since / max(0.15, g["beat"])) % 1.0
    return max(0.0, 1.0 - ph * 4)


def lane(pc):
    """(x, width, black) of the key a note falls to."""
    if pc in WHITES:
        return X0 + WHITES.index(pc) * (KW + GAP), KW, False
    a = dict(BLACKS)[pc]
    return X0 + (a + 1) * (KW + GAP) - GAP / 2 - BW / 2, BW, True


def same_key(pc, key):
    """Whether a key pressed is the key of a note: by the note's name, but C has two keys (0 and the high C, 12)
    and they are not the same sound, so a C counts only on its own key (12.12.2026, as in a lesson)."""
    return pc % 12 == key % 12 and (key % 12 != 0 or pc == key)


class GameViews:
    def init_game_state(self):
        self.game = None             # the song in play, see game_start
        self.game_song = None        # what /api/game answered, or {"ok": False}
        self.game_loading = False
        self.game_tempo = self.game_saved_tempo()   # the player's tempo for every song (game_set_tempo)
        self.game_pick = {"sel": 0, "first": 0}      # the song list before a song
        self.game_go = False         # a song was picked: it starts as soon as its notes arrive
        self.game_ready = None       # the picked song's notes, from the engine
        self.game_touch = []         # keys touched on the screen: (key, time), their pianoDevice/notes copy is dropped
        self.game_runs = 0           # songs started in this sitting: each run of the band has its number
        self.game_band_run = None    # the run the engine's band plays for now (game_band_sync)
        self.game_her_held = []      # the duel: her notes sounding now, (note, until)
        self.game_her_flash = {}     # the duel: when she last played each key (game_keys shows it in her color)

    # ---- the song
    def game_load(self, other=False, song=""):
        """The song is asked off the loop: the engine may need a moment to read the file. other: "Other
        song", or a key after the end: the song on screen is passed over when the rules allow another."""
        if self.game_loading:
            return
        skip = (self.game_song or {}).get("name", "") if other else ""
        self.game, self.game_loading = None, True
        if not song:
            self.game_song = None

        def go():
            from urllib.parse import quote
            q = f"?song={quote(song)}" if song else f"?skip={quote(skip)}" if skip else ""
            try:
                got = self.screen.engine._req("/api/game" + q, timeout=8)
            except Exception:
                got = {"ok": False}
            got = got if isinstance(got, dict) else {"ok": False}
            if song:
                self.game_ready = got                 # the picked song's notes: game_tick starts it
            else:
                self.game_song = got                  # the engine's pick, first on the list
            self.game_loading = False
        threading.Thread(target=go, daemon=True).start()

    def game_list(self):
        """The songs to pick from: the engine's pick first, then the rest in the Songs order."""
        rec = (self.game_song or {}).get("name") if (self.game_song or {}).get("ok") else None
        names = [s["name"] for s in self.screen.songs()]
        return ([rec] if rec else []) + [n for n in names if n != rec]

    def game_pick_move(self, d):
        gp, n = self.game_pick, len(self.game_list())
        if not n:
            return
        gp["sel"] = (gp["sel"] + d) % n
        self.game = None                          # ‹ › while a song plays: the other song waits for a key

    def game_play(self, i=None):
        """✓ on the list (or any key): the marked song is asked for and starts when it arrives."""
        names = self.game_list()
        if i is not None:
            self.game_pick["sel"] = i
        if not names or self.game_loading:
            return
        name = names[min(self.game_pick["sel"], len(names) - 1)]
        self.game_go = True
        # its notes already here (played before, or the engine's pick): it starts at once, without asking again
        for have in (self.game_ready, self.game_song):
            if have and have.get("ok") and have.get("name") == name and have.get("notes"):
                self.game_ready = have
                return
        self.game_ready = None
        self.game_load(song=name)

    def game_back(self):
        """✓ while a song plays or after it: stopped, the song just played still shown."""
        name = (self.game or {}).get("name")
        self.game = None
        self.game_stopped_at = self.t()               # keys from before the stop never start a song (game_key)
        names = self.game_list()
        if name in names:
            self.game_pick["sel"] = names.index(name)

    def game_saved_tempo(self):
        """The tempo kept in the settings (game_tempo), on the steps of TEMPOS; 100% until one is chosen."""
        try:
            v = float((getattr(self, "st", None) or {}).get("game_tempo", 1.0))
        except (TypeError, ValueError):
            v = 1.0
        if v != v or v in (float("inf"), float("-inf")):
            v = 1.0                                   # nan or inf in a hand-edited file: 100%
        return min(TEMPOS, key=lambda x: abs(x - v))

    def game_start(self, t, song=None):
        if getattr(self, "game_her_held", None):
            self.duel_release()
        song = song or self.game_ready or self.game_song or {}
        try:
            rows = [(int(r[0]), float(r[1]), int(r[2]) if len(r) > 2 else int(r[0])) for r in song.get("notes") or []]
        except (TypeError, ValueError, IndexError):
            rows = []
        if not rows:
            return
        # [key's note, seconds to the next, the note's own height]: the key comes from the note fitted to the 13
        # keys (as the lesson shows it), the sound from the song's own height. A part folded an octave to fit the
        # keys (Frère Jacques' last line, the low G) still sounds where the song has it (game_want)
        notes = [(n, s) for n, s, _ in rows]
        heights = [h for _, _, h in rows]
        # Python stops to look through everything in memory once in a few hundred frames: a jump in the middle of a song
        # (25.12.2026, "slows and stutters in Bella Ciao"; every song had one). It is done now, before the count-in, and
        # what is there is set aside until the song ends, so the looks during the song are short
        gc.unfreeze()
        gc.collect()
        gc.freeze()
        # the player's tempo, for every song as it is (game_set_tempo). Before, a song not set for started at a tempo
        # the game worked out for it and a song played through came again 10% faster: the number jumped between
        # 100% and the one chosen
        tempo = self.game_tempo
        steps = sorted(s for _, s in notes)
        try:
            file_beat = float(song.get("beat") or 0)
        except (TypeError, ValueError):
            file_beat = 0.0
        # the count-in at the file's own beat (its tempo, game_song), at the tempo chosen; without one, a guess
        # from the notes as before
        beat = (file_beat if 0.15 <= file_beat <= 2.0 else max(0.3, min(1.0, steps[len(steps) // 2]))) / tempo
        count = min(beat, COUNT_MAX)
        base = game_base([n for n, _ in notes])
        at, obs = COUNT_BEATS * count + 0.6, []
        for (n, step), h in zip(notes, heights):
            k = n - base
            while k < 0:
                k += 12
            while k > 12:
                k -= 12
            if k in (0, 12) and isinstance(h, int) and h % 12 == 0:
                # a C has two keys: the high C only for a C heard at or above it, so the high C never sounds lower
                # than key 1 (every note is heard at the song's own height, game_heights)
                k = 12 if h >= base + 12 else 0
            obs.append({"key": k, "at": at, "note": h, "len": step / tempo})    # how long until the next: the bar's length
            at += step / tempo
        note_window(obs)
        duel = None
        if self.duel_on() and len(obs) >= 2 * DUEL_MIN:
            starts = duel_phrases([s for _, s in notes])
            if len(starts) >= 2:
                ends = starts[1:] + [len(obs)]
                for p, (a, b) in enumerate(zip(starts, ends)):
                    for o in obs[a:b]:
                        o["ph"], o["who"] = p, "her" if p % 2 == 0 else "me"
                duel = {"n": [b - a for a, b in zip(starts, ends)], "ends": ends, "her": {}, "me": {}, "wrong": {},
                        "settled": set(), "wins": [0, 0], "banner": None, "skill": self.duel_skill(),
                        "rng": random.Random(), "her_acc": 0.0, "her_n": 0}
        self.game = {"duel": duel, "obs": obs, "beat": beat, "count": count, "i": 0, "clock": 0.0, "last": t, "n": 0, "acc": 0.0,
                     "combo": 0, "best": 0, "lives": LIVES, "life_at": -9.0, "done": None, "out": False,
                     "words": [], "wrong_key": None, "off": 0.0, "hits": 0,
                     "t0": t, "run": self.game_run_new(), "zero": time.monotonic() - (self.t() - t), "name": song.get("name", ""), "why": song.get("why", ""), "song": song}
        # 18.12.2026, as in a lesson: the song waits for the player's first key. The first note comes down and stays on
        # the line until it is played, and the band starts with it (it started on the clock, before any key). Not in
        # the duel, where she plays first
        self.game["wait"] = bool(obs) and obs[0].get("who") != "her"
        self.game_band_prepare(self.game)
        if getattr(self, "theme", None) == "anime":
            # she comes to see the song begin, in the count-in, before the notes come down (12.12.2026: she was seen
            # only at the end, after a song played through)
            self.girl_at = time.monotonic()
            self.anime.react_happy(quiet=True)

    def game_pedal(self):
        """The sustain pedal on or off, from the game's corner (the device's switch: pianoDevice/device/pedal/set)."""
        from .topics import TOPICS
        s = self.screen
        s.pub(TOPICS + "/device/pedal/set", "off" if getattr(s, "pedal", False) else "on")

    def game_set_tempo(self, d):
        """− + and ▼ ▲ before a song: the tempo one step down or up, saved for every song until it is changed again.
        Not while a song plays (the buttons are not there then). After a song's end the list comes back, with that
        song marked, at the new tempo."""
        g = self.game
        if g is not None and g["done"] is None:
            return
        i = min(range(len(TEMPOS)), key=lambda k: abs(TEMPOS[k] - self.game_tempo))
        self.game_tempo = TEMPOS[max(0, min(len(TEMPOS) - 1, i + d))]
        self.save(game_tempo=self.game_tempo)
        if g is not None:
            names = self.game_list()
            if g["name"] in names:
                self.game_pick["sel"] = names.index(g["name"])
            self.game = None

    # ---- the keys
    def game_key(self, pc, t, late=SEEN_LATE):
        """A key at t, the time it was pressed as far as this program knows it: late is how much later than the
        hand that is (a device key carries its own time, a note from the broker the time it came)."""
        g = self.game
        if g is None:
            # on the list: any key plays the song marked. Not a key pressed before the stop or within a second of it:
            # keys that were still on their way (the broker, a queue) started the song again by themselves (18.12.2026)
            if t - getattr(self, "game_stopped_at", -9.0) > 1.0:
                self.game_play()
            return
        if g["done"] is not None:
            if t - g["done"] > 1.0:
                self.game_start(t, song=g["song"])    # again, at the same tempo
            return
        # the song's clock when the key went down: t is the press's own time, a little before this frame
        now = g["clock"] + (t - g["last"]) - late - self.game_latency()
        # notes already past their window that game_tick has not called yet (DECIDE): missed now, before this key
        while g["i"] < len(g["obs"]) and g["done"] is None and g["obs"][g["i"]].get("who") != "her" and \
                now - g["obs"][g["i"]]["at"] > g["obs"][g["i"]].get("w", ALMOST):
            o = g["obs"][g["i"]]
            g["i"] += 1
            self.game_miss(o, t)
        if g["done"] is not None:
            return
        o = g["obs"][g["i"]] if g["i"] < len(g["obs"]) else None
        if o is None:
            return
        if g.get("wait") and g["i"] == 0 and o.get("who") != "her" and not same_key(pc, o["key"]):
            # 18.12.2026: while the first note waits for its key, another key is only marked red, as a lesson that has
            # not begun: no life is lost before the song has started
            g["wrong_key"] = (pc, t)
            return
        if g.get("wait") and g["i"] == 0 and same_key(pc, o["key"]):
            if g["clock"] >= o["at"]:
                now = o["at"]                         # it waited on the line for this key: played on it
            # 18.12.2026: only a press that plays the note ends the wait. The key pressed in the count-in, before the
            # note's window, ended it too and was then let be as too soon: the song ran on by the clock and did not wait
            if now - o["at"] >= -o.get("w", ALMOST):
                # the first key: the song goes on from here, and the band starts with it (game_band_sync)
                g["wait"] = False
                g["t0"] = g["last"] - g["clock"]
                g["zero"] = time.monotonic() - (self.t() - g["t0"])
        if o.get("who") == "her":
            # the duel: her phrase now, a key of the player's is only heard. But the key of the player's first note,
            # played early inside its window while her last note is still to come: her notes left are played now
            # and the key is judged, as any early key is (it was dropped, and the note then counted as missed)
            j = next((k for k in range(g["i"], len(g["obs"])) if g["obs"][k].get("who") != "her"), None)
            if j is None or not same_key(pc, g["obs"][j]["key"]) or now - g["obs"][j]["at"] < -g["obs"][j].get("w", ALMOST):
                return
            while g["i"] < j:
                her = g["obs"][g["i"]]
                g["i"] += 1
                self.duel_her_note(g, her, t)
            o = g["obs"][g["i"]]
        d = now - o["at"]                             # minus: early, plus: late
        # In a quick run two or three notes are due within the window at once. The key is matched to the note
        # of its own key that is nearest in time among them, and the ones before it that are already past their
        # time count as missed. Before, only the next note was looked at: a key played on time for the note
        # after it was a wrong key, and the note it was meant for came as a miss a moment later.
        # A key of a note already counted as missed, pressed inside that note's window by its own time: the press was
        # on time and only came late (through the broker, or a busy frame), after the note was called. The miss is
        # taken back and the note judged as played (18.12.2026: "a press is not taken"; the key was dropped without a
        # word, and the note stayed a miss). Unless a note still to come on the same key is nearer in time
        back = min(((abs(now - m["at"]), m) for m in g.get("missed", [])[-3:]
                    if same_key(pc, m["key"]) and abs(now - m["at"]) <= m["w"]), key=lambda x: x[0], default=None)
        near = []
        for j in range(g["i"], min(len(g["obs"]), g["i"] + 4)):
            dj = now - g["obs"][j]["at"]
            wj = g["obs"][j].get("w", ALMOST)
            if dj < -wj or g["obs"][j].get("who") == "her":
                break
            if abs(dj) <= wj and same_key(pc, g["obs"][j]["key"]):
                near.append((abs(dj), j, dj))
        if back is not None and not g.get("out") and (not near or back[0] <= min(x[0] for x in near)):
            self.game_unmiss(back[1], now - back[1]["at"], t)
            return
        if near:
            # the first of them, when the same key comes twice close together (a repeated note): the nearest in time
            # took a slightly late press for the second, counted the first missed, and the second press then found
            # no note (17.12.2026: "taken once, counted twice")
            _, j, dj = min(near, key=lambda x: x[1])
            while g["i"] < j and g["done"] is None:
                past = g["obs"][g["i"]]
                g["i"] += 1
                self.game_lose(past["key"], "g.miss", t)
            if g["done"] is None:
                self.game_hit(g["obs"][j], dj, t)
            return
        if same_key(pc, o["key"]) and d < 0:
            return                                    # far too soon for this one: let be
        # the key of a note just counted as missed, played a little after its window: the player is behind the notes
        # (a Bluetooth speaker, say). Not a wrong key on top of the miss, and it teaches the lag (game_learn)
        for m in reversed(g.get("missed", [])[-3:]):
            if same_key(pc, m["key"]) and 0 < now - m["at"] <= 0.8:
                g["missed"].remove(m)
                g.setdefault("offs_touch" if getattr(self, "game_by_touch", False) else "offs", []).append(now - m["at"])
                return
        if t - g.get("hit_at", -9.0) < 0.12 and g.get("hit_key") is not None and same_key(pc, g["hit_key"]):
            return                                    # the same key again at once: a bounce of the key just played
        g["wrong_key"] = (pc, t)
        self.game_lose(pc, "g.wrongKey", t)

    def game_note(self, payload):
        """A key from pianoDevice/notes (\"<note> <monotonic time>\", stamped as it came: screen.py), judged at that
        time. The copy of a key touched on the screen is dropped: the touch was judged when it landed."""
        parts = payload.split()
        try:
            note = int(parts[0])
            at = float(parts[1]) - self.t0 if len(parts) > 1 else self.t()
        except (ValueError, IndexError, AttributeError):
            return
        now = self.t()
        at = min(at, now)
        if (not getattr(self, "keyboards", None) or getattr(self, "usb_direct", False)) and not getattr(self, "soak", None):
            # 21.12.2026: a USB keyboard's notes come straight from the device too (game_usb_note), so here they are
            # only copies as well
            # 21.12.2026: the load test plays its keys as touches over the broker (soak.py press), with no touch on
            # this screen and no key of the device: while it runs (its strip, app.py) these notes are its keys
            # 20.12.2026: with no USB keyboard, every note here is the copy of a key of the device or of a touch, come
            # the long way (the bridge and the broker, a varying while later). The device's keys come straight from
            # their service on this machine (game_device_key) and the touches from the screen (game_touched): only
            # those are judged, so a copy that came first can never judge a key late
            return
        self.game_touch = [x for x in self.game_touch if now - x[1] < TOUCH_COPY]
        mine = next((x for x in self.game_touch if x[0] == note % 12), None)
        if mine is not None:
            self.game_touch.remove(mine)
            return
        self.game_heard = [x for x in getattr(self, "game_heard", []) if now - x[1] < TOUCH_COPY] + [(note % 12, now)]
        self.game_key(self.screen.flash_key(note), at)

    def game_device_key(self, payload):
        """A key of the device (pianoDevice/device/key, "<key> <time.monotonic()>"), judged at the time the device
        stamped as it went down. Its copy on pianoDevice/notes went through the bridge's shell and the broker, and on
        a busy Pi came a varying while later: a key pressed on its note was judged late or missed. The copy is
        dropped (game_note), and a key whose copy came first (an older device without the time) is not judged twice."""
        parts = (payload or "").split()
        try:
            key = int(parts[0])
            at = float(parts[1]) - self.t0
        except (ValueError, IndexError):
            return
        now = self.t()
        # a message that came late through the broker still carries the time the key went down: judged at that time.
        # Until 12.12.2026 one more than 1 s late was dropped, and its copy then judged the key late, or missed it
        if not 0 <= key <= 12 or not now - KEY_LATE <= at <= now + 0.05:
            return                                    # no time, or one from another clock: the copy on notes judges it
        # the same press again (its time is its name): a copy that came another way, or late, is never a second key
        stamps = [x for x in getattr(self, "game_stamps", []) if now - x[1] < KEY_LATE + 5]
        if any(x[0] == (parts[0], parts[1]) for x in stamps):
            self.game_stamps = stamps
            return
        self.game_stamps = stamps + [((parts[0], parts[1]), now)]
        if self.game is not None and self.game["done"] is None:
            self.game.setdefault("key_late", []).append(max(0.0, now - at))   # the broker's way, for the log (game_said)
        at = min(at, now)
        heard = getattr(self, "game_heard", [])
        self.game_heard = [x for x in heard if now - x[1] < TOUCH_COPY]
        mine = next((x for x in self.game_heard if x[0] == key % 12 and now - x[1] < 0.5), None)
        if mine is not None:
            # its copy on pianoDevice/notes came first and was judged: dropped, and that copy is used up. It was
            # kept, so the same key pressed again within half a second was dropped too: a quick repeated note was
            # taken once and the run counted the next one missed (17.12.2026)
            self.game_heard.remove(mine)
            return
        self.game_touch = [x for x in self.game_touch if now - x[1] < TOUCH_COPY] + [(key % 12, now)]
        self.game_key(key, at)

    def game_usb_note(self, payload):
        """A USB keyboard's note (pianoDevice/device/usbnote, "<note> <time.monotonic()>"), judged at the time the
        device stamped as it came in (21.12.2026), as the device's own keys are (game_device_key). Its copy on
        pianoDevice/notes is dropped from now on (game_note)."""
        parts = (payload or "").split()
        try:
            note = int(parts[0])
            at = float(parts[1]) - self.t0
        except (ValueError, IndexError):
            return
        now = self.t()
        if not 0 <= note <= 127 or not now - KEY_LATE <= at <= now + 0.05:
            return                                    # no time, or one from another clock: the copy on notes judges it
        stamps = [x for x in getattr(self, "game_stamps", []) if now - x[1] < KEY_LATE + 5]
        if any(x[0] == ("usb", parts[0], parts[1]) for x in stamps):
            self.game_stamps = stamps
            return                                    # the same note come a second way: never a second key
        self.game_stamps = stamps + [(("usb", parts[0], parts[1]), now)]
        self.usb_direct = True
        if self.game is not None and self.game["done"] is None:
            self.game.setdefault("key_late", []).append(max(0.0, now - at))
        self.game_key(self.screen.flash_key(note), min(at, now))

    def game_touched(self, pc):
        """A key touched on the screen (free_key, views_main.py), judged at the time its finger was read, not when the
        wait that tells it from the panel's noise was over (App.touch_down_at)."""
        now = self.t()
        at = getattr(self, "_touch_read", None)
        at = now if at is None else max(now - 0.25, min(now, at - self.t0))
        self.game_touch = [x for x in self.game_touch if now - x[1] < TOUCH_COPY] + [(pc % 12, now)]
        self.game_by_touch = True
        try:
            self.game_key(pc, at)
        finally:
            self.game_by_touch = False

    def game_miss(self, o, t):
        """A note past its window unplayed: a miss, remembered with what it took (a life, the streak), so a press that
        comes late but was made in time can take it back (game_unmiss)."""
        g = self.game
        g.setdefault("missed", []).append({"key": o["key"], "at": o["at"], "w": o.get("w", ALMOST), "o": o,
                                            "combo": g["combo"], "life": g.get("duel") is None})
        g["missed"] = g["missed"][-6:]
        self.game_lose(o["key"], "g.miss", t)

    def game_unmiss(self, m, d, t):
        """A miss taken back (game_key): the life and the streak it took are given back, its word goes, and the note is
        judged as played, d seconds from its time."""
        g = self.game
        g["missed"].remove(m)
        if m["life"]:
            g["lives"] = min(LIVES, g["lives"] + 1)
        g["n"] = max(0, g["n"] - 1)
        g["combo"] = m["combo"]
        g["words"] = [w for w in g["words"] if not (w[0] == m["key"] and w[2] == WRONG)]
        g["unmissed"] = g.get("unmissed", 0) + 1
        self.game_hit(m["o"], d, t, advance=False)

    def game_hit(self, o, d, t, advance=True):
        g = self.game
        a = abs(d)
        w = o.get("w", ALMOST)
        if a <= max(PERFECT, w * PERFECT / ALMOST):
            key, col, worth, side = "g.perfect", GOLD, 1.0, ""
            if (g["combo"] + 1) % 10 == 0:              # it laughs at every tenth in a row, not at every key
                self.char.set_mood("happy", t, 0.9)
        elif a <= max(GOOD, w * GOOD / ALMOST):
            key, col, worth, side = "g.good", GREEN, 0.8, "g.early" if d < 0 else "g.late"
        else:
            key, col, worth, side = "g.almost", SKY, 0.5, "g.early" if d < 0 else "g.late"
        self.game_word(o["key"], self.tr(key), col, self.tr(side) if side else "", t)
        g["hit_at"], g["hit_key"] = t, o["key"]
        if g.get("duel") and "ph" in o:
            me = g["duel"]["me"]
            me[o["ph"]] = me.get(o["ph"], 0.0) + worth
        g["acc"] += worth
        g["off"] += d
        g.setdefault("offs_touch" if getattr(self, "game_by_touch", False) else "offs", []).append(d)
        g["hits"] += 1
        g["n"] += 1
        if advance:                                   # a miss taken back is already behind g["i"]
            g["i"] += 1
        g["combo"] += 1
        g["best"] = max(g["best"], g["combo"])
        if g["combo"] in (5, 10, 20, 30, 40):
            self.game_girl("happy")
        if g["combo"] % BACK_AFTER == 0 and g["lives"] < LIVES:
            g["lives"] += 1
            g["life_at"] = t
        if g["combo"] in (5, 10, 20):
            self.char.set_mood("proud", t, 2.0)
        if advance and g["i"] >= len(g["obs"]):
            g["done"] = t
            self.game_girl("proud")

    def game_girl(self, what):
        """The anime theme's girl reacts in the game as in a lesson, in the left corner: a laugh at a streak, the
        small nod at a mistake, joy with her hands together when the song is played through. Silent while the
        song plays (her motifs would cover the keys); her joy at the end has its motif. Not over a reaction that
        is still on, so a run of misses does not keep starting her nod again."""
        if getattr(self, "theme", None) != "anime":
            return
        a = self.anime
        busy = a.cutin is not None and time.monotonic() < a.cutin["until"]
        if what == "proud":
            a.react_surprise()
            return
        # now and then, not at every streak and every miss: her picture came up again and again over the game
        # (18.11.2026). At most once in GIRL_GAP seconds; the end of a song is always hers
        now = time.monotonic()
        if busy or now - getattr(self, "girl_at", -1e9) < GIRL_GAP:
            return
        self.girl_at = now
        a.react_happy(quiet=True) if what == "happy" else a.react_oops()

    def game_lose(self, key, word, t):
        g = self.game
        g["combo"] = 0
        duel = g.get("duel")
        if duel is None:
            g["lives"] -= 1
            g["life_at"] = t
        elif word == "g.wrongKey" and g["i"] < len(g["obs"]):
            ph = g["obs"][g["i"]].get("ph")       # a miss counts as nothing in its phrase, a wrong key takes off
            if ph is not None:
                duel["wrong"][ph] = duel["wrong"].get(ph, 0) + 1
        g["n"] += 1
        self.game_word(key, self.tr(word), WRONG, "", t)
        self.char.set_mood("offended", t, 1.2)
        self.game_girl("oops")
        if g["lives"] <= 0:
            g["done"], g["out"] = t, True

    def game_word(self, key, text, col, side, t):
        """The word over a key: one at a time on each key, so they never pile up."""
        self.game["words"] = [w for w in self.game["words"] if t - w[4] < 0.8 and w[0] != key][-6:] + [(key, text, col, side, t)]

    def game_played(self, g):
        """Seconds of play: from the first note (after the count-in) to now, or to the end or the out."""
        start = g["obs"][0]["at"] if g["obs"] else 0.0
        if g["done"] is not None:
            if "played" not in g:
                g["played"] = max(0.0, g["clock"] - start)
            return g["played"]
        return max(0.0, g["clock"] - start)

    def game_clock_text(self, g):
        s = int(self.game_played(g))
        return self.tr("g.time", t=f"{s // 60}:{s % 60:02d}")

    def game_accuracy(self):
        g = self.game
        return round(g["acc"] / g["n"] * 100) if g["n"] else 100

    def game_want(self):
        """The note of the song coming next while a song plays, at the song's own height, or None: the keys'
        program sounds its key there, as in a lesson (screen.follow_game)."""
        g = self.game
        if g is None or g["done"] is not None or g["i"] >= len(g["obs"]):
            return None
        return g["obs"][g["i"]].get("note")

    def game_keymap(self):
        """What each of the 13 keys sounds while a song of white keys plays that was placed white key for white key
        (11.12.2026, piano_game.fit_relative: Hatikva from A on key 1, heard in its own key), or None for any other
        song, whose keys sound at their own note's height (game_heights). Sent to the keys' program as a lesson's
        map is (screen.send_keymap)."""
        g = self.game
        if g is None or g["done"] is not None:
            return None
        whites = (0, 2, 4, 5, 7, 9, 11, 12)
        pcs = (0, 2, 4, 5, 7, 9, 11)
        wi = lambda n: (n // 12) * 7 + pcs.index(n % 12)
        bases = {}
        for o in g["obs"]:
            k, h = o.get("key"), o.get("note")
            if not isinstance(k, int) or not isinstance(h, int) or k not in whites or h % 12 not in pcs:
                continue
            if (60 + k) % 12 == h % 12:
                continue
            b = wi(h) - whites.index(k)
            bases[b % 7] = bases.get(b % 7, []) + [b]
        if not bases:
            return None
        bs = max(bases.values(), key=len)
        b = sorted(bs)[len(bs) // 2]
        wn = lambda i: (i // 7) * 12 + pcs[i % 7]
        key_of = {whites[j]: wn(b + j) for j in range(8)}
        return tuple(key_of[k] if k in key_of else key_of[k - 1] + 1 for k in range(13))

    def game_expect_folded(self, km):
        """With a keys' map (game_keymap): the next note as "key:octaves" when it is heard an octave or more from its
        key's sound (Bella Ciao's low E on key 5), else None."""
        g = self.game
        if not km or g is None or g["done"] is not None or g["i"] >= len(g["obs"]):
            return None
        o = g["obs"][g["i"]]
        k, h = o.get("key"), o.get("note")
        if not isinstance(k, int) or not isinstance(h, int) or not 0 <= k <= 12:
            return None
        octs = (h - km[k]) // 12 if (h - km[k]) % 12 == 0 else 0
        return f"{60 + k}:{octs}" if octs else None

    AHEAD = 6       # notes after the next one whose heights the keys' program is told too (game_heights)

    def game_heights(self):
        """The heights of the notes about to come, nearest first, one for each key: the key pressed sounds at
        the height of its own note of the song, whatever the tempo. With only the next note told (game_want), a
        key pressed a little before the game moved on to its note, or after the message came late at a quick
        tempo, sounded in the keys' own octave: the octave of the notes changed with the tempo (18.11.2026)."""
        g = self.game
        if g is None or g["done"] is not None or g["i"] >= len(g["obs"]):
            return ()
        out, seen = [], set()
        i = g["i"]
        # the next notes in their order, then the one just before (a key pressed a little late)
        for o in g["obs"][i:i + 1 + self.AHEAD] + g["obs"][max(0, i - 1):i]:
            h = o.get("note")
            if h is not None and h % 12 not in seen:
                seen.add(h % 12)
                out.append(h)
        return tuple(out)

    def game_run_new(self):
        self.game_runs += 1
        return f"{self.game_runs}-{time.monotonic():.3f}"

    def game_band_sync(self):
        """The song's own band behind the game, when its file has one (the engine's GameBand, piano_game.py): it
        starts with a song and stops when the song is stopped, changed or lost, or the game is left. A song
        played to its end lets the band ring out. Looked at every frame (app.py); the engine is asked off the
        loop, and only when the run changes. "zero" is time.monotonic() at the song's clock 0: the engine runs
        on this machine, so it reads the same clock."""
        if self.view != "game" and getattr(self, "game_her_held", None):
            self.duel_release()                       # left in the middle of her phrase: her notes let go
        g = self.game if self.view == "game" else None
        if g is not None and g["done"] is not None:
            if not g["out"] and self.game_band_run == g["run"]:
                return                                # played through: the last notes ring
            g = None
        want = g["run"] if g is not None and not g.get("wait") else None
        old = self.game_band_run
        if want == old:
            return
        self.game_band_run = want
        # the band plays with the hand, not with the clock: the hand presses as it sees a note land, which is drawn
        # and shown a little late (SEEN_LATE), and some players are steadily behind the sound (the lag learned,
        # game_latency). Played on the clock itself, every note of the band came before the player's key
        late = SEEN_LATE + max(0.0, self.game_latency())
        # 15.12.2026: on Bluetooth the band is heard BT_SOUND_LATE after it is played, so it is played that much
        # sooner: heard as the note lands, not after it (the picture and the sound did not agree, "too fast, too slow")
        if self.game_lag_key() != LAG_KEY:
            late -= BT_SOUND_LATE
        body = {"song": g["name"], "ats": [round(o["at"], 4) for o in g["obs"]], "zero": g["zero"] + late,
                "id": want} if g else None
        req = self.screen.engine._req

        def go():
            try:
                if old:
                    req("/game/band/stop", {"id": old}, timeout=3)
                if body:
                    req("/game/band", body, timeout=6)
            except Exception:
                pass                                  # no band: the game plays on without it
        threading.Thread(target=go, daemon=True).start()

    def game_band_prepare(self, g):
        """The band's plan built ahead by the engine while the song counts in and waits for the first key (18.12.2026):
        built when that key came, it took the Pi's time as the song began, and the first notes came in jumps."""
        req, body = self.screen.engine._req, {"song": g["name"], "count": len(g["obs"])}

        def go():
            try:
                req("/game/band/prepare", body, timeout=3)
            except Exception:
                pass                                  # an older engine: the band is built when it starts, as before
        threading.Thread(target=go, daemon=True).start()

    def game_lag_key(self):
        """The setting the player's lag is kept under: one for a Bluetooth output and one for the rest (15.12.2026).
        One lag for both was learned late on Bluetooth headphones (their sound comes about 0.2 s late) and then
        judged every key early on the speaker, and back again: the game felt now too fast, now too slow."""
        from . import audio
        try:
            keys = self.output_keys()
        except Exception:
            keys = []
        bt = any(isinstance(k, str) and k.startswith(audio.BT) for k in keys)
        # the screen's touches have a lag of their own (the panel is read later than a key), learned from touches
        # alone (18.12.2026: with no lag for them the touches came +190 ms late on average and missed)
        touch = "_touch" if getattr(self, "game_by_touch", False) or getattr(self, "game_learn_touch", False) else ""
        return (LAG_KEY + "_bt" if bt else LAG_KEY) + touch

    def game_latency(self):
        """A fixed allowance, nothing learned (18.12.2026): a touch of the screen is read about 0.15 s after the
        finger lands (the device's log: +190 ms late on average), a key of the device on time."""
        return TOUCH_LAG if getattr(self, "game_by_touch", False) else 0.0

    def game_learn(self, g):
        """Nothing is learned any more: the allowance is fixed (game_latency)."""
        return

    def game_said(self):
        """One line in the log when a song ends: how far from the notes the keys came, on average. A number
        far from 0 on every song means SEEN_LATE is off for this device."""
        g = self.game
        if g and g.get("duel") and not g.get("skill_saved"):
            g["skill_saved"] = True
            self.save(**{SKILL_KEY: round(g["duel"]["skill"], 3)})
        if g and g["hits"] and not g.get("said"):
            g["said"] = True
            gc.unfreeze()                             # what game_start set aside is looked at again from here on
            from .app import log
            before = self.game_latency()
            self.game_learn(g)
            kl = sorted(g.get("key_late") or [])
            came = f", the keys came {kl[len(kl) // 2] * 1000:.0f} ms late (most {kl[-1] * 1000:.0f})" if kl else ""
            back = f", {g['unmissed']} misses taken back" if g.get("unmissed") else ""
            # 20.12.2026: how far apart the keys landed, not only their average: keys now early and now late in the
            # same song show as a wide spread, and the longest frame says whether the picture jumped
            offs = sorted((g.get("offs") or []) + (g.get("offs_touch") or []))
            spread = (f", the keys from {offs[0] * 1000:+.0f} to {offs[-1] * 1000:+.0f} ms, the middle half "
                      f"{offs[len(offs) // 4] * 1000:+.0f} to {offs[(3 * len(offs)) // 4] * 1000:+.0f} ms") if len(offs) >= 4 else ""
            frame = f", the longest frame {g.get('gap_max', 0.0) * 1000:.0f} ms"
            log(f"Game: {g.get('name') or '?'} at {round(100 * float(getattr(self, 'game_tempo', 1.0) or 1.0))}%, {g['hits']} of {len(g['obs'])} notes played, {g['off'] / g['hits'] * 1000:+.0f} ms from the note on average "
                f"(minus: early), the player's lag {before * 1000:+.0f} ms, now {self.game_latency() * 1000:+.0f} ms{came}{back}{spread}{frame}")

    # ---- the clock: the song runs at its tempo
    def game_tick(self, t):
        g = self.game
        if g is None:
            if self.game_her_held:
                self.duel_release()                   # stopped or changed in the middle of her phrase
            if self.game_go and self.game_ready is not None:
                self.game_go = False
                if self.game_ready.get("ok"):
                    self.game_start(t, song=self.game_ready)
            return
        if g.get("duel"):
            self.duel_follow(g, t)
        if g["done"] is not None:
            self.game_said()
            return
        # The song's clock is the real time since it started. Before, a slow frame held the clock back (at most a
        # quarter second a frame), so on a busy Pi the notes drifted behind the band, which plays on the real
        # time, and behind the hand: a key played with the band was told late, or wrong.
        # 20.12.2026: the longest gap between two frames in the song, for the log (game_said): a note drawn late
        # jumps on the screen, and a key played by the eye then lands now early, now late
        g["gap_max"] = max(g.get("gap_max", 0.0), t - g["last"])
        g["clock"] = max(g["clock"], t - g.get("t0", t - g["clock"]))
        if g.get("wait") and g["clock"] >= g["obs"][0]["at"]:
            g["clock"] = g["obs"][0]["at"]           # the first note waits on the line for the player's key
            g["t0"] = t - g["clock"]
        g["last"] = t
        while g["i"] < len(g["obs"]):
            o = g["obs"][g["i"]]
            if o.get("who") == "her":
                if g["clock"] < o["at"]:
                    break
                g["i"] += 1                           # the duel: she plays her note as it lands (duel_her_note)
                self.duel_her_note(g, o, t)
                continue
            if g["clock"] - o["at"] <= o.get("w", ALMOST) + SEEN_LATE + DECIDE + max(0.0, self.game_latency()):
                break
            g["i"] += 1                               # it went past the line unplayed: a miss
            self.game_miss(o, t)
            if g["done"] is not None:
                return
        if g.get("duel"):
            self.duel_follow(g, t)
        if g["i"] >= len(g["obs"]):
            g["done"] = t
            if g.get("duel"):
                self.duel_follow(g, t)
            return
        o = g["obs"][g["i"]]
        if 0 < o["at"] - g["clock"] < 0.5 and g.get("looked") != g["i"]:
            g["looked"] = g["i"]
            self.char.key(o["key"] % 12, t)           # the figure glances at the key coming

    # ---- the duel
    def duel_on(self):
        return bool((getattr(self, "st", None) or {}).get("game_duel", False))

    def duel_toggle(self):
        """The duel's chip, before a song: on or off, kept for every song until it is changed."""
        g = self.game
        if g is not None and g["done"] is None:
            return
        self.save(game_duel=not self.duel_on())
        if g is not None:
            names = self.game_list()
            if g["name"] in names:
                self.game_pick["sel"] = names.index(g["name"])
            self.game = None

    def duel_skill(self):
        try:
            v = float((getattr(self, "st", None) or {}).get(SKILL_KEY, 0.8))
        except (TypeError, ValueError):
            v = 0.8
        return max(SKILL_LOW, min(SKILL_HIGH, v if v == v else 0.8))

    def duel_tr(self, key, **kw):
        """Her words: the anime theme's girl is "she", the other themes' figure is Armonico (the key's "A" form)."""
        if getattr(self, "theme", None) != "anime":
            alt = self.tr(key + "A", **kw)
            if alt != key + "A":
                return alt
        return self.tr(key, **kw)

    def duel_her_note(self, g, o, t):
        """She plays one note of her phrase: mostly on it, now and then a little off, at times not at all, as sure
        as her skill. Heard on the device's fx channel (armonico_pi.py fx_note): never sent on as a key played."""
        from .topics import TOPICS
        d = g["duel"]
        s, r = d["skill"], d["rng"].random()
        if r < s * 0.7:
            key, worth = "g.perfect", 1.0
        elif r < s * 0.95:
            key, worth = "g.good", 0.8
        elif r < s:
            key, worth = "g.almost", 0.5
        else:
            key, worth = "g.miss", 0.0
        d["her"][o["ph"]] = d["her"].get(o["ph"], 0.0) + worth
        d["her_acc"] += worth
        d["her_n"] += 1
        self.game_word(o["key"], self.tr(key), HER, "", t)
        if worth > 0:
            note = o.get("note")
            if note is not None:
                self.screen.pub(TOPICS + "/device/note", f"duelon {note}")
                nxt = g["obs"][g["i"]]["at"] if g["i"] < len(g["obs"]) else o["at"] + 0.5
                self.game_her_held.append((note, t + max(0.12, min(0.6, nxt - o["at"] - 0.04))))
            self.game_her_flash[o["key"] % 12] = time.time()   # her key goes down on the screen, in her color
        if g["i"] < len(g["obs"]) and g["obs"][g["i"]].get("who") == "me" and o.get("who") == "her":
            self.char.set_mood("proud", t, 0.8)                 # her phrase played: the player's turn

    def duel_release(self):
        """Her notes still sounding let go at once (a song stopped, changed or started again)."""
        from .topics import TOPICS
        for note, _ in self.game_her_held:
            self.screen.pub(TOPICS + "/device/note", f"dueloff {note}")
        self.game_her_held = []

    def duel_follow(self, g, t):
        """Her notes let go when their time is up, and each round settled when the player's phrase is behind."""
        from .topics import TOPICS
        held = []
        for note, until in self.game_her_held:
            if t >= until or g["done"] is not None and g["out"]:
                self.screen.pub(TOPICS + "/device/note", f"dueloff {note}")
            else:
                held.append((note, until))
        self.game_her_held = held
        d = g.get("duel")
        if not d:
            return
        for p, end in enumerate(d["ends"]):
            if p % 2 == 1 and p not in d["settled"] and (g["i"] >= end or g["done"] is not None):
                d["settled"].add(p)
                self.duel_round(g, p, t)

    def duel_score(self, d, p):
        """A phrase's score, 0 to 1: the worth of its notes over their number, less WRONG_COST for each wrong key."""
        if p % 2 == 0:
            return d["her"].get(p, 0.0) / max(1, d["n"][p])
        return max(0.0, d["me"].get(p, 0.0) - WRONG_COST * d["wrong"].get(p, 0)) / max(1, d["n"][p])

    def duel_round(self, g, p, t):
        """The player's phrase p against her phrase before it: the round to the one more exact, and her skill moves
        toward the player's."""
        d = g["duel"]
        me, her = self.duel_score(d, p), self.duel_score(d, p - 1)
        if abs(me - her) <= TIE:
            text, col = self.tr("g.roundTie"), (226, 222, 240)
        elif me > her:
            d["wins"][0] += 1
            d["skill"] = min(SKILL_HIGH, d["skill"] + SKILL_STEP)
            text, col = self.tr("g.roundMe"), GOLD
            self.char.set_mood("offended", t, 1.0)
            self.game_girl("oops")
        else:
            d["wins"][1] += 1
            d["skill"] = max(SKILL_LOW, d["skill"] - SKILL_STEP)
            text, col = self.duel_tr("g.roundHer"), HER
            self.char.set_mood("happy", t, 1.2)
            self.game_girl("happy")
        d["banner"] = (text, col, t)

    def duel_card(self, g):
        """The end of a duel: who took more rounds, and the two accuracies."""
        P, cv = self.P, self.cv
        d = g["duel"]
        a, b = d["wins"]
        if a > b:
            head, col = self.tr("g.duelWon", a=a, b=b), GOLD
        elif b > a:
            head, col = self.duel_tr("g.duelLost", a=a, b=b), HER
        else:
            head, col = self.tr("g.duelTie", a=a, b=b), P["ink"]
        her = round(d["her_acc"] / d["her_n"] * 100) if d["her_n"] else 0
        bx, bw = W / 2 - 200, 400
        cv.rect(bx, 150, bw, 96, alpha(P["panel"], 0.95), r=16)
        cv.text(head, W / 2, 182, 20, col, True, "center")
        cv.text(self.duel_tr("g.duelSum", a=self.game_accuracy(), b=her) + " · " + self.game_clock_text(g), W / 2, 208,
                14, P["dim"], False, "center")
        cv.text(self.tr("g.retry"), W / 2, 230, 12, P["dim"], False, "center")

    # ---- drawing
    def game_keys(self, lit, t):
        """The keyboard under the figure, as wide as the screen: its number on each key, the key coming lit
        gold, a key played green, a wrong one red for a moment. Touches go through touch_keys."""
        P, cv = self.P, self.cv
        flash = self.screen.flash
        g = self.game
        wk = g["wrong_key"] if g else None
        rects = []
        import time as _t
        now = _t.time()

        def col(pc, rest):
            if wk and wk[0] == pc and t - wk[1] < 0.3:
                return WRONG
            if now - self.game_her_flash.get(pc, 0) < 0.18:
                return HER
            return NOTE_COL.get(pc, P["ok"]) if now - flash.get(pc, 0) < 0.18 else key_tint(pc, 0.55) if pc == lit else rest
        # The keyboard as one picture (game_kb_cache): 13 keys with their edges and numbers were some 40 calls and blits
        # of every frame, the largest part of the game's frame after the screen copy, and the keys change only when one
        # lights, is played or is wrong. Drawn again, and kept, when any key's look or the background under them changes
        states = tuple(col(pc, P["key"]) for pc in WHITES) + tuple(col(pc, P["black"]) for pc, _ in BLACKS)
        key = self.game_kb_key(states, lit)
        kept = self.__dict__.get("_kb_cache")
        band = self.__dict__.get("_frame_rect")
        if band is not None and (key is None or key != self.__dict__.get("_kb_shown")):
            # a frame drawn in the band only (App.game_band), and the keys look different: the band takes the
            # keyboard in, its background put back under it first, as a whole frame would
            box = self.game_kb_box()
            B = (getattr(self, "_backdrops", None) or {}).get((*cv.surf.get_size(), "game"))
            if box is None or B is None:
                self._frame_rect = None                  # shown whole; what is outside the band is still there
                cv.surf.set_clip(None)
            else:
                r = self.pg.Rect(box)
                self._frame_rect = band.union(r)
                cv.surf.set_clip(self._frame_rect)
                cv.surf.blit(B["surf"], r.topleft, r)
        self._kb_shown = key
        if key is not None and kept is not None and kept[0] == key:
            cv.surf.blit(kept[1], kept[2])
            if cv.sig_on:
                cv.sig = hash((cv.sig, "keys", states, lit))
            return list(kept[3])
        with cv.physical():
            for i, pc in enumerate(WHITES):
                x = X0 + i * (KW + GAP)
                c = col(pc, P["key"])
                down = 3 if c in (WRONG, NOTE_COL.get(pc), HER) else 0
                cv.rect(x, KEYS_Y + down, KW, KH - down, c, r=10)
                if P.get("line"):
                    cv.rect(x, KEYS_Y + down, KW, KH - down, P["line"], r=10, width=1.5)
                cv.text(LABEL[pc], x + KW / 2, KEYS_Y + KH - 14, 17, (59, 42, 6) if pc == lit else P["onkey"], True, "center")
                rects.append((pc, x, KEYS_Y, KW, KH))
            for pc, a in BLACKS:
                x, _, _ = lane(pc)
                c = col(pc, P["black"])
                cv.rect(x, KEYS_Y, BW, BH, c, r=8)
                cv.text(LABEL[pc], x + BW / 2, KEYS_Y + BH - 10, 12, (29, 29, 29) if c != P["black"] else (238, 240, 247, 190), True, "center")
                # first in the list, as widgets.keyboard gives them: touch_keys and key_at take the first key under
                # the finger, and appended after the white keys a black key was never reached (the white under it won)
                rects.insert(0, (pc, x, KEYS_Y, BW, BH))
        if key is not None:
            box = self.game_kb_box()
            if box is not None:
                self._kb_cache = (key, cv.surf.subsurface(box).copy(), box[:2], tuple(rects))
        return rects

    def game_kb_box(self):
        """The keyboard's box in screen pixels, with a little room for the keys' smoothed edges: what is kept of it
        (game_keys). Nothing else is drawn in it before the keys (the lanes end above it), and no star twinkles in
        it (draw_backdrop leaves the stars out of it). None when it is not all on the screen."""
        cv = self.cv
        with cv.physical():
            (x0, y0), (x1, y1) = cv.P(X0, KEYS_Y), cv.P(X0 + 8 * KW + 7 * GAP, KEYS_Y + KH)
        # 2 pixels of room at the sides and below; none above, where the figure's feet come down to the keys and move
        pad = 2
        x0, x1 = sorted((x0, x1))
        bx, by = int(x0) - pad, int(round(y0))
        bw, bh = int(x1) + pad + 1 - bx, int(y1) + pad + 1 - by
        sw, sh = cv.surf.get_size()
        if bx < 0 or by < 0 or bx + bw > sw or by + bh > sh:
            return None
        return bx, by, bw, bh

    def game_kb_key(self, states, lit):
        """What the kept keyboard depends on, or None when it is not kept: the quick ways off (the load test's
        comparison minutes), no kept background under it yet (the screen's first frame), or not on the game."""
        from .canvas import Canvas
        if not Canvas.FAST or self.cv.rec is not None or self.view != "game":
            return None
        cv = self.cv
        B = (getattr(self, "_backdrops", None) or {}).get((*cv.surf.get_size(), "game"))
        if B is None or getattr(self, "_scene", None) != "game":
            return None
        P = self.P
        return (states, lit, id(B["surf"]), B["at"], tuple(sorted((k, v) for k, v in P.items() if isinstance(v, tuple))),
                cv.scale, cv.ox, cv.oy, cv.surf.get_size(), cv.zoom, self.lang)

    CORNER_BOX = (W - 440, 8, 440, 122)          # the corner's part of the plan (x, y, w, h), for the kept picture

    def game_corner(self, t):
        """The corner, kept as the picture of its box while nothing in it changes (as game_figure keeps the
        figure): its texts, buttons and hearts were about a ninth of a game's frame, drawn again every frame though
        they change a few times a song (a Pi 3 drew a game frame in 19 to 26 ms, 20.11.2026). Under it is only the
        kept background, the same every frame; the stars twinkling in the box hold still while it is kept. Its
        touch areas are kept with it."""
        cv = self.cv
        sw, sh = cv.surf.get_size()
        B = (getattr(self, "_backdrops", None) or {}).get((sw, sh, "game"))
        key = self.game_corner_key(t)
        if key is None or B is None or getattr(self, "covered", False) or cv.rec is not None:
            self._corner_kept = None
            return self.game_corner_draw(t)
        x, y, w, h = self.CORNER_BOX
        (px0, py0), (px1, py1) = cv.P(x, y), cv.P(x + w, y + h)
        box = self.pg.Rect(int(min(px0, px1)), int(min(py0, py1)), int(abs(px1 - px0)) + 2, int(abs(py1 - py0)) + 2)
        box = box.clip(cv.surf.get_rect())
        full = (key, id(B["surf"]), B["at"], self.theme, cv.rtl, tuple(box), cv.surf.get_bitsize())
        kept = getattr(self, "_corner_kept", None)
        if kept is not None and kept[0] == full:
            cv.surf.blit(kept[1], box.topleft)
            self.hits.extend(kept[2])
            return
        n = len(self.hits)
        self.game_corner_draw(t)
        self._corner_kept = (full, cv.surf.subsurface(box).copy(), list(self.hits[n:]))

    def game_corner_key(self, t):
        """All the corner shows, or None while something in it moves by itself (a name that scrolls, a heart that
        blinks): then it is drawn on every frame as before."""
        from .views_main import song_title
        g = self.game
        names = self.game_list()
        gp = self.game_pick
        name = g["name"] if g else names[gp["sel"]] if names and gp["sel"] < len(names) else ""
        label = song_title(name) if name else ""
        if label and self.cv.measure(label, 15, True) > (255 if g else 235):
            return None                                   # the name scrolls (ticker)
        if g is not None and not g.get("duel") and t - g["life_at"] < 0.6:
            return None                                   # a heart blinks
        rec = self.game_song or {}
        line = None
        if g is not None:
            if g.get("duel"):
                d = g["duel"]
                o = g["obs"][g["i"]] if g["done"] is None and g["i"] < len(g["obs"]) else None
                line = ("duel", tuple(d["wins"]), None if o is None else o.get("who"))
            else:
                line = (g["lives"], self.game_clock_text(g), self.game_accuracy(), g["combo"])
        return (self.lang, label, len(names), self.game_loading, g is None, g is not None and g["done"] is not None,
                rec.get("ok"), rec.get("name"), rec.get("only"), rec.get("why"), round(self.game_tempo * 100),
                bool(getattr(self.screen, "pedal", False)), self.duel_on(), line)

    def game_corner_draw(self, t):
        """The corner the rest screen keeps its streak in: the song with ‹ ›, the tempo with − +, the lives
        and the accuracy. On the plan, so in Hebrew they mirror with the time."""
        P, cv, tr = self.P, self.cv, self.tr
        from .views_main import song_title
        g = self.game
        names = self.game_list()
        gp = self.game_pick
        if gp["sel"] >= len(names):
            gp["sel"] = 0
        name = g["name"] if g else names[gp["sel"]] if names else ""
        label = song_title(name) if name else tr("g.loading") if self.game_loading else tr("g.none")
        # a little wider than it was (190 and 250), and a name longer than that scrolls inside it (cv.ticker), whole,
        # instead of being cut with "…" (18.11.2026); still clear of the title in the middle
        box = 255 if g else 235
        nw = min(cv.measure(label, 15, True), box)
        right = W - 24
        many = len(names) > 1
        if many:
            self.hit(right - 30, 12, 30, 30, lambda: self.game_pick_move(1))
            cv.rect(right - 30, 12, 30, 30, P["panel"], r=15)
            cv.text("›", right - 15, 33, 19, P["gold"], True, "center")
            right -= 38
        cv.ticker(label, right - nw, 33, nw, 15, P["ink"], t, True)
        if many:
            x = right - nw - 38
            self.hit(x, 12, 30, 30, lambda: self.game_pick_move(-1))
            cv.rect(x, 12, 30, 30, P["panel"], r=15)
            cv.text("‹", x + 15, 33, 19, P["gold"], True, "center")
        rec = (self.game_song or {}) if (self.game_song or {}).get("ok") else None
        if g is None and rec and name == rec.get("name"):
            why = tr("g.only") if rec.get("only") else tr("g.why." + rec.get("why", "least"))
            cv.text(self.short(why, 300, 12), W - 24, 56, 12, P["gold"], False, "right")
        tc = tr("g.tempo", n=round(self.game_tempo * 100))
        tw = cv.measure(tc, 13, True) + 22
        y = 66
        # − + only before a song (and after its end): the tempo is chosen once, not in the middle of one
        pick = g is None or g["done"] is not None
        if pick:
            self.hit(W - 56, y - 8, 44, 42, lambda: self.game_set_tempo(1))      # a little bigger than it shows
            cv.rect(W - 52, y, 28, 26, P["panel"], r=13)
            cv.text("+", W - 38, y + 19, 16, P["gold"], True, "center")
        cv.rect(W - 58 - tw, y, tw, 26, P["panel"], r=13)
        cv.text(tc, W - 58 - tw / 2, y + 18, 13, P["dim"], True, "center")
        if pick:
            self.hit(W - 100 - tw, y - 8, 44, 42, lambda: self.game_set_tempo(-1))
            cv.rect(W - 92 - tw, y, 28, 26, P["panel"], r=13)
            cv.text("−", W - 78 - tw, y + 19, 16, P["gold"], True, "center")
        # the device's sustain pedal, the same switch as in Settings › Play: the keys played ring on while it is on.
        # A touch switches it, before a song and while one plays
        on = bool(getattr(self.screen, "pedal", False))
        pl = self.tr("g.pedalOn") if on else self.tr("g.pedalOff")
        pw = cv.measure(pl, 13, True) + 22
        px = W - 108 - tw - pw
        self.hit(px - 4, y - 8, pw + 8, 42, self.game_pedal)
        cv.rect(px, y, pw, 26, P["sel"] if on else P["panel"], r=13)
        cv.text(pl, px + pw / 2, y + 18, 13, (13, 20, 36) if on else P["dim"], True, "center")
        if pick:
            # the duel, on or off for every song, chosen before one as the tempo is
            duel = self.duel_on()
            dl = tr("g.duel")
            dw = cv.measure(dl, 13, True) + 22
            dx = px - 8 - dw
            self.hit(dx - 4, y - 8, dw + 8, 42, self.duel_toggle)
            cv.rect(dx, y, dw, 26, HER if duel else P["panel"], r=13)
            cv.text(dl, dx + dw / 2, y + 18, 13, (13, 20, 36) if duel else P["dim"], True, "center")
        if g is not None and g.get("duel"):
            d = g["duel"]
            o = g["obs"][g["i"]] if g["done"] is None and g["i"] < len(g["obs"]) else None
            turn = "" if o is None else " · " + (self.duel_tr("g.turnHer") if o.get("who") == "her" else tr("g.turnMe"))
            line = self.duel_tr("g.score", a=d["wins"][0], b=d["wins"][1]) + turn
            cv.text(line, W - 24, 118, 13, HER if o is not None and o.get("who") == "her" else P["gold"], True, "right")
        elif g is not None:
            for i in range(LIVES):
                on = i < g["lives"]
                blink = t - g["life_at"] < 0.6 and i in (g["lives"], g["lives"] - 1) and int((t - g["life_at"]) * 8) % 2
                cv.text("♥", W - 34 - i * 20, 118, 16, (255, 255, 255) if blink else WRONG if on else (255, 255, 255, 38), True, "center")
            line = self.game_clock_text(g) + " · " + tr("g.acc", n=self.game_accuracy()) + \
                (" · " + tr("g.streak", n=g["combo"]) if g["combo"] > 1 else "")
            cv.text(line, W - 34 - LIVES * 20, 118, 12, P["gold"] if g["combo"] > 1 else P["dim"], True, "right")

    def view_game(self, t):
        P, cv, tr = self.P, self.cv, self.tr
        if self.game_song is None and not self.game_loading:
            self.game_load()                         # opened from the menu's round of screens
        self.hills(1)
        # the rest screen's time and date stay where they are
        ms = self.now_ms()
        cv.text(self.hm(ms), 28, 64, 48, P["ink"], True)
        cv.text(self.day_name(), 30, 92, 16, P["dim"])
        self.game_tick(t)
        g = self.game
        nxt = g["obs"][g["i"]] if g and g["done"] is None and g["i"] < len(g["obs"]) else None
        lit = nxt["key"] if nxt and nxt["at"] - g["clock"] < 0.5 and nxt.get("who") != "her" else None
        self.game_corner(t)
        if g is not None:
            with cv.physical():
                # a steady light (18.12.2026): the lanes brightened on each beat, and with every key played on its beat
                # that read as a flash on every press ("the bars' flashing drives me mad")
                a = LANE_A
                for pc in WHITES:                    # each white key's lane in its colour
                    lx, lw, _ = lane(pc)
                    # to the top of the keys and not under them: the keyboard is a kept picture (game_kb_cache), and
                    # a lane under its rounded corners would show there in the colour of an earlier beat
                    cv.rect(lx + 2, TOP, lw - 4, LAND - TOP, NOTE_COL[pc] + (a,))
        # the figure, smaller, in the middle, standing on the keys
        self.game_figure(t)
        rects = self.game_keys(lit, t)
        self.touch_keys(rects)
        self.game_octave(rects, nxt, lit)
        with cv.physical():
            if g is not None:
                self.game_notes(g, t)
        if self.theme == "anime":
            self.anime.draw_cutin(cv, left=True)     # the girl's reactions (game_girl)
        if g is None:
            self.game_title(t)
            names = self.game_list()
            msg = tr("g.anyKey") if names and not self.game_loading else tr("g.loading") if self.game_loading else ""
            if msg:
                cv.text(self.short(msg, 360, 14), W / 2, TOP + 20, 14, P["dim"], False, "center")
            self.bar([("☰", tr("menu"), None), ("▼", tr("g.slower"), lambda: self.game_set_tempo(-1)),
                      ("▲", tr("g.faster"), lambda: self.game_set_tempo(1)),
                      ("✓", tr("g.go") if names else "", self.game_play if names else None)])
        elif g["done"] is not None:
            self.bar([("☰", tr("menu"), None), ("▼", tr("g.slower"), lambda: self.game_set_tempo(-1)),
                      ("▲", tr("g.faster"), lambda: self.game_set_tempo(1)), ("✓", tr("g.stop"), self.game_back)])
        else:
            self.bar([("☰", tr("menu"), None), ("✓", tr("g.stop"), self.game_back)])

    def game_figure(self, t):
        """The figure standing on the keys, kept as the picture of its box when nothing in it changed (still_key): the
        grand's 70-odd shapes were a fifth of a frame of the game on a Pi 3 (8 ms of 42, load test of 18.11.2026),
        drawn again every frame though it mostly stands still. Under it is only the kept background and the lanes'
        lines, the same every frame, so the box's picture is the frame's own pixels; the stars that twinkle in the
        box hold still while it is kept. A figure that moves by itself is drawn again Character.LIVE_RATE times a
        second; one that turns or hops after a touch, every frame."""
        if getattr(self, "theme", None) == "anime":
            # the anime theme has no figure to choose: she is its figure (her reactions, game_girl). The house stood on
            # the keys there all the same, a figure that theme does not show anywhere else (12.12.2026)
            return
        from .characters import LOW
        cv = self.cv
        kind = self.kind
        x, y = W / 2, KEYS_Y - 2 - LOW.get(kind, 50) * FIG_S
        key = self.char.still_key(t, kind)
        sw, sh = cv.surf.get_size()
        B = (getattr(self, "_backdrops", None) or {}).get((sw, sh, "game"))
        if key is not None and B is not None and not getattr(self, "covered", False) and cv.rec is None:
            bx0, by0, bx1, by1 = self.char.BOX
            with cv.physical():
                (px0, py0), (px1, py1) = cv.P(x + bx0 * FIG_S, y + by0 * FIG_S), cv.P(x + bx1 * FIG_S, y + by1 * FIG_S)
            box = self.pg.Rect(int(min(px0, px1)), int(min(py0, py1)), int(abs(px1 - px0)) + 2, int(abs(py1 - py0)) + 2)
            box = box.clip(cv.surf.get_rect())
            # the lanes' lines under it are drawn only while a song plays: whether they are is part of the key
            full = (key, id(B["surf"]), B["at"], self.theme, cv.rtl, tuple(box), cv.surf.get_bitsize(),
                    self.game is not None)
            kept = getattr(self, "_fig_kept", None)
            if kept is not None and kept[0] == full:
                cv.surf.blit(kept[1], box.topleft)
                return
            self.char.draw(cv, kind, x, y, t, FIG_S)
            self._fig_kept = (full, cv.surf.subsurface(box).copy())
            return
        self._fig_kept = None
        self.char.draw(cv, kind, x, y, t, FIG_S)

    # the logo's house (armonico-logo-light.svg, its 120 x 120 icon): the roof's two strokes, 4 white keys and 3 black
    LOGO_WHITE = (21.0, 41.85, 62.7, 83.55)
    LOGO_BLACK = (34.05, 54.9, 75.75)

    def game_title(self, t):
        """The game's title between songs (approved as direction C): the Armonico logo's own house, its keys
        lighting gold one after another in the rhythm of the song marked, and the name beside it. Gone while a
        song plays, so it never stands over the falling notes. Drawn as the logo is, not mirrored in Hebrew."""
        P, cv, tr = self.P, self.cv, self.tr
        k, size = 0.48, 58                            # 120 plan units of the logo's icon to 58 on the screen
        title, sub = tr("g.title"), tr("g.sub")
        tw = max(cv.measure(title, 22, True), cv.measure(sub, 12))
        x0 = W / 2 - (size + 12 + tw) / 2
        y0 = 14
        lit = self.game_title_key(t)
        P_ = lambda x, y: (x0 + x * k, y0 + y * k)
        with cv.physical():
            gold, navy, ice, ink = (226, 176, 74), (14, 42, 71), (238, 246, 255), (11, 26, 48)
            cv.polyline([P_(4, 50), P_(60, 3), P_(116, 50)], gold, 5 * k)
            cv.polyline([P_(12, 58), P_(60, 17), P_(108, 58)], (74, 160, 238), 10 * k)
            for i, x in enumerate(self.LOGO_WHITE):
                (ax, ay), h = P_(x, 60), (51 if i != 1 else 45) * k
                cv.rect(ax, ay, 17.25 * k, h, gold if lit == ("w", i) else ice, r=5 * k)
                cv.rect(ax, ay, 17.25 * k, h, navy, r=5 * k, width=1.2)
            for i, x in enumerate(self.LOGO_BLACK):
                ax, ay = P_(x, 60)
                cv.rect(ax, ay, 12 * k, 29 * k, gold if lit == ("b", i) else ink, r=3 * k)
            tx = x0 + size + 12
            cv.text(title, tx, y0 + 30, 22, (243, 231, 201), True)
            cv.text(sub, tx, y0 + 48, 12, P["dim"])

    def game_title_key(self, t):
        """The logo key lit now: the marked song's notes in turn, each held for its own time, then a rest with
        the logo's own gold key; with no song, the logo's own gold key."""
        song = self.game_ready or self.game_song or {}
        notes = [(int(r[0]), float(r[1])) for r in (song.get("notes") or [])[:16]
                 if len(r) >= 2 and isinstance(r[1], (int, float))]   # [note, step] or [note, step, height]
        if not notes:
            return ("w", 1)
        total = sum(max(0.18, s) for _, s in notes) + 2.0
        u = t % total
        for n, s in notes:
            s = max(0.18, s)
            if u < s:
                slot = round((n % 12) * 6 / 11)        # the 12 notes over the logo's 7 keys, low to high
                order = [("w", 0), ("b", 0), ("w", 1), ("b", 1), ("w", 2), ("b", 2), ("w", 3)]
                return order[slot] if u < s * 0.8 else None
            u -= s
        return ("w", 1)

    def game_octave(self, rects, nxt, lit):
        """As in a lesson: the side says the octave the next note really sounds in, with an arrow (and in green)
        when it is above or below the keys' own octave, and the arrow stands over its key too."""
        if nxt is None or nxt.get("note") is None:
            return
        P, cv, s = self.P, self.cv, self.screen
        note, key = nxt["note"], nxt["key"]
        up = (note - (12 * (s.octave + 1) + key)) // 12      # how many octaves the note is from where its key sounds
        real = note // 12 - 1
        # small, on one line, as in a lesson (the word and the number), in a chip right under the date: it was two
        # plain lines further down and went unseen; lower, or over the keys, it would cover the falling notes (TOP)
        label = self.tr("octave") + " " + ("↑" if up > 0 else "↓" if up < 0 else "") + str(real)
        w = cv.measure(label, 13, True) + 18
        h = min(24, TOP - 104 - 4)
        cv.rect(28, 104, w, h, P["panel"], r=h / 2)
        cv.text(label, 28 + w / 2, 104 + h / 2 + 5, 13, P["ok"] if up else P["sel"], True, "center")
        if up and lit is not None:
            self.key_arrow(rects, lit, up > 0, False)

    def game_notes(self, g, t):
        cv = self.cv
        c = g["clock"]
        if g["done"] is None and c < g["obs"][0]["at"]:
            n = COUNT_BEATS - int((c - 0.6) // g.get("count", g["beat"])) if c > 0.6 else None
            if n is not None and 1 <= n <= COUNT_BEATS:
                cv.text(str(n), W / 2, 200, 56, (238, 240, 247, 215), True, "center")
        seen = range(g["i"], min(len(g["obs"]), g["i"] + 14)) if g["done"] is None else ()
        # the notes fall: each frame puts them at new places, so none is kept as a picture (canvas.moving). Kept,
        # every few frames a note whose place came again was made into one, a few ms each on a Pi 3, in the game
        cv.moving = True
        try:
            self.game_falling(g, seen, c)
        finally:
            cv.moving = False
        for key, text, col, side, at in g["words"]:
            k = t - at
            if k < 0.8:
                lx, lw, _ = lane(key)
                a = min(1.0, (0.8 - k) * 3)
                cv.text(text + (" · " + side if side else ""), lx + lw / 2, LAND - 34 - k * 24, 14, alpha(col, a), True, "center")
        d = g.get("duel")
        if d and d["banner"] and t - d["banner"][2] < 1.6 and g["done"] is None:
            text, col, at = d["banner"]
            cv.text(text, W / 2, TOP + 40, 24, alpha(col, min(1.0, (1.6 - (t - at)) * 3)), True, "center")
        if g["done"] is not None:
            self.duel_card(g) if d else self.game_card(g)

    def game_falling(self, g, seen, c):
        """The notes coming, each a bar in its lane where its time puts it (game_notes), as long as the note, and its
        place on its key, an outline that brightens over the last second, so the moment to press is seen before."""
        P, cv = self.P, self.cv
        for j in seen:
            o = g["obs"][j]
            left = o["at"] - c
            if left > SHADOW_AHEAD:
                break
            if left < 0:
                continue
            lx, lw, _ = lane(o["key"])
            her = o.get("who") == "her"
            col = HER if her else NOTE_COL.get(o["key"], SKY)
            bw = lw * BAR_W
            cv.rect(lx + (lw - bw) / 2, LAND - BAR_MIN - 4, bw, BAR_MIN + 2, col + (int(255 * (1 - left / SHADOW_AHEAD)),), r=5, width=2)
        for j in seen:
            o = g["obs"][j]
            lx, lw, black = lane(o["key"])
            # its bottom where its time puts it, whatever its size: the eye reads the time from it, and at its time
            # it sits in its shadow on the key
            bottom = LAND - 2 - (o["at"] - c) * SPEED
            if bottom < TOP + 8:
                break
            if bottom > LAND + 20:
                continue
            # as long as the note lasts (to the next note), less a gap so two in a row on one key stay apart
            h = max(BAR_MIN, min(BAR_MAX, o.get("len", 0.3) * SPEED - 4))
            again = next((g["obs"][k]["at"] for k in range(j + 1, min(len(g["obs"]), j + 6)) if g["obs"][k]["key"] == o["key"]), None)
            if again is not None:
                h = max(10, min(h, (again - o["at"]) * SPEED - 4))
            bw = lw * BAR_W
            x = lx + (lw - bw) / 2
            her = o.get("who") == "her"
            col = HER if her else NOTE_COL.get(o["key"], SKY)
            # cut at the lane's top: a long note coming in was drawn over the hearts' row and the duel's score above it
            top = max(TOP, bottom - h)
            cv.rect(x, top, bw, bottom - top, col + (235,), r=5)
            if h >= 18:
                cv.text(LABEL.get(o["key"], ""), x + bw / 2, bottom - 6, 12, (29, 29, 29), True, "center")
            if j == g["i"] and not her:
                cv.rect(x - 3, top - 3, bw + 6, bottom - top + 6, (255, 255, 255, 170), r=7, width=2)   # the next to play, outlined

    def game_card(self, g):
        """The card at the end of a song: played through, or out."""
        P, cv = self.P, self.cv
        bx, bw = W / 2 - 200, 400
        cv.rect(bx, 150, bw, 96, alpha(P["panel"], 0.95), r=16)
        if g["out"]:
            cv.text(self.tr("g.out"), W / 2, 182, 20, WRONG, True, "center")
            cv.text(self.tr("g.outSum", a=g["i"], b=len(g["obs"]), c=g["best"]) + " · " + self.game_clock_text(g), W / 2, 208, 14, P["dim"], False, "center")
            cv.text(self.tr("g.retry"), W / 2, 230, 12, P["dim"], False, "center")
        else:
            cv.text(self.tr("g.done"), W / 2, 182, 20, P["ink"], True, "center")
            cv.text(self.tr("g.sum", a=self.game_accuracy(), b=g["best"]) + " · " + self.game_clock_text(g), W / 2, 208, 14, P["dim"], False, "center")
            cv.text(self.tr("g.retry"), W / 2, 230, 12, P["dim"], False, "center")
