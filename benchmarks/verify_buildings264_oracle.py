"""Compare HelixSeed's production layout filters with complete vanilla piece logs.

Usage: python benchmarks/verify_buildings264_oracle.py --scanner ... --work ...
The work directory should contain vanilla-<start>-<count>-<radius>.log files
from RangeOracle264 run with -Dhelix.testLayouts=true.
"""
import argparse
from pathlib import Path
import tempfile

from verify_buildings264 import run, query, village, SMITHS

BUILDINGS = ("armorer", "butcher", "cartographer", "fisher", "fletcher", "mason",
             "shepherd", "tannery", "temple", "toolsmith", "weaponsmith")


def matched(row, settings):
    if settings.get("state") and "/zombie/" not in row[5]:
        return False
    if settings.get("style") and row[4].removeprefix("village_") not in settings["style"]:
        return False
    paths = " ".join(row[5:]).replace("weapon_smith", "weaponsmith")
    return any(s.removeprefix("village_").replace("toolsmith","tool_smith") in paths
               for s in settings["buildings"])


def verify(scanner, directory, tmp):
    found = 0
    for log in sorted(directory.glob("vanilla-*.log")):
        first, n, radius = map(int, log.stem.removeprefix("vanilla-").rsplit("-", 2))
        lines = log.read_text().splitlines()
        layouts = [s.split() for s in lines if s.startswith("LAYOUT ")]
        assert layouts and any(s.startswith("DONE ") and int(s.split()[2]) == len(layouts) for s in lines)
        cases = [dict(buildings=SMITHS), dict(buildings=SMITHS, state=["abandoned"]),
                 dict(buildings=["village_armorer", "village_fisher"], style=["plains", "desert"]),
                 dict(buildings=["village_mason", "village_shepherd"], style=["taiga", "snowy", "savanna"])]
        if first == 0:
            cases += [dict(buildings=["village_"+s]) for s in BUILDINGS]
        for j, settings in enumerate(cases):
            spec = query([village(settings, radius)])
            expected = sorted({int(row[1]) % (1 << 64) for row in layouts if matched(row, settings)})
            _, actual = run(scanner, spec, first, n, tmp / f"{log.stem}-{j}.txt")
            actual = sorted(i % (1 << 64) for i in actual)
            if actual != expected:
                raise AssertionError((log, settings, len(expected), len(actual), sorted(set(actual)^set(expected))[:10]))
            found += 1
        print(log.name, len(cases), "production queries matched every seed", flush=True)
    assert found
    print(found, "passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scanner", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        verify(args.scanner.resolve(), args.work, Path(temp))
