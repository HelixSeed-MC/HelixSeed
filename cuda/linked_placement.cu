// A row is a pair of random-spread regions whose attainable boxes can
// intersect the query. The exact disk checks still use both actual draws.
namespace linked {
template<int Fixed>
__device__ int draw(portal::Random48 &r,unsigned bound) {
    if constexpr(Fixed) return r.pick(Fixed);
    return r.pick(bound);
}
__device__ U dist(int x,int z,int ax,int az) {
    long long dx=(long long)x-ax,dz=(long long)z-az;
    return U(dx*dx)+U(dz*dz);
}
// The feature seed, rotation and town-center draws all depend only on
// the lower 48 bits. A possible zombie center never proves a biome match.
template<unsigned Total,unsigned Normal>
__device__ bool zombie(portal::Random48 r) {
    return r.pick(Total)>=Normal;
}
__device__ bool possible(U seed,int x,int z,unsigned styles) {
    if(!styles) return true;
    portal::Random48 random(seed);
    U mx=random.nextLong(), mz=random.nextLong();
    portal::Random48 center(seed^(mx*U(x/16))^(mz*U(z/16)));
    center.next(31); // rotation
    return ((styles&1) && zombie<204,200>(center)) ||
           ((styles&2) && zombie<250,245>(center)) ||
           ((styles&4) && zombie<459,450>(center)) ||
           ((styles&8) && zombie<306,300>(center)) ||
           ((styles&16) && zombie<100,98>(center));
}
template<int A,int B>
__device__ bool test(U seed,const LinkedPlan264 &p,const LinkedPair264 *pairs) {
    for(unsigned i=0;i<p.count;i++) {
        const auto row=pairs[i];
        portal::Random48 a(seed+row.saltA),b(seed+row.saltB);
        int x=row.ax+16*draw<A>(a,p.boundA);
        int z=row.az+16*draw<A>(a,p.boundA);
        if constexpr(B==-1) {
            if(dist(x,z,p.x,p.z)<=p.radiusA && possible(seed,x,z,p.abandonedA)) return true;
        } else {
            int bx=row.bx+16*draw<B>(b,p.boundB);
            int bz=row.bz+16*draw<B>(b,p.boundB);
            if(dist(x,z,bx,bz)<=p.radiusB && dist(x,z,p.x,p.z)<=p.radiusA &&
               possible(seed,x,z,p.abandonedA) && possible(seed,bx,bz,p.abandonedB)) return true;
        }
    }
    return false;
}

// Parent starts lie on the chunk grid. The CPU enumerates the treasure
// locations inside a disk relative to (0,0) once, including locate +9.
// Translate those salts by the actual parent chunk and test frequency.
__device__ bool treasure(U seed,const LinkedPlan264 &p,const LinkedPair264 *pairs) {
    for(unsigned i=0;i<p.count;i++) {
        const auto row=pairs[i];
        portal::Random48 r(seed+row.saltA);
        int x=row.ax+16*r.pick(p.boundA);
        int z=row.az+16*r.pick(p.boundA);
        if(dist(x,z,p.x,p.z)>p.radiusA || !possible(seed,x,z,p.abandonedA)) continue;
        U base=seed+U(x/16)*341873128712ULL+U(z/16)*132897987541ULL;
        for(unsigned j=0;j<p.chestOffsets;j++) {
            portal::Random48 chest(base+pairs[p.count+j].saltB);
            if(chest.next(24)<167773u) return true;
        }
    }
    return false;
}

struct Pos { int x,z; };
__device__ int offset(portal::Random48 &r,const LinkedNode264 &node) {
    if(node.triangular) {
        const int first=r.pick(node.bound);
        return (first+r.pick(node.bound))/2;
    }
    if(node.bound==26) return r.pick(26);
    if(node.bound==25) return r.pick(25);
    return r.pick(node.bound);
}
__device__ Pos locate(U seed,const LinkedNode264 &node,const LinkedRegion264 &region) {
    portal::Random48 r(seed+region.salt);
    int dx=offset(r,node);
    int dz=offset(r,node);
    return {region.x+16*dx,region.z+16*dz};
}
// One bit per region, one position per seed and region. Work from leaves up.
// Each child intersects its parent's surviving positions. This forces siblings
// to agree on the very same start, even with multiple possible parent starts.
__device__ bool match(U seed,const LinkedGraph264 &graph,const LinkedRegion264 *regions) {
    U alive=~0ULL;
    for(int i=int(graph.count)-1;i>=0;--i) {
        const auto node=graph.nodes[i];
        U choices=alive & node.regions;
        if(node.parent<0) {
            for(;choices;choices&=choices-1) {
                auto p=locate(seed,node,regions[__ffsll(choices)-1]);
                if(dist(p.x,p.z,node.x,node.z)<=node.radius && possible(seed,p.x,p.z,node.abandoned)) break;
            }
            if(!choices) return false;
            continue;
        }
        const auto parent=graph.nodes[node.parent];
        U pending=alive & parent.regions;
        U supported=0;
        for(;choices && pending;choices&=choices-1) {
            const auto term=regions[__ffsll(choices)-1];
            U neighbors=pending & term.neighbors;
            if(!neighbors) continue;
            auto p=locate(seed,node,term);
            for(;neighbors;neighbors&=neighbors-1) {
                auto q=locate(seed,parent,regions[__ffsll(neighbors)-1]);
                if(dist(p.x,p.z,q.x,q.z)>node.radius) continue;
                if(!possible(seed,p.x,p.z,node.abandoned)) break;
                U bit=neighbors & -neighbors;
                supported|=bit;
                pending^=bit;
            }
        }
        if(!supported) return false;
        alive &= ~pending;
    }
    return true;
}

__device__ void emit(U seed,bool pass,U *out,unsigned *hits,unsigned capacity) {
    // Reserve all matching lanes in one operation. Even for a limited
    // display buffer, count every seed, once, regardless of pair count.
    unsigned mask=__ballot_sync(0xffffffffu,pass);
    if(!mask) return;
    unsigned lane=threadIdx.x&31;
    unsigned base=lane?0:atomicAdd(hits,__popc(mask));
    base=__shfl_sync(0xffffffffu,base,0);
    unsigned slot=base+__popc(mask&((1u<<lane)-1));
    if(pass && slot<capacity) out[slot]=seed;
}

} // namespace linked

