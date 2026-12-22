#!/usr/bin/env python3
"""linux/appimage/build-appimage.sh stops when the host build fails: it must not go on with a host an earlier run left in linux/build/catalog (other games, other source).
The real script runs in a stand-in tree whose linux/build.sh fails, with such a host already there."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
if sys.platform != 'linux': raise unittest.SkipTest('a Linux tool')
GAME = '0400C3F00006E000'


class FailedHostBuild(unittest.TestCase):
    def test_an_earlier_host_is_not_packed(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / 'linux/appimage').mkdir(parents=True); (root / 'linux/build/catalog').mkdir(parents=True)
            shutil.copy(REPO / 'linux/appimage/build-appimage.sh', root / 'linux/appimage/build-appimage.sh')
            (root / 'linux/build/catalog/nxhost').write_text('an earlier build\n')
            build = root / 'linux/build.sh'; build.write_text('#!/bin/sh\necho "the host build failed"\nexit 1\n'); build.chmod(0o755)
            r = subprocess.run(['sh', str(root / 'linux/appimage/build-appimage.sh'), GAME], capture_output=True, text=True, timeout=60)
            self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn('the host build failed', r.stdout)   # the build's own words reach the caller
            out = root / 'linux/build/appimage'
            self.assertFalse((out / 'AppDir/usr/bin/nxhost').exists())
            self.assertEqual(list(out.glob('*.AppImage')), [])


if __name__ == '__main__':
    unittest.main()
