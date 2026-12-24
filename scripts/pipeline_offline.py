#!/usr/bin/env python3
"""Build a local Android prewarm profile from shader tables without running the game."""

import argparse
from collections import Counter, defaultdict
from pathlib import Path
import re
import shutil
import struct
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
    stages = {}
    table = g.table('shader_map.tsv')
    if not table.is_file():
        raise ValueError(f'{g.id}: split the shaders first (missing shader_map.tsv)')
    for row in lines(table):
        if len(row) < 4:
            continue
        _, _, stage, key = row[:4]
        if not KEY.fullmatch(key) or not int(key, 16):
            continue
        stages[key] = stage if stages.get(key, stage) == stage else None
    pairs = {}
    for name in ('shader_pairs.tsv', 'pso_pairs.tsv'):
        for row in lines(g.table(name)):
            if len(row) == 2 and stages.get(row[0]) == 'vertex' and stages.get(row[1]) == 'pixel':
                pairs[tuple(row)] = None
    return pairs, [k for k, stage in stages.items() if stage == 'compute']


def examples(g):
    path = g.table('vk_prewarm.tsv')
    if not path.exists():
        raise ValueError('pass prediction needs build-specific draw examples')
    if MARKER in path.read_text(encoding='utf-8'):
        raise ValueError('use the original profile as input, never train on predictions')
    vk.recipe_list(g, path)
    states, samples = {}, []
    for row in lines(path):
        if row[0] == 'state':
            states[row[1]] = vk.recipe_state(row[2:])
        elif row[0] == 'draw':
            if row[-1].startswith('wait_us='):
                row.pop()
            if len(row) == 4:
                samples.append((tuple(row[2:]), states[row[1]]))
    if not samples:
        raise ValueError('no build-specific draws for prediction')
    return {body: number for number, body in states.items()}, samples


def predictions(groups, samples):
    """Vote once per distinct shader pair within the same model and dynamic key."""
    observed = defaultdict(set)
    for pair, state in samples:
        observed[pair].add(state)
    votes = defaultdict(Counter)
    totals = Counter(groups.values())
    for pair, states in observed.items():
        if pair in groups:
            # Conflicting observations count against consensus.
            votes[groups[pair]][next(iter(states)) if len(states) == 1 else None] += 1
    seen = {key for pair in observed for key in pair}
    ranked = []
    for pair, group in groups.items():
        if pair in observed or not votes[group]:
            continue
        state, count = votes[group].most_common(1)[0]
        if state is None or count < 3 or count * 10 < 9 * sum(votes[group].values()):
            continue
        # The pass alone does not determine vertex layout or shader-specific retyping.
        if len(state) != 212 or any(state[49:144]) or state[42] != 3:
            continue
        ranked.append((seen.isdisjoint(pair), -count / totals[group], -count, pair, state))
    return [(pair, state) for _, _, _, pair, state in sorted(ranked)]


def validate(groups, samples, holdout, budget):
    if not 0 < holdout < len(samples):
        raise ValueError('holdout must leave at least one training draw')
    target = defaultdict(set)
    for pair, state in samples[-holdout:]:
        target[pair].add(state)
    # Withhold the entire pair, including any earlier states for it.
    train = [(pair, state) for pair, state in samples[:-holdout] if pair not in target]
    if not train:
        raise ValueError('holdout leaves no independent training pairs')
    proposed = predictions(groups, train)
    covered = sum(pair in target for pair, _ in proposed)
    exact = [pair in target and state in target[pair] for pair, state in proposed]
    print(f'Withheld {len(target)} pairs. {len(proposed)} proposals, {covered} pairs covered, '
          f'{sum(exact)} exact states, {sum(exact[:budget])} exact in the first {budget}.')


def append(path, comment, rows):
    if rows:
        with path.open('a', encoding='utf-8') as f:
            f.write('\n# ' + comment + '\n')
            for row in rows:
                f.write('\t'.join(row) + '\n')


def generate(g, output, compute_limit, predict, pair_limit=256, romfs=None, holdout=0):
    pairs, compute = extract(g)
    existing = {tuple(row[:2]) for row in lines(g.table('vk_prewarm_graphics.tsv'))}
    added = [(*pair, '1', '0', '1') for pair in pairs if pair not in existing]
    added = added[:pair_limit]
    seeded = {row[0].strip() for row in lines(g.table('vk_prewarm_compute.tsv'))}
    extra = [(key,) for key in compute if key not in seeded][:compute_limit]
    guessed = []
    if predict or holdout:
        if not romfs:
            raise ValueError('supply --romfs to read the shader program tables')
        import vk_passes
        numbers, samples = examples(g)
        groups = vk_passes.groups(g, romfs, pairs)
        if not groups:
            raise ValueError('no matching FSHA v9 graphics programs')
        print(f'{len(groups)} pairs with unambiguous archive, model and dynamic option key.')
        if holdout:
            validate(groups, samples, holdout, predict or 256)
            return
        guessed = [(pair, numbers[state]) for pair, state in predictions(groups, samples)[:predict]]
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
               [('draw', number, *pair) for pair, number in guessed])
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
    parser.add_argument('--romfs', help='RomFS directory or archive selector for FSHA program tables')
    parser.add_argument('--holdout', type=int, default=0, help='evaluate against the last N measured draws without writing')
    a = parser.parse_args()
    if a.holdout and a.out:
        parser.error('--holdout is for evaluation only, omit --out')
    if min(a.compute_limit, a.predict, a.pair_limit, a.holdout) < 0:
        parser.error('limits must be nonnegative')
    generate(game.load(a.title), a.out, a.compute_limit, a.predict, a.pair_limit, a.romfs, a.holdout)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, struct.error, vk.Error) as e:
        sys.exit(f'[RED] {e}')
