"""Verify complete native village layouts against vanilla 26.4 game logs.

Build check_layout264.cpp with Zig C++20 and supply RangeOracle264 logs
made with -Dhelix.testLayouts=true. Compares every piece in expansion order.
"""
import argparse
import hashlib
from itertools import zip_longest
from pathlib import Path
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]
RES = ROOT / "GPULootSeedFinder/src/main/resources"
STYLES = ["village_"+s for s in ("plains", "desert", "savanna", "snowy", "taiga")]


def feature(seed, x, z):
    mul, mask = 25214903917, (1 << 48)-1
    s = (seed ^ mul) & mask
    def draw():
        nonlocal s
        s = (s*mul + 11) & mask
        return s >> 16
    def long():
        hi, lo = draw(), draw()
        return (hi<<32) + (lo - (1<<32) if lo >= 1<<31 else lo)
    return (seed ^ x*long() ^ z*long() ^ mul) & mask


def check(checker, dll, path):
    fingerprint = hashlib.sha256((RES/"portal-terrain-26.4.json.gz").read_bytes()
                                 + (RES/"village-starts-26.3.json").read_bytes()).digest()
    jobs = [" ".join(map(str, fingerprint))]
    expected = []
    lines = path.read_text().splitlines()
    for line in lines:
        if not line.startswith("LAYOUT "):
            continue
        _, seed, x, z, style, *parts = line.split()
        seed, x, z = int(seed), int(x), int(z)
        v = STYLES.index(style)
        jobs.append(f"{seed % (1<<64)} {feature(seed,x,z)} {16*x} {16*z} {v}")
        expected.append([str(seed), str(x), str(z), str(v), *parts])
    if not expected or not any(line.startswith("DONE ") and int(line.split()[-1]) == len(expected)
                               for line in lines):
        raise ValueError(f"{path} has incomplete layout data")
    begin = time.perf_counter()
    proc = subprocess.run([checker, dll], input="\n".join(jobs)+"\n", text=True, capture_output=True, check=True)
    actual = [line.split()[1:] for line in proc.stdout.splitlines()]
    assert len(actual) == len(expected)
    print(path.name, proc.stderr.strip(), f"{time.perf_counter()-begin:.3f}s")
    problems = []
    for a, b in zip(expected, actual):
        if a != b:
            k = next(i for i, (l,r) in enumerate(zip_longest(a,b)) if l!=r)
            problems.append((a[:4], k-4, a[k:k+1], b[k:k+1]))
    for issue in problems[:8]:
        print("first mismatch", issue)
    print(len(problems), "mismatched villages out of", len(expected), "with", sum(len(a)-4 for a in expected), "pieces")
    return not problems


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checker", type=Path, required=True)
    parser.add_argument("--dll", type=Path, default=ROOT/"GPULootSeedFinder/target/classes/cuda/village264.dll")
    parser.add_argument("logs", nargs="+", type=Path)
    args = parser.parse_args()
    if not all([check(args.checker.resolve(), args.dll.resolve(), log) for log in args.logs]):
        raise SystemExit(1)
