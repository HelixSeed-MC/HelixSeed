"""Check first-piece projections using vanilla 26.4 structure starts.

Only compare Y and cover where the first piece stays fixed during decoration.
Fortresses, scattered temples and huts can shift vertically; compare X and Z.
"""

import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path

os.environ["HELIXSEED_TEST_VERSION"] = "26.4"
from verify_26_3_loot import WORKER, runtime
from verify_26_3_placement import SETS
from verify_points264 import FIRST, NEW, ROOT, constraint, scan

# Negative coordinates exercise the two different midpoint rounding rules.
CASES = [
    ("trial_chambers", 10000, 64, 0, 0),
    ("trial_chambers", 1200, 96, -432, -432),
    ("ancient_cities", 16000, 64, 0, 0),
    ("trail_ruins", 12000, 64, 0, 0),
    ("abandoned_camp", 12000, 48, 64, -432),
    ("pillager_outposts", 23000, 64, 0, 0),
    ("ocean_monuments", 4400, 64, 144, 192),
    ("bastion_remnant", 1800, 64, 48, 96),
    ("fortress", 1800, 64, 48, 96),
    ("desert_pyramids", 14000, 64, 0, 0),
    ("jungle_temples", 14000, 64, 0, 0),
    ("swamp_huts", 14000, 64, 0, 0),
]
EXTRA = [
    ("abandoned_camp", 40000, 80, 64, -432),
    ("swamp_huts", 45000, 112, -304, -304),
    ("trial_chambers", 2000, 96, -432, -432),
    ("trail_ruins", 18000, 96, -432, -432),
    ("pillager_outposts", 15000, 96, -432, -432),
]
HORIZONTAL = {"fortress", "desert_pyramids", "jungle_temples", "swamp_huts"}


def generate(path, first, cases):
    with tempfile.TemporaryDirectory() as work:
        (Path(work) / "server.properties").touch()
        cp = os.pathsep.join([work, runtime()])
        subprocess.run(
            [
                "javac",
                "-proc:none",
                "-cp",
                cp,
                "-d",
                work,
                WORKER / "src/main/resources/VanillaChest264.java",
                ROOT / "benchmarks/MixedRangeOracle264.java",
            ],
            check=True,
            cwd=work,
        )
        with path.open("w", encoding="utf-8") as out:
            subprocess.run(
                [
                    "java",
                    "-Xmx4g",
                    "-XX:ActiveProcessorCount=5",
                    "-Dhelix.testPoints=true",
                    "-cp",
                    cp,
                    "MixedRangeOracle264",
                    str(first),
                    *[":".join(map(str, c)) for c in cases],
                ],
                check=True,
                cwd=work,
                stdout=out,
                timeout=5400,
            )


def verify_case(path, first, case, done, points, line, exe):
    name, count, radius, x, z = case
    assert line.split()[1] == ":".join(map(str, case))
    row = constraint("a", SETS.get(name, name), radius, f"fixed:{x},{z}")
    projection = {"spec": case, "placements": int(line.split()[2]), "starts": len(points), "scans": []}

    def compare(metric, predicate, **opts):
        q = {
            "version": 1,
            "constraints": [dict(row, **opts)],
            "performance": {
                "strict_surrogate": "off",
                "candidate_cap_mode": "none",
                "compiled_stage_a_mode": "multi",
            },
        }
        expected = sorted({p[0] for p in points if predicate(p)})
        stats, actual = scan(exe, q, first, count, path.parent, f"p{done}-{name}-{metric}")
        if actual != expected:
            diff = sorted(set(expected) ^ set(actual))[:5]
            raise AssertionError(
                (name, metric, len(expected), len(actual), diff, [p for p in points if p[0] in diff])
            )
        projection["scans"].append({"criteria": opts, "hits": len(actual), "sha256": stats["sha256"]})

    compare("base", lambda p: True)
    compare(
        "horizontal",
        lambda p: p[1] <= x + 16 and p[3] >= z - 8,
        point_rules=[{"metric": "x", "max": x + 16}, {"metric": "z", "min": z - 8}],
    )
    if points:
        a = points[0]
        compare(
            "xz-exact",
            lambda p: p[1] == a[1] and p[3] == a[3],
            point_rules=[
                {"metric": "x", "min": a[1], "max": a[1]},
                {"metric": "z", "min": a[3], "max": a[3]},
            ],
        )
    if name == "abandoned_camp":
        # A snowy taiga tent on seed 51564531119977 has ten layers.
        # Its first-piece center is one block higher than an eight-layer tent.
        compare("tall", lambda p: p[2] == 116, target_y=116)
        compare("adjacent", lambda p: p[2] == 115, target_y=115)
    if name not in HORIZONTAL:
        if points:
            target = points[0][2]
            compare("y", lambda p: p[2] == target, target_y=target)
        lo, hi = (-25, -20) if name == "trial_chambers" else (51, 69)
        compare("range", lambda p: lo <= p[2] <= hi, point_rules=[{"metric": "y", "min": lo, "max": hi}])
        if name != "bastion_remnant":
            for cover in ["surface", "cave"]:
                compare(cover, lambda p, cover=cover: p[4] == cover, terrain_cover=cover)
    return projection


def verify(path, first, cases, exe):
    points = []
    done = 0
    results = []
    for line in path.read_text().splitlines():
        if line.startswith("CENTER "):
            _, name, seed, cx, cz, x, y, z, cover = line.split()
            assert name == cases[done][0]
            points.append((int(seed), int(x), int(y), int(z), cover, int(cx), int(cz)))
        if not line.startswith("DONE "):
            continue
        results.append(verify_case(path, first, cases[done], done, points, line, exe))
        print(f"{cases[done][0]} completed ({len(points)} starts)", flush=True)
        points = []
        done += 1
    assert done == len(cases)
    (path.with_suffix(".json")).write_text(json.dumps({"first": first, "results": results}, indent=2) + "\n")
    print(
        sum(len(r["scans"]) for r in results), "verified scans", sum(r["starts"] for r in results), "starts"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scanner", type=Path, default=NEW)
    parser.add_argument("--first", type=int, default=FIRST)
    parser.add_argument("--dir", type=Path, default=Path(tempfile.gettempdir()) / "helix-points")
    parser.add_argument("--generate", action="store_true")
    parser.add_argument("--trial-only", action="store_true")
    parser.add_argument("--extra", action="store_true", help="Additional negative grids and camp templates")
    parser.add_argument("--cases", nargs="+", type=int)
    args = parser.parse_args()
    cases = (
        [CASES[i] for i in args.cases]
        if args.cases
        else CASES[:2]
        if args.trial_only
        else EXTRA
        if args.extra
        else CASES
    )
    directory = args.dir.resolve() / f"first-pieces-{args.first}"
    directory.mkdir(exist_ok=True, parents=True)
    file = directory / (
        "trial.log"
        if args.trial_only
        else "custom.log"
        if args.cases
        else "extra.log"
        if args.extra
        else "pieces.log"
    )
    if args.generate:
        generate(file, args.first, cases)
    verify(file, args.first, cases, args.scanner.resolve())
