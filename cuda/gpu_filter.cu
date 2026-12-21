#include "gpu_filter.h"
#include "../native/mineshaft_placement.h"

#include <cuda_runtime.h>
#include <stdint.h>
#include <algorithm>
#include <atomic>
#include <cstddef>
#include <cstdlib>
#include <cstring>
#include <mutex>
#include <new>
#include <thread>
#include <vector>

namespace {

constexpr uint64_t JAVA_MULT = 25214903917ULL;
constexpr uint64_t JAVA_ADD = 11ULL;
constexpr uint64_t JAVA_MASK = (1ULL << 48) - 1ULL;
constexpr uint64_t INT32_MASK = 0xFFFFFFFFULL;
constexpr uint64_t INT32_SIGN = 0x80000000ULL;
constexpr int CHUNK_SIZE = 16;

constexpr uint32_t SPREAD_LINEAR = GPU_FILTER_SPREAD_LINEAR;
constexpr uint32_t SPREAD_TRIANGULAR = GPU_FILTER_SPREAD_TRIANGULAR;
constexpr uint32_t SPREAD_BURIED_TREASURE = GPU_FILTER_SPREAD_BURIED_TREASURE;
constexpr uint32_t SPREAD_PILLAGER_OUTPOST = GPU_FILTER_SPREAD_PILLAGER_OUTPOST;
constexpr int32_t VILLAGE_SPACING_CHUNKS = 34;
constexpr int32_t VILLAGE_SEPARATION_CHUNKS = 8;
constexpr int32_t VILLAGE_SALT = 10387312;
constexpr int32_t PILLAGER_OUTPOST_EXCLUSION_CHUNK_RANGE = 10;

constexpr int THREADS_PER_BLOCK = 256;
// Each thread processes SEEDS_PER_THREAD seeds in 4-way ILP. Bigger launches
// amortize host-launch overhead and let the GPU run thousands of blocks per SM.
constexpr int SEEDS_PER_THREAD = 4;
constexpr uint64_t MAX_SEEDS_PER_LAUNCH = 64ULL * 1024ULL * 1024ULL;
constexpr uint32_t MAX_ASYNC_SLOTS = 8U;
constexpr int MAX_CONST_REGIONS = 2048;
constexpr uint32_t MAX_QUAD_CHECK_POINTS = 128U;

std::atomic<int> g_last_status{GPU_FILTER_STATUS_OK};

inline int record_status(int status) {
    g_last_status.store(status, std::memory_order_relaxed);
    return status;
}

struct DeviceWorkspace {
    uint64_t *d_out = nullptr;
    uint32_t *d_hit = nullptr;
    RegionTerm *d_regions = nullptr;
    ConstraintDesc *d_constraints = nullptr;
    uint64_t out_capacity = 0ULL;
    uint32_t region_capacity = 0U;
    uint32_t constraint_capacity = 0U;
    uint64_t regions_hash = 0ULL;
    uint32_t regions_count = 0U;
    uint64_t constraints_hash = 0ULL;
    uint32_t constraints_count = 0U;
    cudaStream_t stream = nullptr;
    bool stream_ready = false;
};

inline cudaStream_t ensure_stream(DeviceWorkspace &workspace) {
    if (!workspace.stream_ready) {
        if (cudaStreamCreateWithFlags(&workspace.stream, cudaStreamNonBlocking) == cudaSuccess) {
            workspace.stream_ready = true;
        } else {
            workspace.stream = nullptr;
        }
    }
    return workspace.stream;
}

std::mutex g_workspace_mu;
std::mutex g_sync_api_mu;
std::vector<DeviceWorkspace> g_workspaces;

int gpu_device_count_impl() {
    int count = 0;
    const cudaError_t st = cudaGetDeviceCount(&count);
    return (st == cudaSuccess && count > 0) ? count : 0;
}

DeviceWorkspace &workspace_for_device(int device_index) {
    if (device_index < 0) {
        device_index = 0;
    }
    if (static_cast<size_t>(device_index) >= g_workspaces.size()) {
        g_workspaces.resize(static_cast<size_t>(device_index) + 1U);
    }
    return g_workspaces[static_cast<size_t>(device_index)];
}

__host__ __forceinline__ uint64_t fnv1a64_append(uint64_t h, const void *data, size_t bytes) {
    const uint8_t *p = static_cast<const uint8_t *>(data);
    for (size_t i = 0; i < bytes; ++i) {
        h ^= static_cast<uint64_t>(p[i]);
        h *= 1099511628211ULL;
    }
    return h;
}

__host__ __forceinline__ uint64_t hash_regions(const RegionTerm *regions, uint32_t region_count) {
    uint64_t h = 1469598103934665603ULL;
    h = fnv1a64_append(h, &region_count, sizeof(region_count));
    if (regions != nullptr && region_count > 0U) {
        h = fnv1a64_append(h, regions, static_cast<size_t>(region_count) * sizeof(RegionTerm));
    }
    return h;
}

__host__ __forceinline__ uint64_t hash_constraints(const ConstraintDesc *constraints, uint32_t constraint_count) {
    uint64_t h = 1469598103934665603ULL;
    h = fnv1a64_append(h, &constraint_count, sizeof(constraint_count));
    if (constraints != nullptr && constraint_count > 0U) {
        h = fnv1a64_append(h, constraints, static_cast<size_t>(constraint_count) * sizeof(ConstraintDesc));
    }
    return h;
}

int validate_exact_constraints(
    const std::vector<ConstraintDesc> &constraints,
    uint32_t region_count) {
    for (const ConstraintDesc &c : constraints) {
        if (c.region_start > region_count || c.region_count > region_count - c.region_start) {
            return GPU_FILTER_STATUS_INVALID_ARG;
        }
        const uint32_t min_required = c.min_required == 0U ? 1U : c.min_required;
        if (c.quad_max_span > 0U && min_required > 1U && c.region_count > MAX_QUAD_CHECK_POINTS) {
            return GPU_FILTER_STATUS_QUAD_LIMIT;
        }
    }
    return GPU_FILTER_STATUS_OK;
}

bool ensure_output_capacity(DeviceWorkspace &workspace, uint64_t count) {
    if (workspace.d_out != nullptr && workspace.d_hit != nullptr && workspace.out_capacity >= count) {
        return true;
    }

    uint64_t new_cap = count;
    if (workspace.out_capacity > 0ULL) {
        const uint64_t grown = workspace.out_capacity + workspace.out_capacity / 2ULL;
        if (grown > new_cap) {
            new_cap = grown;
        }
    }
    new_cap = std::max<uint64_t>(1ULL, new_cap);

    uint64_t *new_out = nullptr;
    uint32_t *new_hit = nullptr;
    if (cudaMalloc(&new_out, static_cast<size_t>(new_cap) * sizeof(uint64_t)) != cudaSuccess) {
        return false;
    }
    if (cudaMalloc(&new_hit, sizeof(uint32_t)) != cudaSuccess) {
        cudaFree(new_out);
        return false;
    }

    if (workspace.d_out != nullptr) {
        cudaFree(workspace.d_out);
    }
    if (workspace.d_hit != nullptr) {
        cudaFree(workspace.d_hit);
    }
    workspace.d_out = new_out;
    workspace.d_hit = new_hit;
    workspace.out_capacity = new_cap;
    return true;
}

bool ensure_region_capacity(DeviceWorkspace &workspace, uint32_t region_count) {
    if (region_count == 0U) {
        return true;
    }
    if (workspace.d_regions != nullptr && workspace.region_capacity >= region_count) {
        return true;
    }

    uint32_t new_cap = region_count;
    if (workspace.region_capacity > 0U) {
        const uint32_t grown = workspace.region_capacity + workspace.region_capacity / 2U;
        if (grown > new_cap) {
            new_cap = grown;
        }
    }
    new_cap = std::max<uint32_t>(1U, new_cap);

    RegionTerm *new_regions = nullptr;
    if (cudaMalloc(&new_regions, static_cast<size_t>(new_cap) * sizeof(RegionTerm)) != cudaSuccess) {
        return false;
    }
    if (workspace.d_regions != nullptr) {
        cudaFree(workspace.d_regions);
    }
    workspace.d_regions = new_regions;
    workspace.region_capacity = new_cap;
    workspace.regions_hash = 0ULL;
    workspace.regions_count = 0U;
    return true;
}

bool ensure_constraint_capacity(DeviceWorkspace &workspace, uint32_t constraint_count) {
    if (constraint_count == 0U) {
        return true;
    }
    if (workspace.d_constraints != nullptr && workspace.constraint_capacity >= constraint_count) {
        return true;
    }

    uint32_t new_cap = constraint_count;
    if (workspace.constraint_capacity > 0U) {
        const uint32_t grown = workspace.constraint_capacity + workspace.constraint_capacity / 2U;
        if (grown > new_cap) {
            new_cap = grown;
        }
    }
    new_cap = std::max<uint32_t>(1U, new_cap);

    ConstraintDesc *new_constraints = nullptr;
    if (cudaMalloc(&new_constraints, static_cast<size_t>(new_cap) * sizeof(ConstraintDesc)) != cudaSuccess) {
        return false;
    }

    if (workspace.d_constraints != nullptr) {
        cudaFree(workspace.d_constraints);
    }
    workspace.d_constraints = new_constraints;
    workspace.constraint_capacity = new_cap;
    workspace.constraints_hash = 0ULL;
    workspace.constraints_count = 0U;
    return true;
}

__device__ __forceinline__ bool is_pow2_u32(uint32_t v) {
    return v != 0 && (v & (v - 1U)) == 0U;
}

__device__ __forceinline__ uint64_t lcg_step(uint64_t state) {
    return (state * JAVA_MULT + JAVA_ADD) & JAVA_MASK;
}

__device__ __forceinline__ uint32_t next_int_exact(uint64_t &state, uint32_t bound) {
    state = lcg_step(state);
    if (is_pow2_u32(bound)) {
        return static_cast<uint32_t>((static_cast<uint64_t>(bound) * (state >> 17)) >> 31);
    }

    uint32_t bits = static_cast<uint32_t>(state >> 17);
    uint32_t val = static_cast<uint32_t>(bits % bound);
    while ((bits - val + (bound - 1U)) >= INT32_SIGN) {
        state = lcg_step(state);
        bits = static_cast<uint32_t>(state >> 17);
        val = static_cast<uint32_t>(bits % bound);
    }
    return val;
}

__device__ __forceinline__ bool chunk_frequency_pass(uint64_t seed48, const RegionTerm &term) {
    if (term.spread_type == GPU_FILTER_SPREAD_MINESHAFT) {
        return mineshaft_placement::passes(seed48, term.base_block_x / 16, term.base_block_z / 16);
    }
    uint64_t state = ((seed48 + term.add_term_mod48) ^ JAVA_MULT) & JAVA_MASK;
    state = lcg_step(state);
    const uint32_t bits24 = static_cast<uint32_t>(state >> 24U);
    return bits24 < 167773U;
}

__device__ __forceinline__ int32_t floor_div_i32(int32_t a, int32_t b) {
    int32_t q = a / b;
    const int32_t r = a % b;
    if (r != 0 && ((r > 0) != (b > 0))) {
        --q;
    }
    return q;
}

__device__ __forceinline__ bool pillager_outpost_frequency_pass(uint64_t seed48, int32_t block_x, int32_t block_z) {
    const int32_t chunk_x = floor_div_i32(block_x, CHUNK_SIZE);
    const int32_t chunk_z = floor_div_i32(block_z, CHUNK_SIZE);
    const int32_t cell_x = floor_div_i32(chunk_x, CHUNK_SIZE);
    const int32_t cell_z = floor_div_i32(chunk_z, CHUNK_SIZE);
    const int32_t key = cell_x ^ static_cast<int32_t>(static_cast<uint32_t>(cell_z) << 4U);
    uint64_t state = (seed48 ^ static_cast<uint64_t>(static_cast<int64_t>(key))) & JAVA_MASK;
    state = (state ^ JAVA_MULT) & JAVA_MASK;
    state = lcg_step(state);
    return next_int_exact(state, 5U) == 0U;
}

__device__ __forceinline__ bool village_structure_chunk_in_range(
    uint64_t seed48,
    int32_t source_chunk_x,
    int32_t source_chunk_z,
    int32_t range) {
    const int32_t bound = VILLAGE_SPACING_CHUNKS - VILLAGE_SEPARATION_CHUNKS;
    const int32_t min_chunk_x = source_chunk_x - range;
    const int32_t max_chunk_x = source_chunk_x + range;
    const int32_t min_chunk_z = source_chunk_z - range;
    const int32_t max_chunk_z = source_chunk_z + range;
    const int32_t min_rx = floor_div_i32(min_chunk_x - (bound - 1), VILLAGE_SPACING_CHUNKS);
    const int32_t max_rx = floor_div_i32(max_chunk_x, VILLAGE_SPACING_CHUNKS);
    const int32_t min_rz = floor_div_i32(min_chunk_z - (bound - 1), VILLAGE_SPACING_CHUNKS);
    const int32_t max_rz = floor_div_i32(max_chunk_z, VILLAGE_SPACING_CHUNKS);

    for (int32_t rx = min_rx; rx <= max_rx; ++rx) {
        for (int32_t rz = min_rz; rz <= max_rz; ++rz) {
            const int64_t add_term =
                (static_cast<int64_t>(VILLAGE_SALT) + static_cast<int64_t>(rx) * 341873128712LL +
                 static_cast<int64_t>(rz) * 132897987541LL) &
                static_cast<int64_t>(JAVA_MASK);
            uint64_t state = ((seed48 + static_cast<uint64_t>(add_term)) ^ JAVA_MULT) & JAVA_MASK;
            const uint32_t off_x = next_int_exact(state, static_cast<uint32_t>(bound));
            const uint32_t off_z = next_int_exact(state, static_cast<uint32_t>(bound));
            const int64_t candidate_chunk_x =
                static_cast<int64_t>(rx) * VILLAGE_SPACING_CHUNKS + static_cast<int64_t>(off_x);
            const int64_t candidate_chunk_z =
                static_cast<int64_t>(rz) * VILLAGE_SPACING_CHUNKS + static_cast<int64_t>(off_z);
            if (candidate_chunk_x >= min_chunk_x && candidate_chunk_x <= max_chunk_x &&
                candidate_chunk_z >= min_chunk_z && candidate_chunk_z <= max_chunk_z) {
                return true;
            }
        }
    }
    return false;
}

__device__ __forceinline__ bool pillager_outpost_village_exclusion_pass(
    uint64_t seed48,
    int32_t block_x,
    int32_t block_z) {
    const int32_t chunk_x = floor_div_i32(block_x, CHUNK_SIZE);
    const int32_t chunk_z = floor_div_i32(block_z, CHUNK_SIZE);
    return !village_structure_chunk_in_range(
        seed48,
        chunk_x,
        chunk_z,
        PILLAGER_OUTPOST_EXCLUSION_CHUNK_RANGE);
}

__device__ __forceinline__ bool region_hit_exact(
    const RegionTerm &term,
    uint64_t seed48,
    int32_t anchor_x,
    int32_t anchor_z,
    uint64_t radius_sq,
    int32_t *out_x = nullptr,
    int32_t *out_z = nullptr) {
    if (term.spread_type == SPREAD_BURIED_TREASURE || term.spread_type == GPU_FILTER_SPREAD_MINESHAFT) {
        if (!chunk_frequency_pass(seed48, term)) {
            return false;
        }
        const int64_t bx = static_cast<int64_t>(term.base_block_x);
        const int64_t bz = static_cast<int64_t>(term.base_block_z);
        const int64_t dx = bx - static_cast<int64_t>(anchor_x);
        const int64_t dz = bz - static_cast<int64_t>(anchor_z);
        const uint64_t d2 = static_cast<uint64_t>(dx * dx + dz * dz);
        if (d2 > radius_sq) {
            return false;
        }
        if (out_x != nullptr) {
            *out_x = static_cast<int32_t>(bx);
        }
        if (out_z != nullptr) {
            *out_z = static_cast<int32_t>(bz);
        }
        return true;
    }

    uint64_t state = ((seed48 + term.add_term_mod48) ^ JAVA_MULT) & JAVA_MASK;
    const uint32_t bound = term.bound;
    if (bound == 0U) {
        return false;
    }

    uint32_t off_x = 0U;
    uint32_t off_z = 0U;
    if (term.spread_type == SPREAD_TRIANGULAR) {
        const uint32_t x1 = next_int_exact(state, bound);
        const uint32_t x2 = next_int_exact(state, bound);
        const uint32_t z1 = next_int_exact(state, bound);
        const uint32_t z2 = next_int_exact(state, bound);
        off_x = (x1 + x2) >> 1;
        off_z = (z1 + z2) >> 1;
    } else {
        off_x = next_int_exact(state, bound);
        off_z = next_int_exact(state, bound);
    }

    const int64_t bx = static_cast<int64_t>(term.base_block_x) + static_cast<int64_t>(off_x) * CHUNK_SIZE;
    const int64_t bz = static_cast<int64_t>(term.base_block_z) + static_cast<int64_t>(off_z) * CHUNK_SIZE;
    const int64_t dx = bx - static_cast<int64_t>(anchor_x);
    const int64_t dz = bz - static_cast<int64_t>(anchor_z);
    const uint64_t d2 = static_cast<uint64_t>(dx * dx + dz * dz);
    if (d2 > radius_sq) {
        return false;
    }
    if (term.spread_type == SPREAD_PILLAGER_OUTPOST &&
        !pillager_outpost_frequency_pass(seed48, static_cast<int32_t>(bx), static_cast<int32_t>(bz))) {
        return false;
    }
    if (term.spread_type == SPREAD_PILLAGER_OUTPOST &&
        !pillager_outpost_village_exclusion_pass(seed48, static_cast<int32_t>(bx), static_cast<int32_t>(bz))) {
        return false;
    }
    if (out_x != nullptr) {
        *out_x = static_cast<int32_t>(bx);
    }
    if (out_z != nullptr) {
        *out_z = static_cast<int32_t>(bz);
    }
    return true;
}

__device__ __forceinline__ uint32_t next_int_fast(uint64_t &state, uint32_t bound) {
    state = lcg_step(state);
    if (is_pow2_u32(bound)) {
        return static_cast<uint32_t>((static_cast<uint64_t>(bound) * (state >> 17)) >> 31);
    }
    return static_cast<uint32_t>(state >> 17) % bound;
}

__device__ __forceinline__ bool gate_pass(uint64_t seed48, uint32_t gate_div, uint32_t gate_salt) {
    if (gate_div <= 1U) {
        return true;
    }
    uint32_t shift = (gate_salt >> 24U) & 63U;
    if (is_pow2_u32(gate_div)) {
        const uint64_t mask = static_cast<uint64_t>(gate_div) - 1ULL;
        return ((seed48 >> shift) & mask) == (static_cast<uint64_t>(gate_salt) & mask);
    }
    if (shift > 47U) {
        shift %= 48U;
    }
    return ((seed48 >> shift) % gate_div) == (gate_salt % gate_div);
}

__device__ __forceinline__ bool region_hit(
    const RegionTerm &term,
    uint64_t seed48,
    int32_t anchor_x,
    int32_t anchor_z,
    uint64_t radius_sq,
    int32_t *out_x = nullptr,
    int32_t *out_z = nullptr) {
    if (term.spread_type == SPREAD_BURIED_TREASURE || term.spread_type == GPU_FILTER_SPREAD_MINESHAFT) {
        if (!chunk_frequency_pass(seed48, term)) {
            return false;
        }
        const int64_t bx = static_cast<int64_t>(term.base_block_x);
        const int64_t bz = static_cast<int64_t>(term.base_block_z);
        const int64_t dx = bx - static_cast<int64_t>(anchor_x);
        const int64_t dz = bz - static_cast<int64_t>(anchor_z);
        const uint64_t d2 = static_cast<uint64_t>(dx * dx + dz * dz);
        if (d2 > radius_sq) {
            return false;
        }
        if (out_x != nullptr) {
            *out_x = static_cast<int32_t>(bx);
        }
        if (out_z != nullptr) {
            *out_z = static_cast<int32_t>(bz);
        }
        return true;
    }

    uint64_t state = ((seed48 + term.add_term_mod48) ^ JAVA_MULT) & JAVA_MASK;
    const bool use_fast = term.use_fast_next_int != 0U;
    const uint32_t bound = term.bound;
    if (bound == 0U) {
        return false;
    }

    uint32_t off_x = 0U;
    uint32_t off_z = 0U;
    if (term.spread_type == SPREAD_TRIANGULAR) {
        const uint32_t x1 = use_fast ? next_int_fast(state, bound) : next_int_exact(state, bound);
        const uint32_t x2 = use_fast ? next_int_fast(state, bound) : next_int_exact(state, bound);
        const uint32_t z1 = use_fast ? next_int_fast(state, bound) : next_int_exact(state, bound);
        const uint32_t z2 = use_fast ? next_int_fast(state, bound) : next_int_exact(state, bound);
        off_x = (x1 + x2) >> 1;
        off_z = (z1 + z2) >> 1;
    } else {
        off_x = use_fast ? next_int_fast(state, bound) : next_int_exact(state, bound);
        off_z = use_fast ? next_int_fast(state, bound) : next_int_exact(state, bound);
    }

    const int64_t bx = static_cast<int64_t>(term.base_block_x) + static_cast<int64_t>(off_x) * CHUNK_SIZE;
    const int64_t bz = static_cast<int64_t>(term.base_block_z) + static_cast<int64_t>(off_z) * CHUNK_SIZE;
    const int64_t dx = bx - static_cast<int64_t>(anchor_x);
    const int64_t dz = bz - static_cast<int64_t>(anchor_z);
    const uint64_t d2 = static_cast<uint64_t>(dx * dx + dz * dz);
    if (d2 > radius_sq) {
        return false;
    }
    if (term.spread_type == SPREAD_PILLAGER_OUTPOST &&
        !pillager_outpost_frequency_pass(seed48, static_cast<int32_t>(bx), static_cast<int32_t>(bz))) {
        return false;
    }
    if (term.spread_type == SPREAD_PILLAGER_OUTPOST &&
        !pillager_outpost_village_exclusion_pass(seed48, static_cast<int32_t>(bx), static_cast<int32_t>(bz))) {
        return false;
    }
    if (out_x != nullptr) {
        *out_x = static_cast<int32_t>(bx);
    }
    if (out_z != nullptr) {
        *out_z = static_cast<int32_t>(bz);
    }
    return true;
}

__device__ __forceinline__ bool has_compact_group_within_span(
    const int32_t *xs,
    const int32_t *zs,
    uint32_t count,
    uint32_t min_required,
    uint32_t max_span) {
    if (count < min_required) {
        return false;
    }
    if (min_required <= 1U || max_span == 0U) {
        return true;
    }

    const int64_t span = static_cast<int64_t>(max_span);
    for (uint32_t xi = 0; xi < count; ++xi) {
        const int64_t min_x = static_cast<int64_t>(xs[xi]);
        const int64_t max_x = min_x + span;
        for (uint32_t zi = 0; zi < count; ++zi) {
            const int64_t min_z = static_cast<int64_t>(zs[zi]);
            const int64_t max_z = min_z + span;
            uint32_t inside = 0U;
            for (uint32_t k = 0; k < count; ++k) {
                const int64_t x = static_cast<int64_t>(xs[k]);
                const int64_t z = static_cast<int64_t>(zs[k]);
                if (x < min_x || x > max_x || z < min_z || z > max_z) {
                    continue;
                }
                ++inside;
                if (inside >= min_required) {
                    return true;
                }
            }
        }
    }
    return false;
}

// ---------------------------------------------------------------------------
// 4-way ILP helpers. Each thread runs N independent LCG state chains so that
// the GPU's pipelined integer multiply (~10-20 cycle latency on Ampere/Ada)
// is kept full. The per-chain dependency is unchanged — output is identical
// to the scalar path.
// ---------------------------------------------------------------------------

template<int N>
__device__ __forceinline__ void lcg_step_n(uint64_t (&state)[N]) {
    #pragma unroll
    for (int i = 0; i < N; ++i) {
        state[i] = (state[i] * JAVA_MULT + JAVA_ADD) & JAVA_MASK;
    }
}

template<int N>
__device__ __forceinline__ void next_int_exact_n(
    uint64_t (&state)[N], uint32_t bound, bool pow2, uint32_t (&out)[N]) {
    lcg_step_n<N>(state);
    if (pow2) {
        #pragma unroll
        for (int i = 0; i < N; ++i) {
            out[i] = static_cast<uint32_t>((static_cast<uint64_t>(bound) * (state[i] >> 17)) >> 31);
        }
    } else {
        #pragma unroll
        for (int i = 0; i < N; ++i) {
            uint32_t bits = static_cast<uint32_t>(state[i] >> 17);
            uint32_t val = bits % bound;
            // Java nextInt rejection. For typical small bounds the rejection
            // probability is on the order of 2^-26 so this loop almost never
            // iterates and the compiler keeps the four chains pipelined.
            while ((bits - val + (bound - 1U)) >= INT32_SIGN) {
                state[i] = (state[i] * JAVA_MULT + JAVA_ADD) & JAVA_MASK;
                bits = static_cast<uint32_t>(state[i] >> 17);
                val = bits % bound;
            }
            out[i] = val;
        }
    }
}

template<int N, uint32_t BOUND>
__device__ __forceinline__ void next_int_exact_bound_n(
    uint64_t (&state)[N], uint32_t (&out)[N]) {
    static_assert(BOUND > 0U, "Java nextInt bound must be positive");
    lcg_step_n<N>(state);
    if constexpr ((BOUND & (BOUND - 1U)) == 0U) {
        #pragma unroll
        for (int i = 0; i < N; ++i) {
            out[i] = static_cast<uint32_t>((static_cast<uint64_t>(BOUND) * (state[i] >> 17)) >> 31);
        }
    } else {
        #pragma unroll
        for (int i = 0; i < N; ++i) {
            uint32_t bits = static_cast<uint32_t>(state[i] >> 17);
            uint32_t val = bits % BOUND;
            while ((bits - val + (BOUND - 1U)) >= INT32_SIGN) {
                state[i] = (state[i] * JAVA_MULT + JAVA_ADD) & JAVA_MASK;
                bits = static_cast<uint32_t>(state[i] >> 17);
                val = bits % BOUND;
            }
            out[i] = val;
        }
    }
}

template<int N, uint32_t BOUND>
__device__ __forceinline__ void region_offsets_bound_n(
    const RegionTerm &term,
    const uint64_t (&seed48)[N],
    uint32_t (&off_x)[N],
    uint32_t (&off_z)[N]) {
    const uint64_t add = term.add_term_mod48;
    uint64_t state[N];
    #pragma unroll
    for (int i = 0; i < N; ++i) {
        state[i] = ((seed48[i] + add) ^ JAVA_MULT) & JAVA_MASK;
    }

    if (term.spread_type == SPREAD_TRIANGULAR) {
        uint32_t x1[N], x2[N], z1[N], z2[N];
        next_int_exact_bound_n<N, BOUND>(state, x1);
        next_int_exact_bound_n<N, BOUND>(state, x2);
        next_int_exact_bound_n<N, BOUND>(state, z1);
        next_int_exact_bound_n<N, BOUND>(state, z2);
        #pragma unroll
        for (int i = 0; i < N; ++i) {
            off_x[i] = (x1[i] + x2[i]) >> 1;
            off_z[i] = (z1[i] + z2[i]) >> 1;
        }
    } else {
        next_int_exact_bound_n<N, BOUND>(state, off_x);
        next_int_exact_bound_n<N, BOUND>(state, off_z);
    }
}

template<int N>
__device__ __forceinline__ bool try_region_offsets_common_bound_n(
    const RegionTerm &term,
    const uint64_t (&seed48)[N],
    uint32_t (&off_x)[N],
    uint32_t (&off_z)[N]) {
    switch (term.bound) {
    case 1U:  region_offsets_bound_n<N, 1U>(term, seed48, off_x, off_z); return true;
    case 8U:  region_offsets_bound_n<N, 8U>(term, seed48, off_x, off_z); return true;
    case 9U:  region_offsets_bound_n<N, 9U>(term, seed48, off_x, off_z); return true;
    case 10U: region_offsets_bound_n<N, 10U>(term, seed48, off_x, off_z); return true;
    case 12U: region_offsets_bound_n<N, 12U>(term, seed48, off_x, off_z); return true;
    case 16U: region_offsets_bound_n<N, 16U>(term, seed48, off_x, off_z); return true;
    case 20U: region_offsets_bound_n<N, 20U>(term, seed48, off_x, off_z); return true;
    case 22U: region_offsets_bound_n<N, 22U>(term, seed48, off_x, off_z); return true;
    case 23U: region_offsets_bound_n<N, 23U>(term, seed48, off_x, off_z); return true;
    case 24U: region_offsets_bound_n<N, 24U>(term, seed48, off_x, off_z); return true;
    case 25U: region_offsets_bound_n<N, 25U>(term, seed48, off_x, off_z); return true;
    case 26U: region_offsets_bound_n<N, 26U>(term, seed48, off_x, off_z); return true;
    case 27U: region_offsets_bound_n<N, 27U>(term, seed48, off_x, off_z); return true;
    case 28U: region_offsets_bound_n<N, 28U>(term, seed48, off_x, off_z); return true;
    case 30U: region_offsets_bound_n<N, 30U>(term, seed48, off_x, off_z); return true;
    case 32U: region_offsets_bound_n<N, 32U>(term, seed48, off_x, off_z); return true;
    case 40U: region_offsets_bound_n<N, 40U>(term, seed48, off_x, off_z); return true;
    case 48U: region_offsets_bound_n<N, 48U>(term, seed48, off_x, off_z); return true;
    case 60U: region_offsets_bound_n<N, 60U>(term, seed48, off_x, off_z); return true;
    default:
        return false;
    }
}

template<int N>
__device__ __forceinline__ void region_offsets_n(
    const RegionTerm &term,
    const uint64_t (&seed48)[N],
    uint32_t (&off_x)[N],
    uint32_t (&off_z)[N]) {
    const uint32_t bound = term.bound;
    if (try_region_offsets_common_bound_n<N>(term, seed48, off_x, off_z)) {
        return;
    }
    const bool pow2 = is_pow2_u32(bound);
    const uint64_t add = term.add_term_mod48;

    uint64_t state[N];
    #pragma unroll
    for (int i = 0; i < N; ++i) {
        state[i] = ((seed48[i] + add) ^ JAVA_MULT) & JAVA_MASK;
    }

    if (term.spread_type == SPREAD_TRIANGULAR) {
        uint32_t x1[N], x2[N], z1[N], z2[N];
        next_int_exact_n<N>(state, bound, pow2, x1);
        next_int_exact_n<N>(state, bound, pow2, x2);
        next_int_exact_n<N>(state, bound, pow2, z1);
        next_int_exact_n<N>(state, bound, pow2, z2);
        #pragma unroll
        for (int i = 0; i < N; ++i) {
            off_x[i] = (x1[i] + x2[i]) >> 1;
            off_z[i] = (z1[i] + z2[i]) >> 1;
        }
    } else {
        next_int_exact_n<N>(state, bound, pow2, off_x);
        next_int_exact_n<N>(state, bound, pow2, off_z);
    }
}

template<int N>
__device__ __forceinline__ void region_hit_n(
    const RegionTerm &term,
    const uint64_t (&seed48)[N],
    int32_t anchor_x,
    int32_t anchor_z,
    uint64_t radius_sq,
    bool (&hit)[N]) {
    if (term.spread_type == SPREAD_BURIED_TREASURE || term.spread_type == GPU_FILTER_SPREAD_MINESHAFT) {
        const int64_t bx = static_cast<int64_t>(term.base_block_x);
        const int64_t bz = static_cast<int64_t>(term.base_block_z);
        const int64_t dx = bx - static_cast<int64_t>(anchor_x);
        const int64_t dz = bz - static_cast<int64_t>(anchor_z);
        const uint64_t d2 = static_cast<uint64_t>(dx * dx + dz * dz);
        const bool in_radius = d2 <= radius_sq;
        #pragma unroll
        for (int i = 0; i < N; ++i) {
            hit[i] = in_radius && chunk_frequency_pass(seed48[i], term);
        }
        return;
    }

    if (term.bound == 0U) {
        #pragma unroll
        for (int i = 0; i < N; ++i) {
            hit[i] = false;
        }
        return;
    }
    uint32_t off_x[N], off_z[N];
    region_offsets_n<N>(term, seed48, off_x, off_z);
    #pragma unroll
    for (int i = 0; i < N; ++i) {
        const int64_t bx = static_cast<int64_t>(term.base_block_x) + static_cast<int64_t>(off_x[i]) * CHUNK_SIZE;
        const int64_t bz = static_cast<int64_t>(term.base_block_z) + static_cast<int64_t>(off_z[i]) * CHUNK_SIZE;
        const int64_t dx = bx - static_cast<int64_t>(anchor_x);
        const int64_t dz = bz - static_cast<int64_t>(anchor_z);
        const uint64_t d2 = static_cast<uint64_t>(dx * dx + dz * dz);
        bool ok = d2 <= radius_sq;
        if (ok && term.spread_type == SPREAD_PILLAGER_OUTPOST) {
            ok = pillager_outpost_frequency_pass(seed48[i], static_cast<int32_t>(bx), static_cast<int32_t>(bz)) &&
                 pillager_outpost_village_exclusion_pass(seed48[i], static_cast<int32_t>(bx), static_cast<int32_t>(bz));
        }
        hit[i] = ok;
    }
}

template<int N>
__device__ __forceinline__ void region_hit_n_with_pos(
    const RegionTerm &term,
    const uint64_t (&seed48)[N],
    int32_t anchor_x,
    int32_t anchor_z,
    uint64_t radius_sq,
    bool (&hit)[N],
    int32_t (&out_x)[N],
    int32_t (&out_z)[N]) {
    if (term.spread_type == SPREAD_BURIED_TREASURE || term.spread_type == GPU_FILTER_SPREAD_MINESHAFT) {
        const int64_t bx = static_cast<int64_t>(term.base_block_x);
        const int64_t bz = static_cast<int64_t>(term.base_block_z);
        const int64_t dx = bx - static_cast<int64_t>(anchor_x);
        const int64_t dz = bz - static_cast<int64_t>(anchor_z);
        const uint64_t d2 = static_cast<uint64_t>(dx * dx + dz * dz);
        const bool in_radius = d2 <= radius_sq;
        #pragma unroll
        for (int i = 0; i < N; ++i) {
            hit[i] = in_radius && chunk_frequency_pass(seed48[i], term);
            out_x[i] = static_cast<int32_t>(bx);
            out_z[i] = static_cast<int32_t>(bz);
        }
        return;
    }

    if (term.bound == 0U) {
        #pragma unroll
        for (int i = 0; i < N; ++i) {
            hit[i] = false;
        }
        return;
    }
    uint32_t off_x[N], off_z[N];
    region_offsets_n<N>(term, seed48, off_x, off_z);
    #pragma unroll
    for (int i = 0; i < N; ++i) {
        const int64_t bx = static_cast<int64_t>(term.base_block_x) + static_cast<int64_t>(off_x[i]) * CHUNK_SIZE;
        const int64_t bz = static_cast<int64_t>(term.base_block_z) + static_cast<int64_t>(off_z[i]) * CHUNK_SIZE;
        const int64_t dx = bx - static_cast<int64_t>(anchor_x);
        const int64_t dz = bz - static_cast<int64_t>(anchor_z);
        const uint64_t d2 = static_cast<uint64_t>(dx * dx + dz * dz);
        bool ok = d2 <= radius_sq;
        if (ok && term.spread_type == SPREAD_PILLAGER_OUTPOST) {
            ok = pillager_outpost_frequency_pass(seed48[i], static_cast<int32_t>(bx), static_cast<int32_t>(bz)) &&
                 pillager_outpost_village_exclusion_pass(seed48[i], static_cast<int32_t>(bx), static_cast<int32_t>(bz));
        }
        hit[i] = ok;
        out_x[i] = static_cast<int32_t>(bx);
        out_z[i] = static_cast<int32_t>(bz);
    }
}

template<int N>
__device__ __forceinline__ void gate_pass_n(
    const uint64_t (&seed48)[N], uint32_t gate_div, uint32_t gate_salt, bool (&pass)[N]) {
    if (gate_div <= 1U) {
        #pragma unroll
        for (int i = 0; i < N; ++i) pass[i] = true;
        return;
    }
    const bool pow2 = is_pow2_u32(gate_div);
    uint32_t shift = (gate_salt >> 24U) & 63U;
    uint64_t mask = static_cast<uint64_t>(gate_div) - 1ULL;
    uint64_t target = static_cast<uint64_t>(gate_salt) & mask;
    if (!pow2) {
        if (shift > 47U) {
            shift %= 48U;
        }
        target = gate_salt % gate_div;
    }
    #pragma unroll
    for (int i = 0; i < N; ++i) {
        const uint64_t shifted = seed48[i] >> shift;
        pass[i] = pow2 ? ((shifted & mask) == target) : ((shifted % gate_div) == target);
    }
}

template<int N>
__device__ __forceinline__ void emit_hits_n(
    const bool (&hit)[N],
    const uint64_t (&seed48)[N],
    uint64_t *out,
    uint32_t *hit_count,
    uint64_t out_capacity) {
    uint32_t mask = 0U;
    #pragma unroll
    for (int i = 0; i < N; ++i) {
        if (hit[i]) mask |= (1U << i);
    }
    if (mask == 0U) return;
    const uint32_t popcnt = __popc(mask);
    const uint32_t base = atomicAdd(hit_count, popcnt);
    uint32_t slot = 0U;
    #pragma unroll
    for (int i = 0; i < N; ++i) {
        if (hit[i]) {
            const uint64_t pos = static_cast<uint64_t>(base) + static_cast<uint64_t>(slot);
            if (pos < out_capacity) {
                out[pos] = seed48[i];
            }
            ++slot;
        }
    }
}

// ---------------------------------------------------------------------------
// ILP-4 kernels. Each thread covers SEEDS_PER_THREAD consecutive seeds.
// ---------------------------------------------------------------------------

struct FixedLinearTarget {
    uint64_t add_term;
    uint32_t bound;
    uint32_t x;
    uint32_t z;
};

static bool axis_within_radius(int64_t delta, uint64_t radius_sq) {
    const uint64_t distance = static_cast<uint64_t>(delta < 0 ? -delta : delta);
    return distance <= UINT32_MAX && distance * distance <= radius_sq;
}

static bool unique_axis_offset(int32_t base, int32_t anchor, uint32_t bound, uint64_t radius_sq, uint32_t &offset) {
    const int64_t distance = static_cast<int64_t>(anchor) - base;
    const int64_t last_delta = distance - static_cast<int64_t>(bound - 1U) * CHUNK_SIZE;
    // Keep the general kernel's signed squared-distance calculation in range.
    if (distance > INT32_MAX || last_delta < -static_cast<int64_t>(INT32_MAX)) {
        return false;
    }
    const uint64_t nearest = distance < 0 ? 0ULL : static_cast<uint64_t>(distance + CHUNK_SIZE / 2) / CHUNK_SIZE;
    offset = static_cast<uint32_t>(std::min<uint64_t>(nearest, bound - 1U));
    const int64_t delta = distance - static_cast<int64_t>(offset) * CHUNK_SIZE;
    return axis_within_radius(delta, radius_sq) &&
           !(offset > 0U && axis_within_radius(delta + CHUNK_SIZE, radius_sq)) &&
           !(offset + 1U < bound && axis_within_radius(delta - CHUNK_SIZE, radius_sq));
}

static FixedLinearTarget fixed_linear_target(const RegionTerm *regions, const ConstraintDesc &constraint) {
    if (constraint.region_count != 1U || constraint.gate_div > 1U) {
        return {};
    }
    const RegionTerm &region = regions[constraint.region_start];
    if (region.spread_type != SPREAD_LINEAR || region.bound == 0U) {
        return {};
    }
    uint32_t x = 0U, z = 0U;
    if (!unique_axis_offset(region.base_block_x, constraint.anchor_x, region.bound, constraint.radius_sq, x) ||
        !unique_axis_offset(region.base_block_z, constraint.anchor_z, region.bound, constraint.radius_sq, z)) {
        return {};
    }
    const int64_t dx = static_cast<int64_t>(constraint.anchor_x) - region.base_block_x - static_cast<int64_t>(x) * CHUNK_SIZE;
    const int64_t dz = static_cast<int64_t>(constraint.anchor_z) - region.base_block_z - static_cast<int64_t>(z) * CHUNK_SIZE;
    const uint64_t dx_sq = static_cast<uint64_t>(dx) * static_cast<uint64_t>(dx);
    const uint64_t dz_sq = static_cast<uint64_t>(dz) * static_cast<uint64_t>(dz);
    if (dz_sq > constraint.radius_sq - dx_sq) {
        return {};
    }
    return {region.add_term_mod48, region.bound, x, z};
}

template<uint32_t Bound>
__device__ __forceinline__ uint32_t next_fixed_coordinate(uint64_t &state, uint32_t runtime_bound) {
    if constexpr (Bound == 0U) {
        return next_int_exact(state, runtime_bound);
    } else {
        state = lcg_step(state);
        if constexpr ((Bound & (Bound - 1U)) == 0U) {
            return static_cast<uint32_t>((Bound * (state >> 17U)) >> 31U);
        } else {
            uint32_t bits = static_cast<uint32_t>(state >> 17U);
            constexpr uint32_t limit = (0x80000000U / Bound) * Bound;
            while (bits >= limit) {
                state = lcg_step(state);
                bits = static_cast<uint32_t>(state >> 17U);
            }
            return bits % Bound;
        }
    }
}

template<uint32_t Bound>
__global__ void filter_fixed_linear(
    uint64_t start_seed, uint64_t count, FixedLinearTarget target, uint64_t *out, uint32_t *hits, uint64_t capacity) {
    constexpr int N = SEEDS_PER_THREAD;
    const uint64_t first = (static_cast<uint64_t>(blockIdx.x) * blockDim.x + threadIdx.x) * N;
    uint64_t seeds[N];
    bool passed[N];
    #pragma unroll
    for (int i = 0; i < N; ++i) {
        const uint64_t index = first + i;
        seeds[i] = (start_seed + index) & JAVA_MASK;
        uint64_t state = ((seeds[i] + target.add_term) ^ JAVA_MULT) & JAVA_MASK;
        passed[i] = index < count && next_fixed_coordinate<Bound>(state, target.bound) == target.x &&
            next_fixed_coordinate<Bound>(state, target.bound) == target.z;
    }
    emit_hits_n<N>(passed, seeds, out, hits, capacity);
}

// Aligned blocks of (seed + salt) remain blocks after Java's initial XOR.
// For their 64 initial states S + i the first two draws are affine:
// R_j(S+i) = R_j(S) + i * MULT^j (mod 2^48). After dropping 17 bits,
// the possible differences are floor(delta / 2^17) + carry - wrap * 2^31.
// These masks overapproximate the two carries and wraps independently.
// A cleared bit proves impossibility, a set bit still needs exact replay.
template<uint32_t Bound>
struct LinearSkipMasks {
    static_assert(Bound == 25 || Bound == 26);
    static constexpr unsigned bin_bits = 10;
    static constexpr unsigned shift = 48 - bin_bits;
    static constexpr unsigned bins = 1U << bin_bits;
    uint64_t x[8][Bound]{}, z[8][Bound]{};
    uint64_t retry_x[bins]{}, retry_z[bins]{};

