"""Compare a built HelixSeed scanner with the actual PrismLauncher client (HELIXSEED_TEST_VERSION defaults to 26.3).

Requires Java 25 on PATH (or JAVA_HOME), Python 3, and a working CUDA build.
PRISM_ROOT and HELIXSEED_SCANNER can override the Windows defaults.
"""
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from verify_26_3_loot import VERSION, runtime

ROOT = Path(__file__).resolve().parents[1]
SETS = {
    "abandoned_camp": "abandoned_camp", "ancient_cities": "ancient_city",
    "buried_treasures": "buried_treasure", "desert_pyramids": "desert_pyramid",
    "end_cities": "end_city", "igloos": "igloo", "jungle_temples": "jungle_temple",
    "mineshafts": "mineshaft", "nether_complexes": "nether_complex",
    "nether_fossils": "nether_fossil", "ocean_monuments": "ocean_monument",
    "ocean_ruins": "ocean_ruin", "pillager_outposts": "pillager_outpost",
    "ruined_portals": "ruined_portal", "shipwrecks": "shipwreck", "swamp_huts": "swamp_hut",
    "trail_ruins": "trail_ruin", "trial_chambers": "trial_chambers",
    "villages": "village", "woodland_mansions": "woodland_mansion",
}


def check(work):
    cp = runtime()
    java = Path(os.environ["JAVA_HOME"]) / "bin/java" if "JAVA_HOME" in os.environ else "java"
    oracle = subprocess.run([java, "-cp", cp, ROOT / "benchmarks/PlacementOracle263.java", *SETS],
                            cwd=work, stdout=subprocess.PIPE, text=True, check=True)
    seen = set()
    positives = 0
    for name, first, x, z, bits in re.findall(r"CASE (\w+) (-?\d+) (-?\d+) (-?\d+) ([01]+)", oracle.stdout):
        query = {"version": 1, "constraints": [{"id": "s", "structure": SETS[name], "mode": "placement",
                 "within": {"anchor": f"fixed:{x},{z}", "radius": 1}}]}
        scanner = os.environ.get("HELIXSEED_SCANNER", str(ROOT / "native/scanner_native.exe"))
        # Exercise repeated CUDA launches as well as the default async path.
        pipeline_args = ["--gpu-pipeline", "sync", "--batch-size", "8", "--completeness", "approximate"] if first == "0" else []
        run = subprocess.run([scanner, *pipeline_args, "--mc-version", VERSION, "--scan-mode", "placement",
                              "--gpu-backend", "cuda", "--start", first, "--count", str(len(bits)),
                              "--max-print", str(len(bits)), "--stream-seeds", "--output-mode", "lift64",
                              "--query-json", json.dumps(query)], cwd=ROOT, text=True, capture_output=True)
        if run.returncode:
            raise RuntimeError(f"{name} {first}: {run.stderr}")
        hits = [int(v) for v in re.findall(r"^SEED_FOUND stage=placement lift64=(-?\d+)$", run.stdout, re.M)]
        expected = [int(first) + i for i, bit in enumerate(bits) if bit == "1"]
        if sorted(hits) != expected:
            raise AssertionError(f"{name} at ({x},{z}) from {first}: expected {expected}, got {hits}")
        seen.add((name, int(first)))
        positives += len(hits)
    if seen != {(name, seed) for name in SETS for seed in (0, 8675309, -987654321012345)}:
        raise AssertionError("Incomplete vanilla fixture output")
    print(f"{len(seen)} CUDA scans matched vanilla ({len(seen)*65} decisions, {positives} hits)")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        check(tmp)
