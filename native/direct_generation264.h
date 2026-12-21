#pragma once
#include "village_layout264.h"
#include "../cuda/portal_point.h"
#include "../cuda/full_scan.h"
#include "weaponsmith264.h"
#include "treasure264.h"
#include "pyramid264.h"
#include "shipwreck264.h"
#include "shaft264.h"
#include "../cuda/stronghold_layout.h"

// Included by scanner_native.cpp after the Java random helpers and the
// validation client. These records mirror VillageGpu264.add and are valid
// only for the bundled 26.4 vanilla tables checked by the DLL.
struct GenerationPosition {
    uint32_t row;
    int32_t x, z;
    uint8_t variant = 0; // 1-based Strict winner. Zero must use the reference worker.
};

struct MatchPoint {
    int x=0, y=0, z=0;
    bool queried=false, found=false;
};

class DirectGeneration264 {
    using Classify = int (*)(uint64_t *, int32_t *, int, int, const unsigned char *);
    Classify classify_ = nullptr;
    using Presence = int (*)(const HelixStart264 *, int32_t *, int, int, const unsigned char *);
    Presence presence_ = nullptr;
    Presence details_ = nullptr;
    Presence chests_ = nullptr;
    Presence eyes_ = nullptr;
    bool preview_chests_ = false;
    Presence dimension_ = nullptr;
    unsigned layout_workers_=1;
    using Shafts = int (*)(const HelixStart264 *, HelixShaft264 *, int, const unsigned char *);
    Shafts shafts_ = nullptr;
    using Rings = int (*)(const HelixRing264 *, int32_t *, int, const unsigned char *);
    Rings rings_ = nullptr;
    using Region = int (*)(const uint64_t *, int32_t *, int, int, const HelixRegion264 *, const unsigned char *);
    Region region_ = nullptr;
    using FullScan = int (*)(uint64_t, unsigned, const HelixScan264 *, const HelixRegion264 *, HelixCounts264 *,
                            uint64_t *, unsigned, uint64_t *, unsigned, const unsigned char *);
    FullScan full_scan_ = nullptr;
    using MonumentRows = int (*)(const HelixStart264 *, int32_t *, int, const unsigned char *);
    MonumentRows monument_rows_ = nullptr;
    using Starts = int (*)(uint64_t *, int32_t *, int, const unsigned char *);
    Starts starts_ = nullptr;
    using Surface = int (*)(const layout264::Column *, int32_t *, int, const unsigned char *);
    Surface surface_ = nullptr;
    using PortalPoint = int (*)(const HelixPortalPoint264 *, int32_t *, int, int, const unsigned char *);
    PortalPoint portal_point_ = nullptr;
    using CoverProbe = int (*)(const HelixCoverProbe264 *, int32_t *, int, const unsigned char *);
    CoverProbe cover_probe_ = nullptr;
    bool points_enabled_ = false;
    using PortalRolls = int (*)(const uint64_t *, int32_t *, int, const int32_t *, int, const unsigned char *);
    PortalRolls rolls_ = nullptr;
    using Biomes = int (*)(const HelixStart264 *, int *, int, int, int, int, int, uint64_t, uint64_t);
    Biomes biomes_ = nullptr;
    using SpawnChunks = int (*)(const uint64_t *, int *, int, int);
    SpawnChunks spawn_chunks_ = nullptr;
    std::mutex mutex_;
    static constexpr unsigned char fingerprint[] = {
        0x54,0x85,0xdd,0x69,0xdf,0x01,0x35,0x39,0x45,0x5a,0xfb,0x2f,0x9c,0x77,0xe4,0xce,
        0xd1,0x2b,0x60,0x7c,0x74,0xb9,0x94,0xde,0xb0,0x64,0x91,0x4a,0x71,0xd3,0x59,0x50
    };

    static uint64_t feature_state(uint64_t seed, int x, int z) {
        uint64_t state = (seed ^ JAVA_MULT) & JAVA_MASK;
        const uint64_t mx = native_java_next_long_bits(state);
        const uint64_t mz = native_java_next_long_bits(state);
        return (seed ^ (mx * (x / 16)) ^ (mz * (z / 16)) ^ JAVA_MULT) & JAVA_MASK;
    }

    // The second half of each pool repeats the footprints as zombie centers.
    // The chosen town center uses the same post-rotation draw for every style.
    static uint32_t village(uint64_t *input, uint64_t state, int x, int z) {
        struct Piece { int weight, w, d; };
        static constexpr Piece pools[5][4] = {
            {{50,9,9},{50,10,10},{50,8,15},{50,11,11}},
            {{98,17,9},{98,12,12},{49,15,15}},
            {{100,14,12},{50,11,11},{150,9,11},{150,9,9}},
            {{100,12,8},{50,11,9},{150,7,7}},
            {{49,22,18},{49,9,9}}
        };
        static constexpr int total[] = {204,250,459,306,100};
        static constexpr int normal[] = {200,245,450,300,98};
        const unsigned rotation = native_java_next_int_exact(state, 4);
        uint32_t abandoned = 0;
        for (int v = 0; v < 5; ++v) {
            uint64_t draw = state;
            int pick = native_java_next_int_exact(draw, total[v]);
            if (pick >= normal[v]) {
                abandoned |= 1U << v;
                pick = (pick - normal[v]) * (v == 1 || v == 4 ? 49 : 50);
            }
            const Piece *piece = pools[v];
            while (pick >= piece->weight) {
                pick -= piece->weight;
                ++piece;
            }
            int dx = piece->w - 1, dz = piece->d - 1;
            if (rotation & 1) std::swap(dx, dz);
            if (rotation == 1 || rotation == 2) dx = -dx;
            if (rotation >= 2) dz = -dz;
            input[1+2*v] = (2LL*x + dx) / 2;
            input[2+2*v] = (2LL*z + dz) / 2;
        }
        return abandoned;
    }

    // Villages try the five equally weighted variants without replacement.
    // The selection RNG is independent of each variant's town-center draws.
    static unsigned first_variant(uint64_t state, unsigned possible) {
        unsigned order[] = {1,2,4,8,16};
        for (int n = 5; n > 0; --n) {
            const int pick = native_java_next_int_exact(state, n);
            if (possible & order[pick]) return order[pick];
            for (int j = pick; j+1 < n; ++j) order[j] = order[j+1];
        }
        return 0;
    }

    static void portal_shape(uint64_t *dst, uint64_t state, int x, int z, bool setup,
                             HelixPortalPoint264 *point=nullptr) {
        // Same thirteen shapes and chest offsets as RuinedPortal263.
        struct Shape { int w,h,d, chest_x,chest_y,chest_z; };
        static constexpr Shape portals[] = {
            {6,10,6,2,2,0},{9,12,9,8,2,6},{8,9,9,3,3,6},{8,9,9,3,3,2},{10,10,7,4,3,2},
            {5,7,7,1,1,4},{9,7,9,0,1,2},{14,9,9,4,4,2},{10,8,9,4,1,0},{12,8,10,2,1,7},
            {11,17,16,4,3,3},{11,16,16,9,1,9},{16,16,16,9,2,3}
        };
        const bool buried = setup && native_java_next_bits(state, 24) < (1U << 23);
        const bool giant = native_java_next_bits(state, 24) * 0x1p-24f < 0.05f;
        const auto shape = portals[(giant ? 10 : 0) + native_java_next_int_exact(state, giant ? 3 : 10)];
        const unsigned rotation = native_java_next_int_exact(state, 4);
        const bool mirror = native_java_next_bits(state, 24) >= (1U << 23);
        const int px = shape.w/2, pz = shape.d/2;
        auto transform = [&](int a, int b) {
            if (mirror) a = -a;
            switch (rotation) {
                case 1: return std::pair{x+px+pz-b, z+pz-px+a};
                case 2: return std::pair{x+2*px-a, z+2*pz-b};
                case 3: return std::pair{x+px-pz+b, z+px+pz-a};
                default: return std::pair{x+a, z+b};
            }
        };
        const auto first = transform(0,0), last = transform(shape.w-1,shape.d-1);
        dst[0] = uint32_t(std::min(first.first,last.first)) | (uint64_t(shape.h)<<32);
        dst[1] = uint32_t(std::min(first.second,last.second)) | (uint64_t(buried)<<32);
        dst[2] = std::max(first.first,last.first);
        dst[3] = std::max(first.second,last.second);
        if (point) {
            const auto chest=transform(shape.chest_x,shape.chest_z);
            point->x0=int32_t(dst[0]); point->z0=int32_t(dst[1]);
            point->x1=int32_t(dst[2]); point->z1=int32_t(dst[3]);
            point->height=shape.h;
            point->chestX=chest.first; point->chestZ=chest.second; point->chestDy=shape.chest_y;
        }
    }

