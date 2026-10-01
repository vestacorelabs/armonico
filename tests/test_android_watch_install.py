"""The watch app inside the phone app: what the build, the manifest and both languages have to carry for the phone to
install it on the watch (WatchInstall.kt). The install itself needs Android."""
import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "android" / "app"
MAIN = APP / "src" / "main"
CODE = MAIN / "java" / "org" / "vestacorelabs" / "armonico"


def strings(folder):
    return {s.get("name"): "".join(s.itertext()) for s in ET.parse(MAIN / "res" / folder / "strings.xml").getroot().iter("string")}


class WatchInstall(unittest.TestCase):
    def test_the_build_puts_the_watch_app_where_the_code_opens_it(self):
        asset = re.search(r'ASSET = "([^"]+)"', (CODE / "WatchInstall.kt").read_text(encoding="utf-8")).group(1)
        folder, name = asset.split("/")
        gradle = (APP / "build.gradle.kts").read_text(encoding="utf-8")
        self.assertIn('dependsOn(":wear:assembleRelease")', gradle)
        self.assertIn(f'it.dir("{folder}")', gradle)
        self.assertIn(f'rename {{ "{name}" }}', gradle)
        self.assertIn("assets/" + asset, (ROOT / ".github" / "workflows" / "android.yml").read_text(encoding="utf-8"))

    def test_the_screen_is_in_the_manifest_and_closed_to_other_apps(self):
        a = "{http://schemas.android.com/apk/res/android}"
        found = [x for x in ET.parse(MAIN / "AndroidManifest.xml").getroot().iter("activity")
                 if x.get(a + "name") == ".WatchInstallActivity"]
        self.assertEqual([x.get(a + "exported") for x in found], ["false"])

    def test_every_text_is_in_both_languages_with_the_same_places(self):
        en, he = strings("values"), strings("values-iw")
        used = set()
        for f in ("WatchInstallActivity.kt", "MainActivity.kt"):
            used |= set(re.findall(r"R\.string\.(\w+)", (CODE / f).read_text(encoding="utf-8")))
        self.assertGreater(len([x for x in used if x.startswith("watch_")]), 25)
        for name in sorted(used):
            self.assertIn(name, en)
            self.assertIn(name, he)
            place = r"%\d\$[sd]"
            self.assertEqual(sorted(re.findall(place, en[name])), sorted(re.findall(place, he[name])), name)
        unused = {x for x in en if x.startswith("watch_")} - used
        self.assertFalse(unused)


if __name__ == "__main__":
    unittest.main()
