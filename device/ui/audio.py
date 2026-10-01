"""audio.py - the sound output, through PipeWire (the sound server of Raspberry Pi OS's desktop).

Every program on the device plays to PipeWire's default output: the keys, the rest video, the
test tone. Choosing an output only changes that default, and PipeWire moves what is playing at once.
"off" mutes the default.

The Pi's HDMI sound is never offered or chosen: a setting "hdmi" or "both" kept from before plays on
AUX. A USB sound device (headphones, a sound card, a speaker) is the
setting "usb:<its PipeWire name>", a Bluetooth one (headphones, a speaker: A2DP through BlueZ) "bt:<its
PipeWire name>", and any other set of outputs together is "mix": a combine sink
made with pactl (module-combine-sink of pipewire-pulse) from the names in the setting sound_mix.
The screen runs as the same user as PipeWire, so no root is needed.
"""
import json
import re
import subprocess
from pathlib import Path

OUTPUTS = ("aux", "off")
MIX = "armonico_mix"        # the combine sink of the "mix" setting
USB = "usb:"                # the setting of one USB sound device: "usb:" and its PipeWire node name
BT = "bt:"                  # the same for a Bluetooth sound device (node bluez_output.AA_BB_CC_DD_EE_FF.1)
DRM = Path("/sys/class/drm")


def _run(*cmd, timeout=5):
    return subprocess.run(list(cmd), capture_output=True, text=True, timeout=timeout)


_SEEN = {"sig": None, "found": []}


def _signature():
    """The outputs in a few bytes: the id and name of each, from pactl's short list. Far cheaper than pw-dump
    (every object of the graph as JSON), so sinks() asks pw-dump only when this changed. None when unreadable."""
    try:
        r = _run("pactl", "list", "short", "sinks", timeout=3)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    return tuple(tuple(line.split("\t")[:2]) for line in (r.stdout or "").splitlines() if line.strip())


def sinks(dump=None):
    """PipeWire's outputs: [{id, name, card, desc}]. dump is pw-dump's JSON text, for tests.
    The same outputs as the last look (by pactl's short list): the last answer again, without pw-dump."""
    if dump is None:
        sig = _signature()
        if sig is not None and sig == _SEEN["sig"]:
            return [dict(s) for s in _SEEN["found"]]
        try:
            dump = _run("pw-dump").stdout
        except (OSError, subprocess.SubprocessError):
            return []
        out = _parse_sinks(dump)
        if sig is not None and out:                 # an empty answer (PipeWire restarting) is never kept
            _SEEN.update(sig=sig, found=[dict(s) for s in out])
        return out
    return _parse_sinks(dump)


def _parse_sinks(dump):
    try:
        objs = json.loads(dump or "[]")
    except ValueError:
        return []
    out = []
    for o in objs:
        props = ((o.get("info") or {}).get("props") or {})
        if o.get("type") != "PipeWire:Interface:Node" or props.get("media.class") != "Audio/Sink":
            continue
        s = {"id": o.get("id"), "name": props.get("node.name", ""),
             "card": props.get("alsa.card_name") or props.get("api.alsa.card.name") or "",
             "desc": props.get("node.description") or props.get("node.nick") or ""}
        if props.get("api.bluez5.codec") or props.get("api.bluez5.profile"):
            # a Bluetooth output: the codec it plays with (SBC, SBC-XQ, AAC ...) and its profile (a2dp-sink for music,
            # headset-head-unit for calls: mono and narrow), shown on the Output page
            s["codec"] = str(props.get("api.bluez5.codec") or "").replace("_", "-").upper()
            s["bt_profile"] = str(props.get("api.bluez5.profile") or "")
        out.append(s)
    return out


def bt_quality(found):
    """{key: (codec, call)} of the Bluetooth outputs there now: the codec in capitals, and whether it is on a
    headset (call) profile, which sounds far worse than music (A2DP)."""
    return {BT + s["name"]: (s.get("codec", ""), s.get("bt_profile", "").startswith(("headset", "hfp", "hsp")))
            for s in found if str(s.get("name", "")).startswith("bluez_output.")}


