// Build this probe as a separate executable to exercise the exact scanner RNG.
#define main helixseed_scanner_main
#include "../native/scanner_native.cpp"
#undef main
#include "../native/treasure264.h"

int main(int argc, char **) {
    int64_t seed;
    int x, z;
    while (std::cin >> seed >> x >> z) {
        if (argc > 2) {
            int beach, adjust;
            std::cin >> beach >> adjust;
            uint64_t state = (uint64_t(seed) ^ JAVA_MULT) & JAVA_MASK;
            const auto mx=native_java_next_long_bits(state), mz=native_java_next_long_bits(state);
            state=(uint64_t(seed) ^ (mx*x) ^ (mz*z) ^ JAVA_MULT) & JAVA_MASK;
            const auto loc=shipwreck264::locate(state,x,z,beach);
            if (!loc.containers) {
                std::cout << "-\n";
                continue;
            }
            auto rng=shipwreck264::stream(seed,loc,beach,adjust);
            for (int j=0;j<loc.containers;++j) native_xoroshiro_next_long_java(rng);
            const auto chest=native_xoroshiro_next_long_java(rng);
            std::cout << loc.cx << ' ' << loc.cz << ' ' << loc.containers << ' ' << int64_t(chest);
            const auto rolled=shipwreck264::roll(chest);
            for (size_t i=0;i<rolled.size();++i)
                if (rolled[i]) std::cout << ' ' << shipwreck264::items[i] << ':' << rolled[i];
            std::cout << '\n';
            continue;
        }
        if (argc > 1) {
            for (auto chest : pyramid264::chest_seeds(seed,x,z)) {
                pyramid264::Counts rolled{};
                pyramid264::roll(chest,rolled);
                std::cout << int64_t(chest);
                for (size_t i=0;i<rolled.size();++i)
                    if (rolled[i]) std::cout << ' ' << pyramid264::items[i].name << ':' << rolled[i];
                std::cout << '\n';
            }
            continue;
        }
        const auto chest = treasure264::chest_seed(seed,x,z);
        const auto rolled = treasure264::roll(chest);
        std::cout << int64_t(chest);
        for (size_t i=0;i<rolled.size();++i)
            if (rolled[i]) std::cout << ' ' << treasure264::items[i] << ':' << rolled[i];
        std::cout << '\n';
    }
}
