// Compiled by build_village_climate.py with contraction disabled. Accumulate
// each noise stack in Java order, including the double-to-float roundings.
using U = unsigned long long;
__device__ U rot(U x,int n) { return x<<n | x>>(64-n); }
__device__ U mix(U x) {
    x=(x^(x>>30))*0xbf58476d1ce4e5b9ULL;
    x=(x^(x>>27))*0x94d049bb133111ebULL;
    return x^(x>>31);
}
struct Random128 {
    U a,b;
    __device__ Random128(U x,U y): a((x|y)?x:0x9e3779b97f4a7c15ULL),b((x|y)?y:0x6a09e667f3bcc909ULL) {}
    __device__ U next() {
        U v=rot(a+b,17)+a;
        b^=a; a=rot(a,49)^b^(b<<21); b=rot(b,28);
        return v;
    }
    __device__ double offset() { return double(next()>>11)*0x1p-45; }
};
__device__ float ease(float f) { return f*f*f*(f*(f*6-15)+10); }
__device__ float interp(float t,float a,float b) { return a+t*(b-a); }
__device__ double wrap(double x) { return x-floor(x/33554432.0+0.5)*33554432.0; }
// The older ImprovedNoise implementation interpolates its gradients in
// double precision. Newer clients intentionally round each operation.
#if PROFILE <= 2
using Precision=double;
#else
using Precision=float;
#endif
__device__ Precision noiseEase(Precision f) {return f*f*f*(f*(f*6-15)+10);}
__device__ Precision noiseInterp(Precision t,Precision a,Precision b) {return a+t*(b-a);}
struct Perlin {
    unsigned words[64];
    double x,y,z;
    __device__ void init(U seed,Layer l) {
        U s=seed^0x6a09e667f3bcc909ULL;
        Random128 base(mix(s),mix(s+0x9e3779b97f4a7c15ULL));
        U a=base.next(), b=base.next();
        Random128 noise(a^l.name0,b^l.name1);
        if (l.right) { noise.next(); noise.next(); }
        a=noise.next(); b=noise.next();
        Random128 rng(a^l.salt0,b^l.salt1);
        shuffle(rng);
    }
    __device__ void identity() {
        #pragma unroll 8
        for (int i=0;i<64;i++) words[i]=0x03020100u+0x04040404u*i;
    }
    __device__ __noinline__ bool replay(Random128 &rng) {
        bool retry=false;
        x=rng.offset(); y=rng.offset(); z=rng.offset();
        // Fill four identity bytes at a time on little-endian CUDA devices.
        identity();
        auto *p=reinterpret_cast<unsigned char *>(words);
        #pragma unroll 4
        for (int i=0;i<256;i++) {
            unsigned n=256-i;
            U product=U(unsigned(rng.next()))*n;
            while (unsigned(product)<shuffleReject[i]) {
                retry=true;
                product=U(unsigned(rng.next()))*n;
            }
            int j=i+(product>>32);
            unsigned char tmp=p[i]; p[i]=p[j]; p[j]=tmp;
        }
        return retry;
    }
    // Every nextInt rejection threshold is < 256. Track the smallest
    // low product during a straight-line shuffle. If any draw could have
    // failed, restore the original state and apply all vanilla rerolls.
    // The returned flag still triggers ordered replay for blended noise.
    __device__ bool shuffle(Random128 &rng) {
        Random128 original=rng;
        x=rng.offset(); y=rng.offset(); z=rng.offset();
        identity();
        auto *p=reinterpret_cast<unsigned char *>(words);
        unsigned low=~0u;
        #pragma unroll 8
        for (int i=0;i<256;i++) {
            U product=U(unsigned(rng.next()))*unsigned(256-i);
            low=min(low,unsigned(product));
            int j=i+(product>>32);
            unsigned char tmp=p[i]; p[i]=p[j]; p[j]=tmp;
        }
        if(low>=256u) return false;
        rng=original;
        return replay(rng);
    }
    __device__ Precision dot(int i,int j,int k,Precision a,Precision b,Precision c) const {
        const auto *p=reinterpret_cast<const unsigned char *>(words);
        int g=p[(p[(p[i&255]+j)&255]+k)&255]&15;
        // Each of the 16 vanilla gradients has exactly two nonzero
        // coefficients. Select the signed operands without divergent
        // constant-memory lookups (e.g. gradient 14 is -x+y).
        Precision u=g<8?a:b, v=g<4?b:(g==12||g==14)?a:c;
        return ((g&1)?-u:u)+((g&2)?-v:v);
    }
    __device__ Precision sample(double a,double b,double c,double smear=0) const {
        double originalY=b;
        // wrap is the identity inside +/-2^23. The wrap boundary is twice
        // as far away, leaving room even for rounding in x/2^25 + 0.5.
        // Compare the high words of |a|, |b| and |c| in integer registers.
        int largest=max(max(__double2hiint(a)&0x7fffffff,__double2hiint(b)&0x7fffffff),
                        __double2hiint(c)&0x7fffffff);
        if(largest>=0x41600000) { a=wrap(a); b=wrap(b); c=wrap(c); }
        a+=x; b+=y; c+=z;
        int i=int(floor(a)),j=int(floor(b)),k=int(floor(c));
        Precision u=a-i,v=b-j,w=c-k, tx=noiseEase(u),ty=noiseEase(v);
        // limit is in [0,1). At large smear values the integer part of
        // limit/smear + 1e-7 is necessarily zero.
        if (smear!=0 && smear<=1.00001) {
            double frac=b-j;
            double limit=originalY>=0 && originalY<frac ? originalY : frac;
            v=Precision(frac-floor(limit/smear+double(1.e-7f))*smear);
        }
        Precision lo=noiseInterp(ty,noiseInterp(tx,dot(i,j,k,u,v,w),dot(i+1,j,k,u-1,v,w)),
                           noiseInterp(tx,dot(i,j+1,k,u,v-1,w),dot(i+1,j+1,k,u-1,v-1,w)));
        Precision hi=noiseInterp(ty,noiseInterp(tx,dot(i,j,k+1,u,v,w-1),dot(i+1,j,k+1,u-1,v,w-1)),
                           noiseInterp(tx,dot(i,j+1,k+1,u,v-1,w-1),dot(i+1,j+1,k+1,u-1,v-1,w-1)));
        return noiseInterp(noiseEase(w),lo,hi);
    }
};

