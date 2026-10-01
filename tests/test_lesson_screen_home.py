"""The smart home page's house: Home Assistant's address and token handed to the lesson engine (ha_share.sh, and
root_actions.ha_share on the device), read from RUN_DIR/ha.env, and Home Assistant's states summed up for the tiles."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp(prefix="armonico-home-"))
os.environ.setdefault("DATA_DIR", str(TMP / "data"))
os.environ.setdefault("SONGS_DIR", str(TMP / "songs"))
os.environ.setdefault("RUN_DIR", str(TMP / "run"))

import sys                                      # noqa: E402
sys.path.insert(0, str(ROOT / "lessons"))
import piano_game as game                       # noqa: E402

SECRETS = ("MQTT_ADMIN_SECRET='broker-secret'\nHA_URL='http://ha.local:8123'\nHA_TOKEN='abcdefghijklmnopqrstuvwxyz'\n"
           "TELEGRAM_TOKEN='123:bot-secret'\nHA_DEVICE_URL='http://10.0.0.2:8123'\nHA_DEVICE_TOKEN='devicetoken12345678901'\n")


class Share(unittest.TestCase):
    def test_only_home_assistant_lines_are_handed_over(self):
        d = Path(tempfile.mkdtemp())
        (d / "secrets.env").write_text(SECRETS)
        subprocess.run(["sh", str(ROOT / "lessons" / "ha_share.sh"), str(d / "secrets.env"), str(d / "ha.env"), str(os.getuid())], check=True)
        out = (d / "ha.env").read_text()
        self.assertIn("HA_TOKEN='abcdefghijklmnopqrstuvwxyz'", out)
        self.assertIn("HA_DEVICE_TOKEN=", out)
        self.assertNotIn("TELEGRAM", out)
        self.assertNotIn("MQTT_ADMIN_SECRET", out)
        self.assertEqual((d / "ha.env").stat().st_mode & 0o777, 0o600)

    def test_a_link_left_in_the_service_folder_is_never_followed(self):
        top = Path(tempfile.mkdtemp())
        d = top / "run"
        d.mkdir()
        (top / "secrets.env").write_text(SECRETS)
        kept = top / "kept"
        kept.write_text("root's own")
        for name in ("ha.env.tmp", "ha.env"):
            (d / name).symlink_to(kept)
        subprocess.run(["sh", str(ROOT / "lessons" / "ha_share.sh"), str(top / "secrets.env"), str(d / "ha.env"), str(os.getuid())], check=True)
        self.assertEqual(kept.read_text(), "root's own")
        self.assertFalse((d / "ha.env").is_symlink())
        self.assertIn("HA_TOKEN=", (d / "ha.env").read_text())
        self.assertEqual([p.name for p in top.iterdir() if p.name.startswith(".ha")], [], "nothing left behind")

    def test_no_secrets_file_leaves_an_empty_share(self):
        d = Path(tempfile.mkdtemp())
        subprocess.run(["sh", str(ROOT / "lessons" / "ha_share.sh"), str(d / "none.env"), str(d / "ha.env"), str(os.getuid())], check=True)
        self.assertEqual((d / "ha.env").read_text(), "")

    def test_the_installer_s_token_comes_first_then_the_device_s(self):
        game.HA_SHARE.parent.mkdir(parents=True, exist_ok=True)
        game.HA_SHARE.write_text("HA_URL='http://ha.local:8123/'\nHA_TOKEN='abcdefghijklmnopqrstuvwxyz'\nHA_DEVICE_URL='http://10.0.0.2:8123'\nHA_DEVICE_TOKEN='dev'\n")
        self.assertEqual(game.ha_access(), ("http://ha.local:8123", "abcdefghijklmnopqrstuvwxyz"))
        game.HA_SHARE.write_text("HA_DEVICE_URL='http://10.0.0.2:8123'\nHA_DEVICE_TOKEN='devicetoken'\n")
        self.assertEqual(game.ha_access(), ("http://10.0.0.2:8123", "devicetoken"))
        game.HA_SHARE.write_text("HA_URL='javascript:alert(1)'\nHA_TOKEN='x'\n")
        self.assertEqual(game.ha_access(), (None, None))
        game.HA_SHARE.unlink()
        self.assertEqual(game.ha_access(), (None, None))
        game._HOME.update(t=0.0, data=None)
        self.assertEqual(game.home_states(), {"connected": False})


class Summary(unittest.TestCase):
    def test_lights_climate_temperature_tv_and_lately(self):
        st = [{"entity_id": "light.a", "state": "on", "attributes": {"friendly_name": "Desk"}, "last_changed": "2026-12-11T09:00:00+00:00"},
              {"entity_id": "light.b", "state": "off", "attributes": {"friendly_name": "Ceiling"}, "last_changed": "2026-12-11T08:00:00+00:00"},
              {"entity_id": "light.c", "state": "unavailable", "attributes": {}},
              {"entity_id": "climate.ac", "state": "cool", "attributes": {"friendly_name": "AC", "current_temperature": 26, "temperature": 23}},
              {"entity_id": "sensor.t", "state": "25.44", "attributes": {"friendly_name": "Room", "device_class": "temperature", "unit_of_measurement": "°C"}},
              {"entity_id": "sensor.h", "state": "50", "attributes": {"device_class": "humidity"}},
              {"entity_id": "media_player.speaker", "state": "idle", "attributes": {"friendly_name": "Speaker"}},
              {"entity_id": "media_player.tv", "state": "playing", "attributes": {"friendly_name": "TV", "device_class": "tv", "media_title": "Show"}},
              "junk", {"entity_id": 5}]
        s = game.home_summary(st)
        self.assertEqual(s["lights"], {"on": ["Desk"], "count": 2})
        self.assertEqual(s["climate"], {"name": "AC", "state": "cool", "now": 26, "target": 23})
        self.assertEqual(s["temps"], [{"name": "Room", "value": 25.4, "unit": "°C"}])
        self.assertEqual(s["tv"]["name"], "TV")
        self.assertEqual(s["recent"][0]["name"], "Desk")
        self.assertNotIn("token", repr(s).lower())

    def test_nothing_at_home_is_no_tiles(self):
        s = game.home_summary([])
        self.assertIsNone(s["lights"])
        self.assertEqual(s["temps"], [])
        self.assertEqual(s["recent"], [])


class Page(unittest.TestCase):
    def test_the_page_has_the_new_layout(self):
        p = game.PAGE
        for needle in ('id="houseTiles"', 'class="lidle stage"', 'id="charBtn"', 'id="setChar"', "/api/home", 'class="pane aboutsheet"'):
            self.assertIn(needle, p)
        self.assertNotIn("Classic · Auto</button>", p)
        self.assertNotIn("Her balcony", p)

    def test_primo_pictures_are_served(self):
        for f in ("idle", "blink", "happy"):
            self.assertIsNotNone(game.art_file(f"/art/primo/{f}.png"), f)
        self.assertIsNone(game.art_file("/art/primo/../../x.png"))

    def test_the_house_is_behind_the_screen_code(self):
        self.assertFalse("/api/home".startswith(game.UIHandler.OPEN_GETS))


if __name__ == "__main__":
    unittest.main()
