namespace eyes {
// Trial chambers decorate before strongholds. A rotated start corridor can
// replace shell blocks with air (or fill caves) before SmoothStoneSelector.
__device__ void trialColumn(U seed,int x,int z,const Perlin *noise,const short *boxes,float *col){
    int cx=x>>4,cz=z>>4;
    int rx=(cx-(cx<0?33:0))/34,rz=(cz-(cz<0?33:0))/34;
    // Spread 34/12 leaves room for the 18-block overhang only on
    // the negative side of the next region.
    if(cx-34*rx>=32)rx++;
    if(cz-34*rz>=32)rz++;
    Legacy r;
    r.seed(seed+U(rx)*341873128712ULL+U(rz)*132897987541ULL+94251327);
    int sx=34*rx+r.pick(22),sz=34*rz+r.pick(22);
    int a=x-sx*16,b=z-sz*16;
    if(abs(a)>18||abs(b)>18)return;
    r.seed(seed);
    U mx=r.wide(),mz=r.wide();
    r.seed(seed^(U(sx)*mx)^(U(sz)*mz));
    int y=r.pick(21)-41,rot=r.pick(4),variant=r.pick(2);
    int u=rot==0?a:rot==1?b:rot==2?-a:-b;
    int v=rot==0?b:rot==1?-a:rot==2?-b:a;
    if(u<0||v<0)return;
    int midX=sx*16+((rot==1||rot==2)?-9:9);
    int midZ=sz*16+(rot>=2?-9:9);
    if(biomeQuery::overworld(noise,midX>>2,(y+1)>>2,midZ>>2,PROFILE==3,boxes)==B_DEEP_DARK)return;
    int index=variant*722+v*19+u;
    unsigned air=trialColumns[index],solid=trialColumns[index+361];
    for(int h=0;h<20;h++){
        if((air|solid)&(1u<<h))col[y+h+64]=(solid>>h)&1;
    }
}
struct Chunk {
    int x,z,frames,fixed,limit,solid;
    __device__ bool inside(int a,int b)const{return (a&~15)==x && (b&~15)==z;}
    __device__ bool touches(const Piece &p)const{return p.x<=x+15&&p.X>=x&&p.z<=z+15&&p.Z>=z;}
};
struct Job { Layout layout; Chunk chunks[4]; int size; };
static_assert(sizeof(Job)<=32768,"eye workspace");
__device__ int extra(const Piece &p,const Chunk &c){
    switch(p.type){
        case Straight:return 4;
        case Five:return 48+20+20+9+6+6;
        case Prison:return 12;
        case Chest:return 2*c.inside(p.wx(3,3),p.wz(3,3));
        case Room:return 2*(p.flags==2 && c.inside(p.wx(3,8),p.wz(3,8)));
        case Library:return 520+2*c.inside(p.wx(3,5),p.wz(3,5))
            +2*(p.Y-p.y==10 && c.inside(p.wx(12,1),p.wz(12,1)));
        default:return 0;
    }
}
// SmoothStoneSelector consumes a float only on the shell. PortalRoom
// disables skipAir and runs the whole box even for a single frame in a chunk.
constexpr int portalDraws=(11*8*16-9*6*14)+2*14+14+7+2*8+25+9+6+3;
}
extern "C" __global__ void eyeLayout(const HelixStart264 *in,eyes::Job *jobs,int n) {
    using namespace eyes;
    int i=blockIdx.x*blockDim.x+threadIdx.x;
    if(i>=n)return;
    Job &j=jobs[i];
    auto &l=j.layout;
    j.size=0;
    if(!l.build(in[i].seed,in[i].x>>4,in[i].z>>4))return;
    Piece room=l.pieces[l.portal];
    for(int f=0;f<12;f++){
        int a=f<6?4+f%3:f<9?3:7;
        int b=f<6?(f<3?8:12):9+f%3;
        int x=room.wx(a,b)&~15,z=room.wz(a,b)&~15;
        int k=0;
        while(k<j.size&&!j.chunks[k].inside(x,z))k++;
        if(k==j.size)j.chunks[j.size++]={x,z,0,portalDraws,0,0};
        j.chunks[k].frames|=1<<f;
    }
    for(int k=0;k<j.size;k++){
        Chunk &c=j.chunks[k];
        for(int q=0;q<l.portal;q++){
            Piece p=l.pieces[q];
            if(p.type==Filler||!c.touches(p))continue;
            c.fixed+=extra(p,c);
            int w=min(p.X,c.x+15)-max(p.x,c.x)+1;
            int d=min(p.Z,c.z+15)-max(p.z,c.z)+1;
            int iw=max(0,min(p.X-1,c.x+15)-max(p.x+1,c.x)+1);
            int id=max(0,min(p.Z-1,c.z+15)-max(p.z+1,c.z)+1);
            c.limit+=w*d*(p.Y-p.y+1)-iw*id*(p.Y-p.y-1);
        }
    }
}
extern "C" __global__ void eyeCarve(const HelixStart264 *points,const eyes::Job *jobs,unsigned *mask){
    int i=blockIdx.x/12,k=blockIdx.x/3%4,t=threadIdx.x;
    if(t>=289||k>=jobs[i].size)return;
    auto c=jobs[i].chunks[k];
    if(!c.limit)return;
    int index=blockIdx.x%3;
    U seed=points[i].seed+index;
    int sx=(c.x>>4)+t/17-8,sz=(c.z>>4)+t%17-8;
    portal::Random48 world(seed);
    U mx=world.nextLong(),mz=world.nextLong();
    portal::Random48 r(seed^(U(sx)*mx)^(U(sz)*mz));
    if(r.unit()>(index==0?.15f:index==1?.07f:.01f))return;
    carve::Area a={c.x,c.z,c.x,c.z,16,16,mask+(4*i+k)*256*12};
    if(index==2)carve::canyon(a,r,sx*16,sz*16);
    else carve::caves(a,r,sx*16,sz*16,index==1);
}
extern "C" __global__ void eyeColumns(const HelixStart264 *in,eyes::Job *jobs,const unsigned *mask,float *scratch,const short *boxes){
    int i=blockIdx.x/1024,k=blockIdx.x/256%4,t=threadIdx.x;
    auto &j=jobs[i];
    if(k>=j.size||!j.chunks[k].limit)return;
    auto &c=j.chunks[k];
    auto &l=j.layout;
    int x=c.x+blockIdx.x%16,z=c.z+blockIdx.x/16%16;
    auto covers=[&](int q){
        auto &p=l.pieces[q];
        return p.type!=eyes::Filler&&x>=p.x&&x<=p.X&&z>=p.z&&z<=p.Z;
    };
    if(!__syncthreads_or(t<l.portal&&covers(t) || t+256<l.portal&&covers(t+256) || t+512<l.portal&&covers(t+512)))return;
    __shared__ Perlin noise[TOTAL_LAYERS];
    U seed=in[i].seed;
    if(t<TOTAL_LAYERS)noise[t].init(seed,layers[t]);
    __syncthreads();
    float *col=scratch+384*blockIdx.x;
    portal::singleColumn<true>(seed,noise,x,z,col,mask+12*blockIdx.x,nullptr,&l);
    __syncthreads();
    if(!t)eyes::trialColumn(seed,x,z,noise,boxes,col);
    __syncthreads();
    for(int q=t;q<l.portal;q+=256)if(covers(q)){
        auto p=l.pieces[q];
        int draws=0;
        for(int y=p.y;y<=p.Y;y++){
            if(x!=p.x&&x!=p.X&&z!=p.z&&z!=p.Z&&y!=p.y&&y!=p.Y)continue;
            if(col[y+l.shift+64]!=0)draws++;
        }
        atomicAdd(&c.solid,draws);
    }
}
extern "C" __global__ void eyeRolls(const HelixStart264 *in,const eyes::Job *jobs,int *out,int n){
    int i=blockIdx.x*blockDim.x+threadIdx.x;
    if(i>=n)return;
    auto &j=jobs[i];
    int *row=out+i*4;
    row[0]=-1;
    if(!j.size)return;
    int possible=1,prediction=0;
    for(int k=0;k<j.size;k++){
        auto c=j.chunks[k];
        auto r=chest::feature(in[i].seed,c.x,c.z,PROFILE<=2?40019:40037);
        // Keep all possible shell draw offsets for exact rejection, even if
        // earlier decoration changes the projected air mask.
        for(int s=0;s<c.fixed;s++)r.next();
        unsigned window=0;
        int mask=0;
        for(int s=0;s<c.limit+12;s++){
            window=(window>>1)|((r.next()>>40)>15099494ULL?2048:0);
            if(s<11)continue;
            int count=__popc(window&c.frames);
            mask|=1<<count;
            if(s==c.solid+11)prediction+=count;
        }
        int next=0;
        for(int b=0;b<=12;b++)if(mask&(1<<b))next|=possible<<b;
        possible=next;
    }
    row[0]=j.layout.counts[eyes::Library];row[1]=prediction;row[2]=possible;row[3]=j.size;
}
