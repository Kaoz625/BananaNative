"""Synthetic material records for the developer's offline coverage report."""
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'scripts'))
import pipeline_materials as materials
import game


def fixture():
    data = bytearray(960)
    data[:4] = b'FRES'
    data[10:14] = b'\x0a\0\xff\xfe'
    data[32:36] = b'FMAT'
    for pos, value in [(48, 224), (224, 336), (336, 624), (352, 432),
                       (96, 512), (104, 544), (112, 560), (432, 704), (512, 800)]:
        struct.pack_into('<Q', data, pos, value)
    struct.pack_into('<H', data, 408, 1)
    data[440] = 2
    data[544] = 1
    for pos, value in [(624, b'Synthetic'), (704, b'gsys_render_state_mode'), (800, b'opaque')]:
        struct.pack_into('<H', data, pos, len(value))
        data[pos + 2:pos + 2 + len(value)] = value
    return bytes(data)


class Materials(unittest.TestCase):
    def test_offsets(self):
        data = fixture()
        self.assertEqual(materials.material(data, 32), (b'Synthetic', {'render_state_mode': b'opaque'}))
        with self.assertRaises((ValueError, struct.error)):
            materials.material(data[:799], 32)

    def test_scan(self):
        try:
            zstd = materials.zstd_module()
        except ImportError:
            self.skipTest('Zstandard unavailable')
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / 'game.tsv').write_text('name\tTest\n')
            (root / 'shader_map.tsv').write_text(
                'vs\t0\tvertex\t1111111111111111\t/Synthetic.bfsha#BNSH@0#var0\n'
                'ps\t0\tpixel\t2222222222222222\t/Synthetic.bfsha#BNSH@0#var0\n')
            (root / 'shader_pairs.tsv').write_text('1111111111111111\t2222222222222222\n')
            raw = fixture()
            (root / 'plain.bfres').write_bytes(raw)
            (root / 'frame.bfres.zs').write_bytes(zstd.compress(raw))
            (root / 'wrapped.bfres.cmp').write_bytes(struct.pack('<I', len(raw)) + zstd.compress(raw))
            (root / 'bad.bfres.zs').write_bytes(zstd.compress(raw)[:-4])
            (root / 'other.bfres').write_bytes(raw[:10] + b'\x09' + raw[11:])
            (root / 'texture.bntx').write_bytes(raw)
            report = materials.measure(game.Game(root), str(root))
            self.assertEqual(report['files'], 5)
            self.assertEqual(report['unsupported_header'], 1)
            self.assertEqual(report['undecoded'], 1)
            self.assertEqual(report['materials'], 3)
            self.assertEqual(report['mode'], 3)
            self.assertEqual(report['single_pair'], 3)
            self.assertEqual(report['render_signatures'], 1)
            self.assertNotIn('Synthetic', json.dumps(report))
            self.assertNotIn('opaque', json.dumps(report))
