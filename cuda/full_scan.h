// Shared by the scanner, the CUDA driver bridge and NVRTC (after portal_point.h).
// The two-disk kernel treats a zero second bound as a single constraint.
// A batch that doesn't fit is retried in full before any IDs are emitted.
#define HELIX_FULL_CAPACITY 32768
#define HELIX_FULL_DISKS 8
// Unlike the placement DLL's constant array this table lives in global
// memory. A 1024-block treasure disk contains about 13,000 fixed chunks.
#define HELIX_FULL_REGIONS 16384
#define HELIX_FULL_OVERFLOW (-3)
#define HELIX_FULL_UNRESOLVED (-4)
typedef struct {
    HelixRegion264 region;
    unsigned long long radiusSquared;
    int anchorX, anchorZ;
    int village;
    unsigned short begin, length; // length=1 uses the inline region
} HelixDisk264;

typedef struct {
    HelixDisk264 disks[HELIX_FULL_DISKS];
    unsigned count, regionCount;
} HelixScan264;

typedef struct {
    unsigned placed, intermediate, verified, unresolved;
} HelixCounts264;
