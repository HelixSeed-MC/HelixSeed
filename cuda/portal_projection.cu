// Java Random used for setup draws, template selection and projected height.
namespace portal {
using namespace terrain;
using namespace aquifer;
struct Random48 {
    U state;
    __device__ Random48(U seed): state((seed^0x5deece66dULL)&0xffffffffffffULL) {}
    __device__ unsigned next(int bits) {
        state=(state*0x5deece66dULL+11)&0xffffffffffffULL;
        return unsigned(state>>(48-bits));
    }
    __device__ U nextLong() {
        U hi=U(next(32))<<32;
        return hi+U(int(next(32)));
    }
    __device__ float unit() { return next(24)*0x1p-24f; }
    __device__ int pick(unsigned n) {
        if(!(n&(n-1))) return int(U(n)*next(31)>>31);
        unsigned a,b;
        do {a=next(31);b=a%n;} while(a-b+n-1>=0x80000000u);
        return b;
    }
};
__device__ int initialY(U seed,int variant,int surface,int height) {
    if(variant==2 || variant==3 || variant==5) return surface;
    Random48 r(seed);
    if((variant==0 || variant==4) && r.unit()>=.5f) return surface;
    int count=r.unit()<.05f?3:10;
    r.pick(count); r.pick(4); r.unit();
    int limit=surface-height;
    if(variant==1) return limit+2+r.pick(7);
    if(variant==6) return r.unit()<.5f?27+r.pick(3):29+r.pick(72);
    int low=variant==4?70:-49;
    return low<limit?low+r.pick(limit-low+1):limit;
}

__device__ float density(const Corner *a,float tx,float ty,float tz) {
    float q=clampf(linear<&Corner::density>(a,tx,ty,tz),-1,1);
    float d=q/2-q*q*q/24;
    if(linear<&Corner::noodle>(a,tx,ty,tz)<0) return d;
    float r=fmaxf(fabsf(linear<&Corner::ridgeA>(a,tx,ty,tz)),fabsf(linear<&Corner::ridgeB>(a,tx,ty,tz)));
    return fminf(d,linear<&Corner::thickness>(a,tx,ty,tz)+1.5f*r);
}

struct Footprint {
    int x0,z0,x1,z1,extraX=0,extraZ=0;
    __device__ int x(int i) const { return i==5?extraX:i==0?x0+(x1-x0+1)/2:((i-1)&1)?x1:x0; }
    __device__ int z(int i) const { return i==5?extraZ:i==0?z0+(z1-z0+1)/2:i>2?z1:z0; }
};
__device__ bool opaque(float material,bool floor) { return floor?material==1:material!=0; }
template<typename Material>
__device__ int project(const Material *blocks,int v,int height,U seed) {
    bool floor=v==3||v==5;
    int surface=319;
    while(surface>=-64 && !opaque(blocks[surface+64],floor)) --surface;
    int y=initialY(seed,v,surface,height);
    for(;y> -49;y--) {
        int n=0;
        for(int i=1;i<=4;i++) n+=opaque(blocks[384*i+y+64],floor);
        if(n>=3) break;
    }
    return y;
}

// The same village needs many nearby columns. Prepare the seeded permutations
// and preliminary aquifer map once per 160-block span instead of per connector.
struct LayoutAnchor { U seed; int x,z,nx,nz; };
struct LayoutTile {
    Perlin noise[TOTAL_LAYERS], blended[40];
    U seed;
    short h[60][68];
    int x,z;
};
static_assert(sizeof(LayoutTile)<=65536);
__device__ void copyNoise(Perlin *dst,const Perlin *src,int count) {
    auto from=reinterpret_cast<const U *>(src);
    auto to=reinterpret_cast<U *>(dst);
    for(int k=threadIdx.x;k<count*(sizeof(Perlin)/sizeof(U));k+=blockDim.x)
        to[k]=from[k];
}
extern "C" __global__ void prepareLayout(const LayoutAnchor *anchors,LayoutTile *tiles) {
    const LayoutAnchor a=anchors[blockIdx.x];
    auto &tile=tiles[blockIdx.x];
    int t=threadIdx.x;
    __shared__ Perlin p[TOTAL_LAYERS];
    if(t<TOTAL_LAYERS) p[t].init(a.seed,layers[t]);
    if(!t) { tile.x=a.x; tile.z=a.z; tile.seed=a.seed; }
    __syncthreads();
    copyNoise(tile.noise,p,TOTAL_LAYERS);
    for(int k=t;k<a.nx*a.nz;k+=blockDim.x) {
        int dx=k%a.nx,dz=k/a.nx;
        tile.h[dz][dx]=preliminary(p,a.x+4*dx,a.z+4*dz);
    }
    __syncthreads();
    bool retry=t<40 && initBlended(p,a.seed,t);
    if(__syncthreads_or(retry) && !t) initBlended(p,a.seed,-1);
    __syncthreads();
    copyNoise(tile.blended,p,40);
}

// BEARD_THIN from nearby village buildings and jigsaw junctions.
__device__ float neighborDensity(const int *data,int x,int y,int z) {
    float sum=0;
    for(int k=0;k<data[2];++k) {
        const int *p=data+3+k*6;
        int dx=max(0,max(p[0]-x,x-p[2])),dz=max(0,max(p[1]-z,z-p[3]));
        if(p[5]) {
            dx=x-p[0]; dz=z-p[1];
            if(p[0]<=(x&~15)-12 || p[0]>=(x&~15)+27 ||
               p[1]<=(z&~15)-12 || p[1]>=(z&~15)+27) continue;
        }
        int dy=y-p[4];
        if(unsigned(dx+12)>=24 || unsigned(dy+12)>=24 || unsigned(dz+12)>=24) continue;
        float h=dy+.5f;
        double sq=dx*dx+dz*dz+h*h;
        double a=__longlong_as_double(6910469410427058090LL-(__double_as_longlong(sq*.5)>>1));
        float inv=float(a*(1.5-sq*.25*a*a));
        sum+=(-h*inv*.5f)*float(exp(-sq/16))*(p[5]?.4f:.8f);
    }
    return sum;
}
// A single column only touches four aquifer cells on each Y level.
// Their 13-offset stencils overlap in 22 XZ cells. Jitter stays in 0..9,
// giving exactly three possible quarts per axis in each cell. The 7x7
// ceiling footprint adds only the missing middle row and column.
// Strongholds use TerrainAdjustment.BURY. All pieces participate in the
// density field, including pieces placed after the portal. The vertical
// distance is measured from the piece floor, at half the horizontal scale.
__device__ float strongholdDensity(const eyes::Layout &layout,int x,int y,int z) {
    float sum=0;
    for(int i=0;i<layout.number;i++){
        const auto &p=layout.pieces[i];
        int dy=y-layout.shift-p.y;
        if(abs(dy)>=12) continue;
        int dx=max(0,max(p.x-x,x-p.X)),dz=max(0,max(p.z-z,z-p.Z));
        int d4=4*(dx*dx+dz*dz)+dy*dy;
        if(d4<144) sum+=1.f-sqrtf(d4*.25f)/6.f;
    }
    return sum;
}
template<bool Stronghold=false>
__device__ void singleColumn(U seed,Perlin *noise,int x,int z,float *blocks,const unsigned *carved=nullptr,
                             const int *neighbors=nullptr,const eyes::Layout *layout=nullptr) {
    int t=threadIdx.x;
    int gx=(x-5)>>4,gz=(z-5)>>4;
    __shared__ Heights map;
    __shared__ Column cols[4];
    __shared__ int ceiling,maxFluid,highest,xz[8];
    __shared__ union { Corner grid[196]; Cell cells[136]; } work;
    if(!t) {
        map.x0=gx*16-48;
        map.z0=gz*16-16;
        highest=8;
        maxFluid=63;
    }
    if(t<4) {
        xz[t]=(x&~3)+4*(t&1);
        xz[t+4]=(z&~3)+2*(t&2);
    }
    __syncthreads();
    if(t<211) {
        int cell=t/9;
        int dx=(cell<2?0:1+(cell-2)/4)*4+t%3;
        int dz=(cell<2?cell+1:(cell-2)%4)*4+(t%9)/3;
        if(t>=198) {
            dx=12+(t<205?t-198:3);
            dz=4+(t<205?3:t-205+int(t>=208));
        }
        map.h[dz][dx]=preliminary(noise,map.x0+4*dx,map.z0+4*dz);
    }
    __syncthreads();
    columnsXZ<4>(noise,xz,cols);
    if(!t) {
        int top=-64;
        for(int u=0;u<=24;u+=4) for(int v=0;v<=24;v+=4)
            top=max(top,map.get(gx*16+u,gz*16+v));
        ceiling=(divFloor(top+20,12)+1)*12+10;
    }
    // A solid surface is impossible above the last potentially positive
    // lattice interval. Every cell's lowest preliminary height is at most
    // the maximum in the common lower square. The pressure term cannot
    // raise a block five blocks or more above that fluid bound.
    if(t<128) {
        Column c=cols[t&3];
        int y=(t>>2)*8;
        if((depthAt(c.offset,y)+c.jagged)*c.factor>=-2.01f) atomicMax(&highest,y+8);
    }
    if(t<9) atomicMax(&maxFluid,int(map.h[4+t/3][12+t%3]));
    __syncthreads();
    int end=max(highest,maxFluid+5)+64;
    bool needed=t<136 && t/4-6<=divFloor(end-64,12)+1;
    // Fluid climate uses the actual jittered coordinate, even when two
    // cells read the same preliminary quart. Do this before reusing the
    // climate noise slots for the blended stack.
    Cell cell;
    if(needed) cell=makeCell(seed,gx+((t>>1)&1),t/4-6,gz+(t&1),noise,map);
    __syncthreads();
    bool retry=t<40 && initBlended(noise,seed,t);
    if(__syncthreads_or(retry) && !t) initBlended(noise,seed,-1);
    __syncthreads();
    if(t<4*((end+7)/8+1)) work.grid[t]=sample(noise,cols[t&3],xz[t&3],(t/4)*8-64,xz[4+(t&3)]);
    __syncthreads();
    for(int j=t;j<384;j+=blockDim.x)
        blocks[j]=j>=end?0:density(work.grid+4*(j/8),(x&3)*.25f,(j&7)*.125f,(z&3)*.25f);
    __syncthreads();
    if(needed) work.cells[t]=cell;
    __syncthreads();
    for(int j=t;j<end;j+=blockDim.x) {
        float value=blocks[j];
        if constexpr(Stronghold) {
            if(value<=0) value+=strongholdDensity(*layout,x,j-64,z);
        } else if(neighbors && neighbors[2]) value+=neighborDensity(neighbors,x,j-64,z);
        if(carved && value>0 && (carved[j>>5]&(1u<<(j&31)))) value=0;
        blocks[j]=material(noise,work.cells,x,j-64,z,ceiling,value);
    }
    __syncthreads();
}

// Shared terrain projection for a complete portal footprint.
// The caller initializes the octave permutations once. Restore those reused
// by the blended stack so a later variant can reuse the same terrain state.
template<int Columns>
__device__ void materialColumns(U seed,Perlin *noise,Footprint f,float *scratch) {
    int t=threadIdx.x;
    __shared__ Heights map;
    __shared__ Column cols[4*Columns];
    __shared__ int ceiling;
    __shared__ union { Corner grid[196]; Cell cells[136]; } work;
    if(!t) {
        map.x0=((f.x0-5)&~15)-48;
        map.z0=((f.z0-5)&~15)-16;
    }
    __syncthreads();
    for(int i=t;i<560;i+=blockDim.x) {
        int dx=i%28,dz=i/28;
        map.h[dz][dx]=preliminary(noise,map.x0+4*dx,map.z0+4*dz);
    }
    if(t<4*Columns) cols[t]=column(noise,(f.x(t/4)&~3)+4*(t&1),(f.z(t/4)&~3)+2*(t&2));
    __syncthreads();
    bool retry=t<40 && initBlended(noise,seed,t);
    if(__syncthreads_or(retry) && !t) initBlended(noise,seed,-1);
    __syncthreads();
    for(int i=0;i<Columns;i++) {
        int x=f.x(i),z=f.z(i);
        if(t<196) work.grid[t]=sample(noise,cols[i*4+(t&3)],(x&~3)+4*(t&1),
                                    (t/4)*8-64,(z&~3)+2*(t&2));
        __syncthreads();
        for(int j=t;j<384;j+=blockDim.x)
            scratch[384*i+j]=density(work.grid+4*(j/8),(x&3)*.25f,(j&7)*.125f,(z&3)*.25f);
        __syncthreads();
    }
    // The blended stack occupied the first 40 climate octaves.
    if(t<40) noise[t].init(seed,layers[t]);
    __syncthreads();
    for(int i=0;i<Columns;i++) {
        int x=f.x(i),z=f.z(i),gx=(x-5)>>4,gz=(z-5)>>4;
        if(!t) {
            int top=-64;
            for(int u=0;u<=24;u+=4) for(int v=0;v<=24;v+=4)
                top=max(top,map.get(gx*16+u,gz*16+v));
            ceiling=(divFloor(top+20,12)+1)*12+10;
        }
        if(t<136) work.cells[t]=makeCell(seed,gx+((t>>1)&1),t/4-6,gz+(t&1),noise,map);
        __syncthreads();
        for(int j=t;j<384;j+=blockDim.x) {
            float *d=scratch+384*i+j;
            *d=material(noise,work.cells,x,j-64,z,ceiling,*d);
        }
        __syncthreads();
    }
}

__device__ int selectPortal(U seed,int needed,int proven,const int *yStart,const int *tags) {
    Random48 selection(seed);
    int order[7]={0,1,2,3,4,5,6};
    int previous=-1,previousTag=0,result=-2; // -1 is reserved for CPU fallback
    for(int n=7;n>0;n--) {
        int k=selection.pick(n),v=order[k];
        for(int i=k;i<n-1;i++) order[i]=order[i+1];
        if(proven&(1<<v)) { result=257<<v; break; }
        if(!(needed&(1<<v))) continue;
        int q=max(0,min(96,(yStart[v]>>2)+16));
        int row=tags[q];
        if(previous<0 || !((row>>16)&(1<<previous))) {
            previous=(row>>8)&255;
            previousTag=row&255;
        }
        if(previousTag==(1<<v)) { result=257<<v; break; }
    }
    return result;
}
} // namespace portal

