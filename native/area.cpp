// 64x64 north-up base terrain and structural footprints. No scanner, Java
// runtime or client is started. One request per line on the private pipe.
#define NOMINMAX
#include <windows.h>
#include <algorithm>
#include <cstdint>
#include <fstream>
#include <iostream>
#include <sstream>
#include <map>
#include <vector>
#include <array>
#include <cmath>
#include "../cubiomes_26.1.2_fork/src/generator.h"
#include "../cubiomes_26.1.2_fork/src/util.h"

static constexpr uint64_t mult=25214903917ULL, mask=(1ULL<<48)-1;
static uint32_t bits(uint64_t &s,int n) {
    s=(s*mult+11)&mask;
    return s>>(48-n);
}
static uint32_t native_java_next_int_exact(uint64_t &s,uint32_t n) {
    for(;;) {
        uint32_t v=bits(s,31);
        if(!(n&(n-1))) return (uint64_t(v)*n)>>31;
        if(v-v%n+n-1<0x80000000U) return v%n;
    }
}
#include "village_layout264.h"

static uint64_t feature(uint64_t seed,int x,int z) {
    uint64_t state=(seed^mult)&mask;
    auto next=[&] {
        uint64_t hi=bits(state,32);
        return (hi<<32)+int32_t(bits(state,32));
    };
    auto a=next(), b=next();
    return (seed^(a*(x>>4))^(b*(z>>4))^mult)&mask;
}
struct Cell { int x,z,y,material; };
struct Shape { std::string name; int w,d,chestX,chestZ; std::vector<Cell> cells; };
static std::map<int,Shape> shapes;
static std::map<std::string,int> names;
using Surface=int(*)(const layout264::Column*,int32_t*,int,const unsigned char*);
static Surface surface;
static bool sample(const layout264::Column *columns,int32_t *y,int count) {
    static constexpr unsigned char fingerprint[]={
        0x54,0x85,0xdd,0x69,0xdf,0x01,0x35,0x39,0x45,0x5a,0xfb,0x2f,0x9c,0x77,0xe4,0xce,
        0xd1,0x2b,0x60,0x7c,0x74,0xb9,0x94,0xde,0xb0,0x64,0x91,0x4a,0x71,0xd3,0x59,0x50
    };
    return surface && surface(columns,y,count,fingerprint)==0;
}

