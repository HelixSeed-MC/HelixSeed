import java.util.ArrayList;
import net.minecraft.SharedConstants;
import net.minecraft.core.registries.Registries;
import net.minecraft.resources.Identifier;
import net.minecraft.resources.ResourceKey;
import net.minecraft.server.Bootstrap;
import net.minecraft.world.level.Level;
import net.minecraft.world.level.levelgen.LegacyRandomSource;
import net.minecraft.world.level.levelgen.NoiseBasedChunkGenerator;
import net.minecraft.world.level.levelgen.RandomState;
import net.minecraft.world.level.levelgen.WorldgenRandom;
import net.minecraft.world.level.levelgen.densityfunction.SamplerContext;
import net.minecraft.world.level.levelgen.structure.placement.RandomSpreadStructurePlacement;
import GPULootSeedFinder.loot12111.VillageStart263;

// Use vanilla only as a test oracle. Reuse its registries and structures across seeds.
class VillageStartOracle263 {
    public static void main(String[] args) throws Exception {
        var result = System.out;
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
        int generated = 0;
        int checked = 0;
        try (var server = VanillaChest263.openFixture(0L)) {
            var level = server.getLevel(Level.OVERWORLD);
            var registries = level.registryAccess();
            var generator = (NoiseBasedChunkGenerator) level.getChunkSource().getGenerator();
            var noises = registries.lookupOrThrow(Registries.NOISE);
            var key = ResourceKey.create(Registries.STRUCTURE_SET, Identifier.withDefaultNamespace("villages"));
            var set = registries.lookupOrThrow(Registries.STRUCTURE_SET).getOrThrow(key).value();
            var placement = (RandomSpreadStructurePlacement) set.placement();
            for (long first : new long[]{0L, 8675309L, -987654321012345L}) {
                for (long seed = first; seed < first + 100; seed++) {
                    var state = RandomState.create(noises, seed, generator.generatorSettings().value());
                    for (int grid : new int[]{0, -3}) {
                        var chunk = placement.getPotentialStructureChunk(seed, grid * 34, (grid - 1) * 34);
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
                        String predicted = VillageStart263.variant(seed, chunk.x(), chunk.z());
                        if (!vanilla.equals(predicted)) {
                            throw new AssertionError(seed + " " + chunk + ": " + vanilla + " vs " + predicted);
                        }
                        if (!vanilla.equals("-")) generated++;
                        checked++;
                        result.printf("VILLAGE %d %d %d %s%n", seed, chunk.x(), chunk.z(), vanilla);
                    }
                }
            }
        }
        result.printf("%d village candidate starts matched vanilla (%d generated)%n", checked, generated);
        System.exit(0);
    }
}