    static int wanted_buildings(const ConstraintSpec &spec) {
        const auto it=spec.structure_settings.find("buildings");
        if(it==spec.structure_settings.end()) return 0;
        static constexpr const char *names[] = {
            "armorer","butcher","cartographer","fisher","fletcher","mason",
            "shepherd","tannery","temple","toolsmith","weaponsmith"
        };
        int mask=0;
        for(auto name:it->second) {
            if(name.starts_with("village_")) name.erase(0,8);
            if(name=="blacksmith") name="weaponsmith";
            if(name=="tool_smith") name="toolsmith";
            if(name=="leatherworker") name="tannery";
            if(name=="cleric") name="temple";
            const auto found=std::find(std::begin(names),std::end(names),name);
            if(found==std::end(names)) return 0; // preserve Java handling for custom settings
            mask|=1<<int(found-names);
        }
        return mask;
    }

public:
    std::vector<int> spawn_chunks(const uint64_t *seeds, int count, const std::string &version) {
        if (!spawn_chunks_) throw std::runtime_error("CUDA spawn sampler unavailable. Check the selected profile DLL.");
        std::vector<int> chunks(2*count);
        std::lock_guard lock(mutex_);
        int rc=spawn_chunks_(seeds,chunks.data(),count,world_profile(version)==4?4:3);
        if (rc) throw std::runtime_error("CUDA spawn search failed with code " + std::to_string(rc));
        return chunks;
    }
    bool biome_available() const { return biomes_ != nullptr; }
    std::vector<int> sample_biomes(const std::vector<HelixStart264> &points, const BiomeFilterSpec &filter, const std::string &version) {
        std::vector<int> out(points.size());
        if (points.empty()) return out;
        uint64_t mask[2]{};
        for (auto id : filter.allowed_ids) mask[id / 64] |= uint64_t{1} << (id % 64);
        int dim = filter.dimension == "nether" ? -1 : filter.dimension == "end" ? 1 : 0;
        std::lock_guard lock(mutex_);
        int rc = biomes_(points.data(), out.data(), static_cast<int>(points.size()), filter.y,
                         filter.radius, dim, world_profile(version) == 4 ? 4 : 3, mask[0], mask[1]);
        if (rc) throw std::runtime_error("CUDA biome sampling failed with code " + std::to_string(rc));
        return out;
    }

    static bool wants_abandoned(const ConstraintSpec &spec) {
        const auto &settings = spec.structure_settings;
        const auto state = settings.find("state");
        return spec.structure == "village" && state != settings.end() &&
            std::find(state->second.begin(), state->second.end(), "abandoned") != state->second.end();
    }

    static uint32_t village_styles(const ConstraintSpec &spec) {
        const auto &settings = spec.structure_settings;
        uint32_t styles = 31;
        if (auto it = settings.find("style"); it != settings.end()) {
            styles = 0;
            static constexpr const char *names[] = {"plains","desert","savanna","snowy","taiga"};
            for (const auto &name : it->second)
                for (int i = 0; i < 5; ++i) if (name == names[i]) styles |= 1U << i;
        }
        return styles;
    }

    std::string version_="26.4";
    bool load(const fs::path &root, const std::string &version="26.4") {
        int profile=world_profile(version);
        if (!profile) return false;
        if (classify_ && world_profile(version_)!=profile) throw std::logic_error("Mismatched CUDA profile");
        version_=version;
        if (classify_) return true;
#ifdef _WIN32
        if (std::getenv("HELIXSEED_DISABLE_DIRECT") || std::getenv("HELIXSEED_VILLAGE_GPU") ||
            std::getenv("HELIXSEED_PORTAL_GPU")) return false;
        const auto path = root / "GPULootSeedFinder/target/classes/cuda" /
            ("village26"+std::to_string(profile)+".dll");
        auto dll = LoadLibraryW(path.c_str());
        if (!dll) return false;
        auto id=reinterpret_cast<int(*)()>(GetProcAddress(dll,"helix_world_profile_v1"));
        if ((id ? id() : 4)!=profile) throw std::runtime_error("Incorrect world generation DLL for "+version);
        if (!std::getenv("HELIXSEED_DISABLE_LAYOUT"))
            surface_ = reinterpret_cast<Surface>(GetProcAddress(dll, "helix_surface_264_v1"));
        if (dll && !std::getenv("HELIXSEED_DISABLE_PORTAL_ROLLS"))
            rolls_ = reinterpret_cast<PortalRolls>(GetProcAddress(dll, "helix_portal_rolls_264_v1"));
            chests_ = reinterpret_cast<Presence>(GetProcAddress(dll, "helix_chests_264_v1"));
        if (dll) {
            if (!std::getenv("HELIXSEED_DISABLE_EYES"))
                eyes_ = reinterpret_cast<Presence>(GetProcAddress(dll,"helix_eyes_v1"));
            spawn_chunks_ = reinterpret_cast<SpawnChunks>(GetProcAddress(dll,"helix_spawn_chunks_26_v1"));
            biomes_ = reinterpret_cast<Biomes>(GetProcAddress(dll,"helix_biomes_26_v1"));
            points_enabled_ = !std::getenv("HELIXSEED_DISABLE_POINTS");
            cover_probe_ = reinterpret_cast<CoverProbe>(GetProcAddress(dll,"helix_cover_264_v1"));
            portal_point_ = reinterpret_cast<PortalPoint>(GetProcAddress(dll,"helix_portal_point_264_v1"));
            if (!std::getenv("HELIXSEED_DISABLE_PRESENCE")) {
                presence_ = reinterpret_cast<Presence>(GetProcAddress(dll,"helix_presence_264_v1"));
                details_ = reinterpret_cast<Presence>(GetProcAddress(dll,"helix_details_264_v1"));
                dimension_ = reinterpret_cast<Presence>(GetProcAddress(dll,"helix_dimension_264_v1"));
                shafts_ = reinterpret_cast<Shafts>(GetProcAddress(dll,"helix_shafts_264_v1"));
                rings_ = reinterpret_cast<Rings>(GetProcAddress(dll,"helix_rings_264_v1"));
            }
            if (!std::getenv("HELIXSEED_DISABLE_REGION"))
                region_ = reinterpret_cast<Region>(GetProcAddress(dll,"helix_region_264_v1"));
            if (presence_ && region_ && !std::getenv("HELIXSEED_DISABLE_FULL_GPU"))
                full_scan_ = reinterpret_cast<FullScan>(GetProcAddress(dll,"helix_full_scan_264_v4"));
            if (!std::getenv("HELIXSEED_DISABLE_MONUMENT_ROWS"))
                monument_rows_ = reinterpret_cast<MonumentRows>(GetProcAddress(dll,"helix_monument_264_v1"));
            classify_ = reinterpret_cast<Classify>(GetProcAddress(dll, "helix_classify_264_v1"));
            starts_ = reinterpret_cast<Starts>(GetProcAddress(dll, "helix_starts_264_v1"));
        }
#endif
        return classify_ != nullptr;
    }

    bool warmup() {
        // Bring in both CUDA modules without retaining any query or results.
        const HelixStart264 point{};
        int32_t mask;
        return presence_ && !presence_(&point,&mask,1,1,fingerprint) &&
               !presence_(&point,&mask,1,0,fingerprint);
    }

    bool full_scan_available() const { return full_scan_ != nullptr; }
    // Each result contains library count, predicted eyes, a conservative set
    // of possible eye counts, and the number of frame-bearing chunks.
    std::vector<int> portal_frames(const uint64_t *seeds, const std::vector<GenerationPosition> &positions,
                                   const ConstraintSpec &spec) {
        std::vector<int> decisions(positions.size(), -1);
        if (!eyes_ || positions.empty()) return decisions;
        auto accepted = [&](const char *key, int all) {
            auto it=spec.structure_settings.find(key);
            if(it==spec.structure_settings.end())return all;
            int mask=0;
            for(const auto &v:it->second)mask|=1<<std::stoi(v);
            return mask;
        };
        int allowed=accepted("eyes",8191), libraries=accepted("libraries",7);
        std::vector<HelixStart264> points;
        for(auto &p:positions)points.push_back({seeds[p.row],p.x,p.z});
        std::vector<int> results(4*points.size());
        {
            std::lock_guard<std::mutex> guard(mutex_);
            if(eyes_(points.data(),results.data(),int(points.size()),allowed!=8191,fingerprint))
                return decisions;
        }
        for(size_t i=0;i<points.size();++i){
            auto r=results.data()+4*i;
            if(r[0]<0 || r[0]>2 || r[1]<0 || r[1]>12 || !r[2]) continue;
            decisions[i]=int((libraries & (1<<r[0])) && (allowed & (1<<r[1])));
        }
        return decisions;
    }
    bool rings_available() const { return rings_ != nullptr; }
    void set_layout_workers(unsigned n) { layout_workers_=n; }

