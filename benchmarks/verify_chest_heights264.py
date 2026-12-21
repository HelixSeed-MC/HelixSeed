"""Check CUDA height and loot projections against observed 26.4 containers.
Pass --require-exact to gate any future replacement of physical validation.
"""
import argparse
import ctypes as c
from hashlib import sha256
import json
from pathlib import Path
import re
import statistics
import time


class Start(c.Structure):
    _fields_ = [('seed', c.c_uint64), ('x', c.c_int32), ('z', c.c_int32)]


def unpack(observed, tables):
    tags = {'desert_pyramid': 128, 'buried_treasure': 32,
            'shipwreck': 64, 'shipwreck_beached': 65}
    data = json.loads(observed.read_text())
    for query, answer in zip(data['requests'], data['answers'], strict=True):
        prefix, name, chests = answer.split('\t')
        if prefix != 'HELIX' or name not in tags:
            raise ValueError(f'Bad vanilla observation for {query}')
        tag = tags[name]
        parts = [p for p in chests.split('|') if p]
        if tag in (64, 65):
            parts = [p for p in parts if 'shipwreck_treasure@' in p]
        positions = [list(map(int, p.split('@')[1].split(','))) for p in parts]
        counts = [sum(map(int, re.findall(r'\b'+re.escape(item)+r':(\d+)', '|'.join(parts))))
                  for item in tables[tag]]
        yield dict(query=query, kind=tag, items=tables[tag], expected=counts, positions=positions)


def verify(app, reference, observations=()):
    resources = app / 'HelixSeed-win32-x64/resources/GPULootSeedFinder/target/classes'
    lib = c.CDLL(str((resources / 'cuda/village264.dll').resolve()))
    project = lib.helix_chests_264_v1
    project.argtypes = [c.POINTER(Start), c.POINTER(c.c_int32), c.c_int, c.c_int, c.c_char_p]
    data = Path(__file__).resolve().parents[1] / 'GPULootSeedFinder/src/main/resources'
    digest = sha256((data/'portal-terrain-26.4.json.gz').read_bytes() +
                    (data/'village-starts-26.3.json').read_bytes()).digest()
    cases = json.loads(reference.read_text())
    tables = {r['kind']: r['items'] for r in cases}
    for path in observations:
        cases.extend(unpack(path, tables))
    stats = []
    for tag in (128, 32, 64, 65):
        batch = [r for r in cases if r['kind'] == tag]
        n = len(batch)
        if not n:
            continue
        starts = (Start * n)()
        for i, row in enumerate(batch):
            seed, _, x, z = row['query'].split()
            starts[i] = Start(int(seed), int(x), int(z))
        out = (c.c_int32 * (24*n))()
        timings = []
        for iteration in range(6):
            begin = time.perf_counter()
            if project(starts, out, n, tag, digest):
                raise RuntimeError(f'CUDA failure for group {tag}')
            timings.append(1000*(time.perf_counter()-begin))
        hits = errors = occupied = 0
        for i, row in enumerate(batch):
            v = out[i*24:i*24+24]
            pos = row['positions']
            row['got'] = v[4:4+len(row['expected'])]
            row['project'] = v[:4]
            row['ok'] = row['got'] == row['expected'] and v[0] == int(bool(pos))
            errors += int(not row['ok'])
            if pos:
                occupied += 1
                # A pyramid reports the common Y of its four chests.
                row['height_ok'] = v[0] == 1 and all(p[1] == v[2] for p in pos)
                hits += int(row['height_ok'])
        stats.append(dict(kind=tag, starts=n, occupied=occupied, correct_y=hits,
                          loot_errors=errors, median_ms=statistics.median(timings[1:])))
        print(stats[-1])
    return cases, stats


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--app', type=Path, required=True)
    parser.add_argument('--reference', type=Path, required=True)
    parser.add_argument('--observations', type=Path, action='append', default=[],
                        help='Add FULL chunk vanilla requests and answers to the reference')
    parser.add_argument('--report', type=Path)
    parser.add_argument('--require-exact', action='store_true')
    args = parser.parse_args()
    cases, stats = verify(args.app, args.reference, args.observations)
    if args.report:
        args.report.write_text(json.dumps(dict(stats=stats, cases=cases), indent=2))
    if any(s['loot_errors'] or (args.require_exact and s['correct_y'] != s['occupied']) for s in stats):
        raise SystemExit(1)
