"""Exercise stronghold settings against seed-zero portal frames sampled from vanilla FULL chunks.
Run from the repository root with Java 25, PrismLauncher and the CUDA worker available.
"""

import argparse
import os
import json
from pathlib import Path
import subprocess
import tempfile
from verify_profiles import ROOT, versions, helper, prism


def verify_reference(v, seed=None, count=0):
    with tempfile.TemporaryDirectory() as work:
        d = Path(work)
        cp = prism(v)
        src = d / "StrongholdFramesOracle.java"
        src.write_text(
            (ROOT / "benchmarks" / src.name)
            .read_text()
            .replace("VanillaChestVERSION", "VanillaChest" + v.replace(".", ""))
        )
        subprocess.run(
            ["javac", "-proc:none", "-cp", cp, "-d", d, src, helper(d, v)],
            cwd=d,
            check=True,
        )
        (d / "server.properties").touch()
        result = subprocess.run(
            [
                "java",
                "-Xmx3g",
                "-XX:ActiveProcessorCount=4",
                "-cp",
                str(d) + os.pathsep + cp,
                "StrongholdFramesOracle",
                v,
            ]
            + ([] if seed is None else [str(seed), str(count)]),
            cwd=d,
            text=True,
            stdout=subprocess.PIPE,
            timeout=300,
            check=True,
        )
        actual = [l for l in result.stdout.splitlines() if l.startswith("ROOM ")]
        if seed is not None:
            if len(actual) != count:
                raise RuntimeError(f"Expected {count} portals, got {len(actual)}")
            return [tuple(map(int, line.split()[1:])) for line in actual]
        expected = ["ROOM -13 -106 12 " + ("2" if v[3] in "12" else "0") + " 2"]
        if v == "26.4":
            expected.extend(["ROOM 124 57 12 0 2", "ROOM -87 71 12 3 2"])
        assert actual == expected, (v, actual, expected)


def check(exe, version, mode="mixed"):
    # First ring, seed zero. Identical location across releases, different frame states.
    eyes = "2" if version[3] in "12" else "0"
    with tempfile.TemporaryFile(mode="w+") as log:
        proc = subprocess.Popen(
            [exe, "--desktop-264"],
            cwd=exe.parent.parent,
            env={
                **os.environ,
                "JDK_JAVA_OPTIONS": "--no-jvm-allowed",
                "HELIXSEED_MC"
                + version.replace(".", "")
                + "_CLASSPATH": "missing-minecraft.jar",
            }
            if mode != "strict"
            else None,
            text=True,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=log,
        )

        def scan(settings, expected, x=-208, z=-1696, radius=1, count=1, seed=0):
            rule = dict(
                id="s",
                structure="stronghold",
                mode=mode,
                within=dict(anchor=f"fixed:{x},{z}", radius=radius),
                structure_settings=settings,
            )
            args = [
                "--query-json",
                json.dumps({"constraints": [rule]}),
                "--mc-version",
                version,
                "--scan-mode",
                mode,
                "--start",
                str(seed),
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
            ]
            proc.stdin.write("SCAN " + json.dumps(args) + "\n")
            proc.stdin.flush()
            stats = None
            for line in proc.stdout:
                if line.startswith("UI_PROGRESS "):
                    stats = json.loads(line.split(" ", 1)[1])
                if line.startswith("UI_FINISHED"):
                    break
            if not line.startswith("UI_FINISHED 0") or not stats or not stats["done"]:
                log.seek(0)
                raise RuntimeError(log.read()[-1024:])
            actual = stats["stage_c_biome_survivors"]
            assert actual == expected, (version, settings, expected, actual)

        try:
            assert proc.stdout.readline().startswith("UI_READY")
            scan(dict(eyes=[eyes, "12"], libraries=["2"]), 1)
            scan(dict(eyes=["12"]), 0)
            scan(dict(eyes=[eyes], libraries=["0"]), 0)
            scan(dict(libraries=["2"]), 1)
            if version == "26.4":
                scan(dict(eyes=["3"]), 1, -1392, 1136)
                # The only acceptable start is the third stronghold in the ring.
                scan(dict(eyes=["3"]), 1, 0, 0, 2600)
                scan(dict(eyes=["12"]), 0, 0, 0, 2600)
                scan(dict(eyes=["0"]), 1, count=2)
            # TerrainAdjustment.BURY used to leave air inside these shells,
            # shifting the frame RNG by a different amount per portal chunk.
            cases = []
            if version[3] in "12":
                cases.append((0, -1168, -5536, 1, 2))
            if version[3] == "4":
                # A rotated trial corridor removes 17 RoomCrossing shell draws.
                cases.append((0, 2960, -7968, 0, 1))
            if version == "26.3":
                cases.append((0, 2000, 912, 0, 1))
            if version[3] in "34":
                cases.append((-987654321012345, -976, 11568, 1, 0))
            for seed, x, z, actual, previous in cases:
                scan(dict(eyes=[str(actual)]), 1, x, z, seed=seed)
                scan(dict(eyes=[str(previous)]), 0, x, z, seed=seed)
            print(version, "passed", flush=True)
        finally:
            proc.stdin.close()
            proc.wait(timeout=60)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--resources", type=Path, default=ROOT)
    parser.add_argument("--versions", nargs="+", choices=versions, default=versions)
    parser.add_argument(
        "--vanilla",
        action="store_true",
        help="Regenerate reference rooms in fresh Minecraft worlds",
    )
    parser.add_argument(
        "--mode",
        choices=["placement", "mixed", "strict"],
        default="mixed",
        help="Placement and Mixed run with the Minecraft classpath disabled",
    )
    args = parser.parse_args()
    for version in args.versions:
        if args.vanilla:
            verify_reference(version)
        check(
            args.resources.resolve() / "native/scanner_native.exe", version, args.mode
        )
