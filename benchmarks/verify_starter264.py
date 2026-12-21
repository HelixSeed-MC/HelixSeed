"""Verify ordinary 26.4 mixed village and portal searches using the local client."""

import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path

os.environ["HELIXSEED_TEST_VERSION"] = "26.4"
from verify_26_3_loot import WORKER, runtime
from verify_points264 import FIRST, NEW, ROOT, cases, scan


def generate(path, first, count, village, portal):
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
                ROOT / "benchmarks/StarterOracle264.java",
            ],
            check=True,
            cwd=work,
        )
        with path.open("w", encoding="utf-8") as out:
            subprocess.run(
                [
                    "java",
                    "-Xmx4g",
                    "-XX:ActiveProcessorCount=3",
                    "-cp",
                    cp,
                    "StarterOracle264",
                    str(first),
                    str(count),
                    str(village),
                    str(portal),
                ],
                check=True,
                cwd=work,
                stdout=out,
                timeout=14400,
            )


def verify_placements(exe, spec, first, count, base, expected):
    # Compare every seed before generation, including placements that fail
    # either structure. A count alone could hide a missing and an extra ID.
    query = dict(
        spec, constraints=[dict(row, mode="placement") for row in spec["constraints"]]
    )
    output = base / "placement.txt"
    output.unlink(missing_ok=True)
    subprocess.run(
        [
            exe,
            "--mc-version",
            "26.4",
            "--scan-mode",
            "placement",
            "--query-json",
            json.dumps(query),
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
            output,
        ],
        check=True,
        cwd=exe.parent.parent,
        stdout=subprocess.DEVNULL,
        timeout=3600,
    )
    actual = sorted(map(int, output.read_text().splitlines()))
    assert expected == actual, (
        "placement",
        len(expected),
        len(actual),
        sorted(set(actual) ^ set(expected))[:20],
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scanner", type=Path, default=NEW)
    parser.add_argument("--generate", action="store_true")
    parser.add_argument("--first", type=int, default=FIRST)
    parser.add_argument("--count", type=int, default=10_000_000)
    parser.add_argument("--village", type=int, default=96)
    parser.add_argument("--portal", type=int, default=80)
    parser.add_argument(
        "--dir", type=Path, default=Path(tempfile.gettempdir()) / "helix-normal"
    )
    args = parser.parse_args()
    base = (
        args.dir.resolve()
        / f"vanilla-{args.first}-{args.count}-{args.village}-{args.portal}"
    )
    base.mkdir(exist_ok=True, parents=True)
    path = base / "starter.log"
    if args.generate:
        generate(path, args.first, args.count, args.village, args.portal)
    placements, villages, expected, totals = [], [], [], []
    for line in path.read_text().splitlines():
        if line.startswith("PAIR "):
            _, seed, x, z, u, w, town, portal = line.split()
            placements.append(int(seed))
            if town != "-":
                villages.append(int(seed))
                if portal != "-":
                    expected.append(int(seed))
        elif line.startswith("DONE "):
            totals = list(map(int, line.split()[1:]))
    assert totals == [args.count, len(placements), len(villages), len(expected)], totals
    spec = cases()["starter"][1]
    spec["constraints"][0]["within"]["radius"] = args.village
    spec["constraints"][1]["within"]["radius"] = args.portal
    spec["performance"]["compiled_stage_a_mode"] = "auto"
    verify_placements(
        args.scanner.resolve(), spec, args.first, args.count, base, placements
    )
    stats, actual = scan(
        args.scanner.resolve(), spec, args.first, args.count, base, "check-starter"
    )
    assert totals[1] == stats["placements"], (totals[1], stats["placements"])
    assert expected == actual, (
        len(expected),
        len(actual),
        sorted(set(actual) ^ set(expected))[:20],
    )
    result = {
        "first": args.first,
        "count": args.count,
        "placements": totals[1],
        "villages": totals[2],
        "hits": totals[3],
        "sha256": stats["sha256"],
        "query": spec,
    }
    (base / "starter.json").write_text(json.dumps(result, indent=2) + "\n")
    print("All matches agree with Minecraft", totals)
