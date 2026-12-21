"""Generate 26.4 vanilla references for HelixSeed's differential tests.

Uses the installed Prism Launcher game and a temporary world. A full reference
run can take tens of minutes. Existing log files are preserved by default.
"""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile

os.environ["HELIXSEED_TEST_VERSION"] = "26.4"
from verify_26_3_loot import runtime, ROOT, WORKER

FIRST = 51564531114733
RANGES = {
    "villages": [(FIRST, 100000, 64), (0, 100000, 64), (-987654321012345, 25000, 128), (0, 200, 704)],
    "million": [(FIRST, 1000000, 64)],
    "portals": [(FIRST, 100000, 64), (-987654321012345, 50000, 80), (0, 40000, 80, "nether")],
}


def generate(tmp, output, groups, replace):
    cp = os.pathsep.join((str(tmp), runtime()))
    subprocess.run(["javac", "-proc:none", "-cp", cp, "-d", tmp,
                    WORKER / "src/main/resources/VanillaChest264.java",
                    ROOT / "benchmarks/RangeOracle264.java"], check=True)
    (tmp / "server.properties").touch()
    output.mkdir(parents=True, exist_ok=True)
    for group in groups:
        portal = group == "portals"
        for first, count, radius, *flags in RANGES[group]:
            name = "portal" if portal else "vanilla"
            path = output / f"{name}-{first}-{count}-{radius}.log"
            if path.exists() and not replace:
                print("Keeping", path, flush=True)
                continue
            args = ["-Dhelix.testPortalLoot=true"] if portal else ["-Dhelix.testLayouts=true"]
            query = "ruined_portals" if portal else "villages"
            print("Generating", path, flush=True)
            partial = path.with_suffix(".partial")
            with partial.open("w") as log:
                subprocess.run(["java", "-Xmx4g", "-XX:ActiveProcessorCount=6", *args,
                                "-cp", cp, "RangeOracle264", query, str(first), str(count),
                                str(radius), *flags], cwd=tmp, stdout=log, check=True)
            with partial.open() as log:
                if not any(line.startswith("DONE ") for line in log):
                    raise RuntimeError(f"Incomplete vanilla reference {partial}")
            partial.replace(path)
            print("Finished", path, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--group", nargs="+", choices=RANGES, default=list(RANGES))
    parser.add_argument("--replace", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        generate(Path(work), args.work.resolve(), args.group, args.replace)