    constexpr LinearSkipMasks() {
        for (unsigned i = 0; i < 64; ++i) {
            const uint64_t bit = 1ULL << ((i ^ JAVA_MULT) & 63U);
            uint64_t delta = i;
            for (unsigned axis = 0; axis < 2; ++axis) {
                delta = (delta * JAVA_MULT) & JAVA_MASK;
                for (unsigned carry = 0; carry <= 1; ++carry) {
                    const uint64_t diff = (delta >> 17) + carry;
                    auto *mask = axis ? z[0] : x[0];
                    mask[diff % Bound] |= bit;
                    mask[(diff + Bound - (0x80000000U % Bound)) % Bound] |= bit;
                }
                // nextInt rejects the final 2^31 % Bound raw values.
                // The translated interval is shorter than one bin, so its
                // two endpoints cover every possible retry, including wrap.
                auto *retry = axis ? retry_z : retry_x;
                const uint64_t end = JAVA_MASK - delta;
                const uint64_t begin = (end + 1 - ((0x80000000ULL % Bound) << 17)) & JAVA_MASK;
                retry[begin >> shift] |= bit;
                retry[end >> shift] |= bit;
            }
        }
        for (unsigned width = 1; width < 8; ++width) {
            for (unsigned b = 0; b < Bound; ++b) {
                x[width][b] = x[width-1][b] | x[0][(b+width) % Bound];
                z[width][b] = z[width-1][b] | z[0][(b+width) % Bound];
            }
        }
    }
};

template<uint32_t Bound>
__device__ LinearSkipMasks<Bound> skip_masks{};

// A single-region constraint bounds each draw to a contiguous interval.
// Choose the smallest rectangle as the driver, then replay its exact disk
// and intersect the other placement predicates on the surviving seeds.
struct LinearWindow {
    uint64_t salt = 0, radius_sq = 0;
    int32_t dx = 0, dz = 0;
    uint32_t bound = 0, x = 0, z = 0, nx = 0, nz = 0, index = 0;
};

struct SkipPlan {
    LinearWindow driver{}, other{};
};

static SkipPlan select_window(const RegionTerm *regions, const std::vector<ConstraintDesc> &constraints) {
    LinearWindow best{}, other{};
    if (std::getenv("HELIXSEED_DISABLE_SKIP")) return {};
    for (uint32_t i = 0; i < constraints.size(); ++i) {
        const auto &c = constraints[i];
        if (c.gate_div > 1 || c.min_required > 1 || c.quad_max_span || !c.region_count) return {};
        if (c.region_count != 1) continue;
        const auto &r = regions[c.region_start];
        if (r.spread_type != SPREAD_LINEAR || (r.bound != 25 && r.bound != 26)) continue;
        const int64_t dx = static_cast<int64_t>(r.base_block_x) - c.anchor_x;
        const int64_t dz = static_cast<int64_t>(r.base_block_z) - c.anchor_z;
        if (dx < -4096 || dx > 4096 || dz < -4096 || dz > 4096) continue;
        LinearWindow w{r.add_term_mod48, c.radius_sq, static_cast<int32_t>(dx), static_cast<int32_t>(dz), r.bound};
        w.index = i;
        for (uint32_t k = 0; k < r.bound; ++k) {
            if (axis_within_radius(dx + k * CHUNK_SIZE, c.radius_sq)) {
                if (!w.nx) w.x = k;
                ++w.nx;
            }
            if (axis_within_radius(dz + k * CHUNK_SIZE, c.radius_sq)) {
                if (!w.nz) w.z = k;
                ++w.nz;
            }
        }
        if (!w.nx || !w.nz || w.nx > 8 || w.nz > 8) continue;
        if (!best.bound || w.nx * w.nz < best.nx * best.nz) {
            other = best;
            best = w;
        } else {
            other = w;
        }
    }
    if (constraints.size() == 2 && other.bound && other.bound != best.bound) {
        if (best.bound == 26) std::swap(best, other);
        return {best, other};
    }
    return {best, {}};
}

// Mask bits are ordered by salted seed (undo the low six XOR bits at
// compile time). Two different salts can then be aligned by a shift.
template<uint32_t Bound>
__device__ __forceinline__ uint64_t window_mask(uint64_t aligned, const LinearWindow &w) {
    const uint64_t base = (aligned ^ JAVA_MULT) & (JAVA_MASK & ~63ULL);
    const uint64_t rx = lcg_step(base);
    const uint64_t rz = lcg_step(rx);
    const auto &m = skip_masks<Bound>;
    const uint32_t ix = (w.x + Bound - (static_cast<uint32_t>(rx >> 17) % Bound)) % Bound;
    const uint32_t iz = (w.z + Bound - (static_cast<uint32_t>(rz >> 17) % Bound)) % Bound;
    return (m.x[w.nx - 1][ix] & m.z[w.nz - 1][iz]) | m.retry_x[rx >> m.shift] | m.retry_z[rz >> m.shift];
}

template<uint32_t Bound>
__device__ __forceinline__ bool in_disk(uint64_t seed, const LinearWindow &w) {
    uint64_t state = ((seed + w.salt) ^ JAVA_MULT) & JAVA_MASK;
    const int dx = w.dx + CHUNK_SIZE * static_cast<int>(next_fixed_coordinate<Bound>(state, Bound));
    const int dz = w.dz + CHUNK_SIZE * static_cast<int>(next_fixed_coordinate<Bound>(state, Bound));
    return static_cast<uint64_t>(dx * dx + dz * dz) <= w.radius_sq;
}

template<uint32_t Bound>
__global__ void skip_fixed_linear(
    uint64_t start, uint64_t count, FixedLinearTarget target, uint64_t *out, uint32_t *hits, uint64_t capacity) {
    const uint64_t group = (static_cast<uint64_t>(blockIdx.x) * blockDim.x + threadIdx.x) << 6;
    const uint64_t salted = start + target.add_term;
    if (group >= count + (salted & 63ULL)) return;
    const uint64_t aligned = (salted & ~63ULL) + group;
    const LinearWindow w{target.add_term, 0, 0, 0, Bound, target.x, target.z, 1, 1};
    uint64_t candidates = window_mask<Bound>(aligned, w);
    while (candidates) {
        const unsigned offset = __ffsll(candidates) - 1;
        candidates &= candidates - 1;
        const uint64_t seed = (aligned + offset - target.add_term) & JAVA_MASK;
        uint64_t state = ((aligned + offset) ^ JAVA_MULT) & JAVA_MASK;
        if (((seed - start) & JAVA_MASK) >= count) continue;
        if (next_fixed_coordinate<Bound>(state, Bound) != target.x ||
            next_fixed_coordinate<Bound>(state, Bound) != target.z) continue;
        const uint32_t slot = atomicAdd(hits, 1U);
        if (slot < capacity) out[slot] = seed;
    }
}

__global__ void skip_pair(uint64_t start, uint64_t count, LinearWindow a, LinearWindow b,
                          uint64_t *out, uint32_t *hits, uint64_t capacity) {
    const uint64_t group = (static_cast<uint64_t>(blockIdx.x) * blockDim.x + threadIdx.x) << 6;
    const uint64_t salted = start + a.salt;
    if (group >= count + (salted & 63ULL)) return;
    const uint64_t aligned = (salted & ~63ULL) + group;
    const uint64_t seed_base = aligned - a.salt;
    const uint64_t other = seed_base + b.salt;
    const unsigned shift = other & 63U;
    uint64_t second = window_mask<26>(other, b) >> shift;
    if (shift) second |= window_mask<26>(other + 64, b) << (64 - shift);
    uint64_t candidates = window_mask<25>(aligned, a) & second;
    while (candidates) {
        const unsigned offset = __ffsll(candidates) - 1;
        candidates &= candidates - 1;
        const uint64_t seed = (seed_base + offset) & JAVA_MASK;
        if (((seed - start) & JAVA_MASK) >= count || !in_disk<25>(seed, a) || !in_disk<26>(seed, b)) continue;
        const uint32_t slot = atomicAdd(hits, 1U);
        if (slot < capacity) out[slot] = seed;
    }
}

template<uint32_t Bound>
__global__ void skip_window(
    uint64_t start, uint64_t count, LinearWindow w, const RegionTerm *regions,
    const ConstraintDesc *constraints, uint32_t n, uint64_t *out, uint32_t *hits, uint64_t capacity) {
    const uint64_t group = (static_cast<uint64_t>(blockIdx.x) * blockDim.x + threadIdx.x) << 6;
    const uint64_t salted = start + w.salt;
    if (group >= count + (salted & 63ULL)) return;
    const uint64_t aligned = (salted & ~63ULL) + group;
    uint64_t candidates = window_mask<Bound>(aligned, w);
    while (candidates) {
        const unsigned offset = __ffsll(candidates) - 1;
        candidates &= candidates - 1;
        const uint64_t seed = (aligned + offset - w.salt) & JAVA_MASK;
        if (((seed - start) & JAVA_MASK) >= count || !in_disk<Bound>(seed, w)) continue;
        bool pass = true;
        for (uint32_t j = 0; j < n && pass; ++j) {
            if (j == w.index) continue;
            const auto &c = constraints[j];
            pass = false;
            for (uint32_t k = 0; k < c.region_count; ++k) {
                if (region_hit_exact(regions[c.region_start + k], seed, c.anchor_x, c.anchor_z, c.radius_sq)) {
                    pass = true;
                    break;
                }
            }
        }
        if (!pass) continue;
        const uint32_t slot = atomicAdd(hits, 1U);
        if (slot < capacity) out[slot] = seed;
    }
}

static void launch_window(cudaStream_t stream, uint64_t start, uint64_t count, SkipPlan plan,
    const RegionTerm *regions, const ConstraintDesc *constraints, uint32_t n,
    uint64_t *out, uint32_t *hits, uint64_t capacity) {
    const auto &w = plan.driver;
    const uint32_t groups = static_cast<uint32_t>((count + ((start + w.salt) & 63ULL) + 63) / 64);
    const uint32_t blocks = (groups + THREADS_PER_BLOCK - 1) / THREADS_PER_BLOCK;
    if (plan.other.bound)
        skip_pair<<<blocks, THREADS_PER_BLOCK, 0, stream>>>(start, count, w, plan.other, out, hits, capacity);
    else if (w.bound == 25)
        skip_window<25><<<blocks, THREADS_PER_BLOCK, 0, stream>>>(start, count, w, regions, constraints, n, out, hits, capacity);
    else
        skip_window<26><<<blocks, THREADS_PER_BLOCK, 0, stream>>>(start, count, w, regions, constraints, n, out, hits, capacity);
}

static void launch_fixed_linear(
    uint32_t blocks, cudaStream_t stream, uint64_t start, uint64_t count,
    FixedLinearTarget target, uint64_t *out, uint32_t *hits, uint64_t capacity) {
    const uint32_t groups = static_cast<uint32_t>((count + ((start + target.add_term) & 63ULL) + 63) / 64);
    const uint32_t skip_blocks = (groups + THREADS_PER_BLOCK - 1) / THREADS_PER_BLOCK;
    const bool skip = count >= 65536 && !std::getenv("HELIXSEED_DISABLE_SKIP");
    switch (target.bound) {
    case 25U: // Ruined portals
        if (skip) skip_fixed_linear<25U><<<skip_blocks, THREADS_PER_BLOCK, 0, stream>>>(start, count, target, out, hits, capacity);
        else filter_fixed_linear<25U><<<blocks, THREADS_PER_BLOCK, 0, stream>>>(start, count, target, out, hits, capacity);
        break;
    case 26U: // Villages
        if (skip) skip_fixed_linear<26U><<<skip_blocks, THREADS_PER_BLOCK, 0, stream>>>(start, count, target, out, hits, capacity);
        else filter_fixed_linear<26U><<<blocks, THREADS_PER_BLOCK, 0, stream>>>(start, count, target, out, hits, capacity);
        break;
    default:
        filter_fixed_linear<0U><<<blocks, THREADS_PER_BLOCK, 0, stream>>>(start, count, target, out, hits, capacity);
        break;
    }
}

__global__ void filter_one_min1_kernel_x4(
    uint64_t start_seed,
    uint64_t count,
    const RegionTerm * __restrict__ regions,
    uint64_t radius_sq,
    int32_t anchor_x,
    int32_t anchor_z,
    uint32_t gate_div,
    uint32_t gate_salt,
    uint32_t region_start,
    uint32_t region_count,
    uint64_t *out,
    uint32_t *hit_count,
    uint64_t out_capacity) {
    constexpr int N = SEEDS_PER_THREAD;
    const uint64_t tid = static_cast<uint64_t>(blockIdx.x) * blockDim.x + threadIdx.x;
    const uint64_t base_idx = tid * static_cast<uint64_t>(N);
    if (base_idx >= count) return;

    uint64_t seed48[N];
    bool active[N];
    #pragma unroll
    for (int i = 0; i < N; ++i) {
        const uint64_t idx = base_idx + static_cast<uint64_t>(i);
        active[i] = (idx < count);
        seed48[i] = (start_seed + idx) & JAVA_MASK;
    }

    bool gate[N];
    gate_pass_n<N>(seed48, gate_div, gate_salt, gate);
    bool any_active = false;
    #pragma unroll
    for (int i = 0; i < N; ++i) {
        active[i] = active[i] && gate[i];
        any_active = any_active || active[i];
    }
    if (!any_active) return;

    bool any_hit[N];
    #pragma unroll
    for (int i = 0; i < N; ++i) any_hit[i] = false;

    const uint32_t end = region_start + region_count;
    for (uint32_t ri = region_start; ri < end; ++ri) {
        const RegionTerm term = regions[ri];
        bool hit[N];
        region_hit_n<N>(term, seed48, anchor_x, anchor_z, radius_sq, hit);
        bool any_unfound = false;
        #pragma unroll
        for (int i = 0; i < N; ++i) {
            any_hit[i] = any_hit[i] || (hit[i] && active[i]);
            any_unfound = any_unfound || (active[i] && !any_hit[i]);
        }
        if (!any_unfound) break;
    }

    #pragma unroll
    for (int i = 0; i < N; ++i) {
        any_hit[i] = any_hit[i] && active[i];
    }
    emit_hits_n<N>(any_hit, seed48, out, hit_count, out_capacity);
}

__global__ void filter_single_kernel_x4(
    uint64_t start_seed,
    uint64_t count,
    const RegionTerm * __restrict__ regions,
    uint64_t radius_sq,
    uint32_t gate_div,
    uint32_t gate_salt,
    uint64_t *out,
    uint32_t *hit_count,
    uint32_t region_count) {
    constexpr int N = SEEDS_PER_THREAD;
    const uint64_t tid = static_cast<uint64_t>(blockIdx.x) * blockDim.x + threadIdx.x;
    const uint64_t base_idx = tid * static_cast<uint64_t>(N);
    if (base_idx >= count) return;

    uint64_t seed48[N];
    bool active[N];
    #pragma unroll
    for (int i = 0; i < N; ++i) {
        const uint64_t idx = base_idx + static_cast<uint64_t>(i);
        active[i] = (idx < count);
        seed48[i] = (start_seed + idx) & JAVA_MASK;
    }

    bool gate[N];
    gate_pass_n<N>(seed48, gate_div, gate_salt, gate);
    bool any_hit[N];
    #pragma unroll
    for (int i = 0; i < N; ++i) {
        any_hit[i] = false;
        active[i] = active[i] && gate[i];
    }

    for (uint32_t ri = 0; ri < region_count; ++ri) {
        const RegionTerm term = regions[ri];
        bool hit[N];
        region_hit_n<N>(term, seed48, 0, 0, radius_sq, hit);
        #pragma unroll
        for (int i = 0; i < N; ++i) {
            any_hit[i] = any_hit[i] || (hit[i] && active[i]);
        }
    }
    emit_hits_n<N>(any_hit, seed48, out, hit_count, count);
}

__device__ __forceinline__ bool has_compact_group_within_span_local(
    const int32_t *xs,
    const int32_t *zs,
    uint32_t n,
    uint32_t min_required,
    uint32_t max_span) {
    if (n < min_required) return false;
    if (min_required <= 1U || max_span == 0U) return true;
    const int64_t span = static_cast<int64_t>(max_span);
    for (uint32_t xi = 0; xi < n; ++xi) {
        const int64_t min_x = static_cast<int64_t>(xs[xi]);
        const int64_t max_x = min_x + span;
        for (uint32_t zi = 0; zi < n; ++zi) {
            const int64_t min_z = static_cast<int64_t>(zs[zi]);
            const int64_t max_z = min_z + span;
            uint32_t inside = 0U;
            for (uint32_t k = 0; k < n; ++k) {
                const int64_t x = static_cast<int64_t>(xs[k]);
                const int64_t z = static_cast<int64_t>(zs[k]);
                if (x < min_x || x > max_x || z < min_z || z > max_z) continue;
                if (++inside >= min_required) return true;
            }
        }
    }
    return false;
}

__global__ void filter_multi_exact_kernel_x4(
    uint64_t start_seed,
    uint64_t count,
    const RegionTerm * __restrict__ regions,
    uint64_t *out,
    uint32_t *hit_count,
    uint64_t out_capacity,
    uint32_t constraint_count,
    const ConstraintDesc * __restrict__ constraints_global) {
    constexpr int N = SEEDS_PER_THREAD;
    const uint64_t tid = static_cast<uint64_t>(blockIdx.x) * blockDim.x + threadIdx.x;
    const uint64_t base_idx = tid * static_cast<uint64_t>(N);
    if (base_idx >= count) return;

    uint64_t seed48[N];
    bool alive[N];
    #pragma unroll
    for (int i = 0; i < N; ++i) {
        const uint64_t idx = base_idx + static_cast<uint64_t>(i);
        alive[i] = (idx < count);
        seed48[i] = (start_seed + idx) & JAVA_MASK;
    }

    for (uint32_t ci = 0; ci < constraint_count; ++ci) {
        const ConstraintDesc c = constraints_global[ci];
        if (c.gate_div <= 1U) {
            continue;
        }
        bool gate[N];
        gate_pass_n<N>(seed48, c.gate_div, c.gate_salt, gate);
        bool gate_any_alive = false;
        #pragma unroll
        for (int i = 0; i < N; ++i) {
            alive[i] = alive[i] && gate[i];
            gate_any_alive = gate_any_alive || alive[i];
        }
        if (!gate_any_alive) return;
    }

    for (uint32_t ci = 0; ci < constraint_count; ++ci) {
        const ConstraintDesc c = constraints_global[ci];
        if (c.is_gate_only != 0U || c.region_count == 0U) continue;

        const uint32_t min_required = c.min_required == 0U ? 1U : c.min_required;
        const uint32_t end = c.region_start + c.region_count;

        // Fast path: min_required==1, no quad-span, no triangular constraints
        // are enforced here. Stop scanning per-lane as soon as a hit lands.
        if (min_required == 1U && c.quad_max_span == 0U) {
            bool found[N];
            #pragma unroll
            for (int i = 0; i < N; ++i) found[i] = false;
            for (uint32_t ri = c.region_start; ri < end; ++ri) {
                const RegionTerm term = regions[ri];
                bool hit[N];
                region_hit_n<N>(term, seed48, c.anchor_x, c.anchor_z, c.radius_sq, hit);
                #pragma unroll
                for (int i = 0; i < N; ++i) {
                    found[i] = found[i] || (hit[i] && alive[i]);
                }
                bool any_unfound = false;
                #pragma unroll
                for (int i = 0; i < N; ++i) {
                    if (alive[i] && !found[i]) any_unfound = true;
                }
                if (!any_unfound) break;
            }
            #pragma unroll
            for (int i = 0; i < N; ++i) {
                alive[i] = alive[i] && found[i];
            }
            bool any_alive = false;
            #pragma unroll
            for (int i = 0; i < N; ++i) any_alive = any_alive || alive[i];
            if (!any_alive) return;
            continue;
        }

        // Quad / span path: keep matched coords per lane to evaluate compact
        // group test after region sweep. Falls back to per-lane scalar to keep
        // register pressure manageable.
        if (c.quad_max_span > 0U && min_required > 1U && c.region_count <= MAX_QUAD_CHECK_POINTS) {
            #pragma unroll
            for (int i = 0; i < N; ++i) {
                if (!alive[i]) continue;
                int32_t mx[MAX_QUAD_CHECK_POINTS];
                int32_t mz[MAX_QUAD_CHECK_POINTS];
                uint32_t matched = 0U;
                bool fail = false;
                for (uint32_t ri = c.region_start; ri < end; ++ri) {
                    int32_t bx = 0, bz = 0;
                    if (region_hit_exact(regions[ri], seed48[i], c.anchor_x, c.anchor_z, c.radius_sq, &bx, &bz)) {
                        if (matched < MAX_QUAD_CHECK_POINTS) {
                            mx[matched] = bx;
                            mz[matched] = bz;
                        }
                        ++matched;
                    }
                    const uint32_t remaining = end - (ri + 1U);
                    if (matched + remaining < min_required) { fail = true; break; }
                }
                if (fail || matched < min_required ||
                    !has_compact_group_within_span_local(mx, mz, matched, min_required, c.quad_max_span)) {
                    alive[i] = false;
                }
            }
            bool any_alive = false;
            #pragma unroll
            for (int i = 0; i < N; ++i) any_alive = any_alive || alive[i];
            if (!any_alive) return;
            continue;
        }

        // Generic min_required>1, no span: count hits per lane.
        uint32_t matched[N];
        #pragma unroll
        for (int i = 0; i < N; ++i) matched[i] = 0U;
        for (uint32_t ri = c.region_start; ri < end; ++ri) {
            const RegionTerm term = regions[ri];
            bool hit[N];
            region_hit_n<N>(term, seed48, c.anchor_x, c.anchor_z, c.radius_sq, hit);
            #pragma unroll
            for (int i = 0; i < N; ++i) {
                if (hit[i]) ++matched[i];
            }
            const uint32_t remaining = end - (ri + 1U);
            bool any_can_pass = false;
            #pragma unroll
            for (int i = 0; i < N; ++i) {
                if (alive[i] && (matched[i] + remaining >= min_required)) any_can_pass = true;
            }
            if (!any_can_pass) {
                #pragma unroll
                for (int i = 0; i < N; ++i) alive[i] = false;
                return;
            }
        }
        #pragma unroll
        for (int i = 0; i < N; ++i) {
            alive[i] = alive[i] && (matched[i] >= min_required);
        }
        bool any_alive = false;
        #pragma unroll
        for (int i = 0; i < N; ++i) any_alive = any_alive || alive[i];
        if (!any_alive) return;
    }

    emit_hits_n<N>(alive, seed48, out, hit_count, out_capacity);
}

__global__ void filter_single_kernel(
    uint64_t start_seed,
    uint64_t count,
    const RegionTerm * __restrict__ regions,
    uint64_t radius_sq,
    uint32_t gate_div,
    uint32_t gate_salt,
    uint64_t *out,
    uint32_t *hit_count,
    uint32_t region_count) {
    const uint64_t idx = static_cast<uint64_t>(blockIdx.x) * blockDim.x + threadIdx.x;
    if (idx >= count) {
        return;
    }

    const uint64_t seed = start_seed + idx;
    const uint64_t seed48 = seed & JAVA_MASK;
    if (!gate_pass(seed48, gate_div, gate_salt)) {
        return;
    }

    bool found = false;
    for (uint32_t i = 0; i < region_count; ++i) {
        if (region_hit(regions[i], seed48, 0, 0, radius_sq)) {
            found = true;
            break;
        }
    }
    if (!found) {
        return;
    }

    const uint32_t pos = atomicAdd(hit_count, 1U);
    if (pos < count) {
        out[pos] = seed48;
    }
}

__global__ void filter_multi_exact_kernel(
    uint64_t start_seed,
    uint64_t count,
    const RegionTerm * __restrict__ regions,
    const ConstraintDesc *constraints,
    uint64_t *out,
    uint32_t *hit_count,
    uint32_t constraint_count) {
    const uint64_t idx = static_cast<uint64_t>(blockIdx.x) * blockDim.x + threadIdx.x;
    if (idx >= count) {
        return;
    }

    const uint64_t seed = start_seed + idx;
    const uint64_t seed48 = seed & JAVA_MASK;

    for (uint32_t ci = 0; ci < constraint_count; ++ci) {
        const ConstraintDesc c = constraints[ci];
        if (c.gate_div > 1U && !gate_pass(seed48, c.gate_div, c.gate_salt)) {
            return;
        }
    }

    for (uint32_t ci = 0; ci < constraint_count; ++ci) {
        const ConstraintDesc c = constraints[ci];
        // Exact Stage A consumes structure-only constraints. Legacy surrogate
        // entries are skipped so older callers remain compatible while the
        // compiled plan migrates to exact low-48 descriptors.
        if (c.is_gate_only != 0U || c.region_count == 0U) {
            continue;
        }
        const uint32_t min_required = c.min_required == 0U ? 1U : c.min_required;
        uint32_t matched_count = 0U;
        const uint32_t end = c.region_start + c.region_count;
        if (min_required == 1U && c.quad_max_span == 0U) {
            bool matched = false;
            for (uint32_t ri = c.region_start; ri < end; ++ri) {
                if (region_hit_exact(regions[ri], seed48, c.anchor_x, c.anchor_z, c.radius_sq)) {
                    matched = true;
                    break;
                }
            }
            if (!matched) {
                return;
            }
            continue;
        }
        if (c.quad_max_span > 0U && min_required > 1U && c.region_count <= MAX_QUAD_CHECK_POINTS) {
            int32_t matched_x[MAX_QUAD_CHECK_POINTS];
            int32_t matched_z[MAX_QUAD_CHECK_POINTS];
            for (uint32_t ri = c.region_start; ri < end; ++ri) {
                int32_t bx = 0;
                int32_t bz = 0;
                const bool hit = region_hit_exact(regions[ri], seed48, c.anchor_x, c.anchor_z, c.radius_sq, &bx, &bz);
                if (hit) {
                    if (matched_count < MAX_QUAD_CHECK_POINTS) {
                        matched_x[matched_count] = bx;
                        matched_z[matched_count] = bz;
                    }
                }
                matched_count += hit ? 1U : 0U;
                const uint32_t remaining_regions = end - (ri + 1U);
                if (matched_count + remaining_regions < min_required) {
                    return;
                }
            }
            if (matched_count < min_required) {
                return;
            }
            if (!has_compact_group_within_span(
                    matched_x,
                    matched_z,
                    matched_count,
                    min_required,
                    c.quad_max_span)) {
                return;
            }
            continue;
        }
        for (uint32_t ri = c.region_start; ri < end; ++ri) {
            const bool hit = region_hit_exact(regions[ri], seed48, c.anchor_x, c.anchor_z, c.radius_sq);
            matched_count += hit ? 1U : 0U;
            if (matched_count >= min_required) {
                break;
            }
            const uint32_t remaining_regions = end - (ri + 1U);
            if (matched_count + remaining_regions < min_required) {
                return;
            }
        }
        if (matched_count < min_required) {
            return;
        }
    }

    const uint32_t pos = atomicAdd(hit_count, 1U);
    if (pos < count) {
        out[pos] = seed48;
    }
}

__global__ void filter_one_min1_kernel(
    uint64_t start_seed,
    uint64_t count,
    const RegionTerm * __restrict__ regions,
    uint64_t radius_sq,
    int32_t anchor_x,
    int32_t anchor_z,
    uint32_t region_start,
    uint32_t region_count,
    uint64_t *out,
    uint32_t *hit_count) {
    const uint64_t idx = static_cast<uint64_t>(blockIdx.x) * blockDim.x + threadIdx.x;
    if (idx >= count) {
        return;
    }

    const uint64_t seed48 = (start_seed + idx) & JAVA_MASK;
    const uint32_t end = region_start + region_count;
    for (uint32_t ri = region_start; ri < end; ++ri) {
        if (region_hit_exact(regions[ri], seed48, anchor_x, anchor_z, radius_sq)) {
            const uint32_t pos = atomicAdd(hit_count, 1U);
            if (pos < count) {
                out[pos] = seed48;
            }
            return;
        }
    }
}

// ============================================================================
// Patch 1: double-buffered async Stage A pipeline.
//
// Each GPU device gets an AsyncDeviceState with independently owned slot
// resources. The host may submit later batches while collecting earlier slots.
// Submit issues all CUDA work asynchronously
// (memsets, kernels, D2H memcpys via pinned host buffers, event records) and
// returns immediately. Collect blocks on the slot's events, then conditionally
// copies the per-device output into the caller's buffer.
//
// Every slot owns immutable device copies of its plan. This allows different
// plans to be in flight concurrently and makes descriptor upload ordering local
// to the same stream that launches the consuming kernel.
// ============================================================================

struct AsyncSlotResources {
    cudaStream_t stream = nullptr;
    bool stream_ready = false;
    cudaEvent_t kernel_start = nullptr;
    cudaEvent_t kernel_end = nullptr;
    cudaEvent_t transfer_end = nullptr;
    bool events_ready = false;
    uint64_t *d_out = nullptr;
    uint32_t *d_hit = nullptr;
    RegionTerm *d_regions = nullptr;
    ConstraintDesc *d_constraints = nullptr;
    uint64_t d_out_capacity = 0ULL;
    uint32_t region_capacity = 0U;
    uint32_t constraint_capacity = 0U;
    uint64_t regions_hash = 0ULL;
    uint32_t regions_count = 0U;
    uint64_t constraints_hash = 0ULL;
    uint32_t constraints_count = 0U;
    uint64_t *pinned_out = nullptr;
    uint64_t pinned_capacity = 0ULL;
    uint32_t *pinned_hit = nullptr;
};

struct AsyncDeviceState {
    AsyncSlotResources slots[MAX_ASYNC_SLOTS];
};

std::mutex g_async_state_mu;
std::vector<AsyncDeviceState> g_async_device_states;

bool ensure_async_device_state_count(uint32_t device_count) {
    std::lock_guard<std::mutex> lock(g_async_state_mu);
    try {
        if (g_async_device_states.size() < static_cast<size_t>(device_count)) {
            g_async_device_states.resize(static_cast<size_t>(device_count));
        }
    } catch (const std::bad_alloc &) {
        return false;
    }
    return true;
}

bool ensure_async_slot_resources(AsyncSlotResources &slot, uint64_t needed_out_capacity) {
    if (!slot.stream_ready) {
        if (cudaStreamCreateWithFlags(&slot.stream, cudaStreamNonBlocking) != cudaSuccess) {
            return false;
        }
        slot.stream_ready = true;
    }
    if (!slot.events_ready) {
        if (cudaEventCreateWithFlags(&slot.kernel_start, cudaEventDefault) != cudaSuccess) {
            return false;
        }
        if (cudaEventCreateWithFlags(&slot.kernel_end, cudaEventDefault) != cudaSuccess) {
            return false;
        }
        if (cudaEventCreateWithFlags(&slot.transfer_end, cudaEventDefault) != cudaSuccess) {
            return false;
        }
        slot.events_ready = true;
    }
    if (slot.d_hit == nullptr) {
        if (cudaMalloc(reinterpret_cast<void **>(&slot.d_hit), sizeof(uint32_t)) != cudaSuccess) {
            return false;
        }
    }
    if (slot.d_out == nullptr || slot.d_out_capacity < needed_out_capacity) {
        const uint64_t old_cap = slot.d_out_capacity;
        if (slot.d_out != nullptr) {
            cudaFree(slot.d_out);
            slot.d_out = nullptr;
            slot.d_out_capacity = 0ULL;
        }
        uint64_t new_cap = needed_out_capacity;
        if (old_cap > 0ULL) {
            const uint64_t grown = old_cap + old_cap / 2ULL;
            if (grown > new_cap) {
                new_cap = grown;
            }
        }
        new_cap = std::max<uint64_t>(1ULL, new_cap);
        if (cudaMalloc(
                reinterpret_cast<void **>(&slot.d_out),
                static_cast<size_t>(new_cap) * sizeof(uint64_t)) != cudaSuccess) {
            return false;
        }
        slot.d_out_capacity = new_cap;
    }
    if (slot.pinned_out == nullptr || slot.pinned_capacity < needed_out_capacity) {
        const uint64_t old_cap = slot.pinned_capacity;
        if (slot.pinned_out != nullptr) {
            cudaFreeHost(slot.pinned_out);
            slot.pinned_out = nullptr;
            slot.pinned_capacity = 0ULL;
        }
        uint64_t new_cap = needed_out_capacity;
        if (old_cap > 0ULL) {
            const uint64_t grown = old_cap + old_cap / 2ULL;
            if (grown > new_cap) {
                new_cap = grown;
            }
        }
        new_cap = std::max<uint64_t>(1ULL, new_cap);
        if (cudaMallocHost(
                reinterpret_cast<void **>(&slot.pinned_out),
                static_cast<size_t>(new_cap) * sizeof(uint64_t)) != cudaSuccess) {
            return false;
        }
        slot.pinned_capacity = new_cap;
    }
    if (slot.pinned_hit == nullptr) {
        if (cudaMallocHost(
                reinterpret_cast<void **>(&slot.pinned_hit),
                sizeof(uint32_t)) != cudaSuccess) {
            return false;
        }
    }
    return true;
}

void release_async_slot_resources(AsyncSlotResources &slot) {
    if (slot.stream_ready && slot.stream != nullptr) {
        cudaStreamSynchronize(slot.stream);
    }
    if (slot.d_out != nullptr) {
        cudaFree(slot.d_out);
    }
    if (slot.d_hit != nullptr) {
        cudaFree(slot.d_hit);
    }
    if (slot.d_regions != nullptr) {
        cudaFree(slot.d_regions);
    }
    if (slot.d_constraints != nullptr) {
        cudaFree(slot.d_constraints);
    }
    if (slot.pinned_out != nullptr) {
        cudaFreeHost(slot.pinned_out);
    }
    if (slot.pinned_hit != nullptr) {
        cudaFreeHost(slot.pinned_hit);
    }
    if (slot.events_ready) {
        if (slot.kernel_start != nullptr) {
            cudaEventDestroy(slot.kernel_start);
        }
        if (slot.kernel_end != nullptr) {
            cudaEventDestroy(slot.kernel_end);
        }
        if (slot.transfer_end != nullptr) {
            cudaEventDestroy(slot.transfer_end);
        }
    }
    if (slot.stream_ready && slot.stream != nullptr) {
        cudaStreamDestroy(slot.stream);
    }
    slot = AsyncSlotResources{};
}

bool ensure_async_region_capacity(AsyncSlotResources &slot, uint32_t region_count) {
    if (region_count == 0U) {
        return true;
    }
    if (slot.d_regions != nullptr && slot.region_capacity >= region_count) {
        return true;
    }
    uint32_t new_cap = region_count;
    if (slot.region_capacity > 0U) {
        const uint32_t grown = slot.region_capacity + slot.region_capacity / 2U;
        if (grown > new_cap) {
            new_cap = grown;
        }
    }
    new_cap = std::max<uint32_t>(1U, new_cap);
    RegionTerm *new_regions = nullptr;
    if (cudaMalloc(
            reinterpret_cast<void **>(&new_regions),
            static_cast<size_t>(new_cap) * sizeof(RegionTerm)) != cudaSuccess) {
        return false;
    }
    if (slot.d_regions != nullptr) {
        cudaFree(slot.d_regions);
    }
    slot.d_regions = new_regions;
    slot.region_capacity = new_cap;
    slot.regions_hash = 0ULL;
    slot.regions_count = 0U;
    return true;
}

bool ensure_async_constraint_capacity(AsyncSlotResources &slot, uint32_t constraint_count) {
    if (constraint_count == 0U) {
        return true;
    }
    if (slot.d_constraints != nullptr && slot.constraint_capacity >= constraint_count) {
        return true;
    }
    uint32_t new_cap = constraint_count;
    if (slot.constraint_capacity > 0U) {
        const uint32_t grown = slot.constraint_capacity + slot.constraint_capacity / 2U;
        if (grown > new_cap) {
            new_cap = grown;
        }
    }
    new_cap = std::max<uint32_t>(1U, new_cap);
    ConstraintDesc *new_constraints = nullptr;
    if (cudaMalloc(
            reinterpret_cast<void **>(&new_constraints),
            static_cast<size_t>(new_cap) * sizeof(ConstraintDesc)) != cudaSuccess) {
        return false;
    }
    if (slot.d_constraints != nullptr) {
        cudaFree(slot.d_constraints);
    }
    slot.d_constraints = new_constraints;
    slot.constraint_capacity = new_cap;
    slot.constraints_hash = 0ULL;
    slot.constraints_count = 0U;
    return true;
}

struct PerDeviceJob {
    int device_index = -1;
    uint64_t device_start = 0ULL;
    uint64_t device_count_seeds = 0ULL;
    uint64_t output_capacity = 0ULL;
};

struct AsyncSlotState {
    std::atomic<bool> in_flight{false};
    int status = GPU_FILTER_STATUS_OK;
    uint64_t submitted_count = 0ULL;
    bool nothing_to_filter = false;
    uint64_t passthrough_start = 0ULL;
    uint64_t passthrough_count = 0ULL;
    uint64_t output_capacity = 0ULL;
    bool use_single_min1_kernel = false;
    uint32_t exact_constraint_count = 0U;
    std::vector<RegionTerm> exact_regions;
    std::vector<ConstraintDesc> exact_constraints;
    std::vector<PerDeviceJob> jobs;
};

AsyncSlotState g_async_slots[MAX_ASYNC_SLOTS];

int abort_async_submit(uint32_t slot_id, AsyncSlotState &slot, int status) {
    slot.status = status;
    for (const PerDeviceJob &job : slot.jobs) {
        if (cudaSetDevice(job.device_index) != cudaSuccess) {
            continue;
        }
        AsyncDeviceState &state = g_async_device_states[static_cast<size_t>(job.device_index)];
        AsyncSlotResources &res = state.slots[slot_id];
        if (res.stream_ready) {
            cudaStreamSynchronize(res.stream);
        }
    }
    slot.jobs.clear();
    slot.exact_regions.clear();
    slot.exact_constraints.clear();
    slot.in_flight.store(false);
    return record_status(status);
}

}  // namespace

