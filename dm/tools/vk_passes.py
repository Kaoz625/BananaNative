"""Group split shader pairs by the exact dynamic key of an FSHA v9 shader model."""
from collections import defaultdict
import os
from pathlib import Path
import struct
import sys

import romfs


def model_groups(data, shader_reader):
    """Yield (pair, model index, dynamic key). A program points to a variation,
    not necessarily the variation at its own index. BNSH offsets are relative
    to BNSH, whereas the FSHA program pointers are absolute within the file.
    """
    if data[:4] != b'FSHA' or data[8:14] != b'\x01\x01\x09\x00\xff\xfe':
        return

    def span(start, size):
        if start <= 0 or start + size > len(data):
            raise ValueError('FSHA range outside archive')
        return start

    def table(at, size):
        return span(struct.unpack_from('<Q', data, at)[0], size)

    count, = struct.unpack_from('<H', data, 120)
    models = table(72, count * 256)
    for index in range(count):
        h = models + index * 256
        programs, static, dynamic = struct.unpack_from('<HBB', data, h + 232)
        if not programs or not dynamic:
            continue
        stride = 4 * (static + dynamic)
        records = table(h + 136, programs * 64)
        keys = table(h + 144, programs * stride)
        base = table(h + 168, 136)
        if data[base:base + 4] != b'BNSH':
            raise ValueError('missing BNSH in shader model')
        n, relative = struct.unpack_from('<IQ', data, base + 124)
        first = span(base + relative, n * 64)
        variants = shader_reader(data, base)
        for i in range(programs):
            address = table(records + i * 64 + 32, 64)
            variation, remainder = divmod(address - first, 64)
            if remainder or not 0 <= variation < n:
                raise ValueError('invalid FSHA variation pointer')
            stages = variants.get(variation, {})
            if stages.keys() != {'vs', 'ps'}:
                continue
            end = keys + (i + 1) * stride
            yield (stages['vs'], stages['ps']), index, data[end - 4 * dynamic:end]


def groups(profile, root, pairs):
    """Read only loose shader archives named in the split, without opening models."""
    if not romfs.isdir(root):
        raise ValueError('expected a RomFS directory or archive selector')
    # The existing split reader loads its profile at import for the shader key rules.
    original_path = sys.path.copy()
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'gfx/tools'))
    previous = os.environ.get('DM_GAME')
    try:
        os.environ['DM_GAME'] = str(profile.dir)
        import shader_split as split
    finally:
        if previous is None:
            del os.environ['DM_GAME']
        else:
            os.environ['DM_GAME'] = previous
        sys.path[:] = original_path
    if split.GAME.dir != profile.dir:
        raise ValueError('run the shader reader in a fresh process for this profile')

    def shaders(data, base):
        stages = defaultdict(dict)
        for label, stage, control, code in split.bnsh_shaders(data, base, 'archive'):
            variant = int(label.rsplit('#var', 1)[1])
            stages[variant][stage] = split.skey(control, code)
        return stages

    options = defaultdict(set)
    files = profile.table('shader_files.tsv')
    if not files.is_file():
        raise ValueError('missing shader_files.tsv from the shader split')
    split.ZDICTS = split.zs_dicts(root)
    for name in files.read_text(encoding='utf-8').splitlines():
        if name.startswith('#') or not name.lower().endswith(('.bfsha', '.bfsha.zs', '.bfsha.zst')):
            continue
        if Path(name).is_absolute() or '..' in Path(name).parts:
            raise ValueError('expected a relative shader path')
        path = os.path.join(root, name)
        limit = 128 << 20
        if romfs.stat(path).st_size > limit:
            raise ValueError('shader archive exceeds 128 MiB')
        with romfs.open(path, 'rb') as f:
            data = f.read()
        if data.startswith(split.ZSTD_MAGIC):
            data = split.nested_zstd(data, name, limit)
        for pair, model, key in model_groups(data, shaders):
            if pair in pairs:
                options[pair].add((name, model, key))
        del data
    # A pair shared by multiple passes cannot identify which one will be used.
    return {pair: next(iter(keys)) for pair, keys in options.items() if len(keys) == 1}
