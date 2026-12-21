package GPULootSeedFinder.loot12111;

import com.google.gson.JsonObject;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Random;

final class Noise263 {
    private static final long GOLDEN = -7046029254386353131L;
    private static final long SILVER = 7640891576956012809L;
    private static final double SECOND = 1.0181268882175227;
    private static final double PERLIN_SD = 0.2702247831245211;
    private static final Map<String, long[]> HASHES = new java.util.concurrent.ConcurrentHashMap<>();

    @FunctionalInterface
    interface Noise {
        float get(double x, double y, double z);
    }
    interface Rng {
        long nextLong();
        double nextDouble();
        int nextInt(int bound);
        Factory positional();
    }
    interface Factory {
        Rng hash(String name);
        Rng at(int x, int y, int z);
    }

    private record XorFactory(long lo, long hi) implements Factory {
        public Rng hash(String name) {
            long[] hash = HASHES.computeIfAbsent(name, Noise263::digest);
            return new Xoroshiro(lo ^ hash[0], hi ^ hash[1]);
        }
        public Rng at(int x, int y, int z) {
            return new Xoroshiro(lo ^ positionSeed(x, y, z), hi);
        }
    }
    private record LegacyFactory(long seed) implements Factory {
        public Rng hash(String name) {
            return new Legacy(seed ^ name.hashCode());
        }
        public Rng at(int x, int y, int z) {
            return new Legacy(seed ^ positionSeed(x, y, z));
        }
    }

    private static final class Legacy implements Rng {
        private final Random random;
        Legacy(long seed) {
            random = new Random(seed);
        }
        public long nextLong() {
            return random.nextLong();
        }
        public int nextInt(int bound) {
            return random.nextInt(bound);
        }
        public double nextDouble() {
            return random.nextDouble();
        }
        public Factory positional() {
            return new LegacyFactory(nextLong());
        }
        void skipOctave() {
            for (int i = 0; i < 262; i++)
                random.nextInt();
        }
    }
    private static final class Xoroshiro implements Rng {
        private long lo, hi;
        Xoroshiro(long lo, long hi) {
            this.lo = (lo | hi) == 0 ? GOLDEN : lo;
            this.hi = (lo | hi) == 0 ? SILVER : hi;
        }
        public long nextLong() {
            long a = lo, b = hi;
            long result = Long.rotateLeft(a + b, 17) + a;
            b ^= a;
            lo = Long.rotateLeft(a, 49) ^ b ^ (b << 21);
            hi = Long.rotateLeft(b, 28);
            return result;
        }
        public int nextInt(int bound) {
            long product = (nextLong() & 0xffffffffL) * bound;
            long threshold = (1L << 32) % bound;
            while ((product & 0xffffffffL) < threshold)
                product = (nextLong() & 0xffffffffL) * bound;
            return (int) (product >>> 32);
        }
        public double nextDouble() {
            return (nextLong() >>> 11) * 0x1.0p-53;
        }
        public Factory positional() {
            return new XorFactory(nextLong(), nextLong());
        }
    }

    private static long positionSeed(int x, int y, int z) {
        long n = (x * 3129871) ^ z * 116129781L ^ y;
        return (n * n * 42317861L + n * 11L) >> 16;
    }
    private static long mix(long seed) {
        seed = (seed ^ (seed >>> 30)) * -4658895280553007687L;
        seed = (seed ^ (seed >>> 27)) * -7723592293110705685L;
        return seed ^ (seed >>> 31);
    }
    private static long[] digest(String name) {
        try {
            var bytes = ByteBuffer.wrap(MessageDigest.getInstance("MD5").digest(name.getBytes(StandardCharsets.UTF_8)));
            return new long[] {bytes.getLong(), bytes.getLong()};
        } catch (NoSuchAlgorithmException ex) {
            throw new IllegalStateException(ex);
        }
    }

    private final long seed;
    private final boolean nether;
    private final JsonObject definitions;
    private final Map<String, Noise> samplers = new HashMap<>();
    private final Factory base;

    Noise263(long seed, boolean nether, JsonObject definitions) {
        this.seed = seed;
        this.nether = nether;
        this.definitions = definitions;
        long xor = seed ^ SILVER;
        base = (nether ? new Legacy(seed) : new Xoroshiro(mix(xor), mix(xor + GOLDEN))).positional();
    }
    Factory aquifer() {
        return base.hash("minecraft:aquifer").positional();
    }
    Noise normal(String name) {
        return samplers.computeIfAbsent(name, this::createNormal);
    }

