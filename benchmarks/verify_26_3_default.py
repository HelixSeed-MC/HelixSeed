"""Run with Java 25 and HELIXSEED_MC263_CLASSPATH or PrismLauncher 26.3."""
from pathlib import Path
import tempfile
import json
import subprocess
import os
from verify_26_3_loot import runtime, ROOT, WORKER, DIGITS, VERSION


def compare(work):
    cp = runtime() + os.pathsep + str(work)
    subprocess.run(["javac", "-proc:none", "-cp", cp, "-d", work,
                    WORKER/f"src/main/resources/VanillaChest{DIGITS}.java", ROOT/f"benchmarks/RangeOracle{DIGITS}.java"],
                   cwd=work, check=True)
    first = 51564531114733
    count = 1000000
    oracle = subprocess.run(["java", "-cp", cp, f"RangeOracle{DIGITS}", "villages", str(first),
                             str(count), "64", "placement"], cwd=work, check=True, capture_output=True, text=True)
    assert f"DONE {count}" in oracle.stdout
    expected = {int(line.split()[1]) for line in oracle.stdout.splitlines() if line.startswith("HIT ")}
    scanner = Path(os.environ.get("HELIXSEED_SCANNER", ROOT/"native/scanner_native.exe")).resolve()
    for surrogate in ("off", "lightspeed"):
        query = {"version": 1, "constraints": [{"id": "v1", "structure": "village",
                 "dimension": "overworld", "mode": "placement", "within": {"anchor": "origin", "radius": 64}}],
                 "performance": {"strict_surrogate": surrogate, "candidate_cap_mode": "none"}}
        args = [scanner, "--mc-version", VERSION, "--scan-mode", "placement", "--query-json", json.dumps(query),
                "--start", str(first), "--count", str(count), "--max-print", "20", "--stream-seeds",
                "--completeness", "exact", "--batch-size", "balanced", "--output-mode", "lift64"]
        for save in (False, True):
            output = work/"matches.txt"
            proc = subprocess.run(args + (["--save-txt", output] if save else []), cwd=scanner.parent.parent,
                                  capture_output=True, text=True, check=True)
            progress = [json.loads(l[12:]) for l in proc.stdout.splitlines() if l.startswith("UI_PROGRESS ")][-1]
            shown = {int(l.split("lift64=")[1]) for l in proc.stdout.splitlines() if l.startswith("SEED_FOUND ")}
            assert len(shown) == 20 and shown <= expected
            assert progress["range_start"] == str(first) and progress["physical_seeds_checked"] == count
            assert progress["lossless_ok"] and progress["output_cap_drops"] == 0
            assert progress["cpu_hits"] == len(expected)
            if save:
                assert set(map(int, output.read_text().splitlines())) == expected
            print(surrogate, "save", save, "vanilla", len(expected), "shown", len(shown),
                  "omitted from GPU transfer", progress["placement_output_omitted"], "lossless", progress["lossless_ok"])


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        compare(Path(tmp))
