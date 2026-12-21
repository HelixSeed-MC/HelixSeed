"""Compile the default 26.1 and 26.2 vanilla density routers into HelixSeed's
field representation. Only the matching profile's biome tree and tags survive.
No later router is used as a template.
"""

from pathlib import Path
import gzip, json, os, zipfile

ROOT = Path(__file__).resolve().parents[1]
RES = ROOT / "GPULootSeedFinder/src/main/resources"
PRISM = Path(os.environ.get("PRISM_ROOT", Path(os.environ["APPDATA"]) / "PrismLauncher"))
# Stable device octave layout. The parameters are read from the selected jar.
NAMES = """continentalness offset erosion ridge jagged cave_entrance
spaghetti_roughness_modulator spaghetti_roughness spaghetti_3d_1 spaghetti_3d_rarity
spaghetti_3d_2 spaghetti_3d_thickness cave_layer cave_cheese spaghetti_2d
spaghetti_2d_modulator spaghetti_2d_thickness spaghetti_2d_elevation pillar
pillar_rareness pillar_thickness noodle noodle_thickness noodle_ridge_a noodle_ridge_b
temperature vegetation aquifer_barrier aquifer_fluid_level_floodedness
aquifer_fluid_level_spread aquifer_lava nether/temperature nether/vegetation""".split()


def node(op, **fields):
    return dict(type="minecraft:" + op, **fields)


def convert(raw, width, height):
    def field(entry):
        return convert(entry, width, height)

    if isinstance(raw, list):
        return [field(a) for a in raw]
    if not isinstance(raw, dict):
        return raw
    op = raw.get("type", "").removeprefix("minecraft:")
    if op in ("flat_cache", "cache_2d", "cache_once", "cache_all_in_cell"):
        return node("cache", input=field(raw["argument"]))
    if op == "interpolated":
        return node(op, input=field(raw["argument"]), cell_size_xz=width, cell_size_y=height)
    if op == "invert":
        return node("div", left=1, right=field(raw["argument"]))
    if op in ("shift_a", "shift_b"):
        return node(op, noise=raw["argument"])
    if op == "y_clamped_gradient":
        return node(
            "gradient",
            axis="y",
            from_coordinate=raw["from_y"],
            to_coordinate=raw["to_y"],
            from_value=raw["from_value"],
            to_value=raw["to_value"],
        )
    if op == "weird_scaled_sampler":
        # 26.1 samples coordinates divided by the selected rarity. 26.2
        # serializes the choices directly as an interval_select instead.
        return node(
            op,
            noise=raw["noise"],
            input=field(raw["input"]),
            rarity_value_mapper=raw["rarity_value_mapper"],
        )
    rename = {"argument1": "left", "argument2": "right", "argument": "input"}
    result = {rename.get(k, k): field(v) for k, v in raw.items()}
    if op == "shifted_noise":
        result["type"] = "minecraft:noise"
    return result


def read(v):
    path = PRISM / f"libraries/com/mojang/minecraft/{v}/minecraft-{v}-client.jar"
    with zipfile.ZipFile(path) as file:
        assert json.loads(file.read("version.json"))["id"] == v

        def get(kind, key):
            return json.loads(file.read(f"data/minecraft/worldgen/{kind}/{key}.json"))

        noises = {}
        for name in NAMES:
            raw = get("noise", name)
            amps = raw["amplitudes"]
            noises[name] = dict(
                base_octave=raw["firstOctave"],
                base_amplitude=1.0,
                octave_count=len(amps),
                amplitude_modifiers=amps,
                normalize="legacy",
            )
        settings = {}
        density = {}
        for dim in ("overworld", "nether"):
            config = get("noise_settings", dim)
            bounds = config["noise"]
            w, h = 4 * bounds["size_horizontal"], 4 * bounds["size_vertical"]
            router = config["noise_router"]
            fields = {
                key: convert(router[key], w, h)
                for key in (
                    "temperature",
                    "vegetation",
                    "continents",
                    "erosion",
                    "depth",
                    "ridges",
                    "final_density",
                )
            }
            settings[dim] = dict(noise=bounds, sea_level=config["sea_level"], noise_router=fields)
            if config["aquifers_enabled"]:
                aq = {
                    key: convert(router[key], w, h)
                    for key in ("barrier", "fluid_level_floodedness", "fluid_level_spread", "lava")
                }
                aq["surface_level"] = convert(router["preliminary_surface_level"], w, h)
                # The older Aquifer code excludes deep dark regions directly.
                aq["exclusion"] = node(
                    "min",
                    left=node("sub", left=-0.225, right=fields["erosion"]),
                    right=node("max", left=node("sub", left=fields["depth"], right=0.9), right=0),
                )
                settings[dim]["aquifers"] = aq
            prefix = "data/minecraft/worldgen/density_function/"
            for entry in sorted(file.namelist()):
                if not entry.startswith(prefix) or not entry.endswith(".json"):
                    continue
                key = entry[len(prefix) : -5]
                if key.startswith(dim + "/") or (dim == "overworld" and "/" not in key):
                    density[key] = convert(get("density_function", key), w, h)
        return dict(dimensions=settings, density=density, noises=noises)


if __name__ == "__main__":
    for profile, v in [("26.1", "26.1.2"), ("26.2", "26.2")]:
        terrain = read(v)
        if profile == "26.1" and any(read(patch) != terrain for patch in ("26.1", "26.1.1")):
            raise ValueError("26.1 patch routers differ")
        target = RES / f"portal-terrain-{profile}.json.gz"
        climate = json.loads(gzip.decompress(target.read_bytes()))
        terrain.update(biomes=climate["biomes"], tags=climate["tags"], profile=profile)
        target.write_bytes(gzip.compress(json.dumps(terrain, separators=(",", ":")).encode(), mtime=0))
        print(profile, len(terrain["density"]), len(terrain["noises"]))
