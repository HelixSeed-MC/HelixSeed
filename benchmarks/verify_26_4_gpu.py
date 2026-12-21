"""Compare climate-only and terrain CUDA paths, then replay boundaries in Minecraft.

Run python benchmarks/verify_26_4_gpu.py with Java 25 and the PrismLauncher
26.4 libraries. HELIXSEED_BENCH_COUNT accepts 3000000 (default) or 10000000.
"""
import os
from pathlib import Path
from statistics import median
import tempfile

from verify_26_4_mixed import benchmark, replay, COUNT, CANDIDATES


def check(work):
    timings = {"climate": [], "required": []}
    expected = None
    for _ in range(3):
        for mode, samples in timings.items():
            os.environ["HELIXSEED_VILLAGE_GPU"] = mode
            print(mode, end=" ", flush=True)
            actual = benchmark(work, samples)
            if expected is None:
                expected = actual
            assert actual == expected, (expected - actual, actual - expected)
    for mode, samples in timings.items():
        seconds = median(samples)
        print(mode, f"median {seconds:.3f}s, {COUNT/seconds:,.0f} seeds/s, {CANDIDATES/seconds:,.0f} candidates/s")
    print("Checking CPU-only validation")
    os.environ["HELIXSEED_VILLAGE_GPU"] = "off"
    cpu = benchmark(work)
    assert cpu == expected
    print("Checking every variant mask and confirmed height on both processors")
    os.environ["HELIXSEED_VILLAGE_GPU"] = "verify"
    verified = benchmark(work)
    assert verified == expected
    replay(work, verified)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        check(Path(tmp))
