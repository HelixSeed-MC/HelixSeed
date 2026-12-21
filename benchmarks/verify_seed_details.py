"""Regression checks for the 26.4 result inspector. Run from the repository root."""
import json
from pathlib import Path
import subprocess

from verify_boost264 import portal, query, two_locations, village


def inspect(seed, spec, version="26.4"):
    result = subprocess.run([
        Path("native/scanner_native.exe").resolve(), "--count", "1", "--start", str(seed),
        "--mc-version", version, "--scan-mode", "mixed", "--query-json", json.dumps(spec),
        "--inspect-seed",
    ], check=True, capture_output=True, text=True, timeout=120)
    return [json.loads(line.removeprefix("SEED_TARGET ")) for line in result.stdout.splitlines()
            if line.startswith("SEED_TARGET ")]


def targets(seed, spec, version="26.4"):
    rows = inspect(seed, spec, version)
    return sorted((r["id"], r["x"], r["z"], r["variant"]) for r in rows)


if __name__ == "__main__":
    snowy = ("v1", 16, 384, "Snowy")
    for version in ("26.3", "26.4"):
        assert targets(24, query([village(464)]), version) == [snowy, ("v1", 128, -224, "Plains")]
    # Only one village has a portal within 240 blocks.
    assert targets(24, query([village(464), portal(240, "constraint:v1")])) == [
        ("c2", 16, 256, "Standard"), snowy]
    # Two distinct structures can share the same starting chunk.
    assert targets(51564540878933, two_locations(1)) == [
        ("c2", -384, 112, "Standard"), ("p2", 1664, 1952, "Standard"),
        ("v1", -384, 112, "Taiga"), ("v2", 1664, 1952, "Savanna")]
    # In vanilla the portal chest and the village center are in different
    # positions even though both starts occupy the origin chunk.
    rows = inspect(186833253697239, query([village(1), portal(1)]))
    assert {row["id"]: row["point"] for row in rows} == {
        "v1": dict(x=4, y=63, z=-4, kind="town_center"),
        "c2": dict(x=10, y=63, z=3, kind="portal_chest"),
    }
    print("Seed details passed")
