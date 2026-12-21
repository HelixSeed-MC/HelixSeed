"""Independently enumerate potential chunks, starts and points with Minecraft 26.4.

Supply --generate to create oracle logs with the local Prism installation.
Subsequent checks can reuse those logs without launching the client.
"""

import argparse
import json
import os
import subprocess
import tempfile
from collections import defaultdict
from pathlib import Path

os.environ["HELIXSEED_TEST_VERSION"] = "26.4"
from verify_26_3_loot import WORKER, runtime
from verify_points264 import FIRST, NEW, ROOT, constraint, scan


def generate(directory, start, count, v_radius, p_radius, nether=False):
    cp = os.pathsep.join([str(directory), runtime()])
    subprocess.run(
        [
            "javac",
            "-proc:none",
            "-cp",
            cp,
            "-d",
            str(directory),
            WORKER / "src/main/resources/VanillaChest264.java",
            ROOT / "benchmarks/RangeOracle264.java",
        ],
        check=True,
    )
    cases = (
        [("ruined_portals", p_radius)] if nether else [("villages", v_radius), ("ruined_portals", p_radius)]
    )
    for name, radius in cases:
        path = directory / (name + ("-nether" if nether else "") + ".log")
        print("Generating", name, "oracle...", flush=True)
        with tempfile.TemporaryDirectory(dir=directory) as work, path.open("w", encoding="utf-8") as out:
            (Path(work) / "server.properties").touch()
            subprocess.run(
                [
                    "java",
                    "-Xmx4g",
                    "-XX:ActiveProcessorCount=5",
                    "-Dhelix.testPoints=true",
                    "-cp",
                    cp,
                    "RangeOracle264",
                    name,
                    str(start),
                    str(count),
                    str(radius),
                    *(["nether"] if nether else []),
                ],
                cwd=work,
                stdout=out,
                check=True,
                timeout=5400,
            )


def load(path):
    hits = defaultdict(list)
    checked = 0
    done = None
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("POINT "):
            _, seed, cx, cz, variant, x, y, z, cover = line.split()
            hits[int(seed)].append((int(x), int(y), int(z), cover, 16 * int(cx), 16 * int(cz), variant))
        elif line.startswith("CASE "):
            checked += 1
        elif line.startswith("DONE "):
            done = list(map(int, line.split()[1:]))
    assert done and done[0] == checked and done[1] == sum(map(len, hits.values())) and hits, (
        done,
        checked,
        len(hits),
    )
    return hits, done


def check(args, directory):
    result = {"first": args.first, "count": args.count, "portal_radius": args.portal, "checks": {}}

    def test(name, rows, expected):
        query = {
            "version": 1,
            "constraints": rows,
            "performance": {
                "strict_surrogate": "off",
                "candidate_cap_mode": "none",
                "compiled_stage_a_mode": "multi",
            },
        }
        stats, actual = scan(
            args.scanner.resolve(), query, args.first, args.count, directory, "check-" + name
        )
        wanted = sorted(expected)
        if actual != wanted:
            raise AssertionError(
                (
                    name,
                    len(wanted),
                    len(actual),
                    sorted(set(wanted) - set(actual))[:12],
                    sorted(set(actual) - set(wanted))[:12],
                )
            )
        result["checks"][name] = {"hits": len(wanted), "sha256": stats["sha256"], "constraints": rows}

    def single(name, row, points, predicate, **opts):
        test(
            name,
            [dict(row, **opts)],
            (seed for seed, found in points.items() if any(predicate(q) for q in found)),
        )

    if args.nether:
        hits, counts = load(directory / "ruined_portals-nether.log")
        row = dict(constraint("n", "ruined_portal_nether", args.portal), dimension="nether")
        result["nether_checks"] = counts
        single("nether", row, hits, lambda q: True)
        single(
            "nether_xz",
            row,
            hits,
            lambda q: q[0] <= 32 and q[2] >= 8,
            point_rules=[{"metric": "x", "max": 32}, {"metric": "z", "min": 8}],
        )
        single(
            "nether_edge",
            row,
            hits,
            lambda q: min(q[0] & 15, q[2] & 15) >= 3 and max(q[0] & 15, q[2] & 15) <= 12,
            point_rules=[{"metric": "edge", "min": 3}],
        )
        (directory / "nether.json").write_text(json.dumps(result, indent=2) + "\n")
        print("Nether portal projections verified", counts, flush=True)
        return
    v_all, vc = load(directory / "villages.log")
    p_all, pc = load(directory / "ruined_portals.log")
    v = constraint("v", "village", args.village)
    p = constraint("p", "ruined_portal", args.portal)
    result.update(village_radius=args.village, village_checks=vc, portal_checks=pc)
    for row, hits, key in [(v, v_all, "village"), (p, p_all, "portal")]:
        single(key, row, hits, lambda q: True)
        single(key + "_exact", row, hits, lambda q: q[1] == 64, target_y=64)
        single(
            key + "_range",
            row,
            hits,
            lambda q: 65 <= q[1] <= 77,
            point_rules=[{"metric": "y", "min": 65, "max": 77}],
        )
        single(
            key + "_xz",
            row,
            hits,
            lambda q: 2 <= (q[0] & 15) <= 10 and (q[2] & 15) >= 5,
            point_rules=[{"metric": "chunk_x", "min": 2, "max": 10}, {"metric": "chunk_z", "min": 5}],
        )
        for cover in ("surface", "cave"):
            single(key + "_" + cover, row, hits, lambda q, cover=cover: q[3] == cover, terrain_cover=cover)

    def pair(name, predicate, **opts):
        test(
            name,
            [v, dict(p, **opts)],
            (
                s
                for s in v_all.keys() & p_all.keys()
                if any(predicate(a, b) for a in v_all[s] for b in p_all[s])
            ),
        )

    pair("level", lambda a, b: abs(a[1] - b[1]) <= 5, level_with="v", level_tolerance=5)
    pair(
        "route",
        lambda a, b: (a[0] - b[0]) ** 2 + (a[2] - b[2]) ** 2 <= 64**2,
        point_rules=[{"metric": "horizontal", "reference": "v", "max": 64}],
    )
    pair(
        "diagonal",
        lambda a, b: sum((a[i] - b[i]) ** 2 for i in range(3)) <= 256**2 and b[3] == "surface",
        point_rules=[{"metric": "spatial", "reference": "v", "max": 256}],
        terrain_cover="surface",
    )
    (directory / "oracle.json").write_text(json.dumps(result, indent=2) + "\n")
    print("All", len(result["checks"]), "ID lists match independent generation", vc, pc, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scanner", type=Path, default=NEW)
    parser.add_argument("--first", type=int, default=FIRST)
    parser.add_argument("--count", type=int, default=100000)
    parser.add_argument("--village", type=int, default=96)
    parser.add_argument("--portal", type=int, default=80)
    parser.add_argument("--dir", type=Path, default=Path(tempfile.gettempdir()) / "helix-points")
    parser.add_argument("--generate", action="store_true")
    parser.add_argument("--nether", action="store_true", help="Only test Nether portal horizontal rules")
    args = parser.parse_args()
    directory = args.dir.resolve() / f"oracle-{args.first}-{args.count}-{args.village}-{args.portal}"
    directory.mkdir(exist_ok=True, parents=True)
    if args.generate:
        generate(directory, args.first, args.count, args.village, args.portal, args.nether)
    check(args, directory)
