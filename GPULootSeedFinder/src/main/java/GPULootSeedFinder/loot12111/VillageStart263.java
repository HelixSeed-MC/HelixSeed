package GPULootSeedFinder.loot12111;

import com.google.gson.JsonParser;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.UncheckedIOException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Random;
import java.util.Set;
import java.util.HashSet;

/** Start selection for the five default 26.3 village variants. */
public final class VillageStart263 {
    private record Footprint(int weight, int width, int depth) {}
    private record Variant(String id, Set<String> biomes, List<Footprint> pool, int totalWeight) {
        Footprint choose(Random random) {
            int pick = random.nextInt(totalWeight);
            for (Footprint piece : pool) {
                pick -= piece.weight();
                if (pick < 0) return piece;
            }
            throw new IllegalStateException("Invalid village start pool");
        }
    }

    private static final List<Variant> VARIANTS = load();

    private VillageStart263() {}

    /** Returns the selected village variant, or "-" if this chunk has no village start. */
    public static String variant(long seed, int chunkX, int chunkZ) {
        return variant(seed, chunkX, chunkZ, "26.3");
    }

    public static String variant(long seed, int chunkX, int chunkZ, String version) {
        return variant(seed, chunkX, chunkZ, version, -1);
    }

    public static String variant(long seed, int chunkX, int chunkZ, String version, int gpuMask) {
        if (gpuMask == 0) return "-";
        int regionX = Math.floorDiv(chunkX, 34);
        int regionZ = Math.floorDiv(chunkZ, 34);
        Random placement = new Random(seed + 341873128712L * regionX + 132897987541L * regionZ + 10387312);
        if (regionX * 34 + placement.nextInt(26) != chunkX || regionZ * 34 + placement.nextInt(26) != chunkZ) {
            return "-";
        }

        // Preserve vanilla selection order if more than one variant is possible.
        if (gpuMask > 0 && (gpuMask >> 10) != 0 && Integer.bitCount(gpuMask & 31) == 1)
            return VARIANTS.get(Integer.numberOfTrailingZeros(gpuMask)).id();
        var terrain = new PortalTerrain263(seed, false, version);
        return select(seed, chunkX, chunkZ, terrain, true, gpuMask);
    }

    public static boolean abandoned(long seed, int chunkX, int chunkZ, String id) {
        for (var variant : VARIANTS) {
            if (!variant.id.equals(id)) continue;
            var random = ExactWorldgenLootResolver.exactLargeFeatureRandom12111(seed, chunkX, chunkZ);
            random.nextInt(4); // rotation precedes the weighted town-center pick
            // All five 26.3/26.4 pools list normal centers followed by their zombie counterparts.
            var piece = variant.choose(random);
            return variant.pool.indexOf(piece) >= variant.pool.size() / 2;
        }
        throw new IllegalArgumentException("Unknown village variant " + id);
    }

    public static String townCenter(long seed, int cx, int cz, String version) {
        String id = variant(seed, cx, cz, version);
        for (var style : VARIANTS) {
            if (!style.id.equals(id)) continue;
            var point = center(seed, cx, cz, style);
            int y = new PortalTerrain263(seed, false, version).surfaceY(point.x, point.z, false) + 1;
            return point.x + " " + y + " " + point.z + " town_center";
        }
        return "-";
    }

    private record Center(int x, int z) {}

    private static Center center(long seed, int chunkX, int chunkZ, Variant variant) {
        int blockX = chunkX * 16;
        int blockZ = chunkZ * 16;
        Random start = ExactWorldgenLootResolver.exactLargeFeatureRandom12111(seed, chunkX, chunkZ);
        int rotation = start.nextInt(4);
        Footprint piece = variant.choose(start);
        int dx = piece.width() - 1;
        int dz = piece.depth() - 1;
        int rotatedX = switch (rotation) {
            case 1 -> -dz;
            case 2 -> -dx;
            case 3 -> dz;
            default -> dx;
        };
        int rotatedZ = switch (rotation) {
            case 1 -> dx;
            case 2 -> -dz;
            case 3 -> -dx;
            default -> dz;
        };
        // JigsawPlacement uses an integer midpoint of the rotated template bounds.
        int centerX = (blockX + blockX + rotatedX) / 2;
        int centerZ = (blockZ + blockZ + rotatedZ) / 2;
        return new Center(centerX, centerZ);
    }

