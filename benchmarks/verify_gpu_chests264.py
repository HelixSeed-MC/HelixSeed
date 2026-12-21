"""Replay fixed-order, FULL-chunk physical chest observations with Java disabled.

python benchmarks/verify_gpu_chests264.py --app dist-ts/26.4-gpu-loot
The fixture records observed counts, including starts without treasure markers.
"""
import argparse
import json
import os
from pathlib import Path
import tempfile

from verify_boost264 import with_loot
from verify_direct264 import constraint
from verify_normal264 import ready, desktop


def verify(app, reference):
    scanner = app / "HelixSeed-win32-x64/resources/native/scanner_native.exe"
    cases = json.loads(reference.read_text())
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        os.environ["HELIXSEED_JAVA25"] = str(folder / "absent.exe")
        os.environ["HELIXSEED_MC264_CLASSPATH"] = str(folder / "absent.jar")
        os.environ["HELIXSEED_DISABLE_CHEST_CACHE"] = "1"
        os.environ["PATH"] = str(Path(os.environ["SystemRoot"]) / "System32")
        worker, _ = ready(scanner)
        results = []
        try:
            for case in cases:
                name, radius = case["structure"], case["radius"]
                entries = case["chests"]
                requirements = [{item: 1} for item in case["items"]]
                requirements.append({"diamond": 2})
                requirements.append({"diamond": 100})
                requirements.append({"iron_ingot": 2, "diamond": 1})
                for req in requirements:
                    expected = sorted({row["seed"] for row in entries if all(
                        row["counts"].get(item, 0) >= n for item, n in req.items())})
                    spec = with_loot([constraint("p", name, radius)], "p", req)
                    stats, hits = desktop(scanner, spec, case["first"], case["count"], folder,
                                          name+str(len(results)), worker, extra_args=("--gpu-loot-preview",))
                    assert hits == expected, (name, radius, req, hits, expected)
                    results.append(dict(structure=name, radius=radius, first=case["first"],
                                        count=case["count"], required=req, hits=hits, ms=stats["seconds"]*1000))
        finally:
            worker.stdin.close()
            worker.wait(timeout=45)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, required=True)
    parser.add_argument("--fixtures", type=Path)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    runs = verify(args.app.resolve(), args.fixtures or args.app/"physical-reference.json")
    if args.report:
        args.report.write_text(json.dumps(runs, indent=2))
    print("PASS", len(runs), "loot preview queries with Java disabled")