static_assert(sizeof(RegionTerm) == 32U, "RegionTerm ABI changed");
static_assert(sizeof(ConstraintDesc) == 48U, "ConstraintDesc ABI changed");
static_assert(offsetof(ConstraintDesc, radius_sq) == 8U, "ConstraintDesc ABI changed");

extern "C" GPU_FILTER_API uint32_t gpu_filter_abi_version(void) {
    return GPU_FILTER_ABI_VERSION;
}

extern "C" GPU_FILTER_API uint64_t gpu_filter_capabilities(void) {
    return GPU_FILTER_CAP_CHECKED_MULTI |
           GPU_FILTER_CAP_ASYNC_MULTI |
           GPU_FILTER_CAP_IMMUTABLE_ASYNC_PLANS |
           GPU_FILTER_CAP_QUAD_LIMIT_STATUS |
           GPU_FILTER_CAP_LAST_STATUS |
           GPU_FILTER_CAP_LEGACY_ERROR_PASSTHROUGH;
}

extern "C" GPU_FILTER_API int gpu_filter_last_status(void) {
    return g_last_status.load(std::memory_order_relaxed);
}

extern "C" int gpu_is_available_impl(void) {
    return gpu_device_count_impl() > 0 ? 1 : 0;
}

extern "C" uint64_t gpu_total_mem_impl(void) {
    const int count = gpu_device_count_impl();
    uint64_t total = 0ULL;
    for (int device_index = 0; device_index < count; ++device_index) {
        cudaDeviceProp prop{};
        if (cudaGetDeviceProperties(&prop, device_index) != cudaSuccess) {
            continue;
        }
        total += static_cast<uint64_t>(prop.totalGlobalMem);
    }
    return total;
}

