"""Replay actual vanilla structure starts through the HelixSeed mixed scanner.

Set HELIXSEED_TEST_VERSION and PRISM_ROOT for the desired local client.
Use --generate to create a reference in the specified log directory.
"""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import subprocess
import tempfile

from verify_26_3_placement import SETS
from verify_26_3_loot import DIGITS, ROOT, VERSION, WORKER, runtime


def generate(log, seed, limit):
    with tempfile.TemporaryDirectory(prefix="starts-oracle-") as work:
        tmp = Path(work)
        source = tmp / "ModernStartsOracle.java"
        source.write_text((ROOT/"benchmarks"/source.name).read_text().replace("VanillaChestVERSION", "VanillaChest"+DIGITS))
        (tmp/"server.properties").touch()
        cp = os.pathsep.join([str(tmp), runtime()])
        subprocess.run(["javac", "-proc:none", "-cp", cp, "-d", work, source,
                        WORKER/f"src/main/resources/VanillaChest{DIGITS}.java"], cwd=work, check=True)
        with log.open("w", encoding="utf-8") as out:
            subprocess.run(["java", "-Xmx4g", "-XX:ActiveProcessorCount=5", "-cp", cp, "ModernStartsOracle",
                            str(seed), str(limit)], cwd=work, stdout=out, check=True, timeout=900)
        assert f"DONE {seed}" in log.read_text(encoding="utf-8").splitlines()


def fixtures(log, seed):
    lines = log.read_text(encoding="utf-8").splitlines()
    assert f"DONE {seed}" in lines
    rows = {}
    for line in lines:
        if not line.startswith("START "):
            continue
        _, dimension, key, world, x, z, actual = line.split()
        assert int(world) == seed
        source = SETS.get(key, key)
        if key == "strongholds":
            source = "stronghold"
        if dimension == "the_nether" and key == "ruined_portals":
            source = "ruined_portal_nether"
        row = (seed, int(x), int(z), actual)
        rows.setdefault(source, []).append(row)
        if source == "nether_complex":
            for variant in ["bastion_remnant", "fortress"]:
                rows.setdefault(variant, []).append((seed, int(x), int(z), actual if actual == variant else "-"))
    assert set(SETS.values()).issubset(rows), "Incomplete structure set enumeration"
    return rows


