"""Extract village-start weights, template footprints and biomes from Vineflower output."""
import gzip
import json
from pathlib import Path
import struct
import sys

data = Path(sys.argv[1]) / "data/minecraft"
worldgen = data / "worldgen"
version = json.loads((Path(sys.argv[1]) / "version.json").read_text())["id"]
assert version in ("26.3", "26.4")
out = Path(__file__).resolve().parents[1] / f"GPULootSeedFinder/src/main/resources/village-starts-{version}.json"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def key(identifier):
    return identifier.removeprefix("minecraft:")


def biomes(identifier):
    if not identifier.startswith("#"):
        return [key(identifier)]
    tag = read(data / "tags/worldgen/biome" / (key(identifier[1:]) + ".json"))
    return [biome for entry in tag["values"] for biome in biomes(entry)]


def footprint(location):
    nbt = gzip.decompress((data / "structure" / (key(location) + ".nbt")).read_bytes())
    size = b"\x09\x00\x04size\x03\x00\x00\x00\x03"
    width, _, depth = struct.unpack_from(">iii", nbt, nbt.index(size) + len(size))
    return width, depth


variants = []
for entry in read(worldgen / "structure_set/villages.json")["structures"]:
    identifier = key(entry["structure"])
    variant = read(worldgen / "structure" / (identifier + ".json"))
    pool = read(worldgen / "template_pool" / (key(variant["start_pool"]) + ".json"))
    assert entry["weight"] == 1 and variant["start_height"] == {"absolute": 0}
    assert variant["project_start_to_heightmap"] == "WORLD_SURFACE_WG" and variant["size"] > 0
    assert not any(field in variant for field in ("dimension_padding", "start_jigsaw_name", "pool_aliases"))
    variants.append({
        "id": identifier,
        "biomes": sorted(set(biomes(variant["biomes"]))),
        "pool": [[piece["weight"], *footprint(piece["element"]["location"])] for piece in pool["elements"]],
    })

out.write_text(json.dumps(variants, separators=(",", ":")) + "\n", encoding="utf-8")