// Each block owns five columns: center and four template corners. Reuse
// the same scratch after the density grid is converted to block materials.
extern "C" __global__ void portalResolve(const long long *input,int *output,const int *limits,
                                         float *scratch,int variantRequired) {
    using namespace portal;
    int t=threadIdx.x;
    __shared__ int mask, yStart[7];
    if(!t) mask=output[blockIdx.x];
    __syncthreads();
    if(mask==-2) return;
    if(mask>0 && (mask>>8) && (!variantRequired || (mask&63)==(mask>>8))) return;
    input+=11*blockIdx.x;
    scratch+=blockIdx.x*(384*5);
    int needed=mask<0?127:mask&63;
    Random48 r(input[0]);
    U mx=r.nextLong(),mz=r.nextLong();
    U seed=U(input[1]>>4)*mx ^ U(input[2]>>4)*mz ^ U(input[0]);
    // With no cross-tag ties, the proven variant terminates vanilla's
    // shuffled search. Only earlier contenders can change the outcome.
    int proven=mask>0 ? (mask>>8) : 0;
    if(proven) {
        Random48 selection(seed);
        int order[7]={0,1,2,3,4,5,6};
        int earlier=0;
        for(int n=7;n>0;n--) {
            int k=selection.pick(n),bit=1<<order[k];
            if(bit & proven) break;
            earlier |= bit & needed;
            for(int i=k;i<n-1;i++) order[i]=order[i+1];
        }
        if(!earlier) return;
        if(variantRequired==2) {
            int allowed=int(U(input[9])>>32);
            // The caller only tests membership in the requested loot set.
            if(!(earlier & ((proven & allowed) ? ~allowed : allowed))) return;
        }
        needed=earlier;
    }
    __shared__ Perlin noise[TOTAL_LAYERS];
    if(t<TOTAL_LAYERS) noise[t].init(input[0],layers[t]);
    __syncthreads();
    for(int group=0;group<2;group++) {
        int variants=needed&(group?110:17);
        if(!variants) continue;
        const long long *shape=input+(group?7:3);
        Footprint f={int(shape[0]),int(shape[1]),int(shape[2]),int(shape[3])};
        materialColumns<5>(input[0],noise,f,scratch);
        if(t<7 && (variants&(1<<t))) yStart[t]=project(scratch,t,int(shape[0]>>32),seed);
        __syncthreads();
    }
    if(!t) output[blockIdx.x]=selectPortal(seed,needed,proven,yStart,limits+gridDim.x+blockIdx.x*97);
}

