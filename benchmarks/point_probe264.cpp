// Compare every projected landmark with independent 26.4 vanilla starts.
// See verify_point_coordinates264.py. Exercise production code, including
// the horizontal-only path and both individual terrain-cover filters.
#define main helixseed_scanner_main
#include "../native/scanner_native.cpp"
#undef main

struct ExpectedPoint {
    int x, y, z;
    std::string cover;
};

int main(int argc, char **argv) {
    DirectGeneration264 direct;
    if (argc!=2 || !direct.load(fs::absolute(argv[1]))) {
        std::cerr << "Provide a resources directory containing the 26.4 GPU library\n";
        return 2;
    }
    int total=0, failed=0, full=0, cover=0;
    ConstraintSpec spec;
    int count, xyz, terrain;
    while (std::cin >> spec.structure >> count >> xyz >> terrain) {
        std::vector<uint64_t> seeds(count);
        std::vector<GenerationPosition> inputs(count);
        std::vector<ExpectedPoint> expected(count);
        std::vector<char> live(count,1);
        for (int i=0;i<count;++i) {
            auto &a=inputs[i];
            auto &b=expected[i];
            int variant;
            if (!(std::cin >> seeds[i] >> a.x >> a.z >> variant >> b.x >> b.y >> b.z >> b.cover)) return 3;
            a.row=i;
            a.variant=uint8_t(variant);
        }
        auto check=[&](bool height, const std::string &filter) {
            spec.terrain_cover=filter;
            std::vector<MatchPoint> results(count);
            direct.project_points(seeds.data(),spec,inputs,live,height,results);
            for (int i=0;i<count;++i) {
                const auto &p=results[i];
                const auto &e=expected[i];
                const bool want=filter.empty() || e.cover==filter;
                if (p.queried && p.found==want &&
                    (!want || (p.x==e.x && p.z==e.z && (!height || p.y==e.y)))) continue;
                if (++failed<=15) {
                    std::cerr << spec.structure << " seed " << seeds[i] << " height=" << height
                              << " cover=" << filter << " expected " << e.x << ' ' << e.y << ' ' << e.z << ' '
                              << e.cover << " got " << p.x << ' ' << p.y << ' ' << p.z << " found=" << p.found
                              << " queried=" << p.queried << '\n';
                }
            }
        };
        check(false,"");
        total+=count;
        if (xyz) {
            full+=count;
            check(true,"");
        }
        if (terrain) {
            cover+=count;
            for (auto filter:{"surface","cave"}) {
                check(false,filter);
                check(true,filter);
            }
        }
        std::cout << spec.structure << ' ' << count << " starts\n";
    }
    std::cout << total << " XZ, " << full << " XYZ, " << cover << " cover, " << failed << " errors\n";
    return failed || !total || !std::cin.eof();
}
