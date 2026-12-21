"""26.4 mixed-mode differential test and wall-clock benchmark.

Run python benchmarks/verify_direct264.py --scanner <exe> [--baseline <old exe>]
Add --bench for three timed runs per case. Without --baseline the reference
is the same executable with HELIXSEED_DISABLE_DIRECT set for the child.
"""
import argparse
import json
import os
from pathlib import Path
import statistics
import subprocess
import tempfile
import time


def constraint(key, structure, radius, anchor="origin", **settings):
    row = dict(id=key, structure=structure, mode="mixed",
               within=dict(anchor=anchor, radius=radius))
    if settings:
        row["structure_settings"] = settings
    return row


FIRST = 51564531114733
VILLAGE = constraint("v1", "village", 96)
PORTAL = constraint("c2", "ruined_portal", 80)
CASES = [
    ("village", [VILLAGE], 10_000_000),
    ("starter", [VILLAGE, PORTAL], 100_000_000),
    ("portal", [PORTAL], 5_000_000),
    ("abandoned", [constraint("v1", "village", 96, state=["abandoned"])], 10_000_000),
    ("linked", [VILLAGE, constraint("c2", "ruined_portal", 240, "constraint:v1")], 10_000_000),
]


def scan(exe, rows, count, start, reference=False, output=None):
    query = dict(version=1, constraints=rows, performance=dict(strict_surrogate="off",
                 candidate_cap_mode="none", compiled_stage_a_mode="multi"))
    env = os.environ.copy()
    for key in ["HELIXSEED_DISABLE_DIRECT", "HELIXSEED_VILLAGE_GPU", "HELIXSEED_PORTAL_GPU"]:
        env.pop(key, None)
    if reference:
        env["HELIXSEED_DISABLE_DIRECT"] = "1"
    command = [exe, "--mc-version", "26.4", "--scan-mode", "mixed", "--query-json",
               json.dumps(query), "--start", str(start), "--count", str(count),
               "--max-print", "1", "--completeness", "exact", "--batch-size",
               "balanced", "--output-mode", "lift64"]
    if output:
        command.extend(["--save-txt", output])
    begin = time.perf_counter()
    result = subprocess.run(command, cwd=exe.parent.parent, capture_output=True,
                            text=True, timeout=300, env=env)
    elapsed = time.perf_counter() - begin
    if result.returncode:
        raise RuntimeError(result.stderr)
    if not reference and "native CUDA 26.4" not in result.stdout:
        raise RuntimeError("The direct path was not selected")
    if output:
        return sorted(map(int, output.read_text().splitlines()))
    return count / elapsed


def verify(scanner, baseline, directory):
    tests = [(key, rows, FIRST) for key, rows, _ in CASES]
    tests.extend([
        ("negative", [constraint("v1", "village", 90, "fixed:-800,256")], FIRST),
        ("portal-negative", [constraint("p", "ruined_portal", 90, "fixed:-384,-368")], FIRST),
        ("high", [VILLAGE], FIRST + (32769 << 48)),
        ("styles", [constraint("v1", "village", 96, style=["desert", "savanna", "taiga"])], FIRST),
        ("combined", [constraint("v1", "village", 96, style=["desert", "plains", "taiga"],
                                 state=["abandoned"])], FIRST),
    ])
    for key, rows, start in tests:
        expected = scan(baseline, rows, 1_000_000, start, True, directory / (key + "-reference.txt"))
        actual = scan(scanner, rows, 1_000_000, start, False, directory / (key + "-direct.txt"))
        if expected != actual:
            raise AssertionError((key, len(expected), len(actual), sorted(set(expected) ^ set(actual))[:12]))
        print(key, len(actual), "seed IDs matched", flush=True)


def bench(scanner, baseline):
    for name, rows, count in CASES:
        samples = {True: [], False: []}
        for rep in range(3):
            for reference in ([False, True] if rep == 1 else [True, False]):
                samples[reference].append(scan(baseline if reference else scanner,
                                               rows, count, FIRST, reference))
        old, new = (statistics.median(samples[key]) for key in (True, False))
        print(f"{name} {count:,} seeds  {old:,.0f} -> {new:,.0f} seeds/s  {new/old:.2f}x", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scanner", type=Path, default=Path(__file__).resolve().parents[1] / "native/scanner_native.exe")
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--bench", action="store_true")
    args = parser.parse_args()
    scanner = args.scanner.resolve()
    baseline = (args.baseline or args.scanner).resolve()
    with tempfile.TemporaryDirectory() as tmp:
        verify(scanner, baseline, Path(tmp))
    if args.bench:
        bench(scanner, baseline)