def hdmi_connected():
    """Always False: no HDMI output is offered or chosen anywhere."""
    return False


def pick(out, found=None, port=None):
    """The output's PipeWire id for a setting, or None when PipeWire has no such output (yet)."""
    found = sinks() if found is None else found
    if out.startswith(USB):
        return next((s["id"] for s in found if s["name"] == out[len(USB):]), None)
    if out.startswith(BT):
        return next((s["id"] for s in found if s["name"] == out[len(BT):]), None)
    if out == "mix":
        return next((s["id"] for s in found if s["name"] == MIX), None)
    if out in ("both", "hdmi"):
        return None
    # aux, and off (muted on the jack)
    return next((s["id"] for s in found if not is_usb(s) and not is_bt(s)
                 and ("headphones" in s["card"].lower() or "bcm2835" in s["name"].lower())
                 and "hdmi" not in (s["card"] + s["name"]).lower()), None)


def is_usb(s):
    """A sink of a USB sound device: ALSA names its nodes after the bus they are on."""
    return s["name"].startswith("alsa_output.usb-")


def is_bt(s):
    """A sink of a Bluetooth device: WirePlumber names its nodes bluez_output.<address>.<n>."""
    return s["name"].startswith("bluez_output.")


def is_ext(key):
    """A key of a device that comes and goes: a USB sound device or a Bluetooth one."""
    return isinstance(key, str) and key.startswith((USB, BT))


def bt_mac(key):
    """The address inside a Bluetooth output's key or node name (AA:BB:CC:DD:EE:FF), or None."""
    import re
    m = re.search(r"bluez_output\.((?:[0-9A-Fa-f]{2}_){5}[0-9A-Fa-f]{2})", key or "")
    return m.group(1).replace("_", ":").upper() if m else None


def usb_dev(key):
    """A USB output's device, without the profile at the end of its node name: the same headphones are
    "...H340-00.analog-stereo" on one profile and "...H340-00.iec958-stereo" on another."""
    if key.startswith(BT):
        key = key[len(BT):]                   # bluez_output.<address>.<n>: the device is the address
        return key.rsplit(".", 1)[0] if key.startswith("bluez_output.") else key
    name = key[len(USB):] if key.startswith(USB) else key
    return name.rsplit(".", 1)[0] if name.startswith("alsa_output.usb-") else name


def usb_label(s):
    """A USB device's name as the screen shows it: PipeWire's description without the profile's words."""
    d = (s.get("desc") or s.get("card") or s["name"]).strip()
    for tail in (" Analog Stereo", " Digital Stereo (IEC958)", " Digital Stereo", " Mono", " Stereo"):
        if d.endswith(tail) and len(d) > len(tail):
            d = d[: -len(tail)]
            break
    return d[:40]


def keys_now(found=None, hdmi=None):
    """The outputs there now, as setting keys with their names: [(key, label)]. AUX first, then HDMI
    while a screen is on it, then each USB sound device."""
    # AUX is always there, and HDMI whenever a screen is on it: their outputs may be missing from
    # PipeWire for a moment (just after boot, or the HDMI profile still off), which apply() puts right
    found = sinks() if found is None else found
    hdmi = hdmi_connected() if hdmi is None else hdmi
    out = [("aux", "AUX")]
    out += [(USB + s["name"], usb_label(s)) for s in found if is_usb(s)]
    out += [(BT + s["name"], usb_label(s)) for s in found if is_bt(s)]
    return out


