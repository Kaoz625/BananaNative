"""Offline prewarm profiles must work without any driver cache or run log."""
from pathlib import Path
import struct
import sys
from unittest.mock import patch
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'scripts'))
import pipeline_offline as offline
import game
import vk_passes
import vk_prewarm as vk


class Offline(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.out = root / 'out'
        folder = root / '0400000000000000'
        folder.mkdir()
        (folder / 'game.tsv').write_text('build\tv1\t1.0\tmain=' + 'a' * 32 + '\n')
        self.g = game.Game(folder)
        self.vs = '1' * 16
        self.fs = [str(n) * 16 for n in range(2, 7)]
        rows = [f'vs\t0\tvertex\t{self.vs}\tA#BNSH@0#var0']
        for i, key in enumerate(self.fs):
            archive = 'A' if i < 4 else 'B'
            rows.append(f'ps\t{i}\tpixel\t{key}\t{archive}#BNSH@0#var{i}')
        rows += ['cs\t0\tcompute\t7777777777777777\tC', 'cs\t1\tcompute\t8888888888888888\tC']
        self.g.table('shader_map.tsv').write_text('\n'.join(rows) + '\n')
        pairs = ''.join(f'{self.vs}\t{k}\n' for k in self.fs)
        self.g.table('shader_pairs.tsv').write_text(pairs)
        self.g.table('pso_pairs.tsv').write_text(pairs + f'{self.fs[0]}\t{self.vs}\n')

    def test_no_gameplay(self):
        offline.generate(self.g, self.out, 1, 0, 2)
        out = game.Game(self.out / self.g.id)
        self.assertEqual(len(list(offline.lines(out.table('offline_inventory.tsv')))), 7)
        self.assertEqual(len(list(offline.lines(out.table('vk_prewarm_graphics.tsv')))), 2)
        self.assertEqual(list(offline.lines(out.table('vk_prewarm_compute.tsv'))), [['7' * 16]])
        self.assertFalse(out.table('vk_prewarm.tsv').exists())
        self.assertFalse(self.g.table('vk_prewarm_compute.tsv').exists())
        with self.assertRaises(ValueError):
            offline.generate(self.g, self.out, 0, 0)

    def test_opt_in_and_disagreement(self):
        text = ('recipe\t1\nbuild\tv1\tmain=' + 'a' * 32 + '\nstate\t1\tsamples=1\ttopo=3\n'
                'state\t2\tsamples=1\ttopo=3\tdepth_clamp=1\n')
        text += ''.join(f'draw\t1\t{self.vs}\t{k}\n' for k in self.fs[:3])
        self.g.table('vk_prewarm.tsv').write_text(text)
        offline.generate(self.g, self.out, 0, 0)
        self.assertEqual((self.out / self.g.id / 'vk_prewarm.tsv').read_text(), text)
        groups = {(self.vs, k): i // 4 for i, k in enumerate(self.fs)}
        with patch.object(vk_passes, 'groups', return_value=groups):
            offline.generate(self.g, self.out / 'test', 0, 1, romfs='romfs')
        p = game.Game(self.out / 'test' / self.g.id)
        data = vk.recipe_list(p, p.table('vk_prewarm.tsv'))[1]
        records = vk.parse(data)[2]
        self.assertEqual(len(records), 4)
        self.assertEqual(vk.REC.unpack_from(records[-1][0])[6], int(self.fs[3], 16))
        with self.assertRaises(ValueError):
            offline.examples(p)
        self.g.table('vk_prewarm.tsv').write_text(text.replace('draw\t1', 'draw\t2', 1))
        self.assertEqual(offline.predictions(groups, offline.examples(self.g)[1]), [])

    def test_holdout_excludes_earlier_observations(self):
        samples = [('a', 1), ('b', 1), ('a', 2)]
        with patch.object(offline, 'predictions', return_value=[]) as predict:
            offline.validate({}, samples, 1, 256)
            predict.assert_called_once_with({}, [('b', 1)])
        with self.assertRaises(ValueError):
            offline.validate({}, samples, 2, 256)

    def test_program_order_and_key_boundaries(self):
        blob = bytearray(1100)
        blob[:4] = b'FSHA'
        blob[8:14] = bytes([1, 1, 9, 0, 255, 254])
        struct.pack_into('<Q', blob, 72, 128)
        struct.pack_into('<H', blob, 120, 1)
        struct.pack_into('<QQ', blob, 128 + 136, 384, 512)
        struct.pack_into('<Q', blob, 128 + 168, 640)
        struct.pack_into('<HBB', blob, 128 + 232, 2, 1, 1)
        struct.pack_into('<Q', blob, 416, 960)
        struct.pack_into('<Q', blob, 480, 896)
        blob[512:528] = b'abcdKEY1efghKEY2'
        blob[640:644] = b'BNSH'
        struct.pack_into('<IQ', blob, 764, 2, 256)

        def read(data, offset):
            self.assertEqual(offset, 640)
            return {i: {'vs': 'v', 'ps': i} for i in range(2)}

        self.assertEqual(list(vk_passes.model_groups(bytes(blob), read)),
                         [(('v', 1), 0, b'KEY1'), (('v', 0), 0, b'KEY2')])
        with self.assertRaises(ValueError):
            list(vk_passes.model_groups(blob[:1000], read))
        struct.pack_into('<Q', blob, 416, 961)
        with self.assertRaises(ValueError):
            list(vk_passes.model_groups(blob, read))
        blob[10] = 8
        self.assertEqual(list(vk_passes.model_groups(blob, read)), [])
