package GPULootSeedFinder.loot12111;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.UncheckedIOException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.zip.GZIPInputStream;

final class PortalTerrain263 implements RuinedPortal263.Terrain {
    private record Data(JsonObject json, ClimateNode overworld, SurfaceIndex surface, Map<String, Set<String>> portalBiomes) {
        Data(JsonObject json, boolean exclusiveMax, int fanout) {
            this(json, build(points(json.getAsJsonArray("biomes"), exclusiveMax),fanout), surfaceIndex(json, exclusiveMax, fanout), tags(json.getAsJsonObject("tags")));
        }
    }

    // In the bundled overworld climates every surface box occurs twice, at
    // depths 0 and 1. Its closer copy adds the same squared depth penalty
    // as every other surface box. A strictly worse horizontal match therefore
    // cannot win at any Y. Cave boxes can only eliminate further matches.
    private record SurfaceIndex(ClimateNode root, Set<String> otherBiomes) {}

    private static SurfaceIndex surfaceIndex(JsonObject json, boolean exclusiveMax, int fanout) {
        var surface = new ArrayList<ClimateNode>();
        var pairs = new HashMap<String, Integer>();
        var others = new HashSet<String>();
        for (var node : points(json.getAsJsonArray("biomes"), exclusiveMax)) {
            long[] bounds = node.bounds;
            long depth = bounds[8];
            if (depth != bounds[9] || (depth != 0 && depth != 10000)) {
                others.add(node.biome);
                continue;
            }
            bounds[8] = bounds[9] = 0;
            String key = node.biome + java.util.Arrays.toString(bounds);
            pairs.merge(key, depth == 0 ? 1 : 2, (a, b) -> a | b);
            if (depth == 0) surface.add(node);
        }
        if (surface.isEmpty() || pairs.values().stream().anyMatch(mask -> mask != 3)) return null;
        return new SurfaceIndex(build(surface,fanout), others);
    }

    boolean possibleSurfaceBiome(int quartX, int quartZ, Set<String> allowed) {
        var index = data.surface;
        if (index == null || !java.util.Collections.disjoint(index.otherBiomes, allowed)) return true;
        long[] point = new long[7];
        // Only depth (axis 4) depends on Y in the supported 26.x climate routers.
        for (int i = 0; i < climate.length; i++)
            if (i != 4) point[i] = (long) (climate[i].sample(quartX << 2, 0, quartZ << 2) * 10000f);
        var best = index.root.nearest(point, null);
        return allowed.contains(best.biome) || index.root.hasMatch(point, best.distance(point), allowed, true);
    }

    private static final class V261 { static final Data DATA = new Data(load("26.1"), false, 6); }
    private static final class V262 { static final Data DATA = new Data(load("26.2"), false, 6); }
    private static final class V263 { static final Data DATA = new Data(load("26.3"), false, 19); }
    private static final class V264 { static final Data DATA = new Data(load("26.4"), true, 19); }
    private final Data data;

    private final boolean nether;
    private final int minY, height, seaLevel;
    private final JsonObject settings;
    private final Density263 density;
    private final Noise263 noise;
    private Density263.Field base;
    private final Density263.Field[] climate;
    private Aquifer263 aquifer;
    private final Map<Long, Column> columns = new HashMap<>();
    private ClimateNode lastBiome;

    PortalTerrain263(long seed, boolean nether, String version) {
        data = switch (version) {
            case "26.1", "26.1.1", "26.1.2" -> V261.DATA;
            case "26.2" -> V262.DATA;
            case "26.3" -> V263.DATA;
            case "26.4", "26.4.1" -> V264.DATA;
            default -> throw new IllegalArgumentException("Unsupported terrain version " + version);
        };
        this.nether = nether;
        settings = data.json.getAsJsonObject("dimensions").getAsJsonObject(nether ? "nether" : "overworld");
        JsonObject bounds = settings.getAsJsonObject("noise");
        minY = bounds.get("min_y").getAsInt();
        height = bounds.get("height").getAsInt();
        seaLevel = settings.get("sea_level").getAsInt();
        noise = new Noise263(seed, nether, data.json.getAsJsonObject("noises"));
        density = new Density263(data.json.getAsJsonObject("density"), noise);
        var router = settings.getAsJsonObject("noise_router");
        String[] climateNames = {"temperature", "vegetation", "continents", "erosion", "depth", "ridges"};
        climate = new Density263.Field[climateNames.length];
        for (int i = 0; i < climate.length; i++)
            climate[i] = density.compile(router.get(climateNames[i]));
    }

    private void prepareTerrain() {
        if (base != null) return;
        base = density.compile(settings.getAsJsonObject("noise_router").get("final_density"));
        aquifer = nether ? null : new Aquifer263(settings.getAsJsonObject("aquifers"), density, noise, seaLevel);
    }

    @Override
    public int minY() {
        return minY;
    }
    @Override
    public int surfaceY(int x, int z, boolean oceanFloor) {
        Column c = column(x, z);
        for (int i = height - 1; i >= 0; i--)
            if (c.opaque(i, oceanFloor))
                return minY + i;
        return minY - 1;
    }
    @Override
    public boolean isOpaque(int x, int y, int z, boolean oceanFloor) {
        return y >= minY && y < minY + height && column(x, z).opaque(y - minY, oceanFloor);
    }

