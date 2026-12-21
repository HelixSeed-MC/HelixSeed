"""Check exported seed text, including signs, raw labels and dense batches."""
import argparse
import hashlib
import json
from pathlib import Path
import statistics
import subprocess
import tempfile
import time

from verify_buildings264 import FIRST, query
from verify_direct264 import constraint


def run(exe, path, mode, form, first, count, radius):
    c = constraint("v", "village", radius)
    c["mode"] = mode
    args = [exe, "--mc-version", "26.4", "--scan-mode", mode, "--query-json", json.dumps(query([c])),
            "--start", str(first), "--count", str(count), "--completeness", "exact", "--max-print", "1",
            "--output-mode", form, "--save-txt", path, "--batch-size", "balanced"]
    begin = time.perf_counter()
    proc = subprocess.run(args, cwd=exe.parent.parent, capture_output=True, text=True, timeout=300)
    elapsed = time.perf_counter() - begin
    if proc.returncode:
        raise RuntimeError(proc.stderr[-1000:])
    last = [json.loads(s[12:]) for s in proc.stdout.splitlines() if s.startswith("UI_PROGRESS ")][-1]
    assert last["done"] and last["lossless_ok"] and last["processed"] == count
    return elapsed, last["cpu_hits"]


def verify(args, work):
    builds = [args.baseline.resolve(), args.scanner.resolve()]
    path = work / "seeds.txt"
    for mode in ("mixed", "placement"):
        for form in ("raw", "lift64", "both"):
            for start in (FIRST, -987654321012345, (1 << 48)-(65537 if mode=="mixed" else 1024)):
                ref = None
                for exe in builds:
                    _, n = run(exe, path, mode, form, start, 65537, 96)
                    rows = sorted(path.read_bytes().splitlines(keepends=True))
                    assert len(rows) == n > 0, (len(rows), n, start, form, mode)
                    if ref is None:
                        ref = rows
                    if rows != ref:
                        raise AssertionError((mode, form, start, sorted(set(rows) ^ set(ref))[:4]))
            print(mode, form, "all outputs matched", flush=True)
    if not args.dense:
        return
    times = [[], []]
    digests = []
    for i in range(args.repeats):
        for j in ([1, 0] if i % 2 else [0, 1]):
            seconds, n = run(builds[j], path, "placement", "lift64", FIRST, args.dense, 320)
            times[j].append(seconds)
            # Check every ID and duplicate independently of GPU lane order.
            # Equal-width positive IDs sort numerically as bytes.
            lines = path.read_bytes().splitlines()
            if len(str(FIRST)) == len(str(FIRST + args.dense)):
                lines.sort()
            else:
                lines.sort(key=int)
            assert n == len(lines) and n == len(set(lines))
            digests.append(hashlib.sha256(b"\n".join(lines) + b"\n").hexdigest())
            del lines
            assert digests[-1] == digests[0]
            print(j, seconds, n, flush=True)
    old, new = map(statistics.median, times)
    result = dict(count=args.dense, first=FIRST, matches=n, sha256=digests[0], radius=320,
                  seconds=dict(baseline=times[0], scanner=times[1]), speedup=old/new)
    print("Placement export", f"{args.dense / old:,.0f} -> {args.dense / new:,.0f} seeds/s, {old/new:.2f}x")
    if args.output:
        args.output.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scanner", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--dense", type=int)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--output", type=Path)
    with tempfile.TemporaryDirectory() as work:
        verify(parser.parse_args(), Path(work))
