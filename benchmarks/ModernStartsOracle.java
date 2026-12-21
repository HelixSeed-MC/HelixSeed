// Read actual STRUCTURE_STARTS chunks from a clean default game world.
// The Python runner supplies the corresponding version of the fixture loader.
import java.util.*;
import net.minecraft.SharedConstants;
import net.minecraft.core.registries.Registries;
import net.minecraft.server.Bootstrap;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.world.level.ChunkPos;
import net.minecraft.world.level.Level;
import net.minecraft.world.level.chunk.status.ChunkStatus;
import net.minecraft.world.level.levelgen.structure.StructureSet;
import net.minecraft.world.level.levelgen.structure.placement.*;

class ModernStartsOracle {
    static String generated(ServerLevel level, ChunkPos pos, StructureSet set) {
        var registry = level.registryAccess().lookupOrThrow(Registries.STRUCTURE);
        var chunk = level.getChunk(pos.x(), pos.z(), ChunkStatus.STRUCTURE_STARTS, true);
        for (var entry : set.structures()) {
            var structure = entry.structure().value();
            var start = chunk.getAllStarts().get(structure);
            if (start != null && !start.getPieces().isEmpty()) return registry.getKey(structure).getPath();
        }
        return "-";
    }

    public static void main(String[] args) throws Exception {
        var out = System.out;
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
        if (!SharedConstants.getCurrentVersion().id().equals(args[2])) throw new IllegalStateException();
        long seed = Long.parseLong(args[0]);
        int limit = Integer.parseInt(args[1]);
        try (var server = VanillaChestVERSION.openFixture(seed)) {
            for (var dimension : List.of(Level.OVERWORLD, Level.NETHER, Level.END)) {
                var level = server.getLevel(dimension);
                var state = level.getChunkSource().getGeneratorState();
                String world = dimension.identifier().getPath();
                if (dimension == Level.OVERWORLD && args.length == 4) {
                    var random = new Random(seed);
                    var source = level.getChunkSource();
                    for (int i = 0; i < Integer.parseInt(args[3]); i++) {
                        int x = random.nextInt(131072)-65536, z = random.nextInt(131072)-65536;
                        int y = source.getGenerator().getFirstFreeHeight(x, z,
                            net.minecraft.world.level.levelgen.Heightmap.Types.WORLD_SURFACE_WG, level, source.randomState());
                        out.println("HEIGHT " + x + " " + z + " " + y);
                    }
                    break;
                }
                for (var holder : state.possibleStructureSets()) {
                    String name = holder.unwrapKey().orElseThrow().identifier().getPath();
                    var set = holder.value();
                    var rng = new Random(seed ^ name.hashCode());
                    var seen = new HashSet<ChunkPos>();
                    var winners = new TreeMap<String,Integer>();
                    for (int attempt = 0; attempt < 500000 && seen.size() < limit; attempt++) {
                        ChunkPos pos;
                        if (set.placement() instanceof RandomSpreadStructurePlacement grid) {
                            int span = Math.max(12, 4096 / grid.spacing());
                            int x = attempt == 0 ? 0 : rng.nextInt(2*span) - span;
                            int z = attempt == 0 ? 0 : rng.nextInt(2*span) - span;
                            pos = grid.getPotentialStructureChunk(seed, x * grid.spacing(), z * grid.spacing());
                        } else {
                            var ring = state.getRingPositionsFor((ConcentricRingsStructurePlacement)set.placement());
                            if (attempt >= ring.size()) break;
                            pos = ring.get(attempt);
                        }
                        if (!set.placement().isStructureChunk(state, pos.x(), pos.z()) || !seen.add(pos)) continue;
                        String id = generated(level, pos, set);
                        winners.merge(id, 1, Integer::sum);
                        var locate = set.placement().getLocatePos(pos);
                        out.println("START " + world + " " + name + " " + seed + " " + locate.getX() + " " + locate.getZ() + " " + id);
                        if (set.placement() instanceof RandomSpreadStructurePlacement &&
                            seen.size() >= 12 && seen.size()-winners.getOrDefault("-",0) >= 3) break;
                    }
                    out.println("SET " + world + " " + name + " " + winners);
                }
            }
        }
        out.println("DONE " + seed);
        System.exit(0);
    }
}
