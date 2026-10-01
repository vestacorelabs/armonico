#!/usr/bin/env python3
"""make-ha-json.py - turns the Linux Home Assistant package into what Armonico for Windows embeds.

The Windows app has no YAML reader, and Home Assistant's API takes JSON anyway (setup/ha_setup.py
loads the same file with PyYAML and sends it as JSON). So the package is converted once, here,
with its anchors resolved, and the one !secret (armonico_windows_admin_secret) becomes the placeholder
__ARMONICO_ADMIN_SECRET__, which the app replaces with its own admin secret before sending.
The blueprints go to Home Assistant as YAML text, so they are copied as text.

Both are first made into the package of pianoWindows/ by setup/ha_setup.py (variant_text): the same
topics under the app's own root, its own ids (sensor.armonico_windows_status ...), helpers and
automations, and the Telegram commands that name it (/pianostatus windows).

    python3 make-ha-json.py <armonico repo>/home-assistant <ArmonicoWin>/HomeAssistant
"""
import importlib.util
import json
import sys
from pathlib import Path

import yaml

PLACEHOLDER = "__ARMONICO_ADMIN_SECRET__"


def main(src, dst):
    src, dst = Path(src), Path(dst)
    dst.mkdir(parents=True, exist_ok=True)
    spec = importlib.util.spec_from_file_location("ha_setup", src.parent / "setup" / "ha_setup.py")
    ha = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ha)
    top = ha.piano_topics.WINDOWS

    def variant(path):
        return ha.variant_text(path.read_text(encoding="utf-8"), top)

    class Loader(yaml.SafeLoader):
        pass

    def secret(loader, node):
        name = loader.construct_scalar(node)
        if name != "armonico_windows_admin_secret":
            raise SystemExit(f"unexpected !secret {name}: teach the app about it first")
        return PLACEHOLDER

    Loader.add_constructor("!secret", secret)
    text = variant(src / "piano.yaml")
    # /run <name> runs a shortcut by name, and /help (/start) answers with the command list: the app has both
    # (run|chat|name and help|chat| on shortcut/cmd), the Linux bridge does not
    seq_if = "{{ command in ['/seqlist', '/seqadd', '/seqdel', '/seqlearn', '/seqcancel'] }}"
    seq_payload = 'payload: "{{ command[4:] }}|{{ chat }}|{{ args }}"'
    if text.count(seq_if) != 1 or text.count(seq_payload) != 1:
        raise SystemExit("the /seq* branch of piano.yaml changed: update the /run step here")
    text = text.replace(seq_if, "{{ command in ['/seqlist', '/seqadd', '/seqdel', '/seqlearn', '/seqcancel', '/run', '/help', '/start'] }}")
    text = text.replace(seq_payload, 'payload: "{{ \'run\' if command == \'/run\' else (\'help\' if command in [\'/help\', \'/start\'] else command[4:]) }}|{{ chat }}|{{ args }}"')
    pkg = yaml.load(text, Loader=Loader)
    (dst / "piano.json").write_text(json.dumps(pkg, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for f in sorted(src.glob("blueprint_*.yaml")):
        (dst / f.name).write_text(variant(f), encoding="utf-8")
    print(f"piano.json: {len(pkg['mqtt']['sensor'])} sensors, {len(pkg['automation'])} automations; "
          f"{len(list(src.glob('blueprint_*.yaml')))} blueprints")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(2)
    main(sys.argv[1], sys.argv[2])
