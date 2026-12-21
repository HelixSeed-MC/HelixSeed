// Concentric rings use a 57 by 57 quart search at Y=0, centred on chunk +8.
// Amortize each octave's permutation over an entire tile of the same world.
namespace stronghold {
constexpr int nc=sizeof(caves)/sizeof(caves[0]);
static_assert(nc<=6,"stronghold tie mask must fit in eight bits");
constexpr unsigned rankMask=8191, preferred=8192;

__device__ U nearest(const short *boxes,const int *point,int depth) {
    U base;
    const short *cell=surfaceCell(boxes,point,base);
#if PROFILE < 4
    // Older parameter spans include both endpoints. A boundary quart may
    // belong to several adjacent surface boxes, including opposite preferences.
    bool edge=false;
    for(int k=0;k<5;k++){
        int j=k==4?10:k*2;
        auto b=filterLeaves3[cell[2]];
        if(point[k]==b[j] || point[k]==b[j+1])edge=true;
    }
    if(edge){
        U code=1ULL<<63, distance=~0ULL;
        int ties=0;
        for(int i=0;i<int(sizeof(filterLeaves3)/sizeof(filterLeaves3[0]));i++){
            auto b=filterLeaves3[i];
            U d=penalty(depth,b[8],b[9]);
            for(int k=0;k<5;k++){
                int j=k==4?10:k*2;
                d+=penalty(point[k],b[j],b[j+1]);
            }
            if(d>distance)continue;
            unsigned leaf=i|ringPreferred[b[12]]*preferred;
            if(d<distance){
                distance=d;
                ties=0;
                code=(1ULL<<63)|leaf;
            }else if(ties<3){
                code|=U(leaf+1)<<(16+15*ties++);
            }else code|=1ULL<<62;
        }
        return code;
    }
#endif
    U best=~0ULL;
    unsigned order=rankMask+1, mask=0, allowed=0;
    for(int i=0;i<nc+2;++i) {
        int c=i-2;
        U distance;
        if(i<2) distance=base+penalty(depth,i*10000,i*10000);
        else {
            distance=penalty(depth,caves[c][8],caves[c][9]);
            for(int j=0;j<5;++j) {
                int k=j==4?10:j*2;
                distance+=penalty(point[j],caves[c][k],caves[c][k+1]);
            }
        }
        if(distance<best) {
            best=distance; mask=0; order=rankMask+1;
        }
        if(distance==best) {
            mask|=1u<<i;
            unsigned rank=i<2?cell[2+i]:caveRank[c];
            if(rank<order) {
                order=rank;
                allowed=i<2?bool(cell[1]&2048):!deepDark[c];
            }
        }
    }
    // A previous leaf can win only an exact tie. Keep the two surface
    // identities because neighbouring quarts need not share the same box.
    U result=order|(allowed*preferred);
    if(mask&(mask-1)) result|=U(mask)<<16 | U(cell[2])<<24 | U(cell[3])<<37 | U(bool(cell[1]&2048))<<50;
    return result;
}

__device__ bool retains(U code,unsigned previous) {
    if(code>>63){
        if((code&rankMask)==previous)return true;
        for(int k=0;k<3;k++){
            unsigned entry=(code>>(16+15*k))&32767;
            if(entry && ((entry-1)&rankMask)==previous)return true;
        }
        return false;
    }
    unsigned ties=(code>>16)&255;
    if((ties&1) && ((code>>24)&rankMask)==previous) return true;
    if((ties&2) && ((code>>37)&rankMask)==previous) return true;
    for(int c=0;c<nc;++c)
        if((ties&(4u<<c)) && caveRank[c]==previous) return true;
    return false;
}

__device__ unsigned candidate(U code,int i) {
    if(i<2) return unsigned((code>>(24+13*i))&rankMask)|(((code>>50)&1)*preferred);
    return unsigned(caveRank[i-2])|(!deepDark[i-2]*preferred);
}

// Pick the final chunk for a specified initial leaf. Vanilla keeps the
// previous leaf only while it is still one of the nearest entries.
__device__ int selectChunk(U fork,const U *codes,unsigned leaf) {
    portal::Random48 rng(fork);
    int found=0, chosen=HELIX_RING_POINTS/2;
    for(int i=0;i<HELIX_RING_POINTS;++i) {
        U code=codes[i];
        if((code>>62)==3)return -1;
        if(!(code>>16)) leaf=unsigned(code);
        else if(i && !retains(code,leaf&rankMask)) leaf=unsigned(code)&65535;
        if(!(leaf&preferred)) continue;
        if(++found==1 || rng.pick(found)==0) chosen=i;
    }
    // Chunks -7..7 along each axis relative to the nominal chunk.
    int x=(chosen%HELIX_RING_WIDTH+2)/4, z=(chosen/HELIX_RING_WIDTH+2)/4;
    return x+16*z;
}
}

