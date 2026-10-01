#!/usr/bin/env python3
"""fan.py - the Argon Fan HAT's fan, from Settings › System › Fan on the Armonico Pi screen, and the boot settings
that let it share GPIO3 with the power button.

The HAT has a small controller on I2C (bus 1, address 0x1a): one byte, 0 to 100, is the fan's speed in percent.
Without a program it runs at 50% by itself. Its 4 LEDs show 25, 50, 75 and 100%.

The mode is kept in /etc/armonico/fan.conf (root writes it through root_actions fan-set; the screen reads it):
  none    not controlled: the HAT runs at its own 50% (the default)
  auto    by the CPU temperature, Argon's own table: 55° 10%, 60° 55%, 65° 100%, off below 55°.
          Going down waits 3° below a step, so the fan does not flap on its edge
  fixed   one speed all the time: 25, 50, 75, 100, or any of 10 to 100 in steps of 5
  off     0% all the time, at any temperature (25.12.2026). The HAT starts by itself at 50% at every power-on, so the
          service stays to say 0 again. The Pi slows itself from 80°, its own protection

The HAT talks on GPIO2 and GPIO3, and GPIO3 is also the power button's pin. On a Pi 3 or 4 I2C is always on, in
Armonico's block at the end of config.txt, and there is no gpio-shutdown overlay (the two cannot share the pin):
armonico_pi.py reads the button by the pin's level (a press holds it low far longer than I2C's clock ever does),
and the button still starts a halted Pi, which is the firmware's. Checked on the device with the Argon Fan HAT
on all 40 pins (17.12.2026): the fan follows the setting, and the HAT's button asks on the screen and shuts down.
A Pi 5 keeps the overlay and I2C off, as before: its GPIO is on another chip, where the level is not read.

Run as root by armonico-fan.service (ExecStart: this file, no arguments). Its state goes to
/run/armonico-fan.json for the screen: {mode, pct, state, temp, at}; state is ok, no-i2c (I2C not on yet:
after the restart that follows the install), no-hat (nothing answers at 0x1a) or none.

  fan.py --boot             config.txt made right for this board (prints changed or same); used by install.sh
  fan.py --set N            the fan at N% once, then out (a test by hand; the service sets it again)
"""
import errno
import fcntl
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

CONF = Path(os.environ.get("ARMONICO_FAN_CONF", "/etc/armonico/fan.conf"))
STATUS = Path(os.environ.get("ARMONICO_FAN_STATUS", "/run/armonico-fan.json"))
BOOT_CONFIG = Path(os.environ.get("ARMONICO_BOOT_CONFIG", "/boot/firmware/config.txt"))
PI_MODEL = Path(os.environ.get("ARMONICO_PI_MODEL", "/proc/device-tree/model"))
TEMP_FILE = Path("/sys/class/thermal/thermal_zone0/temp")
I2C_DEV = os.environ.get("ARMONICO_FAN_I2C", "/dev/i2c-1")
ADDRESS = 0x1A
I2C_SLAVE = 0x0703

MODES = ("none", "auto", "fixed", "off")
CUSTOM_MIN, CUSTOM_STEP = 10, 5
HAT_DEFAULT = 50                             # what the HAT runs at by itself, and what it is left at when control ends
AUTO_STEPS = ((65, 100), (60, 55), (55, 10))   # Argon's table (argonone-config's defaults): from this °C, this %
HYSTERESIS = 3.0                             # ° below a step before the fan slows to the one under it
HOT = 75.0                                   # a fixed speed under 100 goes to 100 from here, so the Pi never throttles
LOOK = 5                                     # seconds between two readings of the temperature
REWRITE = 5                                  # the same speed written again this often. 25.12.2026: at 60 a fan at a fixed
                                             # 100% stopped after a few minutes and came back within a minute, with this
                                             # write: whatever makes the HAT lose its speed, it has it back in 5 seconds
NO_BUS_LOOK = 10                             # seconds between two looks for /dev/i2c-1 before the restart
MIN_HOLD = 600                               # seconds a speed is kept before the fan may slow down (19.12.2026: 120;
                                             # 20.12.2026: 600, each change of the motor's speed shook the touch panel)

