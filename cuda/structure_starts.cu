// Generic 26.4 start biome test. The native caller supplies the true
// generation point (not the locate offset). Word 3 is a surface tag or a
// fixed-height Deep Dark predicate, word 4 is Y or a projection offset.
// A distance tie which can change eligibility goes to the game worker.
extern "C" __global__ void startClimate(long long *input,const short *boxes,int *output,int *limits,int cacheColumn) {
    constexpr int nc=sizeof(caves)/sizeof(caves[0]);
    __shared__ int point[5],tags,extra;
    __shared__ float coord[4],offset;
    __shared__ U surface,horizontal[nc];
    int t=threadIdx.x;
    input+=11*blockIdx.x;
    limits+=98*blockIdx.x;
    int query=int(input[3]);
    if(!query) { // Rejected by the exact projection in biome_gate.cu.
        if(!t) output[blockIdx.x]=0;
        return;
    }
    if(query==HELIX_CORNER_PROBE_264) {
        if(!t) output[blockIdx.x]=-2;
        return;
    }
    sampleXZ(input,point,coord);
    if(!t) {
        U d;
        const short *cell=surfaceCell(boxes,point,d);
        tags=(unsigned short)cell[0];
        extra=cell[1];
        surface=d;
        offset=offsetAt(coord);
    }
    __syncthreads();
    // Only confirmed starts use this query. The surface biome identifies
    // the tent pool and word 5 selects the same slot used for its footprint.
    if(query==HELIX_CAMP_CENTER_264) {
        if(!t) {
            unsigned slot=unsigned(input[5]);
            output[blockIdx.x]=(extra&32) && slot<10 ? campCenters[(extra>>6)&31][slot] : 0;
        }
        return;
    }
    // All non-cave biomes have a copy of the exact same XZ region at
    // depths 0 and 1. No cave can supply these surface-only tags.
    bool underground=query==1 || query==2;
    bool surrounding=query==4, shaft=query==8;
    bool mansion=query==8192 && input[4]!=HELIX_MANSION_PROJECT_264;
    bool fixed=underground || mansion;
    bool allowed=query==16 ? (extra&32) : (tags&query);
    if((surrounding && !(extra&8)) || (mansion && int(input[4])<60) ||
       (!surrounding && !shaft && !underground && !allowed)) {
        if(!t) output[blockIdx.x]=0;
        return;
    }
    if(t<nc) {
        U d=0;
        for(int i=0;i<5;i++) {
            int k=i==4?10:i*2;
            d+=penalty(point[i],caves[t][k],caves[t][k+1]);
        }
        horizontal[t]=d;
    }
    __syncthreads();
    // Monuments inspect quart Y 8..23 around sea level. For mineshafts,
    // a height-independent answer avoids expanding the entire tunnel system.
    int verdict=1;
    if(fixed || t<(surrounding ? 16 : 97)) {
        int y=fixed ? int(input[4])&~3 : surrounding ? 32+t*4 : t*4-64;
        int d=int(depthAt(offset,y)*10000.f);
        U near=surface+min(penalty(d,0,0),penalty(d,10000,10000));
        U other=~0ULL;
        for(int c=0;c<nc;c++) {
            U dist=horizontal[c]+penalty(d,caves[c][8],caves[c][9]);
            if((underground || (shaft && !(extra&16))) && !deepDark[c]) near=min(near,dist);
            else other=min(other,dist);
        }
        verdict=near==other ? -1 : (query==1 ? other<near : near<other);
        if(fixed) {
            if(!t) output[blockIdx.x]=verdict;
            return;
        }
        limits[1+t]=verdict;
    }
    if(surrounding || shaft) {
        bool reject=__syncthreads_or(verdict==0);
        bool tie=__syncthreads_or(verdict<0);
        // Badlands surface columns allow mesa mineshafts, all other
        // non-Deep-Dark columns allow normal ones. Defer mixed columns.
        if(!t) output[blockIdx.x]=reject ? (shaft ? -1 : 0) : tie ? -1 : 1;
        return;
    }
    // Record the first block above the highest disallowed or tied quart.
    // The complete table is still needed for unresolved columns.
    __shared__ int minimum;
    if(!t) minimum=-64;
    __syncthreads();
    if(t<97 && verdict!=1) atomicMax(&minimum,4*t-60);
    __syncthreads();
    if(!t) {
        limits[0]=query==32 || query==2048 || query==4096 || (query==64 && !(tags&32));
        limits[0]|=(minimum+64)<<1;
        // A projected mansion must sample the lowest of four corners.
        // Leave the quart table intact until all four have been resolved.
        output[blockIdx.x]=query==8192 || minimum==-64 ? 1 : -2;
        if(cacheColumn && minimum!=-64) {
            input[6]=__float_as_uint(offset)|(U(__float_as_uint(curve<4>(FACTOR_ROOT,coord)))<<32);
            input[7]=__float_as_uint(curve<4>(JAGGEDNESS_ROOT,coord));
        }
    }
}

