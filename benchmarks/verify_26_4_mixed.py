"""Benchmark exact 26.4 village scans and replay climate boundaries in vanilla.

Requires the same Java 25, PrismLauncher and CUDA setup as verify_modern_ranges.
Set HELIXSEED_SCANNER to test a specific build.
"""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

os.environ["HELIXSEED_TEST_VERSION"] = "26.4"
from verify_26_3_loot import ROOT, WORKER, runtime

# Climate boundary regressions plus a dripstone cave with water at Y=62.
BOUNDARIES = [
    51564531153916,
    51564531119469, 51564531228806, 51564531332099,
    51564531427491, 51564531463414, 51564531755339,
    51564531791758, 51564532208300, 51564532350525,
    51564532362126, 51564532595242, 51564532640817,
    51564532687552, 51564532699697, 51564532743700,
    51564532969317, 51564533501563, 51564533642155,
    51564533655589, 51564533931529, 51564534026019,
]
COUNT = int(os.environ.get("HELIXSEED_BENCH_COUNT", "3000000"))
CANDIDATES = {3_000_000: 75427, 10_000_000: 251394}[COUNT]


def benchmark(work, timings=None):
    scanner = Path(os.environ.get("HELIXSEED_SCANNER", ROOT / "native/scanner_native.exe")).resolve()
    query = {"version": 1, "constraints": [{"id": "v1", "structure": "village",
             "dimension": "overworld", "mode": "strict", "within": {"anchor": "origin", "radius": 64}}],
             "performance": {"strict_surrogate": "lightspeed", "candidate_cap_mode": "none"}}
    output = work / "seeds.txt"
    start = time.perf_counter()
    run = subprocess.run([scanner, "--mc-version", "26.4", "--scan-mode", "mixed", "--query-json",
                          json.dumps(query), "--start", "51564531114733", "--count", str(COUNT),
                          "--max-print", "20", "--stream-seeds", "--save-txt", output, "--completeness",
                          "exact", "--batch-size", "balanced", "--output-mode", "lift64"],
                         cwd=scanner.parent.parent, capture_output=True, text=True, check=True)
    elapsed = time.perf_counter() - start
    if timings is not None:
        timings.append(elapsed)
    progress = [json.loads(line[12:]) for line in run.stdout.splitlines() if line.startswith("UI_PROGRESS ")][-1]
    matches = set(map(int, output.read_text().splitlines()))
    assert progress["gpu_hits"] == CANDIDATES and progress["cpu_hits"] == len(matches)
    print(f"{elapsed:.3f}s, {COUNT/elapsed:,.0f} seeds/s, {CANDIDATES/elapsed:,.0f} candidates/s, {len(matches)} villages")
    return matches


def replay(work, matches):
    cp = os.pathsep.join([str(work), runtime()])
    subprocess.run(["javac", "-proc:none", "-cp", cp, "-d", work,
                    WORKER / "src/main/resources/VanillaChest264.java",
                    ROOT / "benchmarks/RangeOracle264.java"], check=True)
    (work / "server.properties").touch()
    oracle = subprocess.run(["java", "-Xmx4g", "-cp", cp, "RangeOracle264", "villages", "0",
                             str(len(BOUNDARIES)), "64", "replay", *map(str, BOUNDARIES)],
                            cwd=work, stdout=subprocess.PIPE, text=True, check=True)
    cases = [line.split() for line in oracle.stdout.splitlines() if line.startswith("CASE ")]
    assert {int(row[1]) for row in cases} == set(BOUNDARIES)
    expected = {int(row[1]) for row in cases if row[-1] != "-"}
    assert matches.intersection(BOUNDARIES) == expected
    print(f"All {len(cases)} climate boundary cases matched vanilla")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        replay(work, benchmark(work))