def bt_a2dp(text=None):
    """A Bluetooth device left on its headset profile (mono, with the microphone) is set back to its best A2DP
    profile. Nothing here asks for the headset profile (bluetooth.autoswitch-to-headset-profile is off), but
    WirePlumber gives a device back the profile it had last, set by another program or an older version, and on it
    the device plays a phone-call sound or nothing the mix can use. text: pactl list cards, for tests. Returns the
    cards that were set."""
    import re
    if text is None:
        try:
            text = _run("pactl", "list", "cards", timeout=5).stdout or ""
        except (OSError, subprocess.SubprocessError):
            return []
    done = []
    for block in re.split(r"\n(?=Card #)", text):
        name = re.search(r"^\s*Name:\s*(bluez_card\.\S+)", block, re.M)
        act = re.search(r"^\s*Active Profile:\s*(\S+)", block, re.M)
        if not name or not act or not act.group(1).startswith(("headset", "handsfree", "off")):
            continue
        best = None
        for m in re.finditer(r"^\s*(a2dp[-_]sink\S*):.*?priority:\s*(\d+).*?available:\s*(\w+)", block, re.M):
            if m.group(3) != "no" and (best is None or int(m.group(2)) > best[1]):
                best = (m.group(1), int(m.group(2)))
        if best:
            try:
                _run("pactl", "set-card-profile", name.group(1), best[0], timeout=5)
                done.append(name.group(1))
            except (OSError, subprocess.SubprocessError):
                pass
    return done


def bt_no_a2dp(text=None):
    """The Bluetooth devices left with no music profile at all: their card offers only the headset one (HSP/HFP,
    mono, 8 kHz), so bt_a2dp has nothing to set. It happens when the sound system restarts under a connected device:
    the device comes back on its call link only. Asking it for its sound again (root_actions bt-reconnect) opens
    the music link. Their addresses, AA:BB:..., from pactl list cards (text, for tests)."""
    import re
    if text is None:
        try:
            text = _run("pactl", "list", "cards", timeout=5).stdout or ""
        except (OSError, subprocess.SubprocessError):
            return []
    out = []
    for block in re.split(r"\n(?=Card #)", text):
        name = re.search(r"^\s*Name:\s*bluez_card\.(\S+)", block, re.M)
        act = re.search(r"^\s*Active Profile:\s*(\S+)", block, re.M)
        if not name or not act or not act.group(1).startswith(("headset", "handsfree")):
            continue
        if re.search(r"^\s*a2dp[-_]sink\S*:.*available:\s*(?!no)\w+", block, re.M):
            continue                                 # a music profile is there: bt_a2dp sets it
        out.append(name.group(1).replace("_", ":").upper())
    return out


def ext_ids(found=None):
    """The node id of each USB and Bluetooth output there now, by its setting key: {key: id}. A device that went
    and came back has the same key and a new id."""
    found = sinks() if found is None else found
    return {(BT if is_bt(s) else USB) + s["name"]: s["id"] for s in found if is_bt(s) or is_usb(s)}


def node_name(key, found, port=None):
    """The PipeWire node name behind a single output's key, or None when it is not there."""
    sid = pick(key, found, port)
    return next((s["name"] for s in found if s["id"] == sid), None) if sid is not None else None


def mix_unload():
    """Takes away the combine sink of an earlier "mix", if pactl made one."""
    try:
        r = _run("pactl", "list", "short", "modules")
    except (OSError, subprocess.SubprocessError):
        return
    for line in (r.stdout or "").splitlines():
        f = line.split("\t")
        if len(f) >= 3 and f[1] == "module-combine-sink" and f"sink_name={MIX}" in f[2]:
            try:
                _run("pactl", "unload-module", f[0])
            except (OSError, subprocess.SubprocessError):
                pass


def _off_mix(tries=10, step=0.1, to_aux=True):
    """Before the combine sink is taken away, the Pi's own output is made the default and the streams playing into
    the mix are given a moment (at most 1 s) to follow it there (14.12.2026): taken away under them, the keys' and
    the screen's streams lost their output at once when a second Bluetooth device connected, and the screen fell.
    They are not moved by hand (pactl move-sink-input): a moved stream stays on that output for good, and with
    Bluetooth chosen it stayed on the muted AUX clock, so nothing was heard anywhere (14.12.2026, unpin_streams).
    True when the mix had no stream left when it went."""
    import time
    try:
        idx = {f[1]: f[0] for f in (line.split("\t") for line in
               (_run("pactl", "list", "short", "sinks", timeout=3).stdout or "").splitlines()) if len(f) >= 2}
        if MIX not in idx:
            return False
        if to_aux:                                   # apply going to one output has made that the default already
            aux = pick("aux")
            if aux is None:
                return False
            _run("wpctl", "set-default", str(aux))
        for _ in range(tries):
            left = [f for f in (line.split("\t") for line in
                    (_run("pactl", "list", "short", "sink-inputs", timeout=3).stdout or "").splitlines())
                    if len(f) >= 2 and f[1] == idx[MIX]]
            if not left:
                return True
            time.sleep(step)
        return False
    except (OSError, subprocess.SubprocessError):
        return False


