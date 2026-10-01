# The learning method

The lesson engine teaches a song the way many people who play by ear already practice: a short part of the song with the key numbers in front of them, then from memory, then with the numbers again, then from memory, until it stays. That works well for short parts and breaks down on long ones, because too much new material in one sitting does not stick. The engine keeps what works and fixes what breaks: it cuts every song into short parts, adds only a few new parts in each lesson, and brings each part back until it sticks. There is no clock: the player decides when the next lesson starts, even right after the last one.

The lessons teach the melody of a song.

## Key numbers

Every white key has a number, 1 being the leftmost white key of the keyboard. A black key is written as the white key on its left plus `#`, so `11#` is the black key right of white key 11. On a 61-key keyboard middle C is key 15. The lesson screen draws the whole keyboard with its numbers, and lights the key to play next.

The lessons use numbers because they need no music reading, and they map straight onto the keyboard. Stickers with numbers on the white keys help a lot in the first weeks.

The browser lesson can choose numbers (`1`, `15#`), note names (`C4`, `C#4`), solfège (`Do`, `Do#`), computer-key labels, or no labels. The Pi's own piano display supports only numbers, note names, solfège, or no labels; computer-key labels are browser-only because the Pi's buttons are piano keys, not computer keys. If the profile is set to computer-key labels, the Pi falls back to numbers. In the numbered round it shows the selected piano labels and note colors; in **Keys lit** it hides labels and colors and lights only the next key; **From memory** removes those hints entirely. Key numbers always count from the first white key of the full configured keyboard range, not from the left edge of whichever octave the Pi is showing.

## A lesson

A session starts from the lesson screen at `http://<machine>:8099`, from `/lesson ode_to_joy` in Telegram, or from `armonico lesson start ode_to_joy` on the machine. The song is split where the music breathes, mostly into parts of 4 to 8 notes: a part ends at a rest once it has 4 notes, a part longer than 8 is cut again at its own longest rest, and a tail of 1 to 3 notes joins the part before it as long as the two stay within 10 notes. So a part can have up to 10 notes, and a tail that cannot join stays shorter than 4. A song with no timing at all is cut every 4 notes, its last few joining the part before them. A session has three stages:

1. **The run that opens a lesson.** The last 3 parts learned, in one go, in the order of the song and on your own. It starts further back when an older part is not steady yet or is starting to fade, so no part is left without its count. This run comes first, when those parts were last played a day or a week ago and nothing has warmed them up, and it is the one that is measured. Up to two parts that slipped are practiced right after it, with the numbers back on. A song with no parts learned yet skips this stage.
2. **New parts.** As many as the chosen pace allows today (see below), each in two steps:
   - **Played to you, then with help:** the keyboard plays the part first, after a count-in, and then it is the player's turn with the numbers, colors and suggested fingers on the screen.
   - **From memory, with the part before:** nothing on the screen but the position, and the round starts from the part before, so the new part is joined to the song in the same round and the song grows as one line.
   - A slip from memory goes back one step. The part is done when the round from memory comes out clean.
   - On the Armonico Pi the steps are by ear instead, in four rounds from the easiest: watch and listen, the key leads, by ear and from memory, and the two parts are joined in a round of their own after them. Where a new part starts follows the level (below), and a part known before that slipped starts from later rounds. They are described in [armonico-pi.md](armonico-pi.md), under Lessons on the device.
   - How much help a new part gets follows **Help** in the lesson screen's settings: a lot of help is the demo with the numbers, then from memory; some help starts with only the key lit, with no demo; no help plays it from memory from the start. Auto follows the player's level (below). Before each round there are 4 clicks, and a second's pause after the opening run; these are fixed. The Armonico Pi has no clicks unless they are chosen on its own screen. Help belongs to the profile, like the pace.
3. **The run at the end.** The whole song so far with today's part in it, on your own and then with the band. It comes minutes after practicing those same notes, so it shows how the lesson went and does not move a part's count. Up to two parts that slipped in it are practiced right after. 

