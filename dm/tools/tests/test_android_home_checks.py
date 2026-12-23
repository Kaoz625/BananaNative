"""Home's checks of its games after an app update: a kept verdict stands while the rewriter and the game's profile are the same (RewriteKey.judge), the checks run on a few
threads with the selected game first (CheckLine), and Home says that they run. The JVM part is HomeChecksJvmTest; skipped without a JDK."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
SRC = REPO / 'android/app/src/main/java/dev/nxnative/android'
TEST = REPO / 'android/app/src/jvmtest/java/dev/nxnative/android/HomeChecksJvmTest.java'


class HomeChecks(unittest.TestCase):
    @unittest.skipUnless(shutil.which('javac') and shutil.which('java'), 'no JDK')
    def test_judge_and_line(self):
        with tempfile.TemporaryDirectory(prefix='homechecks_') as td:
            subprocess.run(['javac', '-Xlint:all', '-Werror', '-d', td, str(SRC / 'RewriteKey.java'), str(SRC / 'CheckLine.java'), str(TEST)], check=True)
            r = subprocess.run(['java', '-cp', td, 'dev.nxnative.android.HomeChecksJvmTest'], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(r.stdout.startswith('ok '), r.stdout)

    def test_verdict_is_not_tied_to_the_install_time(self):
        code = (SRC / 'PackCheck.java').read_text(encoding='utf-8')
        self.assertIn('Verdict.stamp(id.toString(), judge)', code)
        self.assertNotIn('Verdict.stamp(id.toString(), apk)', code)

    def test_home_has_no_thread_per_card(self):
        main = (SRC / 'MainActivity.java').read_text(encoding='utf-8')
        body = re.search(r'private void check\(Game card.*?\n    \}\n', main, re.S).group(0)
        self.assertNotIn('nx-pack-check', body)   # (the thread each card had)
        self.assertIn('Background.STATE.add(ti', body)
        self.assertIn('Background.CODE.add(ti', body)


if __name__ == '__main__':
    unittest.main()
