"""Compare 26.4 ruined portal mixed results on CPU, CUDA and vanilla.

Run with Java 25, PrismLauncher and HELIXSEED_SCANNER pointing to the scanner.
Set HELIXSEED_BASELINE_SCANNER to compare against a separate previous build.
By default the reference uses the prior hybrid algorithm in the new build.
Use --vanilla to generate fresh reference worlds as well as running the benchmark.
"""
import argparse
import json
import os
from pathlib import Path
from statistics import median
import subprocess
import tempfile
import time

os.environ["HELIXSEED_TEST_VERSION"] = "26.4"
from verify_modern_ranges import ROOT, WORKER, compare, runtime

FIRST = 51564531114733
RANGES = [("portal-height", FIRST, 64), ("portal-negative", -987654321012345, 64),
          ("portal-aquifer", 8675309, 64), ("check-ruined_portals", 0, 32), ("portal-nether", 0, 32)]


def benchmark(work, count, repeats):
    scanner = Path(os.environ.get("HELIXSEED_SCANNER", ROOT / "native/scanner_native.exe")).resolve()
    query = {"version": 1, "constraints": [{"id": "p", "structure": "ruined_portal",
             "dimension": "overworld", "mode": "strict", "within": {"anchor": "origin", "radius": 64}}],
             "performance": {"strict_surrogate": "lightspeed", "candidate_cap_mode": "none"}}
    reference = None
    baseline = os.environ.get("HELIXSEED_BASELINE_SCANNER")
    samples = {"previous" if baseline else "hybrid": [], "required": []}
    for _ in range(repeats):
        for mode, times in samples.items():
            output = work / (mode + ".txt")
            exe = Path(baseline).resolve() if mode == "previous" else scanner
            start = time.perf_counter()
            run = subprocess.run([exe, "--mc-version", "26.4", "--scan-mode", "mixed", "--query-json",
                json.dumps(query), "--start", str(FIRST), "--count", str(count), "--stream-seeds",
                "--max-print", "20", "--completeness", "exact", "--save-txt", output, "--batch-size",
                "balanced", "--output-mode", "lift64"], cwd=exe.parent.parent, capture_output=True,
                text=True, check=True, env=dict(os.environ, HELIXSEED_PORTAL_GPU="required" if mode == "previous" else mode))
            elapsed = time.perf_counter() - start
            times.append(elapsed)
            hits = sorted(map(int, output.read_text().splitlines()))
            progress = [json.loads(s[12:]) for s in run.stdout.splitlines() if s.startswith("UI_PROGRESS ")][-1]
            assert len(hits) == len(set(hits)) == progress["cpu_hits"]
            if reference is None:
                reference = hits, progress["gpu_hits"]
            assert (hits, progress["gpu_hits"]) == reference
            print(mode, count, len(hits), progress["gpu_hits"], f"{elapsed:.3f}s", flush=True)
    for mode, times in samples.items():
        seconds = median(times)
        print(mode, f"{seconds:.3f}s, {count/seconds:,.0f} seeds/s, {reference[1]/seconds:,.0f} candidates/s", flush=True)


def vanilla(work):
    cp = os.pathsep.join([str(work), runtime()])
    subprocess.run(["javac", "-proc:none", "-cp", cp, "-d", work,
                    WORKER/"src/main/resources/VanillaChest264.java", ROOT/"benchmarks/RangeOracle264.java"],
                   check=True)
    os.environ["HELIXSEED_PORTAL_GPU"] = "verify"
    overworld_logs = []
    for name, first, radius in RANGES:
        world = work/name
        world.mkdir()
        (world/"server.properties").touch()
        nether = name == "portal-nether"
        result = subprocess.run(["java", "-Xmx4g", "-cp", cp, "RangeOracle264", "ruined_portals",
            str(first), "100000", str(radius), *(["nether"] if nether else [])],
            cwd=world, stdout=subprocess.PIPE, text=True, check=True)
        if not nether:
            log = world / "range.log"
            log.write_text(result.stdout, encoding="utf-8")
            overworld_logs.append(log)
        compare(work, "ruined_portal_nether" if nether else "ruined_portal", result.stdout,
                first=first, radius=radius, exact=True)
    scanner = Path(os.environ.get("HELIXSEED_SCANNER", ROOT / "native/scanner_native.exe")).resolve()
    target = scanner.parent.parent / "GPULootSeedFinder/target"
    worker_cp = os.pathsep.join(map(str, (target/"classes", target/"GPULootSeedFinder-1.0-SNAPSHOT.jar")))
    subprocess.run(["java", "--enable-native-access=ALL-UNNAMED", "-cp", worker_cp,
                    ROOT/"benchmarks/VerifyPortalGpu264.java", *overworld_logs], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=3_000_000)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--vanilla", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        benchmark(Path(tmp), args.count, args.repeats)
        if args.vanilla:
            vanilla(Path(tmp))
