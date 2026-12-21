// A thread block owns a single world and shares its permutations across
// all quart columns intersecting the horizontal disk.
namespace biomeQuery {
__device__ U dist(const short *a,const int *p,int legacy) {
    U d=0;
    for(int k=0;k<6;k++) d+=penalty(p[k],a[k*2],a[k*2+1]+(PROFILE==4 && legacy));
    return d;
}
__device__ void climate(const Perlin *q,int x,int z,float *c,int *p) {
    float a=0,b=0;
    for(int i=0;i<6;i++) {
        double f=layers[i].freq;
        a+=layers[i].amp*q[i].sample(x*f,0,z*f);
        b+=layers[i].amp*q[i].sample(z*f,x*f,0);
    }
    double dx=double(x)+4*a,dz=double(z)+4*b;
    for(int k=0;k<5;k++){
        float sum=0;
        for(int i=starts[k];i<starts[k+1];i++) {
            double f=layers[i].freq;
            sum+=layers[i].amp*q[i].sample(dx*f,0,dz*f);
        }
        if(k>=2) c[k-2]=sum;
        p[k]=int(sum*10000.f);
    }
}
__device__ int overworld(const Perlin *q,int x,int y,int z,int legacy,const short *boxes) {
    float c[4];
    int p[6];
    climate(q,x,z,c,p);
    c[3]=folded(c[2]);
    U horizontal;
    const short *cell=surfaceCell(boxes,p,horizontal);
    p[5]=p[4];
    p[4]=int(depthAt(offsetAt(c),y*4)*10000.f);
    auto table=legacy?filterLeaves3:filterLeaves4;
    auto indices=legacy?filterRanks3:filterRanks4;
    int winner=indices[cell[2]];
    U best=dist(table[winner],p,legacy);
    auto consider=[&](int i) {
        U d=dist(table[i],p,legacy);
        if(d<best || (d==best && i<winner)) {best=d;winner=i;}
    };
    consider(indices[cell[3]]);
    // A shared boundary in 26.3 can belong to both surface boxes.
    if(legacy) {
        bool edge=false;
        for(int k=0;k<6;k++) if(k!=4 && p[k]==table[winner][k*2]) edge=true;
        if(edge) for(int i=0;i<int(sizeof(filterLeaves3)/sizeof(filterLeaves3[0]));i++) consider(i);
        for(int i:filterCaves3) consider(i);
    } else for(int i:filterCaves4) consider(i);
    return table[winner][12];
}
__device__ int nether(const Perlin *p,int x,int z) {
    int v[2];
    for(int a=0;a<2;a++) {
        float s=0;
        for(int k=0;k<4;k++){
            double f=(k>=2?1.0181268882175227:1.0)/(k&1?64:128);
            float amp=(k&1?1.f/3:2.f/3)*NETHER_AMP;
            s+=amp*p[4*a+k].sample(x*f,0,z*f);
        }
        v[a]=int(s*10000.f);
    }
    int t=v[0],h=v[1];
    int d[]={0,25000000+10000*h,16000000-8000*t,39062500-10000*h,28062500+10000*t};
    int win=0;
    for(int j=1;j<5;j++) if(d[j]<d[win]) win=j;
    return B_NETHER_WASTES+win;
}
__device__ int outer(const Perlin *p,int qx,int qz){
    int cx=qx>>2,cz=qz>>2;
    if((long long)cx*cx+(long long)cz*cz<=4096) return B_THE_END;
    int u=cx*2+1,v=cz*2+1;
    float h=-100.f;
    for(int i=-12;i<=12;i++) for(int j=-12;j<=12;j++){
        int x=u/2+i,z=v/2+j;
        if((long long)x*x+(long long)z*z<=4096 ||
            !end264::island(reinterpret_cast<const unsigned char*>(p->words),x,z)) continue;
        float falloff=fmodf(fabsf(float(x))*3439.f+fabsf(float(z))*147.f,13.f)+9.f;
        int dx=u%2-2*i,dz=v%2-2*j;
        h=fmaxf(h,100-sqrtf(float(dx*dx+dz*dz))*falloff);
    }
    return h>40?B_END_HIGHLANDS:h>=0?B_END_MIDLANDS:h< -20?B_SMALL_END_ISLANDS:B_END_BARRENS;
}
}
extern "C" __global__ void filterBiomes(const HelixStart264 *points,const U *zoom,
        const short *boxes,int *output,int y,int radius,int dim,int version,U lo,U hi) {
    int i=blockIdx.x,t=threadIdx.x;
    auto p=points[i];
    __shared__ Perlin q[LAYERS];
    __shared__ int result;
    if(t==0) result=0;
    if(dim==0 && t<LAYERS) q[t].init(p.seed,layers[t]);
    if(dim<0 && t<2) legacy264::climateReplay(p.seed+t,q+4*t);
    if(dim>0 && !t) {
        portal::Random48 r(p.seed);
        r.state=legacy264::advance(legacy264::advance(r.state,33),33);
        legacy264::build(r,q);
    }
    __syncthreads();
    int x0=(p.x-radius-2)>>2,z0=(p.z-radius-2)>>2;
    int nx=((p.x+radius-2)>>2)+2-x0,nz=((p.z+radius-2)>>2)+2-z0;
    int count=radius?nx*nz*(dim?1:2):1;
    for(int base=0;base<count;base+=blockDim.x) {
        int n=base+t;
        if(n<count){
            int x=x0+n%nx,z=z0+n/nx%nz,h=((y-2)>>2)+n/(nx*nz);
            if(!radius) seaIce::quart(zoom[i],p.x,y,p.z,x,z,&h);
            int id=dim==0?biomeQuery::overworld(q,x,h,z,version==3,boxes):
                   dim<0?biomeQuery::nether(q,x,z):biomeQuery::outer(q,x,z);
            if(((id<64?lo:hi)>>(id&63))&1) {
                bool found=!radius;
                // Only the two neighboring quart corners on each axis
                // can own a block. Check the actual zoom, including Y.
                for(int u=max(x*4-2,p.x-radius);!found && u<=min(x*4+5,p.x+radius);u++)
                for(int v=max(z*4-2,p.z-radius);v<=min(z*4+5,p.z+radius);v++){
                    int a=u-p.x,b=v-p.z;
                    if(a*a+b*b>radius*radius) continue;
                    int xx,zz,yy;
                    seaIce::quart(zoom[i],u,y,v,xx,zz,&yy);
                    if(xx==x && zz==z && (dim || yy==h)){found=true;break;}
                }
                if(found) atomicMax(&result,id+1);
            }
        }
        __syncthreads();
        if(result) break;
    }
    if(!t) output[i]=result;
}