extern "C" void gpu_filter_impl(
    uint64_t start_seed,
    uint64_t count,
    RegionTerm *regions,
    int region_count,
    uint64_t radius_sq,
    uint32_t gate_div,
    uint32_t gate_salt,
    uint64_t *output_buffer,
    uint32_t *hit_count) {
    std::lock_guard<std::mutex> api_lock(g_sync_api_mu);
    if (hit_count == nullptr) {
        record_status(GPU_FILTER_STATUS_INVALID_ARG);
        return;
    }
    *hit_count = 0U;
    if (count == 0ULL || output_buffer == nullptr || regions == nullptr || region_count <= 0) {
        record_status(GPU_FILTER_STATUS_INVALID_ARG);
        return;
    }
    if (gpu_is_available_impl() != 1) {
        record_status(GPU_FILTER_STATUS_NO_DEVICE);
        return;
    }
    if (region_count > MAX_CONST_REGIONS) {
        record_status(GPU_FILTER_STATUS_REGION_LIMIT);
        return;
    }
    const uint32_t u_region_count = static_cast<uint32_t>(region_count);
    const uint64_t region_hash = hash_regions(regions, u_region_count);
    const int device_count = gpu_device_count_impl();
    if (device_count <= 0) {
        record_status(GPU_FILTER_STATUS_NO_DEVICE);
        return;
    }
    {
        std::lock_guard<std::mutex> lock(g_workspace_mu);
        if (g_workspaces.size() < static_cast<size_t>(device_count)) {
            g_workspaces.resize(static_cast<size_t>(device_count));
        }
    }

    struct WorkerResult {
        uint32_t hit_count = 0U;
        std::vector<uint64_t> hits;
    };

    std::vector<WorkerResult> results(static_cast<size_t>(device_count));
    std::vector<int> worker_status(static_cast<size_t>(device_count), GPU_FILTER_STATUS_OK);
    std::vector<std::thread> workers;
    workers.reserve(static_cast<size_t>(device_count));
    const uint64_t base_chunk = count / static_cast<uint64_t>(device_count);
    const uint64_t extra = count % static_cast<uint64_t>(device_count);
    uint64_t offset = 0ULL;

    for (int device_index = 0; device_index < device_count; ++device_index) {
        const uint64_t device_count_seeds =
            base_chunk + (static_cast<uint64_t>(device_index) < extra ? 1ULL : 0ULL);
        const uint64_t device_start_seed = start_seed + offset;
        offset += device_count_seeds;
        if (device_count_seeds == 0ULL) {
            continue;
        }

        workers.emplace_back([&, device_index, device_count_seeds, device_start_seed, region_hash, u_region_count, regions]() {
            if (cudaSetDevice(device_index) != cudaSuccess) {
                worker_status[static_cast<size_t>(device_index)] = GPU_FILTER_STATUS_DEVICE_SETUP;
                return;
            }
            DeviceWorkspace &workspace = workspace_for_device(device_index);
            if (!ensure_output_capacity(workspace, device_count_seeds) ||
                !ensure_region_capacity(workspace, u_region_count)) {
                worker_status[static_cast<size_t>(device_index)] = GPU_FILTER_STATUS_ALLOC;
                return;
            }
            cudaStream_t stream = ensure_stream(workspace);
            if (workspace.regions_hash != region_hash || workspace.regions_count != u_region_count) {
                if (cudaMemcpyAsync(
                        workspace.d_regions,
                        regions,
                        static_cast<size_t>(u_region_count) * sizeof(RegionTerm),
                        cudaMemcpyHostToDevice,
                        stream) != cudaSuccess) {
                    worker_status[static_cast<size_t>(device_index)] = GPU_FILTER_STATUS_COPY;
                    return;
                }
                workspace.regions_hash = region_hash;
                workspace.regions_count = u_region_count;
            }
            if (cudaMemsetAsync(workspace.d_hit, 0, sizeof(uint32_t), stream) != cudaSuccess) {
                worker_status[static_cast<size_t>(device_index)] = GPU_FILTER_STATUS_COPY;
                return;
            }

            // Detect whether all regions request the exact path. When they do,
            // we can use the higher-throughput ILP-4 kernel safely. Otherwise
            // we fall back to the legacy single-seed kernel so the
            // use_fast_next_int hint keeps its historical semantics.
            bool all_exact = true;
            for (uint32_t i = 0; i < u_region_count; ++i) {
                if (regions[i].use_fast_next_int != 0U) { all_exact = false; break; }
            }

            uint64_t processed = 0ULL;
            while (processed < device_count_seeds) {
                const uint64_t batch = (device_count_seeds - processed > MAX_SEEDS_PER_LAUNCH)
                    ? MAX_SEEDS_PER_LAUNCH
                    : (device_count_seeds - processed);
                if (all_exact) {
                    const uint64_t threads_needed = (batch + SEEDS_PER_THREAD - 1ULL) / SEEDS_PER_THREAD;
                    const uint32_t blocks = static_cast<uint32_t>((threads_needed + THREADS_PER_BLOCK - 1ULL) / THREADS_PER_BLOCK);
                    filter_single_kernel_x4<<<blocks, THREADS_PER_BLOCK, 0, stream>>>(
                        device_start_seed + processed,
                        batch,
                        workspace.d_regions,
                        radius_sq,
                        gate_div,
                        gate_salt,
                        workspace.d_out,
                        workspace.d_hit,
                        u_region_count);
                } else {
                    const uint32_t blocks = static_cast<uint32_t>((batch + THREADS_PER_BLOCK - 1ULL) / THREADS_PER_BLOCK);
                    filter_single_kernel<<<blocks, THREADS_PER_BLOCK, 0, stream>>>(
                        device_start_seed + processed,
                        batch,
                        workspace.d_regions,
                        radius_sq,
                        gate_div,
                        gate_salt,
                        workspace.d_out,
                        workspace.d_hit,
                        u_region_count);
                }
                if (cudaGetLastError() != cudaSuccess) {
                    worker_status[static_cast<size_t>(device_index)] = GPU_FILTER_STATUS_LAUNCH;
                    return;
                }
                processed += batch;
            }

            uint32_t host_hits = 0U;
            if (cudaStreamSynchronize(stream) != cudaSuccess) {
                worker_status[static_cast<size_t>(device_index)] = GPU_FILTER_STATUS_LAUNCH;
                return;
            }
            if (cudaMemcpy(&host_hits, workspace.d_hit, sizeof(uint32_t), cudaMemcpyDeviceToHost) != cudaSuccess) {
                worker_status[static_cast<size_t>(device_index)] = GPU_FILTER_STATUS_COPY;
                return;
            }
            if (host_hits > device_count_seeds) {
                host_hits = static_cast<uint32_t>(device_count_seeds);
            }
            WorkerResult &result = results[static_cast<size_t>(device_index)];
            result.hit_count = host_hits;
            if (host_hits > 0U) {
                result.hits.resize(host_hits);
                if (cudaMemcpy(
                        result.hits.data(),
                        workspace.d_out,
                        static_cast<size_t>(host_hits) * sizeof(uint64_t),
                        cudaMemcpyDeviceToHost) != cudaSuccess) {
                    worker_status[static_cast<size_t>(device_index)] = GPU_FILTER_STATUS_COPY;
                    result.hits.clear();
                    result.hit_count = 0U;
                }
            }
        });
    }

    for (std::thread &worker : workers) {
        worker.join();
    }

    for (int status : worker_status) {
        if (status != GPU_FILTER_STATUS_OK) {
            record_status(status);
            return;
        }
    }

    uint32_t merged_hits = 0U;
    for (const WorkerResult &result : results) {
        if (result.hit_count == 0U) {
            continue;
        }
        std::copy(result.hits.begin(), result.hits.end(), output_buffer + merged_hits);
        merged_hits += result.hit_count;
    }
    *hit_count = merged_hits;
    record_status(GPU_FILTER_STATUS_OK);
}

