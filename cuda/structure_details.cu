// StartClimate has already rejected the wrong biomes. Compact before
// launching the four corner checks or 225 monument samples for a start.
extern "C" __global__ void collectDetails(const long long *input,const int *output,
        const int *limits,int size,HelixStart264 *starts,HelixDetail264 *detail,unsigned *count) {
    unsigned i=blockIdx.x*blockDim.x+threadIdx.x;
    if(i>=size || output[i]!=1) return;
    input+=11*i;
    int x=input[1]-8,z=input[2]-8,tag=int(input[3]);
    HelixDetail264 d={i,63,tag==128?21:12,tag==128?21:15};
    if(tag==8192) {
        // The lowest corner supplies the mansion's biome Y. If every
        // corner reaches the highest unsafe quart plus one, no height
        // above that can change the answer.
        d.threshold=max(60,(limits[98*i]>>1)-64);
        int rotation=int(input[5]);
        d.dx=(rotation==1 || rotation==2)?-5:5;
        d.dz=rotation>=2?-5:5;
        x=int(input[1]);
        z=int(input[2]);
    }
    unsigned at=atomicAdd(count,1u);
    starts[at]={U(input[0]),x,z};
    detail[at]=d;
}

namespace details {
__device__ HelixStart264 corner(const HelixStart264 *starts,const HelixDetail264 *detail,unsigned i) {
    HelixStart264 p=starts[i/4];
    if(i&1) p.x+=detail[i/4].dx;
    if(i&2) p.z+=detail[i/4].dz;
    return p;
}
}

extern "C" __global__ void __launch_bounds__(256,3) cornerWitness(
        const HelixStart264 *starts,const HelixDetail264 *detail,int *heights) {
    unsigned i=blockIdx.x;
    HelixStart264 p=details::corner(starts,detail,i);
    int threshold=detail[i/4].threshold;
    bool proven=threshold<256 && heightWitness(p.seed,p.x,p.z,threshold);
    if(!threadIdx.x) heights[i]=proven?threshold:-65;
}

// A failed witness is inconclusive, including for a submerged or hollow
// corner. Evaluate its full column and aquifer before rejecting a start.
extern "C" __global__ void cornerResolve(const HelixStart264 *starts,
        const HelixDetail264 *detail,int *heights,float *scratch) {
    using namespace portal;
    int i=blockIdx.x,t=threadIdx.x;
    if(!__syncthreads_or(!t && heights[i]==-65)) return;
    HelixStart264 p=details::corner(starts,detail,i);
    __shared__ Perlin noise[TOTAL_LAYERS];
    __shared__ int top;
    if(!t) top=-1;
    if(t<TOTAL_LAYERS) noise[t].init(p.seed,layers[t]);
    __syncthreads();
    float *column=scratch+384*i;
    singleColumn(p.seed,noise,p.x,p.z,column);
    for(int y=t;y<384;y+=blockDim.x)
        if(opaque(column[y],false)) atomicMax(&top,y);
    __syncthreads();
    if(!t) heights[i]=top-64;
}

extern "C" __global__ void finishDetails(const HelixDetail264 *detail,const int *values,
        const int *limits,int *output,unsigned size,int tag) {
    unsigned i=blockIdx.x*blockDim.x+threadIdx.x;
    if(i>=size) return;
    unsigned row=detail[i].row;
    if(tag==4096) {
        int ok=1;
        for(int j=0;j<15;j++) {
            int v=values[15*i+j];
            if(!v) { ok=0; break; }
            if(v<0) ok=-1;
        }
        output[row]=ok;
        return;
    }
    int y=values[4*i];
    for(int j=1;j<4;j++) y=min(y,values[4*i+j]);
    if(tag==8192) {
        // A proven lower bound is stored as the threshold. Below it, all
        // four comparisons contributing to the minimum were exact.
        output[row]=y<60?0:y>=detail[i].threshold?1:limits[98*row+1+((y+64)>>2)];
    } else output[row]=y>=63;
}

