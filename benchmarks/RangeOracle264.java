import java.util.ArrayList;
import net.minecraft.SharedConstants;
import net.minecraft.core.registries.Registries;
import net.minecraft.resources.Identifier;
import net.minecraft.resources.ResourceKey;
import net.minecraft.server.Bootstrap;
import net.minecraft.world.level.Level;
import net.minecraft.data.registries.VanillaRegistries;
import net.minecraft.world.level.levelgen.LegacyRandomSource;
import net.minecraft.world.level.levelgen.NoiseBasedChunkGenerator;
import net.minecraft.world.level.levelgen.RandomState;
import net.minecraft.world.level.levelgen.WorldgenRandom;
import net.minecraft.world.level.levelgen.densityfunction.SamplerContext;
import net.minecraft.world.level.levelgen.structure.placement.RandomSpreadStructurePlacement;


// Use vanilla only as a test oracle. Reuse its registries and structures across seeds.
class RangeOracle264 {
    public static void main(String[] args) throws Exception {
        var result = System.out;
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
        if (!java.util.Set.of("villages","ruined_portals","desert_pyramids","buried_treasures","shipwrecks").contains(args[0]))
            throw new IllegalArgumentException("Expected a supported random-spread set");
        // These sets have uniform weights and no exclusion zones. Use the
        // live frequency reducer too, including legacy_type_2 for treasure.
        long first = Long.parseLong(args[1]);
        int count = Integer.parseInt(args[2]);
        int radius = Integer.parseInt(args[3]);
        var key = ResourceKey.create(Registries.STRUCTURE_SET, Identifier.withDefaultNamespace(args[0]));
        if (args.length == 5 && args[4].equals("placement")) {
            var set = VanillaRegistries.createWorldLookup().lookupOrThrow(Registries.STRUCTURE_SET).getOrThrow(key).value();
            var placement = (RandomSpreadStructurePlacement) set.placement();
            // The default 64-block disk only intersects grid (0,0). The closest
            // candidate in a negative grid lies at least (separation + 1) chunks away.
            if (radius >= (placement.separation() + 1) * 16) throw new IllegalArgumentException("Radius spans multiple grids");
            for (int i = 0; i < count; ++i) {
                long seed = first + i;
                var chunk = placement.getPotentialStructureChunk(seed, 0, 0);
                if (!placement.applyAdditionalChunkRestrictions(chunk.x(),chunk.z(),seed)) continue;
                var pos = placement.getLocatePos(chunk);
                if ((long) pos.getX()*pos.getX() + (long) pos.getZ()*pos.getZ() <= (long) radius*radius)
                    result.println("HIT " + seed);
            }
            result.println("DONE " + count);
            System.exit(0);
        }
        // Optional explicit seeds for replaying differences between scanner builds.
        boolean replay = args.length > 4 && args[4].equals("replay");
        if (replay && args.length != 5 + count) throw new IllegalArgumentException("Expected one seed per case");
        int generated = 0;
        int checked = 0;
        try (var server = VanillaChest264.openFixture(0L)) {
            boolean nether = args.length == 5 && args[4].equals("nether");
            var level = server.getLevel(nether ? Level.NETHER : Level.OVERWORLD);
            var registries = level.registryAccess();
            var generator = (NoiseBasedChunkGenerator) level.getChunkSource().getGenerator();
            var noises = registries.lookupOrThrow(Registries.NOISE);
            var set = registries.lookupOrThrow(Registries.STRUCTURE_SET).getOrThrow(key).value();
            var placement = (RandomSpreadStructurePlacement) set.placement();
            int span = radius / (16 * placement.spacing()) + 1;
            for (int i = 0; i < count; ++i) {
                long seed = replay ? Long.parseLong(args[5 + i]) : first + i;
                for (int x = -span; x <= span; x++) {
                    for (int z = -span; z <= span; z++) {
                        var chunk = placement.getPotentialStructureChunk(seed, x * placement.spacing(), z * placement.spacing());
                        if (!placement.applyAdditionalChunkRestrictions(chunk.x(),chunk.z(),seed)) continue;
                        var pos = placement.getLocatePos(chunk);
                        if ((long) pos.getX()*pos.getX() + (long) pos.getZ()*pos.getZ() > (long) radius*radius) continue;
                        var state = RandomState.createForGenerator(noises, seed, generator, level);
                        var sampler = state.createClimateSampler(SamplerContext.builder().enableCaches().build());
                        var random = new WorldgenRandom(new LegacyRandomSource(0L));
                        random.setLargeFeatureSeed(seed, chunk.x(), chunk.z());
                        var options = new ArrayList<>(set.structures());
                        String vanilla = "-";
                        while (!options.isEmpty()) {
                            var selected = options.remove(random.nextInt(options.size())).structure();
                            var structure = selected.value();
                            var start = structure.generate(selected, level.dimension(), registries, generator,
                                generator.getBiomeSource(), sampler, state, server.getStructureTemplateManager(),
                                seed, chunk, level, structure.biomes()::contains);
                            if (start != null) {
                                vanilla = selected.unwrapKey().orElseThrow().identifier().getPath();
                                if (Boolean.getBoolean("helix.testPoints") && (vanilla.startsWith("village_") || vanilla.startsWith("ruined_portal"))) {
                                    var piece = start.getPieces().getFirst();
                                    int px, py, pz;
                                    if (vanilla.startsWith("village_")) {
                                        var b = piece.getBoundingBox();
                                        px = (b.minX()+b.maxX())/2;
                                        py = b.minY()+1;
                                        pz = (b.minZ()+b.maxZ())/2;
                                    } else {
                                        var template = (net.minecraft.world.level.levelgen.structure.TemplateStructurePiece)piece;
                                        var blocks = template.template().filterBlocks(template.templatePosition(),
                                            template.placeSettings(), net.minecraft.world.level.block.Blocks.CHEST);
                                        if (blocks.size()!=1) throw new AssertionError("Unexpected portal chest count");
                                        var chest = blocks.getFirst().pos();
                                        px = chest.getX(); py = chest.getY(); pz = chest.getZ();
                                    }
                                    var column = generator.getBaseColumn(px,pz,level,state);
                                    String cover = column.findTopSolidBlockY()<=py ? "surface" :
                                        column.isEmpty(py) || column.isEmpty(py+1) ? "cave" : "buried";
                                    result.printf("POINT %d %d %d %s %d %d %d %s%n",seed,chunk.x(),chunk.z(),vanilla,px,py,pz,cover);
                                }
                                if (vanilla.startsWith("ruined_portal") && Boolean.getBoolean("helix.testPortalLoot")) {
                                    // RuinedPortalPiece runs in the chunk containing its center.
                                    // Use the live registry order, vanilla RNG and actual chest table.
                                    var center = start.getPieces().getFirst().getBoundingBox().getCenter();
                                    var byStep = registries.lookupOrThrow(Registries.STRUCTURE).stream()
                                        .filter(it -> it.step() == structure.step()).toList();
                                    int index = byStep.indexOf(structure);
                                    if (index < 0) throw new AssertionError(vanilla);
                                    var rng = new WorldgenRandom(new net.minecraft.world.level.levelgen.XoroshiroRandomSource(0L));
                                    long decoration = rng.setDecorationSeed(seed, center.getX() & ~15, center.getZ() & ~15);
                                    rng.setFeatureSeed(decoration, index, structure.step().ordinal());
                                    long chestSeed = rng.nextLong();
                                    if (chestSeed == 0) throw new AssertionError("Nondeterministic loot");
                                    var chest = new net.minecraft.world.SimpleContainer(27);
                                    var table = net.minecraft.world.level.storage.loot.BuiltInLootTables.RUINED_PORTAL;
                                    var params = new net.minecraft.world.level.storage.loot.LootParams.Builder(level)
                                        .withParameter(net.minecraft.world.level.storage.loot.parameters.LootContextParams.ORIGIN,
                                                       net.minecraft.world.phys.Vec3.atCenterOf(center));
                                    server.reloadableRegistries().getLootTable(table).fill(chest,
                                        params.create(net.minecraft.world.level.storage.loot.parameters.LootContextParamSets.CHEST), chestSeed);
                                    result.printf("LOOT %d %d %d %s %d %s%n", seed, chunk.x(), chunk.z(),
                                                  vanilla, chestSeed, VanillaChest264.slots(chest));
                                }
                                if (vanilla.startsWith("village_") && Boolean.getBoolean("helix.testLayouts")) {
                                    var layout = new StringBuilder("LAYOUT ").append(seed).append(' ')
                                        .append(chunk.x()).append(' ').append(chunk.z()).append(' ').append(vanilla);
                                    for (var piece : start.getPieces()) {
                                        var part = (net.minecraft.world.level.levelgen.structure.PoolElementStructurePiece)piece;
                                        var name = part.getElement() instanceof net.minecraft.world.level.levelgen.structure.pools.SinglePoolElement t
                                            ? t.getTemplateLocation().getPath() : "feature";
                                        var box = part.getBoundingBox();
                                        layout.append(' ').append(name).append(',').append(part.getRotation().ordinal())
                                            .append(',').append(box.minX()).append(',').append(box.minY()).append(',').append(box.minZ())
                                            .append(',').append(box.maxX()).append(',').append(box.maxY()).append(',').append(box.maxZ());
                                    }
                                    result.println(layout);
                                }
                                if (vanilla.startsWith("village_") && Boolean.getBoolean("helix.testVillageSettings")) {
                                    var pieces = start.getPieces().stream()
                                        .map(piece -> ((net.minecraft.world.level.levelgen.structure.PoolElementStructurePiece)
                                            piece).getElement().toString()).toList();
                                    if (pieces.getFirst().contains("/zombie/") &&
                                        pieces.stream().anyMatch(name -> name.contains("smith"))) {
                                        result.println("SMITH " + seed);
                                    }
                                }
                                break;
                            }
                        }
                        if (!vanilla.equals("-")) generated++;
                        checked++;
                        result.printf("CASE %d %d %d %s%n", seed, chunk.x(), chunk.z(), vanilla);
                    }
                }
            }
        }
        result.printf("DONE %d %d%n", checked, generated);
        System.exit(0);
    }
}