    // Generate the nominal ring sequence before scheduling biome searches.
    // Every position consumes its fork, even when it cannot reach the disk.
    std::optional<std::vector<GenerationPosition>> rings(const uint64_t *seeds, uint32_t count,
            const ConstraintPrefilterEnvelope &area, bool presence_only) {
        if (!rings_ || !area.center_known || area.radius<0) return {};
        std::vector<GenerationPosition> result;
        std::vector<HelixRing264> work;
        std::vector<size_t> owners;
        constexpr double turn=0x1.921fb54442d18p+2;
        const double outer=std::hypot(double(area.center_x),double(area.center_z))+area.radius+180;
        const int64_t radius2=int64_t(area.radius)*area.radius;
        if (outer<88*16) return result;
        for (uint32_t row=0;row<count;++row) {
            uint64_t state=(seeds[row]^JAVA_MULT)&JAVA_MASK;
            auto next_double=[&]() {
                uint64_t hi=native_java_next_bits(state,26);
                return double((hi<<27)+native_java_next_bits(state,27))*0x1p-53;
            };
            double angle=next_double()*turn;
            int spread=3,ring=0,slot=0;
            const size_t first=work.size(), first_result=result.size();
            for (int i=0;i<128;++i) {
                int center=128+192*ring;
                if ((center-40)*16>outer) break;
                double distance=center+(next_double()-0.5)*80;
                double a=std::cos(angle)*distance, b=std::sin(angle)*distance;
                // Avoid relying on identical JVM and platform trig around
                // a chunk rounding boundary. Replay the batch with Java.
                if (std::abs(a-std::floor(a)-0.5)<1e-9 || std::abs(b-std::floor(b)-0.5)<1e-9)
                    return {};
                int x=int(std::floor(a+0.5))*16, z=int(std::floor(b+0.5))*16;
                uint64_t fork=native_java_next_long_bits(state);
                int64_t dx=std::abs(int64_t(x)-area.center_x), dz=std::abs(int64_t(z)-area.center_z);
                // All 57x57 quart choices map to chunks within +/-112 on each axis.
                auto square=[](int64_t v) { return v*v; };
                if (square(std::max<int64_t>(0,dx-112))+square(std::max<int64_t>(0,dz-112))<=radius2) {
                    if (presence_only && square(dx+112)+square(dz+112)<=radius2) {
                        // Every possible choice is in the disk. Only an
                        // unlinked existence test can use this witness.
                        work.resize(first);
                        owners.resize(first);
                        result.resize(first_result);
                        result.push_back({row,x,z});
                        break;
                    }
                    owners.push_back(result.size());
                    work.push_back({seeds[row],fork,x,z});
                    result.push_back({row,x,z});
                }
                angle+=turn/spread;
                if (++slot==spread) {
                    ++ring;
                    slot=0;
                    spread=std::min(spread+2*spread/(ring+1),128-i);
                    angle+=next_double()*turn;
                }
            }
        }
        if (work.empty()) return result;
        // Older DLLs lack the inclusive boundary lookup required before 26.4.
        if (world_profile(version_) < 4 && !eyes_) return {};
        std::vector<int32_t> coordinates(2*work.size());
        {
            std::lock_guard<std::mutex> guard(mutex_);
            if (rings_(work.data(),coordinates.data(),int(work.size()),fingerprint)) return {};
        }
        for (size_t i=0;i<work.size();++i) {
            auto &p=result[owners[i]];
            p.x=coordinates[2*i];
            p.z=coordinates[2*i+1];
            if ((p.x&15) || (p.z&15) || std::abs(int64_t(p.x)-work[i].x)>112 ||
                std::abs(int64_t(p.z)-work[i].z)>112) return {};
        }
        return result;
    }

    int full_scan(uint64_t first, unsigned count, const HelixScan264 &plan,
                  const std::vector<HelixRegion264> &regions, HelixCounts264 &counts,
                  uint64_t *preview, unsigned preview_limit, uint64_t *matches, unsigned match_limit) {
        std::lock_guard<std::mutex> guard(mutex_);
        return full_scan_ ? full_scan_(first,count,&plan,regions.data(),&counts,preview,preview_limit,
                                       matches,match_limit,fingerprint) : -1;
    }

    static bool simple_start(int tag) {
        return !tag || tag==Wreck || tag==Ruin || tag==Igloo || tag==Hut ||
               tag==Trial || tag==City || tag==Camp || tag==Trail;
    }

    // Ordinary independent constraints are existential. Once a start is
    // confirmed, no other region can affect that seed's result. Never use
    // this path for links, properties, position checks or seed inspection.
    std::optional<uint32_t> presence(const uint64_t *seeds, uint32_t count,
            const CompiledQueryPlanContext &plan, const QueryRuntime &runtime,
            const std::vector<PreparedLootFilter> &checks, LootValidationServerClient &client, uint64_t *output, bool exact_placement) {
        if (!presence_ || checks.empty() || checks.size()!=plan.constraints.size()) return {};
        struct Area {
            size_t index;
            bool village;
            int tag;
            std::vector<const NativeRegionTerm *> regions;
        };
        std::vector<Area> areas;
        for (size_t i=0; i<plan.constraints.size(); ++i) {
            const auto &d=plan.constraints[i];
            const auto &spec=runtime.constraints.at(runtime.ordered_constraint_ids[i]).spec;
            const auto check=std::find_if(checks.begin(),checks.end(),
                [i](const auto &f){ return f.constraint_index==i; });
            const int other=dimension_tag(spec.structure);
            const int tag=other ? other : start_tag(spec.structure);
            if (check==checks.end() || !check->required.empty() || check->effective_structure!=spec.structure ||
                !spec.structure_settings.empty() || spec.min_required!=1 || spec.quad_accuracy ||
                (spec.structure!="village" && spec.structure!="ruined_portal" && !tag) ||
                (d.anchor_type!=SCAN_ANCHOR_ORIGIN && d.anchor_type!=SCAN_ANCHOR_FIXED) || !d.region_count)
                return {};
            Area a{i,spec.structure=="village",tag,{}};
            a.regions.reserve(d.region_count);
            for (uint32_t j=0;j<d.region_count;++j) {
                const auto &r=plan.regions.at(d.region_start+j);
                if (r.spread_type!=SCAN_SPREAD_LINEAR && r.spread_type!=SCAN_SPREAD_TRIANGULAR &&
                    !(tag==Shaft && r.spread_type==SCAN_SPREAD_MINESHAFT && r.bound==1) &&
                    !(tag==Treasure && r.spread_type==SCAN_SPREAD_BURIED_TREASURE) &&
                    !(tag==Outpost && r.spread_type==SCAN_SPREAD_PILLAGER_OUTPOST)) return {};
                if ((tag==Shaft || tag==Treasure) &&
                    native_dist2_i64(r.base_block_x,r.base_block_z,d.anchor_x,d.anchor_z)>d.candidate_radius_sq) continue;
                a.regions.push_back(&r);
            }
            // Try the interior before partially intersected boundary regions.
            auto distance=[&](const NativeRegionTerm *r) {
                int middle=8*(int(r->bound)-1);
                return native_dist2_i64(r->base_block_x+middle,r->base_block_z+middle,d.anchor_x,d.anchor_z);
            };
            std::sort(a.regions.begin(),a.regions.end(),[&](auto *p,auto *q){return distance(p)<distance(q);});
            areas.push_back(std::move(a));
        }
        // Try cheap, selective biome predicates before broad or expensive
        // ones. Region count is a planning hint only. Every surviving row
        // must still pass every independent area, in either query order.
        auto priority=[](const Area &a) {
            double cost=1;
            if (a.village) cost=2;
            else if (!a.tag) cost=64; // nearly every placed portal generates
            else if (a.tag==Trial) cost=20;
            else if (a.tag==Monument) cost=6;
            else if (a.tag==Wreck || a.tag==Ruin || a.tag==Camp || a.tag==Outpost) cost=2;
            return cost*double(a.regions.size());
        };
        std::stable_sort(areas.begin(),areas.end(),[&](const Area &a,const Area &b) {
            return priority(a)<priority(b);
        });
        // A complete placement intersection has already proved that every
        // seed hits the disk. In a single linear region the only possible
        // start is its unique random draw. Send just the seed to the GPU
        // and compact confirmed worlds in order.
        if (exact_placement && region_ && count && areas.size()==1 &&
            simple_start(areas.front().tag) && areas.front().regions.size()==1 &&
            areas.front().regions.front()->bound &&
            areas.front().regions.front()->spread_type==SCAN_SPREAD_LINEAR) {
            std::vector<int32_t> masks(count);
            const auto &a=areas.front();
            const auto &r=*a.regions.front();
            HelixRegion264 region{r.add_term_mod48,r.base_block_x,r.base_block_z,r.bound,a.tag};
            {
                std::lock_guard<std::mutex> guard(mutex_);
                if (region_(seeds,masks.data(),int(count),a.village,&region,fingerprint)) return {};
            }
            uint32_t written=0;
            const int minimum=a.tag ? 1 : a.village ? 1024 : 256;
            const int rejected=(a.tag || a.village) ? 0 : -2;
            for (uint32_t i=0;i<count;++i) {
                if (masks[i]>=minimum) output[written++]=seeds[i];
                else if (masks[i]!=rejected) return {};
            }
            return written;
        }
        struct Cursor { uint32_t row, next, end; };
        std::vector<Cursor> candidates;
        std::vector<HelixStart264> positions;
        std::vector<GenerationPosition> other;
        std::vector<int32_t> masks;
        std::vector<uint32_t> rows;
        std::vector<uint8_t> passed(count);
        candidates.reserve(count);
        positions.reserve(count);
        rows.reserve(count);
        for (uint32_t row=0;row<count;++row) rows.push_back(row);
        for (const auto &area:areas) {
            const auto &d=plan.constraints[area.index];
            candidates.clear();
            for (auto row:rows) {
                candidates.push_back({row,0,0});
                passed[row]=0;
            }
            size_t width_limit=1;
            while (!candidates.empty()) {
                // Fill a small tail with a few extra starts per row. Cursors
                // only advance past tested placements and out-of-disk draws.
                size_t width=std::clamp<size_t>(512/candidates.size(),1,8);
                if (area.tag) width=std::clamp<size_t>(16384/candidates.size(),1,width_limit);
                positions.clear();
                other.clear();
                for (auto &q:candidates) {
                    size_t remaining=width;
                    while (q.next<area.regions.size() && remaining) {
                        const auto &r=*area.regions[q.next++];
                        int x,z;
                        if (area.tag==Shaft || area.tag==Treasure) {
                            if (area.tag==Shaft ? !mineshaft_placement::passes(seeds[q.row],r.rx,r.rz) :
                                !native_buried_treasure_frequency_pass(seeds[q.row],r)) continue;
                            x=r.base_block_x;
                            z=r.base_block_z;
                        } else {
                            native_structure_attempt_block_pos(seeds[q.row],r,x,z);
                            if (native_dist2_i64(x,z,d.anchor_x,d.anchor_z)>d.candidate_radius_sq) continue;
                            if (area.tag==Outpost && !native_outpost_passes(seeds[q.row],x,z)) continue;
                            if (area.tag==HELIX_END_CITY_264 && native_dist2_i64(x>>4,z>>4,0,0)<=4096) continue;
                        }
                        if (area.tag) other.push_back({q.row,x,z});
                        else positions.push_back({seeds[q.row],x,z});
                        --remaining;
                    }
                    q.end=uint32_t(positions.size());
                }
                if (area.tag) {
                    if (other.empty()) break;
                    const auto &name=runtime.constraints.at(runtime.ordered_constraint_ids[area.index]).spec.structure;
                    if (area.tag!=HELIX_ANY_NETHER_264 && !filter_starts(seeds,other,name,area.tag,client)) return {};
                    for (const auto &hit:other) passed[hit.row]=1;
                    const size_t attempted=candidates.size();
                    std::erase_if(candidates,[&](const Cursor &q){
                        return passed[q.row] || q.next==area.regions.size();
                    });
                    // Increase parallelism for rare biomes when few rows retire.
                    if (candidates.size()*8>attempted*7) width_limit=std::min<size_t>(128,width_limit*2);
                    continue;
                }
                if (positions.empty()) break;
                masks.resize(positions.size());
                {
                    std::lock_guard<std::mutex> guard(mutex_);
                    if (presence_(positions.data(),masks.data(),int(positions.size()),area.village,fingerprint))
                        return {};
                }
                size_t offset=0, pending=0;
                for (auto q:candidates) {
                    bool ok=false, unknown=false;
                    while (offset<q.end) {
                        int mask=masks[offset++];
                        if (area.village) {
                            ok|=mask>=1024;
                            unknown|=mask!=0 && mask<1024;
                        } else {
                            ok|=mask>=256;
                            unknown|=mask!=-2 && mask<256;
                        }
                    }
                    if (ok) passed[q.row]=1;
                    else if (unknown) return {}; // Replay with the regular Java fallback.
                    else if (q.next<area.regions.size()) candidates[pending++]=q;
                }
                candidates.resize(pending);
            }
            std::erase_if(rows,[&](auto row){ return !passed[row]; });
            if (rows.empty()) break;
        }
        uint32_t written=0;
        for (auto row:rows) output[written++]=seeds[row];
        return written;
    }

