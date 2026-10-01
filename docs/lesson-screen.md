# The lesson screen

The lesson screen is the web page of the piano: `http://<the piano machine>:8099` in any browser on the home network. It looks like the Armonico Pi's own screens: the scene of the hour soft behind every page, see-through panels on it, and a gold frame around what is chosen. The pages sit in one column in the middle, and the footer stays at the bottom of the window. It is in English or Hebrew; the flag at the top switches.

The first visit on each device asks for the screen code (Telegram `/pianocode`, or `armonico code` on the machine). The device then stays in for 14 days, renewed every time it is used.

<p align="center">
  <img src="images/screenshot-desktop.png" alt="The lesson screen in a desktop browser" width="80%">
</p>

## The pages

| Page | What is on it |
|---|---|
| Home | A wide picture with the character (a touch and the keys played make it answer, in a bubble by it), and today's song on a card over it, with its parts, a button to start or hear it, and the lessons of today. Under it the keyboard live, then three tiles (on a wide window the keyboard sits under the picture and the tiles beside them): the clock and the date (the Hebrew date too), where you stand (streak, minutes, new parts, the last full run, the skills measured) and the pace |
| Lesson | While a lesson runs: the song and the part, where the lesson is (review, new, all together), the key to play, the notes of the part, the progress and the keyboard. Between lessons: her room (or Primo) in a wide picture, with the next lesson and how a lesson goes on a card over it. A replay of a recorded lesson plays here too |
| Play | Free play: the key colors and labels, the octave on the Armonico Pi, the sustain pedal, the sound on this computer and the volume. The notes rise over the keys as they are played, and what is played here can be recorded and played back on the screen |
| Songs | Every song with how much of it is learned and how long it plays, a button to hear it (while it plays, a player bar with the time played and the length), start it over, delete it (a song you added) or take a lesson. Songs are added from a MIDI file, or found in free archives, where each result can be heard before it is added |
| Progress | The numbers of the week, the recent lessons and the recordings (replay, download as MIDI, delete), each with the song's name over its date and length, and a backup |
| Smart home | The house now from Home Assistant (lights, air conditioner, temperature, TV, what changed lately), the melody shortcuts, the status screen and the screen code |
| About | One page, as on the Armonico Pi: the project, how a lesson works, the version, the credits and the Vesta Core Labs logo |

The bottom bar holds three links (documentation, reporting a problem, the source code) and the Vesta Core Labs logo. It takes the colors of the theme, and the logo is light or dark to match. The version is in the settings. On the Armonico Pi itself, the settings also have an alarm clock tile.

The header has a button for the theme and one for the character. The settings open from the button beside them, in tiles: look, sound, the lesson, the keyboard, players, connections, backup and restore, and system. Each tile opens its own details.

## The themes

Three here: anime, sky and classic. The theme follows the profile, so it is the same on every device that opens it. The Armonico Pi's light and auto classic show here as classic.

| Theme | What is behind the pages |
|---|---|
| Anime | Her rooftops at the hour of the day, blending as the Sun moves, soft behind the pages. At home she is on her balcony, playing, looking out at the sky, leaning on her keys; a key played makes her listen, a touch makes her wave. In the evening she goes in, and her light stays on until her bedtime. In a lesson she is in her room, and she reacts to a right key, a slip and a part learned. In the evening and at night her room is lit as on the device. The panels turn dark from the blue hour on |
| Sky | The real sky over the city chosen in Settings › Look, where any city in the world can be found by name (on the Armonico Pi, the city chosen on its own screen): its color by the Sun, the stars where they are, the Moon with its lit side, the five bright planets with their names, and meteors when a shower is on. The home page shows the week in the sky: the Moon's quarters, the peaks of the meteor showers and lunar eclipses. Solar eclipses are on the device only |
| Classic | A wide hill and blinking stars: dark when this device is set to dark mode, cream with white panels when it is light |

## The character

The home page and the lesson page show one character in a wide picture, with the lesson card on it. Settings › Look, or the button beside the theme, picks it: her (the anime pictures, in any theme), Primo the grand with the bow tie as the Armonico Pi draws him, or no character. A touch makes the character say something for a moment, and changes nothing else.

The positions in the sky theme are worked out in the browser, with short formulas: within about a degree of the device's.

## Hearing a song first

The play button beside a song plays its own MIDI file, whole, through the piano's sound: the keyboard, or the Armonico Pi's speakers. The same button stops it. A song found in the archives plays its first 30 seconds from the archive, before it is added. Nothing plays while a lesson, the alarm or a song is on.

## The help

One setting, in Settings › The lesson. It decides how a new part starts, and which songs suit you:

| Help | A new part |
|---|---|
| A lot of help | Played first, then with the numbers and the colors, then from memory with the part before |
| Some help | With the key lit and no demo, then from memory with the part before |
| No help | From memory from the start, with the help there to fall back on |
| Auto | By the level worked out from your skills |

On the Armonico Pi the same setting picks the rounds by ear. Before each round there are 4 clicks, and a second's pause after the run at the start of a lesson: these are fixed on the lesson screen. The Armonico Pi has no clicks unless they are chosen on its own screen.

## Picking the keyboard

Settings › The keyboard lists the MIDI keyboards connected now. Pick one, press Measure, then its lowest key and its highest. Save writes the keyboard and its range into the configuration, the same three values `sudo armonico reconfigure` asks for, and the piano restarts its services with it in a few seconds; the page reloads by itself. The lesson engine has no right to change the configuration: it writes a request, and a root unit (`armonico-keyboard.path`) checks it and writes it.

On the Armonico Pi the keyboard is set on its own screen, in Settings › Playing › Keyboard and touch.

## Where the settings are kept

| Setting | Kept | Where on the screen |
|---|---|---|
| Theme | For the profile | The theme button in the header, or Settings › Look |
| Character | In this browser | The button beside the theme, or Settings › Look |
| Text size | For the profile | A− and A+ in the header, or Settings › Look |
| Panels | On this device | Settings › Look: see-through, normal or solid, in the anime and sky themes. The status screen in the same browser follows it |
| The instrument you hear on this device: grand piano (recorded), electric piano, organ, music box, soft synth | For the profile | Settings › Sound |
| Key colors and labels | For the profile | The Play page |
| Language | For the profile, and the Telegram answers follow it | The flag in the header, or Settings › Look |
| The sky theme's city | For the profile | Settings › Look |
| Pace, tempo, help | For the profile | The home page, Settings › The lesson |
| Sound on this device | In this browser | "Sound on this device" on the Play page, or Settings › Sound |
| Playing with the computer's keys | In this browser | Settings › Sound |
| Live mode | In this browser | "Live" on the home page, or Settings › Sound |

Everything kept for the profile is in its `settings.json` ([the files on the machine](installation.md#2-varlibarmonico-what-the-lesson-screen-changes)).

## The house on the smart home page

The smart home page shows the house as Home Assistant has it: the lights that are on, the air conditioner, the temperature, the TV and what changed lately. It reads only; it switches nothing. It needs Home Assistant's token kept: by the installer, when you answered yes to keeping tokens for updates, or by the Armonico Pi's own Home Assistant setup. Before the lesson engine starts, root copies from `/etc/armonico/secrets.env` only Home Assistant's address and token into `/run/armonico/ha.env`, readable by the engine alone; the bot's token and the broker's secret stay where they are. The token never reaches a browser. Without a kept token the page says how to show the house, and the rest of it works as before.
