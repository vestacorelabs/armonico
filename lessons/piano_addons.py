"""piano_addons.py - optional add-ons kept beside the program, outside its public code (18.12.2026).

An add-on is a folder private/<name>/ at the top of the project. private/ is ignored by git, so it never
goes into a release or an update; the installer copies it to the machine when the copy it runs from has
it, and keeps the one already there when it does not (an update unpacks a release, which never has it).
With no private/ folder nothing here does anything, and the program is exactly the public one.

Each part of the program loads only its own file of an add-on, when the add-on has it:
  engine.py         the lesson engine (lessons/piano_game.py): setup(game), GET/POST routes, page snippets,
                    a guarded MQTT command, a step after each lesson, Hebrew for its replies
  device_ui.py      the device's screen (device/ui/app.py): VIEWS (mixin classes), NEXT, TEXTS
  root.py           the device's root actions (device/root_actions.py): ROOT_ACTIONS
  cli.py            the armonico command (cli/armonico.py): COMMANDS, GUARDED
  ha.py             the Home Assistant setup (setup/ha_setup.py): HA, run as "ha_setup.py <name>"
  install-hook.sh   sourced by install.sh (addon_<name>_ha, addon_<name>_run)
What each file may hold is written where it is read. Nothing an add-on does may stop the program: a file
that fails to load, or a hook that raises, is written to the log and skipped.
"""
import importlib.util
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent          # the project, or /opt/armonico on a machine
NAME = re.compile(r"^[a-z0-9_]+$")


def folder():
    """private/ beside the program. ARMONICO_ADDONS names another folder (the tests), "" none at all."""
    got = os.environ.get("ARMONICO_ADDONS")
    if got is not None:
        return Path(got) if got else None
    return ROOT / "private"


def _say(msg):
    print(f"Add-on: {msg}", file=sys.stderr, flush=True)


def _safe(path):
    """Run as root (the device's root actions, the installer's helpers), a file is loaded only when root owns it
    and nobody else may write it or its folder: otherwise any user could hand root their code."""
    if not hasattr(os, "geteuid") or os.geteuid() != 0:
        return True
    for p in (path, path.parent):
        st = p.stat()
        if st.st_uid != 0 or st.st_mode & 0o022:
            return False
    return True


def load(part, package=None, log=_say):
    """The modules of every add-on that has <part>.py, by name. With package (the device's screen), each is
    loaded inside that package, so its relative imports (from .canvas import W) work as in the screen's own files."""
    base = folder()
    out = []
    if base is None or not base.is_dir():
        return out
    for d in sorted(base.iterdir()):
        f = d / f"{part}.py"
        if not NAME.match(d.name) or not f.is_file():
            continue
        name = ""
        try:
            if not _safe(f):
                log(f"{d.name}/{f.name} skipped: as root, it must be root's and not writable by others")
                continue
            name = f"{package}.addon_{d.name}" if package else f"armonico_addon_{d.name}_{part}"
            spec = importlib.util.spec_from_file_location(name, f)
            mod = importlib.util.module_from_spec(spec)
            sys.modules[name] = mod
            spec.loader.exec_module(mod)
            mod.ADDON_NAME = d.name
            out.append(mod)
        except Exception as e:                       # nothing an add-on does stops the program
            if name:
                sys.modules.pop(name, None)
            log(f"{d.name}/{f.name} not loaded: {type(e).__name__}: {e}")
    return out


class live:
    """A part of the program as an add-on sees it: its names read at the moment they are asked for, so a
    value changed later (or a test's patch) is the one seen. Made from the part's globals(), which works
    whether the part runs as a program, is imported, or is loaded by a test under another name."""
    def __init__(self, names):
        object.__setattr__(self, "_names", names)

    def __getattr__(self, key):
        try:
            return self._names[key]
        except KeyError:
            raise AttributeError(key) from None


def call(mods, fn, *args, log=_say, **kw):
    """fn(*args) of every module that has it: the answers in order, None for one that raised (logged)."""
    out = []
    for m in mods:
        f = getattr(m, fn, None)
        if not callable(f):
            continue
        try:
            out.append(f(*args, **kw))
        except Exception as e:
            log(f"{getattr(m, 'ADDON_NAME', '?')}.{fn}: {type(e).__name__}: {e}")
            out.append(None)
    return out


def merged(mods, attr):
    """One dict from the same dict in every module (the first add-on wins a name)."""
    out = {}
    for m in mods:
        got = getattr(m, attr, None)
        if isinstance(got, dict):
            for k, v in got.items():
                out.setdefault(k, v)
    return out


def joined(mods, attr):
    """One tuple from the same tuple or list in every module."""
    out = []
    for m in mods:
        got = getattr(m, attr, None)
        if isinstance(got, (tuple, list)):
            out.extend(x for x in got if x not in out)
    return tuple(out)
