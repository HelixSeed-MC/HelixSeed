#if defined(__CUDACC__)
#define HELIX_EYE_FN __device__
#define HELIX_EYE_TABLE __constant__
#else
#define HELIX_EYE_FN
#define HELIX_EYE_TABLE inline constexpr
#endif
// Java stronghold layout. Coordinates are inclusive, facing N,E,S,W = 0,1,2,3.
// One GPU thread owns each start. The inspector reuses this code on the host.
namespace eyes {
using U = unsigned long long;
struct Legacy {
    U state;
    HELIX_EYE_FN void seed(U s){state=(s^0x5deece66dULL)&0xffffffffffffULL;}
    HELIX_EYE_FN unsigned bits(int n){
        state=(state*0x5deece66dULL+11)&0xffffffffffffULL;
        return state>>(48-n);
    }
    HELIX_EYE_FN U wide(){U hi=U(bits(32))<<32; return hi+U(int(bits(32)));}
    HELIX_EYE_FN int pick(unsigned n){
        if(!(n&(n-1)))return (U(n)*bits(31))>>31;
        unsigned a,b;
        do{a=bits(31);b=a%n;}while(a-b+n-1>=0x80000000u);
        return b;
    }
};
enum Type {Straight, Prison, Left, Right, Room, Steps, Spiral, Five, Chest, Library, Portal, Filler};
struct Shape {int weight,limit,w,h,l,dx,dy;};
HELIX_EYE_TABLE Shape shapes[]={
    {40,0,5,5,7,1,1},{5,5,9,5,11,1,1},{20,0,5,5,5,1,1},{20,0,5,5,5,1,1},
    {10,6,11,7,11,4,1},{5,5,5,11,8,1,7},{5,5,5,11,5,1,7},{5,4,10,9,11,4,3},
    {5,4,5,5,7,1,1},{10,2,14,11,15,4,1},{20,1,11,8,16,4,1},{0,0,5,5,4,1,1}
};
struct Piece {
    int x,y,z,X,Y,Z;
    int type,dir,depth,flags;
    HELIX_EYE_FN bool intersects(const Piece &p)const {
        return x<=p.X && X>=p.x && y<=p.Y && Y>=p.y && z<=p.Z && Z>=p.z;
    }
    HELIX_EYE_FN int wx(int a,int b)const{return dir==3?X-b:dir==1?x+b:x+a;}
    HELIX_EYE_FN int wz(int a,int b)const{return dir==0?Z-b:dir==2?z+b:z+a;}
};
constexpr int capacity=640;
struct Layout {
    Piece pieces[capacity];
    int queue[capacity],number,pending,counts[11],previous,portal,shift;
    Legacy r;
    HELIX_EYE_FN int collision(const Piece &p)const{
        for(int i=0;i<number;++i)if(pieces[i].intersects(p))return i;
        return -1;
    }
    HELIX_EYE_FN Piece box(int type,int x,int y,int z,int d,int depth,int length=0){
        Shape s=shapes[type];
        int l=length?length:s.l;
        x-=d==3?l-1:(d&1)?0:s.dx;
        z-=d==0?l-1:(d&1)?s.dx:0;
        y-=s.dy;
        return {x,y,z,x+((d&1)?l:s.w)-1,y+s.h-1,z+((d&1)?s.w:l)-1,type,d,depth,0};
    }
    HELIX_EYE_FN void append(Piece p){
        if(p.type==Portal)portal=number;
        pieces[number]=p;
        queue[pending++]=number++;
    }
    HELIX_EYE_FN bool create(int type,int x,int y,int z,int d,int depth){
        Piece p=box(type,x,y,z,d,depth);
        if(p.y<=10)return false;
        if(collision(p)>=0){
            if(type!=Library)return false;
            p.Y-=5;
            if(collision(p)>=0)return false;
        }
        if(type!=Portal)r.pick(5);
        if(type==Straight){
            if(!r.pick(2))p.flags|=1;
            if(!r.pick(2))p.flags|=2;
        }
        if(type==Room)p.flags=r.pick(5);
        if(type==Five){
            for(int i=0;i<3;i++)p.flags|=r.bits(1)<<i;
            if(r.pick(3)>0)p.flags|=8;
        }
        append(p);
        return true;
    }
    HELIX_EYE_FN void add(int x,int y,int z,int d,int depth){
        if(number>=capacity || depth>50 || abs(x-pieces[0].x)>112 || abs(z-pieces[0].z)>112)return;
        int total=0;bool limited=false;
        for(int t=0;t<=Portal;t++){
            if(shapes[t].limit && counts[t]>=shapes[t].limit)continue;
            limited|=shapes[t].limit>0;
            total+=shapes[t].weight;
        }
        if(!limited)return;
        if(depth==0 && create(Five,x,y,z,d,1))return;
        ++depth;
        for(int attempt=0;attempt<5;attempt++){
            int v=r.pick(total);
            for(int t=0;t<=Portal;t++){
                if(shapes[t].limit && counts[t]>=shapes[t].limit)continue;
                v-=shapes[t].weight;
                if(v>=0)continue;
                if(previous==t || (t==Portal && depth<=5) || (t==Library && depth<=4))break;
                if(create(t,x,y,z,d,depth)){
                    previous=t;counts[t]++;return;
                }
            }
        }
        Piece p=box(Filler,x,y,z,d,depth);
        int hit=collision(p);
        if(hit<0 || p.y<=1 || pieces[hit].y!=p.y)return;
        for(int l=2;l>=1;--l)if(!pieces[hit].intersects(box(Filler,x,y,z,d,depth,l))){
            append(box(Filler,x,y,z,d,depth,l+1));return;
        }
    }
    HELIX_EYE_FN void side(Piece p,bool right,int dy,int off){
        if(p.dir&1)add(p.x+off,p.y+dy,right?p.Z+1:p.z-1,right?2:0,p.depth);
        else add(right?p.X+1:p.x-1,p.y+dy,p.z+off,right?1:3,p.depth);
    }
    HELIX_EYE_FN void expand(Piece p){
        if(p.type>=Library)return;
        if(p.type==Left || p.type==Right){
            side(p,(p.dir>=2)==(p.type==Left),1,1);return;
        }
        int a=p.type==Five?5:p.type==Room?4:1;
        add(p.dir==1?p.X+1:p.dir==3?p.x-1:p.x+a,p.y+1,
            p.dir==0?p.z-1:p.dir==2?p.Z+1:p.z+a,p.dir,p.depth);
        if(p.type==Five){
            int low=(p.dir==0||p.dir==3)?5:3;
            for(int i=0;i<4;i++)if(p.flags&(1<<i))side(p,i>=2,(i&1)?8-low:low,(i&1)?7:1);
        }else if(p.type==Room){
            side(p,false,1,4);side(p,true,1,4);
        }else if(p.type==Straight){
            if(p.flags&1)side(p,false,1,2);
            if(p.flags&2)side(p,true,1,2);
        }
    }
    HELIX_EYE_FN bool build(U seed,int cx,int cz){
        for(int attempt=0;attempt<64;attempt++){
            U key=seed+attempt;
            r.seed(key);
            U mx=r.wide(),mz=r.wide();
            r.seed(key^(U(cx)*mx)^(U(cz)*mz));
            for(int i=0;i<11;i++)counts[i]=0;
            int x=cx*16+2,z=cz*16+2;
            previous=portal=-1;pending=0;number=1;
            pieces[0]={x,64,z,x+4,74,z+4,Spiral,r.pick(4),0,0};
            expand(pieces[0]);
            while(pending && number<capacity){
                int k=r.pick(pending),idx=queue[k];
                --pending;
                for(int j=k;j<pending;j++)queue[j]=queue[j+1];
                expand(pieces[idx]);
            }
            if(number>=capacity)return false;
            if(portal<0)continue;
            int lo=64,hi=74;
            for(int i=0;i<number;i++){if(pieces[i].y<lo)lo=pieces[i].y;if(pieces[i].Y>hi)hi=pieces[i].Y;}
            int y=hi-lo+1-63;
            if(y<53)y+=r.pick(53-y);
            shift=y-hi;
            return true;
        }
        return false;
    }
};
}
#undef HELIX_EYE_FN
#undef HELIX_EYE_TABLE
