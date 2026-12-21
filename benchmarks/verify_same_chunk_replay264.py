"""Replay same-chunk placements beyond the fully enumerated 500M range.

This is a candidate check. verify_two_locations264.py independently enumerates
the entire placement range and is the stronger test for missed placements.
"""
import argparse
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

from verify_two_locations264 import FIRST, ROOT, WORKER, run, runtime, two_locations


def replay(scanner, start, count, work, jobs):
    file = work / "placements.txt"
    spec = two_locations(1)
    for row in spec["constraints"]:
        row["mode"] = "placement"
    cmd = [scanner, "--mc-version", "26.4", "--scan-mode", "placement", "--query-json", json.dumps(spec),
           "--start", str(start), "--count", str(count), "--max-print", "1", "--completeness", "exact",
           "--output-mode", "lift64", "--save-txt", file]
    subprocess.run(cmd, cwd=scanner.parent.parent, capture_output=True, check=True)
    candidates = sorted(map(int, file.read_text().split()))
    print(len(candidates), "placement candidates", flush=True)
    cp = os.pathsep.join([str(work), runtime()])
    subprocess.run(["javac", "-proc:none", "-d", work, "-cp", cp,
                    WORKER/"src/main/resources/VanillaChest264.java", ROOT/"benchmarks/TwoLocationOracle264.java"],
                   cwd=work, check=True)

    def partition(i):
        directory = work / f"part-{i}"
        directory.mkdir()
        (directory / "server.properties").touch()
        subset = candidates[i::jobs]
        seeds = directory / "seeds.txt"
        seeds.write_text("".join(f"{seed}\n" for seed in subset))
        proc = subprocess.run(["java", "-Xmx2g", "-XX:ActiveProcessorCount=3", "-cp", cp,
                               "TwoLocationOracle264", str(start), str(count), seeds],
                              cwd=directory, capture_output=True, text=True)
        if proc.returncode:
            raise RuntimeError(proc.stderr[-1200:] + proc.stdout[-600:])
        lines = proc.stdout.splitlines()
        assert f"REPLAY {start} {count} {len(subset)}" in lines
        return [line.split() for line in lines if line.startswith("DUAL ")]

    with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        rows = [row for part in pool.map(partition, range(jobs)) for row in part]
    assert sorted(int(row[1]) for row in rows) == candidates
    expected = sorted(int(row[1]) for row in rows if int(row[2]) & 1)
    _, actual = run(scanner, two_locations(1), start, count, work/"actual.txt")
    assert expected == actual, (len(expected), len(actual), sorted(set(actual)^set(expected))[:10])
    digest = hashlib.sha256("".join(f"{seed}\n" for seed in expected).encode()).hexdigest()
    print(len(actual), "mixed matches agreed with vanilla generation")
    if start==FIRST+500_000_000 and count==500_000_000:
        first_half=Path(__file__).parent/"26.4-hour/two_chunks-seeds.txt"
        if first_half.is_file():
            first_ids=list(map(int,first_half.read_text().split()))
            print("Combined:",len(first_ids)+len(actual),flush=True)
            return dict(first=start,count=count,placement_candidates=len(rows),matches=len(actual),
                        sha256=digest,combined_sha256=hashlib.sha256("".join(
                            f"{seed}\n" for seed in first_ids+actual).encode()).hexdigest())
    return dict(first=start, count=count, placement_candidates=len(rows), matches=len(actual), sha256=digest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scanner", type=Path, required=True)
    parser.add_argument("--start", type=int, default=FIRST + 500_000_000)
    parser.add_argument("--count", type=int, default=500_000_000)
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        result = replay(args.scanner.resolve(), args.start, args.count, Path(tmp), args.jobs)
        if args.output:
            args.output.write_text(json.dumps(result, indent=2) + "\n")