    private Column column(int x, int z) {
        prepareTerrain();
        return columns.computeIfAbsent(Density263.columnKey(x, z), k -> new Column(x, z));
    }

    private final class Column {
        private final byte[] values = new byte[height];
        private final int x, z, ceiling;
        Column(int x, int z) {
            this.x = x;
            this.z = z;
            ceiling = aquifer == null ? 0 : aquifer.samplingCeiling(x, z);
        }
        boolean opaque(int index, boolean oceanFloor) {
            byte material = values[index];
            if (material == 0) {
                int y = minY + index;
                float density = base.sample(x, y, z);
                byte block = aquifer != null ? aquifer.material(x, y, z, density, ceiling)
                    : density > 0            ? Aquifer263.SOLID
                    : y < seaLevel           ? Aquifer263.LAVA
                                             : Aquifer263.AIR;
                material = (byte) (block + 1);
                values[index] = material;
            }
            return oceanFloor ? material == Aquifer263.SOLID + 1 : material != Aquifer263.AIR + 1;
        }
    }

    @Override
    public boolean allows(RuinedPortal263.Variant variant, int quartX, int quartY, int quartZ) {
        if (nether)
            return variant == RuinedPortal263.Variant.NETHER;
        return data.portalBiomes.get(variant.id).contains(overworldBiome(quartX, quartY, quartZ));
    }

    private long[] climatePoint(int quartX, int quartY, int quartZ) {
        long[] point = new long[7];
        for (int i = 0; i < climate.length; i++)
            point[i] = (long) (climate[i].sample(quartX << 2, quartY << 2, quartZ << 2) * 10000f);
        return point;
    }

    enum Match { YES, NO, TIE }

    // Called only for a unique matching 26.4 surface group with zero
    // horizontal penalty. At depth <= 999 the depth-zero copy strictly beats
    // every cave (minimum depth 2000), including the exclusive upper endpoint.
    // Depth is a decreasing Y gradient plus a column-constant offset. A solid
    // block just below the first qualifying quart proves the actual surface
    // is high enough. An inconclusive sample falls back to full projection.
    boolean provesSurfaceStart(int x, int z) {
        int lo = minY >> 2, hi = (minY + height) >> 2;
        while (lo < hi) {
            int mid = (lo + hi) >> 1;
            float depth = climate[4].sample(x & ~3, mid << 2, z & ~3);
            if ((long)(depth * 10000f) <= 999) hi = mid;
            else lo = mid + 1;
        }
        if (lo >= (minY + height) >> 2) return false;
        if (lo == minY >> 2) return true;
        prepareTerrain();
        return base.sample(x, (lo << 2) - 1, z) > 0;
    }

    Match villageBiome(int x, int z, Set<String> allowed) {
        return matchesBiome(x, surfaceY(x, z, false) + 1, z, allowed);
    }

    // Only the temperature and humidity axes vary in the Nether. Compare
    // vanilla's five quantized distances after subtracting the common t²+h².
    Match netherMatch(int x, int z, boolean valley) {
        long t = (long)(climate[0].sample(x & ~3, 0, z & ~3) * 10000f);
        long h = (long)(climate[1].sample(x & ~3, 0, z & ~3) * 10000f);
        long soulSand = 25000000L + 10000L*h;
        long basalt = 28062500L + 10000L*t;
        long crimson = 16000000L - 8000L*t;
        long warped = 39062500L - 10000L*h;
        long desired = valley ? soulSand : basalt;
        long other = Math.min(Math.min(0L, crimson), Math.min(warped, valley ? basalt : soulSand));
        return desired < other ? Match.YES : desired > other ? Match.NO : Match.TIE;
    }

    Match matchesBiome(int x, int y, int z, Set<String> allowed) {
        var point = climatePoint(x >> 2, y >> 2, z >> 2);
        // Keep lastBiome untouched. If an equally close box could change the
        // answer, replay the original sequence with its previous-biome hints.
        var best = data.overworld.nearest(point, null);
        boolean valid = allowed.contains(best.biome);
        if (data.overworld.hasMatch(point, best.distance(point), allowed, !valid)) return Match.TIE;
        return valid ? Match.YES : Match.NO;
    }

    boolean columnAllows(int quartX, int quartZ, Set<String> allowed) {
        for (int y = minY >> 2; y <= (minY + height - 1) >> 2; y++)
            if (allowed.contains(overworldBiome(quartX, y, quartZ))) return true;
        return false;
    }

    String overworldBiome(int quartX, int quartY, int quartZ) {
        lastBiome = data.overworld.nearest(climatePoint(quartX, quartY, quartZ), lastBiome);
        return lastBiome.biome;
    }

