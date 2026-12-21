// Collect the village pieces that can affect a chest footprint. Templates
// are expanded by the same layout engine as village property searches.
#include <cstdint>
#include <vector>
#include <algorithm>
#include <windows.h>
#include <bcrypt.h>
#include "portal_point.h"
using U=uint64_t;
static constexpr U mult=0x5deece66dULL,mask=(1ULL<<48)-1;
static unsigned bits(U &s,int k) {
    s=(s*mult+11)&mask;
    return unsigned(s>>(48-k));
}
static unsigned native_java_next_int_exact(U &s,unsigned n) {
    if(!(n&(n-1))) return unsigned((U(bits(s,31))*n)>>31);
    unsigned a;
    do a=bits(s,31); while(a-a%n+n-1>=0x80000000u);
    return a%n;
}
static U nextLong(U &s) {
    U hi=U(bits(s,32))<<32;
    return hi+int32_t(bits(s,32));
}
#define HELIX_NEIGHBOR_TERRAIN
#include "../native/village_layout264.h"
extern "C" int helix_presence_264_v1(const HelixStart264*,int*,int,int,const unsigned char*);
extern "C" int helix_surface_264_v1(const layout264::Column*,int*,int,const unsigned char*);
static int region(int x) { return x>=0?x/544:-1-((-1-x)/544); }

extern "C" int chest_neighbors(const HelixStart264 *in,int count,int tag,
        const unsigned char *fp,int *data,int stride) try {
    std::vector<HelixStart264> points;
    std::vector<int> owners;
    for(int i=0;i<count;i++) {
        const auto &p=in[i];
        int *dst=data+i*stride;
        dst[2]=0;
        if(tag==64) {
            unsigned char hash[32];
            U seed=p.seed;
            if(BCryptHash(BCRYPT_SHA256_ALG_HANDLE,nullptr,0,(PUCHAR)&seed,8,hash,32)) return -1;
            std::memcpy(dst,hash,8);
        }
        // Village reach 80, rotated center offset <= 11, beard radius 12.
        for(int x=region(p.x-112);x<=region(p.x+144);x++)
        for(int z=region(p.z-112);z<=region(p.z+144);z++) {
            U rng=(p.seed+x*341873128712ULL+z*132897987541ULL+10387312ULL)^mult;
            int vx=x*544+16*native_java_next_int_exact(rng,26);
            int vz=z*544+16*native_java_next_int_exact(rng,26);
            if(vx<p.x-112 || vx>p.x+144 || vz<p.z-112 || vz>p.z+144) continue;
            points.push_back({p.seed,vx,vz});
            owners.push_back(i);
        }
    }
    if(points.empty()) return 0;
    std::vector<int> masks(points.size());
    if(helix_presence_264_v1(points.data(),masks.data(),int(points.size()),1,fp)) return -1;
    std::vector<layout264::Start> starts;
    std::vector<int> indices;
    for(size_t i=0;i<points.size();i++) {
        if(masks[i]<1024) continue;
        auto p=points[i];
        U rng=p.seed^mult;
        U mx=nextLong(rng),mz=nextLong(rng);
        U state=(p.seed^(mx*(p.x/16))^(mz*(p.z/16))^mult)&mask;
        int order[]={0,1,2,3,4};
        rng=state;
        for(int n=5;n;n--) {
            int k=native_java_next_int_exact(rng,n),style=order[k];
            if(masks[i]&(1<<style)) {
                if(masks[i]&(1024<<style)) {
                    starts.push_back({p.seed,state,p.x,p.z,style});
                    indices.push_back(owners[i]);
                }
                break;
            }
            for(int j=k;j+1<n;j++) order[j]=order[j+1];
        }
    }
    if(starts.empty()) return 0;
    auto sample=[&](const layout264::Column *p,int *h,int n) {
        return !helix_surface_264_v1(p,h,n,fp);
    };
    std::vector<layout264::Village> villages;
    std::vector<int> matches;
    if(!layout264::evaluate(starts,0,sample,matches,&villages)) return -1;
    for(size_t i=0;i<villages.size();i++) {
        int *dst=data+indices[i]*stride;
        auto q=in[indices[i]];
        auto add=[&](int x,int z,int x1,int z1,int y,int joint) {
            if(x1<q.x-12 || z1<q.z-12 || x>q.x+43 || z>q.z+43) return true;
            if(3+6*(dst[2]+1)>stride) return false;
            int *r=dst+3+6*dst[2]++;
            r[0]=x;r[1]=z;r[2]=x1;r[3]=z1;r[4]=y;r[5]=joint;
            return true;
        };
        for(auto &piece:villages[i].placed) if(layout264::pieces[piece.id].rigid) {
            auto b=piece.box;
            if(!add(b.x0,b.z0,b.x1,b.z1,b.y0+piece.groundDelta,0)) return -1;
        }
        for(auto j:villages[i].junctions)
            if(!add(j.x,j.z,j.x,j.z,j.y,1)) return -1;
    }
    return 0;
} catch(...) {return -1;}

extern "C" int biome_zoom_seeds(const HelixStart264 *points,int n,U *out) {
    U prev=0;
    for(int i=0;i<n;++i) {
        if(i==0 || points[i].seed!=points[i-1].seed) {
            unsigned char hash[32];
            U seed=points[i].seed;
            if(BCryptHash(BCRYPT_SHA256_ALG_HANDLE,nullptr,0,(PUCHAR)&seed,8,hash,32)) return -1;
            std::memcpy(&prev,hash,8);
        }
        out[i]=prev;
    }
    return 0;
}