    private Noise createNormal(String name) {
        JsonObject p = definitions.getAsJsonObject(name);
        int count = p.has("octave_count") ? p.get("octave_count").getAsInt() : 1;
        int first = p.get("base_octave").getAsInt();
        double amplitude = p.has("base_amplitude") ? p.get("base_amplitude").getAsDouble() : 1.0;
        var mods = p.getAsJsonArray("amplitude_modifiers");
        double[] modifiers = new double[count];
        for (int i = 0; i < count; i++)
            modifiers[i] = mods == null ? 1.0 : mods.get(i).getAsDouble();
        String normalization = p.has("normalize") ? p.get("normalize").getAsString() : "enabled";
        double scale = amplitude;
        if (!normalization.equals("disabled") && !normalization.equals("false"))
            scale *= Math.scalb(1.0, count - 1) / (Math.scalb(1.0, count) - 1.0);

        int min = count, max = -1;
        double target = 0, variance = 0;
        double[] amps = new double[count];
        for (int i = 0; i < count; i++) {
            amps[i] = Math.scalb(scale, -i) * modifiers[i];
            if (amps[i] != 0) {
                min = Math.min(min, i);
                max = i;
            }
            double a = Math.abs(amps[i]);
            target += a;
            variance += (PERLIN_SD * a) * (PERLIN_SD * a);
        }
        double factor = variance == 0 ? 0 : target / 3.0 / (Math.sqrt(variance) * Math.sqrt(2.0));
        if (normalization.equals("legacy") && factor != 0)
            factor = amplitude * 0.5 / 3.0 / (0.1 * (1 + 1.0 / (max - min + 1)));
        if (name.equals("nether/temperature") || name.equals("nether/vegetation")) {
            Legacy legacy = new Legacy(seed + (name.endsWith("vegetation") ? 1 : 0));
            List<Layer> layers = new ArrayList<>();
            appendNether(layers, legacy, first, modifiers, 1, (float) (factor * amplitude));
            appendNether(layers, legacy, first, modifiers, SECOND, (float) (factor * amplitude));
            return stack(layers);
        }
        Rng random = base.hash("minecraft:" + name);
        Factory left = random.positional(), right = random.positional();
        List<Layer> layers = new ArrayList<>();
        for (int i = 0; i < count; i++)
            if (amps[i] != 0) {
                String salt = "octave_" + (first + i);
                double f = Math.scalb(1.0, first + i);
                float a = (float) (factor * amps[i]);
                layers.add(new Layer(new Perlin(left.hash(salt), 0), f, a));
                layers.add(new Layer(new Perlin(right.hash(salt), 0), f * SECOND, a));
            }
        return stack(layers);
    }

    private static void appendNether(
        List<Layer> out, Legacy random, int first, double[] modifiers, double multiplier, float amp) {
        int zero = -first, count = modifiers.length;
        Perlin start = new Perlin(random, 0);
        Perlin[] octaves = new Perlin[count];
        if (zero < count && modifiers[zero] != 0)
            octaves[zero] = start;
        for (int i = zero - 1; i >= 0; i--) {
            if (i < count && modifiers[i] != 0)
                octaves[i] = new Perlin(random, 0);
            else
                random.skipOctave();
        }
        double weight = Math.scalb(1.0, count - 1) / (Math.scalb(1.0, count) - 1.0);
        for (int i = 0; i < count; i++)
            if (octaves[i] != null) {
                out.add(new Layer(octaves[i], Math.scalb(multiplier, first + i),
                    (float) (Math.scalb(weight, -i) * modifiers[i]) * amp));
            }
    }