extern "C" __global__ void startAlignedHeight(const long long *input,int *output,const int *limits) {
    if(!__syncthreads_or(!threadIdx.x && output[blockIdx.x]==-2)) return;
    input+=11*blockIdx.x;
    int minimum=(limits[98*blockIdx.x]>>1)-64-int(input[4]);
    if(minimum<256 && heightWitness<true>(input[0],int(input[1]),int(input[2]),max(-64,minimum),input))
        if(!threadIdx.x) output[blockIdx.x]=1;
}

extern "C" __global__ void __launch_bounds__(256,3) startHeight(
        const long long *input,int *output,const int *limits) {
    // All lanes must enter heightWitness together.
    if(!__syncthreads_or(!threadIdx.x && output[blockIdx.x]==-2)) return;
    input+=11*blockIdx.x;
    bool corner=input[3]==HELIX_CORNER_PROBE_264;
    // startResolve looks up the quart at occupied Y + projection offset.
    int minimum=corner ? 63 : (limits[98*blockIdx.x]>>1)-64-int(input[4]);
    bool proven=minimum<256 && heightWitness(input[0],int(input[1]),int(input[2]),max(-64,minimum));
    if(!threadIdx.x && (corner || proven)) output[blockIdx.x]=int(proven);
}

// Use the same complete base column and aquifer simulation as portal
// projection. Ocean floor skips liquids. Other surface checks include them.
__device__ __forceinline__ void resolveStartRow(int row,const long long *input,int *output,const int *limits,float *scratch) {
    using namespace portal;
    int t=threadIdx.x;
    __shared__ Perlin noise[TOTAL_LAYERS];
    __shared__ int top,pending;
    if(!t) { pending=output[row]; top=-1; }
    __syncthreads();
    if(pending!=-2) return;
    limits+=98*row;
    input+=11*row;
    scratch+=384*row;
    if(t<TOTAL_LAYERS) noise[t].init(input[0],layers[t]);
    __syncthreads();
    int x=int(input[1]),z=int(input[2]);
    singleColumn(input[0],noise,x,z,scratch);
    for(int j=t;j<384;j+=blockDim.x)
        if(opaque(scratch[j],(limits[0]&1)!=0)) atomicMax(&top,j);
    __syncthreads();
    if(!t) {
        int y=top+int(input[4]);
        output[row]=(y>=0 && y<=384) ? limits[1+(y>>2)] : -1;
    }
}

extern "C" __global__ void startResolve(const long long *input,int *output,const int *limits,
                                       float *scratch,int count) {
    int base=blockIdx.x*HELIX_RESOLVE_GROUP;
    unsigned pending=pendingRows<PendingKind::Surface>(output,base,count);
    for(unsigned left=pending;left;left&=left-1) {
        resolveStartRow(base+__ffs(left)-1,input,output,limits,scratch);
        __syncthreads();
    }
}

