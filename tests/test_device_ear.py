"""Armonico Pi: every song fitted to the 13 keys, and a part learned by ear (listen, then play it back).

    python3 -m unittest tests.test_device_ear
"""
import sys
import os
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lessons"))

import piano_game as game          # noqa: E402

LO, HI = 60, 72


class Fit(unittest.TestCase):
    def test_a_tune_within_an_octave_lands_on_the_keys_whole(self):
        tune = [67, 69, 71, 72, 74, 76, 78, 79]          # G4 to G5 with its F sharp: an octave, but not C to C
        shift, notes = game.fit_device(tune, None)
        self.assertTrue(all(LO <= n <= HI for n in notes), notes)
        # 19.12.2026, "exactly as on the 61": every note keeps its own name, the song moves by whole octaves only
        self.assertEqual([n % 12 for n in notes], [n % 12 for n in tune])
        self.assertEqual(shift % 12, 0)

    @mock.patch.object(game, "RELATIVE_WHITE", True)
    def test_a_white_key_tune_keeps_its_row_of_white_keys_and_its_sound(self):
        """11.12.2026: a tune with no black key goes on the keys white key for white key, its home note on key 1,
        as on a full keyboard; the keys' map sounds each key as the note it stands for."""
        tune = [67, 69, 71, 72, 74, 76, 77, 79]          # G4 to G5, white keys only
        shift, notes = game.fit_device(tune, None)
        self.assertEqual(shift, 0)
        self.assertEqual(notes, [60, 62, 64, 65, 67, 69, 71, 72])      # keys 1 to 8
        km = game.relative_keymap(tune)
        self.assertEqual([km[n - 60] for n in notes], tune)
        self.assertFalse(any(game.is_black(n) for n in notes))

    def test_hatikva_starts_on_la_as_on_the_big_keyboard(self):
        """15.12.2026, "exactly as on the 61": on the big keyboard from A (13 14 15 16 17 17 18 17 18 20), so on the
        13 keys from A too, key 6, on white keys alone, each key heard as its own note, and only a note past the
        keys moved an octave. On key 1 heard as A it was confusing; moved by whole parts, its Cs split onto 1 and 8."""
        timed = game.timed_melody(str(ROOT / "setup" / "music" / "hatikva.mid"))
        raw = [n for n, _, _ in timed]
        shift, _ = game.best_shift(raw)                                    # as the lesson takes it (A minor)
        tune = [n + shift for n in raw]
        _, notes = game.fit_device(tune, [(d, g) for _, d, g in timed])
        self.assertEqual(notes[0], 69)                                    # A, key 6
        # 15.12.2026: every note on the key of its own name and height; only a note past the keys moves, alone.
        # The two Cs in a row ("...2 2 2 1 1 7 6") stay on key 1: key 8 is played only for a high C
        self.assertEqual(notes[:20], [69, 71, 60, 62, 64, 64, 65, 64, 65, 69, 64, 62, 62, 62, 60, 60, 71, 69, 71, 60])
        self.assertEqual([n % 12 for n in notes[:10]], [n % 12 for n in tune[:10]])   # A B C D E E F E F A
        self.assertFalse(any(game.is_black(n) for n in notes))
        self.assertIsNone(game.relative_keymap(tune))                     # the keys sound as they are

    def test_a_part_past_the_keys_moves_as_a_whole_not_note_by_note(self):
        rhythm = [(0.4, 0.1)] * 3 + [(0.4, 1.5)] + [(0.4, 0.1)] * 3 + [(0.4, 1.5)]
        tune = [60, 62, 64, 66] + [76, 78, 79, 81]       # with F sharps; the second part sits above the keys
        _, notes = game.fit_device(tune, rhythm)
        a, b = notes[:4], notes[4:]
        self.assertEqual([y - x for x, y in zip(b, b[1:])], [2, 1, 2])   # its steps unchanged
        self.assertTrue(all(LO <= n <= HI for n in notes), notes)

    def test_ode_to_joy_is_played_on_white_keys(self):
        """It fits the 13 keys whole only in B flat, with 8 black keys. On white keys only its one low pickup is
        played an octave away: one note off its place is worth 8 black keys fewer, as on a plain piano (fit_device)."""
        timed = game.timed_melody(str(ROOT / "setup" / "music" / "ode_to_joy.mid"))
        _, notes = game.fit_device([n for n, _, _ in timed], [(d, g) for _, d, g in timed])
        self.assertEqual(sum(game.is_black(n) for n in notes), 0)

    def test_hatikvah_is_on_white_keys_alone(self):
        """21.11.2026, the second time: "Hatikvah starts with a black key again". A tune that has a white height
        is on white keys, and still a lesson (not past WIDE_STEPS); the steps come first only with no white height."""
        timed = game.timed_melody(str(ROOT / "setup" / "music" / "hatikva.mid"))
        raw = [n for n, _, _ in timed]
        shift, _ = game.best_shift(raw)                    # as on the 61, as the lesson takes it (19.12.2026)
        pitches = [n + shift for n in raw]
        _, notes = game.fit_device(pitches, [(d, g) for _, d, g in timed])
        self.assertEqual(sum(game.is_black(n) for n in notes), 0)
        self.assertFalse(game.is_black(notes[0]))
        # still a lesson: as on the 61 its folds are octaves, measured as WIDE_STEPS reads it (lesson_change)
        self.assertLessEqual(game.lesson_change(pitches, [(d, g) for _, d, g in timed], notes), game.WIDE_STEPS)

    def test_frere_jacques_keeps_its_lesson(self):
        """12.12.2026: white key for white key, every height folds 4 of its 31 steps (it spans 9 white keys), past
        WIDE_STEPS, and the device refused its lesson. As on the 61 keys (15.12.2026) it starts on its own G, key 5,
        and is a lesson."""
        with mock.patch.object(game, "MIDI_DIR", ROOT / "setup" / "music"), \
                mock.patch.object(game, "load_shortcuts", return_value={}), mock.patch.object(game, "kb_range", return_value=None), \
                mock.patch.object(game, "IS_DEVICE", True):
            change, span = game.song_width("frere_jacques")
            self.assertFalse(game.too_wide(change, span))
            getattr(game, "_SONG_CACHE", {}).clear()
            notes = game.load_song("frere_jacques")[1]
            getattr(game, "_SONG_CACHE", {}).clear()
        # 20.12.2026, back as in 183: moved whole to the white height with the most on the keys, C D E C
        self.assertEqual(notes[:4], [60, 62, 64, 60])
        self.assertFalse(any(game.is_black(n) for n in notes))

    def test_ode_and_twinkle_start_on_c_as_in_183(self):
        """20.12.2026: "Ode to Joy and every song moved in 185". As in 183, Ode to Joy starts 3 3 4 5 and Twinkle
        1 1 5 5: the whole tune moved to the white height with the most of it on the keys."""
        with mock.patch.object(game, "MIDI_DIR", ROOT / "setup" / "music"), \
                mock.patch.object(game, "load_shortcuts", return_value={}), mock.patch.object(game, "kb_range", return_value=None), \
                mock.patch.object(game, "IS_DEVICE", True):
            getattr(game, "_SONG_CACHE", {}).clear()
            ode = game.load_song("ode_to_joy")[1]
            twinkle = game.load_song("twinkle_twinkle")[1]
            getattr(game, "_SONG_CACHE", {}).clear()
        self.assertEqual(ode[:4], [64, 64, 65, 67])
        self.assertEqual(twinkle[:4], [60, 60, 67, 67])

    def test_white_keys_never_cost_a_song_its_lesson(self):
        """Eine kleine Nachtmusik is all white only with 24% of its steps changed: too wide to be a lesson. It keeps
        its steps and its black keys."""
        timed = game.timed_melody(str(ROOT / "setup" / "music" / "eine_kleine_nachtmusik.mid"))
        pitches = [n for n, _, _ in timed]
        _, notes = game.fit_device(pitches, [(d, g) for _, d, g in timed])
        # still a lesson: as on the 61 its folds are octaves, measured as WIDE_STEPS reads it (lesson_change)
        self.assertLessEqual(game.lesson_change(pitches, [(d, g) for _, d, g in timed], notes), game.WIDE_STEPS)

    def test_the_songs_in_the_project_fit(self):
        for f in sorted((ROOT / "setup" / "music").glob("*.mid")):
            timed = game.timed_melody(str(f))
            pitches = [n for n, _, _ in timed]
            rhythm = [(d, g) for _, d, g in timed]
            _, notes = game.fit_device(pitches, rhythm)
            self.assertTrue(all(LO <= n <= HI for n in notes), f.name)   # every note is heard where its key is