When the MIDI file has other parts besides the melody, they play along as a band, on the piano. A file with the melody alone, like the 11 traditional tunes among the included songs, has no band, so the run at the end is a single run. The band follows the player: it waits on a hesitation, speeds up and slows down with the player's pace, and plays as loud as the keys are pressed. It never starts on its own and comes in with the first key of a run. Whatever the file plays before its melody track begins (a verse, an introduction) is left out, and only the instrument settings are kept.

Two small additions sit around these stages without changing them:

- **A tricky step, alone.** When the step between two notes keeps going wrong, the part that holds it starts with a short drill of just that step: the note before, the note itself and the one after it, with the numbers and then once from memory. The drill is named by the two notes of the step, for example "Part 2: practicing the move between note 3 and note 4". At most 3 such drills in a lesson.
- **A good place to stop.** When the mistakes of the last rounds clearly rise above those at the start of the lesson, the screen says once, right after a part that went well: *Good place to stop: end on this one*. The lesson goes on until the player stops it, but from then on it takes no more new parts and goes a step slower.

When the song is fully learned and steady, a session is the two runs and whatever slips in them. Progress is saved after every part, so a stopped lesson loses nothing. A run that was stopped in the middle only judges the parts it reached.

### One more try before the hint

A wrong key does not show the answer at once. The player gets one more try, because finding the key from memory is itself what makes it stick. Only a second wrong key, or being stuck, shows the expected key, and only that one.

Help is never withheld altogether, at any stage. In a run there is no extra try: after a few seconds of silence the next note is named by itself. Sitting stuck in front of a note that will not come teaches nothing, so the note is always named in the end. A note that had to be named counts as a note that was not remembered, the same as a wrong key, so its part is practiced again and its count starts over.

### When a part comes back

There are no waiting times and no daily limit, and there is no separate test of a part on its own. A melody is remembered forward, from its beginning, so a part is measured where it is played: inside the full run, in order, from the first note of the song.

- Every part keeps a count of clean showings in a row, and it counts as **steady** at **3**. The lesson a part was learned in gives it the first, so a new part needs two more, each one a clean **run that opens a lesson**.
- A part that slipped in an opening run is practiced again and its count starts over from 0, so from there it takes three clean opening runs.
- The run at the end of the lesson is measured and shown, but does not change any count. A part played right after practicing it says little about tomorrow, and counting it would settle parts too early.

This also settles a song in the order it is learned. The beginning is played in every single run and steadies first, the middle follows, and the newest parts, which are played least, get the most practice.

The screen shows each part as **settling** while its count is under 3, and as **steady** once it reaches it. Parts from different songs are never mixed.

### Pace, tempo and the score

