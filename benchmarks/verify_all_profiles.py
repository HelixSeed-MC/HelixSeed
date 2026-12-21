"""Compare vanilla structure starts to fixed-point mixed queries on Windows with Java 25 and CUDA."""

from verify_profiles import ROOT, versions, prism, helper
from verify_26_3_placement import SETS
import subprocess, os, json, time, tempfile
from pathlib import Path


def generate(folder, v, seed, limit=768, heights=0):
    folder.mkdir(parents=True, exist_ok=True)
    log = folder / f"{v}-{seed}.log"
    with tempfile.TemporaryDirectory() as work:
        d = Path(work)
        src = d / "ModernStartsOracle.java"
        src.write_text(
            (ROOT / "benchmarks" / src.name)
            .read_text()
            .replace("VanillaChestVERSION", "VanillaChest" + v.replace(".", ""))
        )
        cp = prism(v)
        r = subprocess.run(
            ["javac", "-proc:none", "-cp", cp, "-d", d, src, helper(d, v)],
            cwd=d,
            text=True,
            capture_output=True,
        )
        if r.returncode:
            raise ValueError(r.stderr[:1200])
        (d / "server.properties").touch()
        with log.open("w") as stream:
            r = subprocess.run(
                [
                    "java",
                    "-Xmx3g",
                    "-XX:ActiveProcessorCount=4",
                    "-cp",
                    str(d) + os.pathsep + cp,
                    "ModernStartsOracle",
                    str(seed),
                    str(limit),
                    v,
                ]
                + ([str(heights)] if heights else []),
                cwd=d,
                stdout=stream,
                stderr=subprocess.PIPE,
                timeout=900,
            )
        if r.returncode or f"DONE {seed}" not in log.read_text().splitlines():
            raise ValueError(r.stderr[-400:], log.read_text()[-500:])
    print(v, seed, log.read_text().count("START "), flush=True)


def cases(log):
    for line in log.read_text().splitlines():
        if not line.startswith("START "):
            continue
        _, dim, key, seed, x, z, id = line.split()
        name = SETS[key] if key != "strongholds" else "stronghold"
        if name == "ruined_portal" and dim == "the_nether":
            name = "ruined_portal_nether"
        yield name, seed, x, z, id != "-", id
        if name == "nether_complex":
            for structure in ["fortress", "bastion_remnant"]:
                yield structure, seed, x, z, id == structure, id


def replay(exe, folder, v, seed):
    log = folder / f"{v}-{seed}.log"
    if f"DONE {seed}" not in log.read_text().splitlines():
        raise ValueError(f"Incomplete vanilla run {log}")
    rows = list(cases(log))
    if any(int(r[1]) != seed for r in rows) or sum(r[0] == "stronghold" for r in rows) != 128:
        raise ValueError(f"Invalid world or incomplete rings {log}")
    expected_names = set(SETS.values()) | {
        "stronghold",
        "ruined_portal_nether",
        "fortress",
        "bastion_remnant",
    }
    if v[3] in "12":
        expected_names.remove("abandoned_camp")
    assert set(r[0] for r in rows) == expected_names
    results = {}
    failures = []
    with (folder / f"{v}-{seed}.stderr").open("w") as err:
        proc = subprocess.Popen(
            [exe, "--desktop-264"],
            cwd=exe.parent.parent,
            text=True,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=err,
        )
        try:
            assert proc.stdout.readline().startswith("UI_READY")
            for name, world, x, z, expected, id in rows:
                rule = dict(
                    id="s", structure=name, mode="mixed", within=dict(anchor=f"fixed:{x},{z}", radius=1)
                )
                args = [
                    "--query-json",
                    json.dumps({"constraints": [rule]}),
                    "--mc-version",
                    v,
                    "--scan-mode",
                    "mixed",
                    "--start",
                    world,
                    "--count",
                    "1",
                    "--max-print",
                    "1",
                    "--completeness",
                    "exact",
                    "--batch-size",
                    "balanced",
                    "--output-mode",
                    "lift64",
                ]
                t = time.perf_counter()
                proc.stdin.write("SCAN " + json.dumps(args) + "\n")
                proc.stdin.flush()
                stats = None
                for l in proc.stdout:
                    if l.startswith("UI_PROGRESS "):
                        stats = json.loads(l.split(" ", 1)[1])
                    if l.startswith("UI_FINISHED"):
                        break
                if not l.startswith("UI_FINISHED 0") or not stats or not stats["done"]:
                    raise ValueError(
                        v, name, x, z, l[:120], (folder / f"{v}-{seed}.stderr").read_text()[-380:]
                    )
                actual = bool(stats["stage_c_biome_survivors"])
                item = results.setdefault(name, dict(checked=0, hits=0, missed=0, extra=0, seconds=0.0))
                item["seconds"] += time.perf_counter() - t
                item["checked"] += 1
                item["hits"] += expected
                if actual != expected:
                    failures.append([name, world, x, z, id, actual])
                    item["missed" if expected else "extra"] += 1
        finally:
            proc.stdin.close()
            proc.wait(timeout=45)
    print(v, seed, len(rows), len(failures), failures[:3], flush=True)
    (folder / f"{v}-{seed}.json").write_text(
        json.dumps(dict(results=results, failures=failures), indent=2)
    )
    return failures


