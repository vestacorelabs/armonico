# Armonico for Windows

Armonico for Windows is the Linux version's features in one program for a Windows PC with the keyboard plugged into it: songs and the alarm on the real keys, shortcuts made of a few notes, the lessons and their screen, MQTT and Home Assistant, and a Telegram bot. It has the same version number as the Linux version and comes from the same GitHub release.

## Requirements

| Item | Details |
|---|---|
| System | Windows 10 version 1809 or newer, or Windows 11, 64-bit |
| Processor | x64 (Intel, AMD) or ARM64 (Snapdragon and other Windows on ARM computers). Each has its own download. The ARM64 build is made and checked by the same release workflow, but it is not yet tested on hardware |
| Keyboard | Any class-compliant USB MIDI keyboard with 25 to 88 keys, or a MIDI interface |
| Lessons | Microsoft Edge WebView2 Runtime for the lesson window. Windows 11 has it, and so does Windows 10 with a current Edge. The installer adds it when it is missing. Without it, the lessons open in the web browser |
| Lesson engine | The Microsoft Visual C++ runtime (vcruntime140.dll), which most PCs already have from other programs. The installer adds Microsoft's package when it is missing, after one Windows permission prompt. The portable build says so on the home page and links to the download |
| Space | About 70 MB for the program, about 60 MB more for the lesson engine on its first start, plus the songs |
| Network | Only for the update check, Telegram, Home Assistant and the song search. Everything else works offline |

Nothing else is needed: the .NET runtime and the Python of the lesson engine are inside Armonico.exe. The two Microsoft runtimes above come from Windows or from Microsoft's installers and are not part of Armonico.exe ([code-signing-policy.md](code-signing-policy.md)).

## Downloads

