package GPULootSeedFinder.loot12111;

import java.util.ArrayList;
import java.util.List;
import java.util.Optional;
import java.util.Random;
import java.util.StringJoiner;

/** Default Java Edition 26.3 ruined portal generation below the terrain sampler. */
public final class RuinedPortal263 {
    public enum Variant {
        STANDARD("ruined_portal", 28),
        DESERT("ruined_portal_desert", 29),
        JUNGLE("ruined_portal_jungle", 30),
        SWAMP("ruined_portal_swamp", 34),
        MOUNTAIN("ruined_portal_mountain", 31),
        OCEAN("ruined_portal_ocean", 33),
        NETHER("ruined_portal_nether", 32);

        public final String id;
        private final int decorationIndex;

        Variant(String id, int decorationIndex) {
            this.id = id;
            this.decorationIndex = decorationIndex;
        }

        static Variant fromId(String id) {
            for (Variant variant : values()) {
                if (variant.id.equals(id)) return variant;
            }
            throw new IllegalArgumentException("Invalid 26.3 ruined portal variant " + id);
        }
    }

    /** The material and biome queries made by RuinedPortalStructure.
     * surfaceY returns the highest base block included by the requested heightmap.
     * allows checks the variant's biome tag at the supplied quart coordinates.
     */
    public interface Terrain {
        int minY();
        int surfaceY(int x, int z, boolean oceanFloor);
        boolean isOpaque(int x, int y, int z, boolean oceanFloor);
        boolean allows(Variant variant, int quartX, int quartY, int quartZ);
    }

    public record Chest(Variant variant, int x, Integer y, int z, long lootSeed,
                        ExactLootTableLibrary.LootRollResult loot) {}

    private enum VerticalPlacement { SURFACE, UNDERGROUND, MOUNTAIN, PARTLY_BURIED, OCEAN_FLOOR, NETHER }
    private enum Rotation { NONE, CLOCKWISE_90, CLOCKWISE_180, COUNTERCLOCKWISE_90 }

    private record Template(int width, int height, int depth, int chestX, int chestY, int chestZ) {}
    private record Point(int x, int z) {}
    private record Shape(Template template, Point chest, int minX, int minZ, int maxX, int maxZ,
                         VerticalPlacement placement, Random random) {
        int centerX() { return minX + (maxX - minX + 1) / 2; }
        int centerZ() { return minZ + (maxZ - minZ + 1) / 2; }
    }
    private record Start(Variant variant, Shape shape, int y) {}

    // Default 26.3 template dimensions and the single loot container's local position.
    private static final Template[] PORTALS = {
        new Template(6, 10, 6, 2, 2, 0), new Template(9, 12, 9, 8, 2, 6),
        new Template(8, 9, 9, 3, 3, 6), new Template(8, 9, 9, 3, 3, 2),
        new Template(10, 10, 7, 4, 3, 2), new Template(5, 7, 7, 1, 1, 4),
        new Template(9, 7, 9, 0, 1, 2), new Template(14, 9, 9, 4, 4, 2),
        new Template(10, 8, 9, 4, 1, 0), new Template(12, 8, 10, 2, 1, 7)
    };
    private static final Template[] GIANTS = {
        new Template(11, 17, 16, 4, 3, 3), new Template(11, 16, 16, 9, 1, 9),
        new Template(16, 16, 16, 9, 2, 3)
    };

    private RuinedPortal263() {}

    public static boolean isPlacementChunk(long seed, int chunkX, int chunkZ) {
        int regionX = Math.floorDiv(chunkX, 40);
        int regionZ = Math.floorDiv(chunkZ, 40);
        Random random = new Random(seed + 341873128712L * regionX + 132897987541L * regionZ + 34222645);
        return regionX * 40 + random.nextInt(25) == chunkX && regionZ * 40 + random.nextInt(25) == chunkZ;
    }

    public static Optional<Chest> generate(long seed, int chunkX, int chunkZ, boolean nether) {
        return generate(seed, chunkX, chunkZ, nether, "26.3");
    }