// Follow Density263.spline with bounded nesting and Java float operation order.
template<int depth>
__device__ float curve(int index,const float *coord) {
    if constexpr(depth==0) return 0; // the generator rejects trees deeper than four
    else {
        Node node=nodes[index];
        float x=coord[node.axis];
        int i=0;
        while(i<node.count && x>=knots[node.start+i].x) ++i;
        Knot l=knots[node.start+max(0,i-1)];
        float left=l.child<0 ? l.val : curve<depth-1>(l.child,coord);
        if(!i || i==node.count) return left+l.slope*(x-l.x);
        Knot r=knots[node.start+i];
        float right=r.child<0 ? r.val : curve<depth-1>(r.child,coord);
        float dx=r.x-l.x,t=(x-l.x)/dx;
        return interp(t,left,right)+t*(1-t)*interp(t,l.slope*dx-(right-left),-r.slope*dx+(right-left));
    }
}
__device__ float folded(float ridges) {
    return (fabsf(fabsf(ridges)-0.6666667f)-0.33333334f)*-3.f;
}
__device__ float offsetAt(const float *coord) { return -0.50375f+curve<4>(OFFSET_ROOT,coord); }
__device__ float depthAt(float offset,int y) { return (1.5f+(y+64)*(-3.f/384))+offset; }
__device__ U penalty(int p,int lo,int hi) {
    if (PROFILE<4) ++hi;
    int d=p>=hi?p-hi+1:max(0,lo-p);
    return U(d)*d;
}

// SURFACE_LOOKUP

// Reuse one permutation per octave across nearby climate samples in
// the same world. Keep the two shifts and axis reductions in Java order.
template<int Count>
__device__ __forceinline__ void climatePoints(const long long *input,int (*point)[5],float (*coords)[4]) {
    __shared__ Perlin noise[LAYERS];
    __shared__ float values[Count][LAYERS], shift[Count][2][6];
    __shared__ double x[Count],z[Count];
    int t=threadIdx.x;
    if(t<LAYERS) noise[t].init(input[0],layers[t]);
    __syncthreads();
    if(t<6*Count) {
        int v=t/6,l=t%6;
        double a=(input[1+2*v]>>2)*layers[l].freq,b=(input[2+2*v]>>2)*layers[l].freq;
        shift[v][0][l]=layers[l].amp*noise[l].sample(a,0,b);
        shift[v][1][l]=layers[l].amp*noise[l].sample(b,a,0);
    }
    __syncthreads();
    if(t<Count) {
        float a=0,b=0;
        for(int i=0;i<6;i++) { a+=shift[t][0][i]; b+=shift[t][1][i]; }
        x[t]=double((input[1+2*t]>>2))+4*a;
        z[t]=double((input[2+2*t]>>2))+4*b;
    }
    __syncthreads();
    for(int i=t;i<Count*(LAYERS-6);i+=blockDim.x) {
        int v=i/(LAYERS-6), l=6+i%(LAYERS-6);
        values[v][l]=layers[l].amp*noise[l].sample(x[v]*layers[l].freq,0,z[v]*layers[l].freq);
    }
    __syncthreads();
    if(t<5*Count) {
        int v=t/5,axis=t%5;
        float sum=0;
        for(int i=starts[axis];i<starts[axis+1];i++) sum+=values[v][i];
        point[v][axis]=int(sum*10000.f);
        if(axis>=2) coords[v][axis-2]=sum;
        if(axis==4) coords[v][3]=folded(sum);
    }
    __syncthreads();
}

