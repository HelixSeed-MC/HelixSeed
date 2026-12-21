package GPULootSeedFinder.loot12111;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import java.util.HashMap;
import java.util.Map;
import java.util.function.DoubleUnaryOperator;

final class Density263 {
    @FunctionalInterface
    interface Field {
        float sample(int x, int y, int z);
    }
    private final JsonObject definitions;
    private final Noise263 noise;
    private final Map<String, Field> loaded = new HashMap<>();

    Density263(JsonObject definitions, Noise263 noise) {
        this.definitions = definitions;
        this.noise = noise;
    }

    Field compile(JsonElement spec) {
        if (spec == null)
            return (x, y, z) -> 0;
        if (spec.isJsonPrimitive()) {
            if (spec.getAsJsonPrimitive().isNumber()) {
                float v = spec.getAsFloat();
                return (x, y, z) -> v;
            }
            String name = id(spec.getAsString());
            Field known = loaded.get(name);
            if (known == null) {
                JsonElement target = definitions.get(name);
                if (target == null)
                    throw new IllegalArgumentException("Unknown density function " + name);
                known = compile(target);
                // The bundled climate noise and its shifts have no Y component.
                // Reuse cached samples through the full vertical density column.
                switch (name) {
                    case "shift_x", "shift_z", "overworld/continents", "overworld/erosion", "overworld/ridges" -> {
                        Field column = known;
                        known = (x, y, z) -> column.sample(x, 0, z);
                    }
                }
                loaded.put(name, known);
            }
            return known;
        }
        JsonObject j = spec.getAsJsonObject();
        String type = id(j.get("type").getAsString());
        return switch (type) {
            case "add", "sub", "mul", "div", "min", "max" ->
                binary(type, compile(j.get("left")), compile(j.get("right")));
            case "abs" -> unary(j, Math::abs);
            case "half_negative" -> unary(j, v -> v < 0 ? v * 0.5 : v);
            case "quarter_negative" -> unary(j, v -> v < 0 ? v * 0.25 : v);
            case "square" -> unary(j, v -> (float) v * (float) v);
            case "cube" -> unary(j, v -> (float) v * (float) v * (float) v);
            case "squeeze" ->
                unary(j, v -> {
                    float a = clamp((float) v, -1, 1);
                    return a / 2 - a * a * a / 24;
                });
            case "clamp" -> {
                float lo = num(j, "min"), hi = num(j, "max");
                yield unary(j, v -> clamp((float) v, lo, hi));
            }
            case "beardifier", "blend_offset" -> (x, y, z) -> 0;
            case "blend_alpha" -> (x, y, z) -> 1;
            case "blend_density" -> compile(j.get("input"));
            case "cache" -> cache(compile(j.get("input")));
            case "gradient" -> gradient(j);
            case "noise", "shift_a", "shift_b" -> noise(j, type);
            case "lerp" -> {
                Field a = compile(j.get("alpha")), l = compile(j.get("first")), r = compile(j.get("second"));
                yield(x, y, z) -> {
                    float k = a.sample(x, y, z);
                    return k == 0 ? l.sample(x, y, z)
                        : k == 1  ? r.sample(x, y, z)
                                  : Noise263.lerp(k, l.sample(x, y, z), r.sample(x, y, z));
                };
            }
            case "spline" -> spline(j.get("spline"));
            case "range_choice" -> {
                Field in = compile(j.get("input")), yes = compile(j.get("when_in_range")),
                      no = compile(j.get("when_out_of_range"));
                float lo = num(j, "min_inclusive"), hi = num(j, "max_exclusive");
                yield(x, y, z) -> {
                    float a = in.sample(x, y, z);
                    return (a >= lo && a < hi ? yes : no).sample(x, y, z);
                };
            }
            case "weird_scaled_sampler" -> {
                Field input = compile(j.get("input"));
                Noise263.Noise n = noise.normal(id(j.get("noise").getAsString()));
                boolean three = j.get("rarity_value_mapper").getAsString().equals("type_1");
                yield (x, y, z) -> {
                    float a = input.sample(x, y, z);
                    double scale = three ? (a < -.5 ? .75 : a < 0 ? 1 : a < .5 ? 1.5 : 2)
                            : (a < -.75 ? .5 : a < -.5 ? .75 : a < .5 ? 1 : a < .75 ? 2 : 3);
                    return (float) (scale * Math.abs(n.get(x / scale, y / scale, z / scale)));
                };
            }
            case "interval_select" -> interval(j);
            case "upscale" -> {
                // Both bundled horizontal axes use the same linear grid.
                var xAxis = j.getAsJsonObject("x");
                var yAxis = j.getAsJsonObject("y");
                if (!xAxis.equals(j.get("z")) || !"interpolate_linear".equals(xAxis.get("mode").getAsString())
                    || !"interpolate_linear".equals(yAxis.get("mode").getAsString()))
                    throw new IllegalArgumentException("Unsupported density upscale axes");
                yield interpolated(cache(compile(j.get("input"))), integer(xAxis, "cell_size"), integer(yAxis, "cell_size"));
            }
            case "interpolated" ->
                interpolated(cache(compile(j.get("input"))), integer(j, "cell_size_xz"), integer(j, "cell_size_y"));
            case "old_blended_noise" -> {
                Noise263.Noise n = noise.blended(j);
                yield(x, y, z) -> n.get(x, y, z);
            }
            case "find_top_surface" -> top(j);
            default -> throw new IllegalArgumentException("Unsupported density operation " + type);
        };
    }

