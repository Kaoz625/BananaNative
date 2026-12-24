#!/usr/bin/env python3
"""Build a local Android prewarm profile from shader tables without running the game."""

import argparse
from collections import defaultdict
from heapq import nsmallest
from pathlib import Path
import re
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'dm/games'), str(ROOT / 'dm/tools')]
import game
import vk_prewarm as vk

MARKER = '# Offline predictions'
KEY = re.compile('[0-9a-f]{16}')


def lines(path):
    if path.is_file():
        with path.open(encoding='utf-8') as f:
            for line in f:
                if line.strip() and not line.startswith('#'):
                    yield line.rstrip('\r\n').split('\t')


def extract(g):
    """Use only the split's declared pairs. No cartesian product of the two stages."""
    stages, source = {}, {}
    table = g.table('shader_map.tsv')
    if not table.is_file():
        raise ValueError(f'{g.id}: split the shaders first (missing shader_map.tsv)')
    for row in lines(table):
        if len(row) < 4:
            continue
        _, index, stage, key = row[:4]
        if not KEY.fullmatch(key) or not int(key, 16):
            continue
        stages[key] = stage if stages.get(key, stage) == stage else None
        if len(row) >= 5 and index.isdecimal() and '#BNSH@' in row[4] and '#var' in row[4]:
            source[key] = row[4].split('#var')[0], int(index)
    pairs = {}
    for name in ('shader_pairs.tsv', 'pso_pairs.tsv'):
        for row in lines(g.table(name)):
            if len(row) == 2 and stages.get(row[0]) == 'vertex' and stages.get(row[1]) == 'pixel':
                pairs[tuple(row)] = None
    return pairs, [k for k, stage in stages.items() if stage == 'compute'], source


def predictions(g, pairs, source):
    """Estimate a state only within a shader archive, keeping the registered build gate."""
    path = g.table('vk_prewarm.tsv')
    if not path.exists():
        return []
    if MARKER in path.read_text(encoding='utf-8'):
        raise ValueError('use the original profile as input, never train on predictions')
    vk.recipe_list(g, path)
    states, observed = {}, defaultdict(set)
    for row in lines(path):
        if row[0] == 'state':
            states[row[1]] = vk.recipe_state(row[2:])
        elif row[0] == 'draw' and len(row) == 4:
            observed[tuple(row[2:])].add(row[1])

    def groups(pair):
        vs, fs = pair
        a, b = source[vs][0], source[fs][0]
        return ((0, a, fs), (1, vs, b), (2, a, b))

    buckets = defaultdict(list)
    for pair in observed:
        if all(k in source for k in pair):
            for group in groups(pair):
                buckets[group].append(pair)
    result = []
    for pair in pairs:
        if pair in observed or any(k not in source for k in pair):
            continue
        def distance(other):
            return sum(abs(source[k][1] - source[q][1]) for k, q in zip(pair, other))
        for group in groups(pair):
            pool = buckets[group]
            if len(pool) < 3:
                continue
            nearest = nsmallest(3, pool, key=lambda q: (distance(q), q))
            matches = set().union(*(observed[q] for q in nearest))
            if len(matches) == 1:
                number = next(iter(matches))
                body = states[number]
                # Static vertex layouts and shader-specific retyping cannot be transferred.
                if len(body) == 212 and not any(body[49:144]) and body[42] == 3:
                    result.append((group[0], distance(nearest[-1]), pair, number))
            break
    return sorted(result)


def append(path, comment, rows):
    if rows:
        with path.open('a', encoding='utf-8') as f:
            f.write('\n# ' + comment + '\n')
            for row in rows:
                f.write('\t'.join(row) + '\n')


def generate(g, output, compute_limit, predict, pair_limit=256):
    pairs, compute, source = extract(g)
    existing = {tuple(row[:2]) for row in lines(g.table('vk_prewarm_graphics.tsv'))}
    added = [(*pair, '1', '0', '1') for pair in pairs if pair not in existing]
    added = added[:pair_limit]
    seeded = {row[0].strip() for row in lines(g.table('vk_prewarm_compute.tsv'))}
    extra = [(key,) for key in compute if key not in seeded][:compute_limit]
    guessed = predictions(g, pairs, source)[:predict] if predict else []
    print(f'{g.id}: {len(pairs)} static pairs, {len(compute)} compute keys. '
          f'Additional candidates: {len(added)} shader pairs, {len(extra)} base compute, {len(guessed)} predicted draws.')
    if output is None:
        return
    target = output.resolve() / g.id
    if target.exists() or target.is_relative_to(g.dir):
        raise ValueError(f'{target}: choose a fresh output directory outside the source profile')
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        folder = Path(tmp) / g.id
        folder.mkdir()
        for path in g.dir.iterdir():
            if path.is_file() and (path.name.endswith(('.tsv', '.tsv.gz')) or path.name == game.SEED):
                shutil.copyfile(path, folder / path.name)
        append(folder / 'vk_prewarm_graphics.tsv', 'Static shader pairs, single-sample library parts only', added)
        append(folder / 'vk_prewarm_compute.tsv', 'Static base compute candidates', extra)
        append(folder / 'vk_prewarm.tsv', 'Offline predictions for local testing only, no timing evidence',
               [('draw', number, *pair) for _, _, pair, number in guessed])
        with (folder / 'offline_inventory.tsv').open('w', encoding='utf-8') as f:
            for vs, fs in pairs:
                f.write(f'pair\t{vs}\t{fs}\n')
            for key in compute:
                f.write(f'compute\t{key}\n')
        game.seed_header(game.Game(folder))
        folder.rename(target)
    print(target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('title', help='title ID or directory of a split game profile')
    parser.add_argument('--out', type=Path, help='create a separate profile under this directory (default dry run)')
    parser.add_argument('--pair-limit', type=int, default=256, help='maximum additional graphics library pairs')
    parser.add_argument('--compute-limit', type=int, default=32, help='maximum additional base compute keys')
    parser.add_argument('--predict', type=int, default=0, help='opt in to at most N speculative complete draws')
    a = parser.parse_args()
    if min(a.compute_limit, a.predict, a.pair_limit) < 0:
        parser.error('limits must be nonnegative')
    generate(game.load(a.title), a.out, a.compute_limit, a.predict, a.pair_limit)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, vk.Error) as e:
        sys.exit(f'[RED] {e}')
