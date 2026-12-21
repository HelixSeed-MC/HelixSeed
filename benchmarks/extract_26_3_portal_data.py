"""Extract numeric portal sampler inputs from a local Vineflower 26.3 tree.

Only the default Overworld/Nether density graphs and portal biome predicates
are exported. The climate table is evaluated from the decompiled biome builder
using a short adapter for its interval and biome key types. No game JAR is run.
"""
import gzip
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

root = Path(sys.argv[1]).resolve()
data = root / "data/minecraft"
worldgen = data / "worldgen"
version = json.loads((Path(sys.argv[1]) / "version.json").read_text())["id"]
assert version in ("26.3", "26.4")
out = Path(__file__).resolve().parents[1] / f"GPULootSeedFinder/src/main/resources/portal-terrain-{version}.json.gz"


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def key(s):
    return s.removeprefix("minecraft:")


def climate_points():
    source = (root / "net/minecraft/world/level/biome/OverworldBiomeBuilder.java").read_text(encoding="utf-8")
    body = source[source.index("public final class OverworldBiomeBuilder"):
                  source.index("   public static DensityFunction deepDarkRegion")]
    body = body[:body.index("   public List<SpawnTargetPoint>")] + body[body.index("   private void addOffCoastBiomes"):]
    names = sorted(set(re.findall(r"Biomes\.(\w+)", body)))
    adapter = '''
import java.util.function.Consumer;
class Biome {}
record ResourceKey<T>(String id) {}
record Pair<A,B>(A a,B b) { static <A,B> Pair<A,B> of(A a,B b) { return new Pair<>(a,b); } }
class Climate {
    record Parameter(long min,long max) {
        static Parameter span(float a,float b) { return new Parameter(q(a),q(b)); }
        static Parameter span(Parameter a,Parameter b) { return new Parameter(a.min,b.max); }
        static Parameter point(float a) { return span(a,a); }
    }
    static long q(float x) { return (long)(x*10000f); }
    record ParameterPoint(Parameter[] ranges, long offset) {}
    static ParameterPoint parameters(Parameter a, Parameter b, Parameter c, Parameter d,
                                     Parameter e, Parameter f, float offset) {
        return new ParameterPoint(new Parameter[]{a,b,c,d,e,f},q(offset));
    }
}
class Biomes {
''' + "\n".join(f'    static final ResourceKey<Biome> {name} = new ResourceKey<>("{name.lower()}");' for name in names) + "\n}"
    runner = '''
    public static void main(String[] args) {
        var builder = new OverworldBiomeBuilder();
        Consumer<Pair<Climate.ParameterPoint, ResourceKey<Biome>>> out = pair -> {
            System.out.print(pair.b().id());
            for (var range : pair.a().ranges()) System.out.print("," + range.min() + "," + range.max());
            System.out.println("," + pair.a().offset());
        };
        builder.addOffCoastBiomes(out);
        builder.addInlandBiomes(out);
        builder.addUndergroundBiomes(out);
    }
}
'''
    # Imports must precede the public class for source-file mode.
    adapter_import, adapter_types = adapter.strip().split("\n", 1)
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "OverworldBiomeBuilder.java"
        src.write_text(adapter_import + "\n" + body + runner + adapter_types, encoding="utf-8")
        result = subprocess.run(["java", str(src)], text=True, capture_output=True, check=True)
    return [[fields[0], *map(int, fields[1:])] for row in result.stdout.splitlines() if (fields := row.split(","))]


def resolve_tag(ref):
    if not ref.startswith("#"):
        return [key(ref)]
    j = load(data / "tags/worldgen/biome" / (key(ref[1:]) + ".json"))
    return [name for v in j["values"] for name in resolve_tag(v if isinstance(v, str) else v["id"])]


shapes = {}
noises = {}


def collect(value):
    if isinstance(value, dict):
        if "noise" in value and isinstance(value["noise"], str):
            n = key(value["noise"])
            noises[n] = load(worldgen / "noise" / (n + ".json"))
        for v in value.values():
            collect(v)
    elif isinstance(value, list):
        for v in value:
            collect(v)
    elif isinstance(value, str) and value.startswith("minecraft:"):
        n = key(value)
        ref = worldgen / "density_function" / (n + ".json")
        if ref.is_file() and n not in shapes:
            shapes[n] = load(ref)
            collect(shapes[n])


dimensions = {}
for name in ("overworld", "nether"):
    settings = load(worldgen / "noise_settings" / (name + ".json"))
    dimensions[name] = {k: settings[k] for k in ("noise", "sea_level", "noise_router", "aquifers") if k in settings}
    collect(dimensions[name])

variants = {}
for f in (worldgen / "structure").glob("ruined_portal*.json"):
    variants[f.stem] = sorted(set(resolve_tag(load(f)["biomes"])))

payload = dict(dimensions=dimensions, density=shapes, noises=noises, biomes=climate_points(), tags=variants)
out.write_bytes(gzip.compress(json.dumps(payload, separators=(",", ":")).encode(), mtime=0))
print(out)
