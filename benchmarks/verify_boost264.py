"""Interleave complete pre-change and candidate scans. Verify all IDs on every run."""
import argparse
import hashlib
import json
from pathlib import Path
import statistics
import tempfile

from verify_buildings264 import FIRST, SMITHS, query, run
from verify_direct264 import constraint

def village(radius=64, **settings):
    return constraint("v1", "village", radius, **settings)


def portal(radius=64, anchor="origin"):
    return constraint("c2", "ruined_portal", radius, anchor)


def with_loot(rows, key, required):
    spec = query(rows)
    spec["loot_filters"] = [dict(constraint=key, structure="auto", required=required)]
    return spec


def two_locations(radius):
    return query([village(464), portal(radius, "constraint:v1"),
                  constraint("v2", "village", 464, "fixed:2048,2048"),
                  constraint("p2", "ruined_portal", radius, "constraint:v2")])


CASES = {
    "village": (50_000_000, query([village()])),
    "portal": (10_000_000, query([portal()])),
    "both": (500_000_000, query([village(), portal()])),
    "starter": (100_000_000, query([village(96), portal(80)])),
    "abandoned": (200_000_000, query([village(state=["abandoned"])])),
    "nearby": (50_000_000, query([village(), portal(80, "constraint:v1")])),
    "linked": (50_000_000, query([village(464), portal(16, "constraint:v1")])),
    "same_chunk": (50_000_000, query([village(464), portal(1, "constraint:v1")])),
    "linked_abandoned": (200_000_000, query([village(464, state=["abandoned"]),
                                               portal(1, "constraint:v1")])),
    "obsidian": (20_000_000, with_loot([portal(128)], "c2", {"obsidian": 5})),
    "smith": (200_000, query([village(buildings=SMITHS)])),
    "zombie_smith": (1_000_000, query([village(state=["abandoned"], buildings=SMITHS)])),
    "diamond": (10_000, with_loot([village()], "v1", {"diamond": 1})),
    "two_chunks": (500_000_000, two_locations(1)),
    "two_nearby": (500_000_000, two_locations(16)),
    "chain": (50_000_000, query([village(464), portal(16, "constraint:v1"),
                     constraint("v2", "village", 320, "constraint:c2", state=["abandoned"])])),
    "starter_loot": (500_000_000, with_loot([village(), portal()], "c2",
                                              {"obsidian": 10, "flint_and_steel": 1})),
    "treasure": (10_000, with_loot([constraint("p", "buried_treasure", 16)], "p",
                                    {"heart_of_the_sea": 1})),
    "pyramid": (5_000, with_loot([constraint("p", "desert_pyramid", 16)], "p", {"diamond": 1})),
    "wreck": (5_000, with_loot([constraint("p", "shipwreck", 16)], "p", {"diamond": 1})),
}


def benchmark(name, args, tmp):
    default, spec = CASES[name]
    n = args.count or default
    ref = None
    survivors = {}
    samples = {"baseline": [], "scanner": []}
    builds = [("baseline", args.baseline.resolve()), ("scanner", args.scanner.resolve())]
    for i in range(args.repeats):
        for label, exe in builds[::1 if i%2 == 0 else -1]:
            progress = {}
            elapsed, hits = run(exe, spec, args.start, n, tmp / f"{name}-{label}-{i}.txt", telemetry=progress)
            assert survivors.setdefault(label, progress["gpu_hits"]) == progress["gpu_hits"]
            if ref is None:
                ref = hits
            if hits != ref:
                raise AssertionError((name, label, len(ref), len(hits), sorted(set(hits)^set(ref))[:12]))
            samples[label].append(elapsed)
            print(name, label, f"{elapsed:.4f}s, {n/elapsed:,.0f} seeds/s, {len(hits)} matches", flush=True)
    before, after = [statistics.median(samples[key]) for key in ("baseline", "scanner")]
    print(name, "median", f"{n/before:,.0f} -> {n/after:,.0f} seeds/s, {before/after:.2f}x", flush=True)
    digest = hashlib.sha256("".join(f"{seed}\n" for seed in ref).encode()).hexdigest()
    return dict(case=name, first=args.start, count=n, query=spec, seconds=samples,
                gpu_hits=survivors, matches=len(ref), sha256=digest, speedup=before/after)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scanner", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--count", type=int)
    parser.add_argument("--start", type=int, default=FIRST)
    parser.add_argument("--cases", nargs="+", choices=CASES, default=list(CASES)[:7]+["obsidian"])
    parser.add_argument("--output", type=Path, help="Record elapsed times and a hash of the sorted seed IDs")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        results = []
        for name in args.cases:
            results.append(benchmark(name, args, Path(work)))
            if args.output:
                args.output.write_text(json.dumps(results, indent=2)+"\n", encoding="utf-8")
