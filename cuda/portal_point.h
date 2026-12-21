#define HELIX_RESOLVE_GROUP 8
// Shared by the native scanner, Windows driver shim and NVRTC.
// Separate from all start tag bits. An older classifier returns zero for
// this query, which leaves the height unresolved for the reference worker.
#define HELIX_CAMP_CENTER_264 65536
#define HELIX_CORNER_PROBE_264 131072
// Distinguish an on-device mansion projection from a supplied occupied Y.
#define HELIX_MANSION_PROJECT_264 262144

// Nether tags are separate from the Overworld biome bit masks.
#define HELIX_FORTRESS_264 1048576
#define HELIX_BASTION_264 1048577
#define HELIX_FOSSIL_264 1048578
#define HELIX_ANY_NETHER_264 1048579
#define HELIX_END_CITY_264 1048580

// A portal request describes the winning Overworld variant.
typedef struct {
    unsigned long long world, feature;
    int x0, z0, x1, z1;
    int variant, height, chestX, chestZ, chestDy, reserved;
} HelixPortalPoint264;

typedef struct {
    unsigned long long world;
    int x, z, y, reserved;
} HelixCoverProbe264;

// A placement before template selection and terrain validation.
typedef struct {
    unsigned long long seed;
    int x, z;
} HelixStart264;

// A nominal stronghold chunk and the per-position LegacyRandomSource seed.
typedef struct {
    unsigned long long seed, fork;
    int x, z;
} HelixRing264;
#define HELIX_RING_WIDTH 57
#define HELIX_RING_POINTS (HELIX_RING_WIDTH * HELIX_RING_WIDTH)

typedef struct {
    unsigned row;
    int threshold,dx,dz;
} HelixDetail264;

// Quart eligibility, bit 0 = y -64..-61. Ties are left to vanilla.
typedef struct {
    unsigned normal[4],mesa[4],tie[4];
} HelixShaft264;

// One random-spread region. Monument and mansion tags use triangular offsets.
typedef struct {
    unsigned long long salt;
    int x, z;
    unsigned bound;
    int tag;
} HelixRegion264;