    public static Optional<Chest> generate(long seed, int chunkX, int chunkZ, boolean nether, String version) {
        if (!isPlacementChunk(seed, chunkX, chunkZ)) return Optional.empty();
        return selectStart(seed, chunkX, chunkZ, new PortalTerrain263(seed, nether, version))
            .map(start -> roll(seed, start.variant(), start.shape(), start.y()));
    }

    // Reuse the start's cached terrain columns and avoid rolling inventory for coordinates.
    public static String chestPoint(long seed, int cx, int cz, boolean nether, String version, boolean cover) {
        if (!isPlacementChunk(seed, cx, cz)) return "-";
        var terrain = new PortalTerrain263(seed, nether, version);
        var start = selectStart(seed, cx, cz, terrain).orElse(null);
        if (start == null) return "-";
        int x = start.shape().chest().x(), z = start.shape().chest().z();
        int y = start.y() + start.shape().template().chestY();
        String point = x + " " + y + " " + z + " portal_chest";
        if (!cover) return point;
        if (terrain.surfaceY(x, z, true) <= y) return point + " surface";
        boolean air = !terrain.isOpaque(x, y, z, false) || !terrain.isOpaque(x, y + 1, z, false);
        return point + (air ? " cave" : " buried");
    }

    public static boolean generates(long seed, int chunkX, int chunkZ, boolean nether) {
        return generates(seed, chunkX, chunkZ, nether, "26.3");
    }

    public static boolean generates(long seed, int chunkX, int chunkZ, boolean nether, String version) {
        return isPlacementChunk(seed, chunkX, chunkZ)
            && selectStart(seed, chunkX, chunkZ, new PortalTerrain263(seed, nether, version)).isPresent();
    }

    // Standard and mountain draw a setup before choosing the template.
    // The four other overworld variants all use the same second footprint.
    static void putClimateInput(long[] input, int offset, long seed, int cx, int cz) {
        input[offset] = seed;
        input[offset + 1] = cx * 16;
        input[offset + 2] = cz * 16;
        putShape(input, offset + 3, shape(seed, cx, cz, Variant.STANDARD));
        putShape(input, offset + 7, shape(seed, cx, cz, Variant.DESERT));
    }

    private static void putShape(long[] input, int i, Shape s) {
        input[i] = Integer.toUnsignedLong(s.minX()) | ((long)s.template().height() << 32);
        input[i + 1] = Integer.toUnsignedLong(s.minZ())
            | (s.placement() == VerticalPlacement.UNDERGROUND ? 1L << 32 : 0L);
        input[i + 2] = s.maxX();
        input[i + 3] = s.maxZ();
    }

    // A CUDA miss is distinct from a missing GPU result (-1).
    public static final int NO_PORTAL = -2;
    public static boolean generates264(long seed, int cx, int cz, boolean nether, int mask) {
        if (!isPlacementChunk(seed, cx, cz)) return false;
        // The Nether entry accepts all five default Nether biomes at every Y.
        if (nether || (mask >= 0 && (mask >>> 8) != 0)) return true;
        return mask != NO_PORTAL && generates(seed, cx, cz, false, "26.4");
    }

    // For loot, proving that some portal exists is insufficient. Preserve the
    // weighted draw order and resolve any earlier uncertain variant on CPU.
    public static Optional<Variant> variant264(long seed, int cx, int cz, int mask) {
        if (mask == NO_PORTAL || !isPlacementChunk(seed, cx, cz)) return Optional.empty();
        if (mask >= 0 && (mask >>> 8) != 0) {
            var random = ExactWorldgenLootResolver.exactLargeFeatureRandom12111(seed, cx, cz);
            var remaining = new ArrayList<>(List.of(Variant.values()));
            while (!remaining.isEmpty()) {
                Variant v = remaining.remove(random.nextInt(remaining.size()));
                int bit = 1 << v.ordinal();
                if ((mask & bit) == 0) continue;
                if ((mask & (bit << 8)) != 0) return Optional.of(v);
                break;
            }
        }
        return selectStart(seed, cx, cz, new PortalTerrain263(seed, false, "26.4")).map(Start::variant);
    }

