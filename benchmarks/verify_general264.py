"""Exercise consecutive desktop scans, including changes of plan and mode."""
import argparse
from pathlib import Path
from statistics import median
import tempfile
import json

from verify_direct264 import FIRST, constraint
from verify_normal264 import ready, desktop
from verify_points264 import ROOT, NEW, cases


def queries():
    points = cases()
    for key in ("default", "desert_pyramid", "starter", "abandoned", "linked",
                "shipwreck", "place_link", "place_pair", "vheight", "cave",
                "trial_chambers", "jungle_temple", "ancient_city", "igloo", "route",
                "buried_treasure", "village", "portal", "short", "long",
                "woodland_mansion", "ocean_monument", "ocean_ruin", "abandoned_camp",
                "swamp_hut", "trail_ruin", "wide_village", "wide_ship", "wide_city", "wide_monument",
                "negative_pair", "dual", "wide_then_rare", "rare_then_wide"):
        if key in points:
            count, spec = points[key]
        else:
            count = 1_000_000
            spec = dict(points["starter"][1])
            if key == "default":
                spec["constraints"] = [constraint("v", "village", 64)]
            elif key == "place_link":
                spec["constraints"] = [constraint("v", "village", 96),
                                       constraint("p", "ruined_portal", 128, "constraint:v")]
            elif key.startswith("wide_") and "then" not in key:
                count = 20_000
                name = dict(village="village", ship="shipwreck", city="ancient_city",
                            monument="ocean_monument")[key[5:]]
                spec["constraints"] = [constraint("a", name, 700)]
            elif key == "negative_pair":
                count = 10_000_000
                spec["constraints"] = [constraint("v", "village", 72, "fixed:-572,-569"),
                                       constraint("p", "ruined_portal", 72, "fixed:-568,-544")]
            elif key == "dual":
                count = 5_000_000
                spec["constraints"] = [constraint("v", "village", 192), constraint("s", "shipwreck", 96)]
            elif key in ("wide_then_rare", "rare_then_wide"):
                count = 100_000
                spec["constraints"] = [constraint("v", "village", 1024), constraint("i", "igloo", 128)]
                if key == "rare_then_wide":
                    spec["constraints"].reverse()
            elif key == "long":
                count = 1_000_000_000
            elif key not in ("short", "place_pair"):
                spec["constraints"] = [constraint("a", key, 64)]
                if key == "buried_treasure":
                    count = 100_000
        mode = "placement" if key.startswith("place") or key == "default" else "mixed"
        if mode == "placement":
            spec["constraints"] = [dict(c, mode=mode) for c in spec["constraints"]]
        yield key, mode, count, spec


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sustained", action="store_true", help="Long auto scans, compare counts only without exporting IDs")
    parser.add_argument("--report", type=Path)
    parser.add_argument("--scanner", type=Path, default=NEW)
    parser.add_argument("--old", type=Path, default=ROOT / "dist-ts/26.4-terminal/HelixSeed-win32-x64/resources/native/scanner_native.exe")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--both-ready", action="store_true", help="Isolate throughput using the scanner protocol on both builds")
    parser.add_argument("--multiply", type=int, default=1)
    parser.add_argument("--first", type=int, default=FIRST)
    parser.add_argument("names", nargs="*")
    args = parser.parse_args()
    apps = [args.old.resolve(), args.scanner.resolve()]
    workers = []
    report = {"scanner": str(apps[1]), "reference": str(apps[0]), "startup_seconds": [], "cases": {}}
    try:
        for app in apps:
            w, startup = ready(app)
            workers.append(w)
            report["startup_seconds"].append(startup)
            print(app, "startup ms", round(1000*startup, 1))
        with tempfile.TemporaryDirectory() as tmp:
            for key, mode, count, spec in queries():
                if args.names and key not in args.names:
                    continue
                if args.sustained:
                    sizes = {"long": 2_000_000_000, "village": 100_000_000, "portal": 50_000_000,
                             "shipwreck": 100_000_000, "ocean_ruin": 30_000_000, "wide_monument": 80_000,
                             "ocean_monument": 60_000_000, "abandoned_camp": 60_000_000,
                             "trial_chambers": 100_000_000, "ancient_city": 80_000_000,
                             "negative_pair": 500_000_000, "wide_then_rare": 5_000_000}
                    if key not in sizes:
                        continue
                    count = sizes[key]
                    spec["performance"] = dict(spec["performance"], compiled_stage_a_mode="auto")
                count *= args.multiply
                warm = args.sustained or args.both_ready or key in ("village", "portal", "starter", "short", "long", "negative_pair", "wide_village")
                times = [[], []]
                samples = []
                for i in range(args.runs):
                    result = [None, None]
                    for k in (i % 2, 1 - i % 2):
                        worker = workers[k] if k or warm else None
                        stats, result[k] = desktop(apps[k], spec, args.first + i*count, count,
                            Path(tmp), f"{key}-{k}-{i}", worker, mode, export=not args.sustained)
                        if args.sustained:
                            result[k] = (stats["placements"],stats["hits"])
                        times[k].append(stats["seconds"] * 1000)
                    assert result[0] == result[1], key
                    samples.append({"first":args.first + i*count, "hits":stats["hits"], "sha256":stats.get("sha256")})
                a, b = map(median, times)
                report["cases"][key] = dict(mode=mode, count=count, query=spec, old_ready=warm,
                    samples=samples, old_ms=times[0], new_ms=times[1], speedup=a/b)
                if args.report:
                    args.report.write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
                print(f"PASS {key} {count} {'warm' if warm else 'cold'} {a:.2f} {b:.2f} ms {a/b:.2f}x", flush=True)
    finally:
        for worker in workers:
            worker.stdin.close()
            worker.wait(timeout=10)


if __name__ == "__main__":
    main()
