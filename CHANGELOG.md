# Changelog

## 1.0

The first release: the bridge, the lesson engine and its screen, Home Assistant and
Telegram, the Armonico Pi device and the Android app.

### Highlights

**New**
- Shortcuts, playback and an alarm clock on any USB MIDI keyboard, over MQTT
- Lessons that teach a song's melody in short parts, from help to memory
- The lesson screen: seven pages in any browser, with anime, classic and sky themes
- The Armonico Pi: 13 keys, a touch screen, lessons by ear, a game and a duel
- An Android app with the bridge, the lessons and the alarm
- Home Assistant set up from one token, and a Telegram bot for every piano

### The bridge

- Shortcuts: a short melody on the keys runs a Home Assistant automation
- Any MIDI file plays on the keyboard, from Telegram, an automation, the terminal or MQTT
- An alarm clock that repeats its song until the stop key or the sustain pedal
- A watchdog that notices a lost or silent keyboard, says why and brings it back
- Any USB MIDI keyboard of 12 to 88 keys, measured from its two end keys

### Lessons

- A song's melody is taught in short parts, and each part stays until it comes out from memory
- A lesson has three stages: the last parts on your own, the new parts, then the whole song so far
- A new part is played to you, then you play it from memory together with the part before it
- Help sets how a new part starts, or follows your level
- A lesson adds 1 to 4 new parts, and parts come back in later lessons until they stay
- Every song gets a level from its melody, and the player gets one from the skills the lessons measure
- The melody is found by its notes, also when the tracks are named wrong or share one track
- Every song is a piano arrangement: other instruments move to the piano and the drums are taken out
- When the file has a band, it plays along
- Profiles have their own progress, recordings, pace and language, and a PIN if you want one
- 18 songs are included: five classical pieces, eleven short traditional tunes, Bella Ciao and Hatikvah

### The lesson screen

**Pages and look**
- Seven pages in any browser on the home network, in English and Hebrew
- Three themes: anime, sky (the real sky over a city) and classic, light or dark by the device
- The sky theme's city is found by name, anywhere in the world, and the anime rooftops follow the Sun over it
- The home page shows the Hebrew date, and in the sky theme the week in the sky
- On a wide window the home page spreads out: the scene and the keyboard sit beside the cards
- One wide picture carries the lesson card, with the anime character, Primo or no character
- Primo answers a touch, many touches and playing with lines that change
- Panels are see-through, normal or solid
- The bottom bar stays in place, takes the theme's colors and holds three links and the Vesta Core Labs logo

**Songs and playing**
- Any song can be heard before its lesson, and a search result before it is added
- Every song shows its length, and a player bar shows the time while it plays
- Songs are searched in free archives, uploaded, or added from Telegram
- Free play is recorded and played back, with its notes rising over the keys
- Sound comes from the keyboard, and from the browser too when its sound is on

**Setup and access**
- The keyboard is picked and measured on the screen
- A 6-digit code opens the screen on each device for 14 days, renewed on every visit
- A backup of the profile and the songs is one file, and updates install from Settings
- The smart home page shows the house from Home Assistant, read only, with a kept token

**The status screen**
- Everything fits on one screen, with four themes and larger buttons on a touch display
- It shows the stage of the lesson, the week from Sunday, and the date in both calendars

### Armonico Pi

**The device**
- A small keyboard of its own on a Pi 4 or newer: 13 keys, 4 buttons and a touch screen
- Made for the 5" Pi TFT50 screen, with interface sizes from 80% to 150%
- Setup by touch, and an opening tour of 7 steps
- The power button locks the screen with a press. Held, it opens a menu: Turn off, Restart, Screen off
- The locked screen opens with a 1.5 second hold on the button or on the lock, and a code can be added
- The four touch buttons can be hidden in play and on the rest screen, and come up with a touch
- An alarm clock that can also be set from the lesson screen opened on the device
- The keys, the buttons and the lessons reach the screen on the device itself, so they work with the broker away

**Lessons, the game and the duel**
- Lessons by ear in four rounds, from watch and listen to from memory
- A white-key song moves to the height where most of it fits the 13 keys. A note past them is heard at its own height
- A song too wide for the 13 keys is kept and marked, and can be learned on a measured USB keyboard
- In the game a song's notes fall onto the keys as bars the length of each note, with the band behind you
- The game waits for the first key, then judges every key by the time it went down
- In the duel the character plays a phrase and you answer with the next

**The look**
- Three themes: classic (dark, light or automatic), sky and anime. In anime a girl plays on her balcony, and sits in her room during a lesson
- Her balcony follows the city's weather, the season's light and the Sun. In the evening she goes in
- Several touches on her get one answer: 2 to 4 a line of their own, 5 or more a pout
- The rest screen shows a video, an animation or NASA's picture of the day
- Night mode lowers the brightness and the volume together