    /** Identifies the winning start and chest with a caller-supplied terrain sampler. */
    public static Optional<Chest> generate(long seed, int chunkX, int chunkZ, Terrain terrain) {
        if (!isPlacementChunk(seed, chunkX, chunkZ)) return Optional.empty();
        return selectStart(seed, chunkX, chunkZ, terrain)
            .map(start -> roll(seed, start.variant(), start.shape(), start.y()));
    }

    private static Optional<Start> selectStart(long seed, int chunkX, int chunkZ, Terrain terrain) {
        // All seven entries in the default structure set have weight 1.
        Random selection = ExactWorldgenLootResolver.exactLargeFeatureRandom12111(seed, chunkX, chunkZ);
        List<Variant> remaining = new ArrayList<>(List.of(Variant.values()));
        while (!remaining.isEmpty()) {
            Variant variant = remaining.remove(selection.nextInt(remaining.size()));
            Shape shape = shape(seed, chunkX, chunkZ, variant);
            int y = originY(shape, terrain);
            if (terrain.allows(variant, Math.floorDiv(chunkX * 16, 4), Math.floorDiv(y, 4),
                               Math.floorDiv(chunkZ * 16, 4))) {
                return Optional.of(new Start(variant, shape, y));
            }
        }
        return Optional.empty();
    }

    /** Replays the chest for a confirmed start variant. Origin Y can be supplied separately. */
    public static Chest predictConfirmed(long seed, int chunkX, int chunkZ, Variant variant, Integer originY) {
        if (!isPlacementChunk(seed, chunkX, chunkZ)) {
            throw new IllegalArgumentException("Chunk is outside this seed's ruined portal placement");
        }
        return roll(seed, variant, shape(seed, chunkX, chunkZ, variant), originY);
    }

    private static Chest roll(long seed, Variant variant, Shape shape, Integer originY) {
        // The chunk containing the template center runs postProcess, even when the chest crosses its border.
        int decorationX = Math.floorDiv(shape.centerX(), 16);
        int decorationZ = Math.floorDiv(shape.centerZ(), 16);
        long lootSeed = ExactWorldgenLootResolver.firstDecorationLootSeed(seed, decorationX, decorationZ,
                                                                         variant.decorationIndex, 4);
        Integer y = originY == null ? null : originY + shape.template().chestY();
        return new Chest(variant, shape.chest().x(), y, shape.chest().z(), lootSeed,
                         ExactLootTableLibrary.rollRuinedPortal263(lootSeed));
    }

    private static Shape shape(long seed, int chunkX, int chunkZ, Variant variant) {
        Random random = ExactWorldgenLootResolver.exactLargeFeatureRandom12111(seed, chunkX, chunkZ);
        VerticalPlacement placement = switch (variant) {
            case STANDARD -> random.nextFloat() < 0.5F ? VerticalPlacement.UNDERGROUND : VerticalPlacement.SURFACE;
            case MOUNTAIN -> random.nextFloat() < 0.5F ? VerticalPlacement.MOUNTAIN : VerticalPlacement.SURFACE;
            case DESERT -> VerticalPlacement.PARTLY_BURIED;
            case JUNGLE -> VerticalPlacement.SURFACE;
            case SWAMP, OCEAN -> VerticalPlacement.OCEAN_FLOOR;
            case NETHER -> VerticalPlacement.NETHER;
        };
        Template[] options = random.nextFloat() < 0.05F ? GIANTS : PORTALS;
        Template template = options[random.nextInt(options.length)];
        Rotation rotation = Rotation.values()[random.nextInt(4)];
        boolean mirror = random.nextFloat() >= 0.5F;
        int x = chunkX * 16;
        int z = chunkZ * 16;
        Point chest = transform(template, rotation, mirror, x, z, template.chestX(), template.chestZ());
        Point first = transform(template, rotation, mirror, x, z, 0, 0);
        Point last = transform(template, rotation, mirror, x, z, template.width() - 1, template.depth() - 1);
        return new Shape(template, chest, Math.min(first.x(), last.x()), Math.min(first.z(), last.z()),
                         Math.max(first.x(), last.x()), Math.max(first.z(), last.z()), placement, random);
    }

