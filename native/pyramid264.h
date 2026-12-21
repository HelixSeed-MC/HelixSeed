#pragma once

// A desert pyramid's four chests occupy offsets 8..12 in its start
// chunk for every orientation. postProcess uses one nextInt(3) for its
// height before placing the chests. Skipped placements can only shorten
// the sequence. Use the full four-roll total as an upper bound.
namespace pyramid264 {
struct Item { const char *name; int weight, min, max; };
inline constexpr Item items[] = {
    {"diamond",5,1,3}, {"iron_ingot",15,1,5}, {"gold_ingot",15,2,7},
    {"emerald",15,1,3}, {"bone",25,4,6}, {"spider_eye",25,1,3},
    {"rotten_flesh",25,3,7}, {"leather",20,1,5}, {"copper_horse_armor",15,1,1},
    {"iron_horse_armor",15,1,1}, {"golden_horse_armor",10,1,1}, {"diamond_horse_armor",5,1,1},
    {"enchanted_book",20,1,1}, {"golden_apple",20,1,1}, {"enchanted_golden_apple",2,1,1},
    {"gunpowder",0,1,8}, {"string",0,1,8}, {"sand",0,1,8},
    {"dune_armor_trim_smithing_template",0,2,2}
};
using Counts = std::array<int, std::size(items)>;

static_assert([] {
    int weight = 0;
    for (auto item : items) weight += item.weight;
    return weight;
}() == 232);

inline std::array<uint64_t,4> chest_seeds(uint64_t seed, int cx, int cz) {
    auto rng = native_xoroshiro_seed(native_exact_feature_seed_12111(seed,cx,cz,19,4));
    // WorldgenRandom.nextInt uses the high 31 bits with Java rejection.
    while (native_xoroshiro_next_bits(rng,31) >= 2147483646U) {}
    std::array<uint64_t,4> out;
    for (auto &chest : out) chest = native_xoroshiro_next_long_java(rng);
    return out;
}

inline void roll(uint64_t seed, Counts &counts) {
    uint64_t state = (seed ^ JAVA_MULT) & JAVA_MASK;
    auto pick = [&](unsigned bound) { return native_java_next_int_exact(state, bound); };
    // 26.4 on_random_loot tag order, including curses and treasure options.
    constexpr int levels[] = {4,4,4,4,4,3,1,3,3,5,5,5,2,2,3,3,5,1,3,3,
                              5,2,1,1,3,3,3,5,3,1,1,3,4,5,4,3,1,1,2,1};
    for (unsigned n = 2 + pick(3); n; --n) {
        int draw = pick(247);
        if (draw >= 232) continue;
        int k = 0;
        while (draw >= items[k].weight) draw -= items[k++].weight;
        const auto &item = items[k];
        counts[k] += item.min;
        if (item.min != item.max) counts[k] += pick(item.max - item.min + 1);
        if (k == 12) {
            const int max_level = levels[pick(std::size(levels))];
            if (max_level > 1) pick(max_level);
        }
    }
    constexpr int second[] = {4,15,6,16,17};
    for (int i = 0; i < 4; ++i) {
        const int item = second[pick(50)/10];
        counts[item] += 1 + pick(8);
    }
    if (pick(7) == 6) counts[18] += 2;
}

inline bool possible(uint64_t seed, int x, int z, const PreparedLootFilter &check) {
    Counts total{};
    for (auto chest : chest_seeds(seed,x >> 4,z >> 4)) {
        if (!chest) return true;
        roll(chest,total);
    }
    for (const auto &req : check.required)
        for (size_t i = 0; i < total.size(); ++i)
            if (req.item == items[i].name && total[i] < req.count) return false;
    return true;
}
} // namespace pyramid264