    // Prefill coordinates for proven winners after all ordinary generation,
    // settings, loot and linked-radius checks. Any unresolved start stays
    // unqueried so the original point worker can evaluate that exact start.
    void project_points(const uint64_t *seeds, const ConstraintSpec &spec,
                        const std::vector<GenerationPosition> &positions,
                        const std::vector<char> &live, bool need_y, std::vector<MatchPoint> &points) {
        const bool village_row=spec.structure=="village";
        const bool nether=spec.structure=="ruined_portal_nether";
        if (!points_enabled_) return;
        if (!village_row && !nether && spec.structure!="ruined_portal")
            return project_first_pieces(seeds,spec,positions,live,need_y,points);
        const bool cover=!spec.terrain_cover.empty();
        const bool project=need_y || (!village_row && cover);
        if (project && (nether || (village_row ? !surface_ : !portal_point_))) return;
        std::vector<size_t> jobs;
        std::vector<layout264::Column> columns;
        std::vector<HelixPortalPoint264> portals;
        for (size_t i=0;i<positions.size();++i) {
            const auto &s=positions[i];
            if (!live[s.row] || (!s.variant && !nether)) continue;
            const auto seed=seeds[s.row], state=feature_state(seed,s.x,s.z);
            auto &p=points[i];
            if (village_row) {
                if (spec.terrain_cover=="cave") {
                    p.queried=true; // Town center is above the highest non-air block.
                    continue;
                }
                uint64_t data[11];
                village(data,state,s.x,s.z);
                p.x=int32_t(data[2*s.variant-1]);
                p.z=int32_t(data[2*s.variant]);
                if (project) columns.push_back({seed,p.x,p.z});
            } else {
                HelixPortalPoint264 q{};
                q.world=seed;
                q.feature=state^JAVA_MULT; // Random48 re-applies the Java initial scramble.
                q.variant=nether ? 6 : s.variant-1;
                uint64_t shape[4];
                portal_shape(shape,state,s.x,s.z,q.variant==0 || q.variant==4,&q);
                p.x=q.chestX;
                p.z=q.chestZ;
                if (project) portals.push_back(q);
            }
            if (project) jobs.push_back(i);
            else p.queried=p.found=true;
        }
        if (jobs.empty() || jobs.size()>INT32_MAX) return;
        std::vector<int32_t> result(jobs.size());
        {
            std::lock_guard<std::mutex> guard(mutex_);
            int status=village_row ? surface_(columns.data(),result.data(),int(jobs.size()),fingerprint)
                                   : portal_point_(portals.data(),result.data(),int(jobs.size()),cover,fingerprint);
            if (status) return;
        }
        for (size_t k=0;k<jobs.size();++k) {
            auto &p=points[jobs[k]];
            int code=result[k];
            p.y=village_row ? code : (code&1023)-128;
            if (p.y < -128 || p.y>384) continue;
            p.found=true;
            if (cover && !village_row) {
                int category=code>>10;
                if (category<1 || category>3) continue;
                p.found=category==(spec.terrain_cover=="surface" ? 1 : 2);
            }
            p.queried=true;
        }
    }

    // Detail requests need the winning variant even for presence-only scans.
    std::string variant(uint64_t seed, int x, int z, const std::string &structure) {
        if (structure == "ruined_portal_nether") return "Nether";
        if (!classify_) return {};
        uint64_t data[11] = {seed};
        int32_t mask = 0;
        if (structure == "village") {
            auto state = feature_state(seed,x,z);
            unsigned zombies = village(data,state,x,z);
            if (classify_(data,&mask,1,1,fingerprint) || mask < 1024) return {};
            unsigned winner = first_variant(state,mask & 31);
            if (!(winner & (mask >> 10))) return {};
            static constexpr const char *names[] = {"Plains","Desert","Savanna","Snowy","Taiga"};
            for (int i=0;i<5;++i) if (winner == (1u<<i))
                return std::string(winner & zombies ? "Abandoned " : "") + names[i];
        } else if (structure == "ruined_portal") {
            auto rng = feature_state(seed,x,z);
            data[1] = x; data[2] = z;
            portal_shape(data+3,rng,x,z,true);
            portal_shape(data+7,rng,x,z,false);
            if (classify_(data,&mask,1,4,fingerprint) || mask < 256) return {};
            static constexpr const char *names[] = {"Standard","Desert","Jungle","Swamp","Mountain","Ocean"};
            for (int i=0;i<6;++i) if (mask >> 8 == (1<<i)) return names[i];
        } else if (structure == "shipwreck") {
            data[1] = (x & ~15)+8; data[2] = (z & ~15)+8;
            if (!classify_(data,&mask,1,6,fingerprint) && (mask & 64))
                return mask & 32 ? "Beached" : "Ocean";
        }
        return {};
    }

    bool portal_rolls_available() const { return rolls_ != nullptr; }
    void set_chest_preview(bool enabled) {
        preview_chests_=enabled;
        if(enabled && (!chests_ || !starts_ || !details_))
            throw std::runtime_error("GPU loot preview requires the matching CUDA worker.");
    }

    // Surface tags share the climate table in build_village_climate.py.
    // The two fixed-height jigsaws instead test Deep Dark or its complement.
    enum StartTag : int {
        City=1, Trial=2, Surrounding=4, Shaft=8, Camp=16, Treasure=32, Wreck=64, Pyramid=128, Temple=256,
        Igloo=512, Hut=1024, Ruin=2048, Monument=4096, Mansion=8192, Trail=16384, Outpost=32768
    };

