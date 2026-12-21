// Independent vanilla cross-check for the 26.4 starter query. Both disks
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

class StarterOracle264 {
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
            var portals = sets.getValue(Identifier.withDefaultNamespace("ruined_portals"));
            var villageGrid = (RandomSpreadStructurePlacement)towns.placement();
            var portalGrid = (RandomSpreadStructurePlacement)portals.placement();
            var structures = registry.lookupOrThrow(Registries.STRUCTURE);
            int candidates = 0, villages = 0, matches = 0;
            int vr = args.length>2 ? Integer.parseInt(args[2]) : 96;
            int pr = args.length>3 ? Integer.parseInt(args[3]) : 80;
            for (int i=0; i<count; i++) {
                long seed = first+i;
                var town = locate(villageGrid,seed,vr);
                if (town==null) continue;
                var portal = locate(portalGrid,seed,pr);
                if (portal==null) continue;
                var noise = RandomState.createForGenerator(noises,seed,generator,level);
                var state = ChunkGeneratorStructureState.createForNormal(noise,seed,ChunkPos.ZERO,
                                                                         generator.getBiomeSource(),sets);
                if (!villageGrid.isStructureChunk(state,town.x(),town.z()) ||
                    !portalGrid.isStructureChunk(state,portal.x(),portal.z())) continue;
                candidates++;
                var sampler = noise.createClimateSampler(SamplerContext.builder().enableCaches().build());
                var v = towns.tryGenerateStartInChunk(generator,registry,state,town,level,templates,
                                                       level.dimension(),sampler);
                var name = v==null ? "-" : structures.getKey(v.getStructure()).getPath();
                String gate = "-";
                if (v!=null) {
                    villages++;
                    if (!town.equals(portal))
                        sampler = noise.createClimateSampler(SamplerContext.builder().enableCaches().build());
                    var p = portals.tryGenerateStartInChunk(generator,registry,state,portal,level,templates,
                                                            level.dimension(),sampler);
                    if (p!=null) {
                        gate = structures.getKey(p.getStructure()).getPath();
                        matches++;
                    }
                }
                out.printf("PAIR %d %d %d %d %d %s %s%n",seed,town.x(),town.z(),portal.x(),portal.z(),name,gate);
            }
            out.printf("DONE %d %d %d %d%n",count,candidates,villages,matches);
        }
        System.exit(0);
    }
}
