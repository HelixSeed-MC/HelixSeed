#pragma once

// Negative filter only. The game still generates and inspects every possible
// match, including overlap cases and chunks with unknown RNG consumption.
namespace smith264 {
struct Item { const char *name; int weight, min, max; };
static constexpr Item entries[] = {
    {"diamond",3,1,3}, {"iron_ingot",10,1,5}, {"gold_ingot",5,1,3},
    {"bread",15,1,3}, {"apple",15,1,3}, {"iron_pickaxe",5,1,1},
    {"iron_sword",5,1,1}, {"iron_spear",5,1,1}, {"copper_spear",7,1,1},
    {"iron_chestplate",5,1,1}, {"iron_helmet",5,1,1}, {"iron_leggings",5,1,1},
    {"iron_boots",5,1,1}, {"obsidian",5,3,7}, {"oak_sapling",5,3,7},
    {"saddle",3,1,1}, {"copper_horse_armor",1,1,1}, {"iron_horse_armor",1,1,1},
    {"golden_horse_armor",1,1,1}, {"diamond_horse_armor",1,1,1}
};
using Counts = std::array<int, std::size(entries)+1>;

inline Counts roll(uint64_t loot_seed) {
    uint64_t state = (loot_seed ^ JAVA_MULT) & JAVA_MASK;
    Counts out{};
    int count = 3 + native_java_next_int_exact(state,6);
    while (count-- > 0) {
        int draw = native_java_next_int_exact(state,107);
        size_t k = 0;
        while (draw >= entries[k].weight) draw -= entries[k++].weight;
        const auto &item = entries[k];
        out[k] += item.min;
        if (item.min != item.max)
            out[k] += native_java_next_int_exact(state, item.max-item.min+1);
    }
    out.back() = native_java_next_int_exact(state,3) == 0;
    return out;
}

static_assert([] {
    int weight=0;
    for (const auto &entry : entries) weight+=entry.weight;
    return weight;
}() == 107);

inline bool other_start(const layout264::Village &v) {
    const auto &s=v.start;
    // All pieces lie within 80 blocks of a center displaced at most 11
    // blocks from its start. Include another 15 for shared decoration chunks.
    // Only the eight neighboring regions can approach that envelope.
    constexpr int spacing = 34 * 16;
    int64_t rx = floor_div_i64(s.x,spacing), rz = floor_div_i64(s.z,spacing);
    for (int64_t x=rx-1; x<=rx+1; ++x) {
        for (int64_t z=rz-1; z<=rz+1; ++z) {
            if (x==rx && z==rz) continue;
            uint64_t state = ((s.seed + x*REGION_X_MULT + z*REGION_Z_MULT + 10387312) ^ JAVA_MULT) & JAVA_MASK;
            int64_t dx = x*spacing + 16*native_java_next_int_exact(state,26) - s.x;
            int64_t dz = z*spacing + 16*native_java_next_int_exact(state,26) - s.z;
            if (std::abs(dx)>197 || std::abs(dz)>197) continue;
            const int64_t ax=s.x+dx, az=s.z+dz;
            for (const auto &piece : v.placed) {
                // A neighboring start can either put a chest in one of our
                // pieces, or consume draws in a chest's decoration chunk.
                const auto &box=piece.box;
                const int reach=layout264::pieces[piece.id].chestX>=0 ? 106 : 91;
                if (box.x1>=ax-reach && box.x0<=ax+reach &&
                    box.z1>=az-reach && box.z0<=az+reach) return true;
            }
        }
    }
    return false;
}

inline bool possible(const layout264::Village &v, const PreparedLootFilter &check) {
    if (other_start(v)) return true;
    Counts total{};
    bool has_chest = false;
    for (size_t i=0; i<v.placed.size(); ++i) {
        const auto &piece = v.placed[i];
        const auto &t = layout264::pieces[piece.id];
        if (t.chestX < 0) continue;
        has_chest = true;
        int x=t.chestX, z=t.chestZ;
        layout264::rotate(x,z,piece.rotation);
        int cx=(piece.x+x)>>4, cz=(piece.z+z)>>4;
        // StructureTemplate consumes one nextLong per placed randomizable
        // container. Try every draw up to the number of potential block entities,
        // including ones whose placement can be suppressed by processors.
        int draws=t.tags;
        for (size_t j=0; j<i; ++j) {
            const auto &previous=v.placed[j];
            const auto &box=previous.box;
            if ((box.x0>>4)>cx || (box.x1>>4)<cx || (box.z0>>4)>cz || (box.z1>>4)<cz) continue;
            int tags=layout264::pieces[previous.id].tags;
            if (tags<0) return true;
            draws+=tags;
        }
        auto rng=native_xoroshiro_seed(native_exact_feature_seed_12111(
            v.start.seed,cx,cz,layout264::decoration[v.start.style],4));
        Counts best{};
        for (int j=0; j<draws; ++j) {
            const uint64_t seed=native_xoroshiro_next_long_java(rng);
            if (!seed) return true;
            auto counts=roll(seed);
            for (size_t k=0; k<counts.size(); ++k) best[k]=std::max(best[k],counts[k]);
        }
        // Per-item maxima intentionally overestimate a possible inventory.
        for (size_t k=0; k<total.size(); ++k) total[k]+=best[k];
    }
    if (!has_chest) return false;
    for (const auto &req : check.required) {
        size_t k=0;
        while (k<std::size(entries) && req.item!=entries[k].name) ++k;
        if (k==std::size(entries) && req.item!="bundle") return true;
        if (total[k]<req.count) return false;
    }
    return true;
}
} // namespace smith264
