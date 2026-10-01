# Armonico Pi: performance

How the device's speed is measured, what the last load test on a Pi 4 showed, and what is still open.

The device is made for a Pi 4 or newer. A board with 1 GB of memory, such as a Pi 3, is not recommended.

## How it is measured

The load test runs the device as a person would, for a set time, and writes a report:

```
sudo armonico Soak10 start 1h --no-telegram
```

Lengths: 15m, 30m, 1h, 2h, 4h, 8h and so on. Without `--no-telegram` it also sends commands through the Telegram bot. `--no-alarm`, `--no-rec` and `--no-live` leave out the alarm, the screen recording and the live view. `sudo armonico Soak10 status` shows how it goes and `stop` ends it with a report. On the screen it is in Settings › System › Device test › Load test, a card that is hidden until the Armonico logo in About is touched 7 times in a row. It restarts the Pi before and after. The first round goes through every kind of phase once (playing, a song, browsing, the rest screen, the rest video, a lesson, the game, the alarm, a screen recording, the live view, the network services together, and Home Assistant and Telegram when they are on), each for its share of the time, so even 1 hour covers all of them. After that the phases are drawn at random. The report is `report.html` with its CSV files, in one ZIP. Its first line gives the version and a short code made from the program files, which tells two builds of one version apart.

What each file holds:

| File | What is in it |
|---|---|
| `verdicts.json` | The rows of the report: green, yellow or red, with the numbers |
| `frames.csv` | Once a minute: frames a second, drawing and flip time, the screen drawn (`view`), the theme, the share of frames at the idle rate of a still page, the rest video's frames a second as they came from the decoder and as they were shown, how many frames came on time, the share drawn at the steady 20 (`steady`), the time from a key to the frame that shows it, and which way the canvas drew that minute (`fast`) whether the sampler ran (`sampler`), and what the screen keeps in memory in MB: `kept_pictures_mb`, `kept_balcony_mb` (her drawings) and `kept_other_mb` |
| `profile.csv` | Once a minute, the same minute as the frames line and marked with the same way of drawing: where the screen program's time went (see below) |
| `system.csv`, `procs.csv`, `threads.csv`, `top.csv` | Processor, memory, temperature and clock, per program and per thread |
| `stages.csv` | Once a minute: the milliseconds a frame spends in each part, and the canvas's time by the line that asked for it |
| `latency.csv`, `to_sound.json` | The time from a touch to the bridge, and from a press to its sound |
| `lost.csv` | Each press the bridge never reported: when it was pressed, and the key |
| `ha_keys.csv`, `remote.csv` | Keys seen by Home Assistant, and the answers of Home Assistant and Telegram |
| `net.csv`, `net_api.csv`, `live.csv` | The broker's round trip, ping and Wi-Fi; the answers of the lesson screen and the searches; the live view's pictures |
| `power.csv` | An estimate of the power used, from a model, not a measurement |
| `actions.csv`, `mqtt.csv`, `writes.csv`, `journal_volume.csv` | What the test did and when; messages a minute by topic; writes to the SD card by program; journal lines by service |
| `slow.csv`, `journal.json` | Throttling, sound stutters (in total, by stream and by phase), restarts, journal warnings |
| `pressure.csv` | The programs holding the most memory when memory was short |

### The frames line

The screen writes one line a minute to its log:

```
Frames: 24.0 a second, drawing 33.0 ms, flip 7.5 ms (free, anime, 800x480, on time 52% late 46% very late 2%)
```

The screen waits for its refresh (60 Hz) before it shows a frame. So a frame stays on screen for 2 refreshes (33 ms, 30 frames a second) or 3 (50 ms, 20 a second), never anything in between. "On time" is the share shown after 2, "late" after 3, "very late" after more. While the rest video plays, frames are timed against the video's own rate. Drawing plus flip has to stay under about 31 ms for every frame to be on time. Above that, frames alternate between 33 and 50 ms, which the eye sees as a stutter. So 24 a second looks worse than a steady 20.

A still list or settings page that nobody touches is drawn only 8 times a second. Those minutes show "idle" and are not counted in the frame rate.

### The comparison in the same test

So that one test answers whether a change helped, the screen draws every other minute of the load test without its quicker ways of drawing (`Canvas.FAST`: the stamps, the blended strips, the squares drawn together). The pixels are the same either way, only the time differs. The report's row "the quick drawing against the plain one" gives, for each screen, the drawing time and the on-time share both ways. The plain minutes are left out of every other row. One minute in five also runs without the sampler, and the row "what the sampling costs" shows the difference. `--no-ab` turns the comparison off.

### From a key to the screen

Each key's message from the bridge carries the moment it came. The screen measures from it to the frame that shows the key, and writes the median and the 95th percentile in its minute line (`key to screen 41 ms 95% 77 ms`). The report flags more than 80 ms. A screen with keys in fewer than 5 minutes is marked and does not set the color of the row, unless every screen is like that.

### The parts of a frame

The sampler below sees the program only between its steps, and calls that let other threads run (the file
lookups, the blits, the flip) are seen more often than calls that do not (the polygon fills), so its shares are
rough. The exact times come from the same minutes' `Stages:` line: the milliseconds a frame spends in each part
(the backdrop or the rest screen's layer, the view, the overlays, the test's own strip, the last touches such as the
night darkening, the input and messages as `tick`, and the flip), and the canvas's time by the screen's line that
asked for it. The report's row "parts of the frame" and `stages.csv` hold them.

