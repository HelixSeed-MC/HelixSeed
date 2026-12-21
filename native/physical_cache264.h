#pragma once

// Store actual item totals, never GPU predictions or pass/fail bits. Direct
// mapping bounds disk use to 8 MiB. A collision, partial write or stale schema
// is a miss. The cache is optional and is never needed for correctness.
namespace physical264 {
struct Record {
    uint64_t checksum;
    uint64_t seed;
    int32_t x,z;
    uint32_t source,length;
    char totals[992];
};
static_assert(sizeof(Record)==1024);

inline uint64_t hash_bytes(const void *p, size_t n) {
    auto data=static_cast<const unsigned char *>(p);
    uint64_t h=14695981039346656037ULL;
    for(size_t i=0;i<n;++i) h=(h^data[i])*1099511628211ULL;
    return h;
}

inline bool supports(const std::string &name) {
    return name=="desert_pyramid" || name=="buried_treasure" ||
           name=="shipwreck" || name=="village_weaponsmith";
}

inline fs::path file(const std::string &version) {
    const char *base=std::getenv("LOCALAPPDATA");
    if (!base || !*base || std::getenv("HELIXSEED_DISABLE_CHEST_CACHE") ||
        std::getenv(("HELIXSEED_MC"+std::to_string(version=="26.4.1"?2641:version=="26.1.1"?2611:version=="26.1.2"?2612:260+world_profile(version))+"_CLASSPATH").c_str()) || std::getenv("PRISM_ROOT")) return {};
    std::error_code ec;
    auto dir=fs::path(base)/"HelixSeed"/"cache";
    fs::create_directories(dir,ec);
    return ec?fs::path{}:dir/("physical-"+version+"-v1.bin");
}

inline bool inspect(const LootCheckRequest &q,const PreparedLootFilter &rule,
                    LootValidationServerClient &client,const std::string &version) {
    const auto path=file(version);
    static std::mutex lock;
    if (!supports(q.structure)) throw std::logic_error("Unsupported physical loot source");
    Record key{};
    key.seed=q.seed;
    key.x=q.block_x>>4;
    key.z=q.block_z>>4;
    key.source=q.structure=="desert_pyramid"?1:q.structure=="buried_treasure"?2:q.structure=="shipwreck"?3:4;
    auto offset=std::streamoff((hash_bytes(&key,sizeof(key)-sizeof(key.totals))%8192)*sizeof(Record));
    if(!path.empty()) {
        std::lock_guard<std::mutex> guard(lock);
        std::ifstream in(path,std::ios::binary);
        Record row{};
        if(in && in.seekg(offset) && in.read(reinterpret_cast<char*>(&row),sizeof row) &&
           row.seed==key.seed && row.x==key.x && row.z==key.z && row.source==key.source &&
           row.length && row.length<=sizeof row.totals &&
           row.checksum==hash_bytes(reinterpret_cast<const char*>(&row)+8,sizeof(row)-8)) {
            std::string error;
            std::unordered_map<std::string,int> counts;
            if(parse_loot_count_map(std::string(row.totals,row.length),counts,error))
                return loot_counts_satisfy_requirements(counts,rule.required);
        }
    }
    LootRollDetail detail;
    std::string error;
    if(!client.roll_detail(q.structure,version,q.seed,q.block_x,q.block_z,detail,error))
        throw std::runtime_error("Physical chest inspection failed: "+error);
    const auto text=format_loot_count_map(detail.aggregate_counts);
    if(!path.empty() && text.size()<=sizeof key.totals) {
        key.length=uint32_t(text.size());
        std::memcpy(key.totals,text.data(),text.size());
        key.checksum=hash_bytes(reinterpret_cast<const char*>(&key)+8,sizeof(key)-8);
        std::lock_guard<std::mutex> guard(lock);
        std::fstream f(path,std::ios::binary|std::ios::in|std::ios::out);
        if(!f) {
            std::ofstream(path,std::ios::binary|std::ios::app).close();
            f.open(path,std::ios::binary|std::ios::in|std::ios::out);
        }
        if(f && f.seekp(offset)) f.write(reinterpret_cast<const char*>(&key),sizeof key);
    }
    return !detail.chests.empty() && loot_counts_satisfy_requirements(detail.aggregate_counts,rule.required);
}
}