- **Pace:** Relaxed (1 new part in each lesson, demo from 50%), Steady (2, from 60%) or Fast (3, from 75%). Chosen on the lesson screen.
- **Tempo adapts to you:** on by default. The demo starts at the pace's speed. Two slips in a row slow it down a step, and a part played clean at the first try speeds up a step next time. Each part remembers how far it moved from the pace's speed, so changing the pace moves every part with it, and the full run plays at the middle one. The speed slider is hidden while the tempo adapts.
- **Fixed speed:** with the adapting tempo off, the slider sets one demo speed for everything. Choosing a pace moves the slider to that pace's speed, and the slider can fine-tune it from there.
- **The full run is scored** in four numbers: right notes, rhythm (the gaps between notes compared with the song, after taking out the player's overall tempo, so playing the whole song slower is fine), hesitations (a gap more than twice as long as it should be) and wrong keys.

### Why a few parts in each lesson

A few new parts at a time keeps each lesson short and focused. There is no daily cap: more lessons in a row bring more parts, and the full run at the end of each one brings back everything learned so far. New motor memory is still consolidated during sleep, so parts learned in a long sitting tend to need a few more lessons before the opening run finds them steady.

### Why colors, when a real piano has none

The lesson screen gives every note its own color, the same in every octave, so every C is the same red. While a part is new, colors and numbers make each key easy to find at a glance, so the attention stays on the music, much as a teacher points at the keys in a first lesson. A real piano has neither, so the rounds from memory take both away together. What remains is where the key is on the piano. Studies of color-coded notation found that learners who only ever practiced with colors came to rely on them, and the rounds without colors are what prevents that. The screen also offers a Simple mode with a single color for every key.

## What the lessons learn about the player

A few small models, from before the time of AI, follow the player from lesson to lesson (`lessons/piano_learner.py`). Each is a few lines of arithmetic that runs on a Raspberry Pi, and none changes its mind after one lesson: every piece of evidence moves it a little, so one bad day does not undo a good week.

| Model | What it keeps | What it decides |
|---|---|---|
| Memory, for every part | A stability (the days until the chance of remembering the part falls to 90%) and a difficulty from 1 to 10. Each showing in the opening run gets a grade: again (a note named or skipped, or the part needed help), hard (a hesitation, or two wrong keys or more found again), good (clean, or one wrong key found again) or easy (clean and even). One wrong key found again counts as a slipped finger and goes to the step drills. Good grows the stability, more the longer the part went unplayed; hard a little, easy a lot, again shrinks it. Showings within half a day of the day's first one move it by a bounded factor, so a slip in a second lesson the same day does not erase weeks. A new part starts more stable when it was learned at the first try, and less for every note the gold key had to show. The curves are FSRS-4.5 ([open-spaced-repetition](https://github.com/open-spaced-repetition/awesome-fsrs/wiki/The-Algorithm), MIT license) with its default weights; the same-day rule, the start and the grades are Armonico's own | Which slipped parts are practiced first: the ones memory holds least firmly. Which older parts join the opening run: those starting to fade. How many new parts a lesson brings: one fewer while two or more parts are fading, one more when every part has been stable for 3 days or more |
| The player's own forgetting curve | Every graded showing. From 60 of them (same-day ones do not count), the two weights for how much a part grows and falls are fitted to the player over the older showings, pulled toward the defaults while the history is short; the fall weight moves only after 15 forgotten showings. The latest fifth judges the result | A curve fitted to this player, kept only when it predicts the latest showings at least 1% better than the curve in use and the defaults. Tried at most once a day, each weight moving at most 2 small steps |
| Skills | For black keys, leaps, long parts, rhythm, playing from memory and fluency, the chance the skill is already the player's own ([Bayesian Knowledge Tracing](https://en.wikipedia.org/wiki/Bayesian_knowledge_tracing)). Each part needs some of them, read from its notes, and moves them once a lesson, on its first attempt. An unused skill drifts back halfway in 90 days. Fluency moves with hesitations: a right note after a pause more than twice the player's usual gap. The pause into a part's first note does not count | A part with weak skills starts as a harder part in the memory model. The weakest skill shows in the lesson summary and on the progress page |
| Pace, for every song | The speed the player holds in the full runs, ignoring stops on wrong keys, smoothed with a damped trend (Holt's method) | The speed the next lesson's runs start at. A part's own speed goes up a step after two clean first tries in a row, and down after two failed rounds |
| Steps between two notes | Every wrong key or named note counts against the step into it, and a right note after a hesitation counts half, by its place and by its two notes, so the same step in another song is recognized too. An error weighs half as much a week later, and a drill that went right takes half of it away | Which parts start with a drill of their tricky step alone: one whose step went wrong about twice lately. Several parts' steps are drilled one of each in turn, then the parts, since mixed steps are kept longer |
| Fatigue, within a lesson | Whether each round had a mistake | The suggestion to stop on a success, when the last third of the rounds (8 at least) went wrong at least half the time and clearly more than the first third (a one-sided Fisher test, under 2% by chance), looked at every 3 rounds. After it, no more new parts that lesson, and the rest a step slower |

The parts' count of clean showings, and when a part counts as steady, stay as described above: the grades move only the memory model, never the count. What the models learned is kept in the profile's `learner.json` and its progress, and goes with the backup.

## Hands and fingers

For every note the engine calculates which hand and which finger plays it, keeping hand movement to a minimum. Each hand rests on five white keys, one finger per key, the same way fingers rest on the home row of a computer keyboard. The screen shows the finger under every number (`R3` is the right hand's middle finger), and the lesson's first message says where to place both hands.

## Keys during a lesson

Every key of the keyboard belongs to the song: none is held back for controlling the lesson. A lesson ends with the stop button on the screen, `/lessonstop` in Telegram or `armonico lesson stop`. The stop key (or the pedal, if it was chosen as the stop) still stops the alarm, which always wins over a lesson. Shortcuts are paused while a lesson runs, so practicing never triggers the house by accident.

## Levels

The method stays the same at every level. What changes is the material:

Every song gets a level from its own melody: its length, its range, how many leaps and black keys it has, how far its note lengths spread and how fast its notes come. Each adds its share of what a beginner's song stays under, so a long but simple song and a short one with leaps can land on the same level. The level shows on the song cards, on the lesson screen and on the device.

The player's level is **Help** in the settings (a lot of help, some help, no help), or **Auto**: then it follows the skills of memory, fluency, leaps and black keys, and stays at a lot of help for the first 5 lessons. With no song in progress, the song suggested for today is one at the player's level. On the Armonico Pi the same setting is called **How much help**, and it also sets where a new part starts:

| Level | Songs | A new part on the Armonico Pi | A part that slipped | How to use it |
|---|---|---|---|---|
| Beginner | Short, familiar tunes: the 11 traditional tunes that are included (Twinkle, Twinkle, Frère Jacques and the rest) and Ode to Joy, or any saved shortcut | Watch and listen, the key leads, by ear, from memory | The key leads, by ear, from memory | The finger numbers on the screen matter more than speed |
| Intermediate | Full pieces such as Minuet in G, Für Elise and Rondo alla turca, and songs downloaded with `/getmidi`, with their accompaniment | The key leads, by ear, from memory | By ear, from memory | The run with the band becomes the main goal, and a score above 90% is a fair mark of a learned song |
| Advanced | Longer and faster pieces | By ear, and every move asked by how much too (a step, a skip or a leap), from memory | From memory | `/lesson <song> reset` to learn a known song again from memory only, which shows which parts were learned and which were only recognized |

The rounds have no switches of their own: the level picks them, and every round is there to fall back on. The helps inside them (the first key lit, higher or lower, the gold key after 2 misses) follow the level too ([armonico-pi.md](armonico-pi.md#lessons-on-the-device)).

## Songs

Any MIDI file in the songs folder can be a lesson.

**One piano.** Every song is a piano arrangement. A file with other instruments (strings, brass, a band) is kept, and when it is added, or first read after an update, each instrument is moved to the grand piano in the file itself and the drums are taken out, so the melody, the band, a song played and the alarm all sound as a piano.

**Finding the melody.** The engine picks the melody track by itself, from the notes: the tune is high, one note at a time, and moves mostly by steps, so a held pad or a bass line loses to it even when the file names its tracks wrong or not at all. A name such as Melody or Bass, or a bass or pad instrument, only tips the choice a little. Tracks of a few notes only are left out. When one track holds the whole band on its channels, the tune's channel is picked the same way and read alone. The song then moves to the key with the fewest black keys that fits the keyboard, and the other tracks stay as the band.

**Tune and accompaniment in one track.** When they share a track, as both hands do in most solo piano files, the tune is told apart note by note:

- Of notes struck together, the highest is kept.
- A lower note struck under a tune note that is still held is the other hand.
- A single note an octave or more below the tune, that the next notes leave again, is a bass note in a gap of the tune.
- The top of a chord of different notes that dips well under the tune before and after it, no longer than the tune's usual note, is the other hand's chord.
- A dip held long is the tune's own phrase end, and a single note that dips is the tune's own.

**Wider than the keyboard.** Such a melody is not refused: each part keeps its own notes and moves as a whole by an octave to fit, so the tune itself does not change inside a part.

**Shortcuts.** A shortcut with the same name as a MIDI file takes its notes from the shortcut, and its rhythm and band from the file.

`/getmidi <name>` searches free archives (the Mutopia Project and Wikimedia Commons, see [sources.md](sources.md)), and `/getmidi <number>` downloads one of the results into the songs folder, with its credit. The lesson screen has the same search. `/lessons` lists every song and how far each one got. In the terminal these are `armonico getmidi` and `armonico lesson list`.
