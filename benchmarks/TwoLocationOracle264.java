import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.function.BiPredicate;
import java.util.stream.IntStream;
import net.minecraft.SharedConstants;
import net.minecraft.core.registries.Registries;
import net.minecraft.resources.Identifier;
import net.minecraft.resources.ResourceKey;
import net.minecraft.server.Bootstrap;
import net.minecraft.world.level.ChunkPos;
import net.minecraft.world.level.Level;
import net.minecraft.world.level.levelgen.LegacyRandomSource;
import net.minecraft.world.level.levelgen.NoiseBasedChunkGenerator;
import net.minecraft.world.level.levelgen.RandomState;
import net.minecraft.world.level.levelgen.WorldgenRandom;
import net.minecraft.world.level.levelgen.densityfunction.SamplerContext;
import net.minecraft.world.level.levelgen.structure.StructureSet;
import net.minecraft.world.level.levelgen.structure.placement.RandomSpreadStructurePlacement;

// The two mixed-mode benchmark predicates, evaluated from the installed game.
// Bit 1 is the same chunk and bit 2 is within 16 blocks. Only placement
// calls run in parallel. Structure generation uses the server in seed order.
class TwoLocationOracle264 {
    static RandomSpreadStructurePlacement villages, portals;
    static final int R = 464;
    static final int D = 16;

    static int location(long seed, int center, BiPredicate<ChunkPos,ChunkPos> accept) {
        int side = villages.spacing() * 16;
        int ps = portals.spacing() * 16;
        int lo = Math.floorDiv(center - R, side), hi = Math.floorDiv(center + R, side);
        int bits = 0;
        for (int i = lo; i <= hi; i++) for (int j = lo; j <= hi; j++) {
            var v = villages.getPotentialStructureChunk(seed, i * villages.spacing(), j * villages.spacing());
            var town = villages.getLocatePos(v);
            int x = town.getX(), z = town.getZ();
            int dx = x - center, dz = z - center;
            if (dx * dx + dz * dz > R * R || !villages.applyAdditionalChunkRestrictions(v.x(), v.z(), seed)) continue;
            for (int a = Math.floorDiv(x - D, ps); a <= Math.floorDiv(x + D, ps); a++)
                for (int b = Math.floorDiv(z - D, ps); b <= Math.floorDiv(z + D, ps); b++) {
                    var p = portals.getPotentialStructureChunk(seed, a * portals.spacing(), b * portals.spacing());
                    var pos = portals.getLocatePos(p);
                    int u = x - pos.getX(), w = z - pos.getZ(), d2 = u * u + w * w;
                    if (d2 > D * D || !portals.applyAdditionalChunkRestrictions(p.x(), p.z(), seed)) continue;
                    if (accept != null && !accept.test(v, p)) continue;
                    if (d2 <= 1) return 3;
                    bits = 2;
                    if (accept == null) return bits;
                }
        }
        return bits;
    }

    static boolean generated(VanillaChest264 server, StructureSet set, long seed, ChunkPos chunk, RandomState state) {
        var level = server.getLevel(Level.OVERWORLD);
        var generator = (NoiseBasedChunkGenerator) level.getChunkSource().getGenerator();
        var sampler = state.createClimateSampler(SamplerContext.builder().enableCaches().build());
        var random = new WorldgenRandom(new LegacyRandomSource(0L));
        random.setLargeFeatureSeed(seed, chunk.x(), chunk.z());
        var options = new ArrayList<>(set.structures());
        while (!options.isEmpty()) {
            var selected = options.remove(random.nextInt(options.size())).structure();
            var structure = selected.value();
            if (structure.generate(selected, level.dimension(), level.registryAccess(), generator,
                generator.getBiomeSource(), sampler, state, server.getStructureTemplateManager(),
                seed, chunk, level, structure.biomes()::contains) != null) return true;
        }
        return false;
    }

    public static void main(String[] args) throws Exception {
        var out = System.out;
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
        long first = Long.parseLong(args[0]);
        int count = Integer.parseInt(args[1]);
        // Optional candidate-only replays exercise generation separately
        // from the complete enumeration. Give them a distinct summary.
        int[] replay = null;
        if (args.length == 3) {
            try (var lines = Files.lines(Path.of(args[2]))) {
                replay = lines.mapToInt(line -> Math.toIntExact(Long.parseLong(line) - first)).toArray();
            }
            for (int i : replay) if (i < 0 || i >= count) throw new IllegalArgumentException("Invalid seed");
        }
        try (var server = VanillaChest264.openFixture(0L)) {
            var level = server.getLevel(Level.OVERWORLD);
            var generator = (NoiseBasedChunkGenerator) level.getChunkSource().getGenerator();
            var sets = level.registryAccess().lookupOrThrow(Registries.STRUCTURE_SET);
            var noises = level.registryAccess().lookupOrThrow(Registries.NOISE);
            var towns = sets.getOrThrow(ResourceKey.create(Registries.STRUCTURE_SET,
                    Identifier.withDefaultNamespace("villages"))).value();
            var gates = sets.getOrThrow(ResourceKey.create(Registries.STRUCTURE_SET,
                    Identifier.withDefaultNamespace("ruined_portals"))).value();
            villages = (RandomSpreadStructurePlacement) towns.placement();
            portals = (RandomSpreadStructurePlacement) gates.placement();
            for (var set : new StructureSet[] {towns, gates})
                if (set.structures().stream().anyMatch(entry -> entry.weight() != 1))
                    throw new AssertionError("Expected equal weights");
            int checked = 0;
            final int step = 10_000_000;
            for (int low = 0; low < count; low += step) {
                int end = Math.min(low + step, count);
                int[] both = replay != null ? replay : IntStream.range(low, end).parallel()
                    .filter(i -> location(first + i, 0, null) != 0 && location(first + i, 2048, null) != 0)
                    .toArray();
                for (int i : both) {
                    long seed = first + i;
                    var state = RandomState.createForGenerator(noises, seed, generator, level);
                    BiPredicate<ChunkPos,ChunkPos> generated = (v, p) ->
                        generated(server, towns, seed, v, state) && generated(server, gates, seed, p, state);
                    int bits = location(seed, 0, generated);
                    if (bits != 0) bits &= location(seed, 2048, generated);
                    out.println("DUAL " + seed + " " + bits);
                }
                checked += both.length;
                if (replay != null) break;
                out.println("PROGRESS " + end + " " + checked);
            }
            out.println((replay != null ? "REPLAY " : "DONE ") + first + " " + count + " " + checked);
        }
        System.exit(0);
    }
}
