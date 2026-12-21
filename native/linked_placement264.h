#pragma once

// Convert the scanner's topologically ordered constraints into a CUDA plan.
// Unsupported combinations continue through the existing scanner pipeline.
struct LinkedQuery264 {
    LinkedBatch264 batch{};
    LinkedGraph264 graph{};
    std::vector<LinkedPair264> pairs;
    std::vector<LinkedRegion264> regions;

    static bool can_reach(const NativeRegionTerm &a, const NativeRegionTerm &b, uint64_t radius_sq) {
        // The largest offset in a random-spread region is 16*(bound-1).
        // Keep every region pair whose attainable boxes can reach one another.
        auto gap = [&](int64_t left, int64_t right) {
            return std::max<int64_t>({0, right-left-16LL*(a.bound-1), left-right-16LL*(b.bound-1)});
        };
        const uint64_t dx = gap(a.base_block_x,b.base_block_x);
        const uint64_t dz = gap(a.base_block_z,b.base_block_z);
        return dx*dx + dz*dz <= radius_sq;
    }

    // A treasure child has one chance per chunk. Store relative salts
    // instead of multiplying the number of roots by the full chunk grid.
    // The largest supported radius is 96 blocks. Seven chunks in either
    // direction includes the +9 locate offset even across negative coordinates.
    bool treasure_pair(const NativeQueryConstraintDesc &a, const NativeQueryConstraintDesc &b,
                       const std::vector<NativeRegionTerm> &terms, unsigned styles) {
        if (a.dimension!=b.dimension || a.is_stronghold || !a.region_count || !b.region_count ||
            a.region_count>256 || b.candidate_radius_sq>96*96 || !a.prefilter_supported ||
            a.mode_strict || b.mode_strict || a.min_required!=1 || b.min_required!=1 ||
            a.quad_max_span || b.quad_max_span ||
            (a.anchor_type!=SCAN_ANCHOR_ORIGIN && a.anchor_type!=SCAN_ANCHOR_FIXED)) return false;
        const auto &t=terms.at(b.region_start);
        if (t.spread_type!=SCAN_SPREAD_BURIED_TREASURE) return false;
        const unsigned bound=terms.at(a.region_start).bound;
        if (!bound) return false;
        for (unsigned i=0;i<a.region_count;++i) {
            const auto &r=terms.at(a.region_start+i);
            if (r.spread_type!=SCAN_SPREAD_LINEAR || r.bound!=bound ||
                r.base_block_x%16 || r.base_block_z%16) return false;
            pairs.push_back({r.add_term_mod48,0,r.base_block_x,r.base_block_z,0,0});
        }
        const uint64_t salt=t.add_term_mod48-uint64_t(t.rx)*REGION_X_MULT-uint64_t(t.rz)*REGION_Z_MULT;
        for (int dx=-7;dx<=7;++dx) {
            for (int dz=-7;dz<=7;++dz) {
                int x=16*dx+9, z=16*dz+9;
                if (uint64_t(x*x+z*z)>b.candidate_radius_sq) continue;
                pairs.push_back({0,salt+dx*REGION_X_MULT+dz*REGION_Z_MULT,0,0,0,0});
            }
        }
        if (pairs.size()==a.region_count) return false;
        batch.count=1;
        batch.terms=static_cast<unsigned>(pairs.size());
        batch.groups[0]={a.candidate_radius_sq,b.candidate_radius_sq,a.anchor_x,a.anchor_z,
                         a.region_count,bound,0,styles,0,batch.terms-a.region_count};
        return true;
    }

    // A wide chain or a child with chunk-frequency placement need not
    // disqualify an otherwise selective parent/child pair. This subset is
    // only a necessary condition. Mixed validation replays the full tree.
    bool build_subset(const std::vector<NativeQueryConstraintDesc> &constraints,
                      const std::vector<NativeRegionTerm> &terms,
                      const std::vector<unsigned> &abandoned,
                      std::vector<size_t> &drivers) {
        double best=std::numeric_limits<double>::infinity();
        for (size_t j=1; j<constraints.size(); ++j) {
            auto child=constraints[j];
            if (child.anchor_type!=SCAN_ANCHOR_DEP || size_t(child.anchor_dep_index)>=j) continue;
            const size_t i=child.anchor_dep_index;
            const auto &parent=constraints[i];
            if (parent.anchor_type==SCAN_ANCHOR_DEP) continue;
            child.anchor_dep_index=0;
            LinkedQuery264 trial;
            if (!trial.build({parent,child},terms,{abandoned[i],abandoned[j]}) || trial.graph.count) continue;
            const auto &pair=trial.batch.groups[0];
            // Prefer a small child disk and few region pairs. This only
            // changes evaluation order, never the acceptance criteria.
            double score=pair.chestOffsets ? pair.count*pair.chestOffsets*0.01 :
                pair.count*(double(pair.radiusB)+1)/(256.*pair.boundB*pair.boundB);
            if (score<best) {
                drivers={i,j};
                *this=std::move(trial);
                best=score;
            }
        }
        return !drivers.empty();
    }

