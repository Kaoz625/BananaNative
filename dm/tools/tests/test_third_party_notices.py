"""Check the Android notice against tracked dependency directories."""
from pathlib import Path
import re
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[3]
VERIFY_ONLY = {'flip'}  # Image comparisons in dm/verify/gfxq.


def unlisted(names, links):
    return names - VERIFY_ONLY - {link.split('/')[0] for link in links}


class Notices(unittest.TestCase):
    def test_dependency_links(self):
        files = subprocess.check_output(
            ['git', 'ls-files', '-z', '--', 'dm/third_party'], cwd=ROOT, text=True)
        names = {path.split('/')[2] for path in files.split('\0') if path.count('/') >= 3}
        notice = (ROOT / 'android/NOTICE.md').read_text(encoding='utf-8')
        links = re.findall(r'\]\(\.\./dm/third_party/([^)#]+)', notice)
        self.assertTrue(VERIFY_ONLY <= names)
        self.assertEqual(set(), unlisted(names, links))
        for link in links:
            self.assertTrue((ROOT / 'dm/third_party' / link).is_file(), link)

    def test_new_dependency_requires_credit(self):
        self.assertEqual({'newlib'}, unlisted({'newlib', 'flip'}, ['newlib2/LICENSE']))