def check_heights(worker, folder, version, seed, count):
    from verify_generation_gpu264 import c, evaluate, np

    log = folder / f"{version}-{seed}.log"
    rows = [
        tuple(map(int, line.split()[1:]))
        for line in log.read_text().splitlines()
        if line.startswith("HEIGHT ")
    ]
    if len(rows) != count:
        raise ValueError(f"{version} incomplete height samples")
    dll = c.WinDLL(str(worker / f"target/classes/cuda/village26{version[3]}.dll"))
    records = np.array(
        [(seed, x, z) for x, z, _ in rows], dtype=[("seed", "<i8"), ("x", "<i4"), ("z", "<i4")]
    )
    actual = evaluate(dll.helix_surface_264_v1, records)
    diff = [(x, z, y, int(a)) for (x, z, y), a in zip(rows, actual) if a != y]
    print(version, "surface", count, "differences", len(diff), diff[:3], flush=True)
    return len(diff)


def report(folder, targets, seeds, path):
    import csv

    with path.open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            [
                "version",
                "world_seed",
                "structure",
                "checks",
                "vanilla_positive",
                "missed",
                "extra",
                "scanner_seconds",
            ]
        )
        for v in targets:
            for seed in seeds:
                result = json.loads((folder / f"{v}-{seed}.json").read_text())
                for name, row in sorted(result["results"].items()):
                    writer.writerow(
                        [
                            v,
                            seed,
                            name,
                            row["checked"],
                            row["hits"],
                            row["missed"],
                            row["extra"],
                            round(row["seconds"], 6),
                        ]
                    )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Check all mixed-mode selectors against PrismLauncher Minecraft."
    )
    parser.add_argument("--resources", type=Path, default=ROOT)
    parser.add_argument("--logs", type=Path, required=True)
    parser.add_argument("--versions", nargs="+", choices=versions, default=versions)
    parser.add_argument(
        "--seeds", nargs="+", type=int, default=[0, -987654321012345, 726359199232181325]
    )
    parser.add_argument("--reuse", action="store_true", help="Use completed vanilla logs")
    parser.add_argument("--heights", type=int, default=2048, help="Columns sampled on the first world")
    args = parser.parse_args()
    base = args.resources.resolve()
    folder = args.logs.resolve()
    differences = 0
    for v in args.versions:
        for seed in args.seeds:
            if not args.reuse:
                generate(folder, v, seed)
            differences += len(replay(base / "native/scanner_native.exe", folder, v, seed))
        if args.heights:
            height_dir = folder / "heights"
            if not args.reuse:
                generate(height_dir, v, args.seeds[0], heights=args.heights)
            differences += check_heights(
                base / "GPULootSeedFinder", height_dir, v, args.seeds[0], args.heights
            )
    report(folder, args.versions, args.seeds, folder / "structures.csv")
    if differences:
        raise SystemExit(f"{differences} differences")