// Resolve the center and each corner separately when only existence is
// requested. A handful of difficult portals can then use multiple SMs.
// Scratch contains ten byte columns per placement, one set per shape.
// Most rows have already been decided. Let one warp select unfinished
// rows before dedicating a full block of terrain storage to each column.
// Kernel launches round up, so guard the tail before reading the masks.
enum class PendingKind { Village, Portal, Surface };
template<PendingKind Kind>
__device__ __forceinline__ unsigned pendingRows(const int *output,int base,int count,int group=0) {
    __shared__ unsigned pending;
    int t=threadIdx.x;
    if(t<32) {
        bool run=false;
        if(t<HELIX_RESOLVE_GROUP && base+t<count) {
            int mask=output[base+t];
            if constexpr(Kind==PendingKind::Village)
                run=((mask&31)&~(mask>>10))!=0;
            else if constexpr(Kind==PendingKind::Surface)
                run=mask==-2;
            else {
                int needed=mask<0?127:mask&63;
                run=mask!=-2 && mask<256 && (needed&(group?110:17));
            }
        }
        unsigned active=__ballot_sync(0xffffffffu,run);
        if(!t) pending=active;
    }
    __syncthreads();
    return pending;
}
extern "C" __global__ void columnResolve(const long long *input,const int *output,
                                        unsigned char *materials,int count) {
    using namespace portal;
    int base=(blockIdx.x/10)*HELIX_RESOLVE_GROUP, group=blockIdx.x%10/5;
    int col=blockIdx.x%5,t=threadIdx.x;
    unsigned pending=pendingRows<PendingKind::Portal>(output,base,count,group);
    for(unsigned left=pending;left;left&=left-1) {
        int row=base+__ffs(left)-1;
        const long long *data=input+11*row;
        const long long *shape=data+(group?7:3);
        Footprint f={int(shape[0]),int(shape[1]),int(shape[2]),int(shape[3])};
        __shared__ Perlin noise[TOTAL_LAYERS];
        __shared__ float blocks[384];
        if(t<TOTAL_LAYERS) noise[t].init(data[0],layers[t]);
        __syncthreads();
        singleColumn(data[0],noise,f.x(col),f.z(col),blocks);
        for(int j=t;j<384;j+=blockDim.x)
            materials[(row*10+group*5+col)*384+j]=int(blocks[j]);
        __syncthreads();
    }
}