    Noise blended(JsonObject p) {
        double sx = 684.412 * p.get("xz_scale").getAsDouble(), sy = 684.412 * p.get("y_scale").getAsDouble();
        double fx = p.get("xz_factor").getAsDouble(), fy = p.get("y_factor").getAsDouble();
        double smear = sy * p.get("smear_scale_multiplier").getAsDouble();
        Rng random = nether ? new Legacy(seed) : base.hash("minecraft:terrain");
        Noise low = fbm(random, 16, smear, 0.99998474f), high = fbm(random, 16, smear, 0.99998474f);
        Noise main = fbm(random, 8, smear / fy, 12.75);
        return (x, y, z) -> {
            float a = Math.max(0, Math.min(1, main.get(x * (sx / fx), y * (sy / fy), z * (sx / fx)) + 0.5f));
            if (a == 0)
                return low.get(x * sx, y * sy, z * sx);
            if (a == 1)
                return high.get(x * sx, y * sy, z * sx);
            return lerp(a, low.get(x * sx, y * sy, z * sx), high.get(x * sx, y * sy, z * sx));
        };
    }
    private static Noise fbm(Rng r, int n, double smear, double amp) {
        List<Layer> layers = new ArrayList<>(n);
        amp /= Math.scalb(1.0, n) - 1;
        for (int i = 0; i < n; i++) {
            double f = Math.scalb(1.0, -i);
            layers.add(new Layer(new Perlin(r, smear * f), f, (float) Math.scalb(amp, i)));
        }
        return stack(layers);
    }
    private record Layer(Perlin noise, double frequency, float amplitude) {}
    private static Noise stack(List<Layer> layers) {
        Layer[] a = layers.toArray(Layer[] ::new);
        return (x, y, z) -> {
            float sum = 0;
            for (Layer l : a) {
                double f = l.frequency();
                sum += l.amplitude() * l.noise().get(x * f, y * f, z * f);
            }
            return sum;
        };
    }

    static float lerp(float t, float a, float b) {
        return a + t * (b - a);
    }

    private static final class Perlin {
        private static final int[][] G = {{1, 1, 0}, {-1, 1, 0}, {1, -1, 0}, {-1, -1, 0}, {1, 0, 1}, {-1, 0, 1},
            {1, 0, -1}, {-1, 0, -1}, {0, 1, 1}, {0, -1, 1}, {0, 1, -1}, {0, -1, -1}, {1, 1, 0}, {0, -1, 1}, {-1, 1, 0},
            {0, -1, -1}};
        private final int[] perm = new int[256];
        private final double ox, oy, oz, smear;
        Perlin(Rng r, double smear) {
            this.smear = smear;
            ox = r.nextDouble() * 256;
            oy = r.nextDouble() * 256;
            oz = r.nextDouble() * 256;
            for (int i = 0; i < 256; i++)
                perm[i] = i;
            for (int i = 0; i < 256; i++) {
                int j = i + r.nextInt(256 - i), t = perm[i];
                perm[i] = perm[j];
                perm[j] = t;
            }
        }
        private int p(int i) {
            return perm[i & 255];
        }
        private static float ease(float f) {
            return f * f * f * (f * (f * 6 - 15) + 10);
        }
        private static double wrap(double n) {
            return n - Math.floor(n / 33554432.0 + 0.5) * 33554432.0;
        }
        private float dot(int i, int j, int k, float x, float y, float z) {
            int[] g = G[p(p(p(i) + j) + k) & 15];
            return (g[0] * x + g[2] * z) + g[1] * y;
        }
        float get(double a, double b, double c) {
            double x = wrap(a) + ox, y = wrap(b) + oy, z = wrap(c) + oz;
            int i = (int) Math.floor(x), j = (int) Math.floor(y), k = (int) Math.floor(z);
            float rx = (float) (x - i), ry = (float) (y - j), rz = (float) (z - k);
            float tx = ease(rx), ty = ease(ry), tz = ease(rz);
            if (smear != 0) {
                double frac = y - j;
                double max = (b >= 0 && b < frac) ? b : frac;
                ry = (float) (frac - Math.floor(max / smear + 1.0e-7f) * smear);
            }
            float k0 = lerp(ty, lerp(tx, dot(i, j, k, rx, ry, rz), dot(i + 1, j, k, rx - 1, ry, rz)),
                lerp(tx, dot(i, j + 1, k, rx, ry - 1, rz), dot(i + 1, j + 1, k, rx - 1, ry - 1, rz)));
            float k1 = lerp(ty, lerp(tx, dot(i, j, k + 1, rx, ry, rz - 1), dot(i + 1, j, k + 1, rx - 1, ry, rz - 1)),
                lerp(tx, dot(i, j + 1, k + 1, rx, ry - 1, rz - 1), dot(i + 1, j + 1, k + 1, rx - 1, ry - 1, rz - 1)));
            return lerp(tz, k0, k1);
        }
    }
}
