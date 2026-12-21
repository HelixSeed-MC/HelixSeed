package GPULootSeedFinder.loot12111;

import java.nio.file.Path;

/** CUDA village and ruined portal checks with CPU fallback for unresolved columns. */
public final class VillageGpu264 {
    private static final String VILLAGE_MODE = System.getenv("HELIXSEED_VILLAGE_GPU");
    private static final String PORTAL_MODE = System.getenv("HELIXSEED_PORTAL_GPU");
    private static boolean disabled;
    private static boolean loaded;
    private static native byte[] fingerprint();
    private static native int classifyStructures(long[] input, int[] masks, int mode);

    private final long[] input;
    private int offset;

    private final boolean portal;
    private final String mode;

    public static boolean enabled(int count, boolean portal) {
        String mode = portal ? PORTAL_MODE : VILLAGE_MODE;
        return !disabled && !"off".equals(mode) &&
            (portal || count >= 128 || "verify".equals(mode) || "required".equals(mode));
    }

    public VillageGpu264(int count) {
        this(count, false);
    }

    public VillageGpu264(int count, boolean portal) {
        input = new long[11 * count];
        this.portal = portal;
        mode = portal ? PORTAL_MODE : VILLAGE_MODE;
    }

    public void add(long seed, int cx, int cz) {
        if (portal) RuinedPortal263.putClimateInput(input, offset, seed, cx, cz);
        else VillageStart263.putClimateInput(input, offset, seed, cx, cz);
        offset += 11;
    }

    public int[] evaluate() {
        return evaluate(true);
    }

    public int[] evaluate(boolean variantRequired) {
        if (offset != input.length) throw new IllegalStateException("Incomplete village batch");
        int[] masks = new int[offset / 11];
        try {
            if (!loaded) {
                var root = Path.of(VillageGpu264.class.getProtectionDomain().getCodeSource().getLocation().toURI());
                System.load(root.resolve("cuda/village264.dll").toString());
                var digest = java.security.MessageDigest.getInstance("SHA-256");
                for (String resource : new String[]{"/portal-terrain-26.4.json.gz", "/village-starts-26.3.json"}) {
                    try (var in = VillageGpu264.class.getResourceAsStream(resource)) {
                        if (in == null) throw new IllegalStateException("Missing " + resource);
                        digest.update(in.readAllBytes());
                    }
                }
                if (!java.util.Arrays.equals(fingerprint(), digest.digest()))
                    throw new IllegalStateException("CUDA biome data differs from worker resources");
                loaded = true;
            }
            // 2 retains the old climate/height pass for A/B benchmarks.
            // 3 only needs presence, 4 also resolves competing loot variants.
            int pass = "climate".equals(mode) ? 0 : 1;
            if (portal) pass = "hybrid".equals(mode) ? 2 : variantRequired || "verify".equals(mode) ? 4 : 3;
            int status = classifyStructures(input, masks, pass);
            if (status != 0) throw new IllegalStateException("CUDA driver error " + status);
        } catch (Exception | LinkageError error) {
            disabled = true;
            if ("required".equals(mode) || "verify".equals(mode) || "climate".equals(mode) || "hybrid".equals(mode))
                throw new IllegalStateException("Structure GPU unavailable", error);
            return null;
        }
        if ("verify".equals(mode)) {
            java.util.stream.IntStream.range(0, masks.length).parallel().forEach(i -> {
                if (portal) {
                    int j = 11 * i;
                    long seed = input[j];
                    int cx = (int)input[j+1] >> 4, cz = (int)input[j+2] >> 4;
                    var expected = RuinedPortal263.variant264(seed, cx, cz, -1);
                    var actual = RuinedPortal263.variant264(seed, cx, cz, masks[i]);
                    if (masks[i] == -1 || !expected.equals(actual))
                        throw new IllegalStateException("CUDA portal mismatch for seed " + seed
                            + " CPU " + expected + " GPU " + actual + " mask " + masks[i]);
                    return;
                }
                int cpu = VillageStart263.cpuClimateMask(input, 11 * i, masks[i]);
                if (cpu != (masks[i] & 31)) throw new IllegalStateException("Seed " + input[11*i]
                    + " CPU biome mask " + cpu + " vs CUDA " + masks[i]);
            });
        }
        return masks;
    }
}