extern "C" int gpu_filter_multi_checked_impl(
    uint64_t start_seed,
    uint64_t count,
    RegionTerm *regions,
    uint32_t region_count,
    ConstraintDesc *constraints,
    uint32_t constraint_count,
    uint64_t *output_buffer,
    uint32_t *hit_count) {
    std::lock_guard<std::mutex> api_lock(g_sync_api_mu);
    if (hit_count == nullptr) {
        return record_status(GPU_FILTER_STATUS_INVALID_ARG);
    }
    *hit_count = 0U;
    if (count == 0ULL || count > static_cast<uint64_t>(UINT32_MAX) ||
        output_buffer == nullptr || constraints == nullptr || constraint_count == 0U) {
        return record_status(GPU_FILTER_STATUS_INVALID_ARG);
    }
    if (gpu_is_available_impl() != 1) {
        return record_status(GPU_FILTER_STATUS_NO_DEVICE);
    }
    if (region_count > static_cast<uint32_t>(MAX_CONST_REGIONS)) {
        return record_status(GPU_FILTER_STATUS_REGION_LIMIT);
    }
    const uint64_t region_hash = hash_regions(regions, region_count);
    std::vector<ConstraintDesc> exact_constraints;
    try {
        exact_constraints.reserve(constraint_count);
        for (uint32_t i = 0; i < constraint_count; ++i) {
            const ConstraintDesc c = constraints[i];
            if (c.is_gate_only != 0U || c.region_count == 0U) {
                continue;
            }
            exact_constraints.push_back(c);
        }
    } catch (const std::bad_alloc &) {
        return record_status(GPU_FILTER_STATUS_ALLOC);
    }
    if (exact_constraints.empty()) {
        for (uint64_t i = 0; i < count; ++i) {
            output_buffer[i] = (start_seed + i) & JAVA_MASK;
        }
        *hit_count = static_cast<uint32_t>(count);
        return record_status(GPU_FILTER_STATUS_OK);
    }

    if (regions == nullptr || region_count == 0U) {
        return record_status(GPU_FILTER_STATUS_INVALID_ARG);
    }
    const int validation_status = validate_exact_constraints(exact_constraints, region_count);
    if (validation_status != GPU_FILTER_STATUS_OK) {
        return record_status(validation_status);
    }

    const uint32_t exact_constraint_count = static_cast<uint32_t>(exact_constraints.size());
    const uint64_t constraints_hash = hash_constraints(exact_constraints.data(), exact_constraint_count);
    const bool use_single_min1_kernel =
        exact_constraint_count == 1U &&
        (exact_constraints[0].min_required == 0U || exact_constraints[0].min_required == 1U) &&
        exact_constraints[0].quad_max_span == 0U;
    const int device_count = gpu_device_count_impl();
    if (device_count <= 0) {
        return record_status(GPU_FILTER_STATUS_NO_DEVICE);
    }
    {
        std::lock_guard<std::mutex> lock(g_workspace_mu);
        if (g_workspaces.size() < static_cast<size_t>(device_count)) {
            g_workspaces.resize(static_cast<size_t>(device_count));
        }
    }

    const FixedLinearTarget target = use_single_min1_kernel ? fixed_linear_target(regions, exact_constraints[0]) : FixedLinearTarget{};
    const SkipPlan window = target.bound ? SkipPlan{} : select_window(regions, exact_constraints);

    struct WorkerResult {
        uint32_t hit_count = 0U;
        std::vector<uint64_t> hits;
    };

    std::vector<WorkerResult> results(static_cast<size_t>(device_count));
    std::vector<int> worker_status(static_cast<size_t>(device_count), GPU_FILTER_STATUS_OK);
    std::vector<std::thread> workers;
    workers.reserve(static_cast<size_t>(device_count));
    const uint64_t base_chunk = count / static_cast<uint64_t>(device_count);
    const uint64_t extra = count % static_cast<uint64_t>(device_count);
    uint64_t offset = 0ULL;

    for (int device_index = 0; device_index < device_count; ++device_index) {
        const uint64_t device_count_seeds =
            base_chunk + (static_cast<uint64_t>(device_index) < extra ? 1ULL : 0ULL);
        const uint64_t device_start_seed = start_seed + offset;
        offset += device_count_seeds;
        if (device_count_seeds == 0ULL) {
            continue;
        }

        workers.emplace_back([&, device_index, device_count_seeds, device_start_seed, region_hash, constraints_hash, region_count, exact_constraint_count, regions]() {
            if (cudaSetDevice(device_index) != cudaSuccess) {
                worker_status[static_cast<size_t>(device_index)] = GPU_FILTER_STATUS_DEVICE_SETUP;
                return;
            }
            DeviceWorkspace &workspace = workspace_for_device(device_index);
            if (!ensure_output_capacity(workspace, device_count_seeds) ||
                (target.bound == 0U && !ensure_region_capacity(workspace, region_count))) {
                worker_status[static_cast<size_t>(device_index)] = GPU_FILTER_STATUS_ALLOC;
                return;
            }
            cudaStream_t stream = ensure_stream(workspace);
            if (target.bound == 0U && (workspace.regions_hash != region_hash || workspace.regions_count != region_count)) {
                if (cudaMemcpyAsync(
                        workspace.d_regions,
                        regions,
                        static_cast<size_t>(region_count) * sizeof(RegionTerm),
                        cudaMemcpyHostToDevice,
                        stream) != cudaSuccess) {
                    worker_status[static_cast<size_t>(device_index)] = GPU_FILTER_STATUS_COPY;
                    return;
                }
                workspace.regions_hash = region_hash;
                workspace.regions_count = region_count;
            }
            if (!use_single_min1_kernel) {
                if (!ensure_constraint_capacity(workspace, exact_constraint_count)) {
                    worker_status[static_cast<size_t>(device_index)] = GPU_FILTER_STATUS_ALLOC;
                    return;
                }
                if (workspace.constraints_hash != constraints_hash || workspace.constraints_count != exact_constraint_count) {
                    if (cudaMemcpyAsync(
                            workspace.d_constraints,
                            exact_constraints.data(),
                            static_cast<size_t>(exact_constraint_count) * sizeof(ConstraintDesc),
                            cudaMemcpyHostToDevice,
                            stream) != cudaSuccess) {
                        worker_status[static_cast<size_t>(device_index)] = GPU_FILTER_STATUS_COPY;
                        return;
                    }
                    workspace.constraints_hash = constraints_hash;
                    workspace.constraints_count = exact_constraint_count;
                }
            }
            if (cudaMemsetAsync(workspace.d_hit, 0, sizeof(uint32_t), stream) != cudaSuccess) {
                worker_status[static_cast<size_t>(device_index)] = GPU_FILTER_STATUS_COPY;
                return;
            }

            uint64_t processed = 0ULL;
            while (processed < device_count_seeds) {
                const uint64_t batch = (device_count_seeds - processed > MAX_SEEDS_PER_LAUNCH)
                    ? MAX_SEEDS_PER_LAUNCH
                    : (device_count_seeds - processed);
                const uint64_t threads_needed = (batch + SEEDS_PER_THREAD - 1ULL) / SEEDS_PER_THREAD;
                const uint32_t blocks = static_cast<uint32_t>((threads_needed + THREADS_PER_BLOCK - 1ULL) / THREADS_PER_BLOCK);
                if (target.bound != 0U) {
                    launch_fixed_linear(blocks, stream, device_start_seed + processed, batch, target,
                                        workspace.d_out, workspace.d_hit, device_count_seeds);
                } else if (window.driver.bound && batch >= 65536) {
                    launch_window(stream, device_start_seed + processed, batch, window,
                                  workspace.d_regions, workspace.d_constraints, exact_constraint_count,
                                  workspace.d_out, workspace.d_hit, device_count_seeds);
                } else if (use_single_min1_kernel) {
                    const ConstraintDesc &c = exact_constraints[0];
                    filter_one_min1_kernel_x4<<<blocks, THREADS_PER_BLOCK, 0, stream>>>(
                        device_start_seed + processed,
                        batch,
                        workspace.d_regions,
                        c.radius_sq,
                        c.anchor_x,
                        c.anchor_z,
                        c.gate_div,
                        c.gate_salt,
                        c.region_start,
                        c.region_count,
                        workspace.d_out,
                        workspace.d_hit,
                        device_count_seeds);
                } else {
                    filter_multi_exact_kernel_x4<<<blocks, THREADS_PER_BLOCK, 0, stream>>>(
                        device_start_seed + processed,
                        batch,
                        workspace.d_regions,
                        workspace.d_out,
                        workspace.d_hit,
                        device_count_seeds,
                        exact_constraint_count,
                        workspace.d_constraints);
                }
                if (cudaGetLastError() != cudaSuccess) {
                    worker_status[static_cast<size_t>(device_index)] = GPU_FILTER_STATUS_LAUNCH;
                    return;
                }
                processed += batch;
            }

            uint32_t host_hits = 0U;
            if (cudaStreamSynchronize(stream) != cudaSuccess) {
                worker_status[static_cast<size_t>(device_index)] = GPU_FILTER_STATUS_LAUNCH;
                return;
            }
            if (cudaMemcpy(&host_hits, workspace.d_hit, sizeof(uint32_t), cudaMemcpyDeviceToHost) != cudaSuccess) {
                worker_status[static_cast<size_t>(device_index)] = GPU_FILTER_STATUS_COPY;
                return;
            }
            if (host_hits > device_count_seeds) {
                host_hits = static_cast<uint32_t>(device_count_seeds);
            }
            WorkerResult &result = results[static_cast<size_t>(device_index)];
            result.hit_count = host_hits;
            if (host_hits > 0U) {
                result.hits.resize(host_hits);
                if (cudaMemcpy(
                        result.hits.data(),
                        workspace.d_out,
                        static_cast<size_t>(host_hits) * sizeof(uint64_t),
                        cudaMemcpyDeviceToHost) != cudaSuccess) {
                    worker_status[static_cast<size_t>(device_index)] = GPU_FILTER_STATUS_COPY;
                    result.hits.clear();
                    result.hit_count = 0U;
                    return;
                }
            }
        });
    }

    for (std::thread &worker : workers) {
        worker.join();
    }

    for (int status : worker_status) {
        if (status != GPU_FILTER_STATUS_OK) {
            *hit_count = 0U;
            return record_status(status);
        }
    }

    uint32_t merged_hits = 0U;
    for (const WorkerResult &result : results) {
        if (result.hit_count == 0U) {
            continue;
        }
        std::copy(result.hits.begin(), result.hits.end(), output_buffer + merged_hits);
        merged_hits += result.hit_count;
    }
    *hit_count = merged_hits;
    return record_status(GPU_FILTER_STATUS_OK);
}

