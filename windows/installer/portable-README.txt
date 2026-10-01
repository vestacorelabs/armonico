Armonico for Windows, portable
==============================

Armonico connects a USB MIDI keyboard to the computer: songs and an alarm played on the real
keys, shortcuts made of a few notes, lessons, Home Assistant over MQTT and a Telegram bot.

Starting
  Armonico.exe runs from this folder, nothing is installed. The folder can live anywhere the
  user can write to (Documents, a USB stick). Avoid Program Files: the update replaces the
  files in this folder, and Program Files needs administrator rights for that.

Where the data is
  Settings, songs, shortcuts and the lesson engine are kept in %LOCALAPPDATA%\Armonico, not in
  this folder. Moving or replacing this folder keeps them.

Start with Windows
  Settings, General, "Start with Windows". The entry points to Armonico.exe in this folder,
  so after moving the folder the setting has to be switched off and on again.

Lessons
  The lesson screen opens inside Armonico when the Microsoft Edge WebView2 Runtime is present
  (it comes with Windows 11 and with Edge on Windows 10). Otherwise the window offers to open
  the same page in the web browser.
  The lesson engine also needs the Microsoft Visual C++ runtime. Most PCs have it; when it is
  missing, the home page says so and links to Microsoft's download.

Updates
  Armonico looks for a new version on GitHub once a day and shows a gold dot on Settings when
  there is one. Nothing is installed until "Update" is clicked; the new files are checked
  against the checksums published with the release, then replace the ones in this folder.

Removing it
  Exit Armonico (right-click its icon next to the clock, Exit), then delete this folder and
  %LOCALAPPDATA%\Armonico. If "Start with Windows" was on, switch it off first.

Windows SmartScreen
  Until the program carries a code signing certificate, Windows may say it "protected your
  PC". "More info", then "Run anyway" starts it. The SHA-256 of each download is listed in
  SHA256SUMS-windows.txt on the release page.

Help and source: https://github.com/vestacorelabs/armonico
License: MIT (LICENSE.txt). Third-party parts and their licenses: NOTICE.txt.
Vesta Core Labs
