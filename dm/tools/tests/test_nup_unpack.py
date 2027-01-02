"""dm/tools/nup_unpack.py, Prepare's last step: the large zstd files of a .nup's RomFS and add-ons written out under their SHA-256, as the host keeps them
(dm/host/nup_image.h), against files written by dm/tools/nup_pack.py. No game files needed."""
import contextlib, hashlib, io, os, shutil, sys, tempfile, time, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent)); sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import nup, nup_unpack
import test_nup
from test_nup import dump as make_dump, have_zstd, write_nup

BIG = b'a line that repeats\n' * 20000


@unittest.skipUnless(have_zstd(), 'no zstd module')
class NupUnpack(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(); self.root = Path(self.td.name)
        dump = self.root / 'dump'; make_dump(dump)
        (dump / 'base/romfs/big.arc').write_bytes(BIG)
        addon = next(p for p in (dump / 'dlc').rglob('romfs') if p.is_dir())
        (addon / 'dlc.arc').write_bytes(BIG + b'dlc')
        self.dump, self.nup, self.out = dump, write_nup(dump, self.root / 'Game.nup'), self.root / 'out'
        self.want = {hashlib.sha256(b).hexdigest(): b for b in (BIG, BIG + b'dlc', test_nup.BIG)}   # (test_nup's own large file)
        env = mock.patch.dict(os.environ, {'DM_NUP_DISK_MB': '0.3', 'DM_NUP_KEEP': ''}); env.start(); self.addCleanup(env.stop)
        free = mock.patch.object(shutil, 'disk_usage', return_value=mock.Mock(free=1 << 50)); free.start(); self.addCleanup(free.stop)   # not this machine's: nup_unpack.py leaves 4 GiB free

    def tearDown(self): nup.forget(self.nup); self.td.cleanup()

    def run_tool(self, romfs=None, dump=None):
        o = io.StringIO()
        with contextlib.redirect_stdout(o): code = nup_unpack.main([romfs or f'{self.nup}:base/romfs', '--dump', str(dump or self.nup), '--out', str(self.out)])
        self.assertEqual(code, 0, o.getvalue()); return o.getvalue()

    def held(self):
        """The files; each has the record a start looks at (nup_image.h nup_keep_checked)"""
        got = {f.name: f.read_bytes() for f in self.out.iterdir()}; files = {k: v for k, v in got.items() if not k.endswith('.ok')}
        for k in files:
            st = (self.out / k).stat(); self.assertEqual(got.pop(k + '.ok', None), b'%d %d %09d\n' % (st.st_size, st.st_mtime_ns // 10 ** 9, st.st_mtime_ns % 10 ** 9), k)
        self.assertEqual(len(got), len(files)); return files

    def test_files_and_reuse(self):
        self.out.mkdir(); (self.out / '.part-1-ab').write_bytes(b'x')
        self.assertIn('progress ', self.run_tool())
        self.assertEqual(sorted(self.held()), sorted(self.want)); self.assertTrue(self.held() == self.want)   # the game's and the add-on's, nothing small, no part file
        cut = next(iter(self.want)); (self.out / cut).write_bytes(b'cut')
        self.assertIn('2 already unpacked', self.run_tool()); self.assertEqual(sorted(self.held()), sorted(self.want)); self.assertTrue(self.held() == self.want)
        with mock.patch.object(nup_unpack, 'write', side_effect=AssertionError): self.run_tool()

    def test_no_record_is_no_error(self):
        with mock.patch.object(Path, 'write_bytes', side_effect=OSError(28, 'No space left')): self.assertIn('no record', self.run_tool())
        self.assertEqual(sorted(f.name for f in self.out.iterdir()), sorted(self.want)); self.assertIn('3 already unpacked', self.run_tool()); self.assertTrue(self.held() == self.want)

    def test_damaged_file_of_the_same_size(self):   # its size alone was looked at: zeros were "already unpacked"
        self.run_tool()
        for restore in (False, True):   # with the time of its last check too: storage that failed, not a write
            f = self.out / next(iter(self.want)); st = f.stat(); f.write_bytes(bytes(st.st_size))
            if restore: os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns))
            o = self.run_tool(); self.assertIn('damaged: written again', o); self.assertEqual(o.count('written again'), 1); self.assertTrue(self.held() == self.want)
        self.assertNotIn('damaged', self.run_tool())

    def test_unused_files_go(self):   # Prepare wrote every file, so the host's own sweep never ran
        self.run_tool(); ago = time.time() - 40 * 86400
        def put(name, t=None, ok=None):
            (self.out / name).write_bytes(b'x')
            if t: os.utime(self.out / name, (t, t))
            if ok: (self.out / (name + '.ok')).write_bytes(b'r'); os.utime(self.out / (name + '.ok'), (ok, ok))
        put('a' * 64, ago); put('b' * 64, ago, ago); put('c' * 64, ago, time.time()); put('d' * 64); put('e' * 64 + '.ok'); put('other', ago)
        mine = sorted(self.want)[0]; os.utime(self.out / mine, (ago, ago)); os.utime(self.out / (mine + '.ok'), (ago, ago))   # this game's own: stays
        seen = []
        def free(_): seen.append((self.out / ('a' * 64)).exists()); return mock.Mock(free=1 << 50)
        (self.out / sorted(self.want)[1]).unlink()   # one to write: the sweep comes before the free space is looked at
        with mock.patch.object(shutil, 'disk_usage', free): self.assertNotIn('damaged', self.run_tool())
        self.assertEqual(seen, [False])
        for name in ('c' * 64, 'c' * 64 + '.ok', 'd' * 64, 'other'): (self.out / name).unlink()   # used lately, or not a name of this folder's
        self.assertTrue(self.held() == self.want)
        put('a' * 64, ago); self.run_tool(str(self.dump / 'base/romfs'), self.dump); self.assertFalse((self.out / ('a' * 64)).exists())   # a game with no large files now

    def test_what_is_left_to_the_start(self):
        with mock.patch.object(shutil, 'disk_usage', return_value=mock.Mock(free=nup_unpack.FREE)): self.assertIn('not unpacked', self.run_tool())
        self.assertEqual(self.held(), {})
        with mock.patch.object(os, 'fsync', side_effect=OSError(27, 'File too large')): self.assertIn('cannot be written', self.run_tool())
        self.assertEqual(self.held(), {})
        with mock.patch.dict(os.environ, {'DM_NUP_KEEP': '0'}): self.run_tool()
        self.assertEqual(self.held(), {})
        self.out = self.root / 'no card/out'; self.assertIn('cannot be made', self.run_tool()); self.assertFalse(self.out.parent.exists())

    def test_damaged_file_is_not_kept(self):
        bad = {'00' * 32: f for f in list(nup_unpack.large_files([f'{self.nup}:base/romfs'], 300000).values())[:1]}
        with mock.patch.object(nup_unpack, 'large_files', return_value=bad), contextlib.redirect_stdout(io.StringIO()) as o:
            self.assertEqual(nup_unpack.main([f'{self.nup}:base/romfs', '--dump', str(self.nup), '--out', str(self.out)]), 1)
        self.assertIn('[RED]', o.getvalue()); self.assertEqual(self.held(), {})

    def test_folder_dump_has_none(self):
        self.assertIn('no large compressed files', self.run_tool(str(self.dump / 'base/romfs'), self.dump)); self.assertFalse(self.out.exists())


if __name__ == '__main__': unittest.main()
