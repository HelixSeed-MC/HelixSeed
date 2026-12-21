"""Check 26.4 projection assumptions directly against the installed client.

Requires nbtlib. This reads all start pools, including uncommon camp tents.
It never imports the CUDA build script or runs the scanner.
"""

import ast
import gzip
import io
import json
import os
import zipfile
from pathlib import Path

import nbtlib

os.environ["HELIXSEED_TEST_VERSION"] = "26.4"
from verify_26_3_loot import ROOT, WORKER, runtime


def definition(name):
    tree = ast.parse((ROOT / "cuda/build_village_climate.py").read_text())
    for item in tree.body:
        if isinstance(item, ast.Assign) and getattr(item.targets[0], "id", None) == name:
            return ast.literal_eval(item.value)
    raise ValueError(f"Missing CUDA configuration for {name}")


def check(client):
    def data(key):
        return json.loads(client.read(f"data/minecraft/{key}.json"))

    def template(key):
        raw = client.read("data/minecraft/structure/" + key.removeprefix("minecraft:") + ".nbt")
        return nbtlib.File.parse(io.BytesIO(gzip.decompress(raw)))

    def size(nbt):
        return tuple(map(int, nbt["size"]))

    def pool(name, height=0, projected=True):
        spec = data("worldgen/structure/" + name)
        wanted = {"absolute": height} if isinstance(height, int) else height
        assert spec["start_height"] == wanted, (name, spec["start_height"])
        assert spec.get("project_start_to_heightmap") == ("WORLD_SURFACE_WG" if projected else None), name
        entries = data("worldgen/template_pool/" + spec["start_pool"].split(":")[1])["elements"]
        for entry in entries:
            yield entry["weight"], template(entry["element"]["location"])

    biomes = definition("camp_biomes")
    tall = definition("tall_tents")
    assert len(biomes) == 18 and tall.keys() <= biomes
    for biome in biomes:
        name = "abandoned_camp_" + biome
        assert data("tags/worldgen/biome/has_structure/" + name)["values"] == ["minecraft:" + biome]
        tents = list(pool(name))
        assert len(tents) == 10
        for slot, (weight, nbt) in enumerate(tents, 1):
            x, y, z = size(nbt)
            assert weight == 1 and (x, z) == (6 if slot in (3, 8) else 8, 8), (name, slot)
            assert y // 2 == tall.get(biome, {}).get(slot, 8) // 2, (name, slot, y)
    print("All 180 camp tent footprints and center heights match")

    villages = json.loads((WORKER / "src/main/resources/village-starts-26.4.json").read_bytes())
    centers = 0
    for village in villages:
        actual = [[weight, size(piece)[0], size(piece)[2]] for weight, piece in pool(village["id"])]
        assert village["pool"] == actual, village["id"]
        centers += len(actual)
    print(centers, "town center weights and footprints match")

    # Read the scanner's literal dimensions, in vanilla template order.
    header = (ROOT / "native/direct_generation264.h").read_text()

    def table(decl):
        body = header.split(decl, 1)[1].split("=", 1)[1].split(";", 1)[0].strip()
        return ast.literal_eval(body.replace("{", "[").replace("}", "]"))

    portal_shapes = []
    for prefix, count in [("portal", 10), ("giant_portal", 3)]:
        for i in range(1, count + 1):
            nbt = template(f"ruined_portal/{prefix}_{i}")
            chests = [
                block
                for block in nbt["blocks"]
                if nbt["palette"][int(block["state"])]["id"] == "minecraft:chest"
            ]
            assert len(chests) == 1
            portal_shapes.append([*size(nbt), *map(int, chests[0]["pos"])])
    assert portal_shapes == table("Shape portals[]")
    print("All 13 portal shapes and chest offsets match")

    trial_y = {
        "type": "minecraft:uniform",
        "min_inclusive": {"absolute": -40},
        "max_inclusive": {"absolute": -20},
    }
    for name, height, surface, dimensions in [
        ("trial_chambers", trial_y, False, [(19, 20, 19)] * 2),
        ("ancient_city", -27, False, [(18, 31, 41)] * 3),
        ("trail_ruins", -15, True, [(5, 13, 5)] * 2 + [(7, 13, 7)] * 3),
        ("pillager_outpost", 0, True, [(16, 30, 16)]),
        ("bastion_remnant", 33, False, [tuple(d) for d in table("int dims[][3]")]),
    ]:
        choices = list(pool(name, height, surface))
        assert all(w == 1 for w, _ in choices)
        assert [size(piece) for _, piece in choices] == dimensions, name
        if name == "ancient_city":
            for _, piece in choices:
                anchors = [
                    list(map(int, b["pos"]))
                    for b in piece["blocks"]
                    if b.get("nbt", {}).get("name") == "minecraft:city_anchor"
                ]
                assert anchors == [[13, 24, 20]], anchors
        print(name, len(choices), "start templates match")


if __name__ == "__main__":
    jar = next(Path(s) for s in runtime().split(os.pathsep) if s.endswith("minecraft-26.4-client.jar"))
    with zipfile.ZipFile(jar) as client:
        check(client)