extern "C" __global__ void ringSamples(const HelixRing264 *in,const short *boxes,U *codes) {
    __shared__ Perlin noise[LAYERS];
    unsigned t=threadIdx.x, row=blockIdx.y;
    if(t<LAYERS) noise[t].init(in[row].seed,layers[t]);
    __syncthreads();
    int i=blockDim.x*blockIdx.x+t;
    if(i>=HELIX_RING_POINTS) return;
    double x=in[row].x/4+2+i%HELIX_RING_WIDTH-28;
    double z=in[row].z/4+2+i/HELIX_RING_WIDTH-28;
    Precision dx=0,dz=0;
    for(int l=0;l<6;++l) {
        double a=x*layers[l].freq,b=z*layers[l].freq;
        dx+=Precision(layers[l].amp*noise[l].sample(a,0,b));
        dz+=Precision(layers[l].amp*noise[l].sample(b,a,0));
    }
    x+=4*dx; z+=4*dz;
    float coord[4];
    int point[5];
    #pragma unroll
    for(int a=0;a<5;++a) {
        Precision v=0;
        for(int l=starts[a];l<starts[a+1];++l) {
            double f=layers[l].freq;
            v+=Precision(layers[l].amp*noise[l].sample(x*f,0,z*f));
        }
        point[a]=int(float(v)*10000.f);
        if(a>=2) coord[a-2]=v;
    }
    coord[3]=folded(coord[2]);
    int depth=int(depthAt(offsetAt(coord),0)*10000.f);
    codes[row*HELIX_RING_POINTS+i]=stronghold::nearest(boxes,point,depth);
}

// Process quarts in the same order as BiomeSource.findBiomeHorizontal.
// Reservoir sampling consumes no draw for the first preferred biome.
extern "C" __global__ void ringSelect(const HelixRing264 *in,const U *codes,int *out,int n) {
    unsigned row=blockIdx.x*blockDim.x+threadIdx.x;
    if(row>=n) return;
    auto p=in[row];
    codes+=row*HELIX_RING_POINTS;
    U first=codes[0];
    unsigned leaf=unsigned(first)&65535;
    int choice=stronghold::selectChunk(p.fork,codes,leaf);
    int x=p.x+16*((choice&15)-7),z=p.z+16*((choice>>4)-7);
    // The incoming biome history is unknown. A tied first quart can use
    // the fast path only if every possible previous winner gives the same chunk.
    if(choice<0)x=0x7fffffff;
    else if(first>>63){
        for(int k=0;k<3;k++){
            unsigned entry=(first>>(16+15*k))&32767;
            if(entry && stronghold::selectChunk(p.fork,codes,entry-1)!=choice)x=0x7fffffff;
        }
    }else for(unsigned ties=(first>>16)&255;ties;ties&=ties-1) {
        unsigned alternate=stronghold::candidate(first,__ffs(ties)-1);
        if(alternate!=leaf && stronghold::selectChunk(p.fork,codes,alternate)!=choice) {
            x=0x7fffffff;
            break;
        }
    }
    out[2*row]=x;
    out[2*row+1]=z;
}