extern "C" void gpu_filter_multi_impl(
    uint64_t start_seed,
    uint64_t count,
    RegionTerm *regions,
    uint32_t region_count,
    ConstraintDesc *constraints,
    uint32_t constraint_count,
    uint64_t *output_buffer,
    uint32_t *hit_count) {
    const int status = gpu_filter_multi_checked_impl(
        start_seed,
        count,
        regions,
        region_count,
        constraints,
        constraint_count,
        output_buffer,
        hit_count
    );
    if (status != GPU_FILTER_STATUS_OK && output_buffer != nullptr && hit_count != nullptr &&
        count <= static_cast<uint64_t>(UINT32_MAX)) {
        for (uint64_t i = 0; i < count; ++i) {
            output_buffer[i] = (start_seed + i) & JAVA_MASK;
        }
        *hit_count = static_cast<uint32_t>(count);
        record_status(status);
    }
}

extern "C" int gpu_filter_double_buffer_available_impl(void) {
    return 1;
}

extern "C" uint32_t gpu_filter_async_max_slots_impl(void) {
    return MAX_ASYNC_SLOTS;
}

extern "C" int gpu_filter_async_reset_impl(void) {
    int rc = GPU_FILTER_STATUS_OK;
    const int device_count = gpu_device_count_impl();
    {
        std::lock_guard<std::mutex> lock(g_async_state_mu);
        const size_t states = std::min<size_t>(
            g_async_device_states.size(),
            device_count > 0 ? static_cast<size_t>(device_count) : g_async_device_states.size());
        for (size_t di = 0; di < states; ++di) {
            if (cudaSetDevice(static_cast<int>(di)) != cudaSuccess) {
                rc = GPU_FILTER_STATUS_DEVICE_SETUP;
                continue;
            }
            AsyncDeviceState &state = g_async_device_states[di];
            for (uint32_t slot_id = 0; slot_id < MAX_ASYNC_SLOTS; ++slot_id) {
                AsyncSlotResources &res = state.slots[slot_id];
                if (res.stream_ready && cudaStreamSynchronize(res.stream) != cudaSuccess) {
                    rc = GPU_FILTER_STATUS_LAUNCH;
                }
                release_async_slot_resources(res);
            }
        }
    }
    for (uint32_t slot_id = 0; slot_id < MAX_ASYNC_SLOTS; ++slot_id) {
        AsyncSlotState &slot = g_async_slots[slot_id];
        slot.jobs.clear();
        slot.exact_regions.clear();
        slot.exact_constraints.clear();
        slot.status = GPU_FILTER_STATUS_OK;
        slot.submitted_count = 0ULL;
        slot.nothing_to_filter = false;
        slot.passthrough_start = 0ULL;
        slot.passthrough_count = 0ULL;
        slot.use_single_min1_kernel = false;
        slot.exact_constraint_count = 0U;
        slot.in_flight.store(false);
    }
    return record_status(rc);
}

