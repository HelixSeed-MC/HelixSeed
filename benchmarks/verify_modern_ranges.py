"""Check every seed ID in the 100k village and portal runs against vanilla.

Set HELIXSEED_TEST_VERSION to 26.3 or 26.4 and HELIXSEED_SCANNER to the built exe.
With Java 25 on PATH, run from the repo root using python benchmarks/verify_modern_ranges.py.
"""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

from verify_26_3_loot import DIGITS, ROOT, VERSION, WORKER, runtime


def compare(work, structure, vanilla, *, first=0, radius=32, exact=False):
    cases = [line.split() for line in vanilla.splitlines() if line.startswith("CASE ")]
    generated = [row for row in cases if row[-1] != "-"]
    assert cases and f"DONE {len(cases)} {len(generated)}" in vanilla.splitlines()
    scanner = Path(os.environ.get("HELIXSEED_SCANNER", ROOT / "native/scanner_native.exe")).resolve()
    tests = [("placement", cases, None), ("mixed", generated, None)]
    if VERSION == "26.4" and structure == "village" and radius == 64:
        smiths = [line.split() for line in vanilla.splitlines() if line.startswith("SMITH ")]
        assert smiths, "Expected abandoned villages with smiths in the 26.4 fixture"
        tests.append(("mixed", smiths, {"state": ["abandoned"],
                                      "buildings": ["village_toolsmith", "village_weaponsmith"]}))
    for mode, rows, settings in tests:
        expected = {int(row[1]) for row in rows}
        query = {"version": 1, "constraints": [{"id": "v", "structure": structure, "mode": mode,
                 "within": {"anchor": "origin", "radius": radius}}],
                 "performance": {"strict_surrogate": "lightspeed", "candidate_cap_mode": "adaptive",
                                 "execution_mode": "max-throughput", "compiled_stage_a_mode": "multi"}}
        options = ["--strict-workers", "2"]
        if exact:
            # Exercise the desktop defaults, including automatic worker selection.
            options = ["--batch-size", "balanced"]
            query["performance"] = {"strict_surrogate": "lightspeed", "candidate_cap_mode": "none"}
            if mode == "mixed":
                query["constraints"][0]["mode"] = "strict"
        if settings:
            query["constraints"][0].update(mode="mixed", structure_settings=settings)
        suffix = "-settings" if settings else ""
        output = work / f"{structure}-{mode}{suffix}.txt"
        start = time.perf_counter()
        run = subprocess.run([scanner, "--mc-version", VERSION, "--scan-mode", mode, "--query-json",
                              json.dumps(query), "--count", "100000", "--start", str(first), "--max-print", "20",
                              "--completeness", "exact" if exact else "approximate", "--save-txt", output, "--gpu-pipeline", "async",
                              "--gpu-backend", "cuda", "--output-mode", "lift64", *options],
                             cwd=scanner.parent.parent, capture_output=True, text=True, timeout=300 if settings else 120)
        elapsed = time.perf_counter() - start
        if run.returncode:
            raise RuntimeError(run.stderr)
        actual = list(map(int, output.read_text().splitlines()))
        assert sorted(actual) == sorted(expected), (expected - set(actual), set(actual) - expected)
        print(VERSION, structure, mode, radius, len(actual), "matched vanilla", f"{100000/elapsed:,.0f} seeds/s")


def check(work):
    cp = os.pathsep.join([str(work), runtime()])
    subprocess.run(["javac", "-proc:none", "-cp", cp, "-d", work,
                    WORKER / f"src/main/resources/VanillaChest{DIGITS}.java",
                    ROOT / f"benchmarks/RangeOracle{DIGITS}.java"], check=True)
    for structure, first, radius in [("village", 0, 32), ("ruined_portal", 0, 32),
                                     ("village", 51564531114733, 64)]:
        world = work / f"{structure}-{radius}"
        world.mkdir()
        (world / "server.properties").touch()
        oracle = subprocess.run(["java", "-Xmx4g", "-Dhelix.testVillageSettings=true", "-cp", cp, f"RangeOracle{DIGITS}", structure + "s",
                                 str(first), "100000", str(radius)], cwd=world, stdout=subprocess.PIPE, text=True, check=True)
        compare(work, structure, oracle.stdout, first=first, radius=radius, exact=radius == 64)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        check(Path(tmp))
