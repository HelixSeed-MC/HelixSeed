"""Verify the village above trial chambers search using the local client."""

import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path

os.environ["HELIXSEED_TEST_VERSION"] = "26.4"
from verify_26_3_loot import WORKER, runtime
from verify_points264 import FIRST, NEW, ROOT, cases, scan


def generate(path, first, count):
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
                ROOT / "benchmarks/TrialVillageOracle264.java",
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
                    "-cp",
                    cp,
                    "TrialVillageOracle264",
                    str(first),
                    str(count),
                ],
                check=True,
                cwd=work,
                stdout=out,
                timeout=3600,
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scanner", type=Path, default=NEW)
    parser.add_argument("--generate", action="store_true")
    parser.add_argument("--first", type=int, default=FIRST)
    parser.add_argument("--count", type=int, default=400000)
    parser.add_argument("--dir", type=Path, default=Path(tempfile.gettempdir()) / "helix-points")
    args = parser.parse_args()
    base = args.dir.resolve() / f"trial-pair-{args.first}-{args.count}"
    base.mkdir(exist_ok=True, parents=True)
    path = base / "pairs.log"
    if args.generate:
        generate(path, args.first, args.count)
    rows, counts = [], []
    for line in path.read_text().splitlines():
        if line.startswith("PAIR "):
            rows.append(list(map(int, line.split()[1:])))
        elif line.startswith("DONE "):
            counts = list(map(int, line.split()[1:]))
    assert counts and counts[0] == args.count and len(rows) == counts[3], counts
    spec = cases()["trial_pair"][1]
    stats, actual = scan(args.scanner.resolve(), spec, args.first, args.count, base, "check-pair")
    expected = sorted(r[0] for r in rows)
    assert actual == expected, sorted(set(actual) ^ set(expected))[:10]
    result = {
        "first": args.first,
        "count": args.count,
        "placements": counts[1],
        "generated_pairs": counts[2],
        "hits": counts[3],
        "sha256": stats["sha256"],
        "query": spec,
        "coordinates": rows,
    }
    (base / "pairs.json").write_text(json.dumps(result, indent=2) + "\n")
    print("All pairs match Minecraft", counts)
