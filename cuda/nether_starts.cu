// The Nether uses Java's legacy random source, including for its two
// climate stacks. Offset and gradient sampling are shared with the Overworld.
namespace legacy264 {
using portal::Random48;

__device__ U advance(U state,int layers) {
    return (state*legacySteps[layers][0]+legacySteps[layers][1])&0xffffffffffffULL;
}

__device__ double offset(Random48 &rng) {
    U hi=U(rng.next(26))<<27;
    return double(hi+rng.next(27))*0x1p-45;
}

// A null destination still consumes all the random draws of octave zero.
__device__ __noinline__ bool build(Random48 &rng,Perlin *p) {
    U expected=advance(rng.state,1);
    double x=offset(rng),y=offset(rng),z=offset(rng);
    if(p) {
        p->x=x; p->y=y; p->z=z;
        p->identity();
    }
    #pragma unroll 4
    for(int i=0;i<256;i++) {
        int j=i+rng.pick(256-i);
        if(p) {
            unsigned char *a=reinterpret_cast<unsigned char *>(p->words);
            unsigned char v=a[i]; a[i]=a[j]; a[j]=v;
        }
    }
    return rng.state!=expected;
}

__device__ void climateReplay(U seed,Perlin *p) {
    Random48 r(seed);
    for(int k=0;k<4;k+=2) {
        build(r,nullptr);
        r.state=advance(r.state,5);
        build(r,p+k+1);
        build(r,p+k);
    }
}

// One thread per octave. Any rejection in an earlier octave changes all
// subsequent permutations. In that case replay the stack in Java order.
__device__ void terrain(U seed,Perlin *noise) {
    int t=threadIdx.x;
    bool retry=false;
    if(t<40) {
        Random48 r(seed);
        r.state=advance(r.state,t);
        retry=build(r,noise+t);
    }
    if(__syncthreads_or(retry) && !t) {
        Random48 r(seed);
        for(int i=0;i<40;i++) build(r,noise+i);
    }
    __syncthreads();
}

__device__ float blended(const Perlin *p,int x,int y,int z,double sx,double sy,double fy,double smear) {
    float q=0,lo=0,hi=0;
    #pragma unroll 1
    for(int i=0;i<8;i++) {
        double f=1.0/(1<<i);
        q+=float(12.75/255.0*(1<<i))*p[i+32].sample(x*(sx/80)*f,y*(sy/fy)*f,z*(sx/80)*f,(smear/fy)*f);
    }
    q=fmaxf(0.f,fminf(1.f,q+.5f));
    #pragma unroll 1
    for(int i=0;i<16;i++) {
        double f=1.0/(1<<i);
        float a=float(double(.99998474f)/65535.0*(1<<i));
        if(q<1) lo+=a*p[i].sample(x*sx*f,y*sy*f,z*sx*f,smear*f);
        if(q>0) hi+=a*p[i+16].sample(x*sx*f,y*sy*f,z*sx*f,smear*f);
    }
    return q==0?lo:q==1?hi:interp(q,lo,hi);
}
__device__ Random48 feature(HelixStart264 p) {
    Random48 world(p.seed);
    U mx=world.nextLong(),mz=world.nextLong();
    return Random48(p.seed^(U(p.x/16)*mx)^(U(p.z/16)*mz));
}

__device__ HelixStart264 source(const HelixStart264 *in,HelixRegion264 r,int row) {
    return r.bound?presence::draw(reinterpret_cast<const U *>(in)[row],r):in[row];
}
}

namespace nether264 {
using namespace legacy264;

__device__ int fossil(HelixStart264 &p) {
    auto random=feature(p);
    p.x+=random.pick(16);
    p.z+=random.pick(16);
    return 32+random.pick(94);
}

__device__ bool bastion(HelixStart264 &p) {
    auto random=feature(p);
    auto pick=random;
    if(pick.pick(5)<2) return false;
    int rotation=random.pick(4),index=random.pick(4);
    int dx=index==0?45:index==1?29:index==2?37:15;
    int dz=index==0?45:index==1?47:index==2?37:31;
    if(rotation&1) { int tmp=dx; dx=dz; dz=tmp; }
    if(rotation==1 || rotation==2) dx=-dx;
    if(rotation>=2) dz=-dz;
    p.x=(2LL*p.x+dx)/2;
    p.z=(2LL*p.z+dz)/2;
    return true;
}

__device__ int classify(int t,int h,bool fossil,bool fortress) {
    // All five distances contain t*t+h*h. The remaining terms are linear
    // and compare exactly after the same 1/10000 quantization as vanilla.
    int soul=25000000+10000*h,basalt=28062500+10000*t;
    int other=min(0,min(16000000-8000*t,39062500-10000*h));
    int wanted=fossil?soul:basalt;
    other=min(other,fossil?basalt:soul);
    if(wanted==other) return -1;
    if(fossil) return wanted<other?2:0;
    return int((wanted<other)==fortress);
}
}

