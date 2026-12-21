package GPULootSeedFinder.loot12111;

import com.google.gson.JsonObject;
import java.util.Arrays;
import java.util.HashMap;
import java.util.Map;

final class Aquifer263 {
    static final byte AIR = 0, SOLID = 1, WATER = 2, LAVA = 3;
    private static final Fluid DEEP_LAVA = new Fluid(-54, LAVA);
    private static final int NO_FLUID = -32512;
    private static final int[][] SURFACE_OFFSETS = {{0, 0}, {-2, -1}, {-1, -1}, {0, -1}, {1, -1}, {-3, 0}, {-2, 0},
        {-1, 0}, {1, 0}, {-2, 1}, {-1, 1}, {0, 1}, {1, 1}};
    private record Fluid(int level, byte kind) {
        byte at(int y) {
            return y < level ? kind : AIR;
        }
    }
    private static final class Cell {
        final int x, y, z;
        Fluid fluid;
        Cell(int x, int y, int z) {
            this.x = x;
            this.y = y;
            this.z = z;
        }
    }

    private final Density263.Field barrier, floodedness, spread, lava, exclusion, surface;
    private final Noise263.Factory random;
    private final Fluid sea;
    private final Map<Long, Integer> surfaceCache = new HashMap<>();
    private final Map<Long, Cell> cells = new HashMap<>();
    private final int[] distances = new int[3];
    private final Cell[] closest = new Cell[3];

    Aquifer263(JsonObject settings, Density263 density, Noise263 noise, int seaLevel) {
        barrier = density.compile(settings.get("barrier"));
        floodedness = density.compile(settings.get("fluid_level_floodedness"));
        spread = density.compile(settings.get("fluid_level_spread"));
        lava = density.compile(settings.get("lava"));
        exclusion = density.compile(settings.get("exclusion"));
        surface = density.compile(settings.get("surface_level"));
        random = noise.aquifer();
        sea = new Fluid(seaLevel, WATER);
    }

    private int surfaceLevel(int x, int z) {
        int qx = x & ~3, qz = z & ~3;
        return surfaceCache.computeIfAbsent(
            Density263.columnKey(qx, qz), k -> (int) Math.floor(surface.sample(qx, 0, qz)));
    }
    int samplingCeiling(int x, int z) {
        int gx = (x - 5) >> 4, gz = (z - 5) >> 4;
        int max = Integer.MIN_VALUE;
        for (int qz = gz * 16; qz <= gz * 16 + 25; qz += 4)
            for (int qx = gx * 16; qx <= gx * 16 + 25; qx += 4)
                max = Math.max(max, surfaceLevel(qx, qz));
        return (Math.floorDiv(max + 20, 12) + 1) * 12 + 10;
    }
    private Fluid global(int y) {
        return y < Math.min(-54, sea.level) ? DEEP_LAVA : sea;
    }
    private Cell cell(int gx, int gy, int gz) {
        return cells.computeIfAbsent(Density263.blockKey(gx, gy, gz), k -> {
            Noise263.Rng rng = random.at(gx, gy, gz);
            return new Cell(gx * 16 + rng.nextInt(10), gy * 12 + rng.nextInt(9), gz * 16 + rng.nextInt(10));
        });
    }
    private Fluid fluid(Cell c) {
        if (c.fluid == null)
            c.fluid = fluid(c.x, c.y, c.z);
        return c.fluid;
    }
    private Fluid fluid(int x, int y, int z) {
        Fluid fallback = global(y);
        int lowest = Integer.MAX_VALUE;
        boolean wet = false;
        for (int[] offset : SURFACE_OFFSETS) {
            int height = surfaceLevel(x + offset[0] * 16, z + offset[1] * 16);
            int adjusted = height + 8;
            boolean center = offset[0] == 0 && offset[1] == 0;
            if (center && y - 12 > adjusted)
                return fallback;
            boolean above = y + 12 > adjusted;
            if ((above || center) && global(adjusted).at(adjusted) != AIR) {
                if (center)
                    wet = true;
                if (above)
                    return global(adjusted);
            }
            lowest = Math.min(lowest, height);
        }
        int height = NO_FLUID;
        if (exclusion.sample(x, y, z) <= 0) {
            double factor = wet ? 1 - Math.max(0, Math.min(1, (lowest + 8 - y) / 64.0)) : 0;
            double observed = Density263.clamp(floodedness.sample(x, y, z), -1, 1);
            if (observed > mapFlood(factor, -0.3, 0.8)) {
                height = fallback.level;
            } else if (observed > mapFlood(factor, -0.8, 0.4)) {
                int gy = Math.floorDiv(y, 40);
                float value = spread.sample(x >> 4, gy, z >> 4) * 10;
                height = Math.min(lowest, gy * 40 + 20 + (int) Math.floor(value / 3.0) * 3);
            }
        }
        byte material = fallback.kind;
        if (height <= -10 && height != NO_FLUID && material != LAVA
            && Math.abs(lava.sample(x >> 6, Math.floorDiv(y, 40), z >> 6)) > 0.3)
            material = LAVA;
        return new Fluid(height, material);
    }
    private static double mapFlood(double f, double from, double to) {
        return from + (1 - f) * (to - from);
    }
    private static double similarity(int a, int b) {
        return 1 - (b - a) / 25.0;
    }

