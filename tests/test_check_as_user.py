"""armonico check from a terminal, as the person who installed it (pi), and with sudo.

The data folders belong to the services' user and the armonico group only reads them. The check asked os.access
for the user running it, so on every new install it said the backup and data folders were not writable. And a
first `sudo armonico check` made the reports folder as root, where the screen's Device test could not save.
"""
import os
import pwd
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "device"))
import fullcheck as F                                # noqa: E402


def fake_user(uid, gid):
    return pwd.struct_passwd(("armonico", "x", uid, gid, "", "/var/lib/armonico", "/usr/sbin/nologin"))


class ServiceCanWrite(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def _as(self, mode, uid=4242, gid=4242, owner=(4242, 4242), me=1000):
        d = self.tmp / f"d{mode:o}{owner}"
        d.mkdir()
        os.chmod(d, mode)
        st = os.stat(d)
        fake = os.stat_result((mode | 0o040000, st.st_ino, st.st_dev, st.st_nlink, owner[0], owner[1],
                               st.st_size, st.st_atime, st.st_mtime, st.st_ctime))
        with mock.patch.object(F.pwd, "getpwnam", lambda n: fake_user(uid, gid)), \
             mock.patch.object(F.os, "stat", lambda p: fake), \
             mock.patch.object(F.os, "geteuid", lambda: me), \
             mock.patch.object(F.grp, "getgrall", lambda: []):
            return F.service_can_write(d)

    def test_the_services_folder_seen_by_another_user(self):
        self.assertTrue(self._as(0o750))                       # armonico:armonico 750, read by pi

    def test_a_folder_the_service_cannot_write_still_fails(self):
        self.assertFalse(self._as(0o750, owner=(0, 0)))         # root:root, the service is not the owner
        self.assertFalse(self._as(0o550))                       # its own, without write

    def test_the_group_counts_when_the_group_may_write(self):
        self.assertTrue(self._as(0o770, owner=(0, 4242)))
        self.assertFalse(self._as(0o750, owner=(0, 4242)))


@unittest.skipUnless(os.geteuid() == 0, "needs root, like sudo armonico check")
class ReportsFolder(unittest.TestCase):
    def test_a_folder_made_by_sudo_goes_to_the_data_folders_owner(self):
        data = Path(tempfile.mkdtemp())
        (data / "device").mkdir()
        os.chown(data / "device", 4242, 4243)
        with mock.patch.object(F, "report_dir", lambda cfg=None: data / "device" / "checks"):
            path = Path(F.save_report("text", {}))
        st = os.stat(data / "device" / "checks")
        self.assertEqual((st.st_uid, st.st_gid), (4242, 4243))
        self.assertEqual(st.st_mode & 0o777, 0o750)
        self.assertEqual(os.stat(path).st_uid, 4242)


if __name__ == "__main__":
    unittest.main()
