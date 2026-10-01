"""The Home Assistant side, as a real Home Assistant answered it (round 6 of the tests):

- a helper is created under its own id. Home Assistant takes the entity id from the name it is created with,
  so "Piano Telegram Bot" became input_text.piano_telegram_bot, never the input_text.piano_bot_entry the
  automations read, and every run made one more (_2, _3). The copies earlier runs made are removed.
- a package sent to a Home Assistant with no MQTT integration says so, instead of "wait a minute".
- a command the bridge answers gets an answer even when the bridge is not listening (the keyboard is off).
"""
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "setup"))
sys.path.insert(0, str(ROOT / "lessons"))
import ha_setup                                  # noqa: E402


def slug(name):
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


class FakeHA:
    """The helper collections the way Home Assistant keeps them: the id (and the entity id) from the name at
    creation, with _2, _3 when it is taken; update changes the name, never the id."""

    def __init__(self, items=None, mqtt=True):
        self.items = {d: list(v) for d, v in (items or {}).items()}
        self.mqtt = mqtt
        self.calls = []

    def _list(self, domain):
        return self.items.setdefault(domain, [])

    def call(self, type_, wait=120, **f):
        self.calls.append((type_, f))
        domain, _, op = type_.partition("/")
        items = self._list(domain)
        if op == "create":
            base = slug(f["name"])
            new, n = base, 1
            while any(i["id"] == new for i in items):
                n += 1
                new = f"{base}_{n}"
            item = {**f, "id": new}
            items.append(item)
            return item
        if op == "update":
            i = next(i for i in items if i["id"] == f[f"{domain}_id"])
            i.update({k: v for k, v in f.items() if k != f"{domain}_id"})
            return i
        if op == "delete":
            self.items[domain] = [i for i in items if i["id"] != f[f"{domain}_id"]]
            return None
        if op == "list":
            return [dict(i) for i in items]
        return None

    def rest(self, method, path, body=None, timeout=60):
        if path == "/api/states":
            return [{"entity_id": f"{d}.{i['id']}"} for d, v in self.items.items() for i in v] + \
                   [{"entity_id": f"automation.piano_{n}"} for n in range(20)]
        if path == "/api/config/config_entries/entry":
            return [{"domain": "mqtt"}] if self.mqtt else []
        return {}

    def ids(self, domain):
        return sorted(i["id"] for i in self._list(domain))


def run_package(ha):
    out = []
    with mock.patch.object(ha_setup, "say", lambda kind, text: out.append((kind, text))), \
         mock.patch.object(ha_setup, "keep_edited", lambda ha, auto: 0), \
         mock.patch.object(ha_setup, "publish_discovery", lambda *a: None), \
         mock.patch.object(ha_setup, "fix_entity_ids", lambda ha, sensors: (0, len(sensors), 0)), \
         mock.patch.object(ha_setup, "set_own_bot", lambda *a: None), \
         mock.patch.object(ha_setup.time, "sleep", lambda s: None), \
         mock.patch.dict("os.environ", {"MQTT_ADMIN_SECRET": "s" * 24}):
        ha_setup.cmd_package(ha, {"host": "127.0.0.1", "port": "1883"})
    return out


try:
    import yaml  # noqa: F401  the package is read with PyYAML
except ImportError:                              # pragma: no cover
    yaml = None


@unittest.skipIf(yaml is None, "PyYAML is missing")
class Helpers(unittest.TestCase):
    def test_created_under_the_id_the_automations_read(self):
        ha = FakeHA()
        run_package(ha)
        self.assertIn("piano_bot_entry", ha.ids("input_text"))
        self.assertIn("piano_own_bot", ha.ids("input_text"))
        names = {i["id"]: i["name"] for i in ha._list("input_text")}
        self.assertEqual(names["piano_bot_entry"], "Piano Telegram Bot")

    def test_a_second_run_makes_nothing_more(self):
        ha = FakeHA()
        run_package(ha)
        first = {d: ha.ids(d) for d in ha.items}
        out = run_package(ha)
        self.assertEqual({d: ha.ids(d) for d in ha.items}, first)
        self.assertIn(("ok", "Helpers: 0 created, 6 already there"), out)

    def test_the_copies_of_earlier_runs_go(self):
        made = [{"id": i, "name": n} for i, n in (("piano_telegram_bot", "Piano Telegram Bot"),
                                                  ("piano_telegram_bot_2", "Piano Telegram Bot"),
                                                  ("piano_own_telegram_bot", "Piano Own Telegram Bot"))]
        ha = FakeHA({"input_text": made + [{"id": "my_own", "name": "Piano Telegram Bot copy"}]})
        out = run_package(ha)
        ids = ha.ids("input_text")
        self.assertNotIn("piano_telegram_bot", ids)
        self.assertNotIn("piano_telegram_bot_2", ids)
        self.assertNotIn("piano_own_telegram_bot", ids)
        self.assertIn("my_own", ids)                     # another name: not one of ours
        self.assertTrue(any("3 copies under the wrong name removed" in t for _, t in out), out)

    def test_no_mqtt_integration_is_said_plainly(self):
        out = run_package(FakeHA(mqtt=False))
        text = " ".join(t for k, t in out if k == "warn")
        self.assertIn("no MQTT integration", text)
        self.assertIn("this machine's address", text)
        self.assertNotIn("in a minute", text)


class BridgeSilence(unittest.TestCase):
    def test_every_command_the_bridge_answers_has_a_fallback(self):
        text = (ROOT / "home-assistant" / "piano.yaml").read_text(encoding="utf-8")
        for payload in ("{{ {'/pianoplay': 'play', '/pianosongs': 'songs'}[command] }}|{{ chat }}|{{ args }}",
                        "reset|{{ chat }}|secret:{{ admin }}", "{{ command[4:] }}|{{ chat }}|{{ args }}"):
            i = text.index(f'payload: "{payload}"')
            after = text[i:i + 1400]
            self.assertIn("wait_for_trigger", after, payload)
            self.assertIn("topic: piano/shortcut/reply", after, payload)
            self.assertIn("wait.trigger is none", after, payload)
            self.assertIn("No answer from the piano", after, payload)


if __name__ == "__main__":
    unittest.main()
