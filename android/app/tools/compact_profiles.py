"""Lossless APK transport for shader tables. See ProfileTables.java."""
import re
import struct
import sys
import zipfile

MAP = re.compile(rb'([^\t]+)\t(0|[1-9][0-9]{0,8})\t([^\t]+)\t([0-9a-f]{16})\t(.*)\n')
PAIR = re.compile(rb'([0-9a-f]{16})\t([0-9a-f]{16})\n')
NUMBER = re.compile(rb'0x[0-9a-f]{1,14}|[0-9]{1,14}')
KEYED = ('shader_facts.tsv', 'shader_seen.tsv', 'shader_optional.tsv')
TABLES = ('shader_map.tsv', 'shader_pairs.tsv', 'pso_pairs.tsv') + KEYED


def delta(n):
    value = n * 2 if n >= 0 else -n * 2 - 1
    data = bytearray()
    while value >= 128:
        data.append(128 | (value & 127))
        value >>= 7
    data.append(value)
    return data


def encode(src, dst, name, indices):
    pairs = name != 'shader_map.tsv'
    # Keep random key bytes together so they don't fill the DEFLATE window
    # used by the rest of the map. Pair tables follow their map in the ZIP.
    keys = bytearray()
    records = bytearray()
    values = bytearray()
    previous, numbers = None, []
    labels = {}
    positions = {}
    vertex = pixel = 0
    for line in src:
        if name in KEYED and line[:16] in indices:
            key = indices[line[:16]]
            records.append(7)
            records.extend(delta(key - vertex))
            vertex = key
            records.extend(struct.pack('>I', len(line) - 16))
            records.extend(line[16:])
            continue
        m = (PAIR if pairs else MAP).fullmatch(line)
        if not m:
            records.extend(struct.pack('>BI', 0, len(line)))
            records.extend(line)
        elif pairs:
            if m[1] in indices and m[2] in indices:
                v, p = indices[m[1]], indices[m[2]]
                records.append(4)
                records.extend(delta(v - vertex))
                records.extend(delta(p - pixel))
                vertex, pixel = v, p
            else:
                records.append(1)
                records.extend(bytes.fromhex((m[1] + m[2]).decode('ascii')))
        else:
            current = (m[1], m[3])
            # Interleaved stages advance independently within each package.
            if current not in labels:
                labels[current] = len(labels)
                records.extend(struct.pack('>BII', 2, len(m[1]), len(m[3])))
                records.extend(m[1] + m[3])
            values.extend(delta(labels[current]))
            index = int(m[2])
            values.extend(delta(index - positions.get(current, 0)))
            positions[current] = index + 1
            keys.extend(bytes.fromhex(m[4].decode('ascii')))
            source = m[5]
            # Paths often differ only by a decimal variation or hex offset.
            # A zero byte marks a number. Its width preserves leading zeroes.
            template = NUMBER.sub(b'\0', source)
            if b'\0' in source or template.count(b'\0') > 255:
                records.append(6)
                records.extend(struct.pack('>I', len(source)))
                records.extend(source)
                continue
            if template != previous:
                records.extend(struct.pack('>BI', 5, len(template)))
                records.extend(template)
                previous = template
            records.append(3)
            current = []
            for i, token in enumerate(NUMBER.findall(source)):
                hexnum = token.startswith(b'0x')
                value = int(token, 16 if hexnum else 10)
                values.append(len(token) + 32 * hexnum)
                values.extend(delta(value - (numbers[i] if i < len(numbers) else 0)))
                current.append(value)
            numbers = current
    if not pairs:
        # Sorted pairs tend to move only a few places in key order.
        for i, k in enumerate(sorted(keys[j:j+8] for j in range(0, len(keys), 8))):
            indices[k.hex().encode()] = i
    dst.write(b'BNT2' + struct.pack('>I', len(keys) // 8))
    dst.write(keys)
    dst.write(struct.pack('>I', len(values)))
    dst.write(values)
    dst.write(records)
    dst.write(b'\xff')


def compact(source, output):
    with zipfile.ZipFile(source) as src, zipfile.ZipFile(output, 'w') as dst:
        # Keep each game's entries together, with its map before either pair table.
        def order(entry):
            folder, _, name = entry.filename.rpartition('/')
            return folder, name != 'shader_map.tsv', name

        previous = None
        for entry in sorted(src.infolist(), key=order):
            name = entry.filename
            folder, _, base = name.rpartition('/')
            if folder != previous:
                indices = {}
                previous = folder
            table = name.startswith('dm/games/') and base in TABLES
            info = zipfile.ZipInfo(name + ('.bnt' if table else ''), entry.date_time)
            info.compress_type = zipfile.ZIP_DEFLATED
            with src.open(entry) as inp, dst.open(info, 'w') as out:
                if table: encode(inp, out, base, indices)
                else: out.write(inp.read())


if __name__ == '__main__':
    compact(*sys.argv[1:])
