"""CUDA regression for Lightspeed. Compare saved results, independent of Max Print."""
import json
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SCANNER = Path(os.environ.get("HELIXSEED_SCANNER", ROOT / "native/scanner_native.exe")).resolve()


def scan(work, version, mode, surrogate, constraints, count):
    fast = surrogate != "off"
    query = {
        "version": 1, "constraints": constraints,
        "performance": {"strict_surrogate": surrogate, "candidate_cap_mode": "adaptive" if fast else "none",
                        "execution_mode": "max-throughput", "compiled_stage_a_mode": "multi"},
    }
    output = work / f"{version}-{mode}-{surrogate}-{count}.txt"
    proc = subprocess.run([
        SCANNER, "--mc-version", version, "--scan-mode", mode, "--query-json", json.dumps(query),
        "--count", str(count), "--start", "0", "--max-print", "2", "--stream-seeds",
        "--completeness", "approximate", "--save-txt", output, "--gpu-pipeline", "async",
        "--gpu-backend", "cuda", "--output-mode", "lift64", "--strict-workers", "2",
        "--mixed-survivor-cap", "1" if fast else "0",
    ], cwd=SCANNER.parent.parent, capture_output=True, text=True, timeout=120)
    if proc.returncode:
        raise RuntimeError(proc.stderr[-1500:])
    progress = [json.loads(line.removeprefix("UI_PROGRESS ")) for line in proc.stdout.splitlines()
                if line.startswith("UI_PROGRESS ")][-1]
    seeds = output.read_text().splitlines()
    assert progress["done"] and progress["physical_seeds_checked"] == count, progress
    assert progress["lossless_ok"] and not progress["candidate_cap_prunes"], progress
    assert len(set(seeds)) == len(seeds) == progress["cpu_hits"], progress
    return set(seeds)


def check(work):
    for version, mode in [("26.3", "placement"), ("26.3", "mixed"), ("26.2", "mixed")]:
        constraints = [{"id": "v", "structure": "village", "mode": mode,
                        "within": {"anchor": "origin", "radius": 32}}]
        expected = scan(work, version, mode, "off", constraints, 10000)
        actual = scan(work, version, mode, "lightspeed", constraints, 10000)
        assert len(expected) > 2 and actual == expected, (expected - actual, actual - expected)
        print(version, mode, len(actual), "matches", flush=True)
    constraints = [{"id": name, "structure": name, "mode": "mixed",
                    "within": {"anchor": "origin", "radius": 1}}
                   for name in ("village", "ruined_portal")]
    expected = scan(work, "26.2", "mixed", "off", constraints, 100000000)
    actual = scan(work, "26.2", "mixed", "light-speed", constraints, 100000000)
    assert expected and actual == expected, (expected - actual, actual - expected)
    print("100M multi-constraint", len(actual), "matches")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        check(Path(tmp))
