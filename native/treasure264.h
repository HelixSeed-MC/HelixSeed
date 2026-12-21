#pragma once

// BuriedTreasurePiece occupies a single column. No random calls precede
// createChest in postProcess. Vanilla still decides whether the start and
// the physical container exist. Only impossible rolls can be eliminated.
namespace treasure264 {
inline constexpr const char *items[] = {
    "heart_of_the_sea", "iron_ingot", "gold_ingot", "tnt", "emerald",
    "diamond", "prismarine_crystals", "leather_chestplate", "iron_sword",
    "iron_spear", "cooked_cod", "cooked_salmon", "potion",
    "copper_nautilus_armor", "iron_nautilus_armor", "golden_nautilus_armor",
    "diamond_nautilus_armor"
};
using Counts = std::array<int, std::size(items)>;

inline uint64_t chest_seed(uint64_t seed, int cx, int cz) {
    // First entry in the underground structures step of the 26.4 registry.
    return native_exact_feature_loot_seed_12111(seed, cx, cz, 0, 3);
}

inline Counts roll(uint64_t seed) {
    uint64_t state = (seed ^ JAVA_MULT) & JAVA_MASK;
    auto pick = [&](unsigned bound) { return native_java_next_int_exact(state, bound); };
    Counts counts{};
    counts[0] = 1;
    for (unsigned n = 5 + pick(4); n; --n) {
        const auto w = pick(35);
        const int item = w < 20 ? 1 : w < 30 ? 2 : 3;
        counts[item] += 1 + pick(item == 3 ? 2 : 4);
    }
    for (unsigned n = 1 + pick(3); n; --n) {
        const int item = 4 + pick(15) / 5;
        counts[item] += (item == 4 ? 4 : 1) + pick(item == 5 ? 2 : 5);
    }
    if (pick(2)) counts[7 + pick(3)]++;
    for (int i = 0; i < 2; ++i) {
        const int item = 10 + pick(2);
        counts[item] += 2 + pick(3);
    }
    counts[12] = pick(3);
    const auto armor = pick(185);
    if (armor >= 148)
        counts[armor < 168 ? 13 : armor < 178 ? 14 : armor < 183 ? 15 : 16]++;
    return counts;
}

inline bool possible(uint64_t seed, int x, int z, const PreparedLootFilter &check) {
    const auto chest = chest_seed(seed, x >> 4, z >> 4);
    if (!chest) return true;
    const auto counts = roll(chest);
    for (const auto &req : check.required) {
        for (size_t i = 0; i < counts.size(); ++i)
            if (req.item == items[i] && counts[i] < req.count) return false;
    }
    return true;
}
} // namespace treasure264
