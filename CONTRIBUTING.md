# Contributing

## Before writing code

Open an issue first for anything beyond a fix. Armonico has a
narrow scope, and an issue shows early whether a change fits it, before you spend time on
the code.

A bug report is welcome as it is. A security problem does not go in an issue: see
[SECURITY.md](SECURITY.md).

## Running it from a checkout

The tests do not need a keyboard or a broker, but they do import the lesson engine, so its
dependencies have to be there:

    pip install -r requirements.txt
    pip install pygame fonttools brotli python-bidi astronomy-engine pyluach zxing-cpp numpy
    sudo apt install mosquitto mosquitto-clients ffmpeg
    sudo -E python3 -m unittest discover -s tests

The second and third lines are for the Armonico Pi screen's tests and the bridge, sound and recording tests. A test
that needs one of them and does not find it is skipped, or fails with a line naming what is missing.
The CI installs the same packages from `requirements-tests.txt`, pinned for its own Python, and
lists every test it skipped at the end of the run.
The whole run takes about seven minutes.

Or each test file on its own, in short runs, with the files that failed named at the end:
`sudo -E bash tests/run.sh` (or `bash tests/run.sh device` for the files whose name holds "device").

Everything else needs the real thing: a MIDI keyboard on USB, an MQTT broker, and Debian,
Ubuntu or Raspberry Pi OS. `sudo ./install.sh` sets it all up; `sudo ./install.sh --purge` removes
it.

## What the code expects

**Every line a person reads has a Hebrew translation.** The tests enforce this and will
fail without it. Engine strings go in `lessons/piano_lang.py`; screen strings go in the
translation block inside `lessons/piano_game.py`. A translation has to read as
natural Hebrew.

**Comments give the reason.** They are for whoever changes the code a year later.

**Every new route asks for the pass.** Every read and every action on the lesson
screen passes the same check. A new route is behind it unless there is a stated reason.

**Edited wording is sanitized when it is saved, not when it is shown.** Adding a tag to
what saved wording may keep is a decision about what is allowed to run on every
screen from then on.

## Pull requests

One subject per pull request. Say what breaks and what it was tested against: a keyboard,
a broker, a Raspberry Pi, a fresh install, or none of them, which is also an answer.

Run the tests before pushing. `bash -n` on any shell script that changed.

## Releases

    ./setup/make-release.sh 1.1

That writes the archive and the `SHA256SUMS` beside it. Both go on the GitHub release.
Without the checksum file, installations refuse to update, by design.
