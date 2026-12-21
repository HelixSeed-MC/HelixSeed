// Compare every generated piece with RangeOracle264 -Dhelix.testLayouts=true.
// This standalone test exercises even pieces after a building filter would pass.
#define NOMINMAX
#include <windows.h>
#include <algorithm>
#include <cstdint>
#include <iostream>
#include <vector>

static uint32_t native_java_next_int_exact(uint64_t &s,uint32_t n) {
    for(;;) {
        s=(s*25214903917ULL+11)&0xffffffffffffULL;
        const uint32_t bits=s>>17;
        if(!(n&(n-1))) return (uint64_t(bits)*n)>>31;
        if(bits-bits%n+n-1<0x80000000U) return bits%n;
    }
}
#define HELIX_LAYOUT_TEST
#include "../native/village_layout264.h"

int main(int argc,char **argv) {
    if(argc!=2) return 1;
    auto module=LoadLibraryA(argv[1]);
    using Surface=int(*)(const layout264::Column*,int32_t*,int,const unsigned char*);
    if(!module) return 2;
    auto surface=reinterpret_cast<Surface>(GetProcAddress(module,"helix_surface_264_v1"));
    if(!surface) return 3;
    unsigned char hash[32];
    for(auto &v:hash) {
        unsigned n;
        if(!(std::cin>>n)) return 4;
        v=n;
    }
    std::vector<layout264::Start> jobs;
    layout264::Start job;
    while(std::cin>>job.seed>>job.state>>job.x>>job.z>>job.style) jobs.push_back(job);
    int total=0;
    auto sample=[&](auto columns,auto y,int n){
        total+=n;
        return surface(columns,y,n,hash)==0;
    };
    std::vector<int> masks;
    if(!layout264::evaluate(jobs,0,sample,masks)) return 5;
    std::cerr<<jobs.size()<<" villages, "<<total<<" projected columns\n";
}