// Most mineshaft layout heights give the same answer. Preserve the entire
// biome column for the minority that need the exact bounding box and RNG.
extern "C" __global__ void shaftColumn(const HelixStart264 *in,const short *boxes,HelixShaft264 *out) {
    constexpr int nc=sizeof(caves)/sizeof(caves[0]);
    __shared__ long long input[3];
    __shared__ int point[5],badlands;
    __shared__ float coord[4],offset;
    __shared__ U surface,horizontal[nc];
    int t=threadIdx.x;
    if(!t) {
        auto p=in[blockIdx.x];
        input[0]=p.seed;
        input[1]=p.x+8;
        input[2]=p.z;
    }
    __syncthreads();
    sampleXZ(input,point,coord);
    if(!t) {
        U d;
        badlands=surfaceCell(boxes,point,d)[1]&16;
        surface=d;
        offset=offsetAt(coord);
    }
    if(t<nc) {
        U d=0;
        for(int i=0;i<5;i++) {
            int k=i==4?10:i*2;
            d+=penalty(point[i],caves[t][k],caves[t][k+1]);
        }
        horizontal[t]=d;
    }
    __syncthreads();
    bool normal=false,mesa=false,tie=false;
    if(t<97) {
        int d=int(depthAt(offset,t*4-64)*10000.f);
        U base=surface+min(penalty(d,0,0),penalty(d,10000,10000));
        U a=badlands?~0ULL:base,b=badlands?base:~0ULL,dark=~0ULL;
        for(int i=0;i<nc;i++) {
            U score=horizontal[i]+penalty(d,caves[i][8],caves[i][9]);
            if(deepDark[i]) dark=min(dark,score);
            else a=min(a,score);
        }
        normal=a<min(b,dark);
        mesa=b<min(a,dark);
        tie=!normal && !mesa && dark>=min(a,b);
    }
    unsigned n=__ballot_sync(~0u,normal);
    unsigned m=__ballot_sync(~0u,mesa);
    unsigned u=__ballot_sync(~0u,tie);
    if(!(t&31)) {
        out[blockIdx.x].normal[t/32]=n;
        out[blockIdx.x].mesa[t/32]=m;
        out[blockIdx.x].tie[t/32]=u;
    }
}

// Each block checks one row of the monument's 15x15 quart footprint.
// Validate both boundaries first. A rejection anywhere wins over a tie.
extern "C" __global__ void monumentRows(const HelixStart264 *in,const short *boxes,int *out,int edges) {
    constexpr int n=15,nc=sizeof(caves)/sizeof(caves[0]);
    __shared__ long long samples[1+2*n];
    __shared__ int point[n][5];
    __shared__ float coord[n][4],offset[n];
    __shared__ U surface[n],horizontal[n][nc];
    int t=threadIdx.x,owner=blockIdx.x/(edges?2:13);
    int row=edges?(blockIdx.x%2)*14:1+blockIdx.x%13;
    out+=owner*n;
    if(!edges && (!out[0] || !out[14])) {
        if(!t) out[row]=0;
        return;
    }
    if(!t) samples[0]=in[owner].seed;
    if(t<n) {
        samples[1+2*t]=in[owner].x-20+4*t;
        samples[2+2*t]=in[owner].z-20+4*row;
    }
    __syncthreads();
    climatePoints<n>(samples,point,coord);
    bool invalid=false;
    if(t<n) {
        U d;
        invalid=!(surfaceCell(boxes,point[t],d)[1]&8);
        surface[t]=d;
    }
    if(__syncthreads_or(invalid)) {
        if(!t) out[row]=0;
        return;
    }
    if(t<n) offset[t]=offsetAt(coord[t]);
    if(t<n*nc) {
        int c=t%nc,v=t/nc;
        U d=0;
        for(int i=0;i<5;i++) {
            int k=i==4?10:i*2;
            d+=penalty(point[v][i],caves[c][k],caves[c][k+1]);
        }
        horizontal[v][c]=d;
    }
    __syncthreads();
    bool tie=false;
    if(t<16*n) {
        int v=t/16,y=32+4*(t%16);
        int d=int(depthAt(offset[v],y)*10000.f);
        U near=surface[v]+min(penalty(d,0,0),penalty(d,10000,10000)),other=~0ULL;
        for(int c=0;c<nc;c++)
            other=min(other,horizontal[v][c]+penalty(d,caves[c][8],caves[c][9]));
        invalid=other<near;
        tie=other==near;
    }
    bool reject=__syncthreads_or(invalid);
    bool uncertain=__syncthreads_or(tie);
    if(!t) out[row]=reject?0:uncertain?-1:1;
}