    bool build(const std::vector<NativeQueryConstraintDesc> &constraints,
               const std::vector<NativeRegionTerm> &terms,
               const std::vector<unsigned> &abandoned) {
        if (constraints.empty() || constraints.size()>std::size(graph.nodes) ||
            terms.empty() || abandoned.size()!=constraints.size()) return false;
        if (constraints.size()==2 && constraints[1].anchor_type==SCAN_ANCHOR_DEP &&
            constraints[1].anchor_dep_index==0 && constraints[1].region_count &&
            terms.at(constraints[1].region_start).spread_type==SCAN_SPREAD_BURIED_TREASURE)
            return treasure_pair(constraints[0],constraints[1],terms,abandoned[0]);
        bool linked = false, linear = true, has_center = false;
        for (size_t i=0; i<constraints.size(); ++i) {
            const auto &c=constraints[i];
            if (c.mode_strict || !c.region_count || c.min_required!=1 || c.quad_max_span ||
                !c.prefilter_supported || c.is_stronghold) return false;
            if (c.anchor_type==SCAN_ANCHOR_DEP) {
                if (size_t(c.anchor_dep_index)>=i || constraints[c.anchor_dep_index].dimension!=c.dimension)
                    return false;
                linked=true;
            } else if (c.anchor_type!=SCAN_ANCHOR_ORIGIN && c.anchor_type!=SCAN_ANCHOR_FIXED) {
                return false;
            }
            const auto &r=terms.at(c.region_start);
            if (!r.bound || (r.spread_type!=SCAN_SPREAD_LINEAR && r.spread_type!=SCAN_SPREAD_TRIANGULAR))
                return false;
            if (abandoned[i] && (r.bound!=26 || r.spread_type!=SCAN_SPREAD_LINEAR)) return false;
            has_center |= abandoned[i]!=0;
            linear &= r.spread_type==SCAN_SPREAD_LINEAR;
            for (uint32_t j=1; j<c.region_count; ++j) {
                const auto &t=terms.at(c.region_start+j);
                if (t.spread_type!=r.spread_type || t.bound!=r.bound) return false;
            }
        }
        if (!linked && !has_center) return false;
        // A forest of disjoint pairs and independent roots can use the
        // smaller straight-line kernel without the graph's 64-region limit.
        int child[8];
        std::fill_n(child,8,-1);
        bool disjoint=linear;
        for (size_t i=0; i<constraints.size(); ++i) {
            const auto &c=constraints[i];
            if (c.anchor_type!=SCAN_ANCHOR_DEP) continue;
            const auto j=c.anchor_dep_index;
            if (child[j]>=0 || constraints[j].anchor_type==SCAN_ANCHOR_DEP) disjoint=false;
            child[j]=int(i);
        }
        if (disjoint) {
            // Run linked tests before independent roots, which usually
            // match far more often than two nearby structures.
            for (int pass=0; pass<2; ++pass) {
                for (size_t k=0; k<constraints.size(); ++k) {
                    const auto &a=constraints[k];
                    const bool single=child[k]<0;
                    if (a.anchor_type==SCAN_ANCHOR_DEP || single!=bool(pass)) continue;
                    size_t l=single ? k : size_t(child[k]);
                    const auto &b=constraints[l];
                    if (single ? a.region_count>2048 : uint64_t(a.region_count)*b.region_count>1000000)
                        return false;
                    auto &pair=batch.groups[batch.count++];
                    pair={a.candidate_radius_sq, b.candidate_radius_sq, a.anchor_x, a.anchor_z, 0,
                          terms[a.region_start].bound, single ? 0u : terms[b.region_start].bound,
                          abandoned[k], single ? 0u : abandoned[l], 0};
                    const auto begin=pairs.size();
                    for (uint32_t i=0; i<a.region_count; ++i) {
                        const auto &ra=terms[a.region_start+i];
                        if (single) {
                            if (pairs.size()==2048) return false;
                            pairs.push_back({ra.add_term_mod48, 0, ra.base_block_x, ra.base_block_z, 0, 0});
                            continue;
                        }
                        for (uint32_t j=0; j<b.region_count; ++j) {
                            const auto &rb=terms[b.region_start+j];
                            if (!can_reach(ra,rb,pair.radiusB)) continue;
                            if (pairs.size()==2048) return false;
                            pairs.push_back({ra.add_term_mod48, rb.add_term_mod48, ra.base_block_x, ra.base_block_z,
                                             rb.base_block_x, rb.base_block_z});
                        }
                    }
                    pair.count=static_cast<unsigned>(pairs.size()-begin);
                }
            }
            batch.terms=static_cast<unsigned>(pairs.size());
            return true;
        }

        if (terms.size()>64) return false;
        regions.resize(terms.size());
        graph.count=static_cast<unsigned>(constraints.size());
        graph.terms=static_cast<unsigned>(terms.size());
        for (unsigned i=0; i<graph.count; ++i) {
            const auto &c=constraints[i];
            const auto &first=terms[c.region_start];
            int parent=c.anchor_type==SCAN_ANCHOR_DEP ? int(c.anchor_dep_index) : -1;
            auto &node=graph.nodes[i];
            node={c.candidate_radius_sq,0,c.anchor_x,c.anchor_z,parent,first.bound,
                  first.spread_type==SCAN_SPREAD_TRIANGULAR ? 1u : 0u,abandoned[i]};
            for (uint32_t j=0; j<c.region_count; ++j) {
                const auto k=c.region_start+j;
                const auto &r=terms[k];
                node.regions|=1ULL<<k;
                auto &region=regions[k];
                region={r.add_term_mod48,0,r.base_block_x,r.base_block_z};
                if (parent<0) continue;
                const auto &p=constraints[parent];
                for (uint32_t m=0; m<p.region_count; ++m) {
                    const auto index=p.region_start+m;
                    if (can_reach(terms[index],r,node.radius)) region.neighbors|=1ULL<<index;
                }
            }
        }
        return true;
    }
};