    static void putClimateInput(long[] input, int offset, long seed, int cx, int cz) {
        input[offset++] = seed;
        for (var variant : VARIANTS) {
            var center = center(seed, cx, cz, variant);
            input[offset++] = center.x();
            input[offset++] = center.z();
        }
    }

    static int cpuClimateMask(long[] input, int offset, int gpuMask) {
        var terrain = new PortalTerrain263(input[offset++], false, "26.4");
        int mask = 0;
        for (int i = 0; i < VARIANTS.size(); i++) {
            int x = (int)input[offset++], z = (int)input[offset++];
            var allowed = VARIANTS.get(i).biomes();
            if (terrain.possibleSurfaceBiome(x >> 2, z >> 2, allowed)) mask |= 1 << i;
            if ((gpuMask & (1024 << i)) != 0 && terrain.villageBiome(x, z, allowed) != PortalTerrain263.Match.YES)
                throw new IllegalStateException("CUDA terrain mismatch at " + x + ", " + z);
        }
        return mask;
    }

    private static String select(long seed, int chunkX, int chunkZ, PortalTerrain263 terrain, boolean fast, int gpuMask) {
        Random selection = ExactWorldgenLootResolver.exactLargeFeatureRandom12111(seed, chunkX, chunkZ);
        var remaining = new ArrayList<>(VARIANTS);
        while (!remaining.isEmpty()) {
            Variant variant = remaining.remove(selection.nextInt(remaining.size()));
            int bit = gpuMask < 0 ? 0 : 1 << VARIANTS.indexOf(variant);
            if (gpuMask >= 0 && (gpuMask & bit) == 0) continue;
            if ((gpuMask & (bit << 10)) != 0) return variant.id();
            Center center = center(seed, chunkX, chunkZ, variant);
            int centerX = center.x(), centerZ = center.z();
            if (fast) {
                if (gpuMask < 0 && !terrain.possibleSurfaceBiome(centerX >> 2, centerZ >> 2, variant.biomes()))
                    continue;
                if ((gpuMask & (bit << 5)) != 0 && terrain.provesSurfaceStart(centerX, centerZ))
                    return variant.id();
                switch (terrain.villageBiome(centerX, centerZ, variant.biomes())) {
                    case NO -> { continue; }
                    case YES -> { return variant.id(); }
                    case TIE -> { return select(seed, chunkX, chunkZ, terrain, false, -1); }
                }
            }
            // Vanilla checks the column bottom-up before projecting the start.
            // These lookups update the previous nearest biome used to break ties.
            if (!terrain.columnAllows(centerX >> 2, centerZ >> 2, variant.biomes())) continue;
            int y = terrain.surfaceY(centerX, centerZ, false) + 1;
            if (variant.biomes().contains(terrain.overworldBiome(centerX >> 2, y >> 2, centerZ >> 2))) {
                return variant.id();
            }
        }
        return "-";
    }

    private static List<Variant> load() {
        try (var in = VillageStart263.class.getResourceAsStream("/village-starts-26.3.json")) {
            if (in == null) throw new IllegalStateException("Missing 26.3 village start data");
            var variants = new ArrayList<Variant>();
            var json = JsonParser.parseReader(new InputStreamReader(in, StandardCharsets.UTF_8)).getAsJsonArray();
            for (var value : json) {
                var row = value.getAsJsonObject();
                var biomes = new HashSet<String>();
                row.getAsJsonArray("biomes").forEach(biome -> biomes.add(biome.getAsString()));
                var pool = new ArrayList<Footprint>();
                int totalWeight = 0;
                for (var element : row.getAsJsonArray("pool")) {
                    var data = element.getAsJsonArray();
                    var piece = new Footprint(data.get(0).getAsInt(), data.get(1).getAsInt(), data.get(2).getAsInt());
                    pool.add(piece);
                    totalWeight += piece.weight();
                }
                variants.add(new Variant(row.get("id").getAsString(), Set.copyOf(biomes), List.copyOf(pool), totalWeight));
            }
            return List.copyOf(variants);
        } catch (IOException e) {
            throw new UncheckedIOException(e);
        }
    }
}
