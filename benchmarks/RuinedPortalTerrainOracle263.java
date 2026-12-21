import java.io.PrintStream;
import java.util.HashMap;
import java.util.Map;
import java.util.StringJoiner;
import net.minecraft.SharedConstants;
import net.minecraft.core.BlockPos;
import net.minecraft.core.registries.Registries;
import net.minecraft.resources.Identifier;
import net.minecraft.resources.ResourceKey;
import net.minecraft.server.Bootstrap;
import net.minecraft.world.RandomizableContainer;
import net.minecraft.world.level.Level;
import net.minecraft.world.level.NoiseColumn;
import net.minecraft.world.level.levelgen.Heightmap;
import net.minecraft.world.level.levelgen.structure.placement.RandomSpreadStructurePlacement;
import GPULootSeedFinder.loot12111.RuinedPortal263;

// Test-only adapter for comparing the port with genuinely generated vanilla chunks.
class RuinedPortalTerrainOracle263 {
    private record Column(int x, int z) {}

    public static void main(String[] args) throws Exception {
        PrintStream result = System.out;
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
        long seed = Long.parseLong(args[0]);
        int chunkX = Integer.parseInt(args[1]);
        int chunkZ = Integer.parseInt(args[2]);
        var chestPos = new BlockPos(Integer.parseInt(args[3]), Integer.parseInt(args[4]), Integer.parseInt(args[5]));
        try (var server = VanillaChest263.openFixture(seed)) {
            boolean nether = args.length == 7 && args[6].equals("nether");
            var level = server.getLevel(nether ? Level.NETHER : Level.OVERWORLD);
            var chunkSource = level.getChunkSource();
            var generator = chunkSource.getGenerator();
            var randomState = chunkSource.randomState();
            var structures = level.registryAccess().lookupOrThrow(Registries.STRUCTURE);

            Map<Column, NoiseColumn> columns = new HashMap<>();
            var terrain = new RuinedPortal263.Terrain() {
                @Override public int minY() { return level.getMinY(); }

                private Heightmap.Types heightmap(boolean oceanFloor) {
                    return oceanFloor ? Heightmap.Types.OCEAN_FLOOR_WG : Heightmap.Types.WORLD_SURFACE_WG;
                }

                @Override public int surfaceY(int x, int z, boolean oceanFloor) {
                    return generator.getBaseHeight(x, z, heightmap(oceanFloor), level, randomState) - 1;
                }

                @Override public boolean isOpaque(int x, int y, int z, boolean oceanFloor) {
                    var column = columns.computeIfAbsent(new Column(x, z),
                        pos -> generator.getBaseColumn(pos.x(), pos.z(), level, randomState));
                    return heightmap(oceanFloor).isOpaque().test(column.getBlock(y));
                }

                @Override public boolean allows(RuinedPortal263.Variant variant, int x, int y, int z) {
                    var key = ResourceKey.create(Registries.STRUCTURE, Identifier.withDefaultNamespace(variant.id));
                    return structures.getOrThrow(key).value().biomes().contains(level.getUncachedNoiseBiome(x, y, z));
                }
            };
            var verified = RuinedPortal263.generate(seed, chunkX, chunkZ, terrain).orElseThrow();
            var predicted = RuinedPortal263.generate(seed, chunkX, chunkZ, nether).orElseThrow();
            if (!predicted.equals(verified)) {
                throw new AssertionError("Standalone portal differs from vanilla terrain: " + predicted + " vs " + verified);
            }

            level.getChunk(chestPos);
            if (!(level.getBlockEntity(chestPos) instanceof RandomizableContainer chest)) {
                throw new AssertionError("Vanilla chest missing at " + chestPos);
            }
            if (predicted.x() != chestPos.getX() || predicted.y() != chestPos.getY() || predicted.z() != chestPos.getZ()
                || predicted.lootSeed() != chest.getLootTableSeed()) {
                throw new AssertionError("Vanilla chest " + chestPos + " seed=" + chest.getLootTableSeed() + "; got " + predicted);
            }

            String source = nether ? "ruined_portal_nether" : "ruined_portal";
            var opened = server.inspect(source, chunkX * 16, chunkZ * 16, true).split("\\t", -1);
            if (!predicted.variant().id.equals(opened[0])) throw new AssertionError("Wrong variant: " + predicted.variant());
            result.printf("PORTAL %s %s %s%n", seed, predicted.variant().id, predicted.lootSeed());
            checkExtra(result, server, seed, false, -80, -120);
            checkExtra(result, server, seed, true, 0, 0);
        }
        System.exit(0);
    }
    private static void checkExtra(PrintStream out, VanillaChest263 server, long seed,
                                   boolean nether, int regionChunkX, int regionChunkZ) {
        var level = server.getLevel(nether ? Level.NETHER : Level.OVERWORLD);
        var sets = level.registryAccess().lookupOrThrow(Registries.STRUCTURE_SET);
        var key = ResourceKey.create(Registries.STRUCTURE_SET, Identifier.withDefaultNamespace("ruined_portals"));
        var placement = (RandomSpreadStructurePlacement) sets.getOrThrow(key).value().placement();
        var chunk = placement.getPotentialStructureChunk(seed, regionChunkX, regionChunkZ);
        String source = nether ? "ruined_portal_nether" : "ruined_portal";
        var portal = RuinedPortal263.generate(seed, chunk.x(), chunk.z(), nether);

        // Read the unopened seed before the independent vanilla loot roll.
        if (portal.isPresent()) {
            var p = portal.get();
            var pos = new BlockPos(p.x(), p.y(), p.z());
            level.getChunk(pos);
            if (!(level.getBlockEntity(pos) instanceof RandomizableContainer chest) || chest.getLootTableSeed() != p.lootSeed())
                throw new AssertionError("Wrong predicted chest or seed at " + seed + " " + chunk + ": " + p);
        }
        var opened = server.inspect(source, chunk.getMinBlockX(), chunk.getMinBlockZ(), true).split("\\t", -1);
        if (portal.isEmpty()) {
            if (!opened[0].equals("-")) throw new AssertionError("Missed portal " + seed + " " + chunk + " " + opened[0]);
            out.printf("PORTAL_EXTRA %s %s %s no start%n", seed, source, chunk);
            return;
        }
        var p = portal.get();
        var slots = new StringJoiner(";");
        for (var slot : p.loot().slots())
            slots.add(slot.isEmpty() ? "_" : slot.itemId().substring(10) + ":" + slot.count());
        String expected = "chests/ruined_portal@" + p.x() + "," + p.y() + "," + p.z() + "@" + slots;
        if (!opened[0].equals(p.variant().id) || !opened[1].equals(expected))
            throw new AssertionError("Different vanilla chest at " + seed + " " + chunk + ": " + java.util.Arrays.toString(opened) + " vs " + expected);
        out.printf("PORTAL_EXTRA %s %s %s %s,%s,%s 27/27%n", seed, source, chunk, p.x(), p.y(), p.z());
    }
}
