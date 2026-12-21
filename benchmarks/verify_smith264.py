"""Cross-check the native weaponsmith roll upper bound against vanilla 26.4.

Compile check_smith264.cpp with Zig C++20 and the scanner import library,
then pass the test executable with --checker. A world is created in a
temporary folder, using the locally installed game.
"""
import argparse
from collections import Counter
import os
from pathlib import Path
import subprocess
import tempfile

os.environ["HELIXSEED_TEST_VERSION"] = "26.4"
from verify_26_3_loot import runtime, ROOT, WORKER

STYLES = ["plains", "desert", "savanna", "snowy", "taiga"]


def verify(tmp, checker, n):
    cp = os.pathsep.join((str(tmp), runtime()))
    subprocess.run(["javac", "-proc:none", "-cp", cp, "-d", tmp,
                    WORKER / "src/main/resources/VanillaChest264.java",
                    ROOT / "benchmarks/SmithLootOracle264.java"], check=True)
    (tmp / "server.properties").touch()
    oracle = subprocess.run(["java", "-Xmx2g", "-XX:ActiveProcessorCount=4", "-cp", cp,
                             "SmithLootOracle264", str(n)], cwd=tmp, text=True,
                            stdout=subprocess.PIPE, timeout=300, check=True)
    jobs, expected = [], []
    for line in oracle.stdout.splitlines():
        if not line.startswith("SMITH "):
            continue
        _, seed, x, z, style, pos, loot_seed, slots = line.split()
        jobs.append(f"{seed} {x} {z} {STYLES.index(style)} {pos}")
        counts = Counter()
        for slot in slots.split(";"):
            if slot == "_":
                continue
            item, count = slot.split(":")
            counts[item] += int(count)
        expected.append((loot_seed, dict(counts)))
    assert len(jobs) == 20*n
    env = os.environ.copy()
    env["PATH"] = str(ROOT / "native") + os.pathsep + env["PATH"]
    rows = subprocess.run([checker], env=env, input="\n".join(jobs)+"\n", text=True,
                          capture_output=True, timeout=120, check=True).stdout.splitlines()
    assert len(rows) == len(jobs)
    for job, answer, row in zip(jobs, expected, rows):
        seed, *counts = row.split()
        actual = (seed, {k: int(v) for k,v in (field.split(":") for field in counts)})
        if actual != answer:
            raise AssertionError((job, answer, actual))
    print(len(jobs), "vanilla chest seeds and inventories matched")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checker", type=Path, required=True)
    parser.add_argument("--count", type=int, default=1000, help="World seeds per style, four draws each")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        verify(Path(work), args.checker.resolve(), args.count)
