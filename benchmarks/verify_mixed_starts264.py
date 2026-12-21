"""Compare mixed results with vanilla over complete ranges (26.4 by default).
Use HELIXSEED_TEST_VERSION=26.3 to run the older generator.
"""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile
import time

os.environ.setdefault("HELIXSEED_TEST_VERSION", "26.4")
from verify_modern_starts import SETS, ROOT, WORKER, runtime, run_scan, DIGITS

# Cover both sides of zero, including fractional chunks, a negative grid,
# asymmetric corners, cave biomes, and multiple candidates in one radius.
CASES = [
    ("buried_treasures", 100000, 1, 9, 9),
    ("buried_treasures", 2400, 64, -123, 435),
    ("shipwrecks", 16000, 48, 0, 0),
    ("ocean_ruins", 12000, 32, -348, 375),
    ("desert_pyramids", 30000, 64, 0, 0),
    ("igloos", 30000, 64, 0, 0),
    ("jungle_temples", 30000, 64, 0, 0),
    ("swamp_huts", 30000, 64, 0, 0),
    ("ancient_cities", 18000, 64, 0, 0),
    ("trial_chambers", 4500, 48, 0, 0),
    ("pillager_outposts", 95000, 64, 0, 0),
    ("trail_ruins", 25000, 64, 0, 0),
    ("woodland_mansions", 90000, 96, 512, 512),
    ("ocean_monuments", 25000, 64, 144, 192),
    ("mineshafts", 4000, 32, -480, 384),
    ("abandoned_camp", 32000, 48, 64, -432),
]


# Separate the game-backed dimension checks from the short GPU regressions.
OTHER_CASES = [
    ("villages", 15000, 64, 0, 0),
    ("ruined_portals", 16000, 64, 0, 0),
    ("ruined_portal_nether", 16000, 64, 0, 0),
    ("nether_complexes", 9000, 48, 96, 64),
    ("fortress", 9000, 48, 96, 64),
    ("bastion_remnant", 9000, 48, 96, 64),
    ("nether_fossils", 512, 1, -64, 0),
    ("end_cities", 1800, 32, 1664, 1984),
]


# Multi-region, independent presence checks at non-aligned anchors.
WIDE_CASES = [
    ("villages",500,600,0,0),("ruined_portals",500,700,0,0),
    ("villages",350,550,-347,89),("ruined_portals",350,640,127,-733),
    ("ocean_ruins",200,530,-1100,211),("shipwrecks",200,512,100,-228),("trial_chambers",200,600,88,544),
    ("trail_ruins",250,650,160,-80),("ancient_cities",250,560,311,837),
    ("woodland_mansions",120,1350,-889,-142),("ocean_monuments",200,800,-2177,456),
    ("desert_pyramids",200,620,794,-515),("jungle_temples",200,700,361,73),
    ("swamp_huts",200,540,-966,217),("igloos",200,512,1024,111),
    ("abandoned_camp",200,560,161,153),
]


def generate(path, first, cases):
    with tempfile.TemporaryDirectory() as work:
        (Path(work) / "server.properties").touch()
        cp = os.pathsep.join([work, runtime()])
        subprocess.run(["javac", "-proc:none", "-cp", cp, "-d", work,
                        WORKER/f"src/main/resources/VanillaChest{DIGITS}.java", ROOT/f"benchmarks/MixedRangeOracle{DIGITS}.java"],
                       check=True, cwd=work)
        with path.open("w", encoding="utf-8") as out:
            subprocess.run(["java", "-Xmx4g", "-XX:ActiveProcessorCount=5", "-cp", cp,
                            f"MixedRangeOracle{DIGITS}", str(first), *[":".join(map(str,c)) for c in cases]],
                           check=True, cwd=work, stdout=out, timeout=3600)


def verify(path, exe, first, cases):
    hits = []
    done = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("HIT "):
            hits.append(int(line.split()[-1]))
        elif line.startswith("DONE "):
            _, spec, candidates = line.split()
            name, count, radius, x, z = cases[done]
            assert int(candidates) > 0, f"Empty vanilla test range for {name}"
            assert ":".join(map(str,cases[done])) == spec
            rule = dict(id="c1", structure=SETS.get(name, name), mode="mixed",
                        within=dict(anchor=f"fixed:{x},{z}", radius=radius))
            t = time.perf_counter()
            actual = run_scan(exe, [rule], first, count)
            elapsed = time.perf_counter() - t
            missing = set(hits) - set(actual)
            extra = set(actual) - set(hits)
            print(spec, candidates, "placements", len(hits), "starts", f"{elapsed:.3f}s",
                  f"{count/elapsed:,.0f} seeds/s", len(missing), "missing", len(extra), "extra", flush=True)
            assert hits == actual, (sorted(missing)[:10], sorted(extra)[:10])
            hits = []
            done += 1
    assert done == len(cases)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--generate", action="store_true")
    parser.add_argument("--wide", action="store_true", help="Exercise lazy multi-region checks")
    parser.add_argument("--dir", type=Path, required=True)
    parser.add_argument("--first", type=int, default=51564531114733)
    parser.add_argument("--scanner", type=Path)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--other", action="store_true", help="Additional dimension and village/portal tests")
    group.add_argument("--standalone", action="store_true", help="Bundled terrain sampler tests")
    args = parser.parse_args()
    args.dir.mkdir(exist_ok=True, parents=True)
    cases = OTHER_CASES if args.other else CASES
    prefix = "other" if args.other else "mixed"
    if args.standalone:
        prefix = "standalone"
        cases = [CASES[i] for i in (0,1,2,3,5,7)] + OTHER_CASES[3:7]
    if args.wide:
        prefix, cases = "wide", WIDE_CASES
    log = args.dir/f"{prefix}-ranges-{DIGITS}-{args.first}.log"
    if args.generate:
        generate(log, args.first, cases)
    if args.scanner:
        verify(log, args.scanner.resolve(), args.first, cases)
