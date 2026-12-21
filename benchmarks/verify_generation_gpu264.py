"""Differential checks for the packaged Windows CUDA generation worker.

Run on a CUDA machine with NumPy. Neither worker caches seed results.
"""
import argparse
import ctypes as c
import hashlib
from pathlib import Path

import numpy as np


ROOT = Path(__file__).resolve().parents[1]
RESOURCES = ROOT / "GPULootSeedFinder/src/main/resources"
FINGERPRINT = hashlib.sha256(
    (RESOURCES / "portal-terrain-26.4.json.gz").read_bytes()
    + (RESOURCES / "village-starts-26.3.json").read_bytes()
).digest()


def worker(release):
    base = ROOT / f"dist-ts/{release}/HelixSeed-win32-x64/resources"
    return c.WinDLL(str(base / "GPULootSeedFinder/target/classes/cuda/village264.dll"))


def evaluate(fn, records, width=1):
    assert records.flags.c_contiguous
    result = np.empty((len(records), width), np.int32)
    status = fn(c.c_void_p(records.ctypes.data), c.c_void_p(result.ctypes.data),
                len(records), FINGERPRINT)
    assert status == 0, status
    return result.ravel()


def positions(rng, n, radius):
    records = np.empty(n, dtype=[("seed", "<u8"), ("x", "<i4"), ("z", "<i4")])
    records["seed"] = rng.integers(0, 1 << 64, n, dtype=np.uint64)
    for axis in ("x", "z"):
        records[axis] = 16 * rng.integers(-radius, radius, n, dtype=np.int32)
    return records


def monument(old, new, rng):
    n = 4096
    for radius in (4, 256, 1874970):
        points = positions(rng, n, radius)
        actual = evaluate(new.helix_monument_264_v1, points, 15).reshape(n, 15)
        # Reconstruct the complete 15 by 15 quart footprint independently.
        rows = np.zeros((n, 15, 15, 11), np.int64)
        rows[:, :, :, 0] = points["seed"][:, None, None]
        rows[:, :, :, 1] = points["x"][:, None, None] + np.arange(-20, 37, 4)[None, None, :]
        rows[:, :, :, 2] = points["z"][:, None, None] + np.arange(-20, 37, 4)[None, :, None]
        rows[:, :, :, 3] = 4
        expected = evaluate(old.helix_starts_264_v1, rows.reshape(-1, 11)).reshape(n, 225)

        def combine(a):
            # A rejected quart overrides any unresolved climate ties.
            return np.where((a == 0).any(1), 0, a.min(1))

        np.testing.assert_array_equal(combine(actual), combine(expected))
    print("Monument footprints matched", 3*n, flush=True)


def corners(old, new, rng):
    n = 131072
    for radius in (5, 1874970):
        columns = positions(rng, n, radius)
        rows = np.zeros((n, 11), np.int64)
        rows[:, 0] = columns["seed"]
        for i, axis in enumerate(("x", "z"), 1):
            columns[axis] += rng.integers(0, 16, n, dtype=np.int32)
            rows[:, i] = columns[axis]
        rows[:, 3] = 131072
        proved = evaluate(new.helix_starts_264_v1, rows)
        exact = evaluate(old.helix_surface_264_v1, columns)
        assert np.all((proved == 0) | (proved == 1))
        assert np.all(exact[proved == 1] >= 64)
    print("Corner lower bounds checked", 2*n, flush=True)


def climate(old, new, rng):
    n = 65536
    offsets = {1: -27, 2: -36, 8192: 71, 16: 1, 32768: 1, 16384: -14}
    total = 0
    for bit in range(16):
        for radius in (128, 30000000, 20000):
            rows = np.zeros((n, 11), np.int64)
            rows[:, 0] = rng.integers(-(1 << 63), 1 << 63, n, dtype=np.int64)
            rows[:, 1:3] = rng.integers(-radius, radius, (n, 2))
            rows[:, 3] = 1 << bit
            rows[:, 4] = offsets.get(1 << bit, 0)
            expected = evaluate(old.helix_starts_264_v1, rows)
            actual = evaluate(new.helix_starts_264_v1, rows)
            np.testing.assert_array_equal(expected, actual)
            total += n
    # Mixed tags in one dispatch, including partial warps and batch tails.
    for size in (1, 7, 8, 9, 32767, 32769, 65535):
        batch = rows[:size]
        batch[:, 3] = 1 << rng.integers(0, 16, size)
        batch[:, 4] = [offsets.get(t, 0) for t in batch[:, 3]]
        np.testing.assert_array_equal(evaluate(old.helix_starts_264_v1, batch),
                                      evaluate(new.helix_starts_264_v1, batch))
        total += size
    print("Start checks matched", total, flush=True)


