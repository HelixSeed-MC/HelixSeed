"""Time complete exact 26.4 scans and compare every saved seed, including duplicates.

Pass the previous release as --baseline and the candidate as --scanner.
--oracle accepts a RangeOracle264 village log with -Dhelix.testLayouts=true
for the same start/radius and at least the requested count. Each run starts
a fresh scanner and writes a new output file. This is intentionally slower
than reports based only on the GPU's internal counter.
"""
import argparse
import hashlib
import json
from pathlib import Path
import statistics
import subprocess
import tempfile
import time

FIRST = 51564531114733
SMITHS = ["village_toolsmith", "village_weaponsmith"]


def village(settings, radius=64):
    return dict(id="v1", structure="village", dimension="overworld", mode="mixed",
                within=dict(anchor="origin", radius=radius), structure_settings=settings)


def query(rows):
    return dict(version=1, constraints=rows, performance=dict(
        strict_surrogate="off", candidate_cap_mode="none", compiled_stage_a_mode="multi"))


def run(exe, spec, first, count, path, *, telemetry=None):
    args = [exe, "--mc-version", "26.4", "--scan-mode", "mixed", "--query-json", json.dumps(spec),
            "--start", str(first), "--count", str(count), "--max-print", "1",
            "--completeness", "exact", "--batch-size", "balanced", "--output-mode", "lift64",
            "--save-txt", path]
    begin = time.perf_counter()
    proc = subprocess.run(args, cwd=exe.parent.parent, capture_output=True, text=True, timeout=3600)
    elapsed = time.perf_counter() - begin
    if proc.returncode:
        raise RuntimeError(proc.stderr[-2000:])
    last = [json.loads(line.split(" ", 1)[1]) for line in proc.stdout.splitlines()
            if line.startswith("UI_PROGRESS ")][-1]
    assert last["done"] and last["processed"] == count and last["physical_seeds_checked"] == count
    assert last["lossless_ok"] and last["placement_sample_stride"] == 1
    assert not any(last[k] for k in ("dropped_survivors", "queue_drops", "output_cap_drops",
                                     "adaptive_drops", "survivor_cap_drops", "candidate_cap_prunes"))
    hits = sorted(map(int, path.read_text().split()))
    assert len(hits) == last["cpu_hits"]
    if telemetry is not None:
        telemetry.update(last)
    return elapsed, hits


def verify(args, tmp):
    first, count = args.start, args.count
    settings = dict(buildings=SMITHS)
    if args.abandoned:
        settings["state"] = ["abandoned"]
    spec = query([village(settings)])
    reference = None
    if args.oracle:
        lines = args.oracle.read_text().splitlines()
        layouts = [s.split() for s in lines if s.startswith("LAYOUT ")]
        assert any(s.startswith("DONE ") and int(s.split()[2]) == len(layouts) for s in lines)
        reference = sorted(int(r[1]) for r in layouts if first <= int(r[1]) < first + count
                           and (not args.abandoned or "/zombie/" in r[5])
                           and any("tool_smith" in p or "weaponsmith" in p or "weapon_smith" in p for p in r[5:]))
    samples = {"baseline": [], "scanner": []}
    builds = [("baseline", args.baseline), ("scanner", args.scanner)]
    for i in range(args.repeats):
        for label, exe in builds[::1 if i % 2 == 0 else -1]:
            elapsed, hits = run(exe.resolve(), spec, first, count, tmp / f"{label}-{i}.txt")
            if reference is None:
                reference = hits
            if hits != reference:
                raise AssertionError((label, len(hits), len(reference), sorted(set(hits)^set(reference))[:12]))
            samples[label].append(elapsed)
            print(label, f"{elapsed:.4f}s, {count/elapsed:,.0f} seeds/s, {len(hits)} matches", flush=True)
    digest = hashlib.sha256("".join(f"{seed}\n" for seed in reference).encode()).hexdigest()
    print("SHA256 of sorted decimal IDs with LF:", digest)
    print("Median gain", round(statistics.median(samples["baseline"]) / statistics.median(samples["scanner"]), 2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scanner", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--oracle", type=Path)
    parser.add_argument("--count", type=int, default=20_000)
    parser.add_argument("--start", type=int, default=FIRST)
    parser.add_argument("--abandoned", action="store_true")
    parser.add_argument("--repeats", type=int, default=3)
    with tempfile.TemporaryDirectory() as work:
        verify(parser.parse_args(), Path(work))