    private static Field cache(Field field) {
        Map<Long, Float> values = new HashMap<>();
        return (x, y, z) -> {
            long k = blockKey(x, y, z);
            Float v = values.get(k);
            if (v == null) {
                v = field.sample(x, y, z);
                values.put(k, v);
            }
            return v;
        };
    }

    static long blockKey(int x, int y, int z) {
        return ((x & 0x3ffffffL) << 38) | ((z & 0x3ffffffL) << 12) | (y & 0xfffL);
    }
    static long columnKey(int x, int z) {
        return ((long) x << 32) | (z & 0xffffffffL);
    }
    static String id(String s) {
        return s.startsWith("minecraft:") ? s.substring(10) : s;
    }
    static float clamp(float v, float l, float h) {
        return Math.max(l, Math.min(h, v));
    }
    private static float num(JsonObject j, String key) {
        return j.get(key).getAsFloat();
    }
    private static int integer(JsonObject j, String key) {
        return j.get(key).getAsInt();
    }

    private static Field binary(String op, Field a, Field b) {
        return switch (op) {
            case "add" -> (x, y, z) -> a.sample(x, y, z) + b.sample(x, y, z);
            case "sub" -> (x, y, z) -> a.sample(x, y, z) - b.sample(x, y, z);
            case "mul" ->
                (x, y, z) -> {
                    float left = a.sample(x, y, z);
                    return left == 0 ? 0 : left * b.sample(x, y, z);
                };
            case "div" -> (x, y, z) -> a.sample(x, y, z) / b.sample(x, y, z);
            case "min" -> (x, y, z) -> Math.min(a.sample(x, y, z), b.sample(x, y, z));
            case "max" -> (x, y, z) -> Math.max(a.sample(x, y, z), b.sample(x, y, z));
            default -> throw new IllegalArgumentException(op);
        };
    }
    private Field unary(JsonObject j, DoubleUnaryOperator f) {
        Field in = compile(j.get("input"));
        return (x, y, z) -> (float) f.applyAsDouble(in.sample(x, y, z));
    }
    private static Field gradient(JsonObject j) {
        int from = integer(j, "from_coordinate"), to = integer(j, "to_coordinate");
        float v = num(j, "from_value"), delta = (num(j, "to_value") - v) / (to - from);
        String axis = j.get("axis").getAsString();
        return (x, y, z)
                   -> v
            + (Math.max(Math.min(from, to),
                   Math.min(Math.max(from, to),
                       axis.equals("y")       ? y
                           : axis.equals("x") ? x
                                              : z))
                  - from)
                * delta;
    }
    private Field noise(JsonObject j, String type) {
        Noise263.Noise n = noise.normal(id(j.get("noise").getAsString()));
        if (type.equals("shift_a"))
            return (x, y, z) -> 4 * n.get(x * 0.25, 0, z * 0.25);
        if (type.equals("shift_b"))
            return (x, y, z) -> 4 * n.get(z * 0.25, x * 0.25, 0);
        double horizontal = j.get("xz_scale").getAsDouble(), vertical = j.get("y_scale").getAsDouble();
        Field sx = compile(j.get("shift_x")), sy = compile(j.get("shift_y")), sz = compile(j.get("shift_z"));
        return (x, y, z)
                   -> n.get(x * horizontal + sx.sample(x, y, z), y * vertical + sy.sample(x, y, z),
                       z * horizontal + sz.sample(x, y, z));
    }
    private Field interval(JsonObject j) {
        Field input = compile(j.get("input"));
        JsonArray cuts = j.getAsJsonArray("thresholds"), funcs = j.getAsJsonArray("functions");
        float[] threshold = new float[cuts.size()];
        Field[] f = new Field[funcs.size()];
        for (int i = 0; i < threshold.length; i++)
            threshold[i] = cuts.get(i).getAsFloat();
        for (int i = 0; i < f.length; i++)
            f[i] = compile(funcs.get(i));
        return (x, y, z) -> {
            float a = input.sample(x, y, z);
            int i = 0;
            while (i < threshold.length && a >= threshold[i])
                i++;
            return f[i].sample(x, y, z);
        };
    }
    private Field top(JsonObject j) {
        Field density = compile(j.get("density")), limit = compile(j.get("upper_bound"));
        int min = integer(j, "lower_bound"), height = integer(j, "cell_height");
        return (x, y, z) -> {
            int upper = (int) Math.floor(limit.sample(x, 0, z) / height) * height;
            for (int at = upper; at > min; at -= height)
                if (density.sample(x, at, z) > 0)
                    return at;
            return min;
        };
    }
    private Field spline(JsonElement spec) {
        if (spec.isJsonPrimitive()) {
            float value = spec.getAsFloat();
            return (x, y, z) -> value;
        }
        JsonObject j = spec.getAsJsonObject();
        Field point = compile(j.get("coordinate"));
        JsonArray ps = j.getAsJsonArray("points");
        float[] loc = new float[ps.size()], der = new float[ps.size()];
        Field[] val = new Field[ps.size()];
        for (int i = 0; i < loc.length; i++) {
            JsonObject p = ps.get(i).getAsJsonObject();
            loc[i] = num(p, "location");
            der[i] = num(p, "derivative");
            val[i] = spline(p.get("value"));
        }
        return (x, y, z) -> {
            float at = point.sample(x, y, z);
            int i = 0;
            while (i < loc.length && at >= loc[i])
                i++;
            if (i == 0)
                return val[0].sample(x, y, z) + der[0] * (at - loc[0]);
            int start = i - 1;
            float left = val[start].sample(x, y, z);
            if (i == loc.length)
                return left + der[start] * (at - loc[start]);
            float right = val[i].sample(x, y, z), dx = loc[i] - loc[start], t = (at - loc[start]) / dx;
            float a = der[start] * dx - (right - left), b = -der[i] * dx + (right - left);
            return Noise263.lerp(t, left, right) + t * (1 - t) * Noise263.lerp(t, a, b);
        };
    }
    private static Field interpolated(Field f, int w, int h) {
        return (x, y, z) -> {
            int dx = Math.floorMod(x, w), dy = Math.floorMod(y, h), dz = Math.floorMod(z, w);
            int a = x - dx, b = y - dy, c = z - dz;
            if ((dx | dy | dz) == 0)
                return f.sample(x, y, z);
            float tx = (float) dx / w, ty = (float) dy / h, tz = (float) dz / w;
            float p = Noise263.lerp(ty, Noise263.lerp(tx, f.sample(a, b, c), f.sample(a + w, b, c)),
                Noise263.lerp(tx, f.sample(a, b + h, c), f.sample(a + w, b + h, c)));
            float q = Noise263.lerp(ty, Noise263.lerp(tx, f.sample(a, b, c + w), f.sample(a + w, b, c + w)),
                Noise263.lerp(tx, f.sample(a, b + h, c + w), f.sample(a + w, b + h, c + w)));
            return Noise263.lerp(tz, p, q);
        };
    }
}