// For temples, finding a block at or above sea level is sufficient at all
// four corners. Share octave permutations and projections across the box.
extern "C" __global__ void templeWitness(const HelixStart264 *starts,const HelixDetail264 *detail,int *heights) {
    using namespace portal;
    constexpr int levels=12;
    int t=threadIdx.x,i=blockIdx.x;
    __shared__ Perlin noise[TOTAL_LAYERS];
    __shared__ Column columns[16];
    __shared__ Corner grid[4][levels*4];
    __shared__ int xz[32],fluid[4],possible[4],solidMask,rejectMask;
    U seed=starts[i].seed;
    if(t<TOTAL_LAYERS) noise[t].init(seed,layers[t]);
    if(t<16) {
        auto p=details::corner(starts,detail,i*4+t/4);
        xz[t]=(p.x&~3)+4*(t&1);
        xz[16+t]=(p.z&~3)+2*(t&2);
    }
    if(t<4) { fluid[t]=63; possible[t]=0; }
    if(!t) { solidMask=0; rejectMask=0; }
    __syncthreads();
    columnsXZ<16>(noise,xz,columns);
    // Each of the four adjacent aquifer stencils includes a jittered
    // sample inside this 3x3 group of quarts. See portalBuried.
    if(t<36) {
        auto p=details::corner(starts,detail,i*4+t/9);
        int x=((p.x-5)&~15)+4*(t%3),z=((p.z-5)&~15)+4*((t%9)/3);
        atomicMax(fluid+t/9,preliminary(noise,x,z));
    }
    __syncthreads();
    bool retry=t<40 && initBlended(noise,seed,t);
    if(__syncthreads_or(retry) && !t) initBlended(noise,seed,-1);
    __syncthreads();
    // Check exactly Y=63 first, using the planes at 56 and 64.
    if(t<32) {
        int k=t%16;
        int y=56+8*(t/16);
        grid[k/4][4*(t/16)+(k&3)]=sample(noise,columns[k],xz[k],y,xz[16+k]);
    }
    __syncthreads();
    if(t<4) {
        int k=t;
        auto p=details::corner(starts,detail,i*4+k);
        float d=density(grid[k],(p.x&3)*.25f,.875f,(p.z&3)*.25f);
        if(d>0) atomicOr(&solidMask,1<<k);
    }
    __syncthreads();
    if(solidMask==15) {
        if(t<4) heights[4*i+t]=63;
        return;
    }
    // Project the remaining grid only for corners not already settled.
    int firstMask=solidMask;
    __syncthreads();
    if(t>=32 && t<16*levels && !(firstMask&(1<<((t%16)/4)))) {
        int k=t%16;
        int y=56+8*(t/16);
        grid[k/4][4*(t/16)+(k&3)]=sample(noise,columns[k],xz[k],y,xz[16+k]);
        // At and above the final plane, depth only decreases. Even the
        // maximum possible blended value leaves cheese below zero.
        Column c=columns[k];
        if(t/16==levels-1 && !(c.factor>0 && (depthAt(c.offset,y)+c.jagged)*c.factor< -2.01f))
            atomicOr(possible+k/4,1);
    }
    __syncthreads();
    constexpr int span=(levels-1)*8;
    for(int w=t;w<4*span;w+=blockDim.x) {
        int k=w/span,j=w%span;
        auto p=details::corner(starts,detail,i*4+k);
        int y=56+j;
        if(y>=63 && !(firstMask&(1<<k))) {
            float d=density(grid[k]+4*(j/8),(p.x&3)*.25f,(j&7)*.125f,(p.z&3)*.25f);
            if(d>0) atomicOr(&solidMask,1<<k);
            // A non-solid block may still be water or pressure stone.
            // Above both possible fluid levels the largest pressure
            // gradient is (fluid-y-.5)/2.5. Five blocks up the barrier
            // term is disabled. Any uncertain corner gets a full column.
            if(y<fluid[k] || (y<fluid[k]+5 &&
                double(stack(noise,N_aquifer_barrier,p.x,y*.5,p.z))>(y+.5-fluid[k])/2.5))
                atomicOr(possible+k,1);
        }
    }
    __syncthreads();
    if(t<4 && !(solidMask&(1<<t)) && !possible[t]) atomicOr(&rejectMask,1<<t);
    __syncthreads();
    // A single proven low corner rejects the entire structure. Otherwise
    // -65 marks a column that still needs the exact aquifer simulation.
    if(t<4) heights[4*i+t]=rejectMask?-64:(solidMask&(1<<t))?63:-65;
}