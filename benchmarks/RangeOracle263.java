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
class RangeOracle263 {
    public static void main(String[] args) throws Exception {
        var result = System.out;
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
        if (!args[0].equals("villages") && !args[0].equals("ruined_portals")) {
            throw new IllegalArgumentException("Only vanilla villages and ruined portals are supported");
        }
        // Both sets use uniform weights, unconditional random spread and no exclusion zone.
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
                var pos = placement.getLocatePos(chunk);
                if ((long) pos.getX()*pos.getX() + (long) pos.getZ()*pos.getZ() <= (long) radius*radius)
                    result.println("HIT " + seed);
            }
            result.println("DONE " + count);
            System.exit(0);
        }
        int generated = 0;
        int checked = 0;
        try (var server = VanillaChest263.openFixture(0L)) {
            var level = server.getLevel(Level.OVERWORLD);
            var registries = level.registryAccess();
            var generator = (NoiseBasedChunkGenerator) level.getChunkSource().getGenerator();
            var noises = registries.lookupOrThrow(Registries.NOISE);
            var set = registries.lookupOrThrow(Registries.STRUCTURE_SET).getOrThrow(key).value();
            var placement = (RandomSpreadStructurePlacement) set.placement();
            int span = radius / (16 * placement.spacing()) + 1;
            for (int i = 0; i < count; ++i) {
                long seed = first + i;
                for (int x = -span; x <= span; x++) {
                    for (int z = -span; z <= span; z++) {
                        var chunk = placement.getPotentialStructureChunk(seed, x * placement.spacing(), z * placement.spacing());
                        var pos = placement.getLocatePos(chunk);
                        if ((long) pos.getX()*pos.getX() + (long) pos.getZ()*pos.getZ() > (long) radius*radius) continue;
                        var state = RandomState.create(noises, seed, generator.generatorSettings().value());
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
                                seed, chunk, 0, level, structure.biomes()::contains);
                            if (start.isValid()) {
                                vanilla = selected.unwrapKey().orElseThrow().identifier().getPath();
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
