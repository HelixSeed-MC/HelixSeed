import java.util.stream.Stream;
import net.minecraft.SharedConstants;
import net.minecraft.core.registries.Registries;
import net.minecraft.data.registries.VanillaRegistries;
import net.minecraft.resources.Identifier;
import net.minecraft.resources.ResourceKey;
import net.minecraft.server.Bootstrap;
import net.minecraft.world.level.ChunkPos;
import net.minecraft.world.level.chunk.ChunkGeneratorStructureState;
import net.minecraft.world.level.levelgen.structure.placement.RandomSpreadStructurePlacement;

// Run with the unmodified 26.3 client and its libraries on the Java 25 classpath.
class PlacementOracle263 {
    static ChunkGeneratorStructureState state(long seed) {
        // Random-spread placement only reads the level seed. Exclusion zones
        // resolve their referenced set directly from the vanilla registry.
        return ChunkGeneratorStructureState.createForFlat(null, seed, ChunkPos.ZERO, null, Stream.empty());
    }

    public static void main(String[] args) {
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
        var sets = VanillaRegistries.createWorldLookup().lookupOrThrow(Registries.STRUCTURE_SET);
        for (String name : args) {
            var key = ResourceKey.create(Registries.STRUCTURE_SET, Identifier.withDefaultNamespace(name));
            var placement = (RandomSpreadStructurePlacement) sets.getOrThrow(key).value().placement();
            for (long first : new long[]{0L, 8675309L, -987654321012345L}) {
                var firstState = state(first);
                int grid = first == 0 ? 0 : -3;
                boolean found = false;
                for (int n = 0; n < 5000 && !found; n++) {
                    int x = (grid + n % 71) * placement.spacing();
                    int z = (grid - n / 71) * placement.spacing();
                    var chunk = placement.getPotentialStructureChunk(first, x, z);
                    if (!placement.isStructureChunk(firstState, chunk.x(), chunk.z())) continue;
                    var pos = placement.getLocatePos(chunk);
                    var bits = new StringBuilder();
                    for (long seed = first; seed < first + 65; seed++) {
                        bits.append(placement.isStructureChunk(state(seed), chunk.x(), chunk.z()) ? '1' : '0');
                    }
                    System.out.printf("CASE %s %d %d %d %s%n", name, first, pos.getX(), pos.getZ(), bits);
                    found = true;
                }
                if (!found) throw new AssertionError("No oracle fixture for " + name + " " + first);
            }
        }
    }
}