extern "C" __global__ void finishResolve(const long long *input,int *output,const int *limits,
                                         const unsigned char *materials) {
    using namespace portal;
    int row=blockIdx.x,t=threadIdx.x;
    __shared__ int yStart[7], sharedMask;
    if(!t) sharedMask=output[row];
    __syncthreads();
    int mask=sharedMask;
    if(mask==-2 || mask>=256) return;
    int needed=mask<0?127:mask&63;
    input+=11*row;
    Random48 r(input[0]);
    U mx=r.nextLong(),mz=r.nextLong();
    U seed=U(input[1]>>4)*mx ^ U(input[2]>>4)*mz ^ U(input[0]);
    if(t<7 && (needed&(1<<t))) {
        int group=t!=0 && t!=4;
        const long long *shape=input+(group?7:3);
        yStart[t]=project(materials+(row*10+5*group)*384,t,int(shape[0]>>32),seed);
    }
    __syncthreads();
    if(!t) output[row]=selectPortal(seed,needed,0,yStart,limits+gridDim.x+row*97);
}

// A confirmed portal needs only the winning shape. Reuse its exact height
// projection. Cover adds a sixth terrain column at the transformed chest.
// Bits 0..9 hold chest Y + 128. Bits 10..11 are surface, cave, buried (1..3).
template<bool Cover>
__device__ void resolvePortalPoint(const HelixPortalPoint264 *requests, int *out, float *scratch) {
    using namespace portal;
    constexpr int columns = Cover ? 6 : 5;
    const auto &q = requests[blockIdx.x];
    __shared__ Perlin noise[TOTAL_LAYERS];
    int t = threadIdx.x;
    if (t<TOTAL_LAYERS) noise[t].init(q.world,layers[t]);
    __syncthreads();
    float *blocks = scratch + blockIdx.x * (384*columns);
    Footprint f={q.x0,q.z0,q.x1,q.z1,q.chestX,q.chestZ};
    materialColumns<columns>(q.world,noise,f,blocks);
    if (!t) {
        int y = project(blocks,q.variant,q.height,q.feature) + q.chestDy;
        int code = y+128;
        if constexpr (Cover) {
            const float *chest=blocks+5*384;
            int roof=319;
            while(roof>=-64 && chest[roof+64]!=1) --roof;
            bool air=y< -64 || y>=319 || chest[y+64]==0 || chest[y+65]==0;
            code |= (roof<=y ? 1 : air ? 2 : 3)<<10;
        }
        out[blockIdx.x]=code;
    }
}
extern "C" __global__ void portalPoint(const HelixPortalPoint264 *requests, int *out, float *scratch) {
    resolvePortalPoint<false>(requests,out,scratch);
}
extern "C" __global__ void portalCover(const HelixPortalPoint264 *requests, int *out, float *scratch) {
    resolvePortalPoint<true>(requests,out,scratch);
}


