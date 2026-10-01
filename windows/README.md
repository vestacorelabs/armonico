# Armonico for Windows: the source

The Windows program of Armonico. What it does and how it is used: [docs/windows.md](../docs/windows.md). This file is about building it.

## Layout

| Path | Contents |
|---|---|
| `ArmonicoWin.vbproj`, `*.vb` | The program: VB.NET, Windows Forms, .NET 10 (`net10.0-windows`), Option Strict On. Root namespace `ArmonicoWin`, output `Armonico.exe` |
| `Assets/` | Icon, logo and the Heebo font files embedded in the program |
| `shortcuts.conf` | The example shortcuts file copied next to Armonico.exe |
| `tools/build-engine/` | Builds the lesson engine zip (the repository's `lessons/` and status screen plus a private Python) |
| `tools/make-wizard-images.py` | Draws the installer's wizard images from the logo in `installer/art` |
| `installer/armonico.iss` | The Inno Setup 7 script, and `images/` with its wizard images |
| `installer/portable-README.txt` | The README.txt of the portable ZIP |

## What is where

| Area | Files |
|---|---|
| Start, one copy at a time, crash restart, logs | `Program.vb`, `AppStart.vb`, `SingleInstance.vb`, `CrashGuard.vb`, `Log.vb`, `AppPaths.vb` |
| The window: header, banner, pages, tray icon, Jump List, close and first-run dialogs | `MainForm*.vb`, `Views.vb`, `BrandMenu.vb`, `JumpList.vb`, `CloseDialog.vb`, `WelcomeDialog.vb`, `ConnectView.vb` |
| Look: palette, light and dark theme, text size, Hebrew right to left, text that fits its place | `Brand.vb` (`DrawText`: the reading direction from the text, the side from the language, smaller or two lines when it does not fit), `BrandTheme.vb`, `BrandControls.vb` (labels, switches, lists, text, number and time fields, the slider and the message box in the app's look), `Lang.vb` (every text in English and Hebrew; `tools/check-lang.py` checks that each key used exists, that each Hebrew text in Lang.vb starts with a Hebrew letter and that both languages use the same `{0}` places; the chat answers are there too, so it sees them; the bot's command menu and description stay in `TelegramSetup.vb`, in both languages at once and in the words of `setup/telegram_setup.py`) |
| The keyboard: MIDI in and out, measuring, the on-screen keyboard and the computer keys | `PianoLink.vb`, `KeyboardView.vb`, `PcKeysFilter.vb` |
| A keyboard that stops answering: the recovery ladder and the USB restart through PnPUtil | `StuckGuard.vb`, `PnpDevice.vb` |
| Songs and the alarm: playback, the song folder, the archive search, the alarm and a sleeping PC | `SongPlayer.vb`, `SongLibrary.vb`, `SongSearch.vb`, `SongsGlue.vb`, `PowerAlarm.vb`, `AlarmComputerPlayer.vb` |
| Computer sound: the Salamander grand piano through the PC's speakers | `ComputerPiano*.vb`, `PianoMixer.vb`, `ComputerSoundAdapter.vb`, `IComputerSound.vb` |
| Shortcuts and what each one does (play, lesson, Telegram, open a program, a command, media keys, typed keys, lock, sleep, webhook, MQTT, notification, wait) | `Shortcuts.vb`, `ShortcutsEdit.vb`, `ShortcutListView.vb`, `ShortcutActions.vb`, `ActionRunner.vb`, `ActionsEditor.vb`, `ActionsGlue.vb`, `NativeInput.vb` |
| Lessons: the engine process, its private broker, the lesson window, phones and tablets | `LessonHost.vb`, `LocalBroker.vb`, `LessonWindow.vb`, `EdgeView.vb` and `EdgeInterop.vb` (the WebView2 Runtime without the SDK files), `WindowMode.vb`, `LessonsGlue.vb`, `ScreenGateway.vb`, `LanAccess.vb`, `LanDialogs.vb`, `LanGlue.vb` |
| MQTT, Home Assistant and the built-in broker | `MqttLink.vb`, `HaClient.vb`, `HaSetup.vb`, `HaWizard.vb`, `LanBroker.vb`, `MainForm.Integrations.vb` |
| Telegram: the bot, its setup wizard, songs sent as files | `TelegramBot.vb`, `TelegramSongs.vb`, `TelegramSetup.vb`, `TelegramWizard.vb`, `TelegramSettings.vb`, `WizardBase.vb`, `IPianoActions.vb` |
| Secrets, notifications, backup, diagnostics, updates | `SecretStore.vb` (DPAPI), `Notifier.vb`, `Backup.vb`, `Diagnostics.vb`, `Updater.vb`, `UpdateDialog.vb` |

`tools/ha-package/` turns `../home-assistant/piano.yaml` into the JSON the Home Assistant wizard embeds, and `tools/lesson-tests/` drives the lesson engine through `LessonHost` without a window.

Shared with the Linux version, not copied here: the version (`../VERSION`, read by the project file and the installer), the piano samples (`../lessons/sounds/piano`), the bundled songs (`../setup/music`), the lesson engine (`../lessons`, `../screen`), and the Home Assistant files.

## Building

Requirements: the .NET 10 SDK. It builds on Windows, and on Linux or WSL too (`EnableWindowsTargeting`), which is enough for everything but running it.

```
dotnet build windows/ArmonicoWin.vbproj -c Release
```

Without the lesson engine zip the program builds and runs, and the lessons show as unavailable. The engine zip is made on Linux, macOS or WSL (bash, curl, unzip, zip, python3 with pip):

```
windows/tools/build-engine/build-engine.sh                   # engine/armonico-engine.zip (x64)
PY_ARCH=arm64 windows/tools/build-engine/build-engine.sh     # engine/armonico-engine-arm64.zip
```

The project embeds the one that matches the RuntimeIdentifier. The release build, one self-contained file per processor:

```
dotnet publish windows/ArmonicoWin.vbproj -c Release -r win-x64 --self-contained ^
  -p:PublishSingleFile=true -p:IncludeNativeLibrariesForSelfExtract=true ^
  -p:EnableCompressionInSingleFile=true -p:DebugType=none -o windows/bin/publish/x64
```

(`win-arm64` and `windows/bin/publish/arm64` for ARM.)

The installer, with Inno Setup 7.1 or newer on Windows:

```
iscc windows\installer\armonico.iss              :: Output\Armonico-Setup-<version>-x64.exe
iscc /DArch=arm64 windows\installer\armonico.iss :: Output\Armonico-Setup-<version>-arm64.exe
```

## Releases

A release is a tag `v<version>` matching `VERSION`. The workflow [windows-release.yml](../.github/workflows/windows-release.yml) builds both processors, the engine, the installers and the portable ZIPs, writes `SHA256SUMS-windows.txt`, and attaches them to the GitHub release of that tag next to the Linux archive (as a draft release when the tag has none yet). The Linux files and their `SHA256SUMS` are left as they are. Code signing through SignPath runs once the secrets exist: [docs/signing.md](../docs/signing.md).

The `windows` job of [ci.yml](../.github/workflows/ci.yml) builds both processors with warnings as errors and compiles the installer on every pull request.

## Switches of Armonico.exe

| Switch | Use |
|---|---|
| `--tray` | Start hidden next to the clock ("start with Windows") |
| `--exit` | Ask the running copy to close and wait for it (exit code 0 when nothing runs any more). The installer sets the same signal directly |
| `--updated` | Started by the updater: waits for the old copy to close and removes the replaced files |
| `--backup <folder>` | Writes a backup of the songs and settings to the folder (the uninstaller offers it) |

`ARMONICO_UPDATE_URL`, an environment variable, points the update check at another address in place of the GitHub API, for testing the updater against a saved answer.