Every release on the [releases page](https://github.com/vestacorelabs/armonico/releases) carries the Linux archive and these Windows files:

| File | What it is |
|---|---|
| `Armonico-Setup-<version>-x64.exe` | The installer, for most PCs |
| `Armonico-Setup-<version>-arm64.exe` | The installer, for Windows on ARM |
| `Armonico-Portable-<version>-x64.zip` | The portable build, nothing installed |
| `Armonico-Portable-<version>-arm64.zip` | The portable build for Windows on ARM |
| `SHA256SUMS-windows.txt` | The SHA-256 of each Windows file |

Code signing policy: [code-signing-policy.md](code-signing-policy.md).

Which processor a PC has: Settings, System, About, "System type". "x64-based processor" takes the x64 files, "ARM-based processor" the arm64 ones.

A download can be checked against `SHA256SUMS-windows.txt` in PowerShell:

```powershell
Get-FileHash .\Armonico-Setup-1.0-x64.exe -Algorithm SHA256
```

## Install

The installer speaks English and Hebrew (the Hebrew wizard is right to left). It always opens with a choice of language, with the language of Windows picked in advance.

It asks who the installation is for:

| Choice | Where | Rights |
|---|---|---|
| Only for me (the default) | `%LOCALAPPDATA%\Programs\Armonico` | None. No UAC prompt, and updates install silently |
| All users | `C:\Program Files\Armonico` | Administrator: one UAC prompt now and one for every update |

The data stays per user in both cases (see [Where the files are](#where-the-files-are)).

Then three options, all on by default:

- **Desktop shortcut.** The Start menu entry is always made, under the name Armonico.
- **Start with Windows.** Armonico then starts hidden next to the clock (`Armonico.exe --tray`) when this user signs in, so the alarm and the shortcuts work without opening anything. It is the same setting as Settings, General, "Start with Windows" inside the program, and either place turns it off. When the installer turns it on, the program does not ask about it again.
- **Launch Armonico** at the end.

When Armonico is already installed (for this user or for all users), the installer says which version is there and offers to update it to the new one, or to install the same version again over itself. An update keeps the folder, the choices made the first time (the shortcuts, "start with Windows", who it is for) and every setting, song, shortcut and lesson progress. So it skips the options: the welcome page, with Armonico's image beside it, says which version is updated, and its "Update" button installs at once. "No" leaves the installer without changing anything. A silent run (the updater inside Armonico) updates without asking.

The installer also passes on the language chosen in the wizard: Armonico opens in that language the first time, and the language setting changes it from then on.

When the WebView2 Runtime is missing, the installer downloads Microsoft's own installer for it and runs it. If that fails (no internet, a blocked download), the installation goes on and the lessons open in the browser.

A running Armonico is closed before the files are replaced, and it saves its settings as it closes.

### Silent install

For scripts and deployment:

```
Armonico-Setup-1.0-x64.exe /VERYSILENT /SUPPRESSMSGBOXES /CURRENTUSER
Armonico-Setup-1.0-x64.exe /VERYSILENT /SUPPRESSMSGBOXES /ALLUSERS
```

`/TASKS="autostart"` limits the options to the ones listed (`desktopicon`, `autostart`), and `/LANG=he` or `/LANG=en` sets the language. Without `/TASKS`, a first silent install turns all of them on, and a silent update leaves "start with Windows" as it was.

## Portable

The portable ZIP holds one folder, `Armonico`, with `Armonico.exe`, the bundled songs, the license files and a short README. It is unpacked anywhere the user can write to (Documents, a USB stick) and `Armonico.exe` runs from there. Program Files is not a good place for it, because the in-app update replaces the files in that folder.

The portable build keeps its data where the installed one does, in `%LOCALAPPDATA%\Armonico`. A portable copy and an installed copy on the same PC therefore share settings, songs and progress, and only one of them runs at a time.

Differences from the installed build:

- **Language.** There is no installer to ask, so the first start follows the language of Windows (Hebrew for Hebrew Windows, English otherwise).
- **Start with Windows.** The program asks once, after the keyboard is first connected. The entry points to `Armonico.exe` in its current folder: after the folder is moved, the setting is switched off and on again.
- **Lessons.** The lesson window needs the WebView2 Runtime, and the lesson engine the Visual C++ runtime; the portable build installs neither. Without WebView2 the lessons open in the browser; without the Visual C++ runtime the home page links to Microsoft's download.
- **Updates** replace the files in the folder itself (see [Updates](#updates)).
- **Removal** is by hand (see [Uninstall](#uninstall)).

## First run

The first start has four steps:

1. **Welcome.** The logo, one line about Armonico and the language. The installer already chose a language; it can still be switched here.
2. **The connect screen.** While no keyboard is connected, the home page shows "Connect your keyboard": a drawing of the keyboard and its USB cable, three steps (plug it in, turn it on, Armonico finds it), the live list of MIDI devices, "Retry" and "Continue without a keyboard". A keyboard that appears is connected by itself, and a click on a device in the list connects to that one.
3. **Measuring.** On the first connection Armonico asks for the lowest key and then the highest key, which tells it how many keys there are (25 to 88) and where they start. "Measure again" in Settings, Keyboard repeats it, for example after changing keyboards. The measured range is kept between runs; with "Ask on every start whether to measure the keyboard again" on (Settings, Keyboard, off by default), the first connection of each run, with the window open, shows the saved range and asks whether to keep it or measure again. The on-screen keyboard, the key numbers of the lessons and the stop key of the alarm follow the result.
4. **Two optional extras.** Telegram and Home Assistant, each with "Set up now" or "Later". "Set up now" opens the wizard described below; "Later" leaves the buttons on the Smart home page.

**Connecting by hand.** Settings, Keyboard: "Keys from" is the MIDI input (the keyboard's keys), "Sound to" the output the songs and the alarm play on, usually the same keyboard. "Connect" opens both. Armonico remembers them and connects again by itself when the keyboard is plugged back in.

A MIDI port on Windows can be open in one program at a time (unless Windows MIDI Services is active, which shares ports). A DAW or another MIDI program that holds the keyboard's input keeps Armonico from opening it, and the status says so. When only the output is held by another program, the keys still work: the input stays open, the event list notes that sending to the keyboard is off, and sending comes back at the next connection.

## The main window

The window uses the look of the lesson screen. The header across the top holds the icon and name, the pages (Home, Songs, Alarm, Shortcuts, Smart home, Settings), the status tags of the keyboard, the smart home and Telegram (as many as fit), a light or dark button, a language button and the gold Lessons button. Under it the banner, the brand's blue over a dark keyboard, carries the logo, or what plays with a Stop button, and the clock with the next alarm. The on-screen keyboard is at the bottom.

| Key | Action |
|---|---|
| Ctrl+1 to Ctrl+6 | The pages, in the order of the header |
| Ctrl+L | The lessons |
| F1 | Opens the documentation in the browser |
| Esc | Stops the song or the alarm |

**The on-screen keyboard** plays with the mouse and, when "Play with the computer keys" is on, with the computer keyboard: Z to M and Q to P are two octaves, S D G H J (above Z to M) and 2 3 5 6 7 9 0 (above Q to P) are the black keys, the arrow keys move an octave and Space is the pedal. The labels on the keys are key numbers, note letters (C D E), Do Re Mi, the computer keys, or none.

**Sound.** "Sound" chooses whether a key pressed on the screen, and a song, plays on the keyboard, through the computer's speakers (a grand piano, the Salamander samples), or both. With no keyboard connected, songs play through the speakers. "Computer sound to" picks the output device; "Windows default" follows a change of the default device.

**Appearance.** Settings, Appearance and behavior:

| Setting | Choices |
|---|---|
| Theme | Follow Windows (the app mode in Personalization, Colors), Light, Dark. The lesson screen keeps its own look |
| Text size | Normal, Large, Extra large. The whole window grows with it |
| Closing the window | Ask me, Keep running in the background, Exit Armonico |
| When Windows starts | Wait next to the clock, Open the window |

Every control is drawn in Armonico's own look, in both themes: the switches, the drop-down lists, the text and number fields, the time fields, the volume slider and Armonico's own message boxes. In Hebrew each line starts on the right, while an address, a time, a key name or an English song name keeps reading left to right, and the fields for addresses, tokens and numbers are typed left to right. A text that does not fit its place gets a little smaller, or moves to a second line where there is room, before anything is cut with "…". Song names are shown as words ("Ode to Joy" for `ode_to_joy.mid`).

## Songs

The Songs page lists the songs folder, with "All" and "Learning" (the songs that have a lesson in progress). A double-click plays a song on the keyboard. The right-click menu plays it, shows it in its folder, or removes it: the file goes to the Recycle Bin and its lesson progress is kept. The bundled songs are marked "comes with Armonico".

Ways to add songs, all with the naming rules and the 4 MB limit of the lesson screen's upload:

| Way | Details |
|---|---|
| "Add songs" | MIDI files, or a ZIP of MIDI files |
| Drag and drop | MIDI files, folders or a ZIP, anywhere on the window |
| The songs folder | Any `.mid` file copied into `%LOCALAPPDATA%\Armonico\songs` ("Open folder") |
| Telegram | A MIDI file sent to the bot by an allowed chat. The answer names the song and the `/pianoplay` command for it |
| "Find online" | Free MIDI files from the Mutopia Project and Wikimedia Commons |

A file that is not MIDI, is damaged or is too large is skipped, and the event list says which and why.

**Finding songs online.** "Find online" takes a song or a composer and asks the lesson engine's own search, the one the lesson screen uses ([sources.md](sources.md)). Each result shows its archive and license, and "Download" saves it in the songs folder with its license beside it (`<song>.credit.json`). A file whose melody cannot be split into parts is saved, and the window says it cannot be a lesson. The search works while the lessons run.

## The alarm

The Alarm page sets the time, the song, the stop key (the lowest key by default; 0 for none) and the switch. "Stop with the sustain pedal" lets the pedal stop the alarm and any song, as `STOP_PEDAL=yes` does on Linux. It is one alarm that rings every day; days of the week and several alarms are in the Home Assistant alarm blueprint and the Android app. The alarm plays its song again and again until the stop key is pressed, `/pianostop` is sent, or Stop is used in the window, the tray menu or the Jump List.

| Option | Choices |
|---|---|
| Which song | The song chosen here, a random song, or today's practice song |
| Alarm and sleep | Wake the computer for the alarm, keep the computer awake while the alarm is on, both, or do nothing |

"Wake the computer" sets a Windows wake timer 2 minutes before the alarm. It needs no administrator rights and leaves nothing in Windows when Armonico is removed. Some laptops do not wake up for it: those with Modern Standby, and any computer where "Allow wake timers" is off in the power plan ("Open the power options" leads there). "Keep the computer awake" stops sleep while the alarm is on; the screen may still turn off.

At alarm time, a keyboard that is not connected gets 10 seconds to appear. After that the alarm plays through the computer's speakers instead, rising from a low volume over a minute, and stops the same way. The speakers also take over when the song does not start on the keyboard (the file is gone or damaged), and with no song at all the alarm rings with a short tone of its own. After the computer wakes from sleep, Armonico opens the keyboard again by itself, and it keeps the computer awake from just before the alarm until it is stopped. An alarm whose minute passed while the computer was asleep still rings when Armonico gets to it, up to 15 minutes late, and so does one whose minute passed just before Armonico started (a login or a restart), unless it already rang; later than that, the Home page and a notification say it did not ring.

The alarm works only while Armonico runs, which is why "Start with Windows" and "Keep running in the background" are the defaults.

## Shortcuts

A shortcut is a short melody of 1 to 70 keys that sets something off. "Learn by playing" on the Shortcuts page saves the next sequence played, after 5 seconds of silence. A sequence of 1 to 3 keys is recognized after 2 seconds of silence; a longer one the moment its last note is played. The stop key alone cannot be a shortcut. The file is `shortcuts.conf`, in the format of the Linux version. While a lesson runs or the lesson screen is in view, the keys trigger no shortcuts, as on Linux. "Mute shortcuts" in the tray menu turns them all off until it is clicked again.

### Actions

"Actions" on a shortcut opens its list of actions, run in order. With no actions, the shortcut only goes to Home Assistant (`piano/shortcut`), as on Linux; "Also send to Home Assistant (MQTT)" keeps that as well when actions are added. "Test" runs the list at once.

| Action | What it does |
|---|---|
| Play a song | Plays a song from the songs folder on the keyboard |
| Stop playing | Stops the song; the alarm stops too |
| Start a lesson | The lesson of a song, or today's lesson when none is chosen |
| Open the lessons | The lesson screen, in its window or in the browser |
| Telegram message | A message to every allowed chat of the bot |
| Open a program, file or link | Anything Windows can open |
| Run a command | A command line through `cmd /c`; each line is one more command, with a hidden window and "wait until it finishes" as options |
| Media key | Play or pause, next, previous, stop, volume up or down, mute, a number of times |
| Press keys | A key combination (Ctrl+Alt+T, Win+D, several in a row) or text typed into the window in front, any language. Windows does not let it reach programs that run as administrator |
| Lock the computer | The same as Win+L |
| Put the computer to sleep | Armonico stops listening until the computer wakes |
| Show the desktop | The same as Win+D |
| Web request (webhook) | GET, POST or PUT to an address, with headers and a JSON, text or form body: IFTTT, Home Assistant webhooks, Node-RED |
| MQTT message | Any topic, through the broker of the Smart home page |
| Windows notification | A notification next to the clock |
| Wait | A pause before the next action |

In the text of a message, a notification, a webhook or an MQTT payload, `{shortcut}`, `{keys}`, `{time}` and `{date}` are replaced when the action runs. A list that is still running when its shortcut is played again is skipped that time.

### Run a command, and running a shortcut by name

"Run a command" runs anything on the PC with the user's permissions, so it is guarded three ways:

- It is off until Settings, Shortcut actions, "Allow the Run a command action" is turned on, after a warning.
- It can only be set up in the Armonico window on the PC. A shortcut's actions are never changed from Telegram or MQTT.
- It runs only when the shortcut is played on the keyboard. A shortcut started by name skips it, and the answer says so.

A shortcut is started by name, without the piano, with `/run <name>` in Telegram or `run|<chat>|<name>` on `piano/shortcut/cmd`. It then does what playing it does: it goes to Home Assistant (unless that is off for it) and its actions run, except "Run a command".

## Notifications and the practice reminder

Settings, Notifications and reminders. Notifications are Windows toasts that stay in the notification center; where toasts are not available, the tray icon's balloon is shown instead. Each kind has its own switch:

| Kind | When |
|---|---|
| The alarm | The alarm starts, on the keyboard or through the speakers |
| Keyboard unplugged or back | The keyboard leaves or returns |
| A new version | Once for each new version |
| The practice reminder | At the reminder's time |
| Songs started from elsewhere | A song started from anywhere but the window, the tray menu or the Jump List: Telegram, MQTT, a shortcut |
| A finished lesson | A lesson ends |
| Errors | Armonico restarted after an error, or another program reads the Telegram bot |

**The practice reminder** comes every day at a set time, only on days when nothing was played yet: any key on the keyboard or on the screen counts. It comes as a Windows notification, as a Telegram message, or both.

## Next to the clock: the tray, the Jump List and closing

**The tray menu** (right-click on the icon next to the clock):

| Item | Action |
|---|---|
| Open Armonico | Shows the window |
| Songs | Plays a song from the list |
| Stop | Stops the song or the alarm |
| Alarm | Shows the next alarm (time and day) and turns it on or off |
| Mute shortcuts | Turns the shortcuts off and on again |
| Exit | Ends Armonico |

**The Jump List** (right-click on Armonico's taskbar button) has "Start a lesson", "Stop" and "Play last song". A task reaches the copy that already runs; a second copy of Armonico never starts.

**Closing the window.** The first time the window's X is pressed, Armonico asks: keep running in the background (the window closes, and the alarm, the shortcuts and Telegram keep working) or exit. "Remember my choice" keeps the answer, and Settings, "Closing the window" changes it later.

After an error Armonico starts again by itself, at most 3 times in 10 minutes, and says so in a notification. After that it stays closed and asks to be opened from the Start menu.

## Lessons

The lessons are the lesson engine of the Linux version, the same Python program, carried inside Armonico.exe with a private Python. On the first start it is unpacked to `%LOCALAPPDATA%\Armonico\engine`, and then runs in the background without a window while Armonico runs. It talks to Armonico over a broker of its own on 127.0.0.1 only, so nothing about it is reachable from the network unless the network access described below is turned on.

"Lessons" in the header opens the lesson screen: in a window of its own when the WebView2 Runtime is present, otherwise in the default browser. The "Today's lesson" card on the home page continues the song of the last lesson. The lessons themselves, the method, the profiles and the scoring are those of the Linux version, described in [learning-method.md](learning-method.md).

### Lessons on phones and tablets

Settings, General, "Lessons on phones and tablets" opens the lesson screen to the home network. It is off by default, and the lesson engine itself never listens on the network: Armonico.exe passes the pages on.

| Item | Details |
|---|---|
| Address | `http://<this PC>:8099/`, or the next free port up to 8104 |
| Getting there | "How to connect" shows the address, a QR code for it, the 6-digit code and the status screen |
| The code | Each device enters it once. "New code" draws another; devices already signed in stay in. This PC needs no code |
| Firewall | The first time, Windows asks whether Armonico may accept connections. Armonico explains it first; the answer that lets phones in is "Private networks", then "Allow access" |

## Smart home

The Smart home page holds the MQTT connection (broker address, port, user, password), the Telegram bot and the two wizards. The MQTT topics are the ones of the Linux version, listed in [mqtt.md](mqtt.md), under a root of their own: `pianoWindows/` instead of `piano/`, as the Armonico Pi has `pianoDevice/` and the Android app `pianoAndroid/`. So a PC, a Raspberry Pi with the Linux version and a phone can share one broker and one Home Assistant without mixing. This page writes `piano/` as mqtt.md does; on Windows read `pianoWindows/`. Armonico listens to `piano/play`, `piano/alarm/set`, `piano/stop`, `piano/pause`, `piano/game/cmd`, `piano/shortcut/cmd` and `piano/log/control`.

### The Home Assistant wizard

"Set up Home Assistant" runs what the Linux installer does, step by step:

| Step | What happens |
|---|---|
| Find | Home Assistant is looked for on the network; one is picked, or an address typed. Without a port, 8123 is tried and then 80 |
| Token | One long-lived access token, kept in memory only and never saved |
| Broker and package | Where Home Assistant has apps: the Mosquitto broker app is installed and started, gets a login of its own for this PC (`armonicowindows`), and the MQTT integration is added. Where it has none (Container or Core): the broker it already uses, or Armonico's built-in broker. Then the package of `pianoWindows/` (29 sensors under one device named Armonico Windows, `sensor.armonico_windows_status` and the rest, 6 helpers, 5 automations) and 3 blueprints (alarm clock, shortcut, practice reminder) |
| Telegram | Who reads the bot: Armonico or Home Assistant |
| Setting up | Every step shows up as it finishes, in one to five minutes |
| Done | Armonico's MQTT settings point at the broker, and the token should be deleted in Home Assistant |

Anything the wizard replaces in Home Assistant is copied to `%LOCALAPPDATA%\Armonico\ha-backup` first. A broker on which another PC with Armonico for Windows already reports is refused: both would use the `pianoWindows/` topics. A Raspberry Pi with the Linux version, an Armonico Pi or a phone on the same broker is fine, since each has its own root. [home-assistant.md](home-assistant.md) describes the package and the blueprints.

**The built-in broker.** A Home Assistant without a broker can use Armonico as the broker, on port 1883 of the PC, with a login of its own (the password is kept encrypted). The wizard starts it and adds the MQTT integration; "Built-in broker for Home Assistant (port 1883)" on the Smart home page turns it on and off. Windows Firewall needs a rule for it, "Armonico MQTT", for private networks only, which takes one UAC prompt; when the prompt is declined, the page shows the `netsh` command to run as administrator. Home Assistant sees the piano only while the PC and Armonico are on.

**Who runs the Telegram bot.** One bot can be read by one program only; a second reader gets `409 Conflict` from Telegram and commands get lost.

| Choice | How it works |
|---|---|
| Armonico on this PC (recommended) | Armonico answers the bot itself, also when Home Assistant is off. Nothing about Telegram is set in Home Assistant |
| Home Assistant | Home Assistant reads the bot and passes the commands over MQTT (`piano/shortcut/cmd`, `piano/game/cmd`, `piano/log/control`), as on Linux. `/run` and `/help` (and `/start`) go the same way, through `piano/shortcut/cmd`. The wizard can turn off Armonico's own reader, and writes the admin secret into the Telegram automation so `/pianocode` and `/pianoprofile` pass. Needs the PC and Home Assistant both on |

When both read the same bot anyway, the event list and a notification say so.

## Telegram

The Telegram wizard on the Smart home page does what `armonico telegram` does on Linux: the bot made in BotFather, its token checked, the description, command menu and picture in English and Hebrew, the chats allowed to use it (found from a `/start` sent to the bot), and a test message. "Find my chat" on the Smart home page adds a chat later the same way. Armonico's own bot then reads Telegram with long polling, so it needs no open port. Messages from chats that are not allowed get no answer, and commands older than 2 minutes (sent while the PC was off) are skipped.

The commands are those of [telegram.md](telegram.md), in the same order in the menu, and the same list serves every piano: a word after a command names the piano, and on Windows that word is `windows` (`/pianostatus windows`). A command that names another piano (`device`, `android`, `piano`) is left to it, also on Armonico's own bot. There are two commands more:

| Command | On Windows |
|---|---|
| `/pianostatus` | Keyboard, player (with who started the song), alarm, last shortcut |
| `/pianoreset` | The full recovery of the keyboard (see [The stuck keyboard](#the-stuck-keyboard)): close the ports, reopen, send the unstick messages. The first answer comes at once and the result when it ends. There are no services to restart and no USB reset from far away |
| `/pianoprofile`, `/pianocode` | Passed to the lesson engine with Armonico's admin secret, as Home Assistant does on Linux |
| `/showlog`, `/stoplog` | The live log in this chat, on and off (see [The live log](#the-live-log)) |
| `/run <name>` | Windows only: runs a shortcut by its name, without the piano |
| `/help` | Windows only: the list of commands |

Answers follow Armonico's language. Hebrew lines start with a right-to-left mark and end with their emoji, as on Linux.

### Automatic messages

The Smart home page chooses what the bot sends by itself to every allowed chat:

| Message | Default | When |
|---|---|---|
| Keyboard stuck | On (as on Linux) | The keyboard needs a power-cycle, and when it is back |
| Lesson summary | Off | A lesson ends: the song, the minutes, the last full run's score |
| Keyboard unplugged | Off | The keyboard leaves, and when it returns, with how long it was away |
| Weekly summary | Off | Saturday after 20:00, once: minutes at the piano, new parts, the streak |

When Home Assistant runs the bot, the same messages go through `piano/shortcut/reply` (and `piano/alert` for the stuck keyboard), which the package forwards.

### The live log

The live log mirrors what happens to `piano/log` while it is on, as the Linux bridge does. `/showlog` turns it on and also sends it to that chat; `/stoplog` turns it off. `start` and `stop` on `piano/log/control` do the same for `piano/log` only (Home Assistant's own `/showlog` uses this and forwards the lines).

| Item | Details |
|---|---|
| Lines | Armonico's log (`armonico.log`, without the bot's own lines) and what Armonico reports: keyboard connected, disconnected, stuck or back; songs and the alarm starting and stopping, and who started them; shortcuts recognized; the keys played, gathered into one line a second. Each line ends with the time, and a line that repeats the one before it is skipped |
| Language | English, like the bridge's log |
| Rate | At most 10 lines a second on `piano/log`, with up to 50 lines waiting their turn. The chat gets one message every 3 seconds with at most 25 lines. What does not fit becomes one "… N more lines" line |
| Off | Only by `/stoplog` or `stop`. The log is off again when Armonico starts |

## The stuck keyboard

A keyboard that stops answering is noticed and brought back without a button, the same ladder as the Linux watchdog:

| Stage | What happens |
|---|---|
| Noticed | The keyboard leaves and comes back again and again, it is listed but cannot be opened, Windows has the device but its MIDI port is gone, or it sent Active Sensing and went quiet while connected |
| Steps 1 and 2 | Silent recovery: close the ports, list the devices again, reopen, and send the unstick messages (end of SysEx, GM System On, and on all 16 channels controllers reset, volume, expression, sustain off and all notes off) |
| Step 3 | Once: a restart of the keyboard's USB device with PnPUtil. It needs administrator rights, so Windows shows one UAC prompt. Never more often than every 30 minutes, not again for 6 hours after the prompt was declined, and never with "Restart a stuck keyboard by itself" (Settings, Keyboard) turned off |
| Last | `piano/status` "stuck", a `piano/alert`, a message on screen and the Telegram message: turn the keyboard off and on again (or unplug the USB cable) |

When it is healthy again after an alert, `piano/alert` says "The keyboard is back." as on Linux. A port held by another program is not a stuck keyboard and is only written to the log, because restarting the device would break that program. `/pianoreset` and `reset` on `piano/shortcut/cmd` run the silent recovery at once and never bring up the UAC prompt, since nobody may be at the PC to answer it. Each step is written to `%LOCALAPPDATA%\Armonico\keyboard.log`.

## Backup, restore and diagnostics

**Backup** (Settings, Backup) writes one ZIP, `Armonico-backup-<date>.zip` by default, with `armonico.ini`, the shortcuts and their actions, the songs, and the lesson engine's data (profiles, progress, history, recordings and the lesson screen's settings). Passwords and the bot token are encrypted for this Windows user and open only on this PC, so they are left out, and the window lists them.

**Restore** takes such a ZIP, asks first, replaces the settings, shortcuts, songs and lesson progress, and starts Armonico again. What was left out of the backup is listed, to be entered again on the Smart home page.

**Diagnostics** ("Create diagnostics file") saves one ZIP on the Desktop with the logs, the settings with passwords and tokens hidden, the shortcuts file, and what the PC is (Windows, .NET, the MIDI devices). It is the file to attach to a bug report.

## Updates

Armonico checks the [latest release](https://github.com/vestacorelabs/armonico/releases/latest) on GitHub once a day: about a minute after it starts, when the last check is more than a day old, and then every 24 hours while it runs. The check sends GitHub nothing beyond the request itself (the address of the connection and "Armonico/<version> (Windows)" as the program name). A release that has no Windows files is ignored.

When there is a newer version, nothing is installed. A gold dot appears on Settings in the header, a notification appears once for that version, and Settings, General, Updates shows "Version 1.2 is available" with an "Update" button. "Check now" asks GitHub at once. The lesson screen's footer offers the same update.

"Update" shows the version and the start of its release notes, and asks before doing anything. After "Update" in that window:

1. The file for this kind of copy and this processor is downloaded: the installer for an installed copy, the portable ZIP for a portable one, and the arm64 build on Windows on ARM.
2. It is checked against `SHA256SUMS-windows.txt` from the same release. A file that does not match, or a release without that list, is not installed.
3. An installed copy runs the installer silently. Armonico closes, the installer replaces the files and starts Armonico again. An installation for all users asks for administrator approval at this point.
4. A portable copy replaces the files in its own folder (the running `Armonico.exe` is renamed to `Armonico.exe.old` first, since Windows does not allow overwriting a running program) and starts the new one, which removes the old file.

Settings, songs, shortcuts and progress are kept through every update. The lesson engine is unpacked again when its version changes.

GitHub allows 60 requests an hour per internet address without a login. A refused check says when the next one works, and the daily check tries again later by itself.

The automatic check can be turned off with `update_auto=0` in `%LOCALAPPDATA%\Armonico\armonico.ini` (Armonico closed while editing). "Check now" still works.

## Where the files are

| Path | Contents |
|---|---|
| `%LOCALAPPDATA%\Programs\Armonico` or `C:\Program Files\Armonico` | The installed program: `Armonico.exe`, the bundled songs, `shortcuts.conf` as an example, the license files and the uninstaller |
| `%LOCALAPPDATA%\Armonico\armonico.ini` | Settings, one `key=value` per line. Passwords, the bot token and the admin secret are encrypted |
| `%LOCALAPPDATA%\Armonico\songs` | The songs. Any `.mid` file put here appears in the list |
| `%LOCALAPPDATA%\Armonico\shortcuts.conf` | The shortcuts, in the format of the Linux version |
| `%LOCALAPPDATA%\Armonico\shortcut-actions.json` | The actions of each shortcut |
| `%LOCALAPPDATA%\Armonico\logs` | `armonico.log`, at most 1 MB per file and three files |
| `%LOCALAPPDATA%\Armonico\keyboard.log` | The stuck keyboard's steps |
| `%LOCALAPPDATA%\Armonico\engine` | The unpacked lesson engine, replaced when its version changes |
| `%LOCALAPPDATA%\Armonico` (the rest) | The lesson engine's data: profiles, progress, history, recordings and the lesson screen's settings, in the same files as `/var/lib/armonico` on Linux |
| `%LOCALAPPDATA%\Armonico\ha-backup` | What the Home Assistant wizard replaced |
| `%LOCALAPPDATA%\Armonico\webview2` | The lesson window's browser profile |
| `%LOCALAPPDATA%\Armonico\updates` | A downloaded update, until it is installed |
| `%TEMP%\.net\Armonico` | Native libraries .NET unpacks from Armonico.exe at start |
| `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`, value `Armonico` | "Start with Windows" |

Data is never kept next to Armonico.exe: Program Files cannot be written without administrator rights, and a portable folder can be moved or replaced.

## Uninstall

Settings, Apps, Armonico, Uninstall (or "Add or remove programs" on Windows 10).

Before anything is removed, the uninstaller offers to save a backup of the songs and settings on the Desktop, with "Yes" as the default (Armonico.exe writes it, `--backup <folder>`). When the backup cannot be created, it asks "The backup could not be created. Uninstall anyway?", with "No" as the default; "No" ends the uninstall and nothing is removed. Then it removes everything Armonico put on the PC, the way `--purge` does on Linux:

- the program folder, the Start menu and Desktop shortcuts, and the entry in Apps;
- `%LOCALAPPDATA%\Armonico` with the settings, songs, shortcuts, the lesson engine and its progress, the WebView2 profile and any downloaded update;
- `%TEMP%\.net\Armonico`;
- the "start with Windows" value;
- the firewall rules of Armonico: "Armonico MQTT" and the ones Windows made for Armonico.exe when it asked about the network. Removing them takes administrator rights, so Windows shows one UAC prompt when there are any.

A silent uninstall (`unins000.exe /VERYSILENT`) skips the backup question and removes everything.

An uninstall for all users removes the data of the Windows user who runs it. Other users who ran Armonico on the same PC keep their own `%LOCALAPPDATA%\Armonico` until they delete it.

Two things stay, because they are not Armonico's: the WebView2 Runtime, which is part of Windows and used by other programs, and what the Home Assistant wizard set up inside Home Assistant (the piano's login, the package, the blueprints). [home-assistant.md](home-assistant.md) says where to remove those.

**Portable:** "Exit" from the icon next to the clock, Settings, General, "Start with Windows" off if it was on, then delete the `Armonico` folder and `%LOCALAPPDATA%\Armonico`.

## SmartScreen and code signing

Armonico for Windows is not code-signed yet. Signing through the [SignPath Foundation](https://signpath.org/), which signs open source projects for free, is planned ([signing.md](signing.md)); until then, Windows SmartScreen shows "Windows protected your PC" for the installer and for `Armonico.exe` from the portable ZIP. "More info" and then "Run anyway" starts it. A browser can also warn that the file "is not commonly downloaded".

SmartScreen warns because the files are unsigned and new. The files are built by GitHub Actions from this repository ([windows-release.yml](../.github/workflows/windows-release.yml)), and their checksums are in `SHA256SUMS-windows.txt` on the release. Once signing is in place, the files carry the signature of SignPath Foundation, and the warning goes away as the certificate builds up reputation. [code-signing-policy.md](code-signing-policy.md) describes the policy.

## Limitations

- The alarm, the shortcuts and Armonico's own Telegram bot work only while Armonico runs, and the alarm only when the PC is awake or a wake timer can wake it (not on every Modern Standby laptop).
- A MIDI input can be open in one program at a time, unless Windows MIDI Services shares it.
- One Telegram bot has one reader: Armonico or Home Assistant, not both.
- Two PCs with Armonico for Windows cannot share one Home Assistant, since both use the `pianoWindows/` topics.
- The built-in broker serves Home Assistant only while the PC and Armonico are on.
- "Press keys" does not reach programs that run as administrator.
- "Run a command" runs only from the keyboard, never by name, Telegram or MQTT.
- `/pianoreset` reconnects the keyboard; it does not restart the device's USB port (that needs a UAC prompt, which is never shown for a request from far away).
- The live log is in English and is off after every start.
- Passwords and the bot token are not part of a backup.
- There is no `armonico` command line; the window, the tray menu, the Jump List, Telegram and MQTT take its place.
- The ARM64 build is not yet tested on hardware.
- The files are not code-signed yet (see above).

## What differs from Linux, and why

| Linux | Windows | Why |
|---|---|---|
| Two services (bridge, lessons) under systemd, set up by `install.sh` | One program next to the clock, with the lesson engine started inside it | On a desktop PC people expect one program to install, start and close |
| The bridge and the engine open the keyboard through ALSA, both at once | Armonico opens the keyboard and passes it to the engine over its private broker (`MIDI_TRANSPORT=mqtt`) | A MIDI input on Windows can be open in one program only |
| An MQTT broker is required, even without Home Assistant | No broker is needed: the engine has its own on 127.0.0.1, and MQTT is optional | The program and the engine run in one place, so they need no network between them |
| Lesson screen on port 8099 for the whole network, with a code | On this PC only until "Lessons on phones and tablets" is turned on | A laptop moves between networks; a Pi next to the keyboard does not |
| Telegram through Home Assistant's integration | Armonico reads the bot itself; Home Assistant can take it over | Telegram then works on a PC without Home Assistant |
| `/pianoreset` restarts the broker, the bridge and the engine and resets the USB device | `/pianoreset` reconnects the keyboard and unsticks it | There are no services to restart, and a USB restart needs a UAC prompt |
| Shortcuts go to Home Assistant | Shortcuts also run actions on the PC, and `/run` starts one by name | A desktop PC can do things a Pi next to the keyboard cannot |
| The `armonico` command and its terminal tools | The window, the tray menu, Telegram and MQTT | There is no terminal side to a Windows desktop program |
| `/update` and `armonico update` run `setup/update.sh` as root | The Update button, the installer or the portable swap | The same release and the same checksum rule, the Windows way of replacing a program |
| Settings in `/etc/armonico/config.env`, data in `/var/lib/armonico` | `%LOCALAPPDATA%\Armonico` | Per-user data, the Windows convention |
| The watchdog resets the USB device and runs unstick scripts | The same ladder, with the USB restart through PnPUtil after one UAC prompt | Restarting a device on Windows needs administrator rights |
| `--uninstall` and `--purge` | The uninstaller, which always purges (after the backup offer) | A Windows uninstall is expected to leave nothing behind |

The lesson engine, the MQTT topics, the Home Assistant package and blueprints, the Telegram commands, the shortcuts file format and the songs are the same files on both.

## Building from source

[windows/README.md](../windows/README.md) describes the project, the lesson engine build, the installer and the release workflow.