static auto lib=LoadLibraryW(L"cubiomes_26.1.2_fork/lib/lib.dll");
#define CUBI(f) static auto f##Fn=reinterpret_cast<decltype(&f)>(GetProcAddress(lib,#f))
CUBI(setupGenerator);
CUBI(applySeed);
CUBI(getBiomeAt);
CUBI(biome2str);
CUBI(mapApproxHeight);
CUBI(initSurfaceNoise);
CUBI(mapEndSurfaceHeight);
static Generator gen;
static SurfaceNoise noise;
static constexpr int N=64*64;
struct View {
    int64_t world;
    int x,z,cx,cy,cz,dim;
    std::string type,variant;
    int height[N]{}, biome[N]{}, overlay[N]{}, owners[N]{};
    bool gpu=false;
    std::vector<std::string> labels{""};
    void terrain() {
        setupGeneratorFn(&gen,MC_NEWEST,0);
        applySeedFn(&gen,dim,world);
        int x0=cx-32,z0=cz-32;
        if(dim==0) {
            std::vector<layout264::Column> columns;
            for(int i=0;i<N;i++) columns.push_back({uint64_t(world), x0+i%64,z0+i/64});
            gpu=sample(columns.data(),height,N);
            if(gpu) for(int &h:height) --h;
        }
        if(!gpu && dim!=-1) {
            initSurfaceNoiseFn(&noise,dim,world);
            if(dim==1) {
                float heights[N]{};
                mapEndSurfaceHeightFn(heights,&gen.en,&noise,x0,z0,64,64,1,0);
                for(int i=0;i<N;i++) height[i]=int(heights[i])-1;
            } else {
                float grid[18*18]{};
                mapApproxHeightFn(grid,nullptr,&gen,&noise,x0>>2,z0>>2,18,18);
                for(int i=0;i<N;i++) {
                    int u=x0+i%64,v=z0+i/64;
                    int j=((u>>2)-(x0>>2))+18*((v>>2)-(z0>>2));
                    auto row=[&](int k){return grid[k]+(grid[k+1]-grid[k])*(u&3)/4;};
                    height[i]=std::max(62,int(std::round(row(j)+(row(j+18)-row(j))*(v&3)/4)));
                }
            }
        }
        for(int i=0;i<N;i++) {
            int u=x0+i%64,v=z0+i/64;
            biome[i]=getBiomeAtFn(&gen,1,u,dim==0?height[i]:cy,v);
        }
    }
    void place(int id,int px,int pz,int rot,int ax=0,int az=0,bool mirror=false) {
        auto it=shapes.find(id);
        if(it==shapes.end()) return;
        auto &s=it->second;
        int label=int(labels.size());
        for(auto c:s.cells) {
            int dx=(mirror?-c.x:c.x)-ax,dz=c.z-az;
            layout264::rotate(dx,dz,rot);
            int u=px+ax+dx-cx+32,v=pz+az+dz-cz+32;
            if(u<0 || u>=64 || v<0 || v>=64) continue;
            int k=u+64*v;
            if(owners[k] && (overlay[k]>>5)>c.y) continue;
            if(label==int(labels.size())) labels.push_back(s.name.substr(s.name.rfind('/')+1));
            overlay[k]=c.material+(c.y<<5);
            owners[k]=label;
        }
    }
    void layout() {
        auto rng=feature(world,x,z);
        auto pick=[&](int n){ return native_java_next_int_exact(rng,n); };
        if(type=="village" && gpu) {
            const char *styles[]={"plains","desert","savanna","snowy","taiga"};
            for(int j=0;j<5;j++) if(variant.ends_with(styles[j])) {
                std::vector<int> matches;
                std::vector<layout264::Village> villages;
                if(layout264::evaluate({{uint64_t(world),rng,x,z,j}},0,sample,matches,&villages)) {
                    const auto &v=villages[0];
                    if(v.bounds.x0+80!=cx || v.bounds.z0+80!=cz) return;
                    for(const auto &p:v.placed) place(p.id,p.x,p.z,p.rotation);
                }
                break;
            }
        } else if(type.starts_with("ruined_portal")) {
            for(int setup=0;setup<2;setup++) {
                rng=feature(world,x,z);
                if(setup) bits(rng,24);
                bool giant=bits(rng,24)*0x1p-24f<0.05f;
                int id=names.at(std::string("ruined_portal/")+(giant?"giant_portal_":"portal_")+std::to_string(1+pick(giant?3:10)));
                int rot=pick(4);
                bool mirror=bits(rng,24)>=(1<<23);
                const auto &s=shapes.at(id);
                int dx=(mirror?-s.chestX:s.chestX)-s.w/2,dz=s.chestZ-s.d/2;
                layout264::rotate(dx,dz,rot);
                if(x+s.w/2+dx!=cx || z+s.d/2+dz!=cz) continue;
                if(variant!="unknown" && setup!=(variant=="standard" || variant=="mountain")) continue;
                place(id,x,z,rot,s.w/2,s.d/2,mirror);
                break;
            }
        } else if(type=="shipwreck" && (variant=="beached" || variant=="ocean")) {
            const char *hulls[]={"with_mast","upsidedown_full","upsidedown_fronthalf","upsidedown_backhalf",
                "sideways_full","sideways_fronthalf","sideways_backhalf","rightsideup_full","rightsideup_fronthalf","rightsideup_backhalf"};
            const int beach[]={0,4,5,6,7,8,9,10,17,18,19};
            int rot=pick(4),k=variant=="beached"?beach[pick(11)]:pick(20);
            place(names.at(std::string("shipwreck/")+hulls[k%10]+(k>=10?"_degraded":"")),x,z,rot,4,15);
        } else if(type=="buried_treasure") {
            overlay[2080]=13; owners[2080]=1; labels.push_back("treasure_chest");
        }
    }
    void render() {
        terrain();
        layout();
        std::cout<<"{\"gpu\":"<<(gpu?"true":"false")<<",\"labels\":[";
        for(size_t i=0;i<labels.size();i++) std::cout<<(i?",":"")<<'"'<<labels[i]<<'"';
        std::cout<<"],\"biomes\":{";
        std::map<int,std::string> legend;
        for(int b:biome) {
            auto name=biome2strFn(MC_NEWEST,b);
            legend[b]=name?name:"unknown";
        }
        bool first=true;
        for(auto &[id,name]:legend) {
            std::cout<<(first?"":",")<<'"'<<id<<"\":\""<<name<<'"';
            first=false;
        }
        std::cout<<"},\"cells\":[";
        for(int i=0;i<N;i++) std::cout<<(i?",":"")<<height[i]<<','<<biome[i]<<','<<overlay[i]<<','<<owners[i];
        std::cout<<"]}"<<std::endl;
    }
};
int main(){
    if(!lib||!setupGeneratorFn||!applySeedFn||!getBiomeAtFn||!biome2strFn||!mapApproxHeightFn||!initSurfaceNoiseFn||!mapEndSurfaceHeightFn) return 2;
    std::ifstream input("native/area.map");
    int id,count;
    while(input>>id) {
        auto &s=shapes[id];
        input>>s.name>>s.w>>s.d>>s.chestX>>s.chestZ>>count;
        names[s.name]=id;
        s.cells.resize(count);
        for(auto &c:s.cells) input>>c.x>>c.z>>c.y>>c.material;
    }
    if(!input.eof() || shapes.empty()) return 3;
    auto dll=LoadLibraryW(L"GPULootSeedFinder/target/classes/cuda/village264.dll");
    if(dll) surface=reinterpret_cast<Surface>(GetProcAddress(dll,"helix_surface_264_v1"));
    std::string line;
    while(std::getline(std::cin,line)) {
        if(line=="warm") {
            layout264::Column c{0,0,0};
            int32_t h;
            sample(&c,&h,1);
            std::cout<<"ready"<<std::endl;
            continue;
        }
        View view;
        std::istringstream row(line);
        if(!(row>>view.world>>view.x>>view.z>>view.cx>>view.cy>>view.cz>>view.dim>>view.type>>view.variant)) return 4;
        view.render();
    }
}
