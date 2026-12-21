// Use the same Java bounded draws as preparePresence, including rerolls.
namespace full_scan {
template<unsigned Bound>
__device__ __forceinline__ bool inDisk(U seed, const HelixDisk264 &d) {
    portal::Random48 random(seed+d.region.salt);
    unsigned bound=Bound ? Bound : d.region.bound;
    int x=d.region.x+16*random.pick(bound);
    int z=d.region.z+16*random.pick(bound);
    return linked::dist(x,z,d.anchorX,d.anchorZ)<=d.radiusSquared;
}

__device__ __forceinline__ void append(U seed,U *dest,unsigned *count) {
    unsigned at=atomicAdd(count,1u);
    if(at<HELIX_FULL_CAPACITY) dest[at]=seed;
}

__device__ int villageRegion(int chunk) {
    return chunk/34-(chunk%34<0);
}

__device__ bool outpost(HelixStart264 p) {
    int x=p.x/16,z=p.z/16;
    int key=(x>>4)^int(unsigned(z>>4)<<4);
    portal::Random48 gate(p.seed^U(key));
    gate.next(32);
    if(gate.pick(5)!=0) return false;
    // Exclusion is by potential village chunk, even in an invalid biome.
    for(int rx=villageRegion(x-10);rx<=villageRegion(x+10);++rx)
        for(int rz=villageRegion(z-10);rz<=villageRegion(z+10);++rz) {
            portal::Random48 rng(p.seed+10387312+rx*341873128712ULL+rz*132897987541ULL);
            int dx=rx*34+rng.pick(26)-x,dz=rz*34+rng.pick(26)-z;
            if(abs(dx)<=10 && abs(dz)<=10) return false;
        }
    return true;
}

__device__ bool hit(U seed,const HelixDisk264 &d,HelixRegion264 r,HelixStart264 &p) {
    if(r.tag==32) {
        // Treasure locates at (+9,+9). All terms are fixed chunks with
        // the radius checked by the host, leaving only the frequency draw.
        p={seed,r.x,r.z};
        return portal::Random48(seed+r.salt).next(24)<167773u;
    }
    p=presence::draw(seed,r);
    if(linked::dist(p.x,p.z,d.anchorX,d.anchorZ)>d.radiusSquared) return false;
    return r.tag!=32768 || outpost(p);
}
}

// Keep extra placement rules out of the hot linear kernels.
extern "C" __global__ void fullPlacementSpecial(U first,unsigned count,HelixScan264 plan,
                                                U *placed,unsigned *total,const HelixRegion264 *regions) {
    unsigned i=blockIdx.x*blockDim.x+threadIdx.x;
    if(i>=count) return;
    U seed=first+i;
    for(unsigned j=0;j<plan.count;++j) {
        const auto &d=plan.disks[j];
        HelixStart264 p;
        if(d.length==1) {
            if(!full_scan::hit(seed,d,d.region,p)) return;
        } else {
            unsigned k=0;
            while(k<d.length && !full_scan::hit(seed,d,regions[d.begin+k],p)) ++k;
            if(k==d.length) return;
        }
    }
    full_scan::append(seed,placed,total);
}

// For an independent disk any confirmed start suffices. Each live world
// advances its own cursor, including past failed placements. Bound the
// number of sampled positions per pass, never the number examined overall.
extern "C" __global__ void gridGather(const U *seeds,unsigned size,HelixDisk264 disk,
        const HelixRegion264 *regions,unsigned width,unsigned *cursor,const unsigned *flags,
        HelixStart264 *points,unsigned *owners,unsigned *counts) {
    unsigned i=blockDim.x*blockIdx.x+threadIdx.x;
    if(i>=size || (flags[i]&2)) return;
    unsigned j=cursor[i];
    if(j>=disk.length) return;
    U seed=seeds[i];
    while(j<disk.length && width) {
        HelixStart264 p;
        if(!full_scan::hit(seed,disk,regions[disk.begin+j++],p)) continue;
        unsigned k=atomicAdd(counts,1u);
        if(k<HELIX_FULL_CAPACITY) {
            points[k]=p;
            owners[k]=i;
        }
        --width;
    }
    cursor[i]=j;
    if(j<disk.length) atomicAdd(counts+1,1u);
}

extern "C" __global__ void gridVote(const unsigned *owners,const int *masks,unsigned size,
                                   int minimum,int rejected,unsigned *flags) {
    unsigned i=blockDim.x*blockIdx.x+threadIdx.x;
    if(i>=size) return;
    int value=masks[i];
    // Unknowns require replay unless a different start proves this disk.
    if(value!=rejected) atomicOr(flags+owners[i],value>=minimum?2u:1u);
}

extern "C" __global__ void fullPlacement(U first,unsigned count,HelixDisk264 a,HelixDisk264 b,
                                         U *placed,unsigned *total) {
    unsigned i=blockIdx.x*blockDim.x+threadIdx.x;
    if(i>=count) return;
    U seed=first+i;
    // Both sides of the common village/portal pair use constant divisors.
    // Dispatch is uniform across the grid, before evaluating any seed.
    bool ok;
    if(a.region.bound==26 && b.region.bound==25) {
        ok=full_scan::inDisk<26>(seed,a) & full_scan::inDisk<25>(seed,b);
    } else {
        ok=full_scan::inDisk<0>(seed,a) && (!b.region.bound || full_scan::inDisk<0>(seed,b));
    }
    if(ok) full_scan::append(seed,placed,total);
}

// Most worlds fail the first couple of disks. Keep the remaining terms in
// the launch parameters so the compiler can use fixed offsets for each one.
extern "C" __global__ void fullPlacementMany(U first,unsigned count,HelixScan264 plan,
                                             U *placed,unsigned *total) {
    unsigned i=blockIdx.x*blockDim.x+threadIdx.x;
    if(i>=count) return;
    U seed=first+i;
    #pragma unroll
    for(unsigned j=0;j<HELIX_FULL_DISKS;++j) {
        if(j>=plan.count) break;
        if(!full_scan::inDisk<0>(seed,plan.disks[j])) return;
    }
    full_scan::append(seed,placed,total);
}

// Keep the survivor lists on device between generation passes. Any ambiguous
// classification invalidates the batch, including previously compacted rows.
extern "C" __global__ void fullSelect(const U *seeds,const int *masks,unsigned n,
                                      int minimum,int rejected,U *out,unsigned *written,unsigned *unknown) {
    unsigned i=blockIdx.x*blockDim.x+threadIdx.x;
    if(i>=n) return;
    int mask=masks[i];
    if(mask>=minimum) full_scan::append(seeds[i],out,written);
    else if(mask!=rejected) atomicAdd(unknown,1u);
}
