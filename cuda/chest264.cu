// Projection for the separate GPU preview. Columns include carving, village
// terrain adjustment and ice. Later feature writes can still change a chest.
// Never use a projected positive as a decorated block entity in exact mode.
namespace chest {
using portal::Random48;
using portal_loot::javaLong;
using portal_loot::stream;
__device__ Random128 feature(U seed,int x,int z,int index) {
    auto world=stream(seed);
    U mx=javaLong(world)|1,mz=javaLong(world)|1;
    return stream(((U(x&~15)*mx+U(z&~15)*mz)^seed)+index);
}
__device__ int three(Random128 &f) {
    unsigned v;
    do v=f.next()>>33; while(v>=2147483646U);
    return v%3;
}
__device__ void treasure(U seed,int *counts) {
    Random48 r(seed);
    counts[0]=1;
    for(int i=5+r.pick(4);i;--i) {
        int p=r.pick(35),k=p<20?1:p<30?2:3;
        counts[k]+=1+r.pick(k==3?2:4);
    }
    for(int i=1+r.pick(3);i;--i) {
        int k=4+r.pick(15)/5;
        counts[k]+=(k==4?4:1)+r.pick(k==5?2:5);
    }
    if(r.pick(2)) counts[7+r.pick(3)]++;
    for(int i=0;i<2;++i) {
        int k=10+r.pick(2);
        counts[k]+=2+r.pick(3);
    }
    counts[12]=r.pick(3);
    int p=r.pick(185);
    if(p>=148) counts[p<168?13:p<178?14:p<183?15:16]++;
}
__constant__ unsigned char weight[]={5,15,15,15,25,25,25,20,15,15,10,5,20,20,2};
__constant__ unsigned char lo[]={1,1,2,1,4,1,3,1},span[]={3,5,6,3,3,3,5,5};
__constant__ unsigned char enchant[]={4,4,4,4,4,3,1,3,3,5,5,5,2,2,3,3,5,1,3,3,5,2,1,1,3,3,3,5,3,1,1,3,4,5,4,3,1,1,2,1};
__constant__ int second[]={4,15,6,16,17};
__device__ void pyramid(U seed,int *counts) {
    Random48 r(seed);
    for(int i=2+r.pick(3);i;--i) {
        int w=r.pick(247),k=0;
        if(w>=232) continue;
        while(w>=weight[k]) w-=weight[k++];
        counts[k]+=k<8?lo[k]+r.pick(span[k]):1;
        if(k==12) {
            int m=enchant[r.pick(40)];
            if(m>1) r.pick(m);
        }
    }
    for(int i=0;i<4;i++) {
        int k=second[r.pick(50)/10];
        counts[k]+=1+r.pick(8);
    }
    if(r.pick(7)==6) counts[18]+=2;
}
__device__ void wreck(U seed,int *counts) {
    Random48 r(seed);
    for(int i=3+r.pick(4);i;--i) {
        int w=r.pick(150),k=w<90?0:w<100?1:w<140?2:w<145?3:4;
        counts[k]+=k<3?1+r.pick(5):1;
    }
    for(int i=2+r.pick(4);i;--i) {
        int w=r.pick(80);
        counts[w<50?5:w<60?6:7]+=1+r.pick(10);
    }
}
// Rotated template corners and markers. The marker order determines how
// many loot seeds were drawn in the treasure chest's own chunk.
struct Hull { int depth,height,tx,ty,tz,mx,mz,sx,sz,prior; };
__constant__ Hull hulls[]={
    {28,21,6,4,24,5,18,4,9,2},{28,9,2,2,24,3,17,4,8,0},{},{16,9,2,2,12,3,5,0,0,0},
    {28,9,3,2,24,6,19,5,8,0},{},{17,9,3,2,13,6,8,0,0,0},
    {28,9,6,4,24,5,18,4,8,2},{},{16,9,6,4,12,5,6,0,0,1}
};
__constant__ int beachIndex[]={0,4,5,6,7,8,9,0,7,8,9};
struct Point { int x,z; };
__device__ Point move(int x,int z,int a,int b,int rot) {
    a-=4; b-=15;
    if(rot&1) { int tmp=a; a=-b; b=tmp; }
    if(rot&2) { a=-a;b=-b; }
    return {x+4+a,z+15+b};
}
__device__ bool same(Point a,Point b) {
    return (a.x>>4)==(b.x>>4) && (a.z>>4)==(b.z>>4);
}
struct Layout {int x,z,w,d,dx,dz,dy,tag;};
}
extern "C" __global__ void chestLayout(const HelixStart264 *points,int tag,int *out,
                                         chest::Layout *layouts,int n) {
    using namespace chest;
    int i=blockIdx.x*blockDim.x+threadIdx.x;
    if(i>=n) return;
    auto q=points[i];
    int x=q.x&~15,z=q.z&~15;
    out+=24*i;
    for(int j=0;j<24;j++) out[j]=0;
    int *counts=out+4;
    Layout l={x,z,0,0,0,0,0,tag};
    out[0]=1;
    if(tag==32) {
        l.x+=9;l.z+=9;l.w=l.d=1;
        auto f=feature(q.seed,x,z,30000);
        U s=javaLong(f);
        if(s) treasure(s,counts); else out[0]=-1;
    } else if(tag==128) {
        l.w=l.d=21; l.dx=l.dz=10;
        auto f=feature(q.seed,x,z,40019);
        l.dy=-11-three(f);
        for(int j=0;j<4;j++) {
            U s=javaLong(f);
            if(s) pyramid(s,counts); else out[0]=-1;
        }
    } else {
        bool beach=tag==65;
        Random48 r(q.seed);
        U mx=r.nextLong(),mz=r.nextLong();
        Random48 draw(q.seed^(U(x>>4)*mx)^(U(z>>4)*mz));
        int rot=draw.pick(4);
        Hull h=hulls[beach?beachIndex[draw.pick(11)]:draw.pick(20)%10];
        if(!h.depth) { out[0]=0; layouts[i]=l;return; }
        auto p=move(x,z,h.tx,h.tz,rot);
        auto a=move(x,z,0,0,rot),b=move(x,z,8,h.depth-1,rot);
        l.x=min(a.x,b.x);l.z=min(a.z,b.z);l.w=max(a.x,b.x)-l.x+1;l.d=max(a.z,b.z)-l.z+1;
        l.dx=p.x-l.x;l.dz=p.z-l.z;l.dy=h.ty;
        int local=1+int(same(p,move(x,z,h.mx,h.mz,rot)))+int(h.sx && same(p,move(x,z,h.sx,h.sz,rot)));
        auto f=feature(q.seed,p.x,p.z,beach?40036:40035);
        if(beach) {
            // Ordered neighbor decoration starts at the lowest Z and
            // unsigned X chunk, including a footprint that crosses X=0.
            int first=l.x>>4;
            if(first<0 && max(a.x,b.x)>=0) first=max(first,-1);
            l.dy-=h.height/2;
            // The first decorating chunk sets the height for the entire
            // piece. Charge that draw to the marker stream only if local.
            if((p.x>>4)==first && (p.z>>4)==(l.z>>4)) l.dy-=three(f);
            else {
                auto base=feature(q.seed,first*16,l.z,40036);
                l.dy-=three(base);
            }
        }
        for(int j=0;j<local+(h.prior?local-1:0);++j) javaLong(f);
        U s=javaLong(f);
        if(s) wreck(s,counts); else out[0]=-1;
    }
    // ShipwreckPiece.postProcess samples templatePosition through
    // templatePosition + size - 1, independent of marker rotation.
    if(tag==64 || tag==65) {
        l.dx+=l.x-x; l.dz+=l.z-z;
        l.x=x; l.z=z; l.d=max(l.w,l.d); l.w=9;
    }
    layouts[i]=l;
    out[1]=l.x+l.dx;
    out[3]=l.z+l.dz;
}
// Overworld cave and canyon mask for chest footprints. One lane traces
// a source chunk against one target chunk, clipping writes to sampled columns.
namespace carve {
using portal::Random48;
constexpr float pi=3.14159265358979323846f;
__device__ float wave(float a,bool cosine=false) {
    int k=int(fabs(double(a))*10430.378350470453+0.5);
    float v=float(sin(double((k+(cosine?16384:0))&65535)*0.00009587379924285257));
    return a<0 && !cosine?-v:v;
}
struct Area {
    int cx,cz,x0,z0,w,d;
    unsigned *bits;
    __device__ bool reach(double x,double z,float width,int left) {
        double a=x-cx-8,b=z-cz-8,r=width+2.f+16.f;
        return a*a+b*b-left*left<=r*r;
    }
    __device__ void mark(double x,double y,double z,double h,double v,float cutoff,const float *width=nullptr) {
        int xa=max(max(cx,x0),int(floor(x-h))-1),xb=min(min(cx+15,x0+w-1),int(floor(x+h)));
        int za=max(max(cz,z0),int(floor(z-h))-1),zb=min(min(cz+15,z0+d-1),int(floor(z+h)));
        if(xa>xb || za>zb) return;
        for(int i=xa;i<=xb;i++) for(int j=za;j<=zb;j++){
            double a=(i+.5-x)/h,b=(j+.5-z)/h,q=a*a+b*b;
            if(q>=1) continue;
            unsigned *col=bits+12*((j-z0)*w+i-x0);
            for(int t=max(-62,int(floor(y-v)));t<=min(312,int(floor(y+v))+1);t++) {
                double e=(t-.5-y)/v;
                if(width?q*width[t+63]+e*e/6<1:(e>cutoff && a*a+e*e+b*b<1))
                    atomicOr(col+((t+64)>>5),1u<<((t+64)&31));
            }
        }
    }
};
__device__ float change(Random48 &r) {
    float a=r.unit(),b=r.unit(),c=r.unit();
    return (a-b)*c;
}
template<bool parent>
__device__ void tunnel(Area &area,U seed,double x,double y,double z,float hr,float vr,
                       float width,float yaw,float pitch,int start,int length,float cutoff) {
    Random48 r(seed);
    int fork=r.pick(length/2)+length/4;
    bool steep=r.pick(6)==0;
    float dp=0,dy=0;
    for(int s=start;s<length;s++) {
        double h=1.5+wave(pi*s/length)*width;
        float c=wave(pitch,true);
        x+=wave(yaw,true)*c; y+=wave(pitch); z+=wave(yaw)*c;
        pitch*=steep?.92f:.7f;
        pitch+=dp*.1f; yaw+=dy*.1f;
        dp=dp*.9f+change(r)*2; dy=dy*.75f+change(r)*4;
        if constexpr(parent) {
            if(s==fork && width>1) {
                for(int sign=-1;sign<=1;sign+=2) {
                    U sub=r.nextLong();
                    float size=r.unit()*.5f+.5f;
                    tunnel<false>(area,sub,x,y,z,hr,vr,size,yaw+sign*pi/2,pitch/3,s,length,cutoff);
                }
                return;
            }
        }
        if(!r.pick(4)) continue;
        if(!area.reach(x,z,width,length-s)) return;
        area.mark(x,y,z,h*hr,h*vr,cutoff);
    }
}
__device__ void caves(Area &area,Random48 &r,int x0,int z0,bool deep) {
    int count=r.pick(r.pick(r.pick(15)+1)+1);
    for(int n=0;n<count;n++) {
        double x=x0+r.pick(16),y=r.pick(deep?104:237)-56,z=z0+r.pick(16);
        float hr=.7f+r.unit()*.7f,vr=.8f+r.unit()*(1.3f-.8f),cutoff=-1.f+r.unit()*.6f;
        int tunnels=1;
        if(!r.pick(4)) {
            float scale=.1f+r.unit()*(.9f-.1f);
            double radius=1.5+(1.f+r.unit()*6);
            area.mark(x+1,y,z,radius,radius*scale,cutoff);
            tunnels+=r.pick(4);
        }
        for(int j=0;j<tunnels;j++) {
            float yaw=r.unit()*(2*pi),pitch=(r.unit()-.5f)/4;
            float size=r.unit()*2;
            size+=r.unit();
            if(!r.pick(10)) {
                float a=r.unit(),b=r.unit();
                size*=a*b*3+1;
            }
            int length=112-r.pick(28);
            tunnel<true>(area,r.nextLong(),x,y,z,hr,vr,size,yaw,pitch,0,length,cutoff);
        }
    }
}
__device__ __noinline__ void canyon(Area &area,Random48 &start,int x0,int z0) {
    double x=x0+start.pick(16),y=10+start.pick(58),z=z0+start.pick(16);
    float yaw=start.unit()*(2*pi),pitch=start.unit()*.25f-.125f;
    float size=start.unit()*4;
    size+=start.unit()*2;
    int length=int(112*(.75f+start.unit()*.25f));
    Random48 r(start.nextLong());
    float widths[384],f=1;
    for(int j=0;j<384;j++) {
        if(j==0 || !r.pick(3)) { float a=r.unit(),b=r.unit(); f=1+a*b; }
        widths[j]=f*f;
    }
    float dp=0,dy=0;
    for(int s=0;s<length;s++) {
        double base=1.5+wave(pi*s/length)*size;
        double h=base*(.75f+r.unit()*.25f),v=base*3*(.75f+r.unit()*.25f);
        float c=wave(pitch,true);
        x+=wave(yaw,true)*c; y+=wave(pitch); z+=wave(yaw)*c;
        pitch=pitch*.7f+dp*.05f; yaw+=dy*.05f;
        dp=dp*.8f+change(r)*2; dy=dy*.5f+change(r)*4;
        if(!r.pick(4)) continue;
        if(!area.reach(x,z,size,length-s)) return;
        area.mark(x,y,z,h,v,0,widths);
    }
}
}
extern "C" __global__ void chestCarve(const HelixStart264 *points,const chest::Layout *layouts,
                                       unsigned *mask,int stride) {
    int i=blockIdx.x/12,slot=blockIdx.x%12,t=threadIdx.x;
    if(t>=289) return;
    auto l=layouts[i];
    int cx=l.x+16*(slot%2),cz=l.z+16*((slot/2)%2);
    if(cx>=l.x+l.w || cz>=l.z+l.d) return;
    int index=slot/4;
    U seed=points[i].seed+index;
    int sx=(cx>>4)+t/17-8,sz=(cz>>4)+t%17-8;
    portal::Random48 world(seed);
    U mx=world.nextLong(),mz=world.nextLong();
    portal::Random48 r(seed^(U(sx)*mx)^(U(sz)*mz));
    if(r.unit()>(index==0?.15f:index==1?.07f:.01f)) return;
    carve::Area a={cx&~15,cz&~15,l.x,l.z,l.w,l.d,mask+i*stride*12};
    if(index==2) carve::canyon(a,r,sx*16,sz*16);
    else carve::caves(a,r,sx*16,sz*16,index==1);
}
namespace seaIce {
__device__ U step(U v,U c) { return v*(v*6364136223846793005ULL+1442695040888963407ULL)+c; }
__device__ double jitter(U v) { return (double((v>>24)&1023)/1024-.5)*.9; }
__device__ void quart(U seed,int x,int y,int z,int &qx,int &qz,int *qy=nullptr) {
    x-=2;y-=2;z-=2;
    double best=1e9;
    for(int i=0;i<8;i++){
        int a=(x>>2)+(i>>2),b=(y>>2)+((i>>1)&1),c=(z>>2)+(i&1);
        U v=seed;
        for(int u=0;u<2;u++) v=step(step(step(v,a),b),c);
        double dx=(x&3)*.25-(i>>2)+jitter(v);
        v=step(v,seed);
        double dy=(y&3)*.25-((i>>1)&1)+jitter(v);
        v=step(v,seed);
        double dz=(z&3)*.25-(i&1)+jitter(v);
        double dist=dz*dz+dy*dy+dx*dx;
        if(dist<best) { best=dist; qx=a; qz=c; if(qy) *qy=b; }
    }
}

__device__ float simplex(int layer,double x,double z) {
    constexpr double g=.21132486540518713;
    double s=(x+z)*.3660254037844386;
    int a=int(floor(x+s)),b=int(floor(z+s));
    x-=a-(a+b)*g; z-=b-(a+b)*g;
    double sum=0;
    for(int j=0;j<3;j++) {
        int u=j==2 || (j==1 && x>z),v=j==2 || (j==1 && x<=z);
        double dx=x-u+j*g,dz=z-v+j*g,t=.5-dx*dx-dz*dz;
        if(t<=0) continue;
        auto p=icePerm[layer];
        int k=p[(a+u+p[(b+v)&255])&255]%12;
        double dot=(k<8?(k&1?-dx:dx):0)+(k<4?(k&2?-dz:dz):k>=8?(k&1?-dz:dz):0);
        t*=t; sum+=t*t*dot;
    }
    return float(sum*70);
}
__device__ bool melt(int x,int z) {
    float a=simplex(0,x*.05,z*.05)*.14285715f+simplex(1,x*.025,z*.025)*.2857143f
           +simplex(2,x*.0125,z*.0125)*.5714286f;
    return double(a*7)+simplex(3,x*.2,z*.2)<.3 && simplex(3,x*.09,z*.09)<.8;
}
__device__ int extend(U seed,int x,int z,int y,int biome,const float *s,const unsigned *mask) {
    float surface=0,pillar=0,roof=s[14]+s[15];
    for(int i=0;i<6;i++) surface+=s[i];
    for(int i=6;i<14;i++) pillar+=s[i];
    double ice=fmin(fabs(surface*8.25),double(pillar*15));
    if(ice<=1.8) return y;
    double top=fmin(ice*ice*1.2,ceil(fabs(roof*1.5)*40)+14);
    if(biome==2 || melt(x,z)) top-=2;
    if(top<=2) return y;
    U n=U(int(unsigned(x)*3129871u))^(U(z)*116129781ULL);
    auto world=chest::stream(seed);
    U lo=world.next(),hi=world.next();
    Random128 r(lo^U((long long)(n*n*42317861ULL+n*11)>>16),hi);
    aquifer::bounded(r,4); aquifer::bounded(r,10);
    for(int h=int(top+63)-1;h>=max(63,y);--h) {
        if(double(r.next()>>11)*0x1p-53>.01 && !(mask[(h+64)>>5]&(1u<<((h+64)&31)))) return h+1;
    }
    return y;
}
}
extern "C" __global__ void chestColumns(const HelixStart264 *points,const chest::Layout *layouts,
                                         int *heights,int stride,float *scratch,const unsigned *mask,const short *boxes,const int *geometry,int pitch) {
    int t=threadIdx.x, i=blockIdx.x/stride, j=blockIdx.x%stride;
    auto l=layouts[i];
    if(j>=l.w*l.d) return;
    __shared__ Perlin noise[TOTAL_LAYERS];
    U seed=points[i].seed;
    if(t<TOTAL_LAYERS) noise[t].init(seed,layers[t]);
    __syncthreads();
    float *column=scratch+384*blockIdx.x;
    const int *nearby=geometry+i*pitch;
    portal::singleColumn(seed,noise,l.x+j%l.w,l.z+j/l.w,column,l.tag==32?nullptr:mask+12*blockIdx.x,nearby);
    __syncthreads();
    // Reuse the terrain permutation storage for MaterialSystem.getSurfaceDepth.
    if(l.tag==32 && t<6) noise[t].init(seed,beachLayers[t]);
    __syncthreads();
    __shared__ float vals[LAYERS];
    __shared__ int frozen;
    int x=l.x+j%l.w,z=l.z+j/l.w;
    if(l.tag==64) {
        __shared__ int qx,qz;
        if(!t) {
            int k=383;
            while(k>0 && column[k]==0) --k;
            seaIce::quart(U(unsigned(nearby[0]))|(U(unsigned(nearby[1]))<<32),x,k-63,z,qx,qz);
        }
        if(t<LAYERS) noise[t].init(seed,layers[t]);
        __syncthreads();
        if(t<6) {
            double a=qx*layers[t].freq,b=qz*layers[t].freq;
            vals[t]=layers[t].amp*noise[t].sample(a,0,b);
            vals[t+6]=layers[t].amp*noise[t].sample(b,a,0);
        }
        __syncthreads();
        float dx=0,dz=0;
        for(int u=0;u<6;u++) {dx+=vals[u];dz+=vals[6+u];}
        __syncthreads();
        if(t>=6 && t<LAYERS) {
            double f=layers[t].freq;
            vals[t]=layers[t].amp*noise[t].sample((double(qx)+4*dx)*f,0,(double(qz)+4*dz)*f);
        }
        __syncthreads();
        if(!t) {
            int point[5];
            for(int axis=0;axis<5;axis++){
                float sum=0;
                for(int u=starts[axis];u<starts[axis+1];u++) sum+=vals[u];
                point[axis]=int(sum*10000.f);
            }
            U distance;
            frozen=(surfaceCell(boxes,point,distance)[1]>>12)&3;
        }
        __syncthreads();
        if(frozen && t<16) {
            Layer layer=iceLayers[t];
            noise[t].init(seed,layer);
            double scale=t<6?1.:t<14?1.28:1.17;
            vals[t]=layer.amp*noise[t].sample(x*scale*layer.freq,0,z*scale*layer.freq);
        }
        __syncthreads();
    }
    if(!t) {
        int k=383;
        if(l.tag==32) {
            double surface=0;
            for(int u=0;u<6;u++) {
                auto layer=beachLayers[u];
                surface+=layer.amp*noise[u].sample(l.x*layer.freq,0,l.z*layer.freq);
            }
            U n=U(int(unsigned(l.x)*3129871u))^(U(l.z)*116129781ULL);
            auto world=chest::stream(seed);
            U lo=world.next(),hi=world.next();
            Random128 local(lo^U((long long)(n*n*42317861ULL+n*11)>>16),hi);
            int depth=int(surface*2.75+3.0+double(local.next()>>11)*0x1p-55);
            // UNDER_FLOOR includes the top block. A ceiling at the end of
            // a thin sand layer becomes sandstone and can support a chest.
            int water=-1;
            while(k>0 && column[k]!=1) {
                if(column[k]==0) water=-1;
                else if(water==-1) water=k+1;
                --k;
            }
            // NOT_UNDER_DEEP_WATER is waterStartCheck(-6,-1).
            // Beyond that limit only ON_FLOOR gets a soft covering.
            int cover=(water>=0 && k+1<water-6-depth)?1:max(1,1+depth);
            for(int d=0;d<cover && k>0 && column[k-1]==1;d++) --k;
            // Surface depth is measured on the uncarved column. Only
            // after applying that rule can a carved support be skipped.
            const unsigned *holes=mask+12*blockIdx.x;
            while(k>0 && (column[k]!=1 || (holes[k>>5]&(1u<<(k&31))))) --k;
        } else while(k>=0 && !portal::opaque(column[k],l.tag==64)) --k;
        int height=k-63;
        if(l.tag==64 && frozen) height=seaIce::extend(seed,x,z,height,frozen,vals,mask+12*blockIdx.x);
        heights[blockIdx.x]=height;
    }
}
extern "C" __global__ void chestHeight(const chest::Layout *layouts,int *heights,int stride,int *out,int n) {
    int i=blockIdx.x*blockDim.x+threadIdx.x;
    if(i>=n || out[24*i]!=1) return;
    auto l=layouts[i];
    int total=0, floor=320;
    for(int j=0;j<l.w*l.d;j++) {
        int h=heights[i*stride+j];
        total+=h;
        floor=min(floor,h);
    }
    int y=(l.tag==64?total/(l.w*l.d):floor)+l.dy;
    out[i*24+2]=y;
    if(y<=-64 || y>319) out[24*i]=-1;
}