// One block per world. Lower indices win ties, including the previous
// winner at the center of the second pass.
extern "C" __global__ void spawnChunks(const U *seeds,int *out,int version) {
    __shared__ Perlin q[LAYERS];
    __shared__ U scores[128];
    __shared__ int xs[128],zs[128];
    int t=threadIdx.x, row=blockIdx.x;
    if(t<LAYERS) q[t].init(seeds[row],layers[t]);
    __syncthreads();
    U winner=~U(0);
    int ox=0,oz=0;
    for(int pass=0;pass<2;pass++) {
        auto offsets=pass?spawnNear:spawnWide;
        int n=pass?sizeof(spawnNear)/sizeof(*spawnNear):sizeof(spawnWide)/sizeof(*spawnWide);
        U best=winner;
        int bx=ox,bz=oz;
        for(int i=t;i<n;i+=128) {
            int x=ox+offsets[i][0],z=oz+offsets[i][1];
            U bias=U(x*x+z*z);
            if((bias<<10)>=best) continue;
            float c[4]; int p[5];
            biomeQuery::climate(q,x>>2,z>>2,c,p);
            int adj=PROFILE==4 && version==3;
            U d=0;
            for(int j=0;j<4;j++) d+=penalty(p[j],j==2?-1100:-10000,10000+adj);
            d+=min(penalty(p[4],-10000,-1600+adj),penalty(p[4],1600,10000+adj));
            U score=((d*4194304ULL+bias)<<10)+i+1;
            if(score<best){best=score;bx=x;bz=z;}
        }
        scores[t]=best;xs[t]=bx;zs[t]=bz;
        __syncthreads();
        for(int step=64;step;step/=2){
            if(t<step && scores[t+step]<scores[t]){
                scores[t]=scores[t+step];xs[t]=xs[t+step];zs[t]=zs[t+step];
            }
            __syncthreads();
        }
        winner=scores[0]&~1023ULL;ox=xs[0];oz=zs[0];
        __syncthreads();
        if(winner==0) break;
    }
    if(!t){out[2*row]=ox>>4;out[2*row+1]=oz>>4;}
}
