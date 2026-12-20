"""shader_split: Visual Concepts 2K's archives (vc2k, NBA 2K26): the 0A index names the archives and the entries over them; a full run scans each ZIP entry's
.shader members, each update uses its own offsets, and the archives 0A names go to no other reader. A synthetic 0A and 0C, no game files."""
import io
import os
import struct
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / 'dm/gfx/tools'))
_had = os.environ.get('DM_GAME'); os.environ['DM_GAME'] = '010029B0118E8000'   # shader_split loads a profile at import; other tests expect no default game
import shader_split as ss
import vc2k
if _had is None: del os.environ['DM_GAME']
else: os.environ['DM_GAME'] = _had


def shader(stage_bits=1, code_size=0x100, ctl_size=0x880):
    code = bytearray(code_size); code[:4] = ss.GFX_MAGIC; struct.pack_into('<I', code, 0x30, stage_bits << 10)
    ctl = bytearray(ctl_size); ctl[:4] = ss.CTL_MAGIC; struct.pack_into('<I', ctl, 0x20, ctl_size); struct.pack_into('<I', ctl, 0x704, code_size)
    return bytes(ctl), bytes(code)


def record(ctl, code): return struct.pack('<IIII', vc2k.SH_MAGIC, 0, len(ctl), len(code)) + bytes(8) + ctl + code


def stored_zip(members):
    b = io.BytesIO()
    with zipfile.ZipFile(b, 'w', zipfile.ZIP_STORED) as z:
        for name, data in members: z.writestr(name, data)
    d = b.getvalue()
    return d + bytes(-len(d) % 4)


def index(archives, entries):
    """0A: header (magic, version 4, archive count, -, entry count, -), 48-byte archive rows (size / 4, -, name), 16-byte entries (hash, offset / 4 << 29 | size)"""
    n_size = 0x30 + 48 * len(archives) + 16 * len(entries)
    rows = b''.join(struct.pack('<QQ32s', (n_size if nm == '0A' else size) // 4, 0, nm.encode()) for nm, size in archives)
    ents = b''.join(struct.pack('<QQ', i, (voff // 4) << 29 | sz) for i, (voff, sz) in enumerate(entries))
    hdr = vc2k.IDX_MAGIC + struct.pack('<5Q', 4, len(archives), 0, len(entries), 0)
    return hdr + rows + ents


class Vc2kArchives(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(); d = Path(self.dir.name)
        self.ctl, self.code = shader()
        z = stored_zip([('ui/readme.txt', b'not a shader'), ('ui/blit.shader', record(self.ctl, self.code))])
        a_size = 0x30 + 48 * 2 + 16
        (d / '0A').write_bytes(index([('0A', 0), ('0C', len(z))], [(a_size, len(z))]))
        (d / '0C').write_bytes(z)
        self.files = [(str(d / '0A'), '0A'), (str(d / '0C'), '0C')]
        self.zip_len = len(z)

    def tearDown(self): self.dir.cleanup()

    def test_jobs_claim_the_archives(self):
        jobs, taken = vc2k.jobs(ss, self.files)
        self.assertEqual(taken, {p for p, _ in self.files}, '0A and every archive it names')
        self.assertEqual(jobs, [(self.files[1][0], '0C', ('VC2K', ((0, self.zip_len),)))])
        big, rest = ss.scan_jobs(self.files)
        self.assertIn(jobs[0], big)
        self.assertEqual(rest, [], 'no file 0A names is left to the other readers')

    def test_main_and_archive(self):
        (job,) = vc2k.jobs(ss, self.files)[0]
        result = ss.scan_file_in(job)
        self.assertEqual(len(result[1]), 1)
        z = Path(job[0]).read_bytes()
        embedded = vc2k.scan_main(ss, b'prefix' + z, 'main')
        self.assertEqual(embedded[0][1:], ('vs', self.ctl, self.code))

    def test_truncated_index(self):
        p = Path(self.files[0][0])
        p.write_bytes(p.read_bytes()[:-1])
        with self.assertRaises(SystemExit): vc2k.jobs(ss, self.files)

    def test_declared_size(self):
        import zlib
        with self.assertRaises(SystemExit):
            vc2k.record(ss, zlib.compress(bytes(512))[2:-4], 8, 8, 'test', [])
