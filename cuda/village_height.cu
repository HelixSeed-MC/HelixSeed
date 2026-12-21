// A single solid block at or above the threshold proves a lower bound
// for both ocean-floor and world-surface heightmaps. Absence of a witness
// always leaves the exact column calculation to the caller.
template<bool Aligned=false>
__device__ __forceinline__ bool heightWitness(U seed,int x,int z,int minimum,const long long *cached=nullptr) {
    using namespace terrain;
    constexpr int corners=Aligned?2:8, octaves=AQUIFER_START-DENSITY_START;
    static_assert(octaves>=40 && sizeof(densityAxes)==octaves);
    __shared__ Perlin noise[TOTAL_LAYERS];
    __shared__ Column columns[4];
    __shared__ Corner grid[8];
    __shared__ float terms[corners*(octaves+1)];
    __shared__ int xz[8];
    int t=threadIdx.x;
    if constexpr(Aligned) {
        // A chunk center lies on the quart lattice. The climate pass has
        // already sampled the exact XZ point needed for both Y planes.
        float jag=__int_as_float(int(cached[7]));
        if(t<octaves) noise[DENSITY_START+t].init(seed,layers[DENSITY_START+t]);
        if(jag!=0 && t>=64 && t<96) noise[t-64+LAYERS].init(seed,layers[t-64+LAYERS]);
        __syncthreads();
        if(jag!=0 && t<32) {
            double f=layers[LAYERS+t].freq;
            terms[t]=layers[LAYERS+t].amp*noise[LAYERS+t].sample(x*1500.*f,0,z*1500.*f);
        }
        __syncthreads();
        if(!t) {
            if(jag!=0) {
                float sum=0;
                for(int j=0;j<32;j++) sum+=terms[j];
                jag*=sum<0?sum*.5f:sum;
            }
            columns[0]={__int_as_float(int(cached[6])),__int_as_float(int(cached[6]>>32)),jag};
        }
        __syncthreads();
    } else {
        initHeight(noise,seed,t);
        if(t<4) {
            xz[t]=(x&~3)+4*(t&1);
            xz[t+4]=(z&~3)+2*(t&2);
        }
        __syncthreads();
        columnsXZ<4>(noise,xz,columns);
    }
    bool initialized=false;
    int i=t%corners, col=Aligned?0:(i&3);
    int px=Aligned?x:xz[col],pz=Aligned?z:xz[4+col];
    // Distribute independent octaves across the block for one 4x8x4
    // cell. Octave sums and interpolation retain the exact Java order.
    #pragma unroll 1
    for(int pass=0;pass<6;pass++) {
        int base=(minimum&~7)+pass*8;
        int y=base+(Aligned?i:i/4)*8;
        bool use=needsBlended(columns[col],y);
        if(__syncthreads_or(use)) {
            if(!initialized) {
                bool retry=t<40 && initBlended(noise,seed,t);
                if(__syncthreads_or(retry) && !t) initBlended(noise,seed,-1);
                __syncthreads();
                initialized=true;
            }
            constexpr double sx=684.412*.25,sy=684.412*.125,smear=sy*8;
            if(use) for(int r=t;r<corners*40;r+=blockDim.x) {
                int l=r/corners;
                bool mid=l>=32;
                int k=mid?l-32:l%16;
                double f=1./(1<<k);
                float w=float((mid?12.75/255.:double(.99998474f)/65535.)*(1<<k));
                terms[r]=w*noise[l].sample(px*(mid?sx/80:sx)*f,y*(mid?sy/160:sy)*f,
                                           pz*(mid?sx/80:sx)*f,(mid?smear/160:smear)*f);
            }
            __syncthreads();
            if(t<corners && use) {
                float q=0,lo=0,hi=0;
                for(int l=32;l<40;l++) q+=terms[l*corners+i];
                q=clampf(q+.5f,0,1);
                for(int l=0;l<16;l++) lo+=terms[l*corners+i];
                for(int l=16;l<32;l++) hi+=terms[l*corners+i];
                terms[corners*octaves+i]=q==1?hi:q==0?lo:interp(q,lo,hi);
            }
            __syncthreads();
        }
        for(int r=t;r<corners*octaves;r+=blockDim.x) {
            int l=r/corners;
            Scale scale=terrainScale(densityAxes[l]);
            if(scale.horizontal==0) continue;
            const Layer &layer=layers[DENSITY_START+l];
            double f=layer.freq;
            terms[r]=layer.amp*noise[DENSITY_START+l].sample(
                px*scale.horizontal*f,y*scale.vertical*f,pz*scale.horizontal*f);
        }
        __syncthreads();
        // Replicate the two samples across the zero-weight horizontal
        // neighbours so the interpolation and sign test stay identical.
        if(t<8) grid[t]=sample<corners>(noise,columns[col],px,base+(t/4)*8,pz,terms+(Aligned?t/4:t));
        __syncthreads();
        bool hit=t<8 && base+t>=minimum && base+t<256 &&
                 solid(grid,(x&3)*.25f,t*.125f,(z&3)*.25f);
        if(__syncthreads_or(hit)) return true;
    }
    return false;
}

// bits 0..4: possible, 5..9: eligible for the CPU height shortcut,
// 10..14: valid at every remaining possible height.
extern "C" __global__ void __launch_bounds__(256,3) villageHeight(
        const long long *input,int *output,const int *limits) {
    int t=threadIdx.x;
    input+=11*blockIdx.x;
    limits+=5*blockIdx.x;
    int mask=output[blockIdx.x];
    if(!mask) return;
    int todo=0,certain=0;
    for(int v=0;v<5;v++) {
        // At -55 the aquifer always supplies lava in any non-solid
        // voxel. WORLD_SURFACE_WG is therefore at least -54.
        if(limits[v]<=-55) certain|=1<<v;
        else if(limits[v]<256) todo|=1<<v;
    }
    if(todo) {
        // Nearly every placement has only one possible style. Leave any
        // other style pending for villageResolve, which checks all of them.
        int v=__ffs(todo)-1;
        int x=int(input[1+2*v]),z=int(input[2+2*v]);
        if(heightWitness(input[0],x,z,limits[v])) certain|=1<<v;
    }
    if(!t) output[blockIdx.x]=mask|(certain<<10);
}
