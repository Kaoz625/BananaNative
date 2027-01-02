"""KPKA block tables with and without a preceding hash table."""

import struct
import tempfile
import unittest
from pathlib import Path

from dm.tools.tests.test_split_gzip import ss
import romfs_image


class Kpka(unittest.TestCase):
    @staticmethod
    def stage(header, stage):
        data = bytearray(header + 0x60 + 0x100)
        struct.pack_into('<II', data, 8, 0x60, 0x100)
        struct.pack_into('<4sI', data, header, ss.CTL_MAGIC, 0xc9)
        struct.pack_into('<I', data, header + 0x44, 0x100)
        data[header + 0x56] = stage
        return data

    def test_task_slot(self):
        data = bytearray(0x120)
        struct.pack_into('<4sHH', data, 0, b'SDF\0', 1, 1)
        struct.pack_into('<Q', data, 0x30, len(data))
        data += self.stage(0x90, 6)
        self.assertEqual(ss.sdf_shaders(data, 'task')[0][1], 'ts')
        data[0x120 + 0x90 + 0x56] = 5
        with self.assertRaisesRegex(SystemExit, 'does not match'):
            ss.sdf_shaders(data, 'compute in domain slot')

    def test_unaligned_ocio_records(self):
        for header in (0x58, 0x60, 0x90):
            data = b'OCIO!' + self.stage(header, 5)
            self.assertEqual(ss.ocio_shaders(data, 'test'), [('test#OCIO@5', 'cs', data[5 + header:-256], data[-256:])])
            self.assertEqual(ss.ocio_shaders(data[:-1], 'short'), [])

    def test_ocio_requires_a_recognized_stage(self):
        data = self.stage(0x90, 0)
        self.assertEqual(ss.ocio_shaders(data, 'invalid SPH'), [])
        # A length pair inside the long header points into control padding.
        struct.pack_into('<II', data, 0x90 - 0x58 + 8, 0x58, 0x100)
        struct.pack_into('<I', data, 0x90 + 0x60, 0x0461)
        self.assertEqual(ss.ocio_shaders(data, 'vertex'), [('vertex#OCIO@0', 'vs', data[0x90:0xf0], data[0xf0:])])

    def test_hash_table_before_blocks_in_directory_and_romfs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'RomFS'
            root.mkdir()
            for flags in (0x20, 0x40, 0x60):
                header = struct.pack('<4sBBHII', b'KPKA', 4, 2, flags, 1, 0)
                hashes = struct.pack('<IIQQ', 1, 0, 0x77, 0x88) if flags & 0x40 else b''
                block_backed = bool(flags & 0x20)
                offset = len(header) + 48 + len(hashes) + (16 if block_backed else 0)
                entry = struct.pack('<6Q', 0x77, 0 if block_backed else offset, 4, 4, ss.KPKA_IN_BLOCKS if block_backed else 0, 0)
                blocks = struct.pack('<IIQ', 4, 1, (4 << 42) | offset) if block_backed else b''
                (root / f'{flags:x}.pak').write_bytes(header + entry + hashes + blocks + b'test')
            image = root.with_suffix('.img')
            romfs_image.pack(root, image)
            for source in (root, image):
                for flags in (0x20, 0x40, 0x60):
                    with self.subTest(source=source, flags=flags):
                        path = str(source / f'{flags:x}.pak')
                        entries = ss.kpka_entries(path)
                        self.assertEqual(entries[0][0], 0x77)
                        blocks = ss.kpka_blocks(path)
                        if not flags & 0x20:
                            self.assertIsNone(blocks)
                        with ss.archive_reader(path) as pak:
                            self.assertEqual(ss.kpka_data(pak, entries[0], blocks=blocks), b'test')

    def test_rejects_truncated_headers_and_entries(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'broken.pak'
            path.write_bytes(b'KPKA')
            for reader in (ss.kpka_entries, ss.kpka_blocks):
                with self.assertRaisesRegex(SystemExit, 'truncated KPKA header'):
                    reader(str(path))
            path.write_bytes(struct.pack('<4sBBHII', b'KPKA', 4, 2, 0x60, 2, 0) + bytes(48))
            with self.assertRaisesRegex(SystemExit, 'truncated KPKA entry table'):
                ss.kpka_entries(str(path))

    def test_rejects_hash_count_past_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'broken.pak'
            path.write_bytes(struct.pack('<4sBBHIIII', b'KPKA', 4, 2, 0x60, 0, 0, 0xffffffff, 0))
            with self.assertRaisesRegex(SystemExit, 'truncated KPKA block table header'):
                ss.kpka_blocks(str(path))
