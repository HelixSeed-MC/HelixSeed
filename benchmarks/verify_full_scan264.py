"""Check 26.4 full GPU routing, generation and lossless exports on a Windows CUDA worker.

Use --vanilla with a directory of saved vanilla-264-{extra,city}.log files,
or --generate to recreate those files from the local Prism installation.
"""
import argparse
import json
import os
from pathlib import Path
import tempfile

from verify_direct264 import FIRST, constraint
from verify_normal264 import ready, desktop
from verify_points264 import NEW, cases


NEGATIVE = -123456789012345
VANILLA = {
    "extra": [
        ("villages", 5000, 96, 0, 0),
        ("ruined_portals", 5000, 80, 0, 0),
        ("shipwrecks", 4000, 48, 0, 0),
        ("ocean_ruins", 2400, 32, -348, 375),
        ("igloos", 5000, 64, 0, 0),
        ("swamp_huts", 5000, 64, 0, 0),
        ("ancient_cities", 3900, 64, 0, 0),
        ("trial_chambers", 3100, 48, 0, 0),
        ("trail_ruins", 6000, 64, 0, 0),
        ("abandoned_camp", 3400, 48, 64, -432),
    ],
    "city": [("ancient_cities", 20000, 64, 0, 0)],
}


def query(*rows):
    return dict(version=1, constraints=rows, performance=dict(
        strict_surrogate="off", candidate_cap_mode="none", compiled_stage_a_mode="auto"))


def searches():
    village = constraint("v", "village", 96)
    portal = constraint("p", "ruined_portal", 80)
    yield "starter", FIRST, 10_000_000, query(village, portal), True
    yield "reordered", -987654321012345, 4_000_000, query(portal, village), True
    yield "last", -1, 1, query(village, portal), True
    yield "upper", (12345 << 48) + FIRST, 1_000_000, query(village, portal), True
    yield "fixed", FIRST, 10_000_000, query(
        constraint("v", "village", 72, "fixed:-572,-569"),
        constraint("p", "ruined_portal", 72, "fixed:-568,-544")), True
    yield "three", FIRST, 20_000_000, query(village, portal, constraint("s", "shipwreck", 64)), True
    # More than one classifier buffer, with enough survivors to exercise
    # every stage, including the final ping-pong buffer in each parity.
    for n in (1, 2, 3, 8, 9):
        disks = [constraint(f"p{i}", "ruined_portal", 245, f"fixed:{192 + i*640},192") for i in range(n)]
        yield f"dense{n}", FIRST, 40000, query(*disks), n <= 8
    yield "same_roll", FIRST, 50000, query(village, dict(village, id="other")), False
    yield "wide", FIRST, 3000, query(constraint("v", "village", 640)), True
    yield "wide-pair", FIRST, 50000, query(constraint("p", "desert_pyramid", 560),
        constraint("s", "shipwreck", 512)), True
    yield "wide-triple", FIRST, 80000, query(constraint("v", "village", 640),
        constraint("p", "ruined_portal", 540), constraint("i", "igloo", 460)), True
    yield "treasure", FIRST, 100000, query(constraint("t", "buried_treasure", 64)), True
    yield "oversized-treasure", FIRST, 3000, query(constraint("t", "buried_treasure", 512)), True
    yield "oversized-mine", FIRST, 500, query(constraint("m", "mineshaft", 512)), False
    yield "mine", FIRST, 20000, query(constraint("m", "mineshaft", 48)), False
    for name in ("linked", "vheight", "cave", "match", "abandoned", "loot", "route"):
        count, spec = cases()[name]
        yield name, FIRST, count, spec, False
    # The worker must re-enable the optimized plan after a fallback request.
    yield "again", FIRST, 10_000_000, query(portal, village), True


def vanilla_samples(directory, regenerate):
    os.environ["HELIXSEED_TEST_VERSION"] = "26.4"
    from verify_mixed_starts264 import generate, SETS

    directory.mkdir(exist_ok=True, parents=True)
    for name, specs in VANILLA.items():
        path = directory / f"vanilla-264-{name}.log"
        if regenerate:
            generate(path, NEGATIVE, specs)
        expected = []
        i = 0
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("HIT "):
                expected.append(int(line.split()[-1]))
            if line.startswith("DONE "):
                _, label, placements = line.split()
                assert label == ":".join(map(str, specs[i]))
                key, count, radius, x, z = specs[i]
                row = constraint("s", SETS.get(key, key), radius, f"fixed:{x},{z}")
                yield name + "-" + key, count, query(row), int(placements), expected
                i += 1
                expected = []
        assert i == len(specs) and not expected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scanner", type=Path, default=NEW)
    parser.add_argument("--vanilla", type=Path)
    parser.add_argument("--generate", action="store_true")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    if args.generate and not args.vanilla:
        parser.error("--generate needs --vanilla")
    exe = args.scanner.resolve()
    workers = []
    results = {}

    def check(name, first, count, spec, full, vanilla=None):
        rows = []
        for i, worker in enumerate(workers):
            stem = f"{name}-{i}"
            stats, ids = desktop(exe, spec, first, count, folder, stem, worker)
            log = (folder / f"{stem}.log").read_text(encoding="utf-8")
            final = next(x for x in reversed(log.splitlines()) if x.startswith("UI_PROGRESS "))
            t = json.loads(final[12:])
            selected = not i and full
            assert (t["gpu_pipeline"] == "full") == selected, (name, t)
            assert t["full_gpu_seeds"] == (count if selected else 0), (name, t)
            assert not t["full_gpu_fallback"], (name, t)
            if selected:
                assert not t["cpu_candidate_inputs"] and not t["queue_capacity"]
            rows.append((stats["placements"], ids))
            if i == 0:
                results[name] = dict(first=first, count=count, query=spec, placements=stats["placements"],
                                     verified=len(ids), sha256=stats["sha256"], route=t["route_reason"],
                                     vanilla=vanilla is not None)
        assert rows[0] == rows[1], name
        if vanilla is not None:
            assert rows[0] == vanilla, name

    try:
        # Distinct persistent workers isolate the device selection flag.
        os.environ.pop("HELIXSEED_DISABLE_FULL_GPU", None)
        workers.append(ready(exe)[0])
        os.environ["HELIXSEED_DISABLE_FULL_GPU"] = "1"
        workers.append(ready(exe)[0])
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            for item in searches():
                check(*item)
            if args.vanilla:
                for name, count, spec, placements, ids in vanilla_samples(args.vanilla, args.generate):
                    check(name, NEGATIVE, count, spec, True, (placements, ids))
    finally:
        for worker in workers:
            worker.stdin.close()
            worker.wait(timeout=30)
    assert results["starter"]["verified"] == 5189
    assert results["starter"]["sha256"] == results["again"]["sha256"]
    if args.report:
        args.report.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print("PASS", len(results), "queries including", sum(r["vanilla"] for r in results.values()), "vanilla comparisons")


if __name__ == "__main__":
    main()
