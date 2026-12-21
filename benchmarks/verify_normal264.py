"""Time complete, unfiltered 26.4 mixed searches and compare every exported ID.

Requires both releases. The optional desktop run reports worker startup
separately. No search results or queries are cached between requests.
"""

import argparse
import hashlib
import json
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

from verify_direct264 import FIRST, constraint
from verify_points264 import NEW, ROOT, scan, validate_progress

OLD = (
    ROOT / "dist-ts/26.4-points/HelixSeed-win32-x64/resources/native/scanner_native.exe"
)


def ordinary_queries():
    village = constraint("v1", "village", 96)
    portal = constraint("c2", "ruined_portal", 80)
    return {
        "default": (1_000_000, village, portal),
        "starter": (1_000_000_000, village, portal),
        "short": (100_000_000, village, portal),
        "village": (20_000_000, village),
        "portal": (10_000_000, portal),
        "reverse": (20_000_000, portal, village),
        "multiple": (
            50_000,
            constraint("v1", "village", 1024),
            constraint("c2", "ruined_portal", 1024),
        ),
        "nearby": (1_000_000, village, constraint("c2", "ruined_portal", 2048)),
        "wide": (1_000_000, village, constraint("c2", "ruined_portal", 8192)),
        # A stress case for early termination. The portal condition alone
        # is very easy to satisfy. Use starter for the normal radius.
        "stress": (10_000_000, village, constraint("c2", "ruined_portal", 15000)),
    }


