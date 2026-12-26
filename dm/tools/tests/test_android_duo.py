"""Companion metadata, archive and module gates. No game files or downloaded code required."""
from pathlib import Path
import json
import runpy
import zipfile
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
APP = ROOT / 'android/app/src'
PANEL = runpy.run_path(str(ROOT / 'scripts/make_companion.py'))


class Companions(unittest.TestCase):
    @unittest.skipUnless(shutil.which('javac') and shutil.which('java'), 'JDK required')
    def test_package(self):
        with tempfile.TemporaryDirectory() as work:
            subprocess.run(['javac', '-Xlint:all', '-Werror', '-d', work,
                            APP / 'main/java/dev/nxnative/android/Json.java',
                            APP / 'main/java/dev/nxnative/android/DuoButtons.java',
                            APP / 'main/java/dev/nxnative/android/DuoPackage.java',
                            APP / 'jvmtest/java/dev/nxnative/android/DuoPackageJvmTest.java'], check=True)
            subprocess.run(['java', '-ea', '-cp', work, 'dev.nxnative.android.DuoPackageJvmTest', work], check=True)

    def test_panels(self):
        profiles = list((ROOT / "dm/games").glob("*/panel.json"))
        self.assertTrue(profiles)
        with tempfile.TemporaryDirectory() as work:
            for profile in profiles:
                title = profile.parent.name
                path = Path(work) / (title + ".dsmod.zip")
                PANEL["build"](title, path)
                with zipfile.ZipFile(path) as z:
                    self.assertEqual(set(z.namelist()), {"package.json", "dualscreen/manifest.json"})
                    manifest = json.loads(z.read("dualscreen/manifest.json"))
                self.assertEqual(manifest["title_id"], title)
                actions = manifest["actions"]
                pages = {p["id"] for p in manifest["pages"]}
                for action in actions.values():
                    self.assertIn(action["kind"], ("button", "page"))
                    for key in ("show_page", "page"):
                        if key in action:
                            self.assertIn(action[key], pages)
                for page in manifest["pages"]:
                    for widget in page["widgets"]:
                        for key in ("on_press", "on_tap"):
                            if key in widget:
                                self.assertIn(widget[key], actions)
                        if widget["type"] == "game_view":
                            x, y, right, bottom = widget["src_rect"]
                            self.assertTrue(0 <= x < right <= 1 and 0 <= y < bottom <= 1)

    @unittest.skipUnless(shutil.which('cc'), 'C compiler required')
    def test_native_panels(self):
        for profile in (ROOT / 'dm/games').glob('*/companion.py'):
            plan = runpy.run_path(str(profile))
            self.assertIn(plan['BUILD'].lower(), (profile.parent / 'game.tsv').read_text())
            layout = plan['panel']()
            self.assertEqual({a['kind'] for a in layout['actions'].values()}, {'page'})
            for page in layout['pages']:
                for widget in page['widgets']:
                    self.assertNotEqual(widget['type'], 'game_view')
                    if 'on_tap' in widget:
                        self.assertIn(widget['on_tap'], layout['actions'])
            with tempfile.TemporaryDirectory() as work:
                exe = Path(work) / 'reader'
                subprocess.run(['cc', '-std=gnu11', '-Wall', '-Werror', '-I', ROOT / 'dm/host/android',
                                profile.parent / ('test_' + plan['SOURCE']), '-lm', '-o', exe], check=True)
                subprocess.run([exe], check=True)

    def test_source(self):
        with tempfile.TemporaryDirectory() as work:
            src = Path(work) / "source.zip"
            with zipfile.ZipFile(src, "w") as z:
                z.writestr("package.json", json.dumps({"title_id": "original"}))
                z.writestr("dualscreen/manifest.json", json.dumps({
                    "title_id": "original", "module": {"abi": 1},
                    "actions": {"tap": {"kind": "button", "button": "L", "frames": 8, "unused": "ignored"},
                                "bound": {"kind": "button", "button": "R", "enabled_bind": "scene"},
                                "call": {"kind": "module", "action": "change"}},
                    "pages": [{"id": "hud", "widgets": [
                        {"type": "value", "bind": "b", "rect": [0, 0, 10, 10]},
                        {"type": "label", "bind_text": "a", "rect": [15, 0, 10, 10]}]}]}))
                z.writestr("dualscreen/modules/example.so", b"never imported")
            with self.assertRaises(ValueError):
                PANEL["read_source"](src, "other")
            source = PANEL["read_source"](src, "original")
            self.assertEqual(PANEL["portable_buttons"](source), {"tap": {"kind": "button", "button": "L", "frames": 8}})
            spec = dict(page="hud", detail="View", focus=[0, 0, 100, 100],
                        fields={"a": ["A", [0, 0, 5, 5]], "b": ["B", [10, 0, 5, 5]]})
            view = PANEL["instruments"](spec, source)
            self.assertEqual([t[0] for t in view["tiles"]], ["B", "A", "View"])
            spec["fields"]["missing"] = ["C", [20, 0, 5, 5]]
            with self.assertRaises(ValueError):
                PANEL["instruments"](spec, source)

    @unittest.skipUnless(shutil.which('cc'), 'C compiler required')
    def test_abi(self):
        with tempfile.TemporaryDirectory() as work:
            exe = Path(work) / 'abi'
            subprocess.run(['cc', '-std=c11', '-Wall', '-Werror', ROOT / 'dm/host/tests/t_duo_abi.c', '-o', exe], check=True)
            subprocess.run([exe], check=True)


if __name__ == '__main__':
    unittest.main()