**Sound**
- Sound goes out on the headphone jack, a USB device, or Bluetooth headphones and speakers
- USB and Bluetooth MIDI keyboards play in the lessons, the game and free play

**Network and live view**
- Wi-Fi, Bluetooth, the broker, Home Assistant and Telegram are set up on the screen
- The screen can be watched in a phone's browser or in VLC, at up to 30 pictures a second
- The screen can be recorded to a file with the device's sound and a microphone

**Care**
- A full check: 21 automatic checks, a 30 second measuring with a 7-day history, and 9 guided steps
- A load test that uses the device as a person would for hours, and writes a report with the time of each lost key and a short name of the code it tested
- `armonico-pi-report` puts the state of the screen, the sound and the power in one text
- After a power loss the device repairs itself. Backup, restore and a full reset are on the screen
- Linux's packages are updated with every install, or on their own from Settings › System › Update
- The Argon Fan HAT is set by temperature or at a fixed speed, and slows down while the 5 V is low

### Android

- The bridge, the lessons and the alarm on a phone, with the keyboard on its USB port
- Shortcuts can act on the phone itself, such as opening an app or a link
- An alarm clock of its own, and an app for Wear OS watches, which the phone app installs on the watch over Wi-Fi
- The lesson screen in the app uses the phone's file pickers, and opens links in the browser
- Moving to a new phone does not copy the app's passwords and token. Songs and progress move with a backup

### Home Assistant and Telegram

- The installer sets Home Assistant up from one token: the broker, the sensors and the automations
- Blueprints for the alarm, the shortcuts and the practice reminder
- A Telegram bot for status, playback, shortcuts, lessons, downloads and a live log
- One bot serves several pianos, each named by a word after the command

### Install and the terminal

- A setup guide with pictures, in 9 steps, from an empty machine to the alarm, a shortcut and the Telegram bot
- One installer for Debian, Ubuntu and Raspberry Pi OS, with a setup screen in the browser
- It sets up a broker when there is none, and goes on without a keyboard when none is connected
- The `armonico` command: status, play, lessons, shortcuts, logs, checks and updates
- An optional recorder that keeps every MQTT message for 14 days
- `tests/run.sh` runs every test file on its own, from any folder

### Fixed

**Everywhere**
- A key reaches the bridge at once. Small messages were held back up to 40 ms on their way through the broker, and an update also sets a broker that an older version installed
- A key pressed just as the bridge's half-second wait ended is no longer lost
- Two machines on one broker no longer disconnect each other when their programs happen to get the same process number
- The lesson screen on a phone keeps the open page's tab in view, and fits a narrow screen
- The screen code holds once it is entered, also when the file with its key cannot be saved
- After 5 wrong codes from the Armonico Pi itself, its own screen opens again when the minute ends
- A request with no pass is refused before what it sends is read
- The broker's login for the status screen is given only with the screen code, also when the code is off
- A song's own channel volume and expression are heard
- The installer finds JACK's missing library on 32-bit systems, and no longer looks for packages on piwheels on a 64-bit Pi
- A port in `config.env` that is not a number no longer stops the screen

**Armonico Pi**
- A lesson in the anime theme no longer slows down after the girl's drawings change
- Memory no longer grows for hours: the text the screen keeps has a limit
- Updating Linux's packages from the screen works again on files that run as root
- The rest screen's line about parts due stays clear of the clock and the streak at every size
- The game's notes stay inside their lane, and a wrong note or octave is no longer judged for a right key
- A Hebrew line cut in the middle of an English word keeps its order
- A key or a button whose pin was taken at start is tried again for two minutes
- A press shorter than 50 ms on a button, or a touch shorter than 25 ms, is left out as noise
- Changing a Bluetooth output no longer silences the keys or restarts the screen
- A Bluetooth speaker keeps its steady sound after PipeWire restarts or the speaker reconnects
- The rest video ends in black, and comes back 8 seconds after the last key or touch
- Circles, rings and outlines are drawn smooth
- The live view shows the last picture of a change at once
- When the network comes back, the clock, the weather and the picture of the day are asked for at once

**Android**
- The bridge stops and restarts without waiting for a broker that does not answer
- A bot command sent more than 5 minutes earlier is passed over
- The app's broker limits how much a device can send before it signs in, and how many can connect
- Two one-time alarms at the same minute both turn themselves off
- The watch says when the phone is out of reach
- The watch's ringing screen stays closed after Stop or Snooze
- The watch app's icon is round, as the icons beside it
- The phone app's pages stay where they were scrolled when a switch is touched or the status changes
- The watch app's screens stay in place when a button is pressed and when the bridge or a song starts or stops
- The app's alarm that rings before the broker answers is reported to Home Assistant as ringing
- The Telegram bot shows as working again after the network comes back
- A song asked for just as the bridge is turned off does not start
- A keyboard unplugged while it is being opened is found again when it is plugged back in
