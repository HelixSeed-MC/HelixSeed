package GPULootSeedFinder.loot12111;

import java.util.Random;
import java.util.Set;
import java.util.stream.IntStream;

/** Generation checks that can reuse the selected 26.x terrain sampler. */
public final class ModernStarts {
    private ModernStarts() {}

    private static final Set<String> BEACH = Set.of("beach", "snowy_beach");
    private static final Set<String> OCEAN = Set.of("ocean", "cold_ocean", "deep_ocean", "deep_cold_ocean",
        "deep_frozen_ocean", "frozen_ocean", "lukewarm_ocean", "deep_lukewarm_ocean", "warm_ocean");
    private static final Set<String> IGLOO = Set.of("snowy_taiga", "snowy_plains", "snowy_slopes");
    private static final Set<String> SWAMP = Set.of("swamp");

    /** '?' means that a vanilla tie or an unsupported rule needs the game worker. */
    public static char[] batch(String version, String name, String[] parts, int offset, int count) {
        switch (name) {
            case "buried_treasure", "shipwreck", "ocean_ruin", "igloo", "swamp_hut",
                 "nether_complex", "fortress", "bastion_remnant", "nether_fossil" -> {}
            default -> { return null; }
        }
        var result = new char[count];
        IntStream rows = IntStream.range(0, count);
        if (count >= 32) rows = rows.parallel();
        rows.forEach(i -> {
            int k = offset + 5*i;
            long seed = Long.parseLong(parts[k+1]);
            int cx = Integer.parseInt(parts[k+2]) >> 4;
            int cz = Integer.parseInt(parts[k+3]) >> 4;
            result[i] = test(version, name, seed, cx, cz);
        });
        return result;
    }

    private static Random region(long seed, int x, int z, int salt) {
        return new Random(seed + 341873128712L*x + 132897987541L*z + salt);
    }

    private static boolean placed(long seed, int cx, int cz, int spacing, int bound, int salt) {
        int rx = Math.floorDiv(cx, spacing), rz = Math.floorDiv(cz, spacing);
        var random = region(seed, rx, rz, salt);
        return rx*spacing + random.nextInt(bound) == cx && rz*spacing + random.nextInt(bound) == cz;
    }

    private static char test(String version, String name, long seed, int cx, int cz) {
        boolean placed = switch (name) {
            case "buried_treasure" -> region(seed, cx, cz, 10387320).nextFloat() < 0.01f;
            case "shipwreck" -> placed(seed, cx, cz, 24, 20, 165745295);
            case "ocean_ruin" -> placed(seed, cx, cz, 20, 12, 14357621);
            case "igloo" -> placed(seed, cx, cz, 32, 24, 14357618);
            case "swamp_hut" -> placed(seed, cx, cz, 32, 24, 14357620);
            case "nether_fossil" -> ((cx | cz) & 1) == 0;
            default -> placed(seed, cx, cz, 27, 23, 30084232);
        };
        if (!placed) return '0';
        if (name.equals("nether_complex")) return '1';
        if (name.equals("fortress") || name.equals("bastion_remnant") || name.equals("nether_fossil"))
            return nether(version, name, seed, cx, cz);
        var terrain = new PortalTerrain263(seed, false, version);
        int x = (cx << 4) + 8, z = (cz << 4) + 8;
        if (name.equals("shipwreck")) {
            char beached = surface(terrain, x, z, BEACH, false);
            if (beached != '0') return beached;
        }
        return switch (name) {
            case "buried_treasure" -> surface(terrain, x, z, BEACH, true);
            case "shipwreck", "ocean_ruin" -> surface(terrain, x, z, OCEAN, true);
            case "igloo" -> surface(terrain, x, z, IGLOO, false);
            case "swamp_hut" -> surface(terrain, x, z, SWAMP, false);
            default -> '?';
        };
    }

    private static char surface(PortalTerrain263 terrain, int x, int z, Set<String> allowed, boolean floor) {
        if (!terrain.possibleSurfaceBiome(x >> 2, z >> 2, allowed)) return '0';
        int y = terrain.surfaceY(x, z, floor);
        return switch (terrain.matchesBiome(x, y, z, allowed)) {
            case YES -> '1';
            case NO -> '0';
            case TIE -> '?';
        };
    }

    private static char nether(String version, String name, long seed, int cx, int cz) {
        var random = new Random(seed);
        long feature = seed ^ (cx * random.nextLong()) ^ (cz * random.nextLong());
        random.setSeed(feature);
        if (name.equals("nether_fossil")) {
            int x = (cx << 4) + random.nextInt(16), z = (cz << 4) + random.nextInt(16);
            int start = 32 + random.nextInt(94); // inclusive 32..125
            if (start <= 33) return '0';
            var terrain = new PortalTerrain263(seed, true, version);
            // Nether climate does not depend on Y. Only build the column
            // when the fossil could be in a soul sand valley.
            var valley = terrain.netherMatch(x, z, true);
            if (valley == PortalTerrain263.Match.TIE) return '?';
            if (valley == PortalTerrain263.Match.NO) return '0';
            for (int y = start - 1; y > 32; y--)
                if (!terrain.isOpaque(x, y+1, z, false) && terrain.isOpaque(x, y, z, true)) return '1';
            return '0';
        }
        boolean fortress = name.equals("fortress");
        // Fortresses can always generate. A bastion has three of the five
        // weighted slots and falls back to a fortress in basalt deltas.
        if (random.nextInt(5) < 2) return fortress ? '1' : '0';
        random.setSeed(feature);
        int rotation = random.nextInt(4);
        int index = random.nextInt(4);
        int dx = switch (index) { case 0 -> 45; case 1 -> 29; case 2 -> 37; default -> 15; };
        int dz = switch (index) { case 0 -> 45; case 1 -> 47; case 2 -> 37; default -> 31; };
        if ((rotation & 1) != 0) { int tmp = dx; dx = dz; dz = tmp; }
        if (rotation == 1 || rotation == 2) dx = -dx;
        if (rotation >= 2) dz = -dz;
        // JigsawPlacement divides the sum of the two ends towards zero.
        int x = (cx*32 + dx)/2, z = (cz*32 + dz)/2;
        var basalt = new PortalTerrain263(seed, true, version).netherMatch(x, z, false);
        if (basalt == PortalTerrain263.Match.TIE) return '?';
        return (basalt == PortalTerrain263.Match.YES) == fortress ? '1' : '0';
    }
}