    byte material(int x, int y, int z, float density, int ceiling) {
        if (density > 0)
            return SOLID;
        byte global = global(y).at(y);
        if (y > ceiling || global == LAVA)
            return global;
        Arrays.fill(distances, Integer.MAX_VALUE);
        int gx = (x - 5) >> 4, gy = Math.floorDiv(y + 1, 12), gz = (z - 5) >> 4;
        for (int dx = 0; dx <= 1; dx++)
            for (int dy = -1; dy <= 1; dy++)
                for (int dz = 0; dz <= 1; dz++) {
                    Cell c = cell(gx + dx, gy + dy, gz + dz);
                    int a = x - c.x, b = y - c.y, d = z - c.z, dist = a * a + b * b + d * d;
                    for (int i = 0; i < 3; i++)
                        if (dist <= distances[i]) {
                            for (int j = 2; j > i; j--) {
                                distances[j] = distances[j - 1];
                                closest[j] = closest[j - 1];
                            }
                            distances[i] = dist;
                            closest[i] = c;
                            break;
                        }
                }
        Fluid a = fluid(closest[0]);
        byte substance = a.at(y);
        double ab = similarity(distances[0], distances[1]);
        if (ab <= 0 || (substance == WATER && global(y - 1).at(y - 1) == LAVA))
            return substance;
        Fluid b = fluid(closest[1]);
        if (density + ab * pressure(x, y, z, a, b) > 0)
            return SOLID;
        double ac = similarity(distances[0], distances[2]), bc = similarity(distances[1], distances[2]);
        if (ac > 0 || bc > 0) {
            Fluid c = fluid(closest[2]);
            if (ac > 0 && density + ab * ac * pressure(x, y, z, a, c) > 0)
                return SOLID;
            if (bc > 0 && density + ab * bc * pressure(x, y, z, b, c) > 0)
                return SOLID;
        }
        return substance;
    }
    private double pressure(int x, int y, int z, Fluid a, Fluid b) {
        byte k1 = a.at(y), k2 = b.at(y);
        if ((k1 == LAVA && k2 == WATER) || (k1 == WATER && k2 == LAVA))
            return 2;
        int diff = Math.abs(a.level - b.level);
        if (diff == 0)
            return 0;
        double offset = y + 0.5 - 0.5 * (a.level + b.level);
        double edge = diff / 2.0 - Math.abs(offset), gradient;
        if (offset > 0)
            gradient = edge / (edge > 0 ? 1.5 : 2.5);
        else {
            edge += 3;
            gradient = edge / (edge > 0 ? 3.0 : 10.0);
        }
        double value = gradient < -2 || gradient > 2 ? 0 : barrier.sample(x, y, z);
        return 2 * (value + gradient);
    }
}
