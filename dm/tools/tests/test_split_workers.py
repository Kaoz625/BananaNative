"""shader_split's worker interpreters (Interpreters: the phone's split on several cores) give the in-process scan's results, in its order, whatever a worker cannot do."""
import contextlib
import io
import os
import re
import socket
import struct
import tempfile
import threading
import time
import unittest
import zlib
from pathlib import Path
from unittest import mock

from dm.tools.tests.test_split_gzip import fz, ss

try: from concurrent import interpreters   # Python 3.14
except ImportError: interpreters = None


def lz4_frame(raw):   # HAL's .cmp: u32 size, then an LZ4 frame of one block
    import lz4.block
    block = lz4.block.compress(raw, store_size=False)
    return struct.pack('<I', len(raw)) + b'\x04\x22\x4d\x18' + b'\x60\x70\x73' + struct.pack('<I', len(block)) + block + bytes(4)


@unittest.skipIf(interpreters is None, 'no concurrent.interpreters (Python 3.14)')
class Workers(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(lambda: __import__('shutil').rmtree(self.tmp))
        self.enterContext(mock.patch.dict(os.environ, DM_GAME=ss.GAME.id, DM_SPLIT_INTERP='1'))
        shader = fz.glslc([fz.VS, fz.PS])
        kinds = [('a.glslc', shader), ('b.bin', b'no shaders'), ('c.bnsh', fz.bnsh()), ('d.arc', fz.sarc([(b'x.bnsh', fz.bnsh())])), ('e.bin', fz.mshd())]
        try: kinds.append(('f.cmp', lz4_frame(fz.bnsh() + bytes(4096))))
        except ImportError: pass
        self.jobs = []
        for i in range(60):
            name, data = kinds[i % len(kinds)]; p = self.tmp / f'{i}{name}'; p.write_bytes(data); self.jobs.append((str(p), p.name))
        gone = self.tmp / 'gone.bin'; self.jobs.insert(20, (str(gone), gone.name))   # a file no interpreter can read

    def run_pool(self, ex, chunk=4):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), ex: got = ss.pooled(ex, self.jobs, len(self.jobs), chunk=chunk)
        return got, out.getvalue()

    def compare(self, got):
        want, _ = self.run_pool(ss.InProcess(ss._pool_init, (None, {}, {})))
        self.assertEqual([r[0] for r in got], [j[1] for j in self.jobs])
        self.assertEqual(got, want)
        self.assertGreater(sum(len(r[1]) for r in got), 60)

    def test_as_in_process(self):
        with mock.patch.object(ss, 'split_workers', lambda J: J): ex = ss.pool(3, None, {}, {})
        self.assertIsInstance(ex, ss.Interpreters)
        with mock.patch.object(ss, 'scan_file', wraps=ss.scan_file) as here: got, out = self.run_pool(ex)
        self.assertEqual([c.args[0][1] for c in here.call_args_list], ['gone.bin'])   # the workers read everything else, the LZ4 files too
        self.compare(got)
        self.assertEqual(out.count('[RED]'), 1, out)   # said once, by the parent, though a worker met it first
        self.assertIn('gone.bin', out)
        self.assertIn(f'progress: {len(self.jobs)}/{len(self.jobs)}', out)
        self.assertEqual(len(interpreters.list_all()), 1)

    def test_workers_that_cannot_start_leave_the_scan_to_this_interpreter(self):
        with mock.patch.object(ss, 'WORKER', 'raise RuntimeError("no workers here")'): got, out = self.run_pool(ss.Interpreters(2, None, {}, {}))
        self.compare(got); self.assertIn('did not start', out)

    def test_workers_that_end_leave_the_scan_to_this_interpreter(self):
        with mock.patch.object(ss, 'WORKER', ss.WORKER + '    sys.modules["shader_split"] = None\n'): got, out = self.run_pool(ss.Interpreters(2, None, {}, {}))
        self.compare(got); self.assertEqual(out.count('a split worker ended'), 2, out)

    def test_a_batch_a_worker_fails_on_is_scanned_here(self):
        os.environ['TMPDIR'] = str(self.tmp / 'missing')   # a spilled result has no folder to go to
        with mock.patch.dict(os.environ, DM_SPLIT_SPILL='1'): got, _ = self.run_pool(ss.Interpreters(2, None, {}, {}))
        self.compare(got)

    def test_a_stop_ends_the_workers(self):
        ex = ss.Interpreters(2, None, {}, {}); t = time.monotonic()
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(KeyboardInterrupt), ex:
            for i, _ in enumerate(ss.pooled_results(ex, self.jobs, len(self.jobs), chunk=1, workers=2)):
                if i == 5: raise KeyboardInterrupt
        self.assertLess(time.monotonic() - t, 30)
        self.assertEqual((len(interpreters.list_all()), ex.threads), (1, []))

    def test_one_decoder_stream_serves_every_worker(self):
        """The app gives the split one socket to the game's decoder (DM_OODLE_ANDROID_FD): the workers and this interpreter take turns on it, a whole request and its answer each"""
        kept = ss._OODLE; self.addCleanup(lambda: setattr(ss, '_OODLE', kept)); ss._OODLE = None
        ours, theirs = socket.socketpair(); self.addCleanup(ours.close); served = []
        def decoder():   # zlib in the decoder's place, one request at a time as dm_oodle_serve_maybe reads them
            with theirs, theirs.makefile('rwb') as f:
                while len(h := f.read(16)) == 16:
                    n, raw = struct.unpack('<QQ', h)
                    try: d = zlib.decompress(f.read(n)) if n < 1 << 24 else b''
                    except zlib.error: d = b''
                    served.append(len(d) == raw)
                    if len(d) != raw: return   # two requests were mixed: the stream is lost
                    f.write(struct.pack('<Q', raw) + d); f.flush()
        t = threading.Thread(target=decoder); t.start()
        self.jobs = []
        for i in range(40):
            entries = [zlib.compress(d) for d in (fz.bnsh() + os.urandom(3000 + 997 * i), os.urandom(200_000), fz.bnsh() + bytes(i))]
            sizes = [len(zlib.decompress(e)) for e in entries]
            off = 0x40 + 0x18 * len(entries); d = b'GFLXPACK' + b'\0\x10\0\0' + bytes(4) + struct.pack('<IIQ', len(entries), 0, 0x40); d += bytes(0x40 - len(d))
            for e, n in zip(entries, sizes): d += struct.pack('<HHIIIQ', 0, 3, n, len(e), 0, off); off += len(e)
            p = self.tmp / f'{i}.gfpak'; p.write_bytes(d + b''.join(entries)); self.jobs.append((str(p), p.name))
        with mock.patch.dict(os.environ, DM_OODLE_ANDROID_FD=str(ours.fileno()), DM_OODLE_ANDROID_LOG='none'):
            with mock.patch.object(ss, 'scan_file', wraps=ss.scan_file) as here: got, out = self.run_pool(ss.Interpreters(4, None, {}, {}), chunk=1)
            self.assertEqual((here.call_count, out.count('[RED]')), (0, 0), out[-600:])   # the workers decoded everything
            self.assertEqual(served, [True] * 120)
            self.assertIsNone(ss._OODLE_TURN)
            self.compare(got)
        ours.shutdown(socket.SHUT_RDWR); t.join(10)

    def test_memory_sets_the_number(self):
        for free_mb, want in ((900, 1), (2100, 2), (3100, 4), (8000, 4)):
            with mock.patch.object(ss, 'open', lambda *a: io.StringIO(f'MemTotal: 1 kB\nMemAvailable:  {free_mb << 10} kB\n')): self.assertEqual(ss.split_workers(4), want)