    static int dimension_tag(const std::string &name) {
        if (name=="end_city") return HELIX_END_CITY_264;
        if (name=="fortress") return HELIX_FORTRESS_264;
        if (name=="bastion_remnant") return HELIX_BASTION_264;
        if (name=="nether_fossil") return HELIX_FOSSIL_264;
        if (name=="nether_complex" || name=="ruined_portal_nether") return HELIX_ANY_NETHER_264;
        return 0;
    }

    static int start_tag(const std::string &name) {
        if (name=="woodland_mansion") return Mansion;
        if (name=="mineshaft") return Shaft;
        if (name=="abandoned_camp") return Camp;
        if (name=="buried_treasure") return Treasure;
        if (name=="shipwreck") return Wreck;
        if (name=="desert_pyramid") return Pyramid;
        if (name=="jungle_temple") return Temple;
        if (name=="igloo") return Igloo;
        if (name=="swamp_hut") return Hut;
        if (name=="ocean_ruin") return Ruin;
        if (name=="ocean_monument") return Monument;
        if (name=="trial_chambers") return Trial;
        if (name=="ancient_city") return City;
        if (name=="trail_ruin") return Trail;
        if (name=="pillager_outpost") return Outpost;
        return 0;
    }

    static void start_point(uint64_t *data, uint64_t seed, int x, int z, int tag,
                            MatchPoint *piece=nullptr) {
        data[0]=seed;
        data[3]=tag;
        data[1]=(x&~15)+8;
        data[2]=(z&~15)+8;
        if (tag==Shaft) data[2]=z;
        if (tag==Mansion) { data[1]=x+7; data[2]=z+7; }
        if (tag!=City && tag!=Trial && tag!=Trail && tag!=Outpost && tag!=Camp) return;
        // Jigsaw placement tests the midpoint of the rotated start template.
        // The city templates share the anchor (13,24,20) in an 18x31x41 box.
        // Trial chamber corridors are both 19x20x19. Trail towers choose
        // between two 5x5 and three 7x7 footprints after drawing rotation.
        auto rng=feature_state(seed,x,z);
        if (tag==Trial) data[4]=int(native_java_next_int_exact(rng,21))-40;
        if (tag==City) data[4]=-27;
        if (tag==Trail) data[4]=-14; // first free height minus 15
        if (tag==Outpost || tag==Camp) data[4]=1;
        const int rotation=native_java_next_int_exact(rng,4);
        int dx=tag==City ? -9 : tag==Trial ? 18 : tag==Outpost ? 15 : 0;
        if (tag==Trail) dx=native_java_next_int_exact(rng,5)<2 ? 4 : 6;
        int dz=tag==City ? 0 : dx;
        if (tag==Camp) {
            // Each of the 18 pools has ten tents. Slots 2 and 7 are
            // six blocks wide. All others have an 8x8 footprint.
            const auto tent=native_java_next_int_exact(rng,10);
            data[5]=tent;
            dx=tent==2 || tent==7 ? 5 : 7;
            dz=7;
        }
        if (rotation&1) std::swap(dx,dz);
        if (rotation==1 || rotation==2) dx=-dx;
        if (rotation>=2) dz=-dz;
        data[1]=(2LL*x+dx)/2;
        data[2]=(2LL*z+dz)/2;
        if (piece) {
            // Sum of the rotated box ends relative to the chunk. Java's
            // BoundingBox.getCenter uses min + span/2, i.e. round up.
            piece->x=x+((dx+1)>>1);
            piece->z=z+((dz+1)>>1);
            // Adjust for groundLevelDelta=1, then add half the first
            // template height. The city anchor is 24 above the bottom.
            if (tag==City) piece->y=-27-24-1+15;
            if (tag==Trial) piece->y=int32_t(data[4])-1+10;
            if (tag==Trail) piece->y=-15-1+6;
            // Camp height depends on both the tent slot and surface biome.
            if (tag==Outpost) piece->y=-1+15;
        }
    }

    // The inspector returns BoundingBox.getCenter() on the first piece.
    // These jigsaw pieces never move during decoration. The biome probe
    // uses Java's truncating midpoint instead, sometimes one block away.
    void project_first_pieces(const uint64_t *seeds, const ConstraintSpec &spec,
                              const std::vector<GenerationPosition> &positions,
                              const std::vector<char> &live, bool need_y, std::vector<MatchPoint> &points) {
        const int tag=start_tag(spec.structure);
        const bool cover=!spec.terrain_cover.empty();
        const bool bastion=spec.structure=="bastion_remnant";
        const bool fortress=spec.structure=="fortress";
        const bool fixed=tag==Trial || tag==City || tag==Monument || bastion;
        const bool surface=tag==Trail || tag==Outpost || tag==Camp;
        const bool horizontal=tag==Hut || tag==Temple || tag==Pyramid || fortress;
        if (!fixed && !surface && !horizontal) return;
        // Scattered pieces and fortress starts can move vertically during
        // placement. Nether cover requires the Nether sampler.
        if (horizontal && (need_y || cover)) return;
        if (cover && (bastion || !cover_probe_)) return;
        const bool lift=surface && (need_y || cover);
        if (lift && (!surface_ || (tag==Camp && !starts_))) return;
        std::vector<uint64_t> tents;
        std::vector<layout264::Column> columns;
        std::vector<size_t> jobs;
        for (size_t i=0;i<positions.size();++i) {
            const auto &s=positions[i];
            if (!live[s.row]) continue;
            uint64_t seed=seeds[s.row];
            auto &p=points[i];
            if (tag==Monument) {
                // Starts at chunk origin minus 29, width/depth 58, height 23.
                p.x=s.x; p.z=s.z; p.y=50;
            } else if (fortress || tag==Pyramid) {
                const int offset=fortress ? 11 : 10;
                p.x=s.x+offset; p.z=s.z+offset;
            } else if (tag==Hut || tag==Temple) {
                auto state=feature_state(seed,s.x,s.z);
                const bool swap=(native_java_next_int_exact(state,4)&1)!=0;
                int a=tag==Hut ? 3 : 6;
                p.x=s.x+a+int(swap); p.z=s.z+a+int(!swap);
            } else if (bastion) {
                auto state=feature_state(seed,s.x,s.z);
                const int rotation=native_java_next_int_exact(state,4);
                const int k=native_java_next_int_exact(state,4);
                static constexpr int dims[][3]={{46,24,46},{30,24,48},{38,48,38},{16,32,32}};
                int dx=dims[k][0]-1,dz=dims[k][2]-1;
                layout264::rotate(dx,dz,rotation);
                p.x=s.x+((dx+1)>>1); p.z=s.z+((dz+1)>>1);
                p.y=33-1+dims[k][1]/2;
            } else {
                uint64_t data[11]{};
                start_point(data,seed,s.x,s.z,tag,&p);
                if (lift) {
                    columns.push_back({seed,int32_t(data[1]),int32_t(data[2])});
                    if (tag==Camp) {
                        data[3]=HELIX_CAMP_CENTER_264;
                        tents.insert(tents.end(),std::begin(data),std::end(data));
                    }
                }
            }
            jobs.push_back(i);
        }
        if (jobs.empty() || jobs.size()>INT32_MAX) return;
        std::vector<int32_t> result;
        if (lift) {
            result.resize(jobs.size());
            std::lock_guard<std::mutex> guard(mutex_);
            if (!tents.empty()) {
                if (starts_(tents.data(),result.data(),int(jobs.size()),fingerprint)) return;
                for (size_t j=0;j<jobs.size();++j) {
                    if (result[j]<3 || result[j]>5) return;
                    points[jobs[j]].y=result[j];
                }
            }
            if (surface_(columns.data(),result.data(),int(jobs.size()),fingerprint)) return;
            for (size_t j=0;j<jobs.size();++j) points[jobs[j]].y+=result[j];
        }
        if (cover) {
            std::vector<HelixCoverProbe264> probes;
            probes.reserve(jobs.size());
            for (size_t k:jobs) {
                const auto &p=points[k];
                probes.push_back({seeds[positions[k].row],p.x,p.z,p.y,0});
            }
            result.resize(jobs.size());
            std::lock_guard<std::mutex> guard(mutex_);
            if (cover_probe_(probes.data(),result.data(),int(jobs.size()),fingerprint)) return;
        }
        for (size_t j=0;j<jobs.size();++j) {
            auto &p=points[jobs[j]];
            if (cover && (result[j]<1 || result[j]>3)) continue;
            p.found=!cover || result[j]==(spec.terrain_cover=="surface" ? 1 : 2);
            p.queried=true;
        }
    }