def compare_presence(old, new, rng):
    """Include far coordinates, nonuniform starts and partial CUDA batches."""
    for radius in (5, 2000, 1874970):
        points = positions(rng, 262147, radius)
        out = []
        for dll in (old, new):
            masks = np.empty(len(points), np.int32)
            status = dll.helix_presence_264_v1(c.c_void_p(points.ctypes.data), c.c_void_p(masks.ctypes.data),
                                               len(points), 0, FINGERPRINT)
            assert status == 0
            assert np.all((masks == -2) | (masks >= 256))
            out.append(masks >= 256)
        np.testing.assert_array_equal(*out)
        print("Portal presence matched", len(points), "radius", radius, flush=True)


def compare_grids(old, new, rng):
    class Region(c.Structure):
        _fields_ = [("salt", c.c_uint64), ("x", c.c_int32), ("z", c.c_int32),
                    ("bound", c.c_uint32), ("tag", c.c_int32)]

    total = 0
    for tag in (32, 64, 512, 1024, 2048, 16384):
        for count, x, z in ((1023, 0, 0), (1024, 0, 0), (65539, -512, -128),
                            (65537, -29998912, 29998000), (65536, 16, -32)):
            seeds = rng.integers(0, 1 << 64, count, dtype=np.uint64)
            region = Region(34514464309, x, z, 27, tag)
            out = []
            for dll in (old, new):
                masks = np.empty(count, np.int32)
                status = dll.helix_region_264_v1(c.c_void_p(seeds.ctypes.data), c.c_void_p(masks.ctypes.data),
                                                 count, 0, c.byref(region), FINGERPRINT)
                assert status == 0
                out.append(masks)
            np.testing.assert_array_equal(*out)
            total += count
    print("Projected regions matched", total, flush=True)


def compare_details(old, new, rng):
    # Compare compact device decisions to the original independent climate,
    # full column and monument footprint evaluators, including decision ties.
    for radius in (64, 1874970):
        points = positions(rng, 65539, radius)
        rows = np.zeros((len(points), 11), np.int64)
        rows[:, 0] = points["seed"]
        rows[:, 1] = points["x"] + 8
        rows[:, 2] = points["z"] + 8
        for tag in (128, 256, 4096):
            actual = np.empty(len(points), np.int32)
            status = new.helix_details_264_v1(c.c_void_p(points.ctypes.data), c.c_void_p(actual.ctypes.data),
                                              len(points), tag, FINGERPRINT)
            assert status == 0
            rows[:, 3] = tag
            expected = evaluate(old.helix_starts_264_v1, rows)
            possible = expected == 1
            if tag == 4096:
                boundaries = evaluate(old.helix_monument_264_v1, points[possible], 15).reshape(-1, 15)
                expected[possible] = np.where((boundaries == 0).any(1), 0, boundaries.min(1))
            else:
                samples = np.repeat(points[possible, None], 4, axis=1)
                samples["x"] += np.array([0, 0, 1, 1], np.int32) * (21 if tag == 128 else 12)
                samples["z"] += np.array([0, 1, 0, 1], np.int32) * (21 if tag == 128 else 15)
                heights = evaluate(old.helix_surface_264_v1, samples.ravel()).reshape(-1, 4)
                expected[possible] = heights.min(1) >= 64
            np.testing.assert_array_equal(expected, actual)
            print("Projected details matched", tag, len(actual), int(possible.sum()), "after climate", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--old", default="26.4-terminal")
    parser.add_argument("--new", default="26.4-general")
    parser.add_argument("--extended", action="store_true", help="Compare 26.4-full-gpu with the new generation worker")
    parser.add_argument("--dll", type=Path, help="Override the new packaged worker path")
    args = parser.parse_args()
    old = worker(args.old)
    new = c.WinDLL(str(args.dll.resolve())) if args.dll else worker(args.new)
    generator = np.random.default_rng(515645)
    climate(old, new, generator)
    monument(old, new, generator)
    corners(old, new, generator)
    if args.extended:
        compare_presence(old, new, generator)
        compare_grids(old, new, generator)
        compare_details(old, new, generator)