class Lz4(unittest.TestCase):
    def test_the_workers_decoder_is_python_lz4s(self):
        try: import lz4.block as real
        except ImportError: self.skipTest('no lz4')
        saved = {k: v for k, v in __import__('sys').modules.items() if k.split('.')[0] == 'lz4'}
        def restore(): __import__('sys').modules.update(saved)
        self.addCleanup(restore)
        ss.worker_lz4()
        import lz4.block as ours
        self.assertIsNot(ours, real)
        raw = bytes(range(256)) * 40 + os.urandom(300); c = real.compress(raw, store_size=False); window = raw[:4000]
        linked = real.compress(raw, store_size=False, dict=window)
        for size in (len(raw), len(raw) + 1, len(raw) + 5000):
            self.assertEqual(ours.decompress(memoryview(c), uncompressed_size=size), real.decompress(c, uncompressed_size=size))
            self.assertEqual(ours.decompress(linked, uncompressed_size=size, dict=window), raw)
        for bad, size in ((c, len(raw) - 1), (c[:-5], len(raw)), (b'\xff' * 30, 100), (b'', 5)):
            with self.assertRaises(real.LZ4BlockError) as want: real.decompress(bad, uncompressed_size=size)
            with self.assertRaises(ours.LZ4BlockError) as got: ours.decompress(bad, uncompressed_size=size)
            self.assertEqual(str(got.exception), str(want.exception))
        self.assertEqual(ours.decompress(b'\0', uncompressed_size=0), real.decompress(b'\0', uncompressed_size=0))


if __name__ == '__main__': unittest.main()
