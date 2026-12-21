"""Compare GPU portal eye predictions and conservative masks with generated Java rooms."""

import argparse
import ctypes
import time

import numpy as np
from verify_profiles import ROOT, versions
from verify_generation_gpu264 import FINGERPRINT
from verify_stronghold_settings import verify_reference


def compare(worker, version, seed, rooms):
    dll = worker / f"target/classes/cuda/village26{version[3]}.dll"
    lib = ctypes.WinDLL(str(dll))
    records = np.array([(seed, x * 16, z * 16) for x, z, *_ in rooms], dtype="i8,i4,i4")
    out = np.empty((len(rooms), 4), dtype=np.int32)
    for _ in range(2):
        t = time.perf_counter()
        status = lib.helix_eyes_v1(
            ctypes.c_void_p(records.ctypes.data),
            ctypes.c_void_p(out.ctypes.data),
            len(rooms),
            1,
            FINGERPRINT,
        )
        if status:
            raise RuntimeError(f"CUDA error {status}")
        elapsed = time.perf_counter() - t
    wrong = []
    uncertain = 0
    for (x, z, frames, actual, libraries), (libs, predicted, possible, chunks) in zip(
        rooms, out
    ):
        if frames != 12 or libs != libraries or not (possible & (1 << actual)):
            raise AssertionError(
                (version, seed, x, z, frames, actual, libraries, libs, possible)
            )
        uncertain += int(possible).bit_count() > 1
        if actual != predicted:
            wrong.append((x, z, actual, int(predicted)))
    print(
        version,
        seed,
        len(rooms),
        "rooms",
        round(elapsed * 1000, 2),
        "ms",
        uncertain,
        "terrain-dependent",
        len(wrong),
        "prediction differences",
        wrong,
        flush=True,
    )
    return len(wrong)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--resources", type=Path, default=ROOT)
    parser.add_argument(
        "--versions",
        nargs="+",
        choices=versions,
        default=["26.1", "26.2", "26.3", "26.4"],
    )
    parser.add_argument("--seeds", nargs="+", type=int, default=[0, -987654321012345])
    parser.add_argument(
        "--count", type=int, default=28, choices=range(1, 129), metavar="1..128"
    )
    args = parser.parse_args()
    errors = 0
    for v in args.versions:
        for seed in args.seeds:
            rooms = verify_reference(v, seed, args.count)
            errors += compare(
                args.resources.resolve() / "GPULootSeedFinder", v, seed, rooms
            )
    if errors:
        raise SystemExit(
            f"{errors} GPU prediction differences. Use Strict to verify with vanilla."
        )
