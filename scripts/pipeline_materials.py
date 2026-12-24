#!/usr/bin/env python3
"""Measure BFRES material coverage and compare shader families to a split profile.

Pass a RomFS directory or an archive path with selector such as game.nx:update/123/romfs.
The JSON report contains counts only. No material data is added to a game profile.
"""
import argparse
from collections import Counter, defaultdict
import json
import os
import re
from pathlib import Path
import struct
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pipeline_offline
import game
import romfs
import sarc

LIMIT = 128 << 20
ZSTD = bytes.fromhex('28b52ffd')
FIELDS = {
    'blend': ('render_state_blend_mode', 'color_blend_rgb_op', 'color_blend_rgb_src_func',
              'color_blend_rgb_dst_func', 'color_blend_alpha_op', 'color_blend_alpha_src_func',
              'color_blend_alpha_dst_func'),
    'depth': ('depth_test_enable', 'depth_test_write', 'depth_test_func'),
    'alpha': ('alpha_test_enable', 'alpha_test_func'),
    'mode': ('render_state_mode',),
}
WANTED = {('gsys_' + name).encode(): name for names in FIELDS.values() for name in names}


def zstd_module():
    try:
        from compression import zstd
    except ImportError:
        from backports import zstd
    return zstd


def unpack(raw, dictionaries):
    if raw.startswith(b'FRES'):
        return raw
    # Some .cmp files prefix a single frame with its uncompressed size.
    expected = None
    if raw[4:8] == ZSTD:
        expected, = struct.unpack_from('<I', raw)
        raw = raw[4:]
    if not raw.startswith(ZSTD):
        raise ValueError('unsupported wrapper')
    zstd = zstd_module()
    key = sarc.zs_dict_id(raw)
    if key and key not in dictionaries:
        raise ValueError('missing dictionary')
    decoder = zstd.ZstdDecompressor(zstd_dict=dictionaries.get(key))
    data = decoder.decompress(raw, LIMIT + 1)
    if not decoder.eof or decoder.unused_data or len(data) > LIMIT:
        raise ValueError('incomplete, oversized or multiple frames')
    if expected is not None and len(data) != expected:
        raise ValueError('size mismatch')
    return data


def material(data, pos):
    """Little-endian FRES v10. Read FMAT's shader assignment and scalar string render info."""
    def offset(at):
        v, = struct.unpack_from('<Q', data, at)
        if not 0 < v < len(data):
            raise ValueError('bad offset')
        return v

    def u16(at):
        return struct.unpack_from('<H', data, at)[0]

    def string(at):
        size = u16(at)
        end = at + 2 + size
        if size > 1024 or end >= len(data) or data[end]:
            raise ValueError('bad string')
        return data[at + 2:end]

    assignment = offset(offset(pos + 16))
    family = string(offset(assignment))
    count = u16(assignment + 72)
    if not family or not 0 < count <= 1024:
        raise ValueError('missing assignment or render info')
    names = offset(assignment + 16)
    values, sizes, offsets = (offset(pos + i) for i in (64, 72, 80))
    fields = {}
    for i in range(count):
        entry = names + i * 16
        if data[entry + 8] != 2 or u16(sizes + i * 2) != 1:
            continue
        name = WANTED.get(string(offset(entry)))
        if name:
            value = string(offset(values + u16(offsets + 2 * i)))
            if value:
                fields[name] = value
    return family, fields


def families(profile):
    pairs, _, sources = pipeline_offline.extract(profile)
    result = Counter()
    for vs, fs in pairs:
        if vs not in sources or fs not in sources:
            continue
        a, b = (Path(sources[k][0]).name.split('.')[0] for k in (vs, fs))
        if a == b:
            result[a.encode()] += 1
    return result


def measure(profile, root):
    start = time.perf_counter()
    cpu = time.process_time()
    candidates = families(profile)
    if not romfs.isdir(root):
        raise ValueError('expected a RomFS directory or an archive with a RomFS selector')
    zstd = zstd_module()
    dictionaries = {k: zstd.ZstdDict(v) for k, v in sarc.zs_dicts(root, zstd_module).items()}
    files = []

    def fail(error):
        raise error

    for folder, _, names in romfs.walk(root, onerror=fail):
        files.extend(os.path.join(folder, n) for n in names
                     if n.lower().endswith(('.bfres', '.bfres.zs', '.bfres.zst', '.bfres.cmp')))
    listed = time.perf_counter()
    stats = Counter(files=len(files), materials=0, families_matched=0, single_pair=0)
    signatures = defaultdict(set)
    matched = Counter()
    io = decode = 0.0
    for path in files:
        before = time.perf_counter()
        if romfs.stat(path).st_size > LIMIT:
            stats['oversized'] += 1
            continue
        with romfs.open(path, 'rb') as stream:
            raw = stream.read()
        stats['input_bytes'] += len(raw)
        read = time.perf_counter()
        io += read - before
        if len(raw) > LIMIT:
            stats['oversized'] += 1
            continue
        try:
            data = unpack(raw, dictionaries)
        except (ValueError, zstd.ZstdError):
            stats['undecoded'] += 1
            continue
        decode += time.perf_counter() - read
        stats['decoded_bytes'] += len(data)
        if data[:4] != b'FRES' or data[10:14] != b'\x0a\x00\xff\xfe':
            stats['unsupported_header'] += 1
            continue
        pos = data.find(b'FMAT')
        while pos >= 0:
            try:
                family, fields = material(data, pos)
            except (ValueError, IndexError, struct.error):
                stats['unresolved_markers'] += 1
            else:
                stats['materials'] += 1
                stats['families_matched'] += int(candidates[family] > 0)
                stats['single_pair'] += int(candidates[family] == 1)
                matched[candidates[family]] += 1
                for group, names in FIELDS.items():
                    stats[group] += int(all(k in fields for k in names))
                signatures[family].add(tuple(sorted(fields.items())))
            pos = data.find(b'FMAT', pos + 4)
        del raw, data
    end = time.perf_counter()
    if sys.platform in ('linux', 'darwin'):
        import resource
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        stats['peak_rss_bytes'] = rss if sys.platform == 'darwin' else rss * 1024
    return dict(title=profile.id, **stats, families=len(signatures),
                cpu_seconds=round(time.process_time() - cpu, 3),
                render_signatures=sum(map(len, signatures.values())),
                candidate_pairs_to_materials=dict(matched),
                families_with_multiple_states=sum(len(v) > 1 for v in signatures.values()),
                seconds=round(end - start, 3), index_seconds=round(listed - start, 3),
                read_seconds=round(io, 3), decode_seconds=round(decode, 3))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('title')
    parser.add_argument('romfs')
    args = parser.parse_args()
    if not re.fullmatch('[0-9A-F]{16}', args.title):
        parser.error('expected a 16-digit uppercase title ID')
    try:
        print(json.dumps(measure(game.load(args.title), args.romfs), sort_keys=True))
    except (OSError, ValueError, ImportError) as e:
        sys.exit(f'[RED] {e}')
