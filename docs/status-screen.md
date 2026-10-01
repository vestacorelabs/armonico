# Status screen

`screen/piano-status.html` is a page for a touch display next to the keyboard, and for any browser that wants to watch the piano. It shows what the piano is doing on one screen and keeps the stop buttons at the bottom.

## One screen

| Part | Shows |
|---|---|
| Top bar | The piano's connection and the active profile; at the far end the clock with the date in both calendars (the Hebrew one in letters, as י׳ בטבת תשפ״ז), then the theme and language buttons |
| The piano now | In a lesson, playing or quiet, with the song. In a lesson, its three stages (review, new part, all together) and the progress when the engine sends it. Under it, the keyboard: keys played in the last 5 minutes are warmer, the most played are listed with their count, and a key lights up as it is pressed |
| Today | Minutes today against a goal of 15, the streak with this week from Sunday (days still ahead faded), lessons today, parts due, the last score, the minutes of each day of this week, the profile and the song it suggests next |
| At home | The alarm, the last shortcut, the pedal and the player |
| Link | The keyboard, the broker and when it last sent anything, the last disconnect, and a strip of the last 30 minutes (green connected, gold reconnecting, red down) |
| Live log | Off until turned on with its switch. It asks the bridge for its log and shows the last lines |
| Bottom bar | Stop all, stop the lesson, stop the song. A button is grayed out when there is nothing to stop |

On a window of at least 1000 by 600 everything fits on the screen without scrolling, and the size follows the window. On a smaller one (a phone) the parts stack and the page scrolls, with the stop buttons always at the bottom. A small landscape screen keeps two columns. A Pi's own small screen in landscape, 800 by 480 or 480 by 320, gets one page with no scroll: what a glance needs stays (the piano now, today, the alarm, the keyboard, the broker and the stops), and the live log, the 30-minute strip, the last disconnect, the pedal, the player and the profile are left out. If it looks too small or too large, add `?scale=1.2` (or `0.8`) to the address.

On a touch screen (a DSI screen, an HDMI screen with USB touch, a tablet) the page sees the touch and makes its buttons and switches larger and hides the mouse pointer.

## Themes

The theme button cycles four themes:

| Theme | Looks like |
|---|---|
| Dark | Dark blue with gold |
| Light | White panes on light blue |
| Sky | The lesson screen's sky: a day blue with a soft sun and hills, a dark blue with a moon at night |
| Anime | Her rooftops from the lesson screen at this hour, soft behind panes of paper |

How see-through the panels are in the sky and anime themes follows the lesson screen's Settings, Look, Panels, in the same browser (`?glass=clear` or `solid` in the address sets it here). The browser remembers the choice. The first time, it follows the device's light or dark setting. `?theme=dark`, `light`, `sky` or `anime` in the address sets it. The anime pictures come from the lesson engine, so that theme has a plain background when the page is opened from a file.

## Language

The screen starts in English, whatever the language of the browser. The button in the top bar, which always names the other language (**עברית** or **English**), switches every text on it and the direction of the page. The choice is kept on that device. `?lang=he` or `?lang=en` in the address sets it and keeps it too, which is the way for a display that has no one to press the button.

## Open it from any device

The lesson engine serves the page at `http://<piano machine>:8099/status`, so a phone, a tablet or another computer opens it with a browser. Nothing has to run on those devices, and no display server (X11 or Wayland) is needed on the piano machine. A device that is not signed in yet is asked for the screen code, once. The page never gets the broker's login: it reads the piano through the lesson engine, so nothing about the broker is typed, put in the address or kept on the device.

From the lesson screen, Settings has a "Show status" button. It opens `/status`, so the address stays clean and nothing is typed. It works on any device that is signed in to the lesson screen (the screen's own code applies as everywhere else). Old links that carry `?user=`, `?pass=` or `?broker=` still open the page, but those values are ignored and removed from the address.

The broker stays on the piano machine: the page needs only port 8099, the lesson screen's.

## Broker

The page does not talk to the broker. Behind the screen code, the lesson engine gives it a token for 12 hours; with it the page reads the piano's own topics as a stream from the engine (`/api/status-stream`) and sends its three commands through it: stop, stop the lesson, and the live log (`/api/status-send`). It works the same with the installer's broker and with Home Assistant's, and no websockets port is needed on either.

## A display on the Pi itself

Only a screen wired to the Pi needs a display server. Something has to draw the page on that screen, and on Raspberry Pi OS that is X11 (or Wayland) with Chromium on top. It is the same reason KlipperScreen needs X11. A Pi without a screen, or a screen you reach from another device, needs none of it.

## Install on the Pi

1. Raspberry Pi OS with the desktop, display connected, touch working.
2. Start Chromium in kiosk mode at login, `~/.config/autostart/armonico-screen.desktop`. On the piano machine itself the address is `localhost`; on another Pi use the piano machine's address:

```
[Desktop Entry]
Type=Application
Name=Armonico Screen
Exec=chromium-browser --kiosk --noerrdialogs --disable-infobars --overscroll-history-navigation=0 "http://localhost:8099/status"
```

3. The first time, enter the screen code when the page asks for it. The pass is kept in the browser profile for 14 days and renewed on every visit, so the screen stays signed in. With the code turned off (`sudo armonico code off`) there is nothing to enter.
4. Turn screen blanking off (`raspi-config`, Display options).
5. If the Pi is not the piano machine, let the Pi reach port 8099 and keep it closed to the rest of the network.

Opened from a file (`file://`) instead of the lesson engine, the page runs a demo with made-up data, which is how to check the look.