def check_worker(rows):
    cp = os.pathsep.join(map(str, [WORKER/"target/classes", WORKER/"target/GPULootSeedFinder-1.0-SNAPSHOT.jar"]))
    cmd = ["java", "-cp", cp, "GPULootSeedFinder.LootValidationServer"]
    with subprocess.Popen(cmd, cwd=WORKER, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as worker:
        assert worker.stdout.readline().strip() == "READY"
        total = 0
        try:
            for name, cases in rows.items():
                if name == "stronghold":
                    seed = cases[0][0]
                    worker.stdin.write(f"RINGS\t{VERSION}\t0\t0\t30000\t{seed}\n")
                    worker.stdin.flush()
                    response = worker.stdout.readline().rstrip()
                    assert response.startswith("OK\tRINGS\t1 "), response
                    coords = list(map(int, response.split()[3:]))
                    actual = list(zip(coords[1::3], coords[2::3]))
                    assert len(actual) == 128
                    expected = [(x,z) for _,x,z,id in cases if id == "stronghold"]
                    assert actual[:len(expected)] == expected, (actual, expected)
                    print(VERSION, name, len(expected), "/", len(cases), flush=True)
                    total += len(cases)
                    continue
                batch = "".join(f"\t{name}\t{seed}\t{x}\t{z}\t_" for seed,x,z,_ in cases)
                worker.stdin.write(f"CHECK_BATCH\t{VERSION}\t{len(cases)}{batch}\n")
                worker.stdin.flush()
                response = worker.stdout.readline().rstrip()
                prefix = "OK\tCHECK_BATCH\t"
                if not response.startswith(prefix):
                    raise RuntimeError(f"{name} {response}")
                actual = response[len(prefix):]
                assert len(actual) == len(cases)
                wrong = [(case, bit) for case,bit in zip(cases,actual) if (case[3] != "-") != (bit == "1")]
                assert not wrong, (name, wrong[:10])
                total += len(cases)
                print(VERSION, name, actual.count("1"), "/", len(cases), flush=True)
        finally:
            worker.stdin.write("QUIT\n")
            worker.stdin.flush()
        print(f"{total} candidate checks matched vanilla")


def run_scan(exe, constraints, first, count, *, inspect=False, loot=None):
    with tempfile.TemporaryDirectory() as work:
        path = Path(work)/"hits.txt"
        spec = dict(version=1, constraints=constraints,
                    performance=dict(candidate_cap_mode="none", strict_surrogate="off"))
        if loot:
            spec["loot_filters"] = loot
        cmd = [str(exe), "--mc-version", VERSION, "--scan-mode", "mixed", "--start", str(first),
               "--count", str(count), "--batch-size", "balanced", "--output-mode", "lift64",
               "--query-json", json.dumps(spec)]
        cmd += ["--inspect-seed"] if inspect else ["--save-txt", str(path)]
        run = subprocess.run(cmd, cwd=exe.parent.parent, capture_output=True, text=True, timeout=360)
        if run.returncode:
            raise RuntimeError(run.stdout[-500:] + run.stderr[-1200:])
        if inspect:
            return [json.loads(line[12:]) for line in run.stdout.splitlines() if line.startswith("SEED_TARGET ")]
        progress = [json.loads(line.split(" ", 1)[1]) for line in run.stdout.splitlines() if line.startswith("UI_PROGRESS ")][-1]
        assert progress["done"] and progress["processed"] == count and progress["lossless_ok"]
        return sorted(int(x) for x in path.read_text().splitlines())


def check_scanner(exe, rows, seed):
    # All positive starts must coexist in one scan, even for the shared
    # fortress/bastion set, different dimensions, negative chunks and signed seeds.
    rules = []
    for name, cases in rows.items():
        _, x, z, _ = next(case for case in cases if case[3] != "-")
        rules.append(dict(id=f"s{len(rules)}", structure=name, mode="mixed",
                          within=dict(anchor=f"fixed:{x},{z}", radius=1)))
    hits = run_scan(exe, rules, seed, 1)
    assert hits == [seed], (hits, rules)
    print(VERSION, len(rules), "simultaneous structure constraints passed", flush=True)
    if VERSION == "26.4" and seed == 0:
        # Seed 0 has a beached shipwreck at (224,128) and trial chambers
        # at (224,80). Test both sides of their exact distance, plus a sibling.
        parent = dict(id="wreck", structure="shipwreck", mode="mixed",
                      within=dict(anchor="fixed:224,128", radius=1))
        portal = dict(id="portal", structure="ruined_portal", mode="mixed",
                      within=dict(anchor="constraint:wreck", radius=98))
        for radius in (47, 48):
            trial = dict(id="trial", structure="trial_chambers", mode="mixed",
                         within=dict(anchor="constraint:wreck", radius=radius))
            hits = run_scan(exe, [parent, trial, portal], seed, 1)
            assert hits == ([seed] if radius == 48 else []), (radius, hits)
        print("Dependent generation distance and siblings passed", flush=True)

    # A query with only ring-based roots must work without a random-spread driver.
    _, x, z, _ = rows["stronghold"][0]
    ring = dict(id="ring", structure="stronghold", mode="mixed",
                within=dict(anchor=f"fixed:{x},{z}", radius=1))
    assert run_scan(exe, [ring], seed, 1) == [seed]
    ring["within"] = dict(anchor="origin", radius=512)
    assert run_scan(exe, [ring], seed, 64) == []
    print("Independent stronghold hits and misses passed", flush=True)

    for name in ("buried_treasure", "shipwreck"):
        for present in (False, True):
            _, x, z, _ = next(case for case in rows[name] if (case[3] != "-") == present)
            rule = dict(id="c1", structure=name, mode="mixed", within=dict(anchor=f"fixed:{x},{z}", radius=1))
            hits = run_scan(exe, [rule], seed, 1)
            assert hits == ([seed] if present else []), (name, present, hits)
            print(name, "expected", present, "passed", flush=True)


def check_treasure(exe):
    # These chests were confirmed by decorating the chunk in the corresponding game.
    seed, y = (51564531137199, 63) if VERSION == "26.4" else (-987654321008479, 57)
    rules = [dict(id="t", structure="buried_treasure", mode="placement",
                  within=dict(anchor="fixed:9,9", radius=1))]
    assert run_scan(exe, rules, seed, 1) == [seed]
    targets = run_scan(exe, rules, seed, 1, inspect=True)
    assert len(targets) == 1 and targets[0]["point"] == dict(x=9, y=y, z=9, kind="treasure_chest"), targets
    for amount in (1, 2):
        loot = [dict(constraint="t", structure="auto", required=dict(heart_of_the_sea=amount))]
        assert run_scan(exe, rules, seed, 1, loot=loot) == ([seed] if amount == 1 else [])
    print(VERSION, "Treasure generation, actual chest position and optional loot passed", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--generate", action="store_true")
    parser.add_argument("--dir", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--limit", type=int, default=300)
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--scanner", type=Path)
    parser.add_argument("--treasure", type=Path, help="Verify actual chest coordinates and loot with this scanner")
    args = parser.parse_args()
    if args.treasure:
        check_treasure(args.treasure.resolve())
        if not (args.scanner or args.worker or args.generate):
            raise SystemExit(0)
    args.dir.mkdir(exist_ok=True, parents=True)
    log = args.dir / f"starts-{DIGITS}-{args.seed}.log"
    if args.generate:
        generate(log, args.seed, args.limit)
    rows = fixtures(log, args.seed)
    if args.worker:
        check_worker(rows)

    if args.scanner:
        check_scanner(args.scanner.resolve(), rows, args.seed)
