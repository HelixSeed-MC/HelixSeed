"""Compare exact 26.4 desktop requests, or replay local vanilla reference lists.

Examples (from the repository root):
  python benchmarks/verify_consistency264.py --suite sustained --runs 5 --report sustained.json
  python benchmarks/verify_consistency264.py --suite max --runs 3 --report max.json
  python benchmarks/verify_consistency264.py --vanilla directory --generate --report vanilla.json
"""
import argparse
import json
import os
from pathlib import Path
from statistics import median
import tempfile

from verify_direct264 import FIRST, constraint
from verify_normal264 import ready, desktop
from verify_points264 import NEW, ROOT
from verify_mixed_starts264 import SETS, CASES, WIDE_CASES, OTHER_CASES, generate

OLD = ROOT / "dist-ts/26.4-full-gpu/HelixSeed-win32-x64/resources/native/scanner_native.exe"
DETAILS = ("desert_pyramid", "jungle_temple", "ocean_monument", "woodland_mansion", "pillager_outpost")
SURFACE = ("igloo", "swamp_hut", "trail_ruin", "shipwreck", "ocean_ruin", "abandoned_camp")
DIMENSIONS = ("fortress", "bastion_remnant", "nether_fossil", "nether_complex", "ruined_portal_nether", "end_city")
VANILLA = {
    "rings": (-17094263984, [("strongholds", 18, 2048, 0, 0)]),
    "dense": (52487611, [
        ("mineshafts", 100, 512, -480, 384), ("mineshafts", 48, 768, -623, 49),
        ("buried_treasures", 80, 512, 109, -251),
    ]),
    "coast": (-78532918412584, [
        ("ruined_portals", 28000, 146, 192, 176), ("ruined_portals", 23000, 124, -459, -411),
        ("ocean_ruins", 9000, 98, -310, -302), ("shipwrecks", 16000, 132, 89, 190),
        ("ocean_monuments", 17000, 128, -308, 181),
        ("buried_treasures", 21000, 48, -163, 187),
        ("igloos", 27000, 104, 173, 205), ("swamp_huts", 28000, 123, 123, 178),
        ("trail_ruins", 19000, 125, 195, 205),
    ]),
    "vanilla": (-24680135792468, [
        c for c in CASES + WIDE_CASES + OTHER_CASES
        if SETS.get(c[0], c[0]) in DETAILS + DIMENSIONS + ("mineshaft", "buried_treasure")
    ] + [
        ("desert_pyramids", 8000, 112, 159, -301), ("jungle_temples", 8000, 112, -305, 200),
        ("woodland_mansions", 12500, 128, 387, 488), ("pillager_outposts", 7500, 144, -308, 207),
        ("mineshafts", 1600, 64, -184, 80),
    ]),
    "shafts": (FIRST, [
        ("mineshafts", 85000, 64, 0, 0), ("mineshafts", 44000, 80, -1051, 1326),
        ("mineshafts", 1200000, 1, 160, -80), ("mineshafts", 7500, 195, 7419, -4555),
        ("mineshafts", 12500, 128, 203, 127), ("fortress", 14000, 96, -332, 212),
        ("bastion_remnant", 14000, 96, -332, 212), ("nether_fossils", 12000, 1, 0, 0),
    ]),
    "end": (-537889029434, [
        ("end_cities", 12500, 48, 1664, 1984), ("end_cities", 12000, 48, -1565, -2530),
        ("end_cities", 3000, 196, 3990, -1926), ("end_cities", 7500, 64, -1024, 152),
        ("end_cities", 2200, 96, 1234567, -4723341), ("end_cities", 1800, 68, 3054333, 6882118),
        ("end_cities", 150, 64, 0, 0),
    ]),
    "terrain": (6537619348531, [
        ("desert_pyramids", 300000, 96, 0, 0), ("jungle_temples", 300000, 96, 0, 0),
        ("desert_pyramids", 20000, 210, -336, -303), ("jungle_temples", 20000, 210, -336, -303),
        ("desert_pyramids", 2400, 520, 4544, -940), ("jungle_temples", 2400, 520, 4544, -940),
        ("woodland_mansions", 12000, 288, -608, 539), ("ocean_monuments", 16000, 108, -310, -308),
        ("pillager_outposts", 70000, 210, -5406, -8409),
        ("end_cities", 4400, 104, 16129, -9153), ("end_cities", 4300, 112, 18909986, 19916804),
    ]),
}