extern "C" __global__ void linkedPlacement(U first,unsigned n,LinkedBatch264 batch,
                                          const LinkedPair264 *pairs,U *out,unsigned *hits,unsigned capacity) {
    unsigned k=blockIdx.x*blockDim.x+threadIdx.x;
    U seed=(first+k)&0xffffffffffffULL;
    bool pass=k<n;
    for(unsigned i=0;pass && i<batch.count;i++) {
        const auto plan=batch.groups[i];
        if(plan.chestOffsets) pass=linked::treasure(seed,plan,pairs);
        else if(!plan.boundB) {
            pass=plan.boundA==26 ? linked::test<26,-1>(seed,plan,pairs) :
                                  linked::test<0,-1>(seed,plan,pairs);
        } else if(plan.boundA==26 && plan.boundB==25) pass=linked::test<26,25>(seed,plan,pairs);
        else if(plan.boundA==25 && plan.boundB==26) pass=linked::test<25,26>(seed,plan,pairs);
        else pass=linked::test<0,0>(seed,plan,pairs);
        pairs+=plan.count+plan.chestOffsets;
    }
    linked::emit(seed,pass,out,hits,capacity);
}

extern "C" __global__ void linkedGraph(U first,unsigned n,LinkedGraph264 graph,
                                      const LinkedRegion264 *regions,U *out,unsigned *hits,unsigned capacity) {
    unsigned k=blockIdx.x*blockDim.x+threadIdx.x;
    U seed=(first+k)&0xffffffffffffULL;
    bool pass=k<n && linked::match(seed,graph,regions);
    linked::emit(seed,pass,out,hits,capacity);
}
