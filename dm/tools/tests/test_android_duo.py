"""Companion trust, archive and module gates. No game files or downloaded code required."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
APP = ROOT / 'android/app/src'


class Companions(unittest.TestCase):
    @unittest.skipUnless(shutil.which('javac') and shutil.which('java'), 'JDK required')
    def test_package(self):
        with tempfile.TemporaryDirectory() as work:
            subprocess.run(['javac', '-Xlint:all', '-Werror', '-d', work,
                            APP / 'main/java/dev/nxnative/android/DuoPackage.java',
                            APP / 'jvmtest/java/dev/nxnative/android/DuoPackageJvmTest.java'], check=True)
            subprocess.run(['java', '-ea', '-cp', work, 'dev.nxnative.android.DuoPackageJvmTest', work], check=True)

    @unittest.skipUnless(shutil.which('cc'), 'C compiler required')
    def test_abi(self):
        with tempfile.TemporaryDirectory() as work:
            exe = Path(work) / 'abi'
            subprocess.run(['cc', '-std=c11', '-Wall', '-Werror', ROOT / 'dm/host/tests/t_duo_abi.c', '-o', exe], check=True)
            subprocess.run([exe], check=True)

    def test_profiles(self):
        pins = list((ROOT / 'dm/games').glob('*/companion.tsv'))
        self.assertTrue(pins)
        for pin in pins:
            title, version, digest, builds = pin.read_text().strip().split('\t')
            self.assertEqual(title, pin.parent.name)
            self.assertRegex(version, r'^\d+\.\d+\.\d+$')
            self.assertRegex(digest, r'^[0-9a-f]{64}$')
            profile = pin.with_name('game.tsv').read_text().lower()
            for build in builds.split(','):
                self.assertRegex(build, r'^[0-9A-F]{32}$')
                self.assertIn('main=' + build.lower(), profile)


if __name__ == '__main__':
    unittest.main()