BEGIN = "# >>> Armonico Pi: I2C on for the Argon fan, the power button read by GPIO3's level (written by Armonico)"
END = "# <<< Armonico Pi: I2C"
OLD_BLOCKS = (("# >>> Armonico: Argon fan", "# <<< Armonico: Argon fan"),)   # armonico_178 wrote this one
POWER_NOTE = "# Armonico Pi: the power button"                # install.sh writes these two lines
POWER_LINE = "dtoverlay=gpio-shutdown,gpio_pin=3"


# ---------------------------------------------------------------- the setting
def clamp_pct(v):
    """A fixed speed: one of 10 to 100 in steps of 5 (rounded to the nearest), or None for anything else."""
    try:
        v = int(round(float(v) / CUSTOM_STEP) * CUSTOM_STEP)
    except (TypeError, ValueError, OverflowError):
        return None
    return v if CUSTOM_MIN <= v <= 100 else None


def read_conf(path=None):
    """(mode, pct) from fan.conf; ("none", 100) when it is missing or not understood."""
    try:
        text = Path(path or CONF).read_text(errors="replace")
    except OSError:
        return "none", 100
    val = dict(re.findall(r"^\s*(FAN_MODE|FAN_PCT)='([^']*)'\s*$", text, re.M))
    mode = val.get("FAN_MODE", "none")
    pct = clamp_pct(val.get("FAN_PCT", "100")) or 100
    return (mode if mode in MODES else "none"), pct


def conf_text(mode, pct):
    return ("# Armonico Pi: the Argon fan (Settings > System > Fan). Written through root_actions fan-set;\n"
            "# none: not controlled, auto: by the temperature, fixed: FAN_PCT all the time, off: 0%\n"
            f"FAN_MODE='{mode}'\nFAN_PCT='{pct}'\n")


# ---------------------------------------------------------------- the speed
def auto_pct(temp, prev=0):
    """Argon's table for this temperature. Up at once; down only HYSTERESIS° below the step of the speed now."""
    want = next((pct for t, pct in AUTO_STEPS if temp >= t), 0)
    if want >= prev:
        return want
    edge = next((t for t, pct in AUTO_STEPS if pct == prev), None)
    if edge is not None and temp > edge - HYSTERESIS:
        return prev
    return want


def wanted(mode, pct, temp, prev=0):
    """The speed to set now. None: not controlled."""
    if mode == "auto":
        return auto_pct(temp if temp is not None else 99.0, prev)   # no reading: as if hot, never silent
    if mode == "fixed":
        # back to the speed chosen only HYSTERESIS° under HOT (18.12.2026): at the edge it went 100% and back every
        # 5 seconds, heard as the fan surging
        if temp is not None and (temp >= HOT or (prev == 100 and pct < 100 and temp > HOT - HYSTERESIS)):
            return 100
        return pct
    if mode == "off":
        return 0
    return None


def hold(want, prev, since, now):
    """By temperature (auto): a slower speed only after the speed now has run MIN_HOLD seconds. In the device's log (19.12.2026) auto went
    0% and 10% and back every 20 to 45 seconds at 55°: 10% cools the Pi 4 below 52° in seconds and it is back at 55°
    a moment later. Each start of the motor is a pull on the 5 V that the screen shares. Faster is always at once."""
    if want is not None and prev is not None and want < prev and now - since < MIN_HOLD:
        return prev
    return want


HWMON = Path(os.environ.get("ARMONICO_HWMON", "/sys/class/hwmon"))
LOW_CAP = 50                                 # the most the fan runs at while the Pi's 5 V is low (20.12.2026)
LOW_KEEP = 600                               # seconds the cap stays after the last low reading


