#pragma once

// Each independent disk needs one generated start. Keep one-region draws
// inline. For a larger disk the device enumerates every possible start until
// a match is proven. Links and position-sensitive predicates keep their joins.
struct FullScanPlan264 {
    HelixScan264 scan{};
    std::vector<HelixRegion264> regions;
    unsigned batch_size=0;

    static std::optional<FullScanPlan264> build(const CompiledQueryPlanContext &plan,
                                              const QueryRuntime &runtime, uint64_t batch_limit) {
        if (plan.constraints.empty() || plan.constraints.size()>HELIX_FULL_DISKS || !runtime.spec.loot_filters.empty()
            || !plan.biome_filters.empty() || runtime.spec.sculpt.enabled) return {};
        FullScanPlan264 result;
        result.scan.count=static_cast<unsigned>(plan.constraints.size());
        auto &disks=result.scan.disks;
        double density=1.0;
        for (size_t i=0;i<plan.constraints.size();++i) {
            const auto &c=plan.constraints[i];
            const auto &s=runtime.constraints.at(runtime.ordered_constraint_ids[i]).spec;
            using Gen=DirectGeneration264;
            const int other=Gen::dimension_tag(s.structure);
            const int tag=other ? other : Gen::start_tag(s.structure);
            const bool village=s.structure=="village";
            const bool triangle=tag==Gen::Monument || tag==Gen::Mansion || tag==HELIX_END_CITY_264;
            const bool outpost=tag==Gen::Outpost;
            const bool treasure=tag==Gen::Treasure;
            const bool detailed=tag==Gen::Pyramid || tag==Gen::Temple || triangle || outpost || treasure;
            if ((!village && s.structure!="ruined_portal" && !tag) ||
                (!Gen::simple_start(tag) && !detailed && !other) ||
                s.dimension!=default_dimension_for_structure(s.structure) ||
                s.validation_structure!=s.structure || c.viability_flags || c.mode_strict ||
                c.min_required!=1 || c.quad_max_span || !c.prefilter_supported ||
                (c.anchor_type!=SCAN_ANCHOR_ORIGIN && c.anchor_type!=SCAN_ANCHOR_FIXED) ||
                !s.structure_settings.empty() || s.target_y || !s.terrain_cover.empty() ||
                !s.level_with.empty() || !s.point_rules.empty()) return {};

            auto &disk=disks[i];
            if (c.region_count>HELIX_FULL_REGIONS) return {};
            std::vector<HelixRegion264> terms;
            double miss=1;
            for (unsigned j=0;j<c.region_count;++j) {
                const auto &r=plan.regions.at(c.region_start+j);
                const auto spread=triangle ? SCAN_SPREAD_TRIANGULAR :
                    outpost ? SCAN_SPREAD_PILLAGER_OUTPOST :
                    treasure ? SCAN_SPREAD_BURIED_TREASURE : SCAN_SPREAD_LINEAR;
                const int offset=treasure?9:0;
                if (r.spread_type!=spread || !r.bound || r.bound>64 ||
                    (treasure && r.bound!=1) ||
                    (r.base_block_x&15)!=offset || (r.base_block_z&15)!=offset) return {};
                // The normal planner keeps the anchor's own cell even inside a
                // separation gap. Ignore only provably unreachable grid cells.
                // Triangular offsets average two independent bounded draws.
                // Count both sums 2k and 2k+1 that can give the same offset.
                const auto weight=[&](int k) {
                    if (!triangle) return 1;
                    const int n=int(r.bound);
                    return std::min(2*k+1,2*n-1-2*k)+std::min(2*k+2,2*n-2-2*k);
                };
                unsigned reachable=0;
                for (int x=0;x<int(r.bound);++x)
                    for (int z=0;z<int(r.bound);++z)
                        if (native_dist2_i64(r.base_block_x+16*x,r.base_block_z+16*z,
                                             c.anchor_x,c.anchor_z)<=c.candidate_radius_sq)
                            reachable+=weight(x)*weight(z);
                if (!reachable) continue;
                terms.push_back({r.add_term_mod48,r.base_block_x,r.base_block_z,r.bound,tag});
                const unsigned draws=triangle ? r.bound*r.bound : r.bound;
                const double frequency=treasure?0.01:outpost?0.2:1.0;
                miss*=1.0-frequency*reachable/(draws*draws);
            }
            if (terms.empty()) return {};
            density*=1.0-miss;
            auto distance=[&](const HelixRegion264 &r) {
                int mid=8*(int(r.bound)-1);
                return native_dist2_i64(r.x+mid,r.z+mid,c.anchor_x,c.anchor_z);
            };
            if (terms.size()>1) {
                if (terms.size()+result.regions.size()>HELIX_FULL_REGIONS) return {};
                std::stable_sort(terms.begin(),terms.end(),[&](const auto &a,const auto &b){
                    return distance(a)<distance(b);
                });
            }
            disk={terms.front(),c.candidate_radius_sq,c.anchor_x,c.anchor_z,int(village),
                  static_cast<unsigned short>(result.regions.size()),static_cast<unsigned short>(terms.size())};
            if (terms.size()>1) result.regions.insert(result.regions.end(),terms.begin(),terms.end());
            // Identical placement rolls are correlated. The ordinary mixed
            // scanner handles them without relying on an independence estimate.
            for (size_t j=0;j<i;++j)
                if (disk.region.salt==disks[j].region.salt) return {};
        }
        result.scan.regionCount=unsigned(result.regions.size());
        // Check the cheap, selective starts before near-universal predicates.
        auto cost=[](const HelixDisk264 &d) {
            if (d.region.tag==HELIX_ANY_NETHER_264) return 0;
            if (d.village) return 2;
            if (!d.region.tag) return 64;
            if (d.region.tag==DirectGeneration264::Trial) return 20;
            if (d.region.tag==DirectGeneration264::Monument) return 4;
            return 1;
        };
        std::stable_sort(disks,disks+result.scan.count,[&](const auto &a,const auto &b){
            return cost(a)*a.length<cost(b)*b.length;
        });
        // Density determines only a launch size. The device checks actual
        // occupancy and an overflow retries the entire uncommitted range.
        result.batch_size=unsigned(std::min({double(batch_limit),64000000.0,
                                            0.80*HELIX_FULL_CAPACITY/density}));
        if (!result.batch_size) return {};
        return result;
    }
};
