"""Offline prewarm profiles must work without any driver cache or run log."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'scripts'))
import pipeline_offline as offline
import game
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
        offline.generate(self.g, self.out, 1, 100, 2)
        out = game.Game(self.out / self.g.id)
        self.assertEqual(len(list(offline.lines(out.table('offline_inventory.tsv')))), 7)
        self.assertEqual(len(list(offline.lines(out.table('vk_prewarm_graphics.tsv')))), 2)
        self.assertEqual(list(offline.lines(out.table('vk_prewarm_compute.tsv'))), [['7' * 16]])
        self.assertFalse(out.table('vk_prewarm.tsv').exists())
        self.assertFalse(self.g.table('vk_prewarm_compute.tsv').exists())
        with self.assertRaises(ValueError):
            offline.generate(self.g, self.out, 0, 0)

    def test_opt_in_and_disagreement(self):
        text = ('build\tv1\tmain=' + 'a' * 32 + '\nstate\t1\tsamples=1\ttopo=3\n'
                'state\t2\tsamples=1\ttopo=3\tdepth_clamp=1\n')
        text += ''.join(f'draw\t1\t{self.vs}\t{k}\n' for k in self.fs[:3])
        self.g.table('vk_prewarm.tsv').write_text(text)
        offline.generate(self.g, self.out, 0, 0)
        self.assertEqual((self.out / self.g.id / 'vk_prewarm.tsv').read_text(), text)
        offline.generate(self.g, self.out / 'test', 0, 1)
        p = game.Game(self.out / 'test' / self.g.id)
        data = vk.recipe_list(p, p.table('vk_prewarm.tsv'))[1]
        records = vk.parse(data)[2]
        self.assertEqual(len(records), 4)
        self.assertEqual(vk.REC.unpack_from(records[-1][0])[6], int(self.fs[3], 16))
        pairs, _, sources = offline.extract(p)
        with self.assertRaises(ValueError):
            offline.predictions(p, pairs, sources)
        self.g.table('vk_prewarm.tsv').write_text(text.replace('draw\t1', 'draw\t2', 1))
        self.assertEqual(offline.predictions(self.g, pairs, sources), [])
