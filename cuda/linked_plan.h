// Shared by the native planner, the CUDA driver bridge and NVRTC.
typedef struct {
    unsigned long long radiusA, radiusB;
    int x, z;
    unsigned count, boundA, boundB, abandonedA, abandonedB, chestOffsets;
} LinkedPlan264;

typedef struct {
    unsigned count, terms;
    LinkedPlan264 groups[8];
} LinkedBatch264;

typedef struct {
    unsigned long long saltA, saltB;
    int ax, az, bx, bz;
} LinkedPair264;

typedef struct {
    unsigned long long radius, regions;
    int x, z, parent;
    unsigned bound, triangular, abandoned;
} LinkedNode264;
typedef struct {
    unsigned count, terms;
    LinkedNode264 nodes[8];
} LinkedGraph264;
typedef struct {
    unsigned long long salt, neighbors;
    int x, z;
} LinkedRegion264;
