#!/usr/bin/env python3
"""linux/appimage/layer_watch.py without a game or a build: the guards (available memory, the folder's quota, the 1 GiB the disk keeps) hold before the starter list is extracted as
well as before a build, also when the layer folder already holds files; a starter list that waited for memory is written once there is enough; the folder is counted as
shader_layer.py counts it, so both agree on the quota."""
import contextlib
import io
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / 'linux/appimage'), str(REPO / 'dm/gfx/tools'), str(REPO / 'dm/games')]
GAME, CHAIN, MIB, GIB = '0400C3F00006E000', '0123456789ab', 1 << 20, 1 << 30
if sys.platform != 'linux': raise unittest.SkipTest('a Linux tool')   # (fcntl, /proc)
import layer_watch as W   # noqa: E402


class LayerWatch(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        self.src, self.root, self.log = Path(t.name) / 'src', Path(t.name) / 'layer', Path(t.name) / 'log'
        first = self.src / 'dm/games' / GAME / 'shader_first.tsv'; first.parent.mkdir(parents=True); first.write_text('0' * 16 + '\tvertex\n')
        self.root.mkdir(); self.ran = []; self.mem = [4000]; self.free = 10 * GIB; self.ticks = 3
        self.enterContext(patch.object(W, 'mem_available_mib', lambda: self.mem.pop(0) if len(self.mem) > 1 else self.mem[0]))
        self.enterContext(patch.object(W.shutil, 'disk_usage', lambda p: types.SimpleNamespace(free=self.free)))
        self.enterContext(patch.object(W.time, 'sleep', lambda s: None))
        self.enterContext(patch.object(W, 'alive', self.alive))
        self.enterContext(patch.dict(os.environ))
        for k in ('NX_LAYER_MIN_MB', 'NX_LAYER_STOP_MB', 'NX_LAYER_MAX_MB'): os.environ.pop(k, None)

    def alive(self, pid): self.ticks -= 1; return self.ticks >= 0

    def fill(self, rel, size):
        p = self.root / rel; p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, 'wb') as f: f.truncate(size)

    def tool(self, watch, args):
        """stands in for Watch.run: the starter list leaves one request, a build settles every request"""
        check = args[0] == 'shader_layer.py' and '--build' not in args
        self.ran.append('check' if check else args[0]); watch.last_out = ''
        if check:   # (shader_layer.py recover_payloads: what a stopped build left behind goes before its quota check)
            for f in (self.root / f'lib/v-{CHAIN}').glob('dmsh_vk.lib.blob-*'): f.unlink()
            return 3 if W.folder_bytes(str(self.root), CHAIN) > int(args[args.index('--max-bytes') + 1]) else 0
        if args[0] == 'shader_seed.py': self.fill('req/' + '0' * 16 + '.ctl', 216); watch.last_out = 'seeded 1 requests\n'
        else:
            self.cap = int(args[args.index('--max-bytes') + 1])
            self.fill(f'lib/v-{CHAIN}/dmsh_vk.lib', 100)
            (self.root / f'lib/v-{CHAIN}/built.tsv').write_text(''.join(f'{f.stem}\tok\n' for f in (self.root / 'req').glob('*.ctl')))
        return 0

    def watch(self, prepare=True, seed=True):
        argv = ['layer_watch.py', '--game', GAME, '--root', str(self.root), '--src', str(self.src), '--env', str(self.src), '--log', str(self.log), '--chain', CHAIN]
        argv += (['--prepare'] if prepare else ['--host-pid', '1']) + (['--seed-romfs', 'x.nup'] if seed else [])
        def run(watch, args, label): return self.tool(watch, args)
        with patch.object(sys, 'argv', argv), patch.object(W.Watch, 'run', run), patch.object(W.signal, 'signal'):
            self.assertEqual(W.main(), 0)
        log = self.log.read_text(); self.assertNotIn('stopped by an error', log)
        return log

    def both(self):
        """Prepare, then the same beside a game"""
        for prepare in (True, False):
            with self.subTest(prepare=prepare): self.ran.clear(); self.ticks = 3; yield prepare

    def test_the_list_then_a_build(self):
        self.watch()
        self.assertEqual(self.ran, ['shader_seed.py', 'shader_layer.py'])
        self.assertTrue((self.root / f'.seeded-{CHAIN}').exists())

    def test_low_memory_starts_no_extraction(self):
        self.mem = [499]
        for prepare in self.both():
            log = self.watch(prepare)
            self.assertEqual(self.ran, []); self.assertIn(('is left for the first start' if prepare else 'waits') + ': 499 MiB available', log)
        self.mem = [500]; self.ticks = 3; self.watch(); self.assertEqual(self.ran, ['shader_seed.py', 'shader_layer.py'])

    def test_the_list_is_written_once_memory_is_back(self):
        self.mem = [400, 400, 4000]; self.watch(prepare=False)
        self.assertEqual(self.ran, ['shader_seed.py', 'shader_layer.py'])

    def test_quota_zero_starts_no_extraction(self):
        os.environ['NX_LAYER_MAX_MB'] = '0'
        for prepare in self.both(): self.assertIn('NX_LAYER_MAX_MB is 0', self.watch(prepare)); self.assertEqual(self.ran, [])

    def test_a_full_folder_starts_no_extraction(self):
        os.environ['NX_LAYER_MAX_MB'] = '1'; self.fill(f'lib/v-{CHAIN}/dmsh_vk.lib', MIB)
        for prepare in self.both(): self.assertIn('the shader folder is full', self.watch(prepare)); self.assertEqual(self.ran, ['check'])

    def test_a_folder_full_of_leftovers_is_cleared(self):
        os.environ['NX_LAYER_MAX_MB'] = '1'; self.fill(f'lib/v-{CHAIN}/dmsh_vk.lib.blob-' + '0' * 16, 3 * MIB)
        self.watch(); self.assertEqual(self.ran, ['check', 'shader_seed.py', 'shader_layer.py'])

    def test_the_disk_keeps_1_gib_with_a_nonempty_folder(self):
        self.fill(f'lib/v-{CHAIN}/dmsh_vk.lib', 300 * MIB); self.fill('req/' + '1' * 16 + '.ctl', 216)   # (a request waits, so only the guard stops the build)
        for self.free in (GIB, GIB - 1, 900 * MIB):
            for prepare in self.both():
                for seed in (True, False): self.assertIn('the disk keeps 1 GiB free', self.watch(prepare, seed)); self.assertEqual(self.ran, [])
        self.free = GIB + MIB; self.watch(seed=False)
        self.assertEqual(self.ran, ['shader_layer.py']); self.assertEqual(self.cap, 301 * MIB + 216)

    def test_the_folder_is_counted_as_shader_layer_counts_it(self):
        os.environ.setdefault('DM_GAME', GAME)   # (shader_split.py reads a profile when imported)
        import shader_layer as L
        self.fill('req/' + '1' * 16 + '.code', 1000); self.fill('lib/notes.txt', 7); self.fill('own', 11)
        self.fill(f'lib/v-{CHAIN}/results/a', 5000); self.fill('lib/v-ffffffffffff/dmsh_vk.lib', 70000); self.fill(f'lib/v-{CHAIN}/v-x/b', 13)
        self.assertEqual(W.folder_bytes(str(self.root), CHAIN), 6031)
        self.assertEqual(W.folder_bytes(str(self.root), CHAIN), L.layer_bytes(self.root, CHAIN))
        # at the quota shader_layer.py still builds, a byte past it it does not: the other version's folder is no reason for either to stop
        with patch.object(L, 'chain_version', lambda: CHAIN), patch.object(L, 'recover_payloads', lambda d: None), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(L.main(['--game', GAME, '--root', str(self.root), '--max-bytes', '6030']), 3)
            self.assertEqual(L.main(['--game', GAME, '--root', str(self.root), '--max-bytes', '6031']), 0)
        self.assertIn('past its quota', out.getvalue())


if __name__ == '__main__': unittest.main()