def unpin_streams():
    """Every stream that a move had tied to one output follows the default again: its target.object (and the older
    target.node) taken away in PipeWire's default metadata, which WirePlumber keeps for the next start too. The
    build of 14.12.2026 moved the keys' and the screen's streams to AUX by hand, so they stayed there, under the
    muted clock of a Bluetooth output, and nothing was heard on Bluetooth. The mix's own streams into its outputs
    (output.armonico_mix_...) keep theirs. The number of streams set free."""
    import json
    try:
        r = _run("pactl", "-f", "json", "list", "sink-inputs", timeout=3)
        items = json.loads(r.stdout or "[]") if r.returncode == 0 else []
    except (OSError, subprocess.SubprocessError, ValueError):
        return 0
    n = 0
    for it in items if isinstance(items, list) else []:
        props = (it or {}).get("properties") or {}
        oid = props.get("object.id")
        name = str(props.get("node.name") or "")
        if not oid or name.startswith("output." + MIX) or name.startswith(MIX):
            continue
        for key in ("target.object", "target.node"):
            try:
                _run("pw-metadata", "-n", "default", "-d", str(oid), key, timeout=3)
            except (OSError, subprocess.SubprocessError):
                pass
        n += 1
    return n


def mix_here(names):
    """True when pactl already has the combine sink MIX over exactly these sinks."""
    try:
        r = _run("pactl", "list", "short", "modules")
    except (OSError, subprocess.SubprocessError):
        return False
    want = f"sinks={','.join(names)}"
    for line in (r.stdout or "").splitlines():
        f = line.split("\t")
        if len(f) >= 3 and f[1] == "module-combine-sink" and f"sink_name={MIX}" in f[2]:
            return want in f[2].split()
    return False


def mix_load(names):
    """A combine sink named MIX over these PipeWire sinks. True when pactl took it.
    The same mix that is there already is kept: made again, it was a new output with a new id, and the rest video
    started over about 2 seconds after the screen program started (the output looked changed)."""
    if mix_here(names) and pick("mix") is not None:
        return True
    _off_mix()
    mix_unload()
    try:
        r = _run("pactl", "load-module", "module-combine-sink", f"sink_name={MIX}", "sinks=" + ",".join(names))
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


def valid(out, mix=()):
    return out in OUTPUTS or (out.startswith(USB) and len(out) > len(USB)) or \
        (out.startswith(BT) and len(out) > len(BT)) or (out == "mix" and len(mix) >= 2)


QUANTUM = 512               # PipeWire's own block (device/pipewire/80-armonico.conf, default.clock.quantum)


def hold_quantum(on):
    """While a Bluetooth output plays, the whole sound graph stays on QUANTUM frames: the rest video asks for 2048
    (80-armonico-pulse.conf) and a Bluetooth output that is playing when the quantum changes stutters and then goes
    silent until it connects again (github.com/pop-os/cosmic-osd/issues/243). Measured on the device: everything on
    the speaker went silent as soon as the video started, while a tone sent straight to it was heard. The setting
    clock.force-quantum overrides any node's node.force-quantum (pipewire 1.4.2 src/pipewire/context.c,
    get_quantums), so the video asks and nothing changes. 0 gives the choice back to the nodes. True when it was set."""
    try:
        r = _run("pw-metadata", "-n", "settings", "0", "clock.force-quantum", str(QUANTUM if on else 0))
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


