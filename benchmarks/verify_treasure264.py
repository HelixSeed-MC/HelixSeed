"""Cross-check world seeds, loot seeds and every item count against Prism 26.4.

Build the C++ test driver from the project root first.
zig c++ -std=c++20 -O1 -DNDEBUG benchmarks/treasure_probe264.cpp native/libscanner_core.dll.a -o native/treasure_probe264.exe
"""
from collections import Counter
import os
from pathlib import Path
import subprocess
import tempfile

os.environ["HELIXSEED_TEST_VERSION"] = "26.4"
from verify_26_3_loot import runtime, WORKER, ROOT


def verify(lines, pyramid=False):
    assert ("FEATURE 19 4" if pyramid else "FEATURE 0 3") in lines
    cases = [line.split()[1:] for line in lines if line.startswith("ROLL ")]
    inputs = "".join(f"{seed} {x} {z}\n" for seed, x, z, *_ in cases)
    args = ["pyramid"] if pyramid else []
    run = subprocess.run([ROOT/"native/treasure_probe264.exe", *args], input=inputs, capture_output=True,
                         check=True, text=True, timeout=90)
    actual = run.stdout.splitlines()
    pairs = [case[i:i+2] for case in cases for i in range(3,len(case),2)]
    assert len(actual) == len(pairs) == (80000 if pyramid else 20000)
    for (loot, slots), row in zip(pairs, actual):
        expected = Counter()
        for item in slots.split(";"):
            if item != "_":
                key, value = item.split(":")
                expected[key] += int(value)
        seed, *counts = row.split()
        found = {key: int(count) for key, count in (item.split(":") for item in counts)}
        assert seed == loot and found == expected, (loot, row, expected)
    print(len(pairs), "vanilla chest seeds and counts matched")


def verify_wrecks(lines):
    cases = [line.split()[1:] for line in lines if line.startswith("WRECK ")]
    inputs = "".join(f"{seed} {x} {z} {beach} {i%2*int(beach)}\n"
                     for i,(seed,x,z,beach,*_) in enumerate(cases))
    run = subprocess.run([ROOT/"native/treasure_probe264.exe", "wreck", "treasure"], input=inputs,
                         capture_output=True, check=True, text=True, timeout=90)
    actual = run.stdout.splitlines()
    assert len(actual) == len(cases) == 40000
    tested = 0
    for case, row in zip(cases,actual):
        if len(case) == 4:
            assert row == "-", (case,row)
            continue
        tested += 1
        data = row.split()
        assert data[:4] == case[4:8], (case,row)
        expected = Counter()
        for item in case[-1].split(";"):
            if item != "_":
                key, value = item.split(":")
                if not key.endswith(("nautilus_armor", "smithing_template")):
                    expected[key] += int(value)
        found = {key: int(count) for key,count in (item.split(":") for item in data[4:])}
        assert found == expected, (case,row,expected)
    print(len(cases), "vanilla shipwreck layouts and", tested, "treasure rolls matched")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as td:
        (Path(td)/"server.properties").touch()
        subprocess.run(["javac", "-proc:none", "-d", td, "-cp", runtime(),
                        WORKER/"src/main/resources/VanillaChest264.java", ROOT/"benchmarks/TreasureOracle264.java",
                        ROOT/"benchmarks/ShipwreckOracle264.java"],
                       cwd=td, check=True)
        for args in ([], ["pyramid"]):
            oracle = subprocess.run(["java", "-Xmx2g", "-XX:ActiveProcessorCount=4", "-cp", td+os.pathsep+runtime(),
                                 "TreasureOracle264", "20000", *args], stdout=subprocess.PIPE,
                                cwd=td, text=True, check=True, timeout=180)
            verify(oracle.stdout.splitlines(), bool(args))
        wrecks = subprocess.run(["java", "-Xmx2g", "-XX:ActiveProcessorCount=4", "-cp", td+os.pathsep+runtime(),
                                 "ShipwreckOracle264", "20000"], stdout=subprocess.PIPE,
                                cwd=td, text=True, check=True, timeout=180)
        verify_wrecks(wrecks.stdout.splitlines())
