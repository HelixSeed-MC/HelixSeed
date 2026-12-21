"""26.4 mixed exact scans. Compare every exported ID, including multiplicity."""

import argparse
import hashlib
import json
import os
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

from verify_direct264 import FIRST, constraint

ROOT = Path(__file__).resolve().parents[1]
OLD = ROOT / "dist-ts/26.4-cover/HelixSeed-win32-x64/resources/native/scanner_native.exe"
NEW = ROOT / "native/scanner_native.exe"


def cases():
    v = constraint("v", "village", 96)
    p = constraint("p", "ruined_portal", 80)
    cases = {}

    def add(key, count, *rows, loot=None):
        cases[key] = (
            count,
            {
                "version": 1,
                "constraints": list(rows),
                "loot_filters": loot or [],
                "performance": {
                    "strict_surrogate": "off",
                    "candidate_cap_mode": "none",
                    "compiled_stage_a_mode": "multi",
                },
            },
        )

    add("vheight", 100_000, dict(v, target_y=70))
    add("pheight", 50_000, dict(p, target_y=64))
    add("surface", 50_000, dict(p, terrain_cover="surface"))
    add("cave", 50_000, dict(p, terrain_cover="cave"))
    add("match", 2_000_000, v, dict(p, level_with="v", level_tolerance=5))
    add("route", 2_000_000, v, dict(p, point_rules=[{"metric": "horizontal", "reference": "v", "max": 64}]))
    add("xrange", 100_000, dict(p, point_rules=[{"metric": "x", "min": -16, "max": 16}]))
    add("village", 20_000_000, v)
    add("portal", 10_000_000, p)
    add("starter", 100_000_000, v, p)
    add("equal", 700_000, dict(v, level_with="p"), p)
    add(
        "linked",
        200_000,
        v,
        dict(
            constraint("p", "ruined_portal", 128, "constraint:v"),
            level_with="v",
            level_tolerance=9,
            terrain_cover="surface",
        ),
    )
    add(
        "abandoned",
        2_000_000,
        dict(
            v,
            structure_settings={"state": ["abandoned"]},
            point_rules=[{"metric": "y", "min": 65, "max": 77}],
        ),
    )
    add(
        "pair",
        8_000,
        dict(constraint("v", "village", 464), terrain_cover="surface"),
        dict(
            constraint("p", "ruined_portal", 464),
            point_rules=[{"metric": "spatial", "reference": "v", "max": 256}],
        ),
    )
    add(
        "style",
        80_000,
        dict(
            v,
            structure_settings={"style": ["plains", "desert", "taiga"]},
            point_rules=[{"metric": "chunk_z", "max": 7}],
        ),
    )
    add(
        "smith",
        30_000,
        dict(
            v,
            structure_settings={"buildings": ["village_weaponsmith", "village_toolsmith"]},
            point_rules=[{"metric": "y", "max": 72}],
        ),
    )
    add(
        "loot",
        100_000,
        dict(p, terrain_cover="surface"),
        loot=[{"constraint": "p", "structure": "auto", "required": {"obsidian": 2}}],
    )
    add(
        "negative",
        50_000,
        dict(
            constraint("p", "ruined_portal", 100, "fixed:-384,-368"),
            point_rules=[{"metric": "edge", "min": 3}, {"metric": "y", "min": 0, "max": 70}],
        ),
    )
    add(
        "both",
        250_000,
        dict(v, target_y=65),
        dict(p, terrain_cover="surface", level_with="v", level_tolerance=12),
    )
    trial = constraint("t", "trial_chambers", 64)
    add("trial", 10_000, dict(trial, point_rules=[{"metric": "y", "min": -25, "max": -20}]))
    add("trial_cave", 10_000, dict(trial, terrain_cover="cave"))
    add(
        "trial_pair",
        50_000,
        v,
        dict(trial, point_rules=[{"metric": "horizontal", "reference": "v", "max": 48}]),
    )
    add("bastion", 8_000, dict(constraint("b", "bastion_remnant", 80), target_y=56))
    add("camp", 20_000, dict(constraint("a", "abandoned_camp", 96), point_rules=[{"metric": "y", "max": 75}]))
    add("trail", 20_000, dict(constraint("a", "trail_ruin", 96), point_rules=[{"metric": "y", "min": 64}]))
    return cases