def under_voltage(root=None):
    """True while the Pi's 5 V is low now (the firmware's under-voltage alarm, hwmon rpi_volt in0_lcrit_alarm), None
    when it cannot be read. 20.12.2026 ("touches by themselves since the fan script, the fan at 100%"): the screen takes
    its 5 V from the Pi, and a touch panel's controller makes touches nobody made when its supply sags; the fan at
    100% is the largest load the script added."""
    root = Path(root or HWMON)
    try:
        for d in root.iterdir():
            try:
                if (d / "name").read_text().strip() == "rpi_volt":
                    return (d / "in0_lcrit_alarm").read_text().strip() == "1"
            except OSError:
                continue
    except OSError:
        pass
    return None


def low_cap(want, low_at, now, temp):
    """The speed while the 5 V was low in the last LOW_KEEP seconds: at most LOW_CAP, unless the Pi is hot (HOT)."""
    if want is None or low_at is None or now - low_at > LOW_KEEP:
        return want
    if temp is not None and temp >= HOT:
        return want
    return min(want, LOW_CAP)


def read_temp():
    try:
        return int(TEMP_FILE.read_text().strip()) / 1000.0
    except (OSError, ValueError):
        return None


# ---------------------------------------------------------------- I2C
class NoBus(OSError):
    """/dev/i2c-1 is not there: I2C is off (config.txt), or the i2c-dev module is not loaded."""


class NoHat(OSError):
    """Nothing answers at 0x1a."""


