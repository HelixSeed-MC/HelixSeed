"""Check both large linked queries against the installed 26.4 game.

The Java process independently enumerates every seed in each range, then uses
Structure.generate on each candidate. Existing logs can be reused with --logs.
Run with Java 25 and the same PrismLauncher setup as verify_26_4_gpu.py.
"""
import argparse
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

os.environ["HELIXSEED_TEST_VERSION"] = "26.4"
from verify_26_3_loot import ROOT, WORKER, runtime
from verify_buildings264 import FIRST, run
from verify_boost264 import two_locations


def generate(directory, start, count, jobs):
    cp = os.pathsep.join([str(directory), runtime()])
    subprocess.run(["javac", "-proc:none", "-d", directory, "-cp", cp,
                    WORKER/"src/main/resources/VanillaChest264.java",
                    ROOT/"benchmarks/TwoLocationOracle264.java"], cwd=directory, check=True)

    def partition(i):
        low, high = i * count // jobs, (i + 1) * count // jobs
        work = directory / f"part-{i}"
        work.mkdir()
        (work / "server.properties").touch()
        log = directory / f"part-{i}.log"
        with log.open("w") as output:
            proc = subprocess.run(["java", "-Xmx2g", "-XX:ActiveProcessorCount=2", "-cp", cp,
                                   "TwoLocationOracle264", str(start + low), str(high - low)],
                                  cwd=work, stdout=output, stderr=subprocess.STDOUT)
        if proc.returncode:
            raise RuntimeError(log.read_text()[-1500:])
        return log

    with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        return list(pool.map(partition, range(jobs)))


def oracle(logs, start, count, prefix=None):
    chunks = {}
    for path in logs:
        rows, done = [], None
        for line in path.read_text().splitlines():
            if line.startswith("DUAL "):
                seed, bits = map(int, line.split()[1:])
                assert bits in (0, 2, 3)
                rows.append((seed, bits))
            # The first worker may have been assigned a larger range.
            # Only use a complete, explicitly requested progress checkpoint.
            if path == logs[0] and prefix is not None and line.startswith("PROGRESS "):
                processed, checked = map(int, line.split()[1:])
                if processed == prefix:
                    done = (start, processed, checked)
                    break
            if line.startswith("DONE "):
                done = tuple(map(int, line.split()[1:]))
        if not done:
            raise ValueError(f"Incomplete vanilla log {path}")
        first, size, checked = done
        assert first not in chunks and checked == len(rows) and size > 0
        assert all(first <= seed < first + size for seed, _ in rows)
        chunks[first] = (size, rows)
    cursor = start
    all_rows = []
    for first, (size, rows) in sorted(chunks.items()):
        assert first == cursor, (first, cursor)
        all_rows.extend(rows)
        cursor += size
    assert cursor == start + count and len(set(seed for seed, _ in all_rows)) == len(all_rows)
    return sorted(all_rows)


def verify(scanner, directory, rows, start, count):
    # Test the entire intermediate set as well as both final mixed sets.
    spec = two_locations(16)
    for row in spec["constraints"]:
        row["mode"] = "placement"
    ids = directory / "placement.txt"
    proc = subprocess.run([scanner, "--mc-version", "26.4", "--scan-mode", "placement",
                           "--query-json", json.dumps(spec), "--start", str(start), "--count", str(count),
                           "--max-print", "1", "--completeness", "exact", "--output-mode", "lift64",
                           "--save-txt", ids], cwd=scanner.parent.parent, text=True, capture_output=True)
    if proc.returncode:
        raise RuntimeError(proc.stderr[-1500:])
    result = {}
    for key, bit in (("placement", 0), ("two_chunks", 1), ("two_nearby", 2)):
        if bit:
            _, actual = run(scanner, two_locations(1 if bit == 1 else 16), start, count, directory / f"{key}.txt")
        else:
            actual = sorted(map(int, ids.read_text().split()))
        expected = [seed for seed, bits in rows if not bit or bits & bit]
        if expected != actual:
            raise AssertionError((key, len(expected), len(actual), sorted(set(expected)^set(actual))[:12]))
        result[key] = dict(matches=len(actual), sha256=hashlib.sha256(
            "".join(f"{seed}\n" for seed in expected).encode()).hexdigest())
        print(key, len(actual), "matched vanilla", result[key]["sha256"], flush=True)
    return dict(first=start, count=count, comparisons=result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scanner", type=Path, required=True)
    parser.add_argument("--count", type=int, default=500_000_000)
    parser.add_argument("--start", type=int, default=FIRST)
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--logs", nargs="+", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--prefix", type=int, help="Stop at this complete checkpoint of the first log")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        logs = args.logs or generate(work, args.start, args.count, args.jobs)
        rows = oracle(logs, args.start, args.count, args.prefix)
        result = verify(args.scanner.resolve(), work, rows, args.start, args.count)
        if args.output:
            args.output.write_text(json.dumps(result, indent=2) + "\n")
