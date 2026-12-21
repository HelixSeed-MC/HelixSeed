// Independent vanilla cross-check for the trial_pair benchmark. Both disks
// reach at most region (0,0). Validate that assumption against the live grids.
import net.minecraft.SharedConstants;
import net.minecraft.core.registries.Registries;
import net.minecraft.resources.Identifier;
import net.minecraft.server.Bootstrap;
import net.minecraft.world.level.ChunkPos;
import net.minecraft.world.level.chunk.ChunkGeneratorStructureState;
import net.minecraft.world.level.levelgen.RandomState;
import net.minecraft.world.level.levelgen.densityfunction.SamplerContext;
import net.minecraft.world.level.levelgen.structure.placement.RandomSpreadStructurePlacement;

class TrialVillageOracle264 {
    private static ChunkPos locate(RandomSpreadStructurePlacement grid, long seed, int radius) {
        if (radius >= (grid.separation()+1)*16 || radius >= grid.spacing()*16)
            throw new IllegalArgumentException("Need more than one region");
        var chunk = grid.getPotentialStructureChunk(seed,0,0);
        var p = grid.getLocatePos(chunk);
        return p.getX()*p.getX()+p.getZ()*p.getZ() <= radius*radius ? chunk : null;
    }

    public static void main(String[] args) throws Exception {
        var out = System.out;
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
        long first = Long.parseLong(args[0]);
        int count = Integer.parseInt(args[1]);
        try (var server = VanillaChest264.openFixture(0L)) {
            var level = server.overworld();
            var generator = level.getChunkSource().getGenerator();
            var registry = level.registryAccess();
            var templates = server.getStructureTemplateManager();
            var noises = registry.lookupOrThrow(Registries.NOISE);
            var sets = registry.lookupOrThrow(Registries.STRUCTURE_SET);
            var towns = sets.getValue(Identifier.withDefaultNamespace("villages"));
            var trials = sets.getValue(Identifier.withDefaultNamespace("trial_chambers"));
            var villageGrid = (RandomSpreadStructurePlacement)towns.placement();
            var trialGrid = (RandomSpreadStructurePlacement)trials.placement();
            int candidates = 0, pairs = 0, matches = 0;
            for (int i=0; i<count; i++) {
                long seed = first+i;
                var town = locate(villageGrid,seed,96);
                if (town==null) continue;
                var trial = locate(trialGrid,seed,64);
                if (trial==null) continue;
                var noise = RandomState.createForGenerator(noises,seed,generator,level);
                var state = ChunkGeneratorStructureState.createForNormal(noise,seed,ChunkPos.ZERO,
                                                                         generator.getBiomeSource(),sets);
                if (!villageGrid.isStructureChunk(state,town.x(),town.z()) ||
                    !trialGrid.isStructureChunk(state,trial.x(),trial.z())) continue;
                candidates++;
                var sampler = noise.createClimateSampler(SamplerContext.builder().enableCaches().build());
                var v = towns.tryGenerateStartInChunk(generator,registry,state,town,level,templates,
                                                       level.dimension(),sampler);
                if (v==null) continue;
                var t = trials.tryGenerateStartInChunk(generator,registry,state,trial,level,templates,
                                                        level.dimension(),sampler);
                if (t==null) continue;
                pairs++;
                var b = v.getPieces().getFirst().getBoundingBox();
                var p = t.getPieces().getFirst().getBoundingBox().getCenter();
                int x = (b.minX()+b.maxX())/2;
                int z = (b.minZ()+b.maxZ())/2;
                int dx = x-p.getX(), dz = z-p.getZ();
                if (dx*dx+dz*dz > 48*48) continue;
                matches++;
                out.printf("PAIR %d %d %d %d %d %d %d%n",seed,x,b.minY()+1,z,p.getX(),p.getY(),p.getZ());
            }
            out.printf("DONE %d %d %d %d%n", count,candidates,pairs,matches);
        }
        System.exit(0);
    }
}