### A steady 20 instead of a stutter

The screen waits for its 60 Hz refresh, so a frame lasts 33 ms (30 a second) or 50 ms (20 a second). A screen
whose drawing takes a little over 31 ms alternates the two, which is the stutter people see. When the median
drawing time of the last 15 frames is over 28 ms, the loop goes to a steady 20 a second (`PACE_FPS` in
`device/ui/app.py`) and returns to 30 when it falls under 22 ms. The frames line shows `steady 20` and its share of
the minute; "on time" then means 3 refreshes. A Pi 4 draws in 8 to 18 ms, so it stays at 30. If it did go down,
the report's frame rate row says for how many minutes, and `frames.csv` has the share (`steady`).

### The profile line

While the load test runs, the screen samples its own main thread 100 times a second (`device/ui/sampler.py`) and writes once a minute:

```
Profile: free, 4668 samples, wait 1%; self: canvas.py:_polys:357 52%, ...; total: ...; via: views_main.py:view_free:835 40%, ...
```

- `wait`: the share of time the loop had nothing to do. Near 0 means the screen is using all of its time.
- `self`: the innermost lines. A C call (a fill, a blit, the flip) shows as the line that called it.
- `total`: every function on the way, so `app.py:draw 73%` is the whole drawing.
- `via`: for time spent in the canvas, the screen's own line that asked for it, so a slow shape can be traced to the view that draws it.

When no load test runs, the sampler is off and no thread runs.

## Test log

All tests were run on a 5" DSI screen (PiTFT50, 800x480).

| Date | Build | Device | Length | Conditions |
|---|---|---|---|---|
| 25.12.2026 | Not recorded (version 1.0) | Pi 4 8 GB | 8 h | Broker on the Pi, Home Assistant, Telegram commands and the alarm not tested, 5 GHz Wi-Fi at -37 dBm |
| 24.12.2026 | Not recorded (version 1.0) | Pi 4 8 GB | 8 h | Broker on the Pi, Home Assistant, Telegram and the alarm not tested, Wi-Fi at -40 dBm |
| 16.11.2026 | 162 | Pi 4 8 GB | 8 h | Broker on the Pi, Home Assistant not tested, 5 GHz Wi-Fi, closed printed case |

### 25.12.2026, 8 hours

| Measured | Result |
|---|---|
| Frames a second | Median 30. Free play 30, the game 30, a lesson 29, songs 26 |
| Drawing time | Median 8 ms; a lesson 16 ms |
| Rest video | 29.4 of 30 shown |
| From a touch to the bridge | Median 4 ms, 95% 7 ms (46 ms in the test before) |
| From a press to its sound | Median 16 ms, 95% 21 ms, at most 22 ms (2,000 presses) |
| Presses lost on the way to the bridge | 5 of 31,533 |
| Processor and memory | 22% on average, 50% at most; at most 867 MB used |
| Temperature and power supply | Peak 58°, no throttling (0x0) |
| Sound stutters, restarts, broker drops | None |
| Lessons | 13 of 13 started and went on |

The screen program's memory was 437 MB in the fourth hour and 448 MB in the eighth, with its peak in the fourth.

One lesson ran at 22 frames a second for most of its length. A whole-screen drawing of the girl that had once been blended stayed on SDL's blend, and every later copy of it took many times longer than a plain one (`alpha_back` in `device/ui/anime.py`). Fixed after the test, and not measured on a device yet. The lost presses had a cause in the bridge: it waits half a second at a time for the next key, and a key whose line was just coming as the wait ended was read in two halves and dropped (`read_key_line` in `bridge/piano_bridge.sh`). Fixed as well; 20,600 presses timed to that moment all came through. The report now also writes when each lost press was made (`lost.csv`), the minutes at the steady 20, and a short name of the installed code, since the version stays 1.0 between builds.

### 24.12.2026, 8 hours

| Measured | Result |
|---|---|
| Frames a second | Median 30. Free play 30, the game 30, a lesson 29, songs 27, the anime episode 23 |
| Drawing time | Median 8 ms; a lesson 15 ms |
| Rest video | 29.4 of 30 shown |
| From a press to its sound | Median 16 ms, 95% 21 ms, at most 22 ms (2,000 presses) |
| From a press to the screen | Median 24 to 35 ms by screen |
| Presses lost on the way to the bridge | 3 of 24,558 |
| Processor and memory | 23% on average, 53% at most; at most 842 MB used |
| Temperature and power supply | Peak 58°, no throttling (0x0) |
| Sound stutters, restarts, broker drops | None |
| Lessons | 21 of 21 started and went on |

Two things came out of it and were changed in the program afterwards. 95% of the touches took up to 46 ms to reach the bridge, because small messages were held back on their way: they now go at once. The screen program's memory grew by 13 MB an hour: its stored text got a limit, and the report now counts what the screen keeps by kind. The test of 25.12.2026 shows both.

### 16.11.2026, 8 hours

Clean. 30 frames a second on every screen (drawing 13 to 16 ms); the rest video 29.8 of 30. No sound stutters, no throttling (0x0), peak 56°. The songs list is its heaviest screen (drawing about 23 ms).

## Open

- See-through bars across the whole width (the buttons and the header) are about 10% of a frame on the play screen.
- Two Armonico Pi devices on one broker share the same topics (`pianoDevice/`). Left for later.

