import GPULootSeedFinder.loot12111.VillageGpu264;
import java.util.Random;

// CPU/GPU differential test beyond the origin ranges in verify_26_4_portals.py.
// Include the edges of the default world, negative chunks and signed seeds.
class CheckPortalCoordinates264 {
    public static void main(String[] args) {
        if (!"verify".equals(System.getenv("HELIXSEED_PORTAL_GPU")))
            throw new IllegalStateException("Set HELIXSEED_PORTAL_GPU=verify to check the CPU reference");
        Random seeds = new Random(34222645);
        int[] regions = {-46874, -1024, -2, -1, 0, 1, 1024, 46874};
        int count = 16384;
        var batch = new VillageGpu264(count, true);
        for (int i = 0; i < count; i++) {
            long seed = seeds.nextLong();
            int x = regions[i % regions.length], z = regions[(i / regions.length) % regions.length];
            var placement = new Random(seed + 341873128712L*x + 132897987541L*z + 34222645);
            batch.add(seed, x*40 + placement.nextInt(25), z*40 + placement.nextInt(25));
        }
        int[] masks = batch.evaluate();
        int absent = 0;
        for (int mask : masks) {
            if (mask == -2) absent++;
            else if (mask < 0 || (mask >>> 8) == 0) throw new AssertionError("Unresolved candidate");
        }
        System.out.printf("CPU and CUDA agreed on %d placements, including %d absent portals%n", count, absent);
    }
}
