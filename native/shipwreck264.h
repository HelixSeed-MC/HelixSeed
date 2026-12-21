#pragma once

// Only these eight items come exclusively from the treasure marker.
// Other requirements are left to vanilla, including map and supply rolls.
namespace shipwreck264 {
inline constexpr const char *items[] = {
    "iron_ingot", "gold_ingot", "emerald", "diamond", "experience_bottle",
    "iron_nugget", "gold_nugget", "lapis_lazuli"
};
using Counts = std::array<int, std::size(items)>;

inline Counts roll(uint64_t seed) {
    uint64_t state = (seed ^ JAVA_MULT) & JAVA_MASK;
    auto pick = [&](unsigned bound) { return native_java_next_int_exact(state, bound); };
    Counts counts{};
    for (unsigned n = 3 + pick(4); n; --n) {
        const auto w = pick(150);
        const int item = w < 90 ? 0 : w < 100 ? 1 : w < 140 ? 2 : w < 145 ? 3 : 4;
        counts[item] += item < 3 ? 1 + pick(5) : 1;
    }
    for (unsigned n = 2 + pick(4); n; --n) {
        const auto w = pick(80);
        counts[w < 50 ? 5 : w < 60 ? 6 : 7] += 1 + pick(10);
    }
    return counts;
}

struct Location { int cx, cz, containers; };
struct Marker { int x, z; };
struct Hull { Marker treasure, map, supply; };

inline Location locate(uint64_t state, int cx, int cz, bool beach) {
    // Degraded templates retain the same container coordinates. A missing
    // treasure marker excludes all treasure-only items in that template.
    constexpr Hull ocean[] = {
        {{6,24},{5,18},{4,9}}, // mast
        {{2,24},{3,17},{4,8}}, {}, {{2,12},{3,5},{}}, // inverted
        {{3,24},{6,19},{5,8}}, {}, {{3,13},{6,8},{}}, // sideways
        {{6,24},{5,18},{4,8}}, {}, {{6,12},{5,6},{}}  // upright
    };
    constexpr int beached[] = {0,4,5,6,7,8,9,0,7,8,9};
    const int rotation = native_java_next_int_exact(state, 4);
    const int k = beach ? beached[native_java_next_int_exact(state, 11)]
                        : int(native_java_next_int_exact(state, 20)) % 10;
    auto chunk = [&](Marker p) {
        int x = p.x - 4, z = p.z - 15;
        layout264::rotate(x, z, rotation);
        return std::pair{cx + ((x+4)>>4), cz + ((z+15)>>4)};
    };
    const auto &h = ocean[k];
    if (!h.treasure.x) return {};
    const auto target = chunk(h.treasure);
    return {target.first, target.second, 1 + (chunk(h.map)==target) +
            (h.supply.x && chunk(h.supply)==target)};
}

inline NativeXoroshiro128PlusPlus stream(uint64_t seed, Location loc, bool beach, bool adjust) {
    auto rng = native_xoroshiro_seed(native_exact_feature_seed_12111(
        seed, loc.cx, loc.cz, beach ? 36 : 35, 4));
    if (adjust) while (native_xoroshiro_next_bits(rng,31) >= 2147483646U) {}
    return rng;
}

inline bool possible(uint64_t seed, uint64_t state, int x, int z, bool beach,
                     const PreparedLootFilter &check) {
    Counts required{};
    bool test = false;
    for (const auto &req : check.required)
        for (size_t i = 0; i < required.size(); ++i)
            if (req.item == items[i]) {
                required[i] = std::max(required[i], req.count);
                test = true;
            }
    if (!test) return true;
    const auto loc = locate(state,x >> 4,z >> 4,beach);
    if (!loc.containers) return false;
    // At most one draw per placed container, then one per data marker in
    // this chunk. Include skipped blocks and both possible height states.
    for (int adjusted = 0; adjusted <= int(beach); ++adjusted) {
        auto rng = stream(seed, loc, beach, adjusted);
        for (int i = 0; i < 2*loc.containers; ++i) {
            const auto loot = native_xoroshiro_next_long_java(rng);
            if (!loot) return true;
            const auto counts = roll(loot);
            bool pass = true;
            for (size_t k = 0; k < required.size(); ++k)
                if (counts[k] < required[k]) pass = false;
            if (pass) return true;
        }
    }
    return false;
}
} // namespace shipwreck264