class FakeEngine(game.Engine):
    def __init__(self, keys):
        self.keys, self.played, self.trace, self.outcomes = list(keys), [], None, []
        self.mistakes, self.piece, self.speed, self.rhythm = {}, None, 60, None

    def next_key(self, timeout):
        return self.keys.pop(0) if self.keys else None

    def next_input(self, timeout, keys=True):
        # the ear step (hear): an int is a key, a string a button ("down", "up", "ok")
        while self.keys:
            k = self.keys.pop(0)
            if isinstance(k, str):
                return "btn", k
            if keys:
                return "key", k
        raise AssertionError("the ear step asked for more than the test gave")

    def play(self, notes, velocity=80, follow=False, start=None, ui_at=None, listen=False):
        self.played.append(list(notes))
        self.listened = getattr(self, "listened", []) + [listen]
        return []

    def pause(self, seconds):
        pass

    def drain(self):
        pass

    def count_in(self):
        pass


class Echo(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(game.time, "sleep", lambda s: None)
        p.start()
        self.addCleanup(p.stop)

    def test_clean(self):
        eng = FakeEngine([60, 64, 67])
        self.assertIs(eng.echo([60, 64, 67], None), True)

    def test_a_wrong_key_says_higher_and_plays_the_step_again_then_gold(self):
        seen = []
        real = game.ui
        with mock.patch.object(game, "ui", lambda **kw: (seen.append(kw), real(**kw))):
            eng = FakeEngine([60, 62, 63, 64, 67])
            self.assertEqual(eng.echo([60, 64, 67], None), "fixed")
        self.assertIn([60, 64], eng.played)                       # the note after the one before it
        self.assertIn({"msg": game.tr("Higher")}, seen)
        self.assertTrue(any(kw.get("show") == "keys" for kw in seen))   # the second miss: gold

    def test_a_tune_wider_than_the_keys_keeps_every_note_on_its_own_name(self):
        """Bella ciao and Hatikvah: a minor tune from the 5 below to the 3 above, 17 semitones."""
        hatikvah = [64, 66, 67, 69, 71, 71, 72, 71, 72, 76, 59, 64, 66, 67, 69, 71, 64, 76, 76, 74, 72, 71]
        rhythm = [(0.4, 0.1)] * len(hatikvah)
        _, notes = game.fit_device(hatikvah, rhythm)
        self.assertTrue(all(LO <= n <= HI for n in notes), notes)
        self.assertEqual(notes[10] % 12, hatikvah[10] % 12,              # its own name, as on the 61 (19.12.2026)
                         "the pickup below the keys is played and heard on the key of its name")
        # 19.12.2026, "exactly as on the 61": 17 semitones do not fit 13 keys with every step kept; each note keeps its
        # own name and a note past the keys goes an octave, never the whole tune by semitones
        self.assertEqual([n % 12 for n in notes], [n % 12 for n in hatikvah])

    def test_higher_or_lower_points_along_the_keys_for_a_note_below_them(self):
        with mock.patch.object(game, "IS_DEVICE", True):
            self.assertEqual(game.key_at(55), 67)       # G3 is played on the G key
            self.assertEqual(game.key_at(84), 72)       # C6 on the high C
            seen = []
            real = game.ui
            with mock.patch.object(game, "ui", lambda **kw: (seen.append(kw), real(**kw))):
                eng = FakeEngine([64, 67, 60])
                self.assertEqual(eng.echo([55, 60], None), "fixed")
        self.assertIn({"msg": game.tr("Higher")}, seen)  # E pressed, the G key is to its right

    def test_three_misses_on_a_note_fail_the_round(self):
        eng = FakeEngine([61, 61, 61])
        self.assertIs(eng.echo([60, 64], None), False)

    def test_the_device_rounds_are_by_ear_then_memory(self):
        # by ear: the first note found, "higher" on the buttons, the next found, the whole part; then from memory
        eng = FakeEngine([60, "up", 64, 60, 64, 60, 64])
        eng.steps = ("numbers", "keys", "memory")
        eng.auto_tempo = False
        with mock.patch.object(game, "IS_DEVICE", True):
            fails = eng.cycle([60, 64], None, "Part 1")
        self.assertEqual(fails, 0)
        self.assertEqual(eng.keys, [])
        self.assertEqual(eng.played[:2], [[60, 64], [60]])     # the part, then its first note alone


class EarFixes(unittest.TestCase):
    """What went wrong by ear on the device (7.11.2026): "Lower", a lower key, and still wrong."""
    def setUp(self):
        p = mock.patch.object(game.time, "sleep", lambda s: None)
        p.start()
        self.addCleanup(p.stop)

    def seen(self):
        got = []
        real = game.ui
        return got, mock.patch.object(game, "ui", lambda **kw: (got.append(kw), real(**kw)))

    def test_the_first_note_pressed_later_is_a_miss_not_a_silent_start_over(self):
        # E D C D E: at note 3 (C) the E is pressed; then C is right and the part goes on from there
        eng = FakeEngine([64, 62, 64, 60, 62, 64])
        self.assertEqual(eng.echo([64, 62, 60, 62, 64], None), "fixed")
        self.assertEqual(eng.keys, [], "every key was used, none judged against the wrong note")

    def test_a_second_miss_still_says_which_way(self):
        got, p = self.seen()
        with p:
            eng = FakeEngine([67, 65, 62])              # D wanted: G (lower), then F (still lower), then D
            self.assertEqual(eng.echo([62], None), "fixed")
        msgs = [kw["msg"] for kw in got if "msg" in kw]
        self.assertIn(game.tr("Lower"), msgs)
        self.assertIn(game.tr("Lower · the gold key"), msgs)

    def test_by_ear_listens_to_the_end_and_a_key_meanwhile_is_no_answer(self):
        eng = FakeEngine([60, "up", 64, 60, 64])
        with mock.patch.object(game, "IS_DEVICE", True):
            eng.hear([60, 64], None, "Part 1")
        self.assertEqual(eng.played[0], [60, 64])
        self.assertTrue(all(eng.listened), "everything the ear step plays is listened to the end")


class Rounds(unittest.TestCase):
    """A part from the easiest round to memory, picked by itself (07.11.2026: by ear with no help at all, at once, was hard)."""
    def setUp(self):
        p = mock.patch.object(game.time, "sleep", lambda s: None)
        p.start()
        self.addCleanup(p.stop)

    def eng(self, keys, **ear):
        e = FakeEngine(keys)
        e.ear = dict(game.EAR_DEFAULTS, **ear)
        e.auto_tempo, e.steps = False, None
        return e

    def test_auto_picks_by_how_new_the_part_is(self):
        e = self.eng([])
        self.assertEqual(e.ear_rounds([60, 62, 64, 65, 67], True), ["lead", "ear", "memory"])
        self.assertEqual(e.ear_rounds([60, 62, 64], True), ["lead", "ear", "memory"])
        self.assertEqual(e.ear_rounds([60, 62, 64, 65, 67], False), ["ear", "memory"])    # known before

    def test_auto_starts_a_new_part_by_the_level(self):
        seg = [60, 62, 64, 65, 67]
        for level, fresh, known in (("beginner", ["demo", "lead", "ear", "memory"], ["lead", "ear", "memory"]),
                                    ("intermediate", ["lead", "ear", "memory"], ["ear", "memory"]),
                                    ("advanced", ["ear", "memory"], ["memory"])):
            e = self.eng([])
            e.level = level
            self.assertEqual(e.ear_rounds(seg, True), fresh, level)
            self.assertEqual(e.ear_rounds(seg, False), known, level)

    def test_steps_switched_off_before_are_passed_over(self):
        # the steps are not a setting any more (21.11.2026): the level picks them, a choice kept from before is
        # passed over, and every step is there to fall back on
        e = self.eng([], ear_demo=False, ear_auto=False, ear_lead=False)
        e.level = "beginner"
        self.assertEqual(e.ear_rounds([60, 62, 64, 65, 67], True), ["demo", "lead", "ear", "memory"])
        self.assertTrue(e.ear_on("lead"))
        self.assertFalse(self.eng([], ear_gold=False).ear_on("gold"), "the helps inside the steps stay settings")

    def test_the_demo_round_plays_twice_then_the_gold_key_leads(self):
        seg = [60, 64, 67]
        e = self.eng(seg)
        with mock.patch.object(game, "IS_DEVICE", True):
            e.demo(seg, 0, "t")
        self.assertEqual(e.played, [seg, seg])
        self.assertEqual(e.listened, [True, True])

    def test_a_new_short_part_goes_lead_then_ear_then_memory(self):
        seg = [60, 64, 67]
        e = self.eng(seg + [60, "up", 64, "up", 67] + seg + seg)
        with mock.patch.object(game, "IS_DEVICE", True):
            self.assertEqual(e.cycle(seg, None, "Part 1", new=True), 0)
        self.assertEqual(e.keys, [])

    def test_the_settings_keep_one_round_at_least(self):
        out = game.lesson_prefs({"ear_demo": False, "ear_lead": False, "ear_ear": False,
                                 "ear_memory": False}, {})
        self.assertTrue(out["ear_memory"])
        out = game.lesson_prefs({"ear_gold": False, "ear_auto": "yes"}, {})
        self.assertFalse(out["ear_gold"])
        self.assertNotIn("ear_auto", out, "only true or false is taken")

    def test_without_the_gold_key_a_second_miss_is_another_hint(self):
        seen = []
        real = game.ui
        with mock.patch.object(game, "ui", lambda **kw: (seen.append(kw), real(**kw))):
            e = self.eng([67, 65, 62], ear_gold=False)
            self.assertEqual(e.echo([62], None), "fixed")
        self.assertFalse(any(kw.get("show") == "keys" for kw in seen))
        self.assertEqual([kw["msg"] for kw in seen if kw.get("msg") in (game.tr("Lower"),)], [game.tr("Lower")] * 2)

    def test_the_key_leads_lights_every_note(self):
        seen = []
        real = game.ui
        with mock.patch.object(game, "ui", lambda **kw: (seen.append(kw), real(**kw))):
            e = self.eng([60, 61, 64])
            e.lead([60, 64], None, "Part 1")
        self.assertTrue(all(kw.get("show") == "keys" for kw in seen if kw.get("mode") == "wait" and "expect" in kw))


class EarStep(unittest.TestCase):
    """The ear step by the method of 26.10.2026 (the approved demo ear_step_demo_171, 21.11.2026): the first note
    found, then each next one: higher, lower or the same on the buttons, with no help by how much, then found."""
    def setUp(self):
        for p in (mock.patch.object(game.time, "sleep", lambda s: None), mock.patch.object(game, "IS_DEVICE", True)):
            p.start()
            self.addCleanup(p.stop)

    def eng(self, inputs, level="intermediate", **ear):
        e = FakeEngine(inputs)
        e.ear = dict(game.EAR_DEFAULTS, **{"ear_" + k: v for k, v in ear.items()})
        e.level = level
        return e

    def run_seen(self, e, seg):
        seen = []
        real = game.ui
        with mock.patch.object(game, "ui", lambda **kw: (seen.append(kw), real(**kw))):
            got = e.hear(seg, None, "Part 1")
        return got, seen

    def test_the_scale_and_the_sizes(self):
        ode = [64, 64, 65, 67, 67, 65, 64, 62, 60, 60, 62, 64, 64, 62, 62]
        self.assertEqual(game.scale_pcs(ode), {0, 2, 4, 5, 7, 9, 11})
        self.assertEqual(game.scale_pcs([57, 59, 60, 62, 64, 65, 67, 69]), {0, 2, 4, 5, 7, 9, 11})   # A minor
        c = game.scale_pcs(ode)
        self.assertEqual(game.move_size(60, 62, c), "step")
        self.assertEqual(game.move_size(64, 65, c), "step")         # E to F: a step of the scale
        self.assertEqual(game.move_size(60, 64, c), "skip")
        self.assertEqual(game.move_size(67, 60, c), "leap")
        self.assertEqual(game.notes_between(64, 60, c), [62])       # from E down to C, the D on the way

    def test_a_clean_part_is_clean(self):
        got, seen = self.run_seen(self.eng([60, "up", 64, "down", 62, 60, 64, 62]), [60, 64, 62])
        self.assertIs(got, True)
        qs = [kw["hear"]["q"] for kw in seen if kw.get("hear")]
        for q in ("listen", "first", "dir", "find", "whole", "done"):
            self.assertIn(q, qs)
        self.assertIsNone(game.UI.get("hear"), "the screen goes back to the lesson after the step")

    def test_a_wrong_way_says_which_and_plays_the_pair_again(self):
        e = self.eng([60, "down", 64, 60, 64])
        got, seen = self.run_seen(e, [60, 64])
        self.assertEqual(got, "fixed")
        self.assertIn({"msg": game.tr("No, it goes higher. Listen again")}, seen)
        self.assertEqual(e.played.count([60]), 1 + 2, "the first note alone, then the note before in two pairs")

    def test_no_help_asks_by_how_much_and_plays_the_notes_on_the_way(self):
        e = self.eng([60, "up", "ok", 64, 60, 64], level="advanced")
        got, seen = self.run_seen(e, [60, 64])
        self.assertIs(got, True)
        self.assertIn([60, 62, 64], e.played)                       # the D on the way, lit and played
        self.assertTrue(any((kw.get("hear") or {}).get("way") == [2] for kw in seen))
        self.assertTrue(any((kw.get("hear") or {}).get("q") == "size" for kw in seen))

    def test_some_help_asks_no_size(self):
        _, seen = self.run_seen(self.eng([60, "up", 64, 60, 64]), [60, 64])
        self.assertFalse(any((kw.get("hear") or {}).get("q") == "size" for kw in seen))

    def test_a_miss_says_too_high_dims_and_the_second_lights_gold(self):
        e = self.eng([67, 65, 60, 60], first_gold=False)            # C wanted: G, F, then C; the whole part C
        _, seen = self.run_seen(e, [60])
        self.assertIn(game.tr("Too high. The note is lower"), [kw.get("msg") for kw in seen])
        dims = [kw["hear"]["dim"] for kw in seen if kw.get("hear") and kw["hear"].get("tone") == "bad"]
        self.assertTrue(all(k in dims[0] for k in range(7, 13)), dims[0])     # G and up cannot be it
        self.assertTrue(any((kw.get("hear") or {}).get("gold") == 0 for kw in seen))
        self.assertIn([67, 60], e.played, "your key, then the right one")

    def test_the_first_key_help_lights_it_after_one_miss(self):
        _, seen = self.run_seen(self.eng([62, 60, 60], first_gold=True), [60])
        golds = [kw["hear"].get("gold") for kw in seen if kw.get("hear") and kw["hear"].get("tone") == "bad"]
        self.assertEqual(golds, [0])

    def test_finding_the_next_note_dims_the_side_it_cannot_be(self):
        _, seen = self.run_seen(self.eng([64, "up", 67, 64, 67]), [64, 67])
        finds = [kw["hear"] for kw in seen if kw.get("hear") and kw["hear"].get("q") == "find"]
        self.assertTrue(all(k in finds[0]["dim"] for k in range(0, 5)), finds[0])  # E and below
        self.assertNotIn(7, finds[0]["dim"])

    def test_the_hint_plays_the_notes_on_the_way(self):
        e = self.eng([60, "up", "ok", 67, 60, 67])
        self.run_seen(e, [60, 67])
        self.assertIn([60, 62, 64, 65, 67], e.played)

    def test_a_wrong_note_in_the_whole_part_starts_it_over(self):
        e = self.eng([60, "up", 64, 60, 62, 60, 64])
        got, seen = self.run_seen(e, [60, 64])
        self.assertEqual(got, "fixed")
        self.assertIn(game.tr("Not that note. From the start of the part"), [kw.get("msg") for kw in seen])
        self.assertEqual(e.keys, [])

    def test_the_buttons_reach_the_engine_only_in_the_ear_step(self):
        while not game.HEAR_ANSWERS.empty():
            game.HEAR_ANSWERS.get_nowait()
        game.UI["hear"] = {"q": "dir"}
        try:
            game.HEAR_ANSWERS.put("up")
            e = game.Engine()
            e.inp = mock.Mock(iter_pending=lambda: [])
            e.check_abort = lambda: None
            self.assertEqual(e.next_input(0.2, keys=False), ("btn", "up"))
        finally:
            game.UI["hear"] = None


if __name__ == "__main__":
    unittest.main()


class KeptFiles(unittest.TestCase):
    def test_a_song_file_is_decoded_once_while_unchanged(self):
        """A long song was decoded 5 times for one game song; now once, and again after it changes."""
        import piano_numbers as pn
        import shutil
        import tempfile
        d = tempfile.mkdtemp()
        f = os.path.join(d, "song.mid")
        shutil.copy(ROOT / "setup" / "music" / "ode_to_joy.mid", f)
        real = pn.mido.MidiFile
        with mock.patch.object(pn.mido, "MidiFile", side_effect=real) as mf:
            a = pn.timed_melody(f)
            pn.timed_melody(f)
            pn.band_events(f, None)
            self.assertEqual(mf.call_count, 1)
            os.utime(f, ns=(1, 1))                       # the file changed: read again
            self.assertEqual(pn.timed_melody(f), a)
            self.assertEqual(mf.call_count, 2)


@mock.patch.object(game, "RELATIVE_WHITE", True)     # the key-1 placement's own fold (off since 14.12.2026)
class FoldedNotes(unittest.TestCase):
    def test_bella_ciaos_low_e_is_heard_below_key_1(self):
        """11.12.2026: Bella Ciao's E before "bella" lies on key 5 and was heard an octave too high: now it is heard
        an octave below that key's sound, where the song has it (fold_octs, the device's OCT_CC)."""
        timed = game.timed_melody(str(ROOT / "setup" / "music" / "bella_ciao.mid"))
        raw = [n for n, _, _ in timed]
        shift, _ = game.best_shift(raw)
        tune = [n + shift for n in raw]
        km = game.relative_keymap(tune)
        placed = game.fit_relative(tune)[1]
        with mock.patch.object(game, "LESSON_FOLD", (placed, [(t - km[p - 60]) // 12 for t, p in zip(tune, placed)])):
            octs = game.fold_octs(placed[:5])
        self.assertEqual(placed[0], 67)                  # key 5
        self.assertEqual(octs[0], -1)                    # heard an octave below key 5's E
        self.assertEqual(km[placed[0] - 60] - 12, tune[0])
        self.assertEqual(octs[1:], [0, 0, 0, 0])

    def test_the_bands_copy_of_a_folded_note_is_dropped(self):
        """12.12.2026: the band's copy of the tune is dropped, but a folded note (Bella Ciao's low E, on key 5) was
        looked for an octave too high, so its copy stayed and doubled it."""
        timed = game.timed_melody(str(ROOT / "setup" / "music" / "bella_ciao.mid"))
        raw = [n for n, _, _ in timed]
        shift, _ = game.best_shift(raw)
        tune = [n + shift for n in raw]
        km = game.relative_keymap(tune)
        placed = game.fit_relative(tune)[1]
        fake = type("E", (), {})()
        fake.band = [(0.0, (0x91, tune[0], 90)), (0.2, (0x81, tune[0], 0))]
        fake.starts, fake._keymap = [0.0, 0.5, 1.0], km
        with mock.patch.object(game, "LESSON_FOLD", (placed, [(t - km[p - 60]) // 12 for t, p in zip(tune, placed)])):
            plan = game.Engine.band_plan(fake, placed[:2], 0)
        self.assertEqual(sum(len(x) for x in plan["segs"]), 0)

    def test_the_bands_copy_an_octave_from_a_played_note_is_dropped(self):
        """15.12.2026: with every song at its own notes, a part folded onto the keys is heard where it is played,
        and the band's copy of it at the song's own height doubled it an octave away."""
        fake = type("E", (), {})()
        fake.band = [(0.0, (0x91, 57, 90)), (0.2, (0x81, 57, 0)), (0.5, (0x91, 52, 90)), (0.7, (0x81, 52, 0))]
        fake.starts, fake._keymap = [0.0, 0.5, 1.0], None
        fake.band_tune = [57, 59]                                 # the song's own A and B, folded up to keys 6 and 7
        with mock.patch.object(game, "LESSON_FOLD", None):
            plan = game.Engine.band_plan(fake, [69, 71], 0)
        kept = [b for seg in plan["segs"] for _, b in seg]
        self.assertNotIn(57, [b[1] for b in kept])               # the copy of A is gone
        self.assertIn(52, [b[1] for b in kept])                  # the band's E under the B stays

    def test_a_part_is_heard_at_its_own_place_not_at_the_first_with_its_keys(self):
        """12.12.2026: the same keys can come twice an octave apart. fold_octs took the first place with those
        keys, so a part of Eine kleine Nachtmusik and a drill in Bella Ciao were heard an octave off. With the
        part's place given, every part, pair and three-note drill is heard where the song has it."""
        for name in ("eine_kleine_nachtmusik", "bella_ciao"):
            timed = game.timed_melody(str(ROOT / "setup" / "music" / f"{name}.mid"))
            raw = [n for n, _, _ in timed]
            shift, _ = game.best_shift(raw)
            tune = [n + shift for n in raw]
            km = game.relative_keymap(tune)
            placed = game.fit_relative(tune)[1]
            octs = [(t - km[p - 60]) // 12 for t, p in zip(tune, placed)]
            groups = game.phrases(placed, [(d, g) for _, d, g in timed])
            wins = [list(g) for g in groups] + [list(a) + list(b) for a, b in zip(groups, groups[1:])]
            wins += [[i - 1, i, i + 1] for i in range(1, len(placed) - 1)]
            with mock.patch.object(game, "LESSON_FOLD", (placed, octs)):
                for w in wins:
                    got = game.fold_octs([placed[j] for j in w], w[0]) or [0] * len(w)
                    self.assertEqual(got, [octs[j] for j in w], f"{name} from note {w[0] + 1}")


class Breath(unittest.TestCase):
    """22.12.2026 ("after I press, the next sound jumps in at once, it is confusing"): in the ear step no sound starts
    less than HEAR_GAP_ASKED after an answer, and HEAR_GAP after a key or a higher/lower/same answer."""
    def test_no_sound_starts_right_on_an_answer(self):
        import random

        class Timed(FakeEngine):
            def __init__(s, keys):
                super().__init__(keys)
                s.ev, s.clock = [], 0.0

            def next_input(s, timeout, keys=True):
                r = super().next_input(timeout, keys)
                s.ev.append(("in", s.clock, r))
                return r

            def play(s, notes, **kw):
                s.ev.append(("play", s.clock, notes))
                s.clock += 0.5 * len(notes)
                return []

            def pause(s, sec):
                s.clock += sec

        rnd = random.Random(3)
        with mock.patch.object(game, "IS_DEVICE", True), mock.patch.object(game.time, "sleep", lambda s: None):
            for level in ("intermediate", "advanced"):
                for _ in range(60):
                    e = Timed([rnd.choice([60, 62, 64, 65, 67, "up", "down", "ok"]) for _ in range(60)])
                    e.ear, e.level = dict(game.EAR_DEFAULTS), level
                    try:
                        e.hear([60, 64, 62, 62, 65], None, "P")
                    except AssertionError:
                        pass                             # the script ran out: what came before is checked
                    last = None
                    for kind, t, what in e.ev:
                        if kind == "in":
                            last = (t, what)
                        elif last is not None:
                            least = game.HEAR_GAP_ASKED if last[1][0] == "btn" and last[1][1] in ("up", "ok") \
                                else game.HEAR_GAP
                            self.assertGreaterEqual(t - last[0], least - 1e-9, (level, last, what))
                            last = None


class Hold(unittest.TestCase):
    """22.12.2026: the anime teacher speaks; /lesson/hold makes the lesson's next sound wait for her, at most 5 s."""
    def test_a_sound_waits_for_the_hold(self):
        e = FakeEngine([])
        waited = []
        e.pause = lambda s: (waited.append(s), game.HOLD.update(until=0.0))
        game.hold_for(1.5)
        self.assertGreater(game.HOLD["until"], game.time.time() + 1.0)
        game.Engine.wait_hold(e)
        self.assertTrue(waited)
        game.HOLD["until"] = 0.0
        game.hold_for(60)
        self.assertLessEqual(game.HOLD["until"], game.time.time() + game.HOLD_MAX + 0.01)
        game.hold_for(float("nan"))
        game.HOLD["until"] = 0.0
