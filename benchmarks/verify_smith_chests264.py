"""Check physical weaponsmith chests, including multiple and abandoned villages.

In a fresh world for each fixture, open all matching containers in FULL chunks.
Compare all slots and positions to the reduced FEATURES search. With --scanner,
also require the mixed scanner to find every seed at the actual item counts.
"""
import argparse
from collections import Counter
import os
from pathlib import Path
import subprocess
import tempfile

os.environ["HELIXSEED_TEST_VERSION"] = "26.4"
from verify_26_3_loot import runtime, ROOT, WORKER
from verify_buildings264 import run, query, village

CASES = [
    (51564531124686, 32, 48, "village_taiga"),
    (-987654321012200, 112, 48, "village_plains"),
    (-987654321012156, 32, 32, "village_snowy"),
    (-987654321012140, 96, 64, "village_savanna"),
    (-987654321011999, 16, 0, "village_taiga"),
    (-987654321010059, 48, 0, "village_desert"),
    (-987654320993433, 0, 80, "village_snowy"),
    (-987654321009133, 64, 64, "village_savanna"),
]


def inspect(cp, commands, seed=None):
    with tempfile.TemporaryDirectory() as work:
        (Path(work) / "server.properties").touch()
        args = [] if seed is None else [str(seed), "open"]
        proc = subprocess.run(["java", "-Xmx3g", "-XX:ActiveProcessorCount=4", "-cp", cp,
                               "VanillaChest264", *args], input=commands, cwd=work, text=True,
                              capture_output=True, timeout=600)
        if proc.returncode or "HELIX_ERROR" in proc.stdout:
            raise RuntimeError(proc.stderr[-2000:] + proc.stdout[-2000:])
        return [s.split("\t")[1:] for s in proc.stdout.splitlines() if s.startswith("HELIX\t")]


def verify(tmp, scanner):
    cp = os.pathsep.join((str(tmp), runtime()))
    subprocess.run(["javac", "-proc:none", "-cp", cp, "-d", tmp,
                    WORKER / "src/main/resources/VanillaChest264.java"], check=True)
    commands = [f"village_weaponsmith\t{x}\t{z}\n" for _,x,z,_ in CASES]
    reduced = inspect(cp, "".join(f"{case[0]}\t{command}" for case,command in zip(CASES, commands)))
    assert len(reduced) == len(CASES)
    for i, (seed,x,z,style) in enumerate(CASES):
        [opened] = inspect(cp, commands[i], seed)
        if opened != reduced[i] or opened[0] != style:
            raise AssertionError((seed, opened, reduced[i]))
        counts = Counter()
        for chest in opened[1].split("|"):
            if not chest:
                continue
            table, pos, slots = chest.split("@")
            assert table == "chests/village/village_weaponsmith"
            for slot in slots.split(";"):
                if slot != "_":
                    item, count = slot.split(":")
                    counts[item] += int(count)
        print(seed, style, "matched all slots", dict(counts), flush=True)
        if scanner:
            row = village({}, 1)
            row.pop("structure_settings")
            row["within"]["anchor"] = f"fixed:{x},{z}"
            spec = query([row])
            spec["loot_filters"] = [dict(constraint="v1", structure="village_weaponsmith",
                                         required=counts or {"diamond": 1})]
            _, ids = run(scanner, spec, seed, 1, tmp / f"result-{i}.txt")
            assert [v % (1<<64) for v in ids] == ([seed % (1<<64)] if counts else []), (seed, ids)
            print("Scanner matched", seed, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scanner", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        verify(Path(work), args.scanner.resolve() if args.scanner else None)
