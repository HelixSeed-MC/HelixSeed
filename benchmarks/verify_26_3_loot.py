"""Compare the HelixSeed loot protocol with independently opened vanilla chests."""
import concurrent.futures
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlparse

VERSION = os.environ.get("HELIXSEED_TEST_VERSION", "26.3")
DIGITS = VERSION.replace(".", "")
ROOT = Path(__file__).resolve().parents[1]
WORKER = ROOT / "GPULootSeedFinder"
SPECIMENS = [
    (0, (320, 144), "ruined_portal", (338, 66, 150)),
    (8675309, (240, 240), "ruined_portal_ocean", (243, 57, 242)),
    (-987654321012345, (384, 144), "ruined_portal", (387, -26, 150)),
]


def runtime():
    if override := os.environ.get(f"HELIXSEED_MC{DIGITS}_CLASSPATH"):
        return override
    prism = Path(os.environ.get("PRISM_ROOT") or Path(os.environ["APPDATA"]) / "PrismLauncher")
    libraries = prism / "libraries"
    metadata = json.loads((prism / f"meta/net.minecraft/{VERSION}.json").read_text())
    deps = [libraries / urlparse(item["downloads"]["artifact"]["url"]).path.lstrip("/")
            for item in metadata["libraries"] if "artifact" in item.get("downloads", {})]
    client = libraries / f"com/mojang/minecraft/{VERSION}/minecraft-{VERSION}-client.jar"
    return os.pathsep.join(str(path) for path in (client, *deps) if path.is_file())


def compare(specimen):
    seed, (x, z), expected_name, (cx, cy, cz) = specimen
    java = os.environ.get("HELIXSEED_JAVA25", "java")
    with tempfile.TemporaryDirectory(prefix="helix-vanilla-open-") as tmp:
        (Path(tmp) / "server.properties").touch()
        vanilla = subprocess.run(
            [java, "-Xmx2g", "-XX:ActiveProcessorCount=3", "-cp", runtime(),
             WORKER / f"src/main/resources/VanillaChest{DIGITS}.java", str(seed), "open"],
            cwd=tmp, input=f"ruined_portal\t{x}\t{z}\n", text=True, capture_output=True,
            check=True, timeout=150,
        )
    lines = [line.split("\t", 2) for line in vanilla.stdout.splitlines() if line.startswith("HELIX\t")]
    assert len(lines) == 1, vanilla.stdout + vanilla.stderr
    _, name, chest = lines[0]
    table, pos, opened_slots = chest.split("@")
    assert name == expected_name and pos == f"{cx},{cy},{cz}", chest

    return specimen, table, opened_slots


def compare_shared_worker(vanilla_results):
    cp = os.pathsep.join([str(WORKER / "target/classes"),
                          (WORKER / "target/runtime-classpath.txt").read_text().strip()])
    worker = ["java", "-cp", cp, "GPULootSeedFinder.LootValidationServer"]
    results = []

    with subprocess.Popen(worker, cwd=WORKER, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as process:
        assert process.stdout.readline().strip() == "READY"
        def request(command):
            process.stdin.write(command + "\n")
            process.stdin.flush()
            response = process.stdout.readline().strip()
            assert response.startswith("OK\t"), response
            return response

        for (seed, (x, z), name, (cx, cy, cz)), table, opened_slots in vanilla_results:
            query = f"ruined_portal\t{VERSION}\t{seed}\t{x}\t{z}"
            start = time.perf_counter()
            assert request(f"STRUCTURE\t{query}") == "OK\tSTRUCTURE\t1"
            print(f"Seed {seed}: {time.perf_counter() - start:.3f} s to generate and check chest",
                  file=sys.stderr)
            assert f"{table}@{cx},{cy},{cz}@" in request(f"ROLL_DETAIL\t{query}")
            slots = request(f"ROLL_AT\t{query}\t{cx}\t{cy}\t{cz}").split("\t")[2]
            assert slots == opened_slots and len(slots.split(";")) == 27, (slots, opened_slots)
            assert request(f"ROLL_AT\t{query}\t{cx}\t{cy+1}\t{cz}") == "OK\tROLL\t_\t_"
            results.append({
                "world_seed": seed, "structure": name, "start_chunk": [x // 16, z // 16],
                "chest": [cx, cy, cz], "predicted": slots.split(";"), "vanilla": opened_slots.split(";"),
            })

        if VERSION == "26.3":
            # The four pyramid chests are 11 blocks below the piece bounds.
            # The independent FULL-chunk fixture has three diamonds in total.
            detail = request("ROLL_DETAIL\tdesert_pyramid\t26.3\t51564531137188\t0\t16")
            for x, z in [(10, 24), (8, 26), (12, 26), (10, 28)]:
                assert f"chests/desert_pyramid@{x},57,{z}@" in detail, detail

        # Revisiting seed 0 must regenerate its own state after the negative seed.
        # Seed 0's spacing/salt RNG selects this pyramid chunk, but vanilla rejects its start.
        assert request(f"STRUCTURE\tdesert_pyramid\t{VERSION}\t0\t304\t32") == "OK\tSTRUCTURE\t0"
        assert request(f"ROLL_AT\truined_portal\t{VERSION}\t0\t320\t144\t338\t66\t150").split("\t")[2] == vanilla_results[0][2]
        process.stdin.write("QUIT\n")
        process.stdin.flush()
        assert process.stdout.readline().strip() == "BYE"
        assert process.wait(timeout=40) == 0
    return results


if __name__ == "__main__":
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
        opened = list(executor.map(compare, SPECIMENS))
    print(json.dumps(compare_shared_worker(opened), indent=2))
