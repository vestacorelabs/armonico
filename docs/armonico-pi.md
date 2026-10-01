# Armonico Pi

<p align="center">
  <img src="images/armonico-pi-front.jpg" alt="Armonico Pi: a house-shaped case with a touch screen, 4 buttons and 13 keys" width="75%">
</p>

Armonico Pi is a small keyboard of its own: a Raspberry Pi 4 in a printed case with 13 keys (8 white and 5 black, from C up to the high C), 4 buttons and the 5" BIGTREETECH Pi TFT50 screen on DSI. Its sound goes out on the headphone jack, with a USB sound device or Bluetooth beside it. It is powered over PoE through a PoE HAT, or over USB-C. It runs all of Armonico, so lessons, songs and shortcuts work on it as on any keyboard.

The case, the touch and the layout of every screen are built and tested for the PiTFT50. HDMI is not supported: with the PiTFT50 connected, HDMI screens and HDMI sound are off, and two screens at once are not supported either.

## What it needs

| Part | Details |
|---|---|
| Computer | Raspberry Pi 4 or newer. A Pi 3 is not recommended (see [On a Pi older than the Pi 4](#on-a-pi-older-than-the-pi-4)). A Pi 5 has not been tested with the device yet, and the printed body fits a Pi 4. Tested on a Pi 4 with 8 GB. 2 GB should be enough: the 8-hour test of 25.12.2026 used at most 867 MB. A board with 1 GB is not recommended |
| Screen | BIGTREETECH Pi TFT50, 5", on the DSI port |
| Keys and buttons | 13 key switches (8 white, 5 black), 4 buttons and a power button, wired straight to the GPIO header with 13 two-pin cables, as in [Wiring](#wiring) |
| Case | Printed, made for a Pi 4 |
| Power | PoE through a PoE HAT, or USB-C |
| Sound | Speakers or headphones on the headphone jack, a USB sound device, or Bluetooth |
| Storage | A microSD card with Raspberry Pi OS Lite |
| Network | A network cable or Wi-Fi. Needed for the install; after it the device also works offline on the Local broker (see [Away from the broker](#away-from-the-broker)) |

### The parts

<p align="center">
  <img src="images/armonico-pi-parts.jpg" alt="The parts of Armonico Pi pulled apart: the keys and switches, the body, the screen, the Raspberry Pi and the lid" width="75%">
</p>

The lid closes the back with 4 screws. The one shown below has a hole for a USB-C cable; with a PoE HAT, a closed lid is used.

<p align="center">
  <img src="images/armonico-pi-back.jpg" alt="The back of Armonico Pi with the lid on" width="60%">
</p>

The Raspberry Pi model in the pictures of the parts and of the wiring is by integrated-circuit ([FreeCAD library](https://github.com/FreeCAD/FreeCAD-library), [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/)). The screen model is by BIGTREETECH.

## Wiring

The switches are wired straight to the Pi's 40-pin header (or to the pass-through header of a PoE HAT) with 13 two-pin cables, each on two neighboring pins. A switch has two legs and no direction: one leg takes its GPIO, the other ground. The pull-up is inside the Pi, so there are no resistors.

<p align="center">
  <img src="images/armonico-pi-inside.jpg" alt="Armonico Pi from behind with the lid off: the back of the screen, and the places of the switches under it" width="60%">
</p>

| Cable | Pi pins | Connected |
|---|---|---|
| 1 | 5, 6 | Power button (GPIO 3), ground |
| 2 | 9, 10 | Ground, C (GPIO 15) |
| 3 | 13, 14 | D (GPIO 27), ground |
| 4 | 19, 20 | E (GPIO 10), ground |
| 5 | 25, 26 | Ground, F (GPIO 7) |
| 6 | 29, 30 | G (GPIO 5), ground |
| 7 | 33, 34 | A (GPIO 13), ground |
| 8 | 39, 40 | Ground, F# (GPIO 21) |
| 9 | 11, 12 | B (GPIO 17), high C (GPIO 18) |
| 10 | 16, 18 (lengthwise) | C# (GPIO 23), D# (GPIO 24) |
| 11 | 21, 22 | A# (GPIO 9), G# (GPIO 25) |
| 12 | 23, 24 | ☰ (GPIO 11), ▼ (GPIO 8) |
| 13 | 31, 32 | ▲ (GPIO 6), ✓ (GPIO 12) |

<p align="center">
  <img src="images/armonico-pi-wiring.jpg" alt="The 13 cables on the Raspberry Pi header, red for signal and black for ground, with the number and the switch of every pin" width="90%">
</p>

The Pi has 8 ground pins, all the same ground. The power button and the six white keys from C to A have one each. The last one, pin 39, is shared by the other 11 switches: each has a black wire of its own from its ground leg, and all 11 meet the black wire of pin 39 in one crimp sleeve. The picture shows only these ground wires.

<p align="center">
  <img src="images/armonico-pi-ground.jpg" alt="The case from behind: the ground wires of the 11 switches run as one bundle and meet the wire from pin 39 in one sleeve" width="75%">
</p>

A closed crimping tool comes off only over a free wire end, so the order matters:

1. On cables 9 to 13 both wires are signals. Take their contacts out of the connector housing before crimping.
2. Crimp the signal wire and the ground wire to the two legs of each switch, with their other ends free.
3. Put the signal contacts back into the housings, as in the table.
4. Strip 1 cm of the 11 ground wires and of the wire from pin 39, lay all 12 side by side, pointing the same way, and crimp them in one sleeve. The tool slides off over the tip.
5. Pull each wire gently, then insulate the sleeve.

With 22 AWG wire, the 12 wires take a 6 mm² sleeve. With 4 mm² sleeves, use two: strip 3 cm of the wire from pin 39 and crimp 6 switches next to its insulation, then the other 5 after them.

Before powering on, check with a multimeter on continuity: pin 39 beeps with the ground leg of each of the 11 switches, and with a switch's GPIO pin only while the switch is pressed.

Pins 1, 2, 4 and 17 (power), 7 (GPIO 4, kept free for a HAT's own power button), 15 and 27 and 28 (HAT ID) are not used. Pin 17 is 3.3 V: a switch on it shorts the supply on every press.

The key C is on GPIO 15, the serial port's receive pin, so the serial port stays off; the install turns `enable_uart=1` off if it is there. GPIO 7 to 11 are SPI pins, so SPI stays off.

Another wiring is set in `config.env` with `DEVICE_KEY_PINS` (13 GPIO numbers, chromatic from C to the high C; the default is `15,23,27,24,10,7,21,5,25,13,9,17,18`), and `DEVICE_BUTTON_PINS` (`menu:11,down:8,up:6,ok:12`).

On the device itself the keys' service, the screen and the lesson engine also talk directly, on 127.0.0.1 only: UDP 47130 (`DEVICE_TOUCH_PORT`, to the keys' service) and 47131 (`DEVICE_EVENT_PORT`, to the screen). The presses, the buttons, the power button and the screen's settings for the keys go both there and through the broker, and each is taken once, so the device works by itself with the broker away.

A key that does nothing: `sudo bash /opt/armonico/device/tools/gpio_watch.sh`, then press each key and button once. It shows, for 30 seconds, whether the pin's level changes and whether the keys' service sent the press on.

## Install

1. Put Raspberry Pi OS Lite on the microSD card, for example with Raspberry Pi Imager, with SSH turned on and a user of your own.
2. Start the Pi with the network cable plugged in, and connect to it over SSH.
3. Get Armonico and run the installer with `--device`, then restart:

```bash
git clone https://github.com/vestacorelabs/armonico.git
cd armonico
sudo ./install.sh --device
sudo reboot
```

The release zip from the [Releases](https://github.com/vestacorelabs/armonico/releases) page works the same way: unpack it and run the same two commands in its folder.

This installs everything the normal install does, and then the parts below. The keyboard is always `Armonico Pi` with 13 keys, so the setup does not ask for one. The machine is remembered as a device (`/etc/armonico/device`), so updates and `--reconfigure` keep all of this, and [Uninstall](#uninstall) takes it away again.

| Part | What it is |
|---|---|
| `armonico-device` | `device/armonico_pi.py`: reads the keys and the buttons on GPIO, plays the grand piano and the other 15 General MIDI voices and the drums from samples, and shows up in ALSA as the keyboard `Armonico Pi`. The setup lists it like a USB keyboard |
| `armonico-screen` | greetd, which logs the screen user in and runs `device/session.sh`: `device/screen.py` straight on KMS, on the DSI screen |
| `snd-virmidi` | A virtual MIDI device, `hw:7,0`, that only goes out: the lesson engine plays on it (`AMIDI_DEVICE` in `config.env`) and the device sounds it |
| PipeWire | The ALSA default: PipeWire, run as the service user's own, mixes every program into the headphone jack, a USB sound device, a Bluetooth one or any of them together (`device/pipewire`, see [Sound outputs](#sound-outputs)). The Pi's HDMI sound cards are left off. The installer writes no `/etc/asound.conf`; one written by someone else is kept, with a warning, since a `pcm.!default` in it skips PipeWire |
| `config.txt` | On a Pi 3 or 4, I2C on for the [Argon fan](#the-argon-fan), with the power button read by GPIO3's level; on a Pi 5, `dtoverlay=gpio-shutdown,gpio_pin=3` for the power button and I2C off. One restart applies it |
| `armonico-fan` | `device/fan.py`: the Argon Fan HAT's fan, enabled only while the Fan card in Settings › System controls it |
| `armonico-pi-report` | `device/report.sh`: everything about the screen, the sound and the power in one text, for a bug report |

The piano samples are the Salamander Grand recordings without loss (FLAC, `device/samples`), rendered once to one file per key, each moved by a semitone at most; the lesson screen's MP3s are used only for a note whose FLAC is missing. The other voices and the drums come from `device/samples/gm` (FluidR3_GM), and a note of theirs is made when first played.

### On a Pi older than the Pi 4

A Pi 3, or a Pi 4 with 1 GB of memory, is not recommended: 1 GB is too little for the device. The installer warns and installs anyway.

The load test (`armonico Soak10`) and what it measured are in [performance.md](performance.md).

### On a machine that is not a Pi

`--device` looks at what it runs on, and the first line of its device step says what it found:

| Found | How | The screen |
|---|---|---|
| A Raspberry Pi | `/proc/device-tree/model` says Raspberry Pi | Everything above, on the DSI screen at boot |
| A Linux machine with no desktop (a Lite or server install) | No `graphical.target` and no display manager | At boot, straight on the screen connected to the machine, as on the Pi. With none connected, it stops trying after a few attempts |
| A Linux machine with a desktop | `graphical.target` or a display manager | A window: `armonico screen` |
| A Linux container on Android (Droidspaces and the like) | `androidboot.` on the kernel's command line or in `/proc/bootconfig`, or `/dev/binder` | A window: `armonico screen` |

Away from a Pi there is no GPIO, no `config.txt`, no power button and no change to the boot. `ARMONICO_DEVICE_KIND=pi`, `android` or `linux` before `sudo ./install.sh --device` overrides what is found; the kind and the screen are kept in `/etc/armonico/device`.

**Opening the window.** `armonico screen`, without `sudo`, as the user who installed. It asks for that user's password once and opens an 800x480 window:

- On a desktop (a PC, a virtual machine, or the container's desktop over RDP or Termux:X11): open a terminal on that desktop and run it there.
- In a container on Android with no desktop: start the Termux:X11 app on the phone (the same way its desktop is usually started), then run `armonico screen` in the container over SSH or adb. With no display of its own, it uses the first one running (`:0`).

The sound goes through the service user's own PipeWire. On a desktop whose logged-in user's sound already holds the sound card, the device can stay silent.

## The first start

After the restart the setup opens on the device's own screen, and is done by touch:

1. **Language.** English or Hebrew.
2. **Wi-Fi.** Only when no network cable has an address. It can be skipped.
3. **Place.** The city, for the time zone, the sky and the weather.
4. **Time.**
5. **Connection.** Local broker (on the Pi, installed and tested right there) or External broker (one already on the home network). With the local broker, the next step installs and tests it. With an external one, the next 3 steps take the broker's login, Home Assistant and Telegram on the device, typed or pasted from a phone or a computer on the same network. The same is done from a terminal with `armonico connect` over SSH, which finds Home Assistant, makes the Mosquitto app and the piano's login, adds the sensors and automations, and sets up the Telegram bot, as the installer does.
6. **Look.**
7. **Ready.**

The sound starts on the headphone jack with nothing to choose; another output is chosen later in Settings › Sound.

Everything here can be changed later in Settings, and the setup can be opened again from System. The device is the keyboard, so the setup does not ask for or measure one. When it ends, the opening tour shows how the device is used (see [Using it](#using-it)).

## Using it

| Control | Rest, free play | Songs, settings | Lesson |
|---|---|---|---|
| Keys | Play, in the octave on the screen | Play | The lesson. The keys stay put for the whole lesson: key 1 is always C and the high C key is number 1 too. Each song is placed on the 13 keys first (see below), and a note that is still past them sounds at its own height on the key of its name, with an arrow in the corner |
| ☰ | Next screen, held: back to rest | Next screen | Held: leave the lesson |
| ▲ ▼ | Octave | Move, or the volume | |
| ✓ | Songs | Start a lesson, held: play the song. In settings: change the item | |

A bar of 4 touch buttons along the bottom of the screen does what the 4 buttons do, so the device works before any button is wired. **Settings › Look and screen › Interface size** sets the size from 80% to 150% (▲▼ while the card is open). The **Button bar** card beside it hides the bar: then on the rest screen, in free play, the game and a lesson the buttons show only for 5 seconds after a touch, while every other screen keeps them, since there they are the way to act. During a lesson the bar holds one button that leaves it. Over the idle video the bar is always hidden, so the subtitles stay clear, and a touch brings it up for 5 seconds. One touch on a song starts its lesson, and one on a setting changes it. A touch shorter than 25 ms is left out as noise and written to the log. A touch panel makes such touches when its supply sags.

Switching the broker (which restarts every service) and leaving a lesson ask first, with Yes and Cancel. ✓ or Yes goes on, any other button cancels, and the question stays until it is answered.

### The power button and the lock

| The power button | What happens |
|---|---|
| A press | Locks the screen: touches do nothing, the keys still play. With a question on the screen, it closes the question |
| Held 1.2 seconds | A menu: Turn off, Restart or Screen off, by touch or with ▼ ▲ and ✓. ☰ or a press closes it |
| Held 4 seconds | The device shuts down by itself |
| Held 1.5 seconds while locked | Opens the lock. A short press does nothing there |
| A press while the Pi is shut down | Starts it |

The lock also opens by holding the lock in the middle of the screen for the same 1.5 seconds, or by holding ☰. **Settings › System › Screen lock** sets a code; with one, the hold brings a number pad. The code is kept only as a salted hash.

### Lessons on the device

The general method is in [learning-method.md](learning-method.md). What is particular to the device:

**The height.** A song with only white keys moves as a whole to the height where most of it lands on the 13 keys, and stays on white keys. Ode to Joy and Twinkle start on C, so Ode starts 3 3 4 5. A song with black keys moves only by whole octaves, so its black keys stay black. If a part still goes past the keys, it moves an octave before it's played, so you never change octave yourself. The few notes left outside go on the key of the same name and still sound at the song's own height.

**The rounds.** Parts are learned by ear, in four rounds from the easiest:

| Round | What happens |
|---|---|
| Watch and listen | The part plays twice while its keys light up in turn, with their numbers, then you play it with each key lit in gold |
| The key leads | The part is played once, then each next key lights in gold and waits for you |
| By ear | No demo: you find the notes by listening (below) |
| From memory | The whole part in a row, a green dot per right note. A wrong one starts the part over, and after 3 of those it is played again |

**By ear.** The part is played once, then only its first note, unnamed, and you look for it on the keys. A wrong key is told too high or too low, the keys it cannot be are dimmed, and your key is played and then the right one; a second miss lights the right key in gold. For each next note, the note before it and the next one are played with their labels lit, and you answer ▲ higher, ▼ lower or ✓ the same. With no help (the advanced level) it also asks by how much: ▼ a step (the next note of the scale), ✓ a skip (over one note, C to E) or ▲ a leap (over two or more), and the notes on the way light in light blue and play. Then you find it on the keys, with the impossible side dimmed and the note before ringed in gold; ▲ plays it again and ✓ is a hint, the number of notes on the way, lit and played.

**Where a part starts** follows **How much help** in Settings › Playing › Lessons ([Levels](learning-method.md#levels)): automatic, a lot, some or none. A beginner's new part starts from watch and listen, an intermediate one from the key leads, an advanced one by ear. A part known before that slipped starts a round or two later. Every round stays there to fall back on.

**The helps** inside the ear step follow How much help too, per profile:

| Help | A lot or automatic | Some | None |
|---|---|---|---|
| The first key lit: by ear, the first note's key lights in gold after one miss instead of two | ✓ | | |
| Higher or lower: the too high or too low, and the dimmed keys, after a wrong key | ✓ | ✓ | |
| Gold key after 2 misses (without it, the fifth miss lights it all the same) | ✓ | ✓ | |

**Names on the keys** has a card of its own: 1 2 3, C D E, Do Re Mi or none, while a part is played to you.

**On the screen.** A line over the keys shows the part's rounds, the current one, and what it is for. Before a lesson a card shows the plan in up to 3 rows (review, the new part, all together) in place of Get ready; during the lesson they stay as small chips by the parts' dots, with a ✓ on each one done. The songs list shows each song's level.

**The order.** A lesson opens with one run on your own of the last 3 parts learned, from further back when an older part is not steady yet or is starting to fade. Each new part is then played from memory, and parts join into larger ones. It ends with everything, on your own and then with the band.

**The ghost run**, on by default, races the previous full run of the same song: a ring marks the key the last run had reached at that moment, and the end says how many keys ahead or behind this one finished. One run is kept for on your own and one with the band, in the profile's `ghosts.json`. `/lesson <song> reset` forgets them.

### The game and the duel

**The game.** ☰ goes from Free play to the game. A song's notes fall down the lane over their keys in the song's own time, and a note is played as it touches the top of its key. As in a lesson, the first note waits on the line until its key is played, and the band starts with it; a wrong key before it is only marked. From there the song does not wait.

- Each note says how close it was (perfect, good or almost) and, when not perfect, early or late. The window grows with the room around the note, so a slow song forgives more. A device key is judged by the time the device stamped as it went down.
- A note passed unplayed, or a wrong key, costs one of 5 lives, and 10 notes in a row win one back. With no lives left the song is over, and any key starts it again.
- A song plays to its end (a very long one to the end of a phrase), with the time shown from its first note.
- The tempo is chosen before a song with − + or ▼ ▲, 10% to 150% of the file's speed, and kept until changed.
- Notes sound at the song's own height and key. The lane shows them on the 13 keys, a note past them on the key of its name, and a chip gives the next note's octave.
- A file with an accompaniment plays it behind you at any tempo. The sustain pedal switches from the corner.
- The first song offered is one you started that is fading, or the one remembered least, or with none started the easiest. ‹ › pick another. Any key or ✓ starts, ✓ stops. The device's keys, the screen's keys and a USB keyboard all play.

**The duel.** The Duel chip in the corner, before a song, turns it on until it is turned off. The song is cut into short phrases at its breaths. The figure plays the first one, its notes falling in pink, on the sound chosen (the device, the USB keyboard or both) and as loud as the keys, and you answer with the next. Each pair is a round, won by whoever played more exactly; a wrong key in your phrase takes some off. Her hand is a little uneven and follows yours: a round you win makes her surer, one you lose less sure. No lives are lost. The end card shows who took more rounds and both accuracies. In the anime theme the figure is the girl; in the others it is Armonico.

### A USB MIDI keyboard

A USB MIDI keyboard is chosen in Settings › Playing › Keyboard and touch.

- **Heard from**, in Settings › Sound beside the output: **Automatic** (the default) plays the keyboard's own sound when it takes MIDI in, else the device's, so every note is heard in one place. Or **Device**, or **USB keyboard**. With **USB keyboard** chosen and the keyboard unplugged, the device stays silent until it is back, apart from the alarm, which always rings on the device.
- **Keyboard range** measures it: the lowest key, then the highest, and Save. A keyboard never measured is offered this each time it is plugged in. The lesson page in a browser then draws that keyboard beside the device's 13 keys while it is connected.
- A song too wide for the 13 keys (more than 12% of its steps would change to fit, as in Für Elise) is not a lesson or in the game. While a measured keyboard that takes it whole is connected, it is, on that keyboard's range with every step as written. A song you added stays in the list without it, with the reason, to listen to or delete.

### A Bluetooth MIDI keyboard

A keyboard that speaks BLE MIDI (an ESP32 one, for example) is connected from Settings › Sound › Output › Bluetooth, with or without pairing, and then plays like a USB keyboard. After it was away it is connected again by hand from the same page. The install asks BlueZ for a short connection interval, so its notes are not late.

### The stop key and the pedal

The alarm clock can also be set from the lesson screen in a browser, when that page runs on the device itself: on or off, the time to the minute, the days and the song. On any other machine that tile doesn't show.

The stop button sits on the alarm clock's page, in Settings › Language, place and time › Alarm clock: any of the 4 buttons or the first key (✓ by default). The lesson screen's settings, where the row shows only for the device, can also choose any of the 13 keys. Never the power button. With a USB keyboard, its key of the same name stops too. While the alarm rings or a song plays, it stops them and does not sound; the rest of the time it is an ordinary button or key.

The sustain pedal is a switch in the settings.

### The opening tour

After the setup finishes for the first time, the character chosen in the settings goes over the device in 7 short steps: it reaches out with a pen and loops around one part at a time while the rest of the screen is dimmed, with one line in a bubble. The steps go through the screens: the 4 buttons and ☰ on the rest screen, ▶ in Songs, the lit key of a lesson, the keys of free play, the card in Settings where the character is changed, and the character itself, which ends the tour when touched. ✓ or a touch on the bubble goes on, ☰ goes a step back. This first tour has no Skip. It waits while an alarm, a song or a lesson plays and goes on from the same step afterwards. The first time Songs, Free play and a lesson open, a one-line tip shows in a corner for 8 seconds, once each. Settings › System › Setup and tour › Opening tour shows the tour and the tips again, and that tour can be skipped.

### The keys and buttons test

The keys and buttons test (in Settings › System › Device test, and linked from the full check's summary) checks the soldering in one go: each of the 13 keys and the 4 buttons lights up with its GPIO number when pressed, every touch leaves a dot where the panel felt it, two touch buttons play a tone on the left or the right speaker alone, and a gold frame shows whether the whole picture is on the panel. The power button is not lit here: a press of it locks the screen, which shows that it works. ☰ held or Done leaves the test.

`armonico status` checks the rest: the services, the broker, the samples, the sound card and the jack's level, the lesson output, the keys on the sequencer, the display, `config.txt`, the power supply, and every song that cannot be a lesson, with the reason. The device publishes its buttons and octave on MQTT (`pianoDevice/device/button`, `pianoDevice/device/octave`), see [mqtt.md](mqtt.md).

## Full check

**Settings › System › Device test** has 3 ways in: the full check, the keys and buttons test, and a quick check of one area (sound, touch, keys and buttons, network, Bluetooth, screen, services). The full check and the quick check save the same report. Every screen of the window shows the CPU temperature in a corner, read every 5 seconds: green up to 60°C, gold to 70°C, red above. No screen moves on by itself; each waits for ✓, Next or Finish.

The check changes nothing on the device (no alarm, backup, message, setting or fix) unless Fix is touched in the summary. The only file it writes is its report.

It runs in 3 parts, and the measuring and any step can be skipped:

1. **21 automatic checks**, about a minute, a few at a time in the background. Each row fills in as its area ends, and the list stays on the screen until Next.
2. **The [30-second measuring](#the-30-second-measuring).** ✓ skips it.
3. **9 guided steps**, each skippable with ☰.

The automatic checks cover:

| Area | What is checked |
|---|---|
| Services and broker | Each service; `pianoDevice/status` online on the broker, not a stale offline; the lesson screen and its song list |
| Network | NetworkManager, the adapter, the radio, the signal; GitHub, Open-Meteo and the NASA feed with their response times (only with a network) |
| Clock | The time, and the time zone against the city |
| Power and heat | Under-voltage and slowdown now and since boot (`vcgencmd get_throttled`), the temperature |
| Memory | Memory and swap, and an Armonico process using too much |
| SD card | Free space, not read-only, no read or write errors in the kernel log |
| Sound | The output and its volume; the samples (the piano, the 15 other voices, the drums); MIDI and a USB keyboard |
| Keys | The GPIO pins as inputs, none read as pressed. Until each one is pressed in the check by hand, the row says so in gray |
| Display | The display, its fonts and `config.txt` |
| Data | Settings, progress, profiles and learner files as valid JSON (a damaged one by name); the last backup and the backups folder; the alarm song and the local stop path |
| Logs | Errors of each Armonico service in the last 24 hours, line by line |
| Telegram and updates | Whether a bot token is kept (the root action `telegram-kept` answers true or false, never the token); a newer version |

What cannot be read without root (the system and kernel logs, unless the screen's user is in `systemd-journal`) is marked as not checked, never as failed.

A thing that is only not there or not set up is written in gray, with no ✓ and no warning, and is not counted: no backup on the SD card, a Telegram bot not set up, no MIDI keyboard connected, keys not pressed yet.

The guided steps: the 4 corner circles in order (a touch on the wrong circle shows a turned panel), the 13 piano keys, the high C (30 seconds without a press counts as not responding), the 4 buttons under the screen, the power button (its shutdown question shows, and Yes shuts nothing down), a tone on each speaker alone, a short piano phrase at the current volume, one key of a USB keyboard when one is connected, and the brightness at 100, 75, 50 and 25%. A step that ends by itself keeps its result in green or red until Next. During the steps `pianoDevice/device/test` is `quiet`: keys are only named, play and send nothing, and holding the power button does not shut down. Leaving the screen turns test mode off and brings the brightness back. The volume is never changed.

**The summary** lists failures first, then warnings, each with one line of what to do and a Fix, a link to the keys and buttons test, or Details. A touch on a card opens what was found, what to do and the lines behind it: kernel errors and service log errors as written, or every service with its state, uptime, memory and restarts. **All results ›** lists every check, passed ones too. **Send via Telegram**, shown only while a bot token is kept, has root send a short fixed summary (counts and the failed and warning lines, addresses removed) to the device's chats, at most once every 10 seconds.

**The report** is an English text file in `/var/lib/armonico/device/checks/YYYY-MM-DD-HHMM.txt` (the last 10 are kept): the version, the date, every check with its result, detail and lines, and the answers to the guided steps. `armonico check` runs the automatic part in a terminal, and `sudo armonico check` also saves the same report.

The first start after an update offers the check in one line at the top of the rest screen, once per version. The problem line on the rest screen opens only the automatic part, for the areas the diagnosis reads, with the fixes in its summary.

### The 30-second measuring

Part 2 of the full check, and of `armonico check` on any Linux machine (`--quick` leaves it out). Its readings go into the same summary and report.

For each service (the Armonico units, mosquitto, PipeWire, WirePlumber, Bluetooth, NetworkManager): whether it runs, restarts since boot, memory, disk writes per hour, and CPU both since boot and over the 30 seconds. Besides that:

- **System resources:** CPU busy and idle, load against the number of cores, CPU clock now and at most, core voltage and GPU memory (`vcgencmd`), time waiting for the disk, the 3 busiest and 3 largest programs, zombie processes, memory and swap, temperature, throttling
- **System and boot:** the OS and kernel, NTP sync, each boot stage, the Armonico units and the slowest others
- **Audio:** dropouts since boot, the default output, PipeWire's buffer
- **Network and radios:** each network device in words, the Wi-Fi and Bluetooth radios, the signal
- **Storage:** the system and data partitions, disk writes, the SD card's own wear report where it gives one, the size of the data folder
- **Logs:** errors of the last 24 hours per unit, with the last line
- **History:** what the sampler kept (below)

A number that needs explaining has a short line saying what it means and when it is a problem. What a machine does not have is skipped. A reading outside the usual gets a card of its own in the summary.

#### History sampler

`armonico-sampler.timer` runs `device/deepcheck.py sample` every 5 minutes at the lowest priority. Readings are kept in `/run` (RAM) and rolled into one line per hour in `checks/history.json`, 7 days kept, so the report can show averages, peaks and busy hours. The timer is installed by `install.sh` for general and device installs.

## Settings

The settings open in 8 groups: Look and screen, Sound, Playing, Language, place and time, Network and links (with the broker, Home Assistant and Telegram behind it), Backup and restore, System, and About. The sections below cover the parts with the most behind them.

### Sound outputs

**Settings › Sound › Output** lists the USB sound devices plugged in (headphones, a sound card, a speaker) and the Bluetooth ones connected, each by its own name, to switch on or off. The headphone jack (AUX) is not in the list: it is on all the time, and every other output plays beside it. **No sound** silences everything, the jack included. The chosen outputs are a combine sink (`pactl load-module module-combine-sink`), made again at every start. A device plugged in or connected becomes an output at once. When a chosen device goes, the rest keep playing and the screen says it disconnected. A USB device keeps its own level (WirePlumber's), while the Pi's own outputs are set to full and the device's volume sets what is heard. No stream gets back a volume, a mute or an output from an earlier time (`node.stream.restore-props` and `node.stream.restore-target` are off in `device/pipewire/80-armonico-wireplumber.conf`). The setup has no sound step: the sound starts on the headphone jack, and the rest is chosen here.

### Bluetooth sound

**Settings › Sound › Output › Bluetooth** scans for headphones and speakers, pairs one (as a device with no screen and no keyboard, which is what they expect), trusts it so it reconnects by itself, and connects it. A connected device is one more output, playing beside the headphone jack and any USB device.

**A steady sound block.** A Bluetooth output plays with a fixed block of sound, since a change of block while it plays cuts it. PipeWire forgets that setting when it restarts, and a speaker that comes back by itself never went through the output page, so every 5 seconds the screen checks it and sets it again, and the log says so.

**Keeping it connected.**

- A speaker that does not reconnect by itself is connected again from the screen while it is in the sound choice, with a wait growing from 20 seconds to 2 minutes.
- A device shown as connected but with no PipeWire output (it connected before PipeWire, or PipeWire restarted) is asked for its sound profile without dropping the link. The screen looks every 30 seconds, asks at once in the first 5 minutes after boot and later after 2 silent looks, at most 3 times. Still silent, the screen turns the radio off and on, at most twice an hour, and says so.
- A device on its headset profile, or with its profile off, goes back to its best A2DP profile. One that dropped and came back between two looks is a new PipeWire node, and the mix is made again for it.

**A2DP only.** In `device/pipewire/80-armonico-wireplumber.conf`: no switch to the mono headset profile when a recording starts (`bluetooth.autoswitch-to-headset-profile = false`), the output stays open when idle (`session.suspend-timeout-seconds = 0`), and the headset profile is not offered at all (`bluez5.roles = [ a2dp_source ]`, `bluez5.hfphsp-backend = "none"`). The Pi's radio sends call audio on its own pins, not to the kernel, so a headset that opened its call link filled the kernel log with errors, and one that connected during a sound server restart came back on the call link only.

The Pi 4's one radio serves Wi-Fi and Bluetooth on 2.4 GHz, so a network cable is the quiet case. The full check's Sound area counts PipeWire dropouts on a Bluetooth output, reads the logs of bluetoothd and PipeWire, and says what helps: the cable, getting closer, or a USB Bluetooth adapter with `dtoverlay=disable-bt`. The installer adds bluez and `libspa-0.2-bluetooth`, puts the service user in the `bluetooth` group (undone by `--uninstall`) and turns the adapter on.

#### The Bluetooth quick check

The **Bluetooth** quick check looks without changing anything: whether `bluetooth.service` runs, the radio's switch, whether the adapter answers (root's `bt-status`, asked only to look, never turns it on), the devices saved and the one connected (a connected one with no sound output, such as a watch, is a warning), the dropouts of a connected one, and Bluetooth gone with the Wi-Fi chip. A result that needs the Bluetooth page links to it.

### Wi-Fi

**Settings › Network and links › Wi-Fi** lists the networks around, one row per name (its strongest access point), with the signal in 4 bars, a lock on a secured one and a ✓ on the one in use, plus a row for a hidden network whose name is typed. The list is scanned every 15 seconds while the page is open.

- The password is typed on the touch keyboard, laid out like a real one (⇧ types each key's upper mark, as `:` on the `;` key), with a Show button. An open or saved network connects without it.
- The connection gets 20 seconds. Once up, the screen shows the network, its IPv4 address and the lesson screen's address. A wrong password brings the keyboard back with what was typed.
- **Saved networks** lists what NetworkManager keeps and marks the one in use. **Forget** asks before deleting.
- The setup has a Wi-Fi step after the language, only when no network cable has an address. It can be skipped: the device works offline on the Local broker.

Wi-Fi goes through NetworkManager (`nmcli`, the default since Bookworm) by way of the root unit (`device/root_actions.py`: `wifi-scan`, `wifi-connect`, `wifi-saved`, `wifi-forget`, `wifi-status`), which checks every value before `nmcli` sees it. The password never appears on a command line: the connection is added without it, and `nmcli connection up ... passwd-file` reads it from a root-only file removed right after. NetworkManager keeps the password; Armonico stores none. Without NetworkManager the page says Wi-Fi is not available.

### The radio chips

The Wi-Fi and Bluetooth switches turn the radio off and leave the chip powered with its driver loaded. The cards **Wi-Fi chip** and **Bluetooth chip** at the end of **Settings › Network and links** turn the chip itself off or on, from the next start. The root action `radio-chip` writes `dtoverlay=disable-wifi` and `dtoverlay=disable-bt` into a block of its own at the end of `/boot/firmware/config.txt`, marked `# >>> Armonico: radio chips`, and removes the block when both are on again. The rest of the file stays as it is.

- On some boards Bluetooth goes off with the Wi-Fi chip: `disable-wifi` pulls the chip's WL_ON line low, and BT_ON may follow it ([raspberrypi/firmware#1611](https://github.com/raspberrypi/firmware/issues/1611)). The confirmation says so, and the full check reports a missing Bluetooth adapter. To quiet Wi-Fi alone, the Wi-Fi switch is enough.
- On a board with built-in Bluetooth (every Pi since the 3, the 400 and 500, the Zero W and Zero 2 W), the Bluetooth page says why there is no adapter: the chip is off in `config.txt`, it went off with the Wi-Fi chip, or it is not answering. For the first two, ✓ turns it on after a question, from the next restart.
- A line written by hand in `config.txt` is not deleted: turning the chip on from the page makes it a comment, with a note. Otherwise a chip turned off by hand is left as it is, and the screen says so.
- Bluetooth off also disables `hciuart.service` when it was enabled, and enables it again with the chip.
- Each change asks first and offers the restart. Turning the Wi-Fi chip off while connected over Wi-Fi warns that there will be no network after the restart until a cable is connected.

### The Argon fan

With an Argon Fan HAT on the GPIO header, two cards at the end of **Settings › System** set its fan (on a Pi 3 or 4). **Fan** shows the mode with the speed set and the CPU's temperature, and a press moves to the next mode:

| Mode | What the fan does |
|---|---|
| Not controlled | The HAT runs at its own 50%, as with no program. The default |
| By the temperature | Argon's own table: 10% from 55°, 55% from 60°, 100% from 65°, off below 55°. It slows only 3° under a step and after 10 minutes at a speed, so it does not flap on the edge |
| Fixed speed | The speed on the Fan speed card all the time |
| Off | 0% at every temperature. The HAT starts at its own 50% when the power comes on, and is turned off again seconds later. The Pi slows itself down from 80° |

**Low power.** While the Pi reports its 5 V low (the firmware's under-voltage alarm), the fan runs at most 50% for 10 minutes, unless the CPU is 75° or more, and the log says so once. A fan at full speed is a large load on the same 5 V as the screen and the radios. A supply of 5.1 V and 3 A with a short, thick cable keeps the alarm off; `armonico-pi-report` shows the state (`vcgencmd get_throttled`: `0x0` fine, `0x1` low now, `0x10000` low since boot).

**Fan speed** works only at a fixed speed: a press, then ▼▲ by 5 from 10% to 100%, and ✓ saves. 25, 50, 75 and 100% light 1 to 4 of the HAT's lights. A fixed speed under 100% goes to 100% from 75°, so the Pi does not slow itself down.

`armonico-fan` (`device/fan.py`, as root) writes one byte, the speed in percent, to the HAT at address `0x1a` on I2C bus 1, again every 5 seconds so a HAT that lost its speed has it back, and writes its state to `/run/armonico-fan.json`. The choice is kept in `/etc/armonico/fan.conf` by the root action `fan-set`, and an update or `--reconfigure` keeps it.

The HAT talks on GPIO2 and GPIO3, and GPIO3 is also the power button's pin. On a Pi 3 or 4 the install turns I2C on (in a block at the end of `config.txt`, marked `# >>> Armonico Pi: I2C`) and leaves the `gpio-shutdown` overlay out, since the two cannot share the pin. The keys' service reads the button by the pin's level instead (a press holds it low far longer than I2C's clock ever does): what a press and a hold do is in [The power button and the lock](#the-power-button-and-the-lock), and the button starts a halted Pi. The Argon HAT's own button works the same way. Since I2C is always on, a change of the fan's mode takes effect at once, with no restart. Choosing Not controlled again leaves the fan at the HAT's own 50%. A Pi 5 keeps the overlay and I2C off, and has no Fan card.

Checking the HAT by hand: `sudo i2cdetect -y 1` shows `1a` (row `10:`, column `a`) when the HAT answers, and `sudo systemctl stop armonico-fan`, then `sudo i2cset -y 1 0x1a 100` (or 50, 25, 0) sets a speed until the service starts again (`sudo systemctl start armonico-fan`). The HAT's lights follow at once; the fan's sound changes only a little between the speeds.

### Live view on a phone

**Settings › Network and links › Live view on a phone** shows the device's screen in a browser on the same network. It is off by default and the choice is kept across restarts. Turned on, the card shows the address (`armonico-pi.local:8096` works too) and a 4-digit code, typed once on the phone.

The phone only watches: a touch there does nothing on the device. A frame is taken only while a phone has the page open, at most 30 a second, and a frame the same as the one before is not sent again. A rest screen video is drawn by the graphics chip, so the phone keeps the last picture until it ends. An address that sends 5 wrong codes is refused, and turning the view off forgets every phone let in.

**In VLC:** Media › Open Network Stream, and the address with `/stream.mjpg` at its end (`http://armonico-pi.local:8096/stream.mjpg`). VLC asks for a user name and a password: any name, and the 4-digit code as the password. The stream is MJPEG, picture only, with the same frames as the page. Up to 3 players at once.

## Connection modes: Local broker / External broker

**Local broker** uses the MQTT broker installed on the Pi. The bridge, the lesson engine and the device talk through it on the same machine, with no internet and no other computer needed.

**External broker** points those services at a broker already on the home network, such as Home Assistant's. The lesson engine, its screen on port 8099, the profiles and the progress stay on this Pi: only the MQTT connection changes. Other clients on that broker can see the messages.

The device's topics always start with `pianoDevice/`, not `piano/`, so a big piano and the device on one broker do not hear each other's commands. A Telegram command reaches the device with `device` after it (`/pianostatus device`, `/pianocode device`), or without it when Home Assistant has no other piano, and Home Assistant shows it as a device of its own, "Armonico Pi" ([mqtt.md](mqtt.md#four-pianos-on-one-broker)). Two Armonico Pi devices on one broker do share the topics and act on each other: the second one needs the local broker ([mqtt.md](mqtt.md#four-pianos-on-one-broker)). Profiles and progress are not shared between installations.

The external broker is set up once. The command asks for the address, port, user and a hidden password, and tests the login before it changes anything. For Home Assistant's broker, that is the Home Assistant machine's address and the MQTT user made for it:

```bash
sudo armonico device-mode setup-external
```

When the test passes, the connection is saved and switched to at once, and the services restart. The previous profile is saved as well, so switching back asks for nothing.

When the device's own Home Assistant setup keeps its access token (Settings › Network and links › Home Assistant and Telegram), the lesson screen's smart home page shows the house from it, read only. Only the address and the token are handed to the lesson engine; deleting the token on the device stops it at once.

From then on, **Settings › Network and links › Broker** switches between **Local broker** and **External broker**. A touch sends a local request, and the device-mode service applies the saved profile and restarts the bridge, the lesson engine, the device screen and the recorder when it is on. Before the setup, the screen names the setup command. A switch back to the local broker clears what the device left on the external one: its retained `pianoDevice/` messages and its sensors in Home Assistant.

The same from a terminal:

```bash
sudo armonico device-mode local-broker
sudo armonico device-mode external-broker
sudo armonico device-mode
```

### Away from the broker

On the External broker the bridge and the lesson engine talk only through it. When it cannot be reached (the device away from home, or Home Assistant restarting), the keys still sound and the stop button still stops the alarm and a song, but lessons, songs started from the device and the alarm wait. An alarm whose minute comes then is not lost: the screen says it cannot ring, and it rings as soon as the broker answers, up to 59 minutes late.

To take the device out of the house, switch to **Local broker**; once it was set up, the switch needs no network. The device never switches by itself. After a minute without the external broker it offers the local one once (only when a local broker was set up before), and after a switch made from that offer it looks for the home broker every 5 minutes and offers the way back once.

## Rest screen

**Settings › Look and screen › Rest screen** has three choices:

- **Armonico video**: `device/media/armonico-japanese-800.mp4`, 800x480 at 30 frames a second, the screen's own shape, so it fills the screen unscaled (a screen of another shape gets it cut to fit). Sound and picture play together in one GStreamer pipeline, with a one-second pause between repeats. A screen wider than 1024 plays `armonico-japanese-1280.mp4` (1280x720) instead.
- **Animation**: the built-in character and sky.
- **NASA picture**: NASA's picture of the day behind the clock. It needs a network.

The video stops for a lesson, an alarm, a song, a played key, or when the screen leaves rest, and starts again back at rest. After a played key it comes back 8 seconds after the last key, touch or button; after a lesson, an alarm or a song it comes back by itself.

### The character

A touch on the character moves it, a different move each time, and a moment later it says a short line in a bubble, put together from parts: the time, the streak, the last song, a pause, or itself. No line repeats until the screen restarts. Its face follows the line: smug, offended, surprised after a pause, proud, sleepy late at night, angry when touched too often. Quick touches make it laugh, and the fifth in a row spins it round. Now and then it plays 3 notes and waits for them on the keys; a touch while it waits plays them again. A touch on a star lights it and rings a note, higher for a higher star. The first key played on the rest screen between 23:00 and 5:00 gets one "Still not asleep?" a night; in the anime theme it comes from the girl's door.

In the anime theme a girl on a balcony takes the house's place, in the hour's rooftops picture and light. She sits on a low stool and plays a small keyboard on her knees.

- A touch makes her turn, smile and wave. Quick touches in a row get one answer when they end: 2 to 4 a line of their own, 5 or more a pout. From the second touch a finger a little beside her counts too. The echo game is the house's, ending in a wave or a lighter "oops".
- A key played makes her listen and sway while you play. Every two rounds of playing she stops and looks at the sky.
- Rain and snow follow the weather of the chosen city (Open-Meteo, asked at most every 30 minutes), easing in and out over half an hour; with no network the last answer is kept up to 3 hours. A storm darkens the picture and the wind blows harder.
- In the evening, at her own moment each day, she goes in through her door and its light comes on. It goes off between 22:30 and 23:30, when she is asleep.
- Her bubble lines are her own, and in Hebrew she speaks as a woman. A lesson opens with her going in through her door, framed close.

### Sleep

After the minutes set in **Settings › Look and screen › Screen off** (1, 5, 15 or never) with no touch, key or button, the screen sleeps: black, a medium clock, one line with the next alarm (when the device's alarm rings within 24 hours) and the weather in the chosen city, the Moon in its real phase, a few stars and the character asleep on a hill. In the anime theme it is her balcony at night, with small z's drifting from her dark door.

Everything is dim, about a quarter of full white, drawn twice a second, and the picture drifts a few pixels over minutes so nothing stays on the same pixels. The weather comes from Open-Meteo (free, no key), at most every 30 minutes and only with a network. The first touch, key or button only wakes the screen.

### Night mode

**Settings › Look and screen › Night mode** lowers brightness and volume together. The alarm always rings at 100%, and the volume from before comes back when it stops.

| Row | Choices |
|---|---|
| Switch | Night mode on or off. While off, nothing is lowered and the rows under it cannot be touched |
| Automatic | Sunset and sunrise (by the chosen city), Chosen hours (a start and an end, each set on a clock; a span across midnight works), or Manual (on until switched off) |
| Dimming | 75% brightness with volume at most 70%, 50% with 55%, or 25% with 40%. Night mode never takes the volume under 35% |

The line over the rows says whether it is on and when. The screen is never brighter than the day's Brightness, a volume already under the cap is left alone, and the day volume comes back when night mode ends.

## Screen recording

`armonico screen-rec on` records the screen to a file for guides and videos: the picture, the device's own sound and a USB microphone for narration. The same is in Settings › System › Screen recording, a card that is hidden until the Vesta Core Labs logo in About is touched 10 times in a row, and hidden again after a restart.

**Picture.** The screen program hands each frame it draws to ffmpeg through a pipe, at most 30 a second, so the file holds what was shown. Frames wait in a queue of 2: when ffmpeg falls behind a frame is dropped, and the screen never waits. Each frame is stamped when drawn, and the video is made a steady 30 frames a second, repeating frames where the screen drew fewer, so time never jumps. x264 (ultrafast, crf 18) into an `.mkv`, which stays readable if cut off, with ffmpeg at nice 10.

**Sound.** The monitor of PipeWire's default output (the keys, songs and video as played) and the microphone, on one clock. With a microphone the file has 3 tracks: both mixed (the default, which any player plays), then the device's sound alone and the microphone alone, for an editor. The microphone is the first USB input PipeWire has. A USB headset left on an output-only profile is moved to its best profile with an input, unmuted and set to full. The start message names the microphone, or says none was found. Plugging in a headset for its microphone leaves the speakers as they are, unless it is chosen as an output.

**Stopping.** `armonico screen-rec off` closes the file and moves it to a USB stick when one is plugged in: root mounts it, copies into `Armonico recordings/`, syncs, checks the size, and only then removes it from the SD card. With no stick it stays in `/var/lib/armonico/device/recordings/`, and `sudo armonico screen-rec export` moves it later (`list` lists them). ffmpeg's output is in `last.log` there. `on` and `off` reach the screen over MQTT (`pianoDevice/device/rec`). The root action `rec-export` (`device/root_actions.py`, the work in `device/screen_rec.py`) opens both folders without following links, reads only regular files and writes only new ones.

## Backup and restore

**Settings › Backup and restore** has one card for both: its first row says whether it backs up or restores, and a press on that row turns it. It saves the whole device in one file, `armonico-backup-YYYY-MM-DD-HHMM.armonico`. It is a normal zip, which 7-Zip opens, or which opens after renaming it to `.zip`. It holds the settings from `/etc/armonico` and the data folder: profiles, progress, history, recordings, songs and the device's settings. No secret goes into it: no password, token or admin secret, and not the screen code. A restore keeps the device's own secrets and broker connection; on a new device, the broker and the Telegram bot are connected again after it.

A backup goes to a USB stick, the device's SD card, a shared folder on the network (Windows or a NAS), a Linux machine over SSH with a password, or an FTP server that offers encryption (FTPS; a server with plain FTP only is refused, since the password and the backup would cross the network as they are). A restore takes the file from the same places, or from a direct http or https link. A USB stick the Pi cannot read can be formatted from the same screen, as exFAT (read by the Pi and by Windows) or ext4 (the Pi and Linux only); both erase the stick.

A restore checks the file first. Then it keeps the device as it is now as a `before-restore` file, writes the backup in, restarts the services and checks that they came up. If they did not, it goes back to the `before-restore` file by itself.

## Update

**Settings › System › Update** is one card for Armonico and Linux. When a newer release exists it shows what is new, and updates after a confirmation; the update brings Linux's packages up to date first, as every install does. The device restarts at the end. From a terminal, `sudo armonico update` does the same. The first start after an update offers the full check, once for each version. With no new release, the card asks whether to update Linux's packages alone.

An update keeps the settings, progress, recordings and songs, and the device stays a device: the `--device` choice is remembered.

Linux alone (the question above) brings the system's own packages up to date (Raspberry Pi OS and everything on it), as `sudo apt update && sudo apt full-upgrade` would, after a confirmation. The steps show on the screen, the device goes on working meanwhile, and nothing is asked during it. When a new kernel came, the screen offers the restart. It needs a network, and is not possible during a lesson. Every install and update of Armonico does the same first ([installation.md](installation.md#update)).

The first update to a version with `pianoDevice/` clears, once, what the device left retained under `piano/device/` on the brokers it knows (the one in use and the saved one), and moves the local broker's rule to `pianoDevice/#`. Everything else under `piano/` stays. A broker that does not answer is tried again at the next update.

## After a power loss

`armonico-boot-mark.service` writes a "running" marker at every boot, and a clean shutdown or reboot removes it. A boot that finds the marker means the power went out or the system crashed (a service restarted by hand does not count), and a recovery screen shows before the normal one: what was open last (screen, lesson, profile, time), then these steps, each a line that is waiting, running or finished:

1. File system: what the boot's file system check did (`fsck.repair=yes` is added to the kernel command line by the installer when it is missing).
2. Settings files: each one is read; a broken one is restored from its last good copy. This is done at boot by `armonico-boot-mark.service`, before any service reads the files, and the screen shows what was restored.
3. Learning data and profiles: the same.
4. An interrupted screen recording: the parts are put together into a file if they can be, otherwise removed.
5. Songs: every MIDI file is checked; a damaged one is moved to `songs/_damaged/`.
6. Services: each one is started and checked.
7. Sound and keys: a short self test.

Skipping is offered after steps 1 and 2. At the end the device goes on to the normal screen, or stays and says what could not be repaired. An alarm that was ringing when the power went does not ring again by itself.

Files (under the data folder, `device/`): `running.json`, `unclean.json`, `last.json` (written when the screen, lesson or profile changes, at most every 5 seconds, and otherwise once every 5 minutes; fsync'd at most every 2 minutes), and `last-good/` (copies of the settings, refreshed every 10 minutes while they are valid).

## Full reset

**Settings › System › Restart and reset › Full reset** deletes everything Armonico put on the device and installs it again, as on a first install. After two questions, `device/full_reset.sh` runs as a unit of its own, and its own screen (`device/reset_screen.py`) shows the steps:

1. **Getting ready.** A copy of the installer, the fonts and the logo go to `/var/lib/armonico-reset`, outside the program about to be deleted.
2. **Packages and version.** The network is checked: apt's package lists from every source, and PyPI. Without a network the reset uses the offline kit in `/var/lib/armonico-offline` (the install's `.deb` files and Python wheels; `install.sh --purge` removes it, the full reset keeps it), with no newer release. With neither, the reset ends here and nothing is deleted. A GitHub release is taken only when it is newer than the installed version (`v1.0.0` and `1.0.0.0` equal `1.0`), matches its line in `SHA256SUMS`, and carries the full `device/` folder; otherwise the copy on the device is installed again. Every package in `/etc/armonico/installed-packages` is downloaded into apt's cache.
3. **Deleting everything.** `install.sh --purge --yes`: the program, data, backups, settings, service user, the system packages the installer added (Mosquitto among them) and the users they made, and the folder the project was unpacked in. Then the pip cache, the system journal, and what the screen changed in the system: paired Bluetooth devices (`/var/lib/bluetooth`), radios switched off (on again, nothing kept in `/var/lib/systemd/rfkill`), radio chips turned off (Armonico's block in `config.txt` goes, `hciuart` is enabled again), and USB sticks mounted under `/media/armonico`.
4. **Installing again.** `install.sh --device`, from the network or from the offline kit (`ARMONICO_OFFLINE=yes`: dpkg installs the kit's packages, pip reads only its wheels). A failed install is tried 3 times in all: from the kit when there is one, else after waiting up to 10 minutes for the network.
5. **Starting again.** Saved Wi-Fi networks are forgotten (last, since the install needs them; a cable keeps working), the reset's folder and log are deleted, the device restarts, and the setup opens with its Wi-Fi step.

**A power cut during the reset.** The reset writes `armonico-recovery.service` and a copy of its script to `/var/lib/armonico-recovery`, outside everything it deletes, and notes the step reached. At the next boot the copy shows the reset's screen and goes on from that step; a cut before anything was deleted drops the reset. Both are deleted when the reset ends well.

If the reset stops after something was deleted, its screen stays on with the reason, the log `/var/lib/armonico-reset/reset.log`, and the command to install by hand: `cd /var/lib/armonico-reset/src && sudo ./install.sh --device`.

What stays: packages that were there before the first install or that something later depends on, `curl` and `ca-certificates` ([commands.md](commands.md#full-removal---purge)); the project's zip, if kept outside its folder; and the time zone, which the setup sets again.

## Uninstall

```bash
sudo ./install.sh --uninstall   # or: sudo armonico uninstall
sudo ./install.sh --purge       # or: sudo armonico purge
```

Both remove what `--device` added as well: snd-virmidi, the sound settings, the power button line, `fsck.repair=yes` when the install added it, and I2C back on if it was on before. `--purge` removes the device's packages too. What `--purge` removes and leaves is in [commands.md](commands.md#full-removal---purge).

## Troubleshooting

| Symptom | Check |
|---|---|
| A key or a button does nothing | Settings › System › Device test, the keys and buttons test: each key and button lights up with its GPIO number. One that does not light up is a wiring problem |
| No sound | Settings › Sound › Output, then the full check's Sound area. The headphone jack plays while a cable is in it, unless No sound is chosen |
| A Bluetooth speaker is silent or drops out | See [Bluetooth sound](#bluetooth-sound). The network cable instead of Wi-Fi helps, since the Pi 4 has one radio for both |
| The touch lands in the wrong place | The full check's first guided step, the 4 corner circles |
| A lesson says Higher or Lower and the key you then press is still wrong | A second miss says the way again and lights the key in gold, unless How much help (Settings › Playing › Lessons) is set to none. The lesson's log names each wrong key: `Note 3: not that one` |
| Something else | Settings › System › Device test, or `armonico check` in a terminal. The report is in `/var/lib/armonico/device/checks/` |

## Performance

How the speed is measured, the load test results and what was changed because of them are in [performance.md](performance.md).