def validate_progress(progress, count, mode="mixed"):
    assert progress["done"] and progress["processed"] == count and progress["lossless_ok"], progress
    assert progress["physical_seeds_checked"] == count and progress["scan_mode"] == mode, progress
    assert progress["completeness"] == "exact", progress
    for key in (
        "sampled_skipped_seeds",
        "candidate_cap_prunes",
        "queue_drops",
        "output_cap_drops",
        "survivor_cap_drops",
        "adaptive_drops",
    ):
        assert not progress[key], (key, progress[key])


def scan(exe, spec, first, count, directory, name, version="26.4", env=None):
    output = directory / (name + ".txt")
    log = directory / (name + ".log")
    cmd = [
        str(exe),
        "--mc-version",
        version,
        "--scan-mode",
        "mixed",
        "--query-json",
        json.dumps(spec),
        "--start",
        str(first),
        "--count",
        str(count),
        "--max-print",
        "1",
        "--completeness",
        "exact",
        "--batch-size",
        "balanced",
        "--output-mode",
        "lift64",
        "--save-txt",
        str(output),
    ]
    start = time.perf_counter()
    run = subprocess.run(
        cmd,
        cwd=exe.parent.parent,
        text=True,
        capture_output=True,
        env=os.environ | (env or {}),
        timeout=3600,
        check=False,
    )
    sec = time.perf_counter() - start
    log.write_text(run.stdout + "\n" + run.stderr, encoding="utf-8")
    if run.returncode:
        raise RuntimeError(run.stdout[-500:] + run.stderr[-1000:])
    progress = [
        json.loads(line.split(" ", 1)[1])
        for line in run.stdout.splitlines()
        if line.startswith("UI_PROGRESS ")
    ][-1]
    validate_progress(progress, count)
    ids = sorted(map(int, output.read_text().splitlines()))
    digest = hashlib.sha256("".join(f"{seed}\n" for seed in ids).encode()).hexdigest()
    stats = {
        "seconds": round(sec, 6),
        "rate": round(count / sec),
        "hits": len(ids),
        "sha256": digest,
        "placements": progress["stage_a_survivors"],
        "physical": progress["physical_seeds_checked"],
    }
    print(
        f"{name} {count:,} {sec:.4f}s {count / sec:,.0f} seeds/s {len(ids)} results {digest[:14]}", flush=True
    )
    return stats, ids


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scanner", type=Path, default=NEW)
    parser.add_argument("--old", type=Path, default=OLD)
    parser.add_argument("--first", type=int, default=FIRST)
    parser.add_argument("--count", type=int)
    parser.add_argument("--version", default="26.4")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--mode", choices=("old", "new", "both"), default="both")
    parser.add_argument("--dir", type=Path, default=Path(tempfile.gettempdir()) / "helix-points")
    parser.add_argument("names", nargs="*")
    args = parser.parse_args()
    if args.runs <= 0 or (args.count is not None and args.count <= 0):
        parser.error("Use positive run and seed counts.")
    args.dir = args.dir.resolve()
    args.dir.mkdir(exist_ok=True, parents=True)
    apps = {"old": args.old.resolve(), "new": args.scanner.resolve()}
    queries = cases()
    for key in args.names or list(queries):
        default, spec = queries[key]
        count = args.count or default
        reference = None
        records = {}
        for i in range(args.runs):
            order = list(apps) if args.mode == "both" else [args.mode]
            for label in order[::-1] if i % 2 else order:
                tag = f"{key}-{args.first}-{count}-{label}-{i}"
                row, ids = scan(apps[label], spec, args.first, count, args.dir, tag, args.version)
                if reference is not None and reference != ids:
                    raise AssertionError(
                        (key, tag, len(reference), len(ids), sorted(set(reference) ^ set(ids))[:15])
                    )
                reference = ids
                records.setdefault(label, []).append(row)
        gain = None
        if args.mode == "both":
            elapsed = {
                label: statistics.median(r["seconds"] for r in runs) for label, runs in records.items()
            }
            gain = round(elapsed["old"] / elapsed["new"], 3)
            print(f"{key} verified, {gain}x median wall-clock gain", flush=True)
        summary = {
            "version": args.version,
            "key": key,
            "query": spec,
            "first": args.first,
            "count": count,
            "timings": records,
            "speedup": gain,
        }
        (args.dir / f"{key}-{args.first}-{count}-{args.mode}.json").write_text(
            json.dumps(summary, indent=2) + "\n"
        )


if __name__ == "__main__":
    main()