def force_quantum_now():
    """The value of clock.force-quantum in PipeWire's settings now, or None when it cannot be read."""
    try:
        r = _run("pw-metadata", "-n", "settings", "0", "clock.force-quantum", timeout=3)
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"key:'clock\.force-quantum' value:'(\d+)'", r.stdout or "")
    return int(m.group(1)) if m else 0


def keep_bt_quantum():
    """20.12.2026, "many Bluetooth cuts on the device after 185": clock.force-quantum lives in PipeWire's runtime
    settings and is gone after PipeWire or WirePlumber restarts, and a Bluetooth output that came back on its own
    (switched on again, after a boot) never went through apply(). Then the rest video's 2048 changes the block
    under a playing Bluetooth output, which cuts it (hold_quantum). Called every few seconds: while a Bluetooth
    output is there, the hold is put back if it was lost. Cheap: pactl's short list, and pw-metadata only with a
    Bluetooth output. True when it set it again."""
    sig = _signature()
    if not sig or not any(len(row) > 1 and row[1].startswith("bluez_output.") for row in sig):
        return False
    if force_quantum_now() in (None, QUANTUM):
        return False
    return hold_quantum(True)


REC_QUANTUM = 1024           # the smallest block while the screen records (rec_quantum)


def rec_quantum(on):
    """While the screen records, the graph's blocks are REC_QUANTUM frames at least (about 21 ms) and not 256 or 512
    (11.12.2026): a USB output stuttered while a recording ran, with Wi-Fi off, the network on a cable and Bluetooth
    on but connected to nothing. The recording adds a monitor stream and two more cards' worth of work beside the
    picture's encoder, and on short blocks the USB card ran dry. clock.min-quantum raises only the floor: a node that
    asks for more still gets it (the rest video's 2048), and hold_quantum's clock.force-quantum for a Bluetooth output
    still wins, so a Bluetooth output never sees a change. 0 gives the floor back. True when it was set."""
    try:
        r = _run("pw-metadata", "-n", "settings", "0", "clock.min-quantum", str(REC_QUANTUM if on else 0))
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


def apply(out, mix=()):
    """Makes the setting PipeWire's default output. mix: the keys of a "mix". (ok, message)."""
    if not valid(out, mix):
        return False, "snd.fail"
    bt_in = out.startswith(BT) or (out == "mix" and any(isinstance(k, str) and k.startswith(BT) for k in mix))
    unpin_streams()                                  # every stream follows the default (none left on a muted clock)
    if bt_in:
        hold_quantum(True)                           # before the Bluetooth output is linked: it never sees a change
    clock = None                                     # the Pi's output a Bluetooth device alone plays beside (bt_clock)
    if out == "mix":
        found = sinks()
        names = [node_name(k, found) for k in mix]
        if None in names:
            return False, "snd.none"
        if not mix_load(names):
            return False, "snd.fail"
        sid = _wait_mix()
    else:
        clock = bt_clock(out) if out.startswith(BT) else None
        sid = None
        if clock is not None:
            sid = _wait_mix()
            if sid is None:
                clock = None
        if sid is None:
            sid = pick(out)
    if sid is None:
        return False, "snd.none"
    try:
        r = _run("wpctl", "set-default", str(sid))
        if r.returncode:
            return False, "snd.fail"
        _run("wpctl", "set-mute", str(sid), "1" if out == "off" else "0")
        if out != "mix" and clock is None:
            _off_mix(to_aux=False)                   # its streams follow the new default first, then it goes
            mix_unload()                             # an earlier mix is not left playing to nobody
        # every built-in output at full level: the device's own volume sets what is heard. WirePlumber
        # keeps a card's last level, and an old 40% left the small speakers faint and muffled. The harsh
        # sound on HDMI was its buffer running dry, not the level (80-armonico-wireplumber.conf). A USB
        # device keeps its own level: headphones at full could be far too loud in the ears.
        for s in sinks():
            if is_usb(s) or is_bt(s) or s["name"] == MIX:
                continue
            hdmi = "hdmi" in (s["card"] + s["name"]).lower()
            if hdmi:
                continue                             # HDMI: its output is left alone
            _run("wpctl", "set-volume", str(s["id"]), "1.0")
            if out != "off" and s["id"] != sid:
                _run("wpctl", "set-mute", str(s["id"]), "0")     # muted as such a clock before: heard again
        if clock is not None:
            # the clock for the Bluetooth device, silent: the mix's own stream into it is muted, never the output
            # itself. With the AUX output muted the Bluetooth device in the same mix played nothing either, and
            # Bluetooth had sound only with AUX chosen beside it.
            _mute_streams_on(clock["name"])
        if out.startswith(BT) or (out == "mix" and any(k.startswith(BT) for k in mix)):
            for s in sinks():
                if is_bt(s):
                    _run("wpctl", "set-mute", str(s["id"]), "0")  # a Bluetooth output left muted from before
        # the AUX jack's own mixer back at 0 dB: its top is +4 dB, where it distorts. The WirePlumber
        # rule keeps PipeWire off that mixer; this puts it right if anything moved it anyway.
        _run("amixer", "-c", "Headphones", "-q", "sset", "PCM", "0dB")
        if not bt_in:
            hold_quantum(False)                      # no Bluetooth output now: the video gets its 2048 again
    except (OSError, subprocess.SubprocessError):
        return False, "snd.fail"
    return True, ""


