"""The system's own packages: install.sh updates them at every install and update, and Settings › System › Update
Linux does it from the screen through root (root_actions os-update)."""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "device"))


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Installer(unittest.TestCase):
    def test_every_install_and_update_upgrades_without_asking(self):
        src = (ROOT / "install.sh").read_text()
        self.assertLess(src.index("\nsystem_upgrade  "), src.index("\ninstall_packages\n"))     # before the packages
        self.assertLess(src.index("\nearly_packages\n"), src.index("\nsystem_upgrade  "))      # after the lists
        body = src[src.index("system_upgrade() {"):]
        body = body[:body.index("\n}\n")]
        for part in ("full-upgrade", "--force-confold", "ARMONICO_OFFLINE", "ARMONICO_NO_UPGRADE", "warn "):
            self.assertIn(part, body)
        # setup/update.sh runs install.sh, so an update from the screen or the lesson screen upgrades too
        self.assertIn("bash ./install.sh", (ROOT / "setup" / "update.sh").read_text())

    def test_offline_skips_it(self):
        src = (ROOT / "install.sh").read_text()
        body = src[src.index("system_upgrade() {"):]
        body = body[:body.index("\n}\n") + 3]
        script = 'step(){ :; }; busy(){ :; }; ok(){ :; }; warn(){ :; }; apt-get(){ echo RAN >&3; }\n' + body + "\nsystem_upgrade 3>&1"
        for env, want in (({"ARMONICO_OFFLINE": "yes"}, ""), ({"ARMONICO_NO_UPGRADE": "yes"}, ""), ({}, "RAN")):
            r = subprocess.run(["bash", "-c", "APT_WATCH=; DEVICE_REBOOT=no\n" + script], capture_output=True, text=True,
                               env=dict(os.environ, **env), timeout=10)
            self.assertEqual(r.stdout.strip(), want, env)


class RootAction(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        (Path(d.name) / "data").mkdir()
        p = mock.patch.dict(os.environ, {"DATA_DIR": str(Path(d.name) / "data")})
        p.start()
        self.addCleanup(p.stop)
        self.ra = load("ra_os_update_test", "device/root_actions.py")
        self.d = Path(d.name)

    def run_it(self, sim_out, fail=None):
        calls, out = [], []

        def fake(cmd, **kw):
            calls.append(cmd)
            rc = 1 if fail and fail in cmd else 0
            return mock.Mock(returncode=rc, stdout=sim_out if "-s" in cmd else "", stderr="E: no network")
        with mock.patch.object(self.ra.subprocess, "run", fake), mock.patch.object(self.ra, "reboot_needed", return_value=False):
            self.ra.do_os_update(lambda *x: out.append(x), {})
        return calls, json.loads(out[-1][2])

    def test_updates_then_upgrades(self):
        calls, r = self.run_it("Inst libc6 [2.36]\nInst raspi-firmware [1]\nConf libc6\n")
        self.assertEqual(r, {"upgraded": 2, "restart": False})
        self.assertEqual(calls[0][-1], "update")
        self.assertEqual(calls[-1][-1], "full-upgrade")
        self.assertIn("--force-confold", " ".join(calls[-1]))

    def test_nothing_to_do_runs_no_upgrade(self):
        calls, r = self.run_it("")
        self.assertEqual(r["upgraded"], 0)
        self.assertFalse([c for c in calls if c[-1] == "full-upgrade" and "-s" not in c])   # no upgrade: the lists, the dry run,
        self.assertIn(["dpkg", "--configure", "-a", "--force-confdef", "--force-confold"], calls)   # dpkg's repair

    def test_a_half_set_up_package_is_finished_and_the_upgrade_tried_again(self):
        """21.12.2026: "dpkg returned an error code (1)" after a power cut: dpkg --configure -a, then one more try."""
        calls, n = [], [0]

        def fake(cmd, **kw):
            calls.append(cmd)
            if cmd[-1] == "full-upgrade" and "-s" not in cmd:
                n[0] += 1
                return mock.Mock(returncode=1 if n[0] == 1 else 0, stdout="", stderr="E: Sub-process /usr/bin/dpkg returned an error code (1)")
            return mock.Mock(returncode=0, stdout="Inst libc6 [2.36]\n" if "-s" in cmd else "", stderr="")
        out = []
        with mock.patch.object(self.ra.subprocess, "run", fake), mock.patch.object(self.ra, "reboot_needed", return_value=False):
            self.ra.do_os_update(lambda *x: out.append(x), {})
        self.assertEqual(n[0], 2)
        self.assertEqual(json.loads(out[-1][2])["upgraded"], 1)

    def test_no_network_fails(self):
        with self.assertRaises(RuntimeError):
            self.run_it("", fail="update")
        self.assertIn("os-update", self.ra.ACTIONS)

    def test_a_new_kernel_asks_to_restart(self):
        mods = self.d / "modules"
        (mods / "6.18.50+rpt-rpi-v8").mkdir(parents=True)
        since = time.time() + 5
        self.assertFalse(self.ra.reboot_needed(since, str(mods), str(self.d / "none")))
        self.assertTrue(self.ra.reboot_needed(since - 60, str(mods), str(self.d / "none")))
        (self.d / "marker").write_text("")
        self.assertTrue(self.ra.reboot_needed(since, str(mods), str(self.d / "marker")))


try:
    from test_device_ui import load_screen, make_app, pygame
except Exception:
    pygame = None


@unittest.skipIf(pygame is None, "no pygame")
class Card(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_screen()

    def test_one_update_card_asks_for_linux_with_no_new_version(self):
        app = make_app(self.mod, lang="he")
        app.online = lambda: True
        titles = [c[0] for c in app.settings_cells()["sys"]]
        self.assertEqual(titles.count(app.tr("c.update")), 1)
        # 19.12.2026: Linux has its own card again (asked on 17.12 and chosen again); the update card still offers it
        self.assertEqual(titles.count(app.tr("c.osUpd")), 1)
        import diag
        asked = []
        app.ask = lambda text, yes, no=None: asked.append((text, yes))
        app.toast = lambda *a, **k: None
        with mock.patch.object(diag, "update_available", return_value=None), \
                mock.patch.object(threading, "Thread", lambda target, daemon: mock.Mock(start=target)):
            app.settings_cells()["sys"][1][3]()
        self.assertEqual([a[0] for a in asked], [app.tr("osupd.qNoNew")])
        self.assertEqual(asked[0][1], app.os_update)

    def test_back_from_the_sub_pages_lands_on_their_cards(self):
        app = make_app(self.mod, lang="en")
        app.online = lambda: True
        cells = app.settings_cells()["sys"]
        from ui.views_settings import SUB_PAGES
        hidden = 0 if app.rec_card_on() else 1                     # the recording's card is hidden until it is opened
        self.assertEqual(cells[SUB_PAGES["test"][1]][0], app.tr("c.devtest"))
        for page, key in (("guide", "g.guide"), ("reset", "g.reset")):
            self.assertEqual(cells[SUB_PAGES[page][1] - hidden][0], app.tr(key), page)


if __name__ == "__main__":
    unittest.main()