def query(*rows, loot=None):
    return dict(version=1, constraints=rows, loot_filters=loot or [], performance=dict(
        strict_surrogate="off", candidate_cap_mode="none", compiled_stage_a_mode="multi"))


def single(kind, radius=64, anchor="origin"):
    return query(constraint("s", kind, radius, anchor))


def searches(suite):
    v = constraint("v", "village", 96)
    p = constraint("p", "ruined_portal", 80)
    tight_loot = query(constraint("v", "village", 16), constraint("p", "ruined_portal", 32),
                       loot=[dict(constraint="p", structure="ruined_portal", required={"obsidian": 10, "flint_and_steel": 1})])
    if suite == "max":
        for key in (*DETAILS, "igloo"):
            yield key, 1_000_000, single(key)
        for key in ("desert_pyramid", "jungle_temple", "ruined_portal"):
            yield "pair-" + key, 10_000_000, query(v, constraint("s", key, 64))
        yield "portal-loot", 10_000_000, tight_loot
        yield "linked", 1_000_000, query(v, constraint("p", "ruined_portal", 128, "constraint:v"))
        return
    if suite == "filters":
        for key, n, count in (("desert_pyramid", 14000, 1), ("buried_treasure", 1200, 1),
                              ("desert_pyramid", 180000, 6), ("buried_treasure", 35000, 5)):
            yield f"{key}-diamond-{count}", n, query(constraint("s", key, 64),
                loot=[dict(constraint="s", structure=key, required={"diamond": count})])
        return
    if suite == "dimensions":
        for key in ("fortress", "bastion_remnant"):
            yield key, 300_000, single(key)
        for key in ("nether_complex", "ruined_portal_nether"):
            yield key, 200_000, single(key)
        yield "nether_fossil", 3000, single("nether_fossil", 1)
        yield "end_city", 1500, single("end_city", 32, "fixed:1664,1984")
        yield "mineshaft", 100_000, single("mineshaft")
        yield "stronghold", 1000, single("stronghold", 128, "fixed:1940,0")
        return
    if suite == "sustained":
        for key in (*DETAILS, *SURFACE, "village", "ruined_portal", "ancient_city", "trial_chambers"):
            yield key, 30_000_000, single(key)
        for key in ("desert_pyramid", "jungle_temple", "ruined_portal"):
            yield "pair-" + key, 300_000_000, query(v, constraint("s", key, 64))
        yield "starter", 1_000_000_000, query(v, p)
        yield "portal-loot", 1_000_000_000, tight_loot
        yield "buried_treasure", 1_000_000, single("buried_treasure")
        return
    for key in (*DETAILS, *SURFACE, "trial_chambers", "ancient_city", "village", "ruined_portal"):
        yield key + "-wide", 60_000, single(key, 512)
        yield key + "-fixed", 200_000, single(key, 128, "fixed:192,176")
    for key in DETAILS:
        yield key + "-pair", 10_000_000, query(v, constraint("s", key, 64))
        yield key + "-reversed", 10_000_000, query(constraint("s", key, 64), v)
    yield "starter", 10_000_000, query(v, p)
    yield "portal-loot", 100_000_000, tight_loot
    yield "buried_treasure", 100_000, single("buried_treasure")
    yield "buried_treasure-linked", 200_000, query(v, constraint("s", "buried_treasure", 64, "constraint:v"))