// Solid roof and air tests use the base column, independent of decoration.
// A first-piece center can be in solid rock even though a structure later
// carves its room. Such a point is buried, not exposed to a natural cave.
extern "C" __global__ void pointTerrain(const HelixCoverProbe264 *requests, int *out, float *scratch) {
    using namespace portal;
    const auto &q=requests[blockIdx.x];
    int t=threadIdx.x;
    __shared__ Perlin noise[TOTAL_LAYERS];
    if (t<TOTAL_LAYERS) noise[t].init(q.world,layers[t]);
    __syncthreads();
    float *blocks=scratch+384*blockIdx.x;
    singleColumn(q.world,noise,q.x,q.z,blocks);
    if (!t) {
        int roof=319;
        while(roof>=-64 && blocks[roof+64]!=1) --roof;
        bool air=q.y< -64 || q.y>=319 || blocks[q.y+64]==0 || blocks[q.y+65]==0;
        out[blockIdx.x]=roof<=q.y ? 1 : air ? 2 : 3;
    }
}

// The column test visits quarts bottom-up until an allowed surface leaf
// wins. At a fixed XZ only the two depth groups of the same surface box
// can pass. A previous leaf remains the nearest if still tied, otherwise
// the traversal rank decides. Include both outcomes of any earlier tie
// so this also works after another village style was attempted.
__device__ int villageVerdict(const int *column,int actual) {
    int row=column[actual];
    if(row<4) return row;
    int first=0;
    for(int q=0;q<96;q++) {
        int entry=column[q];
        if(entry<0) continue;
        first|=entry&3;
        if(entry>=4) continue;
        if((row&8) || !(first&~row)) return 1;
        if(!(first&row)) return -1;
        return 0;
    }
    return 0;
}