// Six initializations per climate axis: two discarded octave-zero
// permutations and two pairs of active octaves. Each half warp owns a row.
extern "C" __global__ void netherClimate(const HelixStart264 *in,int *out,int n,HelixRegion264 region) {
    using namespace nether264;
    __shared__ Perlin p[8][8];
    __shared__ float terms[8][8];
    int row=threadIdx.x/16,i=blockIdx.x*8+row;
    int lane=threadIdx.x&15,axis=lane/8,k=lane%8;
    bool isFossil=region.tag==HELIX_FOSSIL_264;
    bool fortress=region.tag==HELIX_FORTRESS_264;
    bool active=i<n;
    HelixStart264 s={};
    if(active) {
        s=source(in,region,i);
        active=isFossil?fossil(s)>33:bastion(s);
    }
    U seed=s.seed+axis;
    bool retry=false;
    auto *stack=p[row]+4*axis;
    if(active && k<6) {
        int step=k<4?7+8*(k/2)-(k&1):8*(k-4);
        Random48 rng(seed);
        rng.state=legacy264::advance(rng.state,step);
        retry=legacy264::build(rng,k<4?stack+k:nullptr);
    }
    unsigned replays=__ballot_sync(~0u,retry);
    if(!k && ((replays>>(threadIdx.x&24))&255u))
        legacy264::climateReplay(seed,stack);
    __syncwarp();
    if(active && k<4) {
        double f=(k>=2?1.0181268882175227:1.0)/(k&1?64:128);
        float amp=(k&1?1.f/3:2.f/3)*NETHER_AMP;
        terms[row][4*axis+k]=amp*stack[k].sample((s.x>>2)*f,0,(s.z>>2)*f);
    }
    __syncwarp();
    if(!lane && i<n) {
        int answer=int(fortress);
        if(active) {
            float temperature=0,humidity=0;
            for(int j=0;j<4;j++) {
                temperature+=terms[row][j];
                humidity+=terms[row][4+j];
            }
            answer=classify(int(temperature*10000.f),int(humidity*10000.f),isFossil,fortress);
        }
        out[i]=answer;
    }
}

extern "C" __global__ void fossilFloor(const HelixStart264 *in,int *out,HelixRegion264 region) {
    int t=threadIdx.x,i=blockIdx.x;
    // A climate tie cannot create a fossil without a valid floor.
    // Defer only ties whose outcome depends on the biome winner.
    __shared__ int verdict;
    if(!t) verdict=out[i];
    __syncthreads();
    if(!verdict) return;
    auto s=legacy264::source(in,region,i);
    int start=nether264::fossil(s);
    __shared__ Perlin noise[40];
    __shared__ float grid[13][4];
    __shared__ int solid[96];
    legacy264::terrain(s.seed,noise);
    if(t<52) {
        int x=(s.x&~3)+4*(t&1),z=(s.z&~3)+2*(t&2),y=32+8*(t/4);
        constexpr double sx=684.412*.25,sy=684.412*.375;
        float d=legacy264::blended(noise,x,y,z,sx,sy,60,8*sy);
        if(y>104) {
            float a=1.f+(y-104)*(-1.f/24);
            d=a==0?.9375f:interp(a,.9375f,d);
        }
        grid[t/4][t%4]=d*.64f;
    }
    __syncthreads();
    // Above sea level a positive squeezed density is solid, otherwise air.
    if(t<96) {
        int j=t/8;
        float x=(s.x&3)*.25f,y=(t&7)*.125f,z=(s.z&3)*.25f;
        float a=interp(y,interp(x,grid[j][0],grid[j][1]),interp(x,grid[j+1][0],grid[j+1][1]));
        float b=interp(y,interp(x,grid[j][2],grid[j][3]),interp(x,grid[j+1][2],grid[j+1][3]));
        solid[t]=interp(z,a,b)>0;
    }
    __syncthreads();
    int found=__syncthreads_or(t>0 && t+32<start && solid[t] && !solid[t+1]);
    if(!t) out[i]=!found?0:verdict<0?-1:1;
}
