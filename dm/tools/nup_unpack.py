#!/usr/bin/env python3
"""The large compressed files of a .nup written out before the game's first start (Prepare's last step on the phone, PackService "unpack"): the files the host would
decompress when the game opens them (dm/host/nup_image.h, DM_NUP_DISK_MB) and keep for the next start, in the same folder under the same names, <folder>/<SHA-256 of
the content>. They are those of the given RomFS packages and of the game's add-ons. Each one written is checked against the
SHA-256 in the .nup's TOC, and so is each one already there: a damaged one is written again (a start trusts a file that was not written to since its last check, its
<SHA-256>.ok, and hashes any other). First, what no start used for 30 days goes, as at a start that writes one. 4 GiB stay free: a file that would take them is left to the game's start, as is one the folder does not take (a FAT32 card holds no file of
4 GiB), so neither is an error. A dump folder, an .nsp or an .nx has no such files.

Usage: nup_unpack.py <file>.nup:<selector>/romfs[\\x1f<another>...] --dump <dump> --out <folder>
DM_NUP_DISK_MB (default 64, 0 none) and DM_NUP_KEEP=0 (nothing) are the host's switches."""
import argparse, hashlib, os, re, shutil, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO / 'dm/tools'), str(REPO / 'scripts')]
import nup  # noqa: E402

FREE = 4 << 30    # what stays free (nup_image.h NUP_KEEP_FREE)
DAYS = 30         # a file unused for longer goes (NUP_KEEP_DAYS)
CHUNK = 8 << 20
KEPT = re.compile(r'([0-9a-f]{64})(\.ok)?')   # a file, and the record of its last check (nup_image.h nup_keep_checked)


def large_files(roots, minimum):
    """{SHA-256 hex: (Nup, node, size, name)} of the zstd files of at least minimum bytes under the RomFS paths"""
    out = {}
    for r in roots:
        try: at = nup.resolve(r)
        except (nup.Error, OSError) as e: print(f'not read: {e}'); continue
        if at is None or type(at[0]) is not nup.Nup or at[0].synthetic: continue   # a folder, an NSP or an NX archive
        n, top = at
        for rel, _, files in n.walk(top):
            for name in files:
                k = n.find(f'{rel}/{name}' if rel else name, top)
                size, _, _, sha, codec = n.record(k)
                if codec == nup.ZSTD and size >= minimum and any(sha): out.setdefault(sha.hex(), (n, k, size, name))
    return out


def addon_roots(dump):
    import pack_dump
    try: return [str(p) for p in pack_dump.scan(Path(dump) if not nup.is_nup(dump) else dump)[2].values()]
    except (pack_dump.Error, nup.Error, OSError) as e: print(f'add-ons not read: {e}'); return []


def sweep(out, wanted):
    """What no start will use: a stopped run's part files, files unused for DAYS (the later of their own time and their record's) that this game does not want now, and
    records without a file (nup_image.h nup_keep_sweep)"""
    freed = 0
    for f in sorted(out.iterdir()):
        if f.name.startswith('.part-'): f.unlink(missing_ok=True); continue
        m = KEPT.fullmatch(f.name)
        if not m or f.is_symlink() or not f.is_file(): continue
        if m[2]:
            if not (out / m[1]).exists(): f.unlink(missing_ok=True)
            continue
        ok = out / (f.name + '.ok'); used = max(x.stat().st_mtime for x in (f, ok) if x.exists())
        if f.name not in wanted and time.time() - used > DAYS * 86400: freed += f.stat().st_size; ok.unlink(missing_ok=True); f.unlink()
    if freed: print(f'{freed >> 20} MiB of files unused for {DAYS} days removed')


def record(f):
    """The line the host compares at a start: the file's size and modification time as its bytes were checked. Without one the start hashes the file"""
    try: st = f.stat(); (f.parent / (f.name + '.ok')).write_bytes(b'%d %d %09d\n' % (st.st_size, *divmod(st.st_mtime_ns, 10 ** 9)))
    except OSError as e: print(f'{f.name}: no record of its check ({e})')


