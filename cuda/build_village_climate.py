"""Build the selected 26.x CUDA worker on Windows with CUDA 13, a JDK and Zig."""
import ast
import ctypes as c
import gzip
import hashlib
import itertools
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent / "GPULootSeedFinder"
RES = PROJECT / "src/main/resources"
CUDA = Path(os.environ["CUDA_PATH"])
JDK = Path(os.environ["JAVA_HOME"])
profile = int(os.environ.get("HELIXSEED_PROFILE","4"))
assert profile in (1,2,3,4)
data = json.loads(gzip.decompress((RES / f"portal-terrain-26.{profile}.json.gz").read_bytes()))
fanout = 6 if profile<=2 else 19
villages = json.loads((RES / "village-starts-26.4.json").read_bytes())
assert len(villages) == 5 and villages == json.loads((RES / "village-starts-26.3.json").read_bytes())
rows = []
caves = []
# RuinedPortal263.Variant order, excluding the Nether entry.
portal_tags = [data["tags"]["ruined_portal"+suffix] for suffix in
               ("", "_desert", "_jungle", "_swamp", "_mountain", "_ocean")]
cave_tags = []
deep_dark = []
pairs = set()
# Camp sets all choose from the same 10 horizontal tent footprints.
camp_biomes = {
    "bamboo_jungle", "birch_forest", "cherry_grove", "dappled_forest", "flower_forest",
    "forest", "meadow", "old_growth_pine_taiga", "old_growth_birch_forest", "old_growth_spruce_taiga",
    "pale_garden", "savanna", "snowy_taiga", "sparse_jungle", "swamp", "taiga",
    "windswept_forest", "wooded_badlands"
}
# Nine of the 180 vanilla tent templates have a higher center than the
# standard 8/9-block structures. Slots in this table are one-based.
tall_tents = {
    "old_growth_birch_forest": {10: 13}, "old_growth_pine_taiga": {1: 10},
    "snowy_taiga": {9: 10, 10: 12}, "sparse_jungle": {5: 13}, "swamp": {4: 10},
    "taiga": {8: 10}, "windswept_forest": {6: 11}, "wooded_badlands": {1: 11},
}
assert tall_tents.keys() <= camp_biomes
camp_group = {name: i+1 for i,name in enumerate(tall_tents)}
# The jigsaw ground level is one block above the template minimum.
camp_center = [[slots.get(i,8)//2-1 for i in range(1,11)] for slots in [{},*tall_tents.values()]]
# High bits of the same surface mask hold the chunk-center loot tags.
# The deep climate entries must never add another eligible biome.
beaches = {"beach", "snowy_beach"}
oceans = {"ocean", "cold_ocean", "deep_ocean", "deep_cold_ocean", "deep_frozen_ocean",
          "deep_lukewarm_ocean", "frozen_ocean", "lukewarm_ocean", "warm_ocean"}
# Complement of the 26.4 stronghold_biased_to tag in the Overworld.
stronghold_excluded = oceans | beaches | {
    "dappled_forest", "swamp", "mangrove_swamp", "stony_shore", "river", "frozen_river", "deep_dark"
}
assert max(camp_group.values()) < 32
for biome, *bounds in data["biomes"]:
    mask = sum(1 << i for i,v in enumerate(villages) if biome in v["biomes"])
    if biome in beaches:
        mask |= 32 | 64  # treasure and beached shipwreck
    if biome in oceans:
        mask |= 64
    if biome == "desert":
        mask |= 128
    if biome in {"bamboo_jungle", "jungle"}:
        mask |= 256
    if biome in {"snowy_taiga", "snowy_plains", "snowy_slopes"}:
        mask |= 512
    if biome == "swamp":
        mask |= 1024
    if biome in oceans:
        mask |= 2048
        if biome.startswith("deep_"):
            mask |= 4096
    if biome in {"dark_forest", "pale_garden"}:
        mask |= 8192
    if biome in {"taiga", "snowy_taiga", "old_growth_pine_taiga", "old_growth_spruce_taiga",
                 "old_growth_birch_forest", "jungle"}:
        mask |= 16384
    if biome in {"desert", "plains", "savanna", "snowy_plains", "taiga", "grove", "meadow",
                 "frozen_peaks", "jagged_peaks", "stony_peaks", "snowy_slopes", "cherry_grove"}:
        mask |= 32768
    portals = [i for i,tag in enumerate(portal_tags) if biome in tag]
    assert bounds[-1] == 0
    key = (biome, *bounds[:8], *bounds[10:12])
    if bounds[8:10] == [10000, 10000]:
        pairs.add(key)
    elif bounds[8:10] == [0, 0]:
        assert len(portals) == 1
        # Keep the low three bits for the portal variant. The other bits
        # describe columns used by monuments and mineshafts.
        surroundings = biome in oceans or biome in {"river", "frozen_river"}
        badlands = biome in {"badlands", "wooded_badlands", "eroded_badlands"}
        extra = (8 if surroundings else 0) | (16 if badlands else 0)
        if biome in ("frozen_ocean", "deep_frozen_ocean"):
            extra |= (1 if biome == "frozen_ocean" else 2) << 12
        if biome in camp_biomes:
            extra |= 32 | (camp_group.get(biome,0) << 6)
        if biome not in stronghold_excluded:
            extra |= 1 << 11
        rows.append((*key, mask, portals[0] | extra))
    else:
        assert not mask and bounds[8] >= 2000
        assert portals in ([], [0])
        cave_tags.append(1 if portals else 0)
        deep_dark.append(int(biome == "deep_dark"))
        assert (biome in stronghold_excluded) == (biome == "deep_dark")
        caves.append(bounds[:12])
assert pairs == {row[:-2] for row in rows}
# Vanilla traverses an ordered climate tree. On equal distances its previous
# leaf wins, otherwise the first leaf in traversal order wins. Bake the order
# into the data so the GPU can resolve ties without building a tree per seed.
def climate_order(items):
    def centers(box):
        return [int((lo+hi)/2) for lo,hi in zip(box[::2],box[1::2])]

    def key(box,axis):
        c = centers(box)
        return c[axis:] + c[:axis]

    if len(items) <= fanout:
        return sorted(items,key=lambda row: sum(map(abs,centers(row[0]))))
    size = fanout**math.floor(math.log(len(items)-0.01,fanout))
    best_cost = math.inf
    for axis in range(7):
        items.sort(key=lambda row:key(row[0],axis))
        groups = []
        cost = 0
        for i in range(0,len(items),size):
            group = items[i:i+size]
            box = tuple((min if j%2==0 else max)(v) for j,v in enumerate(zip(*(row[0] for row in group))))
            cost += sum(hi-lo for lo,hi in zip(box[::2],box[1::2]))
            groups.append((box, group))
        if cost < best_cost:
            best_cost, best, chosen = cost, groups, axis
    best.sort(key=lambda row:list(map(abs,key(row[0],chosen))))
    return [leaf for _,group in best for leaf in climate_order(group)]


order = climate_order([(tuple(r[1:]+[r[-1]]),r[0]) for r in data["biomes"]])
rank = {}
for i,(bounds,biome) in enumerate(order):
    rank.setdefault((biome,*bounds[:12]),i)
for i,row in enumerate(rows):
    rows[i] = (*row, *(rank[(*row[:9],depth,depth,*row[9:11])] for depth in (0,10000)))
cave_ranks = [rank[tuple(row[:13])] for row in data["biomes"] if row[9] not in (0,10000)]
assert len(cave_ranks) == len(caves) and len(order)<8192
# At both surface depths the quantized climate boxes form an exact partition.
# Build a dense grid over their endpoints, verifying completeness and uniqueness.
# The same grid works outside the covered range: clamping to the nearest
# outer cell minimizes every axis penalty simultaneously.
axes = (1, 3, 5, 7, 9)
cuts = [sorted({r[k+j] for r in rows for j in (0, 1)}) for k in axes]
cells = [None] * math.prod(len(edges)-1 for edges in cuts)
for row in rows:
    spans = [range(edges.index(row[k]), edges.index(row[k+1])) for k, edges in zip(axes, cuts)]
    for coords in itertools.product(*spans):
        index = 0
        for edges, coord in zip(cuts, coords):
            index = index * (len(edges)-1) + coord
        if cells[index] is not None:
            raise ValueError("Surface climate boxes overlap")
        cells[index] = row[11:15]  # village mask, portal tag and both vanilla tie ranks
if None in cells:
    raise ValueError("Surface climate partition has gaps")
boxes = b"".join(struct.pack("<H3h", *cell) for cell in cells)


def surface_lookup():
    code = ["__device__ const short *surfaceCell(const short *table,const int *p,unsigned long long &d) {",
            "    int index=0; d=0;"]
    for axis, edges in enumerate(cuts):
        tests = "+".join(f"(p[{axis}]>={v})" for v in edges[1:-1])
        code.append(f"    index=index*{len(edges)-1}+{tests};")
        code.append(f"    d+=penalty(p[{axis}],{edges[0]},{edges[-1]});")
    return "\n".join(code + ["    return table+4*index;", "}\n"])

def projected_tags():
    # Existential projection of the complete table. Unknown axes may take
    # ANY value. A missing bit proves impossibility even at a clamped edge.
    shape = [len(edges)-1 for edges in cuts]
    code = []
    for name, axes in (("Temperature", (0,)), ("Climate", (0, 1)),
                       ("Land", (2,)), ("Erosion", (3,))):
        flags = [0] * math.prod(shape[i] for i in axes)
        for coords, cell in zip(itertools.product(*map(range, shape)), cells):
            index = 0
            for i in axes:
                index = index * shape[i] + coords[i]
            flags[index] |= cell[0]
        code.append(f"__constant__ unsigned short allow{name}[]={{" + ",".join(map(str, flags)) + "};")
        code.append(f"__device__ int possible{name}(int x,int y) {{ int i=0;")
        for v, i in zip(("x", "y"), axes):
            terms = "+".join(f"({v}>={cut})" for cut in cuts[i][1:-1])
            code.append(f"    i=i*{shape[i]}+{terms};")
        code.append(f"    return allow{name}[i]; }}")
    return "\n".join(code) + "\n"

def salts(s):
    return ",".join(hex(n)+"ULL" for n in struct.unpack(">QQ", hashlib.md5(s.encode()).digest()))


layers = []
starts = []
names = ["offset", "temperature", "vegetation", "continentalness", "erosion", "ridge"]
names.extend(k for k in data["noises"] if k.startswith(("jagged", "spaghetti", "pillar", "cave_", "noodle")))
names.extend(k for k in data["noises"] if k.startswith("aquifer_"))
# NoiseData.SURFACE is only needed after terrain generation. Keep it
# separate so other kernels retain their existing shared memory layout.
data["noises"]["surface"] = dict(base_octave=-6, base_amplitude=1., octave_count=3)
ice_names = ["iceberg_surface","iceberg_pillar","iceberg_pillar_roof"]
for name,count in zip(ice_names,[3,4,1]):
    data["noises"][name] = dict(base_octave=-3 if count==1 else -6,base_amplitude=1.,octave_count=count)
for name in names + ["surface"] + ice_names:
    spec = data["noises"][name]
    count = spec.get("octave_count",1)
    assert spec.get("normalize","enabled") in ("enabled","legacy")
    scale = spec["base_amplitude"] * (2**(count-1)/(2**count-1))
    amps = [math.ldexp(scale,-i)*m for i,m in enumerate(spec.get("amplitude_modifiers",[1.]*count))]
    variance = target = 0.
    for a in amps:
        target += abs(a)
        sd = a*0.2702247831245211
        variance += sd*sd
    factor = target/3/(math.sqrt(variance)*math.sqrt(2))
    if spec.get("normalize")=="legacy":
        active=[i for i,a in enumerate(amps) if a]
        factor=(0.5/3)/(0.1*(1+1/(active[-1]-active[0]+1)))
    if name in ice_names or name=="surface":
        # These entries come directly from NoiseData.register. Unlike the
        # serialized noise data they still need NormalNoise.createParity.
        factor = (0.5/3)/(0.1*(1+1/count))
    for i,amp in enumerate(amps):
        if not amp:
            continue
        octave = spec["base_octave"]+i
        for right,mult in enumerate((1.,1.0181268882175227)):
            frequency = math.ldexp(mult,octave)
            value = struct.unpack("f",struct.pack("f",factor*amp))[0]
            layers.append("{"+salts("minecraft:"+name)+","+salts("octave_"+str(octave))
                          +f",{frequency.hex()},{value.hex()}f,{right}"+"}")
    starts.append(len(layers))
ice_layers = layers[starts[-4]:]
layers = layers[:starts[-4]]
starts = starts[:-3]
surface_layers = layers[starts[-2]:]
layers = layers[:starts[-2]]
starts.pop()
# Per-corner shared workspace and octave ranges used by columnsXZ.
assert starts[:7] == [6, 10, 14, 32, 40, 46, 78] and len(layers) <= 144
assert names[6] == "jagged"
prefix = """
struct Layer { unsigned long long name0,name1,salt0,salt1; double freq; float amp; int right; };
__constant__ Layer layers[]={%s};
__constant__ int starts[]={%s};
#define LAYERS %d
""" % (",\n".join(layers), ",".join(map(str,starts)), starts[5])
prefix += "__constant__ Layer beachLayers[]={"+",".join(surface_layers)+"};\n"
# Static temperature variation uses fixed legacy simplex shuffles.
def ice_permutations(seed, count):
    state = seed ^ 0x5deece66d
    def draw(n):
        nonlocal state
        while True:
            state = (state*0x5deece66d+11) & ((1<<48)-1)
            k = state >> 17
            if n & (n-1) == 0:
                return k*n >> 31
            if k-k%n+n-1 < 1<<31:
                return k%n
    for _ in range(count):
        for _ in range(6):
            draw(1)
        p = list(range(256))
        for i in range(256):
            j = i + draw(256-i)
            p[i],p[j] = p[j],p[i]
        yield "{"+",".join(map(str,p))+"}"

prefix += "__constant__ Layer iceLayers[]={"+",".join(ice_layers)+"};\n"
prefix += "__constant__ unsigned char icePerm[][256]={"+",".join(
    [*ice_permutations(3456,3), *ice_permutations(2345,1)])+"};\n"
prefix += "#define AQUIFER_START %d\n" % starts[next(i for i,n in enumerate(names) if n.startswith("aquifer_")) - 1]
# The cooperative height kernel stores one weighted value per density
# octave, from the end of jaggedness up to the first aquifer stack.
axes = [axis for axis in range(7, len(names)) if not names[axis].startswith("aquifer_")
        for _ in range(starts[axis-1], starts[axis])]
prefix += "#define DENSITY_START %d\n" % starts[6]
prefix += "__constant__ unsigned char densityAxes[]={"+",".join(map(str,axes))+"};\n"
# Flatten the nested overworld splines into constant memory. Negative child
# indices denote a literal so CUDA never needs a dynamic allocation.
nodes, knots = [], []
def literal(x):
    return float(x).hex()+"f"


def spline(spec, level=0):
    assert level < 4
    axis = ["continents","erosion","ridges","ridges_folded"].index(spec["coordinate"].split("/")[-1])
    points = []
    for p in spec["points"]:
        val = p["value"]
        child = spline(val,level+1) if isinstance(val,dict) else -1
        points.append("{%s,%s,%s,%d}" % (literal(p["location"]),literal(p["derivative"]),
                                         literal(val if child < 0 else 0),child))
    nodes.append("{%d,%d,%d}" % (axis,len(knots),len(points)))
    knots.extend(points)
    return len(nodes)-1


for field in ("offset","factor","jaggedness"):
    if profile<=2:
        from early_density import spline_root
        profile_spline=spline_root(data["density"]["overworld/"+field])
        prefix += "#define %s_ROOT %d\n" % (field.upper(),spline(profile_spline))
        continue
    expr = data["density"]["overworld/"+field]["input"]["second"]
    if field == "offset":
        assert expr["left"] == -0.50375
        expr = expr["right"]
    prefix += "#define %s_ROOT %d\n" % (field.upper(),spline(expr["spline"]))
prefix += """
struct Node { int axis,start,count; };
struct Knot { float x,slope,val; int child; };
__constant__ Node nodes[]={%s};
__constant__ Knot knots[]={%s};
__constant__ int caves[][12]={%s};
__constant__ unsigned long long terrainHash[]={%s};
#define TOTAL_LAYERS %d
""" % (",".join(nodes),",".join(knots),",".join("{"+",".join(map(str,row))+"}" for row in caves),
       salts("minecraft:terrain"),len(layers))
prefix += "__constant__ int portalCaves[]={"+",".join(map(str,cave_tags))+"};\n"
# Legacy Perlin instances consume 262 Java random draws when no bounded
# draw repeats. The device replays the affected stack on any rejection.
steps = []
mul, add = 1, 0
for _ in range(40):
    steps.append("{%#xULL,%#xULL}" % (mul, add))
    for _ in range(262):
        mul, add = (mul * 0x5deece66d) % (1 << 48), (add * 0x5deece66d + 11) % (1 << 48)
prefix += "__constant__ unsigned long long legacySteps[][2]={"+",".join(steps)+"};\n"
nether_spec = data["noises"]["nether/temperature"]
assert nether_spec == data["noises"]["nether/vegetation"]
if profile<=2:
    assert nether_spec["amplitude_modifiers"]==[1.,1.] and nether_spec["normalize"]=="legacy"
else:
    assert set(nether_spec) == {"base_amplitude","base_octave","octave_count"}
assert nether_spec["base_octave"] == -7 and nether_spec["octave_count"] == 2
amp = nether_spec["base_amplitude"]
weights = [amp*(2/3), amp*(2/3)/2]
factor = sum(weights)/3/(math.sqrt(sum((0.2702247831245211*a)**2 for a in weights))*math.sqrt(2.0))
if profile<=2:
    factor=(.5/3)/(.1*1.5)
prefix += "#define NETHER_AMP "+(factor*amp).hex()+"f\n"
for i,name in enumerate(names):
    prefix += "#define N_%s %d\n" % (name,i)
# Xoroshiro state transitions are linear over GF(2). Each blended layer
# normally consumes 3 offsets and 256 draws. Tabulate the start state for
# each layer, transposed so adjacent CUDA lanes read adjacent jump pairs.
# Any rejected bound triggers a replay of the unpartitioned RNG stream.
def advance_layer(a, b):
    mask = (1 << 64) - 1
    for _ in range(259):
        b ^= a
        a = (((a << 49) | (a >> 15)) ^ b ^ (b << 21)) & mask
        b = ((b << 28) | (b >> 36)) & mask
    return a, b


basis = [(1 << i,0) for i in range(64)] + [(0,1 << i) for i in range(64)]
jumps = []
for _ in range(40):
    jumps.append(basis)
    basis = [advance_layer(*pair) for pair in basis]
prefix += "__device__ const unsigned long long jumps[128][40][2]={"
for row in zip(*jumps):
    prefix += "{" + ",".join("{%#xULL,%#xULL}" % pair for pair in row) + "},"
prefix += "};\n"
prefix += "__constant__ unsigned char campCenters[][10]={" + ",".join(
    "{" + ",".join(map(str,row)) + "}" for row in camp_center) + "};\n"
prefix += "__constant__ int deepDark[]={"+",".join(map(str,deep_dark))+"};\n"
prefix += "__constant__ int caveRank[]={"+",".join(map(str,cave_ranks))+"};\n"
prefix += "__constant__ unsigned long long aquiferHash[]={"+salts("minecraft:aquifer")+"};\n"
prefix += "__constant__ unsigned char shuffleReject[]={" + ",".join(str((1 << 32) % n) for n in range(256,0,-1)) + "};\n"
# Use the same town pool weights and portal sizes as the CPU classifier.
# verify_point_templates264.py checks the portal table against vanilla NBT.
town_sizes = []
town_offsets = [0]
for village in villages:
    for weight, width, length in village["pool"]:
        town_sizes.extend([(width, length)] * weight)
    town_offsets.append(len(town_sizes))
native_header = (HERE.parent/"native/direct_generation264.h").read_text()
shape_table = native_header.split("Shape portals[]", 1)[1].split("=", 1)[1].split(";", 1)[0].strip()
shapes = ast.literal_eval(shape_table.replace("{", "[").replace("}", "]"))
assert len(shapes) == 13
prefix += "__constant__ int townBegin[]={" + ",".join(map(str, town_offsets)) + "};\n"
prefix += "__device__ const unsigned char townPiece[][2]={" + ",".join(
    "{%d,%d}" % row for row in town_sizes) + "};\n"
prefix += "__constant__ unsigned char portalSize[][3]={" + ",".join(
    "{%d,%d,%d}" % tuple(row[:3]) for row in shapes) + "};\n"
# Version-specific climate leaves for block biome filters. The two
# versions share surface boxes, but 26.3 includes upper endpoints.
prior = data if profile<4 else json.loads(gzip.decompress((RES/"portal-terrain-26.3.json.gz").read_bytes()))
all_biomes=json.loads(gzip.decompress((RES/"portal-terrain-26.4.json.gz").read_bytes()))["biomes"]
labels = sorted({r[0] for r in all_biomes}) + [
    "nether_wastes","soul_sand_valley","crimson_forest","warped_forest","basalt_deltas",
    "the_end","end_highlands","end_midlands","small_end_islands","end_barrens"]
assert len(labels)<=128 and [l.strip().strip('",') for l in (HERE/"biome_names.h").read_text().splitlines() if l.strip().startswith('"')] == labels
def biome_tables():
    out = ["#define B_"+name.upper()+" "+str(i) for i,name in enumerate(labels)]
    for version,source in [(3,prior),(4,data)]:
        leaves=climate_order([(tuple(r[1:]+[r[-1]]),r[0]) for r in source["biomes"]])
        ranks={(name,*box[:12]):i for i,(box,name) in enumerate(leaves)}
        assert len(leaves)<8192
        # Order the surface records by the rank used by the shared GPU lookup.
        indices=[0]*len(order)
        for i,(box,name) in enumerate(order):
            if box[8] in (0,10000):
                indices[i]=ranks[name,*box[:12]]
        out.append("__device__ const unsigned short filterRanks%d[]={%s};"%(version,",".join(map(str,indices))))
        entries=[]
        for i,(box,name) in enumerate(leaves):
            entries.append("{"+",".join(map(str,[*box[:12],labels.index(name),i]))+"}")
        out.append("__device__ const short filterLeaves%d[][14]={%s};"%(version,",".join(entries)))
        ids=[i for i,(box,name) in enumerate(leaves) if box[8] not in (0,10000)]
        out.append("__constant__ int filterCaves%d[]={%s};"%(version,",".join(map(str,ids))))
    return "\n".join(out)+"\n"
prefix += biome_tables()
prefix += "__constant__ int ringPreferred[]={"+",".join(str(int(b not in stronghold_excluded)) for b in labels)+"};\n"

# NoiseSpawnFinder accumulates angles in float and takes sin/cos in double.
# Precompute both ordered rings once so device rounding cannot move a block.
import math, struct
def spawn_offsets(step, limit):
    def single(x):
        return struct.unpack("f",struct.pack("f",x))[0]
    for radius in range(step,limit+1,step):
        angle=0.
        while angle<=math.tau:
            yield int(math.sin(angle)*radius),int(math.cos(angle)*radius)
            angle=single(angle+single(step/radius))
for name,points in [("spawnWide",[(0,0),*spawn_offsets(512,2048)]),
                    ("spawnNear",list(spawn_offsets(32,512)))]:
    prefix += "__device__ const short "+name+"[][2]={"+",".join("{%d,%d}"%pt for pt in points)+"};\n"

climate = (HERE/"village_climate.cu").read_text().replace("// SURFACE_LOOKUP", surface_lookup() + projected_tags())
kernels = ("stronghold_layout.h", "village_terrain.cu", "village_height.cu", "portal_terrain.cu", "portal_aquifer.cu",
           "portal_point.h", "portal_projection.cu", "portal_buried.cu", "presence.cu",
           "biome_gate.cu", "structure_starts.cu", "structure_details.cu",
           "nether_starts.cu", "end_city.cu", "stronghold.cu", "portal_loot.cu",
           "chest264.cu", "biome_filters.cu", "trial_columns.inc", "stronghold_eyes.cu", "linked_plan.h", "linked_placement.cu",
           "full_scan.h", "full_scan.cu")
body="\n".join((HERE/name).read_text() for name in kernels)
if profile<=2:
    from early_density import corners
    scales,sampler=corners(data)
    body=body.replace("// EARLY_SCALES",scales).replace("// EARLY_DENSITY",sampler)
source = (f"#define PROFILE {profile}\n" + prefix + climate + body).encode()
bin_dir = CUDA/"bin/x64"
dll_dir = os.add_dll_directory(str(bin_dir))
rtc = c.CDLL(str(next(bin_dir.glob("nvrtc64*.dll"))))


def compile_cuda(arch, kind):
    program = c.c_void_p()
    assert rtc.nvrtcCreateProgram(c.byref(program),source,b"village.cu",0,None,None)==0
    options = (c.c_char_p*3)(b"--std=c++17",b"--fmad=false",b"--gpu-architecture="+arch)
    if rtc.nvrtcCompileProgram(program,len(options),options):
        size = c.c_size_t()
        rtc.nvrtcGetProgramLogSize(program,c.byref(size))
        log = c.create_string_buffer(size.value)
        rtc.nvrtcGetProgramLog(program,log)
        raise RuntimeError(log.value.decode())
    size = c.c_size_t()
    assert getattr(rtc,"nvrtcGet"+kind+"Size")(program,c.byref(size))==0
    image = c.create_string_buffer(size.value)
    assert getattr(rtc,"nvrtcGet"+kind)(program,image)==0
    rtc.nvrtcDestroyProgram(c.byref(program))
    return image.raw


out = Path(os.environ.get("HELIXSEED_CUDA_OUT", PROJECT/"target/classes/cuda"))
out.mkdir(parents=True,exist_ok=True)
with tempfile.TemporaryDirectory() as tmp:
    with (Path(tmp)/"village_data.h").open("w") as header:
        fingerprint = hashlib.sha256((RES/"portal-terrain-26.4.json.gz").read_bytes()
                                     + (RES/"village-starts-26.3.json").read_bytes()).digest()
        for name,blob in [("fingerprint",fingerprint),("boxes",boxes),("binary",compile_cuda(b"sm_120","CUBIN")),
                          ("ptx",compile_cuda(b"compute_75","PTX"))]:
            header.write(f"#define WORLD_PROFILE {profile}\n" if name=="fingerprint" else "")
            header.write("static const unsigned char "+name+"[]={\n")
            for i in range(0,len(blob),32):
                header.write(",".join(map(str,blob[i:i+32]))+",\n")
            header.write("};\n")
    subprocess.run([os.environ.get("ZIG","zig"),"cc","-march=baseline","-O3","-c","-fno-stack-protector",HERE/"village_jni.c",
                    "-I",tmp,"-I",CUDA/"include","-I",JDK/"include","-I",JDK/"include/win32",
                    "-o",Path(tmp)/"worker.obj"],check=True)
    # Link the driver API directly, without depending on the toolkit's MSVC runtime.
    definition = Path(tmp)/"nvcuda.def"
    exports = ("cuInit cuDeviceGet cuDevicePrimaryCtxRetain cuCtxSetCurrent cuModuleLoadData "
               "cuModuleGetFunction cuMemAlloc_v2 cuMemcpyHtoD_v2 cuLaunchKernel cuMemcpyDtoH_v2 "
               "cuMemFree_v2 cuStreamCreate cuStreamSynchronize cuEventCreate cuEventRecord "
               "cuEventElapsedTime_v2 cuMemsetD32Async cuMemcpyDtoHAsync_v2")
    definition.write_text("LIBRARY nvcuda.dll\nEXPORTS\n" + exports.replace(" ", "\n"))
    driver = Path(tmp)/"nvcuda.lib"
    subprocess.run([os.environ.get("ZIG","zig"),"lld-link","/lib","/machine:x64",
                    "/def:"+str(definition),"/out:"+str(driver)], check=True)
    subprocess.run([os.environ.get("ZIG","zig"),"c++","-march=baseline","-std=c++20","-O3","-DNDEBUG","-shared",
                    HERE/"chest_neighbors.cpp",Path(tmp)/"worker.obj",driver,"-lbcrypt",
                    "-o",out/f"village26{profile}.dll"],check=True)