def write_speed(pct, dev=None):
    """One byte to the HAT. NoBus or NoHat when it cannot be done."""
    dev = dev or I2C_DEV
    if not os.path.exists(dev):
        try:
            subprocess.run(["modprobe", "i2c-dev"], capture_output=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            pass
        if not os.path.exists(dev):
            raise NoBus(errno.ENOENT, f"{dev} is not there")
    fd = os.open(dev, os.O_RDWR)
    try:
        fcntl.ioctl(fd, I2C_SLAVE, ADDRESS)
        try:
            os.write(fd, bytes([max(0, min(100, int(pct)))]))
        except OSError as e:
            if e.errno in (errno.ENXIO, errno.EREMOTEIO, errno.EIO, errno.ETIMEDOUT, errno.EAGAIN):
                raise NoHat(e.errno, "no answer at 0x1a") from None
            raise
    finally:
        os.close(fd)


def put_status(**data):
    data["at"] = int(time.time())
    tmp = STATUS.with_name(f".{STATUS.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(json.dumps(data))
        os.chmod(tmp, 0o644)
        os.replace(tmp, STATUS)
    except OSError:
        pass


def read_status(path=None):
    try:
        d = json.loads(Path(path or STATUS).read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


# ---------------------------------------------------------------- config.txt
def level_board(model_path=None):
    """A Pi 3 or 4: I2C on and the power button read by GPIO3's level. False on a Pi 5 and off a Pi."""
    try:
        model = Path(model_path or PI_MODEL).read_text(errors="replace")
    except OSError:
        return False
    return model.startswith("Raspberry Pi") and "Raspberry Pi 5" not in model and "Raspberry Pi 500" not in model


def boot_text(text, level):
    """config.txt for the power button read by GPIO3's level (level: a Pi 3 or 4) or by the overlay. Level:
    Armonico's block turns I2C on at the end of the file ([all], so no filter section above narrows it) and the
    power button's overlay lines are taken out. Not: no block, the overlay back if no gpio-shutdown line is there,
    and I2C off, since GPIO3 is the overlay's. Nothing else in the file is touched."""
    blocks = ((BEGIN, END),) + OLD_BLOCKS
    out, inside = [], None
    for ln in text.splitlines():
        s = ln.strip()
        if inside is None:
            inside = next((e for b, e in blocks if s.startswith(b)), None)
            if inside is None:
                out.append(ln)
            continue
        if s == inside:
            inside = None
    if level:
        out = [ln for ln in out if ln.strip() != POWER_NOTE and ln.strip().replace(" ", "") != POWER_LINE]
    else:
        out = [("#" + ln.lstrip()) if ln.lstrip().startswith("dtparam=i2c_arm=on") else ln for ln in out]
    while out and not out[-1].strip():
        out.pop()
    rest = "\n".join(out) + ("\n" if out else "")
    if level:
        return rest + ("\n" if rest else "") + "\n".join([BEGIN, "[all]", "dtparam=i2c_arm=on", END]) + "\n"
    if not any(re.match(r"\s*dtoverlay=gpio-shutdown\b", ln) for ln in out):
        rest += ("\n" if rest else "") + POWER_NOTE + "\n" + POWER_LINE + "\n"
    return rest


def write_boot(text, path=None):
    """config.txt replaced in one step: a copy beside it, flushed, then renamed over it (the FAT boot partition renames
    in place), so a power cut leaves the old file or the new one, never half of one. root_actions writes through it."""
    path = Path(path or BOOT_CONFIG)
    tmp = path.with_name(".config.txt.armonico")
    with open(tmp, "w") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    try:
        fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        pass


def apply_boot(level, path=None):
    """config.txt made to match; True when it changed (a restart is needed)."""
    path = Path(path or BOOT_CONFIG)
    old = path.read_text()
    new = boot_text(old, level)
    if new == old:
        return False
    write_boot(new, path)
    return True


# ---------------------------------------------------------------- the service
def run():
    mode, pct = read_conf()
    if mode == "none":
        put_status(mode="none", state="none", pct=None, temp=read_temp())
        return 0
    prev, last_write, said, first = 0, -REWRITE, None, True     # the first write at once: soon after the start it waited
    since = -MIN_HOLD                            # when the speed now was set
    low_at, low_said = None, False               # the last time the 5 V was read low; said in the log
    while True:
        temp = read_temp()
        now = time.monotonic()
        want = wanted(mode, pct, temp, prev)
        cool = want                              # what the temperature alone asks for now
        if mode == "auto":                       # a fixed speed goes back from its hot 100% as before
            want = hold(want, prev, since, now)
        if under_voltage():
            low_at = now
            if not low_said:
                print(f"Fan: the Pi's 5 V is low (under-voltage, {temp if temp is None else round(temp, 1)}°): the fan "
                      f"at most {LOW_CAP}% for {LOW_KEEP // 60} minutes, so the screen keeps its power", flush=True)
                low_said = True
        elif low_at is not None and now - low_at > LOW_KEEP and low_said:
            print("Fan: the 5 V has been fine for 10 minutes: the fan as set again", flush=True)
            low_said = False
        want = low_cap(want, low_at, now, temp)
        state = "ok"
        if want != prev or now - last_write >= REWRITE or said is not None:
            try:
                write_speed(want)
                if first or said is not None or want != prev:
                    print(f"Fan at {want}% ({mode}, {temp if temp is None else round(temp, 1)}°)", flush=True)
                if want != prev:
                    since = now
                prev, last_write, said, first = want, now, None, False
            except NoBus:
                state = "no-i2c"
            except NoHat:
                state = "no-hat"
            except OSError as e:
                state = "no-hat"
                if said != str(e):
                    print(f"Fan: {e}", flush=True)
            if state != "ok":
                if said != state:
                    print("Fan: I2C is not on yet, it is after the restart" if state == "no-i2c"
                          else "Fan: no Argon Fan HAT answers at 0x1a on I2C bus 1", flush=True)
                said = state
        # 20.12.2026 ("10% at 40°, never past 50"): a speed kept by MIN_HOLD after the Pi cooled, said with the
        # seconds left before it may slow down, so the card does not look wrong
        held = mode == "auto" and cool is not None and want is not None and cool < want
        put_status(mode=mode, pct=prev if state == "ok" else None, want=want, state=state,
                   temp=None if temp is None else round(temp, 1),
                   slow_in=max(0, int(MIN_HOLD - (now - since))) if held else None)
        time.sleep(NO_BUS_LOOK if state == "no-i2c" else LOOK)


def main(argv):
    if argv[:1] == ["--boot"]:
        if not BOOT_CONFIG.exists():
            print("no-config")
            return 0
        print("changed" if apply_boot(level_board()) else "same")
        return 0
    if argv[:1] == ["--set"] and len(argv) == 2:
        write_speed(int(argv[1]))
        return 0
    if argv:
        print(__doc__)
        return 2
    return run()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