// Native checks only. Any remaining ambiguity goes to the Java replay.
__device__ __forceinline__ void resolveVillageRow(int row,int count,const long long *input,int *output,const int *limits,float *scratch) {
    using namespace portal;
    int t=threadIdx.x;
    __shared__ int mask,top;
    if(!t) mask=output[row];
    __syncthreads();
    int pending=(mask&31)&~(mask>>10);
    if(!pending) return;
    __shared__ Perlin noise[TOTAL_LAYERS];
    input+=11*row;
    scratch+=row*384;
    if(t<TOTAL_LAYERS) noise[t].init(input[0],layers[t]);
    __syncthreads();
    for(int v=0;v<5;v++) if(pending&(1<<v)) {
        int x=int(input[1+2*v]),z=int(input[2+2*v]);
        if(!t) top=0;
        singleColumn(input[0],noise,x,z,scratch);
        // Only another possible style needs the overwritten climate slots.
        if((pending>>(v+1)) && t<40) noise[t].init(input[0],layers[t]);
        for(int j=t;j<384;j+=blockDim.x)
            if(scratch[j]!=0) atomicMax(&top,j+1);
        __syncthreads();
        if(!t) {
            int verdict=villageVerdict(limits+count*5+(row*5+v)*97,top>>2);
            if(verdict>0) mask|=1024<<v;
            if(verdict<0) mask&=~(33<<v);
        }
        __syncthreads();
    }
    if(!t) output[row]=mask;
}

