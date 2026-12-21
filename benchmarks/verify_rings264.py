"""Compare every relocated chunk, including all eight stronghold rings, with Minecraft."""
import argparse
import ctypes as c
import hashlib
import math
from pathlib import Path
import struct
import time

ROOT = Path(__file__).resolve().parents[1]
RES = ROOT / "GPULootSeedFinder/src/main/resources"
DLL = ROOT / "GPULootSeedFinder/target/classes/cuda/village264.dll"


def nominal(seed):
    # Recreate the inputs to the device from the world seed. The expected
    # outputs below come directly from getRingPositionsFor in the game.
    state = seed ^ 0x5deece66d

    def bits(n):
        nonlocal state
        state = (state * 0x5deece66d + 11) & ((1 << 48) - 1)
        return state >> (48 - n)

    def uniform():
        return ((bits(26) << 27) + bits(27)) / 2**53

    angle = math.tau * uniform()
    spread, ring, index = 3, 0, 0
    for i in range(128):
        r = 128 + ring * 192 + (uniform() - 0.5) * 80
        x = math.floor(math.cos(angle) * r + 0.5) * 16
        z = math.floor(math.sin(angle) * r + 0.5) * 16
        fork = (bits(32) << 32) + c.c_int32(bits(32)).value
        yield struct.pack("<qQii", seed, fork % 2**64, x, z)
        angle += math.tau / spread
        index += 1
        if index == spread:
            ring += 1
            index = 0
            spread = min(spread + 2 * spread // (ring + 1), 128 - i)
            angle += uniform() * math.tau


def verify(reference, dll):
    rows = {}
    for line in reference.read_text(encoding="utf-8").splitlines():
        if line.startswith("RING "):
            _, seed, x, z = line.split()
            rows.setdefault(int(seed), []).append((int(x), int(z)))
    assert rows and all(len(points) == 128 for points in rows.values())
    original = b"".join(p for seed in rows for p in nominal(seed))
    expected = [p for points in rows.values() for p in points]
    size = len(expected)
    output = (c.c_int32 * (2 * size))()
    fingerprint = hashlib.sha256((RES/"portal-terrain-26.4.json.gz").read_bytes()
                                 + (RES/"village-starts-26.3.json").read_bytes()).digest()
    fn = c.CDLL(str(dll.resolve())).helix_rings_264_v1
    fn.argtypes = [c.c_char_p, c.POINTER(c.c_int32), c.c_int, c.c_char_p]
    assert fn(original, output, size, fingerprint) == 0
    t = time.perf_counter()
    assert fn(original, output, size, fingerprint) == 0
    elapsed = time.perf_counter() - t
    actual = list(zip(output[::2], output[1::2]))
    mismatch = [(list(rows)[i // 128], i % 128, a, b)
                for i, (a, b) in enumerate(zip(expected, actual)) if a != b]
    assert not mismatch, (len(mismatch), mismatch[:8])
    print(f"PASS {size:,} stronghold positions in {len(rows)} worlds, {1000*elapsed:.2f} ms")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("reference", type=Path, help="rings-264.log from verify_consistency264.py --generate")
    parser.add_argument("--dll", type=Path, default=DLL)
    args = parser.parse_args()
    verify(args.reference, args.dll)
