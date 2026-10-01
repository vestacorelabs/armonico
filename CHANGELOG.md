# Changelog

## 1.0

The first public release. Armonico teaches songs by ear on any MIDI keyboard,
and works with Home Assistant, Telegram, an Android app, a Wear OS app, a
Windows app and the Armonico Pi device.

### Highlights

**New**
- Shortcuts, playback and an alarm clock on any USB MIDI keyboard, over MQTT
- Lessons that teach a song's melody in short parts, from help to memory
- The lesson screen: seven pages in any browser, with anime, classic and sky themes
- The Armonico Pi: 13 keys, a touch screen, lessons by ear, a game and a duel
- An Android app with the bridge, the lessons and the alarm
- A Windows app (x64 and ARM64) with songs, the alarm, shortcuts and the lessons
- Home Assistant set up from one token, and a Telegram bot for every piano

**Fixed**
- The status page no longer receives the broker password
- Admin commands are signed and cannot be replayed
- Backups hold no passwords, and FTP backups use FTPS only
- The phone app serves the lesson screen only on the home network

### Downloads

- armonico-v1.0.zip: Linux install (Raspberry Pi or any Debian or Ubuntu machine)
- armonico-android-1.0.apk, armonico-watch-1.0.apk: phone and watch apps, each with its SHA-256
- Armonico-Setup-1.0-x64.exe, Armonico-Setup-1.0-arm64.exe: Windows installers
- Armonico-Portable-1.0-x64.zip, Armonico-Portable-1.0-arm64.zip: Windows portable builds
- SHA256SUMS: checksums for the Linux and Android files; SHA256SUMS-windows.txt for the Windows files

Installation: docs/installation.md, Windows: docs/windows.md

Code signing policy: docs/code-signing-policy.md
