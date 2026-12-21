// Ordinary generation needs only a world seed and the chunk's block
// coordinates on the host. Expand this into the same eleven words used by
// the full classifier. Both paths share the climate and projection kernels.
namespace presence {
using portal::Random48;
__device__ __forceinline__ HelixStart264 draw(U seed,HelixRegion264 r) {
    Random48 random(seed+r.salt);
    int x=random.pick(r.bound);
    if(r.tag==4096 || r.tag==8192 || r.tag==HELIX_END_CITY_264) {
        x=(x+random.pick(r.bound))/2;
        int z=random.pick(r.bound);
        z=(z+random.pick(r.bound))/2;
        return {seed,r.x+16*x,r.z+16*z};
    }
    return {seed,r.x+16*x,r.z+16*random.pick(r.bound)};
}

__device__ void village(long long *input, Random48 feature, int x, int z) {
    unsigned rotation=feature.pick(4);
    #pragma unroll
    for(int v=0;v<5;v++) {
        Random48 draw=feature;
        int slot=townBegin[v]+draw.pick(townBegin[v+1]-townBegin[v]);
        int dx=townPiece[slot][rotation&1]-1;
        int dz=townPiece[slot][1-(rotation&1)]-1;
        if(rotation==1 || rotation==2) dx=-dx;
        if(rotation>=2) dz=-dz;
        // Jigsaw's integer center truncates towards zero across the origin.
        input[1+2*v]=(2LL*x+dx)/2;
        input[2+2*v]=(2LL*z+dz)/2;
    }
}
__device__ void portalShape(long long *shape, Random48 r, int x, int z, bool setup) {
    bool buried=setup && r.unit()<.5f;
    bool giant=r.unit()<.05f;
    auto size=portalSize[(giant?10:0)+r.pick(giant?3:10)];
    int rotation=r.pick(4);
    bool mirror=r.unit()>=.5f;
    int px=size[0]/2,pz=size[2]/2;
    int a=(mirror?-1:1)*(size[0]-1),b=size[2]-1;
    switch(rotation) {
        case 1: x+=px+pz; z+=pz-px; {int s=a; a=-b; b=s;} break;
        case 2: x+=2*px; z+=2*pz; a=-a; b=-b; break;
        case 3: x+=px-pz; z+=px+pz; {int s=a; a=b; b=-s;} break;
    }
    shape[0]=unsigned(min(x,x+a))|(U(size[1])<<32);
    shape[1]=unsigned(min(z,z+b))|(U(buried)<<32);
    shape[2]=max(x,x+a);
    shape[3]=max(z,z+b);
}

// Mirrors DirectGeneration264::start_point for one-region biome checks.
// Jigsaw templates rotate before the integer midpoint is taken. In
// particular, the division must truncate towards zero for negative starts.
__device__ void start(long long *row,Random48 feature,int x,int z,int tag) {
    constexpr int city=1,trial=2,camp=16,mansion=8192,trail=16384,outpost=32768;
    row[3]=tag;
    row[4]=0;
    if(tag==mansion) {
        row[1]=x+7;
        row[2]=z+7;
        row[4]=HELIX_MANSION_PROJECT_264;
        row[5]=feature.pick(4);
        return;
    }
    if(tag!=city && tag!=trial && tag!=camp && tag!=trail && tag!=outpost) {
        row[1]=(x&~15)+8;
        row[2]=(z&~15)+8;
        return;
    }
    row[4]=tag==city ? -27 : tag==trial ? feature.pick(21)-40 : tag==trail ? -14 : 1;
    int rotation=feature.pick(4);
    int dx=tag==city ? -9 : tag==trial ? 18 : tag==outpost ? 15 : 0;
    if(tag==trail) dx=feature.pick(5)<2 ? 4 : 6;
    int dz=tag==city ? 0 : dx;
    if(tag==camp) {
        int tent=feature.pick(10);
        dx=tent==2 || tent==7 ? 5 : 7;
        dz=7;
    }
    if(rotation&1) { int tmp=dx; dx=dz; dz=tmp; }
    if(rotation==1 || rotation==2) dx=-dx;
    if(rotation>=2) dz=-dz;
    row[1]=(2LL*x+dx)/2;
    row[2]=(2LL*z+dz)/2;
}
}
extern "C" __global__ void preparePresence(const HelixStart264 *in, long long *records, int count, int village, HelixRegion264 region) {
    int t=blockIdx.x*blockDim.x+threadIdx.x;
    if(t>=count) return;
    HelixStart264 q;
    if(region.bound) {
        q=presence::draw(reinterpret_cast<const U *>(in)[t],region);
    } else q=in[t];
    portal::Random48 random(q.seed);
    U mx=random.nextLong(), mz=random.nextLong();
    portal::Random48 feature(q.seed ^ (U(q.x/16)*mx) ^ (U(q.z/16)*mz));
    long long *row=records+11*t;
    row[0]=q.seed;
    if(region.tag) presence::start(row,feature,q.x,q.z,region.tag);
    else if(village) presence::village(row,feature,q.x,q.z);
    else {
        row[1]=q.x;
        row[2]=q.z;
        presence::portalShape(row+3,feature,q.x,q.z,true);
        presence::portalShape(row+7,feature,q.x,q.z,false);
    }
}