    // The generator compares the lowest *occupied* corner, while the
    // surface sampler returns the first free block. A mansion rotates
    // about chunk offset (7,7), temples always measure from (0,0).
    bool corner_heights(const uint64_t *seeds, const std::vector<GenerationPosition> &positions,
                        int tag, std::vector<int32_t> &heights) {
        if (!surface_ || positions.size()>INT32_MAX/4) return false;
        std::vector<layout264::Column> corners;
        corners.reserve(4*positions.size());
        for (const auto &p : positions) {
            int x=p.x, z=p.z;
            int width=tag==Pyramid ? 21 : 12, length=tag==Pyramid ? 21 : 15;
            if (tag==Mansion) {
                auto rng=feature_state(seeds[p.row],p.x,p.z);
                const auto rotation=native_java_next_int_exact(rng,4);
                x+=7; z+=7;
                width=(rotation==1 || rotation==2) ? -5 : 5;
                length=rotation>=2 ? -5 : 5;
            }
            for (int dx : {0,width})
                for (int dz : {0,length}) corners.push_back({seeds[p.row],x+dx,z+dz});
        }
        heights.resize(corners.size());
        if (tag==Mansion || !starts_) {
            std::lock_guard<std::mutex> guard(mutex_);
            if (surface_(corners.data(),heights.data(),int(corners.size()),fingerprint)) return false;
        } else {
            // Temples only test min(occupied corner Y) >= 63. Keep 64
            // as a lower bound for first-free Y on proven columns, and
            // compute the exact height of every other column.
            std::vector<uint64_t> inputs(11*corners.size());
            for (size_t i=0;i<corners.size();++i) {
                inputs[11*i]=corners[i].seed;
                inputs[11*i+1]=corners[i].x;
                inputs[11*i+2]=corners[i].z;
                inputs[11*i+3]=HELIX_CORNER_PROBE_264;
            }
            std::lock_guard<std::mutex> guard(mutex_);
            if (starts_(inputs.data(),heights.data(),int(corners.size()),fingerprint)) return false;
            size_t pending=0;
            for (size_t i=0;i<corners.size();++i)
                if (heights[i]!=1) corners[pending++]=corners[i];
            std::vector<int32_t> exact(pending);
            if (pending && surface_(corners.data(),exact.data(),int(pending),fingerprint)) return false;
            size_t j=0;
            for (auto &h:heights) h=h==1 ? 64 : exact[j++];
        }
        for (size_t i=0; i<positions.size(); ++i) {
            const auto first=heights.begin()+4*i;
            heights[i]=*std::min_element(first,first+4)-1;
        }
        heights.resize(positions.size());
        return true;
    }

    bool monument_surroundings(const uint64_t *seeds, const std::vector<GenerationPosition> &positions,
                               std::vector<int32_t> &verdict) {
        // Vanilla checks a radius of 29 around (9,63,9) on the quart grid.
        if (monument_rows_) {
            std::vector<HelixStart264> starts;
            for (size_t i=0;i<positions.size();++i) if (verdict[i]==1) {
                const auto &p=positions[i];
                starts.push_back({seeds[p.row],p.x,p.z});
            }
            if (starts.empty()) return true;
            std::vector<int32_t> rows(15*starts.size());
            {
                std::lock_guard<std::mutex> guard(mutex_);
                if (monument_rows_(starts.data(),rows.data(),int(starts.size()),fingerprint)) return false;
            }
            size_t next=0;
            for (auto &v:verdict) if (v==1) {
                for (int j=0;j<15;++j) {
                    const auto value=rows[next++];
                    if (value==0 || (v==1 && value<0)) v=value;
                }
            }
            return true;
        }
        // Test the corners first to avoid expanding rejected starts.
        constexpr int batch=64;
        std::vector<uint64_t> inputs;
        std::vector<int32_t> columns;
        std::vector<size_t> owners;
        for (int pass=0; pass<2; ++pass) {
            for (size_t base=0; base<positions.size(); base+=batch) {
                inputs.clear(); owners.clear();
                for (size_t i=base; i<std::min(positions.size(),base+batch); ++i) {
                    if (verdict[i]!=1) continue;
                    const auto &p=positions[i];
                    for (int dz=-20; dz<=36; dz+=4) for (int dx=-20; dx<=36; dx+=4) {
                        bool corner=(dx==-20 || dx==36) && (dz==-20 || dz==36);
                        if (corner != (pass==0)) continue;
                        const size_t j=inputs.size();
                        inputs.resize(j+11);
                        inputs[j]=seeds[p.row];
                        inputs[j+1]=p.x+dx;
                        inputs[j+2]=p.z+dz;
                        inputs[j+3]=Surrounding;
                        owners.push_back(i);
                    }
                }
                if (owners.empty()) continue;
                columns.resize(owners.size());
                {
                    std::lock_guard<std::mutex> guard(mutex_);
                    if (starts_(inputs.data(),columns.data(),int(columns.size()),fingerprint)) return false;
                }
                for (size_t j=0; j<owners.size(); ++j) {
                    auto &v=verdict[owners[j]];
                    if (v!=0 && columns[j]!=1) v=columns[j];
                }
            }
        }
        return true;
    }

    bool shaft_verdicts(const uint64_t *seeds,const std::vector<GenerationPosition> &positions,
                        std::vector<int32_t> &verdict) {
        if (!shafts_) return false;
        std::vector<HelixStart264> points;
        points.reserve(positions.size());
        for (const auto &p:positions) points.push_back({seeds[p.row],p.x,p.z});
        std::vector<HelixShaft264> profiles(points.size());
        {
            std::lock_guard<std::mutex> guard(mutex_);
            if (shafts_(points.data(),profiles.data(),int(points.size()),fingerprint)) return false;
        }
        struct Mesa { size_t row; uint64_t state; int center; layout264::Column column; };
        // Most columns need no layout. Divide the remaining work into
        // independent slices, then submit all mesa surfaces in one batch.
        auto evaluate=[&](size_t begin,size_t end) {
            std::vector<Mesa> pending;
            shaft264::Layout layout;
            for (size_t i=begin;i<end;++i) {
                const auto &mask=profiles[i];
                // The unshifted box contains the starting room, whose base is
                // Y=50 and top >=54. Normal starts lie in [-62,48] after shifting.
                constexpr unsigned normalRange=(1u<<29)-1;
                if ((mask.normal[0]&normalRange)==normalRange || shaft264::all(mask.mesa)) {
                    verdict[i]=1;
                    continue;
                }
                const auto &p=points[i];
                layout.build(feature_state(p.seed,p.x,p.z));
                int y=layout.normalY();
                if (shaft264::bit(mask.normal,y)) { verdict[i]=1; continue; }
                verdict[i]=y< -64 || y>319 || shaft264::bit(mask.tie,y) ? -1 : 0;
                if (!shaft264::any(mask.mesa) && !shaft264::any(mask.tie)) continue;
                const auto &b=layout.bounds;
                int center=layout.center(b.y,b.Y);
                // A mesa layout raises its center to at least sea level.
                // Terrain can only raise the sampling point from that base.
                if (shaft264::all_above(mask.mesa,50+63-center)) {
                    verdict[i]=1;
                    continue;
                }
                pending.push_back({i,layout.state,center,
                                   {p.seed,p.x+2+layout.center(b.x,b.X),p.z+2+layout.center(b.z,b.Z)}});
            }
            return pending;
        };
        const auto workers=std::min<size_t>(layout_workers_,1+points.size()/1024);
        std::vector<std::future<std::vector<Mesa>>> extra;
        for (size_t k=1;k<workers;k++)
            extra.emplace_back(std::async(std::launch::async,evaluate,
                                           k*points.size()/workers,(k+1)*points.size()/workers));
        auto pending=evaluate(0,points.size()/workers);
        for (auto &work:extra) {
            auto more=work.get();
            pending.insert(pending.end(),more.begin(),more.end());
        }
        if (pending.empty()) return true;
        std::vector<layout264::Column> columns;
        columns.reserve(pending.size());
        for (auto &m:pending) columns.push_back(m.column);
        std::vector<int32_t> heights(pending.size());
        {
            std::lock_guard<std::mutex> guard(mutex_);
            if (!surface_ || surface_(columns.data(),heights.data(),int(heights.size()),fingerprint)) return false;
        }
        for (size_t i=0;i<pending.size();++i) {
            auto &m=pending[i];
            size_t row=m.row;
            uint64_t state=m.state;
            int y=50+63-m.center;
            if (heights[i]>63) y+=int(native_java_next_int_exact(state,heights[i]-62));
            const auto &mask=profiles[row];
            if (shaft264::bit(mask.mesa,y)) verdict[row]=1;
            else if (y< -64 || y>319 || shaft264::bit(mask.tie,y)) verdict[row]=-1;
        }
        return true;
    }

