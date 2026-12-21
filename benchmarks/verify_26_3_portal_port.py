"""Compare seed-only portal validation with stored vanilla chest fixtures.

Set HELIXSEED_JAVA25 to also exercise portal start selection and Y projection
against terrain samples from fresh vanilla worlds.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

from verify_26_3_loot import WORKER, runtime

BENCHMARKS = Path(__file__).resolve().parent
JAR = WORKER / "target/GPULootSeedFinder-1.0-SNAPSHOT.jar"
PORT = "GPULootSeedFinder.loot12111.RuinedPortal263"
VANILLA_HELPER = WORKER / "src/main/resources/VanillaChest263.java"


def verify_slots(fixtures):
    for fixture in fixtures:
        seed = fixture["world_seed"]
        cx, cz = fixture["start_chunk"]
        variant = fixture["structure"]
        # Deliberately give the port only HelixSeed's packaged classes.
        result = subprocess.run(["java", "-cp", JAR, PORT, str(seed), str(cx), str(cz)],
                                text=True, capture_output=True, check=True, timeout=20)
        predicted_variant, position, _, slots = result.stdout.strip().split("\t")
        x, y, z = position.split(",")
        assert predicted_variant == variant
        assert list(map(int, (x, y, z))) == fixture["chest"], position
        assert slots.split(";") == fixture["vanilla"], (seed, slots)
    print("Standalone replay matched every slot in all three vanilla chests.", flush=True)


def verify_terrain(fixtures, java):
    javac = Path(java).with_name("javac.exe" if os.name == "nt" else "javac")
    with tempfile.TemporaryDirectory(prefix="helix-portal-oracle-") as work:
        classes = Path(work) / "classes"
        classes.mkdir()
        cp = os.pathsep.join([runtime(), str(JAR)])
        subprocess.run([javac, "-cp", cp, "-d", classes, VANILLA_HELPER,
                        BENCHMARKS / "RuinedPortalTerrainOracle263.java"],
                       cwd=work, check=True, timeout=30)
        for fixture in fixtures:
            with tempfile.TemporaryDirectory(dir=work) as world:
                (Path(world) / "server.properties").touch()
                args = [fixture["world_seed"], *fixture["start_chunk"], *fixture["chest"]]
                result = subprocess.run(
                    [java, "-Xmx2g", "-XX:ActiveProcessorCount=4", "-cp", os.pathsep.join([cp, str(classes)]),
                     "RuinedPortalTerrainOracle263", *map(str, args)],
                    cwd=world, capture_output=True, text=True, timeout=120,
                )
                assert result.returncode == 0, result.stdout + result.stderr
                evidence = [line for line in result.stdout.splitlines() if line.startswith("PORTAL ")]
                assert len(evidence) == 1, result.stdout + result.stderr
                print(evidence[0], flush=True)
                extra = [line for line in result.stdout.splitlines() if line.startswith("PORTAL_EXTRA ")]
                assert len(extra) == 2, result.stdout + result.stderr
                for line in extra:
                    print(line, flush=True)


def verify_scanner(scanner):
    env = dict(os.environ, HELIXSEED_JAVA25="missing-java-25",
               HELIXSEED_MC263_CLASSPATH=str(BENCHMARKS / "missing-minecraft.jar"))
    cases = [
        ("ruined_portal", 0, 1018, (320, 144), {"lodestone": 1}, [0, 454, 1017]),
        ("ruined_portal", -987654321012345, 65, (384, 144), {"golden_apple": 2}, [-987654321012345]),
        ("ruined_portal", -987654321012345, 65, (384, 144), {"golden_apple": 3}, []),
        ("ruined_portal_nether", 0, 65, (320, 144), {"lodestone": 2}, [0]),
    ]
    for name, first, count, (x, z), requirements, expected in cases:
        for mode in ("placement", "mixed"):
            query = {"constraints": [{"id": "p", "structure": name, "mode": mode,
                     "within": {"anchor": f"fixed:{x},{z}", "radius": 1}}],
                     "loot_filters": [{"constraint": "p", "required": requirements}]}
            run = subprocess.run(
                [scanner, "--mc-version", "26.3", "--scan-mode", mode, "--start", str(first),
                 "--count", str(count), "--stream-seeds", "--mixed-queue-capacity", "2",
                 "--query-json", json.dumps(query)],
                cwd=WORKER.parent, env=env, text=True, capture_output=True, check=True, timeout=90)
            hits = sorted(int(line.rsplit("=", 1)[-1]) for line in run.stdout.splitlines()
                          if line.startswith("SEED_FOUND stage=verified lift64="))
            progress = [json.loads(line.removeprefix("UI_PROGRESS ")) for line in run.stdout.splitlines()
                        if line.startswith("UI_PROGRESS ")][-1]
            assert hits == expected, (mode, name, first, hits, expected, run.stderr)
            assert progress["validation_authority"] == "standalone 26.3 portal worldgen", progress
            if mode == "mixed":
                assert progress["scan_mode"] == "mixed" and progress["lossless_ok"], progress
                assert progress["cpu_candidate_inputs"] >= len(expected), progress
    print("Scanner accepted and rejected the expected seeds with Minecraft runtime paths disabled.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scanner", type=Path, help="also test the rebuilt native scanner")
    args = parser.parse_args()
    fixtures = json.loads((BENCHMARKS / "verify_26_3_loot_results.json").read_text())
    verify_slots(fixtures)
    if args.scanner:
        verify_scanner(args.scanner.resolve())
    if java := os.environ.get("HELIXSEED_JAVA25"):
        verify_terrain(fixtures, java)