extern "C" int gpu_filter_multi_submit_limited_impl(
    uint32_t slot_id,
    uint64_t start_seed,
    uint64_t count,
    RegionTerm *regions,
    uint32_t region_count,
    ConstraintDesc *constraints,
    uint32_t constraint_count,
    uint64_t output_capacity) {
    if (slot_id >= MAX_ASYNC_SLOTS) {
        return record_status(GPU_FILTER_STATUS_INVALID_ARG);
    }
    AsyncSlotState &slot = g_async_slots[slot_id];
    bool expected_idle = false;
    if (!slot.in_flight.compare_exchange_strong(expected_idle, true)) {
        return record_status(GPU_FILTER_STATUS_INVALID_ARG);
    }

    slot.status = GPU_FILTER_STATUS_OK;
    slot.submitted_count = count;
    slot.output_capacity = std::min<uint64_t>(output_capacity, count);
    slot.nothing_to_filter = false;
    slot.passthrough_start = start_seed;
    slot.passthrough_count = 0ULL;
    slot.use_single_min1_kernel = false;
    slot.exact_constraint_count = 0U;
    slot.exact_regions.clear();
    slot.exact_constraints.clear();
    slot.jobs.clear();

    if (count == 0ULL) {
        slot.nothing_to_filter = true;
        return record_status(GPU_FILTER_STATUS_OK);
    }

    if (count > static_cast<uint64_t>(UINT32_MAX) || constraints == nullptr || constraint_count == 0U) {
        slot.in_flight.store(false);
        return record_status(GPU_FILTER_STATUS_INVALID_ARG);
    }
    if (gpu_is_available_impl() != 1) {
        slot.in_flight.store(false);
        return record_status(GPU_FILTER_STATUS_NO_DEVICE);
    }
    if (region_count > static_cast<uint32_t>(MAX_CONST_REGIONS)) {
        slot.in_flight.store(false);
        return record_status(GPU_FILTER_STATUS_REGION_LIMIT);
    }

    try {
        slot.exact_constraints.reserve(constraint_count);
        for (uint32_t i = 0; i < constraint_count; ++i) {
            const ConstraintDesc c = constraints[i];
            if (c.is_gate_only != 0U || c.region_count == 0U) {
                continue;
            }
            slot.exact_constraints.push_back(c);
        }
    } catch (const std::bad_alloc &) {
        slot.in_flight.store(false);
        return record_status(GPU_FILTER_STATUS_ALLOC);
    }
    if (slot.exact_constraints.empty()) {
        slot.nothing_to_filter = true;
        slot.passthrough_count = count;
        return record_status(GPU_FILTER_STATUS_OK);
    }

    if (regions == nullptr || region_count == 0U) {
        slot.in_flight.store(false);
        return record_status(GPU_FILTER_STATUS_INVALID_ARG);
    }
    const int validation_status = validate_exact_constraints(slot.exact_constraints, region_count);
    if (validation_status != GPU_FILTER_STATUS_OK) {
        slot.in_flight.store(false);
        return record_status(validation_status);
    }
    try {
        slot.exact_regions.assign(regions, regions + region_count);
    } catch (const std::bad_alloc &) {
        slot.in_flight.store(false);
        return record_status(GPU_FILTER_STATUS_ALLOC);
    }

    slot.exact_constraint_count = static_cast<uint32_t>(slot.exact_constraints.size());
    const uint64_t region_hash = hash_regions(slot.exact_regions.data(), region_count);
    const uint64_t constraints_hash =
        hash_constraints(slot.exact_constraints.data(), slot.exact_constraint_count);
    slot.use_single_min1_kernel =
        slot.exact_constraint_count == 1U &&
        (slot.exact_constraints[0].min_required == 0U || slot.exact_constraints[0].min_required == 1U) &&
        slot.exact_constraints[0].quad_max_span == 0U;

    const FixedLinearTarget target = slot.use_single_min1_kernel
        ? fixed_linear_target(slot.exact_regions.data(), slot.exact_constraints[0]) : FixedLinearTarget{};
    const SkipPlan window = target.bound ? SkipPlan{} : select_window(slot.exact_regions.data(), slot.exact_constraints);

    const int device_count = gpu_device_count_impl();
    if (device_count <= 0) {
        slot.in_flight.store(false);
        return record_status(GPU_FILTER_STATUS_NO_DEVICE);
    }
    if (!ensure_async_device_state_count(static_cast<uint32_t>(device_count))) {
        slot.in_flight.store(false);
        return record_status(GPU_FILTER_STATUS_ALLOC);
    }

    const uint64_t base_chunk = count / static_cast<uint64_t>(device_count);
    const uint64_t extra = count % static_cast<uint64_t>(device_count);
    uint64_t offset = 0ULL;
    try {
        slot.jobs.reserve(static_cast<size_t>(device_count));
    } catch (const std::bad_alloc &) {
        slot.in_flight.store(false);
        return record_status(GPU_FILTER_STATUS_ALLOC);
    }

    for (int di = 0; di < device_count; ++di) {
        const uint64_t dc =
            base_chunk + (static_cast<uint64_t>(di) < extra ? 1ULL : 0ULL);
        const uint64_t ds = start_seed + offset;
        offset += dc;
        if (dc == 0ULL) {
            continue;
        }

        if (cudaSetDevice(di) != cudaSuccess) {
            return abort_async_submit(slot_id, slot, GPU_FILTER_STATUS_DEVICE_SETUP);
        }

        AsyncDeviceState &state = g_async_device_states[static_cast<size_t>(di)];
        AsyncSlotResources &res = state.slots[slot_id];

        const uint64_t job_output_capacity = std::min<uint64_t>(dc, slot.output_capacity);
        if (!ensure_async_slot_resources(res, job_output_capacity) ||
            (target.bound == 0U && !ensure_async_region_capacity(res, region_count))) {
            return abort_async_submit(slot_id, slot, GPU_FILTER_STATUS_ALLOC);
        }
        PerDeviceJob job;
        job.device_index = di;
        job.device_start = ds;
        job.device_count_seeds = dc;
        job.output_capacity = job_output_capacity;
        try {
            slot.jobs.push_back(job);
        } catch (const std::bad_alloc &) {
            return abort_async_submit(slot_id, slot, GPU_FILTER_STATUS_ALLOC);
        }

        if (target.bound == 0U && (res.regions_hash != region_hash || res.regions_count != region_count)) {
            if (cudaMemcpyAsync(
                    res.d_regions,
                    slot.exact_regions.data(),
                    static_cast<size_t>(region_count) * sizeof(RegionTerm),
                    cudaMemcpyHostToDevice,
                    res.stream) != cudaSuccess) {
                return abort_async_submit(slot_id, slot, GPU_FILTER_STATUS_COPY);
            }
            res.regions_hash = region_hash;
            res.regions_count = region_count;
        }

        if (!slot.use_single_min1_kernel) {
            if (!ensure_async_constraint_capacity(res, slot.exact_constraint_count)) {
                return abort_async_submit(slot_id, slot, GPU_FILTER_STATUS_ALLOC);
            }
            if (res.constraints_hash != constraints_hash ||
                res.constraints_count != slot.exact_constraint_count) {
                if (cudaMemcpyAsync(
                        res.d_constraints,
                        slot.exact_constraints.data(),
                        static_cast<size_t>(slot.exact_constraint_count) * sizeof(ConstraintDesc),
                        cudaMemcpyHostToDevice,
                        res.stream) != cudaSuccess) {
                    return abort_async_submit(slot_id, slot, GPU_FILTER_STATUS_COPY);
                }
                res.constraints_hash = constraints_hash;
                res.constraints_count = slot.exact_constraint_count;
            }
        }

        if (cudaEventRecord(res.kernel_start, res.stream) != cudaSuccess) {
            return abort_async_submit(slot_id, slot, GPU_FILTER_STATUS_LAUNCH);
        }
        if (cudaMemsetAsync(res.d_hit, 0, sizeof(uint32_t), res.stream) != cudaSuccess) {
            return abort_async_submit(slot_id, slot, GPU_FILTER_STATUS_COPY);
        }

        uint64_t processed = 0ULL;
        while (processed < dc) {
            const uint64_t batch = (dc - processed > MAX_SEEDS_PER_LAUNCH)
                ? MAX_SEEDS_PER_LAUNCH
                : (dc - processed);
            const uint64_t threads_needed =
                (batch + SEEDS_PER_THREAD - 1ULL) / SEEDS_PER_THREAD;
            const uint32_t blocks = static_cast<uint32_t>(
                (threads_needed + THREADS_PER_BLOCK - 1ULL) / THREADS_PER_BLOCK);
            if (target.bound != 0U) {
                launch_fixed_linear(blocks, res.stream, ds + processed, batch, target,
                                    res.d_out, res.d_hit, job_output_capacity);
            } else if (window.driver.bound && batch >= 65536) {
                launch_window(res.stream, ds + processed, batch, window,
                              res.d_regions, res.d_constraints, slot.exact_constraint_count,
                              res.d_out, res.d_hit, job_output_capacity);
            } else if (slot.use_single_min1_kernel) {
                const ConstraintDesc &c = slot.exact_constraints[0];
                filter_one_min1_kernel_x4<<<blocks, THREADS_PER_BLOCK, 0, res.stream>>>(
                    ds + processed,
                    batch,
                    res.d_regions,
                    c.radius_sq,
                    c.anchor_x,
                    c.anchor_z,
                    c.gate_div,
                    c.gate_salt,
                    c.region_start,
                    c.region_count,
                    res.d_out,
                    res.d_hit,
                    job_output_capacity);
            } else {
                filter_multi_exact_kernel_x4<<<blocks, THREADS_PER_BLOCK, 0, res.stream>>>(
                    ds + processed,
                    batch,
                    res.d_regions,
                    res.d_out,
                    res.d_hit,
                    job_output_capacity,
                    slot.exact_constraint_count,
                    res.d_constraints);
            }
            if (cudaGetLastError() != cudaSuccess) {
                return abort_async_submit(slot_id, slot, GPU_FILTER_STATUS_LAUNCH);
            }
            processed += batch;
        }

        if (cudaMemcpyAsync(
                res.pinned_hit,
                res.d_hit,
                sizeof(uint32_t),
                cudaMemcpyDeviceToHost,
                res.stream) != cudaSuccess) {
            return abort_async_submit(slot_id, slot, GPU_FILTER_STATUS_COPY);
        }
        if (cudaEventRecord(res.kernel_end, res.stream) != cudaSuccess) {
            return abort_async_submit(slot_id, slot, GPU_FILTER_STATUS_LAUNCH);
        }
    }

    return record_status(GPU_FILTER_STATUS_OK);
}

