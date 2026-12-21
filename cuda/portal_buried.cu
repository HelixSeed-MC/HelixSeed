
// If aquifers could put fluid or stone above a column's highest density
// block, keep all such surfaces. Every fluid level is either at most sea
// level or capped by the least preliminary height in the cell's stencil.
// The stencil contains (0,0), (-1,0), (0,-1), (-1,-1). Each of the four
// neighbouring cells therefore samples at least one of the nine quarts in
// the lower grid square (cell X and Z jitter are integers in [0,9]).
// This kernel only proves results. portalResolve still evaluates any
// ambiguous supports, ties, variants or submerged surfaces in full.
extern "C" __global__ void portalBuried(const long long *input,int *output,const int *limits) {
    using namespace portal;
    int t=threadIdx.x, code=limits[blockIdx.x];
    int v=(code&15)-1, floorY=(code>>4)-64;
    input+=11*blockIdx.x;
    const long long *shape=input+3;
    int mask=output[blockIdx.x];
    if(!code || mask<=0 || (mask&~17) || (v!=0 && v!=4) || (shape[1]>>32)==0) return;
    int height=int(shape[0]>>32);
    Footprint f={int(shape[0]),int(shape[1]),int(shape[2]),int(shape[3])};
    int cx=f.x(0),cz=f.z(0);
    __shared__ Perlin noise[TOTAL_LAYERS];
    __shared__ Column cols[29];
    // Center at 0..256, then two sets of four 16-block support bands.
    __shared__ Corner grid[132];
    __shared__ int solidTop, maxFluid, lo[2], hi[2], level[2], valid[2], fluidTop, highest, lower;
    __shared__ int support[32];
    if(!t) { solidTop=-65; highest=8; lower=0; fluidTop=-1; maxFluid=63; }
    if(t<32) support[t]=0;
    if(t<2) {lo[t]=320; hi[t]=-1000; level[t]=-49;}
    if(t<TOTAL_LAYERS) noise[t].init(input[0],layers[t]);
    __syncthreads();
    __shared__ int xz[58];
    if(t<20) {
        xz[t]=(f.x(t/4)&~3)+4*(t&1);
        xz[t+29]=(f.z(t/4)&~3)+2*(t&2);
    } else if(t<29) {
        xz[t]=((cx-5)&~15)+4*((t-20)%3);
        xz[t+29]=((cz-5)&~15)+4*((t-20)/3);
    }
    __syncthreads();
    columnsXZ<29>(noise,xz,cols);
    if(t>=20 && t<29) atomicMax(&maxFluid,preliminaryAt(cols[t]));
    __syncthreads();
    // Above the last corner where base might reach -2.01 even the
    // maximum possible blended term leaves cheese negative. The low
    // branch of tunnels can only decrease it. Include that next negative
    // lattice plane in interpolation. A missed floor below the window
    // never counts as a rejection.
    if(t<128) {
        Column c=cols[t&3];
        int y=(t>>2)*8;
        float d=(depthAt(c.offset,y)+c.jagged)*c.factor;
        if(d>=-2.01f) atomicMax(&highest,y+8);
        if(d>=0) atomicMax(&lower,y-32);
    }
    bool retry=t<40 && initBlended(noise,input[0],t);
    if(__syncthreads_or(retry) && !t) initBlended(noise,input[0],-1);
    __syncthreads();
    int center=(highest-lower)/2+4;
    // Start Y is randomized for both buried variants. First bracket the
    // true center surface. No corners have to be projected if the height
    // draw cannot cross a biome boundary before the descent stops at -49.
    if(t<center) {
        int x=(cx&~3)+4*(t&1),z=(cz&~3)+2*(t&2);
        grid[t]=sample(noise,cols[t&3],x,lower+(t/4)*8,z);
    }
    __syncthreads();
    if(t>=lower && t<highest && density(grid+4*((t-lower)/8),(cx&3)*.25f,
                                       (t&7)*.125f,(cz&3)*.25f)>0)
        atomicMax(&solidTop,t);
    // Above both fluid levels the largest possible gradient in pressure
    // is (maxFluid-y-.5)/2.5. Beyond five blocks the barrier is disabled.
    if(t>=maxFluid && t<maxFluid+5 &&
        double(stack(noise,N_aquifer_barrier,cx,t*.5,cz))>(t+.5-maxFluid)/2.5)
        atomicMax(&fluidTop,t);
    __syncthreads();
    // Above y=255 all lattice densities are negative. Preliminary height
    // cannot exceed 248 either. The true top is between solidTop and upper.
    if(solidTop<0 || solidTop-height< -49) return;
    if(v==0 && floorY<=-49) {
        if(!t) output[blockIdx.x]=mask|256;
        return;
    }
    int upper=max(solidTop,max(fluidTop,maxFluid-1));
    // A different height changes the bound passed to Random.nextInt.
    // Test every possible bound, including rerolls. Endpoints alone can
    // miss a low starting Y even on a nearly flat surface.
    if(t+solidTop<=upper) {
        Random48 r(input[0]);
        U mx=r.nextLong(),mz=r.nextLong();
        U seed=U(input[1]>>4)*mx ^ U(input[2]>>4)*mz ^ U(input[0]);
        for(int i=0;i<2;i++) if(mask&(1<<(4*i))) {
            int start=initialY(seed,4*i,solidTop+t,height);
            atomicMin(&lo[i],start);
            atomicMax(&hi[i],start);
        }
    }
    __syncthreads();
    // Find the lowest level at which the biome verdict stays the same
    // all the way up to the highest possible starting Y.
    const int *tags=limits+gridDim.x+blockIdx.x*97;
    for(int i=0;i<2;i++) if(mask&(1<<(4*i))) {
        int last=(hi[i]>>2)+16;
        int bit=1<<(4*i);
        if(t==0) valid[i]=(tags[last]&bit)!=0;
        if(t>=3 && t<=last && ((tags[t]^tags[last])&bit))
            atomicMax(&level[i],4*t-60);
    }
    __syncthreads();
    // An opaque support at any height in this band is enough. Regardless
    // of the actual draw the search cannot descend past the witness.
    if(t<96) {
        int i=t/48,col=(t%48)/12+1;
        if(level[i]>-49 && level[i]<=lo[i]) {
            int x=(f.x(col)&~3)+4*(t&1),z=(f.z(col)&~3)+2*(t&2);
            int y=(level[i]&~7)+(t%12)/4*8;
            grid[t]=sample(noise,cols[4*col+(t&3)],x,y,z);
        }
    }
    __syncthreads();
    if(t<128) {
        int i=t/64,col=(t%64)/16+1,off=t%16;
        int x=f.x(col),z=f.z(col),h=(level[i]&~7)+off;
        if(level[i]>-49 && h>=level[i] && h<=lo[i] &&
           solid(grid+48*i+12*(col-1)+4*(off/8),(x&3)*.25f,(off&7)*.125f,(z&3)*.25f))
            atomicAdd(&support[16*i+off],1);
    }
    __syncthreads();
    if(t<32 && support[t]>=3) atomicMin(&level[t/16],-49);
    __syncthreads();
    if(!t) {
        int failed=0;
        for(int i=0;i<2;i++) {
            int bit=1<<(4*i);
            if((mask&bit) && level[i]<=-49) {
                if(valid[i]) {
                    output[blockIdx.x]=mask|(bit<<8);
                    return;
                }
                failed|=bit;
            }
        }
        if(failed==mask) output[blockIdx.x]=-2;
    }
}
