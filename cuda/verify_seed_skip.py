"""Cross-check CUDA mathematical skipping against Java Random's placement rules.

Run python cuda/verify_seed_skip.py after building gpu_filter.dll.
"""
import ctypes as c
from pathlib import Path
import random
import sys

from bench_throughput import ConstraintDesc, RegionTerm

MASK = (1 << 48) - 1
MULT = 25214903917
INVERSE = pow(MULT, -1, 1 << 48)


def position(seed, salt, bound):
    state = ((seed + salt) ^ MULT) & MASK
    offsets = []
    while len(offsets) < 2:
        state = (state * MULT + 11) & MASK
        bits = state >> 17
        if bits < (1 << 31) // bound * bound:
            offsets.append(16 * (bits % bound))
    return offsets


def check(fn, start, count, rows):
    regions = (RegionTerm * len(rows))()
    constraints = (ConstraintDesc * len(rows))()
    for i, (salt, bound, x, z, radius) in enumerate(rows):
        regions[i] = RegionTerm(0, 0, salt, bound, i, 0, 0)
        constraints[i] = ConstraintDesc(i, 1, radius**2, x, z, 1, 0, 0, 1, 0)
    output = (c.c_uint64 * count)()
    hits = c.c_uint32()
    rc = fn(start, count, regions, len(rows), constraints, len(rows), output, c.byref(hits))
    if rc:
        raise RuntimeError(f"CUDA status {rc}")
    expected = []
    for index in range(count):
        seed = (start + index) & MASK
        for salt, bound, x, z, radius in rows:
            px, pz = position(seed, salt, bound)
            if (px - x)**2 + (pz - z)**2 > radius**2:
                break
        else:
            expected.append(seed)
    actual = sorted(output[:hits.value])
    assert actual == sorted(expected), (rows, start, count, len(actual), len(expected))


def main():
    name = "gpu_filter.dll" if sys.platform == "win32" else "libgpu_filter.so"
    fn = c.CDLL(str(Path(__file__).resolve().with_name(name))).gpu_filter_multi_checked
    fn.argtypes = [c.c_uint64, c.c_uint64, c.POINTER(RegionTerm), c.c_uint32,
                   c.POINTER(ConstraintDesc), c.c_uint32, c.POINTER(c.c_uint64), c.POINTER(c.c_uint32)]
    for salt, bound in [(10387312, 26), (34222645, 25)]:
        for draw in (1, 2):
            # Invert the LCG so the requested raw draw is definitely rejected.
            state = MASK
            for _ in range(draw):
                state = (state - 11) * INVERSE & MASK
            seed = ((state ^ MULT) - salt) & MASK
            x, z = position(seed, salt, bound)
            row = (salt, bound, x, z, 1)
            check(fn, seed, 65537, [row])
            check(fn, seed - 65535, 65536, [row])
            other = (salt + 63, 51 - bound)
            check(fn, seed - 120, 65571, [row, (*other, *position(seed, *other), 1)])

    rng = random.Random(26)
    for shift in range(64):
        salt = rng.randrange(1 << 48)
        start = MASK - rng.randrange(65536)
        rows = [(salt, 25, 0, 0, 80), ((salt + shift) & MASK, 26, 0, 0, 96)]
        check(fn, start, 65536 + shift, rows[::1 if shift % 2 else -1])
    check(fn, 0, 65535, [(10387312, 26, 0, 0, 96)])
    check(fn, 17, 1000003, [(10387312, 26, 0, 0, 96), (34222645, 25, 0, 0, 80)])
    check(fn, 33, 100003, [(19, 26, 45, 81, 43), (56, 25, 0, 0, 64), (73, 26, 0, 0, 96)])
    print("CUDA seed skipping matched all reference ranges.")


if __name__ == "__main__":
    main()