def ready(exe):
    start = time.perf_counter()
    worker = subprocess.Popen(
        [exe, "--desktop-264"],
        cwd=exe.parent.parent,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    for line in worker.stdout:
        if line.strip() == "UI_READY 264":
            return worker, time.perf_counter() - start
    raise RuntimeError(f"Desktop startup failed ({worker.wait()})")


def desktop(exe, spec, first, count, directory, name, worker, mode="mixed", export=True,
            batch_size="balanced", extra_args=()):
    output = directory / (name + ".txt")
    query = directory / "active-query.json"
    query.write_text(json.dumps(spec), encoding="utf-8")
    args = [
        "--query-file",
        str(query),
        "--mc-version",
        "26.4",
        "--scan-mode",
        mode,
        "--start",
        str(first),
        "--count",
        str(count),
        "--max-print",
        "20",
        "--completeness",
        "exact",
        "--batch-size",
        batch_size,
        "--output-mode",
        "lift64",
        "--control-stdin",
        "--stream-seeds",
        "--save-txt",
        str(output),
    ]
    if not export:
        args = args[:-2]  # remove --save-txt and its destination
    args.extend(extra_args)
    start = time.perf_counter()
    if worker:
        worker.stdin.write("SCAN " + json.dumps(args) + "\n")
        worker.stdin.flush()
        lines = []
        for line in worker.stdout:
            lines.append(line)
            if line.startswith("UI_FINISHED "):
                break
        if not lines or lines[-1].strip() != "UI_FINISHED 0":
            raise RuntimeError("".join(lines[-5:]))
    else:
        result = subprocess.run(
            [exe, *args],
            cwd=exe.parent.parent,
            check=True,
            text=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=3600,
        )
        lines = result.stdout.splitlines(keepends=True)
    elapsed = time.perf_counter() - start
    (directory / (name + ".log")).write_text("".join(lines), encoding="utf-8")
    last = next(line for line in reversed(lines) if line.startswith("UI_PROGRESS "))
    progress = json.loads(last.removeprefix("UI_PROGRESS "))
    validate_progress(progress, count, mode)
    if not export:
        return {"seconds":elapsed, "hits":progress["cpu_hits"],
                "placements":progress["stage_a_survivors"]}, None
    seeds = sorted(map(int, output.read_text().splitlines()))
    assert progress["cpu_hits"] == len(seeds)
    final_stage = "preview" if "--gpu-loot-preview" in extra_args else "verified"
    if final_stage == "preview":
        assert progress["gpu_loot_preview"]
        assert not any(line.startswith("SEED_FOUND stage=verified ") for line in lines)
    for stage, total in (
        ("placement", progress["stage_a_survivors"]),
        (final_stage, len(seeds)),
    ):
        if mode == "placement" and stage == "verified":
            continue
        rows = [line for line in lines if line.startswith(f"SEED_FOUND stage={stage} ")]
        assert len(rows) == min(20, total), (stage, len(rows), total)
        if stage == final_stage:
            assert {int(line.split("lift64=")[-1]) for line in rows}.issubset(seeds)
    digest = hashlib.sha256("".join(f"{seed}\n" for seed in seeds).encode()).hexdigest()
    stats = {
        "seconds": elapsed,
        "rate": count / elapsed,
        "hits": len(seeds),
        "sha256": digest,
        "placements": progress["stage_a_survivors"],
        "physical": progress["physical_seeds_checked"],
    }
    print(name, f"{elapsed * 1000:.2f} ms", len(seeds), digest[:14], flush=True)
    return stats, seeds


def run(args, worker, startup):
    root = args.dir.resolve()
    root.mkdir(exist_ok=True, parents=True)
    apps = {"old": args.old.resolve(), "new": args.scanner.resolve()}
    mode = "desktop" if args.desktop else "process"
    for case in args.names or ["default", "short", "starter", "village", "portal"]:
        size, *rows = ordinary_queries()[case]
        count = args.count or size
        spec = {
            "version": 1,
            "constraints": rows,
            "loot_filters": [],
            "performance": {
                "strict_surrogate": "off",
                "candidate_cap_mode": "none",
                "compiled_stage_a_mode": "auto",
            },
        }
        key = f"{mode}-{case}-{args.first}-{count}"
        samples = {"old": [], "new": []}
        for rep in range(args.runs):
            reference = None
            first = args.first + rep * args.step
            for label in ["new", "old"] if rep % 2 else ["old", "new"]:
                fields = (apps[label], spec, first, count, root, f"{key}-{rep}-{label}")
                if args.desktop:
                    stats, ids = desktop(*fields, worker if label == "new" else None)
                else:
                    stats, ids = scan(*fields)
                samples[label].append(dict(stats, first=first))
                if reference is None:
                    reference = ids
                else:
                    assert ids == reference, (
                        case,
                        len(ids),
                        len(reference),
                        sorted(set(ids) ^ set(reference))[:20],
                    )
        times = {
            k: statistics.median(s["seconds"] for s in v) for k, v in samples.items()
        }
        gain = times["old"] / times["new"]
        print(
            case,
            f"{count / times['old']:,.0f} -> {count / times['new']:,.0f} seeds/s ({gain:.2f}x)",
            flush=True,
        )
        record = {
            "mode": mode,
            "case": case,
            "count": count,
            "query": spec,
            "worker_startup": startup,
            "timings": samples,
            "median_seconds": times,
            "speedup": gain,
        }
        (root / (key + ".json")).write_text(
            json.dumps(record, indent=2) + "\n", encoding="utf-8"
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--old", type=Path, default=OLD)
    parser.add_argument("--scanner", type=Path, default=NEW)
    parser.add_argument(
        "--dir",
        type=Path,
        default=Path(tempfile.gettempdir()) / "helix-normal" / "paired",
    )
    parser.add_argument("--desktop", action="store_true")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--first", type=int, default=FIRST)
    parser.add_argument("--count", type=int)
    parser.add_argument(
        "--step", type=int, default=0, help="Advance the starting seed between pairs"
    )
    parser.add_argument(
        "names", nargs="*", metavar="case", help=", ".join(ordinary_queries())
    )
    args = parser.parse_args()
    if args.runs <= 0 or (args.count is not None and args.count <= 0):
        parser.error("Use positive run and seed counts")
    if set(args.names) - ordinary_queries().keys():
        parser.error("Unknown case")
    args.dir.mkdir(exist_ok=True, parents=True)
    worker, startup = ready(args.scanner.resolve()) if args.desktop else (None, None)
    try:
        if worker:
            print(f"Desktop startup {startup * 1000:.2f} ms", flush=True)
        run(args, worker, startup)
    finally:
        if worker:
            worker.stdin.close()
            worker.wait(timeout=30)


if __name__ == "__main__":
    main()