    private static JsonObject load(String version) {
        try (var in = PortalTerrain263.class.getResourceAsStream("/portal-terrain-" + version + ".json.gz")) {
            if (in == null)
                throw new IllegalStateException("Missing default " + version + " portal sampler data");
            try (var reader = new InputStreamReader(new GZIPInputStream(in), StandardCharsets.UTF_8)) {
                return JsonParser.parseReader(reader).getAsJsonObject();
            }
        } catch (IOException e) {
            throw new UncheckedIOException(e);
        }
    }

    private static Map<String, Set<String>> tags(JsonObject tags) {
        Map<String, Set<String>> all = new HashMap<>();
        for (var e : tags.entrySet()) {
            Set<String> biomes = new HashSet<>();
            for (var biome : e.getValue().getAsJsonArray())
                biomes.add(biome.getAsString());
            all.put(e.getKey(), Set.copyOf(biomes));
        }
        return Map.copyOf(all);
    }

    private static List<ClimateNode> points(JsonArray raw, boolean exclusiveMax) {
        List<ClimateNode> points = new ArrayList<>();
        for (var e : raw) {
            var row = e.getAsJsonArray();
            long[] bounds = new long[14];
            for (int i = 0; i < 12; i++)
                bounds[i] = row.get(i + 1).getAsLong();
            bounds[12] = bounds[13] = row.get(13).getAsLong();
            points.add(new ClimateNode(bounds, row.get(0).getAsString(), List.of(), exclusiveMax));
        }
        return points;
    }
    private record ClimateNode(long[] bounds, String biome, List<ClimateNode> children, boolean exclusiveMax) {
        long center(int axis) {
            return (bounds[2 * axis] + bounds[2 * axis + 1]) / 2;
        }
        long cost() {
            long sum = 0;
            for (int i = 0; i < 7; i++)
                sum += bounds[2 * i + 1] - bounds[2 * i];
            return sum;
        }
        long magnitude() {
            long sum = 0;
            for (int i = 0; i < 7; i++)
                sum += Math.abs(center(i));
            return sum;
        }
        long distance(long[] point) {
            long total = 0;
            for (int i = 0; i < 7; i++) {
                // Climate.Parameter.distance changed in 26.4, including for
                // single-point ranges. Keep raw bounds for vanilla tree sorting.
                long above = point[i] - bounds[i * 2 + 1] + (exclusiveMax ? 1 : 0);
                long d = above > 0 ? above : Math.max(0, bounds[i * 2] - point[i]);
                total += d * d;
            }
            return total;
        }
        boolean hasMatch(long[] point, long limit, Set<String> allowed, boolean wanted) {
            if (biome != null) return allowed.contains(biome) == wanted;
            for (ClimateNode child : children)
                if (child.distance(point) <= limit && child.hasMatch(point, limit, allowed, wanted)) return true;
            return false;
        }
        ClimateNode nearest(long[] point, ClimateNode best) {
            if (biome != null)
                return this;
            long dist = best == null ? Long.MAX_VALUE : best.distance(point);
            for (ClimateNode child : children)
                if (child.distance(point) < dist) {
                    ClimateNode candidate = child.nearest(point, best);
                    long next = candidate.distance(point);
                    if (next < dist) {
                        dist = next;
                        best = candidate;
                    }
                }
            return best;
        }
    }
    private static ClimateNode branch(List<ClimateNode> points) {
        long[] bounds = points.get(0).bounds.clone();
        for (ClimateNode node : points)
            for (int i = 0; i < 14; i += 2) {
                bounds[i] = Math.min(bounds[i], node.bounds[i]);
                bounds[i + 1] = Math.max(bounds[i + 1], node.bounds[i + 1]);
            }
        return new ClimateNode(bounds, null, List.copyOf(points), points.get(0).exclusiveMax);
    }
    private static Comparator<ClimateNode> order(int axis, boolean absolute) {
        return (a, b) -> {
            for (int i = 0; i < 7; i++) {
                int d = (axis + i) % 7;
                long u = a.center(d), v = b.center(d);
                int cmp = Long.compare(absolute ? Math.abs(u) : u, absolute ? Math.abs(v) : v);
                if (cmp != 0)
                    return cmp;
            }
            return 0;
        };
    }
    private static ClimateNode build(List<ClimateNode> points, int fanout) {
        if (points.size() == 1)
            return points.get(0);
        if (points.size() <= fanout) {
            points.sort(Comparator.comparingLong(ClimateNode::magnitude));
            return branch(points);
        }
        int size = (int) Math.pow(fanout, Math.floor(Math.log(points.size() - 0.01) / Math.log(fanout)));
        long bestCost = Long.MAX_VALUE;
        List<ClimateNode> best = null;
        int bestAxis = 0;
        for (int axis = 0; axis < 7; axis++) {
            points.sort(order(axis, false));
            List<ClimateNode> groups = new ArrayList<>();
            for (int i = 0; i < points.size(); i += size)
                groups.add(branch(points.subList(i, Math.min(i + size, points.size()))));
            long cost = groups.stream().mapToLong(ClimateNode::cost).sum();
            if (cost < bestCost) {
                best = groups;
                bestCost = cost;
                bestAxis = axis;
            }
        }
        best.sort(order(bestAxis, true));
        return branch(best.stream().map(g -> build(new ArrayList<>(g.children),fanout)).toList());
    }
}
