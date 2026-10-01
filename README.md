<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/logo-dark.svg">
    <img src="docs/images/logo-light.svg" alt="Armonico, Your piano talks back" width="520">
  </picture>
</p>

<p align="center">Still in development, and close to a stable version. As in any project there may be bugs: please <a href="https://github.com/vestacorelabs/armonico/issues">report</a> the ones you find.</p>

---

# Armonico

**Your piano talks back.**

Armonico connects a USB MIDI keyboard to a smart home. A short melody played on the keys runs a Home Assistant automation, and the house plays songs on the real keyboard: an alarm every morning that keeps playing until the stop key is pressed, or a tune when something happens. Lessons teach a song a few short parts at a time, first with key numbers on a screen and then from memory, with the song's own band playing along.

It talks over MQTT, and comes in four forms:

| Form | What it is | How to get it |
|---|---|---|
| Linux machine | A Raspberry Pi, a mini PC or a virtual machine next to any USB MIDI keyboard | `sudo ./install.sh`, see [Quick start](#quick-start) |
| Armonico Pi | A small keyboard of its own: a Raspberry Pi 4 or newer with 13 keys, 4 buttons and a touch screen, in a case printed for the Pi 4. It runs everything the Linux install does | `sudo ./install.sh --device`, see [Armonico Pi](docs/armonico-pi.md) |
| Android app | The bridge, the lessons and the alarm on a phone, with the keyboard plugged into it. Shortcuts can also act on the phone itself. | The APK on the [Releases](https://github.com/vestacorelabs/armonico/releases) page, see [Android](docs/android.md) |
| Windows app | Songs, the alarm, shortcuts and the lessons on a Windows PC (x64 or ARM64), with an on-screen keyboard and wizards for Home Assistant and Telegram | The installer or the portable zip on the [Releases](https://github.com/vestacorelabs/armonico/releases) page, see [Windows](docs/windows.md) |

One of each form can share an MQTT broker. Two of the same form use the same topics and act on each other, so the second one needs a broker of its own ([details](docs/mqtt.md#four-pianos-on-one-broker)).

<p align="center">
  <img src="docs/images/screenshot-desktop.png" alt="The lesson screen in a desktop browser" width="85%">
</p>

<p align="center">
  <img src="docs/images/screenshot-phone.png" alt="The lesson screen on a phone" width="35%">
</p>

<p align="center">
  <a href="docs/armonico-pi.md"><img src="docs/images/armonico-pi-front.jpg" alt="Armonico Pi, the small keyboard of its own" width="60%"></a>
</p>

<p align="center">
  <img src="docs/images/screenshot-device.png" alt="The Armonico Pi screen: the rest screen in the anime theme, and a lesson by ear" width="85%">
</p>

## What it does

**Shortcuts.** A melody of a few notes triggers an automation. New shortcuts are taught by playing them, from Telegram or the terminal.

**Playback and the alarm clock.** Any MIDI file plays on the keyboard, started from Telegram, an automation, the terminal or plain MQTT. The alarm repeats its song until the stop key is pressed. The stop key is chosen in the setup: any key of the keyboard, or the sustain pedal.

**Lessons.** A song's melody, taught in short parts. A new part is played to you, then played from memory joined to the part before. Each lesson adds 1 to 4 new parts: the pace you chose, one fewer when parts start to fade, one more when everything holds, with no daily limit. Every part comes back until it sticks, and a full run is scored, with the band when the file has one. [How the method works](docs/learning-method.md).

**The lesson screen.** Seven pages in any browser on the home network, in the look of the Armonico Pi's screens: home, the lesson (the next key, the finger, the rounds), free play, songs (each can be heard first), progress, the smart home (with the house from Home Assistant, read only) and about. Three themes and a character to choose: her, Primo the grand, or none. In English or Hebrew, and playable with the computer's own keys. The keyboard is picked and measured there too.

**Profiles.** Several people on one keyboard, each with their own progress, recordings, pace and language, and an optional PIN.

**A watchdog.** It notices when the keyboard disconnects or goes silent, reports why, and brings it back on its own.

**Telegram and the terminal.** Status, playback, shortcuts, lessons, song downloads and a live log, from a Telegram bot or the `armonico` command on the machine.

**Any keyboard.** 12 to 88 keys. The setup measures it from its two end keys.

## How it works

```
 USB MIDI keyboard
        │  keys, pedal                      ▲  songs, alarm, lesson demos
        ▼                                   │
┌─────────────────────────── Linux machine ──────────────────────────┐
│  bridge      shortcuts · playback · alarm · watchdog               │
│  lessons     lesson engine · lesson screen on port 8099            │
└──────────────────────────────┬─────────────────────────────────────┘
                               │ MQTT  (piano/…)
                               ▼
                      MQTT broker  ◄──►  Home Assistant  ◄──►  Telegram
```

## Quick start

New to Linux or to Home Assistant? The [Setup Guide](docs/setup-guide.pdf) (PDF, 23 pages) goes through all of it in 9 steps, with pictures: from an empty machine to the first lesson, the alarm clock, a shortcut and the Telegram bot.

On Debian, Ubuntu or Raspberry Pi OS, with the keyboard plugged in:

```bash
git clone https://github.com/vestacorelabs/armonico.git
cd armonico
sudo ./install.sh
```

With Home Assistant OS or Supervised, the installer can set Home Assistant up as well, from one access token (Home Assistant profile, Security, Long-lived access tokens): the MQTT broker, the sensors, the automations and the blueprints. It asks for the token during the install, and says how to make it. Details in [docs/home-assistant.md](docs/home-assistant.md).

While it installs, the keyboard can play a little classical music, which also shows that the USB connection works both ways. The installer then asks about the MQTT broker: an existing one, such as the Mosquitto broker app in Home Assistant, or a new one on this machine. Home Assistant is optional ([what works without it](docs/installation.md#without-home-assistant)). Last, a one-time setup screen opens in the browser for the broker and the keyboard.

A first test, once the install is done (without `sudo` after the next login, see [the armonico command](docs/commands.md#the-armonico-command)):

```bash
sudo armonico play ode_to_joy
```

## Updating

```bash
sudo armonico update
```

It downloads the newest GitHub release, checks it against its `SHA256SUMS` and installs it, with the system's packages updated too. The settings, progress, songs and recordings stay. "Install" on the lesson screen does the same. More in [Installation](docs/installation.md#update).

## Documentation

| Guide | Contents |
|---|---|
| [Setup Guide (PDF)](docs/setup-guide.pdf) | The whole setup step by step, with pictures and a check after each step |
| [Installation](docs/installation.md) | Requirements, supported machines, setup, files, updates, removal, troubleshooting |
| [The lesson screen](docs/lesson-screen.md) | The pages, the themes, hearing a song first, the help, picking the keyboard |
| [The learning method](docs/learning-method.md) | How lessons work, and why |
| [Armonico Pi](docs/armonico-pi.md) | The device: what it needs, wiring, install, the first start, using it, the power button and the lock, the full check, sound, Wi-Fi, the broker modes, backup, update, reset, troubleshooting |
| [Android](docs/android.md) | The app: what it needs, install, the first start, the two broker modes, Home Assistant, Telegram, lessons, update, troubleshooting. How it is built: [android/README.md](android/README.md) |
| [Windows](docs/windows.md) | The app: install, the first start, the keyboard on screen, shortcuts and actions, the lessons, Home Assistant, Telegram, updates, limitations. How it is built: [windows/README.md](windows/README.md) |
| [Code signing policy](docs/code-signing-policy.md) | How the Windows files are built and signed, who approves a signature, and what the program sends over the network |
| [Hardware](docs/hardware.md) | Keyboards, 5-pin MIDI, a Raspberry Pi as a USB MIDI gadget, long cables, the equipment it was tested on |
| [Performance](docs/performance.md) | How the Armonico Pi's speed is measured, the last load test, and what is still open |
| [Home Assistant](docs/home-assistant.md) | The package, and the alarm, shortcut and reminder blueprints |
| [Telegram](docs/telegram.md) | Creating the bot, and every command |
| [MQTT](docs/mqtt.md) | Setting up a broker, and every topic |
| [Terminal commands](docs/commands.md) | The `armonico` command, the installer, full removal, services, MQTT recording, tools |
| [The status screen](docs/status-screen.md) | The touch status page at `/status`: what it shows, its broker connection, a display on the Pi itself |
| [Song archives](docs/sources.md) | Where the song search looks, and the license of each archive |
| [Questions and pitfalls](docs/faq.md) | Common questions, and the mistakes that break a setup |

## Tests

A lesson only runs with a keyboard plugged in, so the tests cover everything around the playing: cutting a song into parts, reading a run, when a part counts as steady, the key numbers, the hand plan, the lesson screen's access checks, and whether every line the player reads has a Hebrew version. They need no keyboard and no internet. The lesson screen's server is started on this machine only, in a temporary folder. The whole run takes about seven minutes.

```bash
pip install -r requirements.txt
pip install pygame fonttools brotli python-bidi astronomy-engine pyluach zxing-cpp numpy
sudo apt install mosquitto mosquitto-clients ffmpeg     # for the bridge, sound and recording tests
sudo -E python3 -m unittest discover -s tests     # as root: the installer's tests give files to root
```

The second line is what the Armonico Pi screen's tests need, and the third what the bridge, sound and recording tests need. Without them, those tests are skipped or fail with a line naming what is missing. `sudo -E bash tests/run.sh` runs each test file on its own and names the ones that failed at the end.

## About

Armonico is built and maintained at Vesta Core Labs, with some help from AI tools. It has been in daily use there for more than six months, on a real keyboard with a real alarm every morning.

The characters and the sky on the Armonico Pi screen are decoration, separate from the learning.

Bugs and questions are welcome in [Issues](https://github.com/vestacorelabs/armonico/issues). The most useful report includes the output of `armonico logs` (or `journalctl -u armonico-bridge -n 100`) and what the keyboard was doing at the time.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/vcl-dark.png">
  <img src="docs/images/vcl-light.png" alt="Vesta Core Labs" height="44">
</picture>

## Security

Please report security problems through the private channel in [SECURITY.md](SECURITY.md). That file also lists what the project defends and what it leaves open. Read it before you put Armonico on a network you share with others.

## License

[MIT](LICENSE). The software is provided as is, without warranty of any kind.

It ships with work by other people, under their own licenses, and those licenses travel with any copy of this repository. [NOTICE](NOTICE) lists all of it: the Salamander Grand Piano recordings by Alexander Holm under CC BY 3.0, the Heebo font under the SIL Open Font License, and the public domain editions from the [Mutopia Project](https://www.mutopiaproject.org/) the installer's music is cut from, listed piece by piece in [setup/music/SOURCES.md](setup/music/SOURCES.md).

Songs downloaded by the song search are not part of this repository. Each one's license is recorded next to the file when it is saved, and some carry a share-alike condition. [docs/sources.md](docs/sources.md) says which archives are reached and why.
