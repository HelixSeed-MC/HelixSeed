// Compare continuous scan ranges using the installed client's placement and
// weighted start generation. No HelixSeed sampler or candidate list is used.
import java.util.*;
import net.minecraft.SharedConstants;
import net.minecraft.core.registries.Registries;
import net.minecraft.server.Bootstrap;
import net.minecraft.world.level.ChunkPos;
import net.minecraft.world.level.Level;
import net.minecraft.world.level.chunk.ChunkGeneratorStructureState;
import net.minecraft.world.level.levelgen.RandomState;
import net.minecraft.world.level.levelgen.structure.placement.RandomSpreadStructurePlacement;

class MixedRangeOracle263 {
    public static void main(String[] args) throws Exception {
        var out = System.out;
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
        long first = Long.parseLong(args[0]);
        try (var server = VanillaChest263.openFixture(0L)) {
            for (int q = 1; q < args.length; q++) {
                String[] spec = args[q].split(":");
                String name = spec[0];
                int count = Integer.parseInt(spec[1]);
                int radius = Integer.parseInt(spec[2]);
                int x = Integer.parseInt(spec[3]);
                int z = Integer.parseInt(spec[4]);
                boolean variant = name.equals("fortress") || name.equals("bastion_remnant");
                String key = variant ? "nether_complexes" : name.equals("ruined_portal_nether") ? "ruined_portals" : name;
                var dimension = switch (name) {
                    case "end_cities" -> Level.END;
                    case "nether_complexes", "nether_fossils", "fortress", "bastion_remnant", "ruined_portal_nether" -> Level.NETHER;
                    default -> Level.OVERWORLD;
                };
                var level = server.getLevel(dimension);
                var generator = level.getChunkSource().getGenerator();
                var registry = level.registryAccess();
                var noises = registry.lookupOrThrow(Registries.NOISE);
                var sets = registry.lookupOrThrow(Registries.STRUCTURE_SET);
                var structures = registry.lookupOrThrow(Registries.STRUCTURE);
                var set = sets.getValue(net.minecraft.resources.Identifier.withDefaultNamespace(key));
                var grid = (RandomSpreadStructurePlacement)set.placement();
                int side = grid.spacing() * 16;
                long candidates = 0;
                for (long seed = first; seed < first + count; seed++) {
                    var state = ChunkGeneratorStructureState.createForFlat(null, seed, ChunkPos.ZERO, null,
                                                                         java.util.stream.Stream.empty());
                    boolean hit = false;
                    for (int rx = Math.floorDiv(x-radius,side); rx<=Math.floorDiv(x+radius,side); rx++) {
                        for (int rz = Math.floorDiv(z-radius,side); rz<=Math.floorDiv(z+radius,side); rz++) {
                            var chunk = grid.getPotentialStructureChunk(seed, rx*grid.spacing(), rz*grid.spacing());
                            var locate = grid.getLocatePos(chunk);
                            long dx = locate.getX() - x, dz = locate.getZ() - z;
                            if (dx*dx + dz*dz > (long)radius*radius ||
                                !grid.isStructureChunk(state,chunk.x(),chunk.z())) continue;
                            candidates++;
                            var noise = RandomState.create(noises, seed,
                                ((net.minecraft.world.level.levelgen.NoiseBasedChunkGenerator)generator).generatorSettings().value());
                            var full = ChunkGeneratorStructureState.createForFlat(noise, seed, ChunkPos.ZERO,
                                generator.getBiomeSource(), java.util.stream.Stream.of(sets.wrapAsHolder(set)));
                            var proto = new net.minecraft.world.level.chunk.ProtoChunk(chunk,
                                net.minecraft.world.level.chunk.UpgradeData.EMPTY, level, level.palettedContainerFactory(), null);
                            generator.createStructures(registry, full, level.structureManager(), proto,
                                server.getStructureTemplateManager(), level.dimension());
                            for (var entry : proto.getAllStarts().entrySet()) {
                                if (entry.getValue().isValid() && (!variant || structures.getKey(entry.getKey()).getPath().equals(name)))
                                    hit = true;
                            }
                        }
                    }
                    if (hit) out.println("HIT " + name + " " + seed);
                }
                out.println("DONE " + args[q] + " " + candidates);
            }
        }
        System.exit(0);
    }
}