extern "C" __global__ void villageResolve(const long long *input,int *output,const int *limits,
                                         float *scratch,int count) {
    int base=blockIdx.x*HELIX_RESOLVE_GROUP;
    unsigned pending=pendingRows<PendingKind::Village>(output,base,count);
    for(unsigned left=pending;left;left&=left-1) {
        resolveVillageRow(base+__ffs(left)-1,count,input,output,limits,scratch);
        __syncthreads();
    }
}

// Group four distinct terrain grid vertices of one village in a block.
// Neighboring connectors share the exact same density samples at these
// corners. The interpolation fractions and aquifers stay column specific.
struct LayoutRequest { int x,z,tile,corner[4]; };
extern "C" __global__ void layoutCorners(const unsigned *keys,const portal::LayoutTile *tiles,terrain::Corner *cache) {
    using namespace portal;
    const unsigned *group=keys+blockIdx.x*4;
    int t=threadIdx.x;
    const auto &tile=tiles[group[0]>>16];
    __shared__ Perlin noise[TOTAL_LAYERS];
    __shared__ Column cols[4];
    copyNoise(noise,tile.noise,TOTAL_LAYERS);
    __syncthreads();
    if(t<4) {
        unsigned key=group[t];
        int x=tile.x+int(key&255)*4,z=tile.z+int((key>>8)&255)*4;
        if(key!=~0u) cols[t]=column(noise,x,z);
    }
    __syncthreads();
    copyNoise(noise,tile.blended,40);
    __syncthreads();
    if(t<196) {
        int i=t&3;
        unsigned key=group[i];
        if(key==~0u) return;
        int x=tile.x+int(key&255)*4,z=tile.z+int((key>>8)&255)*4;
        cache[blockIdx.x*196+t]=sample(noise,cols[i],x,(t/4)*8-64,z);
    }
}

extern "C" __global__ void villageSurface(const LayoutRequest *requests,int *out,
                                         const terrain::Corner *cache,const portal::LayoutTile *tiles) {
    using namespace portal;
    __shared__ Perlin noise[TOTAL_LAYERS];
    __shared__ union { Corner grid[196]; Cell cells[136]; } work;
    __shared__ Heights map;
    __shared__ int top,ceiling;
    int t=threadIdx.x;
    const auto &q=requests[blockIdx.x];
    const auto &tile=tiles[q.tile];
    int x=q.x,z=q.z,gx=(x-5)>>4,gz=(z-5)>>4;
    if(!t) {
        top=0;
        map.x0=gx*16-48;
        map.z0=gz*16-16;
    }
    if(t<196) {
        int k=q.corner[t&3];
        work.grid[t]=cache[(k>>2)*196+(t&~3)+(k&3)];
    }
    // Only the climate and aquifer stacks participate in material queries.
    copyNoise(noise,tile.noise,LAYERS);
    copyNoise(noise+AQUIFER_START,tile.noise+AQUIFER_START,TOTAL_LAYERS-AQUIFER_START);
    __syncthreads();
    for(int i=t;i<560;i+=blockDim.x) {
        int dx=i%28,dz=i/28;
        map.h[dz][dx]=tile.h[(map.z0-tile.z)/4+dz][(map.x0-tile.x)/4+dx];
    }
    float d0=density(work.grid+4*(t/8),(x&3)*.25f,(t&7)*.125f,(z&3)*.25f);
    float d1=t<128 ? density(work.grid+4*((t+256)/8),(x&3)*.25f,(t&7)*.125f,(z&3)*.25f) : 0;
    __syncthreads();
    if(!t) {
        int highest=-64;
        for(int u=0;u<=24;u+=4) for(int v=0;v<=24;v+=4)
            highest=max(highest,map.get(gx*16+u,gz*16+v));
        ceiling=(divFloor(highest+20,12)+1)*12+10;
    }
    if(t<136) work.cells[t]=makeCell(tile.seed,gx+((t>>1)&1),t/4-6,gz+(t&1),noise,map);
    __syncthreads();
    if(material(noise,work.cells,x,t-64,z,ceiling,d0)) atomicMax(&top,t+1);
    if(t<128 && material(noise,work.cells,x,t+192,z,ceiling,d1)) atomicMax(&top,t+257);
    __syncthreads();
    if(!t) out[blockIdx.x]=top-64;
}