extern "C" int gpu_filter_multi_submit_impl(
    uint32_t slot_id,
    uint64_t start_seed,
    uint64_t count,
    RegionTerm *regions,
    uint32_t region_count,
    ConstraintDesc *constraints,
    uint32_t constraint_count) {
    return gpu_filter_multi_submit_limited_impl(
        slot_id,
        start_seed,
        count,
        regions,
        region_count,
        constraints,
        constraint_count,
        count);
}

extern "C" int gpu_filter_multi_collect_impl(
    uint32_t slot_id,
    uint64_t *out_buffer,
    uint64_t out_capacity,
    uint32_t *out_hit_count,
    double *out_kernel_seconds,
    double *out_transfer_seconds) {
    if (slot_id >= MAX_ASYNC_SLOTS || out_hit_count == nullptr) {
        return record_status(GPU_FILTER_STATUS_INVALID_ARG);
    }
    *out_hit_count = 0U;
    if (out_kernel_seconds != nullptr) {
        *out_kernel_seconds = 0.0;
    }
    if (out_transfer_seconds != nullptr) {
        *out_transfer_seconds = 0.0;
    }

    AsyncSlotState &slot = g_async_slots[slot_id];
    if (!slot.in_flight.load()) {
        return record_status(GPU_FILTER_STATUS_INVALID_ARG);
    }

    if (slot.status != GPU_FILTER_STATUS_OK) {
        const int rc = slot.status;
        slot.jobs.clear();
        slot.exact_regions.clear();
        slot.exact_constraints.clear();
        slot.in_flight.store(false);
        return record_status(rc);
    }

    if (slot.nothing_to_filter) {
        const uint64_t count = slot.passthrough_count;
        const uint64_t emit = std::min<uint64_t>(
            count,
            std::min<uint64_t>(out_capacity, slot.output_capacity));
        if (emit > 0ULL && out_buffer != nullptr) {
            for (uint64_t i = 0; i < emit; ++i) {
                out_buffer[i] = (slot.passthrough_start + i) & JAVA_MASK;
            }
        }
        *out_hit_count = static_cast<uint32_t>(count);
        slot.jobs.clear();
        slot.exact_regions.clear();
        slot.exact_constraints.clear();
        slot.in_flight.store(false);
        return record_status(GPU_FILTER_STATUS_OK);
    }

    double max_kernel_sec = 0.0;
    double max_transfer_sec = 0.0;
    uint32_t total_hits = 0U;
    uint32_t merged = 0U;
    int rc = GPU_FILTER_STATUS_OK;
    const uint64_t collect_capacity = std::min<uint64_t>(out_capacity, slot.output_capacity);

    for (PerDeviceJob &job : slot.jobs) {
        if (cudaSetDevice(job.device_index) != cudaSuccess) {
            rc = GPU_FILTER_STATUS_DEVICE_SETUP;
            break;
        }
        AsyncDeviceState &state = g_async_device_states[static_cast<size_t>(job.device_index)];
        AsyncSlotResources &res = state.slots[slot_id];

        if (cudaEventSynchronize(res.kernel_end) != cudaSuccess) {
            rc = GPU_FILTER_STATUS_LAUNCH;
            break;
        }

        uint32_t n = (res.pinned_hit != nullptr) ? *res.pinned_hit : 0U;
        if (static_cast<uint64_t>(n) > job.device_count_seeds) {
            n = static_cast<uint32_t>(job.device_count_seeds);
        }
        total_hits += n;

        const uint64_t remaining_capacity =
            merged < collect_capacity ? collect_capacity - merged : 0ULL;
        const uint64_t can_copy_from_device = std::min<uint64_t>(
            std::min<uint64_t>(static_cast<uint64_t>(n), job.output_capacity),
            remaining_capacity);
        if (can_copy_from_device > 0ULL) {
            if (cudaMemcpyAsync(
                    res.pinned_out,
                    res.d_out,
                    static_cast<size_t>(can_copy_from_device) * sizeof(uint64_t),
                    cudaMemcpyDeviceToHost,
                    res.stream) != cudaSuccess) {
                rc = GPU_FILTER_STATUS_COPY;
                break;
            }
        }
        if (cudaEventRecord(res.transfer_end, res.stream) != cudaSuccess) {
            rc = GPU_FILTER_STATUS_LAUNCH;
            break;
        }
        if (cudaEventSynchronize(res.transfer_end) != cudaSuccess) {
            rc = GPU_FILTER_STATUS_COPY;
            break;
        }

        float k_ms = 0.0f;
        float t_ms = 0.0f;
        cudaEventElapsedTime(&k_ms, res.kernel_start, res.kernel_end);
        cudaEventElapsedTime(&t_ms, res.kernel_end, res.transfer_end);
        const double k_sec = static_cast<double>(k_ms) / 1000.0;
        const double t_sec = static_cast<double>(t_ms) / 1000.0;
        if (k_sec > max_kernel_sec) {
            max_kernel_sec = k_sec;
        }
        if (t_sec > max_transfer_sec) {
            max_transfer_sec = t_sec;
        }

        if (can_copy_from_device > 0ULL && out_buffer != nullptr) {
            std::memcpy(
                out_buffer + merged,
                res.pinned_out,
                static_cast<size_t>(can_copy_from_device) * sizeof(uint64_t));
            merged += static_cast<uint32_t>(can_copy_from_device);
        }
    }

    if (rc != GPU_FILTER_STATUS_OK) {
        for (const PerDeviceJob &job : slot.jobs) {
            if (cudaSetDevice(job.device_index) != cudaSuccess) {
                continue;
            }
            AsyncDeviceState &state = g_async_device_states[static_cast<size_t>(job.device_index)];
            AsyncSlotResources &res = state.slots[slot_id];
            if (res.stream_ready) {
                cudaStreamSynchronize(res.stream);
            }
        }
    }

    *out_hit_count = total_hits;
    if (out_kernel_seconds != nullptr) {
        *out_kernel_seconds = max_kernel_sec;
    }
    if (out_transfer_seconds != nullptr) {
        *out_transfer_seconds = max_transfer_sec;
    }
    slot.jobs.clear();
    slot.exact_regions.clear();
    slot.exact_constraints.clear();
    slot.in_flight.store(false);
    return record_status(rc);
}
