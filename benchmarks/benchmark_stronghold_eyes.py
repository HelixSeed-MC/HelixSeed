"""Run identical first-ring searches with vanilla and with the JVM disabled."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
from verify_profiles import ROOT, versions


def measure(resources, version, mode, count, folder):
    result = folder / (mode + ".txt")
    rule = dict(id="s", structure="stronghold", mode=mode,
                within=dict(anchor="fixed:0,0", radius=3000),
                structure_settings=dict(eyes=["1"]))
    args = ["--query-json", json.dumps({"constraints": [rule]}),
            "--mc-version", version, "--scan-mode", mode, "--start", "0",
            "--count", str(count), "--save-txt", str(result), "--max-print", str(count),
            "--completeness", "exact", "--batch-size", "balanced", "--output-mode", "lift64"]
    env = os.environ.copy()
    if mode != "strict":
        env["JDK_JAVA_OPTIONS"] = "--no-jvm-allowed"
        env["HELIXSEED_MC" + version.replace(".", "") + "_CLASSPATH"] = "missing-minecraft.jar"
    with tempfile.TemporaryFile(mode="w+") as log:
        proc = subprocess.Popen([resources / "native/scanner_native.exe", "--desktop-264"],
                                cwd=resources, env=env, text=True, stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=log)
        try:
            assert proc.stdout.readline().startswith("UI_READY")
            start = time.perf_counter()
            proc.stdin.write("SCAN " + json.dumps(args) + "\n")
            proc.stdin.flush()
            stats = None
            for line in proc.stdout:
                if line.startswith("UI_PROGRESS "):
                    stats = json.loads(line.split(" ", 1)[1])
                if line.startswith("UI_FINISHED"):
                    break
            elapsed = time.perf_counter() - start
            if not line.startswith("UI_FINISHED 0") or not stats or not stats["done"]:
                log.seek(0)
                raise RuntimeError(log.read()[-1024:])
        finally:
            proc.stdin.close()
            proc.wait(timeout=60)
    seeds = sorted(map(int, result.read_text().split()))
    assert len(seeds) == stats["stage_c_biome_survivors"]
    print(version, mode, len(seeds), "matches", round(elapsed, 4), "s",
          round(count / elapsed, 2), "seeds/s", flush=True)
    return seeds, elapsed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--resources", type=Path, default=ROOT)
    parser.add_argument("--version", choices=versions, default="26.4")
    parser.add_argument("--count", type=int, default=32)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        def run(mode):
            return measure(args.resources.resolve(), args.version, mode, args.count, Path(work))
        reference, vanilla = run("strict")
        actual, mixed = run("mixed")
        assert reference == actual, (reference, actual)
        print("Identical seeds,", round(vanilla / mixed, 1), "x speedup")