    private static Point transform(Template template, Rotation rotation, boolean mirror,
                                   int baseX, int baseZ, int x, int z) {
        if (mirror) x = -x;
        int px = template.width() / 2;
        int pz = template.depth() / 2;
        return switch (rotation) {
            case NONE -> new Point(baseX + x, baseZ + z);
            case CLOCKWISE_90 -> new Point(baseX + px + pz - z, baseZ + pz - px + x);
            case CLOCKWISE_180 -> new Point(baseX + 2 * px - x, baseZ + 2 * pz - z);
            case COUNTERCLOCKWISE_90 -> new Point(baseX + px - pz + z, baseZ + px + pz - x);
        };
    }

    private static int originY(Shape shape, Terrain terrain) {
        boolean oceanFloor = shape.placement() == VerticalPlacement.OCEAN_FLOOR;
        int surface = terrain.surfaceY(shape.centerX(), shape.centerZ(), oceanFloor);
        int minY = terrain.minY() + 15;
        int limit = surface - shape.template().height();
        Random random = shape.random();
        int y = switch (shape.placement()) {
            case NETHER -> random.nextFloat() < 0.5F ? inclusive(random, 27, 29) : inclusive(random, 29, 100);
            case MOUNTAIN -> 70 < limit ? inclusive(random, 70, limit) : limit;
            case UNDERGROUND -> minY < limit ? inclusive(random, minY, limit) : limit;
            case PARTLY_BURIED -> limit + inclusive(random, 2, 8);
            case OCEAN_FLOOR, SURFACE -> surface;
        };
        for (; y > minY; y--) {
            int solid = 0;
            if (terrain.isOpaque(shape.minX(), y, shape.minZ(), oceanFloor)) solid++;
            if (terrain.isOpaque(shape.maxX(), y, shape.minZ(), oceanFloor)) solid++;
            if (terrain.isOpaque(shape.minX(), y, shape.maxZ(), oceanFloor)) solid++;
            if (terrain.isOpaque(shape.maxX(), y, shape.maxZ(), oceanFloor)) solid++;
            if (solid >= 3) break;
        }
        return y;
    }

    private static int inclusive(Random random, int min, int max) {
        return min + random.nextInt(max - min + 1);
    }

    public static void main(String[] args) {
        if (args.length < 3 || args.length > 5) {
            throw new IllegalArgumentException("Usage: RuinedPortal263 <seed> <startChunkX> <startChunkZ> [nether|variant [originY]]");
        }
        long seed=Long.parseLong(args[0]);
        int x=Integer.parseInt(args[1]), z=Integer.parseInt(args[2]);
        boolean infer=args.length==3 || args[3].equals("nether");
        Chest roll;
        if (infer) {
            var result=generate(seed,x,z,args.length==4);
            if (result.isEmpty()) { System.out.println("NO_START"); return; }
            roll=result.get();
        } else {
            roll=predictConfirmed(seed,x,z,Variant.fromId(args[3]),args.length==5 ? Integer.valueOf(args[4]) : null);
        }
        var slots = new StringJoiner(";");
        for (var slot : roll.loot().slots()) {
            slots.add(slot.isEmpty() ? "_" : slot.itemId().substring("minecraft:".length()) + ":" + slot.count());
        }
        System.out.printf("%s\t%d,%s,%d\t%d\t%s%n", roll.variant().id, roll.x(), roll.y(), roll.z(), roll.lootSeed(), slots);
    }
}
