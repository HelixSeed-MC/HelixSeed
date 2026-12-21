#pragma once
#include <stdint.h>

#ifdef __CUDACC__
#define HS_PLACEMENT_INLINE __host__ __device__ __forceinline__
#else
#define HS_PLACEMENT_INLINE inline
#endif

namespace mineshaft_placement {
HS_PLACEMENT_INLINE uint64_t next(uint64_t &state, unsigned bits) {
    state = (state * 0x5deece66dULL + 11) & 0xffffffffffffULL;
    return state >> (48 - bits);
}

HS_PLACEMENT_INLINE uint64_t next_long(uint64_t &state) {
    const uint64_t high = next(state, 32);
    // BitRandomSource.nextLong adds a sign-extended low int.
    const int32_t low = static_cast<int32_t>(next(state, 32));
    return (high << 32) + static_cast<uint64_t>(low);
}

HS_PLACEMENT_INLINE bool passes(uint64_t seed, int32_t chunk_x, int32_t chunk_z) {
    uint64_t state = seed ^ 0x5deece66dULL;
    const uint64_t x_scale = next_long(state);
    const uint64_t z_scale = next_long(state);
    state = (chunk_x * x_scale) ^ (chunk_z * z_scale) ^ seed ^ 0x5deece66dULL;
    const uint64_t high = next(state, 26);
    const uint64_t sample = (high << 27) + next(state, 27);
    return sample < static_cast<uint64_t>(0.004F * (1ULL << 53));
}
}
#undef HS_PLACEMENT_INLINE
