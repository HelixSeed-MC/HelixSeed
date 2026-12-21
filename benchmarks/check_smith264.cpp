// Compile as a separate test so the CLI exposes no test-only flags.
#define main helix_scanner_main
#include "../native/scanner_native.cpp"
#undef main

int main() {
    int64_t world;
    int x,z,style,draw;
    while (std::cin>>world>>x>>z>>style>>draw) {
        auto rng=native_xoroshiro_seed(native_exact_feature_seed_12111(
            uint64_t(world),x,z,layout264::decoration[style],4));
        for (int j=0; j<draw; ++j) native_xoroshiro_next_long_java(rng);
        const uint64_t seed=native_xoroshiro_next_long_java(rng);
        auto counts=smith264::roll(seed);
        std::cout<<int64_t(seed);
        for (size_t j=0; j<counts.size(); ++j) {
            if (!counts[j]) continue;
            const char *name=j<std::size(smith264::entries)?smith264::entries[j].name:"bundle";
            std::cout<<' '<<name<<':'<<counts[j];
        }
        std::cout<<'\n';
    }
}