def scan(exe, worker, folder, name, first, n, spec, batch="balanced", export=True):
    options = ("--execution-mode", "max-throughput", "--compiled-stage-a-mode", "multi",
               "--gpu-pipeline", "async", "--mixed-survivor-cap", "0") if batch == "max" else ()
    stats, ids = desktop(exe, spec, first, n, folder, name, worker, batch_size=batch, export=export, extra_args=options)
    log = (folder / (name + ".log")).read_text(encoding="utf-8")
    last = next(s[12:] for s in reversed(log.splitlines()) if s.startswith("UI_PROGRESS "))
    p = json.loads(last)
    run = dict(ms=1000 * stats["seconds"], hits=stats["hits"], placements=stats["placements"],
               route=p["route_reason"], full=p["full_gpu_seeds"], fallback=p["full_gpu_fallback"],
               sha256=stats.get("sha256"))
    return run, ids


def vanilla(args, worker, folder):
    args.vanilla.mkdir(exist_ok=True, parents=True)
    records = []
    for stem, (first, tests) in VANILLA.items():
        path = args.vanilla / (stem + "-264.log")
        if args.generate:
            generate(path, first, tests)
        expected = []
        i = 0
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("HIT "):
                expected.append(int(line.split()[-1]))
            if not line.startswith("DONE "):
                continue
            _, label, placements = line.split()
            assert label == ":".join(map(str, tests[i])), label
            key, n, r, x, z = tests[i]
            name = f"{stem}-{i}"
            spec = single("stronghold" if key=="strongholds" else SETS.get(key, key), r, f"fixed:{x},{z}")
            result, ids = scan(args.scanner, worker, folder, name, first, n, spec)
            assert ids == sorted(expected), (label, sorted(set(expected)-set(ids))[:5], sorted(set(ids)-set(expected))[:5])
            records.append(dict(name=name, test=label, first=first, candidate_starts=int(placements), **result))
            print(name, label, len(ids), "matches", result["route"], flush=True)
            expected = []
            i += 1
        assert not expected and i == len(tests)
    return records


def compare(args, workers, folder):
    records = {}
    batch = "max" if args.suite == "max" else "balanced"
    export = args.suite != "sustained"
    apps = [args.old, args.scanner]
    for key, n, spec in searches(args.suite):
        if args.names and key not in args.names:
            continue
        rows = [[], []]
        for j in range(args.runs):
            values = [None, None]
            for i in (j%2, 1-j%2):
                run, ids = scan(apps[i], workers[i], folder, f"{key}-{i}-{j}",
                                args.first+j*n, n, spec, batch, export)
                values[i] = (run["placements"], run["hits"], ids)
                rows[i].append(run)
            assert values[0] == values[1], (key, j, rows)
        old, new = [median(r["ms"] for r in results) for results in rows]
        print(f"{key:30} {old:10.3f} -> {new:10.3f} ms  {old/new:7.2f}x  {n/new/1000:10.2f} M/s", flush=True)
        records[key] = dict(seeds=n, spec=spec, first=args.first, export=export, batch=batch,
                            old_ms=old, new_ms=new, speedup=old/new, samples=rows)
    assert records
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scanner", type=Path, default=NEW)
    parser.add_argument("--old", type=Path, default=OLD)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--first", type=int, default=FIRST)
    parser.add_argument("--suite", choices=["export", "max", "dimensions", "sustained", "filters"], default="export")
    parser.add_argument("--vanilla", type=Path)
    parser.add_argument("--generate", action="store_true")
    parser.add_argument("--report", type=Path)
    parser.add_argument("names", nargs="*")
    args = parser.parse_args()
    args.scanner = args.scanner.resolve()
    args.old = args.old.resolve()
    if args.generate and not args.vanilla:
        parser.error("--generate requires --vanilla")
    os.environ["HELIXSEED_TEST_VERSION"] = "26.4"
    workers = []
    try:
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            if args.vanilla:
                workers.append(ready(args.scanner)[0])
                records = vanilla(args, workers[0], folder)
            else:
                for exe in (args.old, args.scanner):
                    workers.append(ready(exe)[0])
                records = compare(args, workers, folder)
    finally:
        for w in workers:
            w.stdin.close()
            w.wait(timeout=30)
    if args.report:
        args.report.write_text(json.dumps(records, indent=2)+"\n", encoding="utf-8")
    print("PASS", len(records), "queries")


if __name__ == "__main__":
    main()