    bool filter_starts(const uint64_t *seeds, std::vector<GenerationPosition> &positions,
                       const std::string &name, int tag, LootValidationServerClient &client) {
        if (positions.empty()) return true;
        if (!starts_ || positions.size()>INT32_MAX) return false;
        if (details_ && (tag==Pyramid || tag==Temple || tag==Mansion || tag==Monument)) {
            std::vector<HelixStart264> points;
            points.reserve(positions.size());
            for (const auto &p:positions) points.push_back({seeds[p.row],p.x,p.z});
            std::vector<int32_t> result(points.size());
            int status;
            {
                std::lock_guard<std::mutex> guard(mutex_);
                status=details_(points.data(),result.data(),int(points.size()),tag,fingerprint);
            }
            if (!status && std::all_of(result.begin(),result.end(),[](int v){return v==0 || v==1;})) {
                size_t used=0;
                for (size_t i=0;i<positions.size();++i)
                    if (result[i]) positions[used++]=positions[i];
                positions.resize(used);
                return true;
            }
            // A tie or failed launch leaves the entire input untouched for
            // the older mixed path and its Java tie resolver.
        }
        std::vector<int32_t> heights;
        std::vector<int32_t> verdict(positions.size());
        const bool shafts=tag==Shaft && shaft_verdicts(seeds,positions,verdict);
        const bool other_dimension=tag==HELIX_END_CITY_264 ||
            (tag>=HELIX_FORTRESS_264 && tag<=HELIX_FOSSIL_264);
        std::vector<uint64_t> inputs;
        if (other_dimension) {
            if (!dimension_) return false;
            std::vector<HelixStart264> points;
            points.reserve(positions.size());
            for (const auto &p:positions) points.push_back({seeds[p.row],p.x,p.z});
            std::lock_guard<std::mutex> guard(mutex_);
            if (dimension_(points.data(),verdict.data(),int(points.size()),tag,fingerprint)) return false;
        } else if (!shafts) {
            inputs.resize(11*positions.size());
            for (size_t i=0; i<positions.size(); ++i) {
                const auto &p=positions[i];
                start_point(inputs.data()+11*i,seeds[p.row],p.x,p.z,tag);
            }
        }
        if (tag==Mansion) {
            // startClimate requires this surface tag at every possible Y.
            // Test it at the actual (+7,+7) origin before building four
            // full terrain columns. Survivors still get the exact Y check.
            {
                std::lock_guard<std::mutex> guard(mutex_);
                if (!classify_ || classify_(inputs.data(),verdict.data(),int(positions.size()),6,fingerprint))
                    return false;
            }
            size_t keep=0;
            for (size_t i=0;i<positions.size();++i) if (verdict[i]&Mansion) {
                if (keep!=i) {
                    positions[keep]=positions[i];
                    std::copy_n(inputs.data()+11*i,11,inputs.data()+11*keep);
                }
                ++keep;
            }
            positions.resize(keep);
            if (!keep) return true;
            if (!corner_heights(seeds,positions,tag,heights)) return false;
            for (size_t i=0;i<keep;++i) inputs[11*i+4]=heights[i];
        }
        if (!shafts && !other_dimension) {
            std::lock_guard<std::mutex> guard(mutex_);
            if (starts_(inputs.data(),verdict.data(),int(positions.size()),fingerprint)) return false;
        }
        if (tag==Monument && !monument_surroundings(seeds,positions,verdict)) return false;
        // Ambiguous climate ties and mineshafts whose eligibility depends on
        // their exact layout need the game. Keep already resolved GPU results.
        std::vector<LootCheckRequest> requests;
        size_t used=0;
        for (size_t i=0; i<positions.size(); ++i) {
            if (verdict[i]==0) continue;
            const auto &p=positions[i];
            if (verdict[i]!=1) requests.push_back({name,seeds[p.row],p.x,p.z,"_"});
            positions[used]=p;
            verdict[used++]=verdict[i];
        }
        positions.resize(used);
        if (!requests.empty()) {
            if (preview_chests_) throw std::runtime_error("GPU loot preview cannot resolve a biome tie. Use Run for exact validation.");
            std::vector<bool> passed;
            std::string error;
            if (!client.check_many(version_,requests,passed,error) || passed.size()!=requests.size())
                throw std::runtime_error("Generation for " + name + ": " + error);
            size_t k=0, matched=0;
            for (size_t i=0; i<used; ++i)
                if (verdict[i]==1 || passed[k++]) positions[matched++]=positions[i];
            positions.resize(matched);
        }
        if (positions.empty() || (tag!=Pyramid && tag!=Temple)) return true;
        if (!corner_heights(seeds,positions,tag,heights)) return false;
        size_t kept=0;
        for (size_t i=0; i<positions.size(); ++i)
            if (heights[i]>=63) positions[kept++]=positions[i];
        positions.resize(kept);
        return true;
    }

    // Positions reaching this method have passed generation and the native
    // upper bound on loot. The projection is never a verified inventory.
    bool project_chests(const uint64_t *seeds, std::vector<GenerationPosition> &positions,
                        const PreparedLootFilter &check, int tag) {
        int required[20]={};
        for(const auto &req:check.required) {
            int index=-1;
            if(tag==Treasure) {
                for(int j=0;j<int(std::size(treasure264::items));++j)
                    if(req.item==treasure264::items[j]) index=j;
            } else if(tag==Pyramid) {
                for(int j=0;j<int(std::size(pyramid264::items));++j)
                    if(req.item==pyramid264::items[j].name) index=j;
            } else {
                for(int j=0;j<int(std::size(shipwreck264::items));++j)
                    if(req.item==shipwreck264::items[j]) index=j;
            }
            if(index<0) throw std::runtime_error("GPU loot preview cannot project "+req.item+". Use Run for exact validation.");
            required[index]=std::max(required[index],req.count);
        }
        std::vector<char> keep(positions.size());
        for(int beach=0;beach<=(tag==Wreck);++beach) {
            std::vector<HelixStart264> points;
            std::vector<size_t> indices;
            for(size_t i=0;i<positions.size();++i) {
                auto &p=positions[i];
                if(tag==Wreck && p.variant!=1+beach) continue;
                points.push_back({seeds[p.row],p.x,p.z});
                indices.push_back(i);
            }
            if(points.empty()) continue;
            std::vector<int32_t> result(points.size()*24);
            {
                std::lock_guard<std::mutex> guard(mutex_);
                if(chests_(points.data(),result.data(),int(points.size()),tag+beach,fingerprint))
                    throw std::runtime_error("CUDA chest projection failed. Use Run for exact validation.");
            }
            for(size_t j=0;j<points.size();++j) {
                auto row=result.data()+24*j;
                if(row[0]<0) throw std::runtime_error("Inconclusive chest terrain. Use Run for exact validation.");
                if(row[0]!=1) continue;
                bool ok=true;
                for(int k=0;k<20;++k) if(row[4+k]<required[k]) ok=false;
                keep[indices[j]]=ok;
            }
        }
        size_t used=0;
        for(size_t i=0;i<positions.size();++i) if(keep[i]) positions[used++]=positions[i];
        positions.resize(used);
        return true;
    }

    // Narrow possible loot totals and require a generated structure before
    // asking the server to decorate and open chests. The surviving loot
    // checks always stay authoritative, including on CUDA failure.
    void narrow_chests(const uint64_t *seeds, std::vector<GenerationPosition> &positions,
                       const PreparedLootFilter &check, int tag, LootValidationServerClient &client) {
        if (tag == 32 && !check.required.empty())
            std::erase_if(positions, [&](const auto &p) {
                return !treasure264::possible(seeds[p.row], p.x, p.z, check);
            });
        if (tag == 128 && !check.required.empty())
            std::erase_if(positions, [&](const auto &p) {
                return !pyramid264::possible(seeds[p.row], p.x, p.z, check);
            });
        if (positions.empty()) return;
        if (positions.size()>INT32_MAX) {
            if(preview_chests_) throw std::runtime_error("GPU chest batch too large");
            return;
        }
        if (tag==Pyramid || tag==Treasure || preview_chests_) {
            bool done=filter_starts(seeds,positions,check.effective_structure,tag,client);
            if(preview_chests_ && !done) throw std::runtime_error("Unable to validate GPU chest starts");
            if(done && (tag!=Wreck || positions.empty())) return;
        }
        std::vector<uint64_t> inputs(11 * positions.size());
        for (size_t i = 0; i < positions.size(); ++i) {
            const auto &p = positions[i];
            inputs[i*11] = seeds[p.row];
            inputs[i*11+1] = (p.x & ~15) + 8;
            inputs[i*11+2] = (p.z & ~15) + 8;
        }
        std::vector<int32_t> masks(positions.size());
        {
            std::lock_guard<std::mutex> guard(mutex_);
            if (!classify_ || classify_(inputs.data(), masks.data(), int(positions.size()), 6, fingerprint)) {
                if(preview_chests_) throw std::runtime_error("Unable to resolve shipwreck variant");
                return;
            }
        }
        size_t used = 0;
        for (size_t i = 0; i < positions.size(); ++i) {
            if (!(masks[i] & tag)) continue;
            const auto &p = positions[i];
            if (tag == 64 && !check.required.empty()) {
                const auto seed = seeds[p.row];
                const auto state = feature_state(seed, p.x, p.z);
                if (!shipwreck264::possible(seed,state,p.x,p.z,(masks[i] & 32)!=0,check)) continue;
            }
            positions[used] = p;
            if(preview_chests_ && tag==Wreck) positions[used].variant=(masks[i]&32)?2:1;
            ++used;
        }
        positions.resize(used);
    }

