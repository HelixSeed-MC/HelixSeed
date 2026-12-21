// Default 26.4 Overworld aquifer and portal projection. Only candidates
// not settled by portalClimate / portalHeight enter this pass.
namespace aquifer {
using namespace terrain;
__device__ int divFloor(int n,int d) { return n/d-(n%d<0); }
__device__ int bounded(Random128 &rng,unsigned bound) {
    U product;
    do { product=U(unsigned(rng.next()))*bound; } while(unsigned(product)<((1ULL<<32)%bound));
    return int(product>>32);
}
struct Fluid {
    int level,kind;
    __device__ int at(int y) const { return y<level?kind:0; }
};
struct Cell { int x,y,z; Fluid fluid; };
__device__ Fluid sea(int y) { return y< -54?Fluid{-54,3}:Fluid{63,2}; }

struct Climate {
    float offset,erosion,factor;
};
__device__ Climate climate(const Perlin *p,int x,int z) {
    double u=x*.25,v=z*.25;
    double a=u+4*stack(p,N_offset,u,0,v),b=v+4*stack(p,N_offset,v,u,0);
    float c[4]={stack(p,N_continentalness,a,0,b),stack(p,N_erosion,a,0,b),stack(p,N_ridge,a,0,b),0};
    c[3]=folded(c[2]);
    return {offsetAt(c),c[1],curve<4>(FACTOR_ROOT,c)};
}
__device__ int preliminaryAt(Column c) {
    float upper=clampf((.2734375f/c.factor-c.offset)*-128+128,-40,320);
    for(int y=int(floorf(upper/8))*8;y> -64;y-=8) {
        float d=depthAt(c.offset,y)*c.factor;
        d=clampf((d<0?d*.25f:d)*4-.703125f,-64,64);
        if(y>=256) d=-.078125f;
        else if(y>240) d=interp(gradient(y,240,256,1,0),-.078125f,d);
        if(y< -40) d=interp(gradient(y,-64,-40,0,1),.1171875f,d);
        if(d>.390625f) return y;
    }
    return -64;
}

__device__ int preliminary(const Perlin *p,int x,int z) {
    Climate c=climate(p,x,z);
    return preliminaryAt({c.offset,c.factor,0});
}

// Per footprint, the 16-block template span crosses at most two aquifer
// grid origins. Include both neighboring cells and the 13 surface offsets.
struct Heights {
    int x0,z0;
    short h[20][28];
    __device__ int get(int x,int z) const { return h[(z-z0)>>2][(x-x0)>>2]; }
};
__constant__ int offsets[13][2]={{0,0},{-2,-1},{-1,-1},{0,-1},{1,-1},{-3,0},
    {-2,0},{-1,0},{1,0},{-2,1},{-1,1},{0,1},{1,1}};
__device__ Fluid fluid(const Perlin *p,const Heights &map,int x,int y,int z) {
    Fluid fallback=sea(y);
    int lowest=320;
    bool wet=false;
    for(int i=0;i<13;i++) {
        int h=map.get(x+offsets[i][0]*16,z+offsets[i][1]*16);
        int adjusted=h+8;
        if(!i && y-12>adjusted) return fallback;
        bool above=y+12>adjusted;
        if((above||!i) && sea(adjusted).at(adjusted)) {
            if(!i) wet=true;
            if(above) return sea(adjusted);
        }
        lowest=min(lowest,h);
    }
    int level=-32512;
    Climate c=climate(p,x,z);
    if(c.erosion>=-.225f || depthAt(c.offset,max(-64,min(y,320)))<=.9f) {
        double f=wet?1.-fmax(0.,fmin(1.,(lowest+8-y)/64.)):0.;
        double observed=clampf(stack(p,N_aquifer_fluid_level_floodedness,x,y*.67,z),-1,1);
        if(observed>-.3+(1.-f)*(.8-(-.3))) level=fallback.level;
        else if(observed>-.8+(1.-f)*(.4-(-.8))) {
            int gy=divFloor(y,40);
            float value=stack(p,N_aquifer_fluid_level_spread,x>>4,gy*(5./7.),z>>4)*10;
            level=min(lowest,gy*40+20+int(floor(value/3.))*3);
        }
    }
    int kind=fallback.kind;
    if(level<=-10 && level!=-32512 && kind!=3 &&
       fabs(double(stack(p,N_aquifer_lava,x>>6,divFloor(y,40),z>>6)))>.3) kind=3;
    return {level,kind};
}
__device__ Cell makeCell(U seed,int gx,int gy,int gz,const Perlin *p,const Heights &map) {
    U s=seed^0x6a09e667f3bcc909ULL;
    Random128 base(mix(s),mix(s+0x9e3779b97f4a7c15ULL));
    U lo=base.next(),hi=base.next();
    Random128 factory(lo^aquiferHash[0],hi^aquiferHash[1]);
    lo=factory.next(); hi=factory.next();
    // Java wraps the first multiply at 32 bits and the second at 64.
    U n=U(int(unsigned(gx)*3129871u))^(U(gz)*116129781ULL)^U(gy);
    Random128 rng(lo^U((long long)(n*n*42317861ULL+n*11)>>16),hi);
    int x=gx*16+bounded(rng,10),y=gy*12+bounded(rng,9),z=gz*16+bounded(rng,10);
    return {x,y,z,fluid(p,map,x,y,z)};
}
__device__ double pressure(const Perlin *p,int x,int y,int z,Fluid a,Fluid b) {
    int u=a.at(y),v=b.at(y);
    if((u==2&&v==3)||(u==3&&v==2)) return 2;
    int diff=abs(a.level-b.level);
    if(!diff) return 0;
    double delta=y+.5-.5*(a.level+b.level),edge=diff*.5-fabs(delta);
    double gradient;
    if(delta>0) gradient=edge/(edge>0?1.5:2.5);
    else {edge+=3;gradient=edge/(edge>0?3.:10.);}
    return 2*(gradient+(fabs(gradient)>2?0.:double(stack(p,N_aquifer_barrier,x,y*.5,z))));
}
__device__ int material(const Perlin *p,const Cell *cells,int x,int y,int z,int ceiling,float density) {
    if(density>0) return 1;
    if(y>ceiling || y< -54) return sea(y).at(y);
    int dist[3]={0x7fffffff,0x7fffffff,0x7fffffff},idx[3]={};
    int gy=divFloor(y+1,12);
    for(int dx=0;dx<2;dx++) for(int dy=-1;dy<=1;dy++) for(int dz=0;dz<2;dz++) {
        int k=(gy+dy+6)*4+dx*2+dz;
        const Cell &c=cells[k];
        int u=x-c.x,v=y-c.y,w=z-c.z,d=u*u+v*v+w*w;
        for(int i=0;i<3;i++) if(d<=dist[i]) {
            for(int j=2;j>i;j--) { dist[j]=dist[j-1];idx[j]=idx[j-1]; }
            dist[i]=d; idx[i]=k;
            break;
        }
    }
    Fluid a=cells[idx[0]].fluid,b=cells[idx[1]].fluid,c=cells[idx[2]].fluid;
    int substance=a.at(y);
    double ab=1-(dist[1]-dist[0])/25.;
    if(ab<=0 || (substance==2 && y==-54)) return substance;
    if(density+ab*pressure(p,x,y,z,a,b)>0) return 1;
    double ac=1-(dist[2]-dist[0])/25.,bc=1-(dist[2]-dist[1])/25.;
    if(ac>0 && density+ab*ac*pressure(p,x,y,z,a,c)>0) return 1;
    if(bc>0 && density+ab*bc*pressure(p,x,y,z,b,c)>0) return 1;
    return substance;
}
} // namespace aquifer