def sound(f, sha, tick):
    h = hashlib.sha256()
    try:
        with open(f, 'rb', buffering=0) as i:
            while b := i.read(CHUNK): h.update(b); tick(len(b))
    except OSError as e: print(f'{f.name}: {e}'); return False   # storage that fails: written again
    return h.hexdigest() == sha


def write(n, k, size, sha, out, tick):
    """One file, whole or not at all: a part file, synced, then renamed to its SHA-256"""
    part = out / f'.part-{os.getpid()}-{sha[:8]}'
    h = hashlib.sha256()
    try:
        with n.open(k) as f, open(part, 'wb', buffering=0) as o, ThreadPoolExecutor(1) as hasher:
            hashed = None
            while b := f.read(CHUNK):
                if hashed: hashed.result()
                hashed = hasher.submit(h.update, b)
                v = memoryview(b)
                while v: v = v[o.write(v):]
                tick(len(b))
            if hashed: hashed.result()
            if h.hexdigest() != sha: raise nup.Error(f'{n.path}: a file of {size} bytes does not match its SHA-256: the .nup is damaged, copy it again')
            os.fsync(o.fileno())
        os.replace(part, out / sha); record(out / sha)
    finally:
        part.unlink(missing_ok=True)


def main(argv=None):
    p = argparse.ArgumentParser(description='write out the large compressed files of a .nup')
    p.add_argument('romfs'); p.add_argument('--dump', required=True); p.add_argument('--out', required=True, type=Path)
    a = p.parse_args(argv)
    minimum = int(float(os.environ.get('DM_NUP_DISK_MB') or 64) * 1048576)
    if os.environ.get('DM_NUP_KEEP') == '0' or minimum <= 0: print('large files are not kept (DM_NUP_KEEP / DM_NUP_DISK_MB)'); return 0
    files = large_files([*a.romfs.split('\x1f'), *addon_roots(a.dump)], minimum)
    if a.out.is_dir():   # before the free space is looked at
        try: sweep(a.out, files)
        except OSError as e: print(f'unused files not removed: {e}')
    if not files: print('no large compressed files'); return 0
    try: a.out.mkdir(exist_ok=True)   # not its parents: the folder of a card that is not there is not made elsewhere
    except OSError as e: print(f'{a.out} cannot be made ({e}): the game unpacks its files at its start'); return 0
    todo, there = [], []
    for sha, (n, k, size, name) in files.items():
        f = a.out / sha
        (there if f.is_file() and f.stat().st_size == size else todo).append((size, sha, n, k, name))
    total = sum(t[0] for t in todo + there); done = said = 0
    print(f'{len(files)} large compressed files, {len(there)} already unpacked ({sum(t[0] for t in there) >> 20} MiB to check), {sum(t[0] for t in todo) >> 20} MiB to write to {a.out}')

    def tick(b):
        nonlocal done, said
        done += b
        if time.monotonic() - said >= 0.5: said = time.monotonic(); print(f'progress {done >> 20} {max(total >> 20, 1)} unpack', flush=True)
    for t in there:
        size, sha, name = t[0], t[1], t[4]; start = done
        if sound(a.out / sha, sha, tick): record(a.out / sha); done = start + size; continue
        print(f'{name}: the unpacked file is damaged: written again')
        for x in (sha, sha + '.ok'): (a.out / x).unlink(missing_ok=True)
        todo.append(t); done = start   # (its bytes are counted once, as they are written)
    todo.sort(key=lambda t: -t[0])   # the largest first: they take the longest at a start
    for size, sha, n, k, name in todo:
        start = done
        free = shutil.disk_usage(a.out).free
        if free < size + FREE: print(f'{name}: {size >> 20} MiB not unpacked, {free >> 20} MiB free: the game unpacks it at its start'); done = start + size; continue
        t = time.monotonic()
        try: write(n, k, size, sha, a.out, tick)
        except nup.Error as e: print(f'[RED] {e}'); return 1
        except OSError as e: print(f'{name}: {size >> 20} MiB cannot be written ({e}): the game unpacks it at its start'); done = start + size; continue
        print(f'{name}: {size >> 20} MiB in {time.monotonic() - t:.1f} s', flush=True)
    return 0


if __name__ == '__main__': sys.exit(main())