def _mute_streams_on(sink_name, tries=10, step=0.1):
    """Mutes every stream that plays straight into this output: while it is the clock of a Bluetooth device alone,
    everything plays to the mix, so those are the mix's own streams. They show up a moment after the mix: looked for
    at most 10 times in 1 s. True when one was muted."""
    import time
    for _ in range(tries):
        try:
            idx = {f[1]: f[0] for f in (line.split("\t") for line in
                   (_run("pactl", "list", "short", "sinks", timeout=3).stdout or "").splitlines()) if len(f) >= 2}
            want = idx.get(sink_name)
            ins = [f[0] for f in (line.split("\t") for line in
                   (_run("pactl", "list", "short", "sink-inputs", timeout=3).stdout or "").splitlines())
                   if len(f) >= 2 and want is not None and f[1] == want]
        except (OSError, subprocess.SubprocessError):
            return False
        if ins:
            for i in ins:
                try:
                    _run("pactl", "set-sink-input-mute", i, "1")
                except (OSError, subprocess.SubprocessError):
                    pass
            return True
        time.sleep(step)
    return False


def _wait_mix(tries=10, step=0.2):
    """The combine sink's id: it shows up a moment after pactl made it. Looked for at most 10 times in 2 s, each
    look the short pactl list (sinks() asks pw-dump only once it is there)."""
    import time
    for i in range(tries):
        sid = pick("mix")
        if sid is not None or i == tries - 1:
            return sid
        time.sleep(step)
    return None


def bt_clock(out):
    """A Bluetooth device alone: played through a mix with one of the Pi's own outputs (AUX, else HDMI), which is
    kept silent (apply). The sink, or None when there is none and the device plays alone.

    On the device a Bluetooth output alone stayed silent (the keys, the video, everything), while the same device
    in a mix with AUX or HDMI played: alone it has to drive PipeWire's graph with its own clock, and in a mix it
    follows the Pi's sound card, which the device has always run on. So it always plays in a mix, the Pi's output
    silent beside it: the mix's stream into it is muted (apply), the output itself stays open and unmuted."""
    found = sinks()
    bt = node_name(out, found)
    cid = pick("aux", found)
    clock = next((s for s in found if s["id"] == cid), None) if cid is not None else None
    if not bt or clock is None or not mix_load([bt, clock["name"]]):
        return None
    return clock


def default_id():
    """PipeWire's default output now, as its id, or None."""
    try:
        r = _run("wpctl", "inspect", "@DEFAULT_AUDIO_SINK@")
    except (OSError, subprocess.SubprocessError):
        return None
    first = (r.stdout or "").split(",", 1)[0].split()
    return first[1] if r.returncode == 0 and len(first) == 2 and first[0] == "id" else None