    // All coordinates here already passed the exact placement test. When CUDA
    // cannot decide, defer that same position to the existing Java validator.
    bool filter(const uint64_t *seeds, std::vector<GenerationPosition> &positions,
                const ConstraintSpec &spec, const std::string &encoded,
                const PreparedLootFilter &check, LootValidationServerClient &client, bool need_point) {
        need_point = need_point && points_enabled_;
        const bool nether = spec.structure == "ruined_portal_nether";
        const bool portal = nether || spec.structure == "ruined_portal";
        const bool loot = !check.required.empty();
        if(preview_chests_ && (!loot || spec.structure!=check.effective_structure))
            throw std::runtime_error("GPU preview requires a matching physical chest source.");
        const bool smith = spec.structure == "village" && check.effective_structure == "village_weaponsmith";
        if (!loot && encoded.empty()) {
            // Every Nether biome accepts a fortress. A failed bastion choice
            // always retries the fortress in the same placement chunk.
            if (const int tag=dimension_tag(spec.structure)) {
                if (tag==HELIX_ANY_NETHER_264) return true;
                return filter_starts(seeds,positions,spec.structure,tag,client);
            }
            if (const int tag=start_tag(spec.structure)) return filter_starts(seeds,positions,spec.structure,tag,client);
        }
        const int chest_tag = spec.structure == "buried_treasure" ? 32 :
                              spec.structure == "shipwreck" ? 64 :
                              spec.structure == "desert_pyramid" ? 128 : 0;
        if (chest_tag && check.effective_structure == spec.structure) {
            narrow_chests(seeds, positions, check, chest_tag, client);
            if(preview_chests_) return project_chests(seeds,positions,check,chest_tag);
            return false;
        }
        if (smith) {
            if (!surface_) return false;
        } else if (spec.structure != check.effective_structure || (!portal && (spec.structure != "village" || loot))) {
            return false;
        }
        // A placed Nether portal matches every default Nether biome.
        if (nether && !loot) return true;
        int32_t required[27] = {};
        if (portal && loot) {
            if (!rolls_) return false;
            for (const auto &req : check.required) {
                int item = 0;
                while (item < 25 && req.item != native_ruined_portal_main_entry_item(item)) ++item;
                if (item == 25 && req.item != "lodestone") return false;
                required[item] = std::max(required[item], req.count);
                if (required[item] > 0) required[26] |= 1 << item;
            }
        }
        const auto &settings = spec.structure_settings;
        const bool buildings = settings.count("buildings");
        const bool abandoned = wants_abandoned(spec);
        const uint32_t styles = village_styles(spec);
        std::vector<uint64_t> inputs;
        std::vector<uint32_t> allowed;
        inputs.reserve(11 * positions.size());
        allowed.reserve(positions.size());
        size_t used = 0;
        for (const auto &pos : positions) {
            const uint64_t seed = seeds[pos.row];
            const uint64_t rng = feature_state(seed, pos.x, pos.z);
            const size_t offset = inputs.size();
            inputs.resize(offset + 11);
            auto *data = inputs.data() + offset;
            data[0] = seed;
            uint32_t accept = styles;
            if (portal) {
                data[1] = pos.x;
                data[2] = pos.z;
                portal_shape(data + 3, rng, pos.x, pos.z, true);
                portal_shape(data + 7, rng, pos.x, pos.z, false);
            } else {
                const auto zombies = village(data, rng, pos.x, pos.z);
                if (abandoned) accept &= zombies;
                if (!accept) {
                    inputs.resize(offset);
                    continue;
                }
            }
            allowed.push_back(accept);
            positions[used++] = pos;
        }
        positions.resize(used);
        if (!used) return true;
        if (used > INT32_MAX) return false;
        std::vector<int32_t> masks(used);
        if (portal && loot) {
            {
                std::lock_guard<std::mutex> guard(mutex_);
                if (rolls_(inputs.data(), masks.data(), int(used), required, nether, fingerprint))
                    return false;
            }
            if (std::find(masks.begin(), masks.end(), -1) != masks.end()) return false;
            // Keep a position if any variant can supply the requested counts.
            // Overworld generation must still prove that this variant wins.
            size_t kept = 0;
            for (size_t i = 0; i < used; ++i) {
                if (!masks[i]) continue;
                if (kept != i) {
                    positions[kept] = positions[i];
                    std::copy_n(inputs.data() + 11*i, 11, inputs.data() + 11*kept);
                }
                // Mode 7 carries the loot mask in the unused upper half
                // of shape B's max-X field. The low half stays signed X.
                auto &max_x = inputs[11*kept+9];
                max_x = uint32_t(max_x) | (uint64_t(masks[i])<<32);
                allowed[kept++] = masks[i];
            }
            positions.resize(kept);
            if (!kept || nether) return true;
            used = kept;
        }
        {
            std::lock_guard<std::mutex> guard(mutex_);
            // Mode 4 proves the winning variant even when an earlier contender
            // could pass the same loot filter or ordinary presence check.
            const int mode = portal ? (need_point ? 4 : loot ? 7 : 3) : 1;
            if (!classify_ || classify_(inputs.data(), masks.data(), int(used), mode, fingerprint)) {
                classify_ = nullptr;
                return false;
            }
        }
        std::vector<size_t> pending;
        const int wanted = buildings && surface_ ? wanted_buildings(spec) : 0;
        std::vector<layout264::Start> layouts;
        std::vector<size_t> layout_rows;
        std::vector<LootCheckRequest> checks;
        std::vector<StructureSettingsRequest> properties;
        for (size_t i = 0; i < used; ++i) {
            const int m = masks[i];
            if (need_point) {
                unsigned winner=0;
                if (portal && m>=256) winner=unsigned(m)>>8;
                if (!portal && m>=1024) {
                    const auto &s=positions[i];
                    winner=first_variant(feature_state(seeds[s.row],s.x,s.z),m&31) & (m>>10);
                }
                if (winner && !(winner&(winner-1))) {
                    int id=1;
                    while (winner>>=1) ++id;
                    if (id<=(portal?6:5)) positions[i].variant=uint8_t(id);
                }
            }
            if (portal) {
                if (m == -2) continue;
                if (m >= 256) {
                    if (loot && !(allowed[i] & (m >> 8))) masks[i] = 0;
                    continue;
                }
            } else {
                const unsigned possible = m & 31;
                if (!(possible & allowed[i])) { masks[i] = 0; continue; }
                if ((wanted || smith) && m >= 1024) {
                    const auto &s=positions[i];
                    const auto seed=seeds[s.row], state=feature_state(seed,s.x,s.z);
                    const unsigned winner=first_variant(state,possible);
                    // Only expand a known winning style. If an earlier style
                    // is still ambiguous, leave the entire decision to Java.
                    if (winner & (m >> 10)) {
                        if (!(winner & allowed[i])) masks[i]=0;
                        else {
                            int style=0;
                            while ((1U<<style)!=winner) ++style;
                            layouts.push_back({seed,state,s.x,s.z,style});
                            layout_rows.push_back(i);
                        }
                        continue;
                    }
                }
                // Unknown styles still get a complete settings and chest check.
                if (smith) { masks[i]=1; continue; }
                // A proven start is sufficient for presence. With filters, every
                // possible winner must satisfy them before we can accept early.
                if (m >= 1024) {
                    if (possible & ~allowed[i]) {
                        const auto &pos = positions[i];
                        const auto winner = first_variant(feature_state(seeds[pos.row], pos.x, pos.z), possible);
                        // Defer a possible but unproven winner to the tie replay.
                        if (winner & (m >> 10)) {
                            if (!(winner & allowed[i])) masks[i] = 0;
                            if (!masks[i] || !buildings) continue;
                        }
                    } else if (!buildings) continue;
                }
            }
            const auto &s = positions[i];
            pending.push_back(i);
            if (encoded.empty()) checks.push_back({spec.structure,seeds[s.row],s.x,s.z,check.encoded_required});
            else properties.push_back({spec.structure,seeds[s.row],s.x,s.z,encoded});
        }
        if (!layouts.empty()) {
            auto sample = [&](const layout264::Column *columns,int32_t *y,int n) {
                std::lock_guard<std::mutex> guard(mutex_);
                return surface_(columns,y,n,fingerprint)==0;
            };
            std::vector<int> matches;
            std::vector<layout264::Village> villages;
            if (layout264::evaluate(layouts,smith ? 0 : wanted,sample,matches,smith ? &villages : nullptr)) {
                for (size_t j=0;j<matches.size();++j) {
                    const bool settings_ok=!wanted || (matches[j]&wanted);
                    masks[layout_rows[j]]=settings_ok && (!smith || smith264::possible(villages[j],check));
                }
            } else {
                if (smith) return false;
                for (const auto i:layout_rows) {
                    const auto &s=positions[i];
                    pending.push_back(i);
                    properties.push_back({spec.structure,seeds[s.row],s.x,s.z,encoded});
                }
            }
        }
        if (!pending.empty()) {
            std::vector<bool> passed;
            std::string error;
            bool ok = encoded.empty() ? client.check_many(version_, checks, passed, error)
                                      : client.settings_many(version_, properties, passed, error);
            if (!ok || passed.size() != pending.size())
                throw std::runtime_error("Profile generation fallback failed: " + error);
            for (size_t i = 0; i < pending.size(); ++i) masks[pending[i]] = passed[i] ? 1 : 0;
        }
        size_t kept = 0;
        for (size_t i = 0; i < used; ++i)
            if (masks[i] > 0) positions[kept++] = positions[i];
        positions.resize(kept);
        // Keep the settings and physical chest checks for every surviving smith.
        return !smith;
    }
};