// One block per candidate. The first six octaves shift the X and Z coordinates.
// Remaining layers sample the five height-independent climate axes.
extern "C" __global__ void villages(const long long *input,const short *boxes,int *output,int *limits) {
    __shared__ int point[5][5], floorY[5];
    __shared__ float coords[5][4],offsets[5];
    constexpr int nc=sizeof(caves)/sizeof(caves[0]);
    __shared__ U horizontal[5][nc];
    __shared__ U nearest[5][2];
    int t=threadIdx.x;
    input+=11*blockIdx.x;
    climatePoints<5>(input,point,coords);
    // The builder verifies that exactly one surface box attains the
    // minimum distance. For a losing tag only the strict inequality matters.
    if(t<5) {
        U d;
        const short *cell=surfaceCell(boxes,point[t],d);
        int allowed=(cell[0]>>t)&1;
        nearest[t][!allowed]=~0ULL;
        nearest[t][allowed]=d;
    }
    if(!__syncthreads_or(t<5 && nearest[t][1]<=nearest[t][0])) {
        if(!t) output[blockIdx.x]=0;
        return;
    }
    if(!limits && t) return;
    if(limits) {
        if(t<5) {
            floorY[t]=-65;
            if(nearest[t][1]<nearest[t][0]) offsets[t]=offsetAt(coords[t]);
        }
        if(t<5*nc) {
            int v=t/nc,c=t%nc;
            U dist=0;
            for(int i=0;i<5;i++) {
                int k=i==4?10:i*2;
                dist+=penalty(point[v][i],caves[c][k],caves[c][k+1]);
            }
            horizontal[v][c]=dist;
        }
        __syncthreads();
        // Quantized depth need not have a single winning interval. Mark every
        // quart at which a cave wins or ties, then use the highest such quart.
        for(int v=0;v<5;v++) if(t<97 && nearest[v][1]<nearest[v][0]) {
            int y=int(t)*4-64;
            int d=int(depthAt(offsets[v],y)*10000.f);
            U depth0=penalty(d,0,0),depth1=penalty(d,10000,10000);
            U surface=nearest[v][1]+min(depth0,depth1);
            U cave=~0ULL;
            for(int c=0;c<nc;c++)
                cave=min(cave,horizontal[v][c]+penalty(d,caves[c][8],caves[c][9]));
            if(cave<=surface) atomicMax(&floorY[v],y+3);
            // Negative means only caves win. Bits 0 and 1 are the nearest
            // surface groups. On ties retain the vanilla traversal winner
            // as well, so projection can account for the previous leaf.
            int groups=(depth0<=depth1?1:0)|(depth1<=depth0?2:0);
            int verdict=cave<surface?-1:groups;
            if(cave==surface) {
                U ignored;
                const short *cell=surfaceCell(boxes,point[v],ignored);
                int surfaceRank=min((groups&1)?int(cell[2]):8192,(groups&2)?int(cell[3]):8192);
                int rank=8192;
                for(int c=0;c<nc;c++)
                    if(horizontal[v][c]+penalty(d,caves[c][8],caves[c][9])==cave)
                        rank=min(rank,caveRank[c]);
                verdict|=4|(surfaceRank<rank?8:0);
            }
            limits[gridDim.x*5+(blockIdx.x*5+v)*97+t]=verdict;
        }
        __syncthreads();
        if(t<5) limits[blockIdx.x*5+t]=nearest[t][1]<nearest[t][0]?floorY[t]:320;
    }
    if(!t) {
        int mask=0;
        for(int v=0;v<5;v++) {
            if(nearest[v][1]<=nearest[v][0]) mask|=1<<v;
            // Unique surface group, with zero horizontal penalty. The CPU
            // still needs to prove the projected height excludes cave biomes.
            if(nearest[v][1]==0 && nearest[v][0]>0) mask|=32<<v;
        }
        output[blockIdx.x]=mask;
    }
}
