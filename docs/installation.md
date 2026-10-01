# Installation

This page is the full reference. For a first setup, step by step and with pictures, there is the [Setup Guide](setup-guide.pdf) (PDF).

## Requirements

| Item | Details |
|---|---|
| System | Debian 12 or newer, Ubuntu 22.04 or newer, or Raspberry Pi OS (Bookworm or newer, 32 or 64 bit), with or without a desktop. systemd must be running. Debian 11 and Raspberry Pi OS Bullseye reached their end of life on 31 August 2026: the installer still runs there, with a warning, and they are not tested |
| CPU | Any. 64-bit PCs (amd64) and 64-bit ARM (arm64) are the main targets, and 32-bit ARM (armhf) works too |
| Memory | 512 MB or more |
| Storage | 300 MB free during the install. About 100 MB stay in use, more when a Python package had to be compiled (see below), plus the songs |
| Keyboard | Any class-compliant USB MIDI keyboard with 12 to 88 keys (one octave and up). See [hardware.md](hardware.md) |
| MQTT broker | Required, also without Home Assistant, because the two services talk through it. The installer can install one on the machine, or use an existing one such as the Mosquitto broker app in Home Assistant. See [Choosing a setup](#choosing-a-setup) |
| Network | Internet access during the install, for the system and Python packages |

Home Assistant and the Telegram bot are optional. [Without Home Assistant](#without-home-assistant) lists what works without them.

### Machines

| Machine | Status |
|---|---|
| Virtual machine (Proxmox, VirtualBox, VMware) with USB passthrough, 2 GB RAM | Tested: Debian 13 and Ubuntu Server 26.04 guests on Proxmox VE 9.2.21 |
| Mini PC or any x86 computer | Supported |
| Raspberry Pi 4 (8 GB) | Tested on Raspberry Pi OS 64-bit, desktop and Lite |
| Raspberry Pi 5 | Supported |
| Raspberry Pi 3 and Zero 2 W | Not recommended. It installs and runs, but slowly, and the install takes longer. Use a Pi 4 or newer |
| Raspberry Pi 1, 2 and Zero W (armv6 and armv7, 512 MB) | Not recommended and not tested. Expected to run slowly on 32-bit Raspberry Pi OS. Use a Pi 4 or newer |
| The Android app | The bridge, the lessons and the alarm as an app, no Linux needed. See [android.md](android.md) |
| Termux on Android | Not supported. Android gives apps no access to ALSA MIDI devices and has no systemd |
| Rooted Android phone, Debian container with systemd (Droidspaces) | Tested on one phone, with limits of memory and delays. See [hardware.md](hardware.md#linux-on-android) |
| Windows, macOS | Not supported directly. A Linux virtual machine with the keyboard passed through works |

The table is for the regular install. The Armonico Pi device is made for a Raspberry Pi 4 or newer, see [armonico-pi.md](armonico-pi.md#what-it-needs).

### The CPU and the Python packages

The code is bash and Python, the same on every CPU, and apt picks the right system packages by itself. The one part with compiled code is `python-rtmidi`, the MIDI library of the lesson engine. The installer checks the CPU and the Python version:

| CPU | Python | What happens |
|---|---|---|
| amd64, arm64 | 3.8 to 3.12 | A ready-made package comes from PyPI |
| armv7l, armv6l (32-bit Raspberry Pi OS) | any | A ready-made package comes from piwheels.org. It needs JACK's library (`libjack-jackd2-0`), which the installer adds when it is missing |
| any other, or Python 3.13 and newer (Debian 13, Ubuntu 26.04) | | It is compiled on the machine: about 10 seconds on a PC, a few minutes on a Raspberry Pi 3. The compiler and headers are installed for this, about 250 MB |

On Raspberry Pi OS Lite, with no desktop, everything runs over SSH. The setup screen opens in a browser on any other device in the network, or the setup runs in the terminal with `--cli`.

## Choosing a setup

The installer asks one question about the broker. The answer depends on what is already there:

| Situation | Answer in the installer | Then |
|---|---|---|
| Home Assistant OS or Supervised, with an access token | The "Set Home Assistant up now?" question comes first. Answer yes | The installer installs the Mosquitto app, makes the piano's user, and sets everything up in Home Assistant, with nothing to type. Details in [home-assistant.md](home-assistant.md#the-short-way-one-token) |
| Home Assistant with the Mosquitto broker app, no token | 1, an existing broker | The broker address is the Home Assistant machine, and the user is a Home Assistant user made for the piano. Details in [home-assistant.md](home-assistant.md#the-broker-in-home-assistant) |
| Another broker on the network | 1, an existing broker | Its address, port, user and password |
| No broker and no Home Assistant | 2, install one here | Nothing to fill in. Mosquitto is installed on the machine with a random password, and the setup goes on to the keyboard |

A broker installed by option 2 answers on the machine itself only (port 1883, and 9001 for websockets). Both require a login. The [status screen](status-screen.md) reads the piano through the lesson engine, so it needs neither. To let Home Assistant on another machine use this broker, change the line `listener 1883 127.0.0.1` in `/etc/mosquitto/conf.d/armonico.conf` to `listener 1883`, without the address, and restart Mosquitto, or use Home Assistant's own broker (option 1) instead. A second `listener 1883` line next to the first stops Mosquitto from starting, since both ask for the same port:

```bash
sudo sed -i 's/^listener 1883 127.0.0.1 *$/listener 1883/' /etc/mosquitto/conf.d/armonico.conf
sudo systemctl restart mosquitto
```

The login and the rules stay the same. Its user is `piano`, and the password is in the settings file:

```bash
sudo grep MQTT_PASS /etc/armonico/config.env
```

A second user for Home Assistant keeps the two passwords apart. The rule file (`/etc/mosquitto/armonico.acl`) already lets a user named `ha` read and write the piano's topics and Home Assistant's own, and the piano announce its sensors; only the login has to be made:

```bash
sudo mosquitto_passwd /etc/mosquitto/armonico.passwd ha
sudo systemctl restart mosquitto
```

`mosquitto_passwd` then warns that the owner of the file is not root. The warning is expected, and the file stays owned by `mosquitto`, because the broker cannot open a password file owned by root.

When a broker already listens on port 1883 of the machine, option 2 installs nothing, and the setup uses that broker at `127.0.0.1`. The exception is the broker of a first install that stopped before its setup was saved: its settings in `/etc/mosquitto/conf.d/armonico.conf` are this program's, so a new run, and `--reconfigure`, take that broker again with new logins instead of asking.

With a Home Assistant on another machine and the broker of option 2, the installer does not set the sensors, automations and Telegram up in Home Assistant: the broker answers this machine only, and Home Assistant cannot reach it. It says so in one line. The changed `listener 1883` line above, or option 1, makes it possible.

## Without Home Assistant

| Works | How |
|---|---|
| Lessons, songs, recordings | The lesson screen at `http://<machine>:8099`: lessons, MIDI uploads, the song search, replays. A device enters the screen code once and is remembered for 14 days |
| Playing a song, the other terminal commands | `armonico play ode_to_joy` on the machine, or `mosquitto_pub ... -t piano/play -m ode_to_joy` from any computer on the network |
| Alarm clock | A line in root's crontab (`sudo crontab -e`), shown below |
| Shortcuts | Recognized and published to `piano/shortcut`. Any MQTT tool, such as Node-RED, can act on them |

| Needs Home Assistant | Why |
|---|---|
| Telegram commands | The bot runs as Home Assistant automations |
| Shortcuts that run automations | The actions live in Home Assistant |
| The alarm blueprint with retries | It is a Home Assistant blueprint |

An alarm at 07:00 on weekdays, with the login read from the settings file:

```
0 7 * * 1-5  armonico play ode_to_joy
```

`armonico` reads the settings itself, so no password is typed on a command line where
`ps` would show it to every other user on the machine. Where `mosquitto_pub` is used
directly, its own configuration file carries the login instead of the arguments:

```
# ~/.config/mosquitto_pub, mode 0600
-u piano
-P the-password
```

The time follows the machine's clock and time zone (`timedatectl`).

## Install

```bash
git clone https://github.com/vestacorelabs/armonico.git
cd armonico
sudo ./install.sh
```

### The steps

1. **Checks.** The system is Debian based, systemd is running, and every file of the repository is in place. Nothing changes before these checks pass.
2. **Keyboard check.** Only `alsa-utils` and `python3` are installed at first, and then the installer looks for a keyboard. When it finds one, it offers to play classical music on it while the rest installs (on the first install only: an update asks nothing). Any key stops the music, which shows that both directions of the USB link work. The pieces are listed in [setup/music/SOURCES.md](../setup/music/SOURCES.md).
3. **System packages.** `mosquitto-clients`, `python3-venv` and a few small tools. The installer notes which packages were not there before, so `--purge` can later remove those and no others.
4. **Service user.** A system user named `armonico`, with no login and no password, in the `audio` group. The services never run as root, and neither does the setup screen: the installer starts it as this user. The user who ran `sudo` joins the `armonico`, `adm` and `systemd-journal` groups, which allows the `armonico` command and its logs without `sudo` from the next login. In the current terminal, `newgrp armonico` makes the group active at once. Commands that change the system (`restart`, `update`, `reconfigure`, `uninstall`, `purge`, `integrations`) ask `sudo` for the password by themselves, so `sudo` need not be typed in front of them. The groups added here are noted in `/etc/armonico/system-changes`, and `--uninstall` and `--purge` take the user out of them again; a group the user was already in stays.
5. **Program files and the Python environment.** The code goes to `/opt/armonico`, and a Python virtual environment is built there with `mido`, `python-rtmidi` and `paho-mqtt` 2. The virtual environment exists because not every distribution packages `paho-mqtt` 2. `zeroconf` is added after them, in a call of its own: it is used only to find Home Assistant on the network, and a failure there gives a warning and the install goes on. The `armonico` command is installed as `/usr/local/bin/armonico`.
6. **Settings.** On a first install only. First the time zone (below), then the search for Home Assistant (below), then the broker (see [Choosing a setup](#choosing-a-setup)), and then the one-time setup screen in the browser (below). With no MIDI keyboard connected, the setup offers to go on without one: everything else is installed, and `sudo armonico reconfigure` sets the keyboard up once it is connected.
7. **Services.** `armonico-bridge` and `armonico-lessons` start and are enabled at boot. The MQTT recorder, `armonico-recorder`, is installed too, but stays off until `sudo armonico record on`.

### The time zone

Lessons, the practice streak and the alarm clock count days on the machine's clock. With a wrong time zone every day starts at the wrong hour: the streak rolls over at the wrong moment, and an alarm from cron rings at another time. Raspberry Pi OS is often left on UTC. The installer shows the current zone and time. Enter keeps it, and a name such as `Europe/London` changes it through `timedatectl`, which is the system's own setting and stays after a restart. It can be changed later with `sudo timedatectl set-timezone Europe/London`.

### Finding Home Assistant

Home Assistant publishes itself on the network under the mDNS service name `_home-assistant._tcp.local.`, and its answer carries the version, the location name and the internal address. The installer listens for a few seconds, and a Home Assistant in a container on the same machine is found by port 8123 of localhost instead. What comes back becomes the suggested broker address in the terminal and in the setup screen, and port 1883 on that address is opened once to see whether the Mosquitto broker app answers there.

The broker app publishes nothing over mDNS, and its logins are Home Assistant user accounts that cannot be read from outside, so a user name and a password are asked for in every case. A suggested address can be replaced.

mDNS stays inside one network: a Home Assistant on another VLAN or subnet, or behind a router or access point that blocks multicast, is not seen. Then the question "Set Home Assistant up now?" takes the address by hand, and the setup goes on as if it had been found. If Home Assistant is on another VLAN or subnet, the router has to route between the two networks, and its firewall has to let this machine reach Home Assistant on port 8123 (the web page and its API) and port 1883 (the broker), with replies allowed back. A switch or access point with client isolation also blocks it, and has to allow the two devices to talk.

### The ports

The setup screen uses 8098 and the lesson screen 8099, both over HTTP, which is TCP. A
machine that already runs other things may well have one of them. Before anything opens a
port, the installer asks the question the server itself will ask: it tries to bind the
port on every address and sees whether the system allows it. That catches the case a
simpler check misses, where another service holds the port on one address only and answers
nothing on localhost while still blocking a listener.

When a port is taken, the installer says so, names what holds it where the system can tell,
and offers the first free port from ten above. Another number can be typed instead. The
lesson screen's port is kept in `LESSON_UI_PORT` in `config.env`, so it survives a
reconfigure and an update, and the address printed at the end is the one that is listening.

Neither port belongs on the internet. A port forward to 8099 on a router hands the keyboard,
the practice history and the backup to whoever finds it.

### The setup screen

The terminal shows an address and a 6-digit code:

```
  Open in a browser on any device in the same network:

      http://192.168.1.20:8098

  One-time code:  482913
```

After the code, the screen has three steps:

1. **MQTT broker.** Address, port, user name and password. The connection is tested before the next step opens, and saving needs a test that passed with the values being saved. An empty password keeps the saved one only for the saved address and user.
2. **Keyboard.** The connected MIDI keyboards are listed, and the one saved has to be connected. After one is picked, its lowest key and then its highest key are pressed. That confirms the right device and measures the keyboard, so any size works. Then **Choose the stop** waits for one press: any key of the measured keyboard, or the sustain pedal. That becomes the stop, which stops the alarm and anything else that is playing. The terminal setup asks the same, right after the measuring.
3. **Save.** An optional field takes extra names for the lesson screen (`LESSON_HOSTS`), for a reverse proxy such as Caddy or a name in the local DNS. The lesson screen always asks for its code; turning that off is `sudo armonico code off`. The setup screen starts in English, and the language button changes it.

When the broker was installed on this machine, no Home Assistant steps follow. When Home Assistant is used, the card at the top of step 1 shows whether its broker answers, checked again each time the page asks. Home Assistant and Telegram are not part of this screen. They connect to the same broker. Home Assistant is set up by the installer, or by the steps this screen shows; Telegram by `armonico telegram`. After saving, the screen shows what comes next, with links to the guides.

The button at the top switches the setup page itself between English and Hebrew. It does not choose the piano's language: the lesson screen and the Telegram answers start in English, and the flag menu on the lesson screen changes them from then on.

Once saved, the installer goes on in the terminal and the page can be closed. A setup screen left unused for 15 minutes stops; each use (the page opened, a step done) starts the 15 minutes again. Five wrong codes in a row from one device pause that device for a minute; the others can still enter the code.

### Setup in the terminal

On a machine with no browser nearby, the same steps run as questions in the terminal:

```bash
sudo ./install.sh --cli
```

### On the Armonico Pi device

The device's own keys, sound and screen come with `--device`, which also works with `--cli`. It finds by itself whether it runs on a Raspberry Pi, in a Linux container on Android or on a regular Linux machine. Details in [armonico-pi.md](armonico-pi.md).

```bash
sudo ./install.sh --device
```

## Files on the machine

| Path | Contents | Owner and permissions |
|---|---|---|
| `/opt/armonico/` | The code, the Python virtual environment, and a copy of `install.sh` for `armonico reconfigure`, `uninstall` and `purge` | root, read-only for the services |
| `/opt/armonico/VERSION`, `/opt/armonico/REPO` | The installed version, and the GitHub repository updates come from | root |
| `/usr/local/bin/armonico` | The `armonico` command | root |
| `/etc/armonico/config.env` | Settings, including the MQTT password | root, group `armonico`, `640` |
| `/etc/armonico/secrets.env` | The Home Assistant and Telegram tokens, only when you answered yes to keeping them for updates | root, `600` |
| `/run/armonico/ha.env` | Home Assistant's address and token only, copied from the line above when the lesson engine starts, for the smart home page | the armonico user, `600` |
| `/etc/armonico/source_dir` | The folder the project was unpacked in, so `uninstall` and `purge` can remove it | root, `600` |
| `/etc/armonico/installed-packages` | The system packages the installer added, for `--purge`. The only file `--uninstall` leaves behind, so a later `--purge` can still remove them, Mosquitto included. A new install that finds Mosquitto on this list, with no other settings in `/etc/mosquitto/conf.d`, takes it back with new logins | root, `600` |
| `/etc/armonico/broker.env` | Left by `--uninstall` only when the broker did not answer and its retained messages could not be cleared: the broker's address and login, so a later `--purge` clears them, and then deletes it | root, `600` |
| `/etc/armonico/system-changes` | What the installer changed in the system outside its own folders, with the state from before: the groups it added the user to, the pip cache when it made it, and on the Armonico Pi the user units it enabled for everyone, greetd's state and the saved ALSA levels. `--uninstall` and `--purge` put back what is listed, and nothing else | root, `600` |
| `/var/lib/armonico/shortcuts.conf` | Shortcuts | service user |
| `/var/lib/armonico/lessons.json`, `history.json` | Lesson progress and history of the first profile | service user |
| `/var/lib/armonico/settings.json`, `volume`, `last_chat` | Lesson screen settings: the language, and the first profile's pace, colors and labels | service user |
| `/var/lib/armonico/profiles.json` | The profiles, the active one, and each PIN as a salted hash | service user, `600` |
| `/var/lib/armonico/profiles/<id>/` | Every profile except the first: its own progress, history, settings and recordings | service user |
| `/var/lib/armonico/songs/` | MIDI files, and `<song>.credit.json` next to a downloaded one, with its source and license | service user |
| `/var/lib/armonico/recordings/` | Lesson recordings, the last 30 | service user |
| `/var/lib/armonico/mqtt/` | The MQTT recorder's files, one per day, when it is on | service user, readable by the group |
| `/run/armonico/` | Flags shared by the two services, cleared at boot | service user |

## Settings

`/etc/armonico/config.env` can be edited by hand. The setup writes every value in single quotes; a line written by hand may also use double quotes or none (`MQTT_RECORD_DAYS=30`). The installer reads the file as text and never runs it. After a change, the services are restarted with `sudo armonico restart`. Every setting, including the ones kept in Home Assistant, the lesson screen and the browser, is listed below, in [every setting and where it lives](#every-setting-and-where-it-lives).

### Every setting and where it lives

The piano machine knows one thing about the outside world: an MQTT broker. The bridge and the lesson engine publish and subscribe there, and nowhere else. Home Assistant and the Telegram bot are separate programs that connect to the same broker. So the setup screen asks only for the broker and the keyboard, and everything about Home Assistant and Telegram is set up inside Home Assistant.

#### The map

| Place | What it holds | Changed with |
|---|---|---|
| `/etc/armonico/config.env` on the piano machine | The broker, the keyboard, the ports, the first language, the screen code | The setup screen (`sudo armonico reconfigure`), the keyboard also from the lesson screen (Settings › The keyboard), or by hand and `sudo armonico restart` |
| `/var/lib/armonico/` on the piano machine | What the lesson screen changes: language, pace, profiles, progress, recordings, shortcuts, songs | The lesson screen, Telegram, the `armonico` command, or by hand for `shortcuts.conf` |
| The browser, on each device | The character, sound on that device, the computer's keys, live mode | The lesson screen's settings |
| Home Assistant | The Telegram bot, the automations that answer it, alarm times, reminders, what each shortcut does | Home Assistant's interface and the files from `home-assistant/` |
| Telegram, at @BotFather | The bot's name and the command list shown while typing | BotFather |
| The broker | Users and passwords | Mosquitto's own files, or Home Assistant's users |
| The top of `install.sh` | The technical name, the repository, the ports | Editing `install.sh`, for a fork or a rename |

#### 1. `config.env`: the machine

Written by the installer and loaded by the services through systemd (`EnvironmentFile=`). Root and the `armonico` group may read it (`640`), so the `armonico` command runs without `sudo`. Values are in single quotes, so a password with `$` or `"` is safe, and a single quote itself cannot be stored.

| Key | Set by | Default | Read by | Meaning |
|---|---|---|---|---|
| `MQTT_HOST`, `MQTT_PORT` | Setup screen, step 1 | none, `1883` | both services | The broker |
| `MQTT_USER`, `MQTT_PASS` | Setup screen, step 1 | empty | both services | The broker login. Empty for a broker without logins |
| `MQTT_LOCAL` | Installer | `no` | the setup | `yes` when the installer set up Mosquitto on the machine (option 2). The setup then fills the broker in by itself and does not ask for it |
| `MIDI_DEVICE` | Setup screen, step 2, or the lesson screen (Settings › The keyboard) | none | both services | The keyboard's ALSA client name, as `aconnect -i` shows it |
| `KEY_LOWEST`, `KEY_HIGHEST` | Setup screen, step 2, or the lesson screen (measured on both) | `36`, `96` | lesson engine | The keyboard's range as MIDI notes. Middle C is 60 |
| `STOP_KEY` | Setup screen, step 2 (chosen by pressing it) | `36` | bridge | The key that stops the alarm and anything playing. `0` when the pedal stops them |
| `STOP_PEDAL` | Setup screen, step 2 (the pedal pressed instead of a key) | `no` | bridge | `yes`: the sustain pedal stops the alarm and anything playing |
| `UI_LANG` | The terminal setup (it asks), `en` from the setup screen | `en` | lesson engine, bridge | `en` or `he`, the language of the Telegram answers until the lesson screen changes it. A lesson screen always starts in English on a device that has not chosen a language; the choice is kept in that browser and saved here. After the first change on the lesson screen, `settings.json` decides |
| `LESSON_HOSTS` | Setup screen, step 3 | empty | lesson engine | Extra host names the lesson screen answers to, comma separated, for a reverse proxy or a local DNS name |
| `DATA_DIR`, `SONGS_DIR` | Installer | `/var/lib/armonico`, `…/songs` | both services | Data and songs folders, kept by `reconfigure`. The services may write only inside `/var/lib/armonico` (`ReadWritePaths` in the unit), so a folder elsewhere also needs `sudo systemctl edit armonico-lessons` and the same for the bridge |
| `LESSON_UI_PORT` | Installer | `8099` | lesson engine | Port of the lesson screen |
| `LESSON_BIND` | By hand only | empty (every address) | lesson engine | The address the lesson screen listens on. Empty means every network interface, which is what phones and other devices on the network need. `127.0.0.1` makes it reachable from this machine only; a fixed address of this machine limits it to one network card, and stops working when that address changes |
| `AMIDI_DEVICE` | By hand, or `install.sh --device` | empty (found with `amidi -l`) | lesson engine | The raw MIDI device the lesson engine plays on, such as `hw:1,0`. Empty means the device whose name matches `MIDI_DEVICE`. The Armonico Pi device sets `hw:7,0`, its output-only virtual device, so the engine never hears its own notes as keys |
| `SCREEN_CODE` | The terminal setup (the setup screen always sets `on`) | `on` | lesson engine | The first answer only. From then on the switch lives in the screen's settings and in `armonico code on` / `off`, which write `/var/lib/armonico/code_enabled`; that file decides. With it on, a device enters a 6-digit code once and keeps a signed pass for 14 days, renewed on every use. Reads are behind it too, so the history and the backup are not open. The code is shown by `armonico code`, `/pianocode` in Telegram, and at the end of the install. After 5 wrong codes in a minute, an address waits a minute. "Sign every screen out" in the settings replaces the signing key and ends every pass at once |
| `MQTT_ADMIN_SECRET` | Written by the install | drawn at install | lesson engine, `armonico`, the Telegram automation in Home Assistant (`armonico_admin_secret` in `secrets.yaml`, or written in by the installer) | The proof carried by the commands that hand out the screen code or change the active profile. Without it they are refused, whoever published them. It exists because the broker cannot be relied on to say who may publish what, and Home Assistant's Mosquitto add-on does not enforce topic rules at all in series 7 |
| `MQTT_REC_USER`, `MQTT_REC_PASS` | Written by the install, local broker only | drawn at install | MQTT recorder | The recorder's own login: it may read every topic and write to none. Empty on a broker this project did not install, where the recorder falls back to the piano's login |
| `UPDATE_REQUIRE_CHECKSUM` | By hand | `yes` | update script | A release is checked against the `SHA256SUMS` published with it before anything in it runs. `no` installs a release that published no checksum, which means running code from the internet as root without checking what it is |
| `MQTT_RECORD_DAYS` | By hand only | `14` | MQTT recorder | Days the recorder keeps its files, when it is on (`sudo armonico record on`) |
| `DEVICE` | `install.sh --device` | empty | lesson engine | `yes` on the Armonico Pi: the lesson screen's settings show the device's stop button and alarm clock |
| `DEVICE_KEY_PINS`, `DEVICE_BUTTON_PINS` | By hand only | the wiring in [armonico-pi.md](armonico-pi.md#wiring) | Armonico Pi keys | GPIO numbers of the 13 keys (C to the high C) and the buttons (`menu:11,down:8,up:6,ok:12`) |
| `DEVICE_VELOCITY`, `DEVICE_OCTAVE` | By hand only | `127`, `4` | Armonico Pi keys | How loud every key plays (the switches have no touch), and the octave at the first start |

##### Changing it

| Change | How |
|---|---|
| Broker, keyboard, language, host names, screen code | `sudo armonico reconfigure` opens the setup screen again with the current values filled in. `sudo armonico reconfigure --cli` asks the same questions in the terminal |
| Any key | Editing the file, then `sudo armonico restart` |

The setup rewrites the file on save. Keys it does not ask about, such as `AMIDI_DEVICE` or `MQTT_RECORD_DAYS`, are copied back as they were written, in single quotes, double quotes or none, and `DATA_DIR` and `SONGS_DIR` keep their values. The file is read as text, never run: a line that is not `KEY=value` no longer stops the setup or an update, and is not copied back. An update (`sudo armonico update`, "Install" on the lesson screen, or `sudo ./install.sh` on an installed machine) never touches the file.

#### 2. `/var/lib/armonico/`: what the lesson screen changes

Owned by the service user. "Download a backup" on the lesson screen puts the signed-in profile (its progress, history, settings and recordings) and the songs in one zip.

| File | Holds | Changed by |
|---|---|---|
| `settings.json` | The piano's language, and the first profile's pace, tempo, key colors and labels, help (`level`: `auto`, `beginner`, `intermediate` or `advanced`), theme, the sky theme's `city`, and what the Armonico Pi's rounds by ear are set from (`ear_auto`, `ear_lead`, `ear_ear`, `ear_memory`, `ear_first_gold`, `ear_direction`, `ear_gold`, each `true` or `false`). The bridge reads the language here too | Lesson screen: the flag menu, the home page, the Play page, the settings |
| `profiles.json` | Every profile, the active one, and each PIN as a salted hash (`600`) | Lesson screen: the round button in the header; Telegram: `/pianoprofile` |
| `profiles/<id>/` | Everything of one profile except the first: `lessons.json`, `history.json`, `settings.json`, `learner.json`, `recordings/` | Lessons played in that profile |
| `lessons.json`, `history.json`, `learner.json`, `recordings/` | The first profile's progress, lesson history, what the lessons learned about the player (its skills) and the last 30 recordings | Lessons |
| `volume` | The master volume set on the screen | The volume slider |
| `shortcuts.conf` | Shortcuts, one per line: the keys as MIDI notes, then `\|` and the name, as in `60 62 64\|good_night`. A shortcut is recognized in any octave, when all its keys move together, so one learned on the device at octave 4 still works after ▲ ▼ change the octave | Telegram (`/seqlearn`, `/seqadd`, `/seqdel`), `armonico shortcut`, or by hand, since the bridge reloads the file when it changes |
| `songs/` | MIDI files, and `<song>.credit.json` next to a downloaded one | Uploads and the archive search on the screen, `/getmidi`, or copying files in |
| `last_chat` | The Telegram chat a lesson started from the screen reports to | The last `/lesson` from Telegram |
| `screen_code` | The code of the lesson screen. Not in the backup | Made by the install, or on first use |
| `screen_secret` | The key the screens' passes are signed with. Replacing it ends every pass. Not in the backup | Made on first use |
| `code_enabled` | Whether screens are asked for the code, once the setting or the terminal has said so | Written when the switch is used |
| `text_defaults.json` (in `/opt/armonico/lessons/`) | The wording a release carries, so a fresh install looks the way the project was written. Written by `armonico text export` and committed; never edited on a running machine, since an update replaces it | Whatever the release shipped |
| `text_overrides.json` | Wording edited on this screen. It wins over what the release shipped, line by line, so an update never overwrites it | Written by the lesson screen |
| `mqtt/` | The MQTT recorder's files, one per day, when it is on. Not in the backup | `sudo armonico record on` |

##### What belongs to a profile, and what to the piano

| Per profile | For the whole piano |
|---|---|
| Progress, history, recordings | Songs |
| Pace, auto tempo, demo speed | Shortcuts |
| Help: how a new part starts (Settings › The lesson) | |
| The Armonico Pi's new parts per lesson, How much help, names on the keys and Race yourself (Settings › Playing › Lessons) | |
| Language (it comes back when switching to the profile) | Volume |
| Key colors and labels, theme, voice and text size (the lesson screen) | The broker and the keyboard (`config.env`) |

#### 3. The browser: each device on its own

Whether this device plays the notes too, the computer's keys and live mode are kept in the browser, so a phone and a laptop can differ. The theme, the voice, the text size and the key colors and labels follow the profile instead. The list is in [the lesson screen](lesson-screen.md#where-the-settings-are-kept).

#### 4. Home Assistant

Nothing here is needed for the lesson screen, playback over MQTT or an alarm from cron ([without Home Assistant](#without-home-assistant)). With it:

| Item | Where | What is filled in |
|---|---|---|
| MQTT integration | Settings, Devices & services | The same broker as in `config.env`, with a user of its own |
| Sensors, helpers, automations, blueprints | Added by the installer from an access token (see [home-assistant.md](home-assistant.md#the-short-way-one-token)), or by hand as the package `config/packages/piano.yaml` from `home-assistant/piano.yaml` | Nothing. It brings 29 sensors under a device named Piano, 6 helpers and 5 automations, all named `piano_…`, and 3 blueprints under `piano/` |
| Telegram bot integration | Settings, Devices & services | The token from BotFather and the allowed chat IDs. The token lives here, and also in `/etc/armonico/secrets.env` (root only) when you chose at install to keep tokens for updates. The Armonico Pi's own bot and the Android app keep their own token. See [telegram.md](telegram.md) |
| Live log chat | The helper `input_text.piano_log_chat_id` | Filled by `/showlog` in a chat, cleared by `/stoplog` |
| Keyboard alert chat | The helper `input_text.piano_alert_chat_id` | The chat that sent the last Telegram command; the "stuck" and "back" alerts go there |
| Alarm clock | An automation from the **Piano alarm clock** blueprint | Time, days, song, minutes between retries |
| Shortcut actions | An automation from the **Piano shortcut** blueprint, one per shortcut | The shortcut's name and the actions |
| Practice reminder | An automation from the **Piano practice reminder** blueprint | Time, days, whether to wait for parts due, and the action that sends `{{ message }}` |

The full steps, and how to add all this to a Home Assistant that is already in use without breaking it, are in [home-assistant.md](home-assistant.md).

#### 5. Telegram

The bot's token lives in Home Assistant. It is also kept in `/etc/armonico/secrets.env` (root only) when you chose, at install, to keep tokens for updates; see [installation.md](#update).

| Item | Where |
|---|---|
| Bot name, user name, token | @BotFather, `/newbot` |
| The list of commands shown while typing | @BotFather, `/setcommands`, with the list from [telegram.md](telegram.md#4-the-bots-profile-by-hand) |
| Who may use the bot | "Allowed chat IDs" in Home Assistant's Telegram bot integration |
| The language of the answers | The lesson screen's language (`piano/lang`) |

#### 6. The broker

| Setup | Users live in |
|---|---|
| Mosquitto installed by the installer (option 2) | `/etc/mosquitto/armonico.passwd`, user `piano`; the password is `MQTT_PASS` in `config.env` |
| Home Assistant's Mosquitto broker app | Home Assistant's own users (Settings, People, Users) |
| Any other broker | Its own configuration |

#### 7. `install.sh`: names and ports

The first lines of `install.sh` hold the values a fork or a rename changes: `APP` (the technical name, used for the folders, the services, the user and the command), `APP_TITLE`, `REPO` (where updates come from), `SETUP_PORT` (8098) and `LESSON_UI_PORT` (8099). This documentation uses the default name, `armonico`, so with another `APP` every `armonico` in a path, a service or a command becomes that name.

## Songs

Songs are plain MIDI files in `/var/lib/armonico/songs/`. A song's name is its file name without `.mid`, and case does not matter. The installer adds 18 songs to start with: five classical pieces, 11 short traditional tunes, Bella Ciao and Hatikvah ([setup/music/SOURCES.md](../setup/music/SOURCES.md)). More can be uploaded on the lesson screen, downloaded with `/getmidi` or `armonico getmidi`, or copied into the folder:

```bash
sudo install -m 640 -o armonico -g armonico my_song.mid /var/lib/armonico/songs/
```

## Update

**From the lesson screen.** Updates are checked in one place: Settings, System, "Check for updates". When GitHub has a newer release, the System tile says so and "Install" starts the update. The screen writes a request, and a root service (`armonico-update.path` and `armonico-update.service`) downloads that release from GitHub over HTTPS and runs its installer. The screen itself has no root rights and can name only a version number, and the download address is built from the repository in `/opt/armonico/REPO`. Progress and errors show on the screen (`/var/lib/armonico/update-status.json`), and the installer's full output is written to `/var/lib/armonico/update.log` when it finishes.

**From the terminal.** The same update, with its progress shown:

```bash
sudo armonico update           # the newest release
sudo armonico update 1.0.1     # a given release
```

**From a copy of the repository:**

```bash
cd armonico
git pull
sudo ./install.sh
```

An update keeps the settings, shortcuts, progress, recordings and songs. Only the code and the services are replaced.

**The system's packages.** Every install and every update also brings the system itself up to date: after the package lists are refreshed, the installer runs `apt-get full-upgrade` (as Raspberry Pi's documentation advises, it also takes new or changed dependencies), before it installs its own packages, without asking anything (a system config file you changed keeps your version). It can take several minutes. A failure only warns, and the install goes on. When a new kernel came, the end of the install says to restart once. `ARMONICO_NO_UPGRADE=yes sudo ./install.sh` skips it, and an offline install never runs it.

**Home Assistant and Telegram in an update.** The installer asks, once, whether to keep the Home Assistant token (and the Telegram bot token, when the bot was set up) for later updates.

- With yes, they are stored in `/etc/armonico/secrets.env`, readable by root only, and every update refreshes the sensors, helpers, automations and blueprints in Home Assistant, and the bot's description, commands and picture in Telegram. The lesson screen's smart home page then shows the house from Home Assistant too (only the address and the token are handed to the lesson engine; see [lesson-screen.md](lesson-screen.md#the-house-on-the-smart-home-page)). The piano's automations are replaced by the update; one that you changed in Home Assistant is first saved as a file in `/etc/armonico/ha-backup/`, so the change can be put back by hand.
- With no, nothing is stored, an update leaves those parts as they are, and the smart home page does not show the house.

A kept token that was deleted or replaced in Home Assistant or in BotFather is refused. Then `sudo armonico forget-tokens` comes first, and `sudo armonico integrations` asks for new ones ([commands.md](commands.md#the-armonico-command)). After `forget-tokens`, delete the token in Home Assistant's profile page too.

## Backup and restore

"Download a backup" in the lesson screen's settings downloads one zip of the profile that is signed in: its progress, history, settings and recordings, and the songs, which every profile shares. The file is named after the profile, for example `armonico-backup-Noa-2026-10-02.zip`. The other profiles and the piano's own settings are not in it. The MQTT password is not in it, since it lives in `/etc/armonico/config.env`.

"Restore from a backup" in the screen's settings takes such a zip. Only a backup made by Armonico is accepted: a zip with any file the program never writes, a file that cannot be read back, or a backup from a newer version is refused, and nothing of it is kept. A backup goes back into the profile it was made from (not into whoever is signed in), and that profile becomes the active profile. A profile that was deleted is created again, with the same name. A profile with a PIN asks for it first, like switching to it. Progress, history and settings are replaced; recordings and songs are added, and nothing already here is deleted. (A backup from an older version may hold several profiles; then the screen asks which of them to take.) It does not run while a lesson is playing.

## Uninstall

`sudo armonico uninstall` removes the program with its settings, progress, songs and recordings, and the folder the project was unpacked in, after asking for `DELETE` (`--yes` skips the question). `sudo armonico purge` also removes the system packages the installer added, after listing everything and asking for `DELETE`. What each one removes, and what stays: [commands.md](commands.md#full-removal---purge).

## Troubleshooting

| Symptom | Check |
|---|---|
| A service does not start | `armonico status`, then `armonico logs` or `journalctl -u armonico-bridge -n 50` |
| "No MIDI keyboard found" | The install can go on without one: type `s` at the question (or "Continue without a keyboard" on the setup screen), and once the keyboard is connected, `sudo armonico reconfigure`. Until then the bridge waits and does nothing. `aconnect -i` must list the keyboard. On a virtual machine, the USB device has to be passed through. When `/dev/snd/seq` is missing: `sudo modprobe snd-seq` |
| The keyboard is connected but silent | `sudo armonico unstick` resets it without unplugging, and shows whether data reaches it |
| Disconnects under load or with a long cable | See [hardware.md](hardware.md) |
| Nothing reaches Home Assistant | `armonico record follow piano/` (after `sudo armonico record on`), or `mosquitto_sub -h <broker> -u <user> -P <password> -t 'piano/#' -v`, shows whether the bridge publishes |
| A live log | `armonico logs -f`, or `/showlog` in Telegram |
