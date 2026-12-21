// Included from village_jni.c. The same lock as ordinary classification owns
// the workspace. No intermediate masks or candidate lists cross to the CPU.
#include "full_scan.h"
_Static_assert(HELIX_FULL_CAPACITY<=CLASSIFY_BATCH,"full scan exceeds classifier capacity");
_Static_assert(sizeof(HelixCounts264)==4*sizeof(unsigned),"counter layout");
static CUdeviceptr fullStorage;
static CUfunction fullPlacement, fullPlacementMany, fullPlacementSpecial, fullSelect;
static CUfunction gridGather,gridVote;
static CUdeviceptr gridRegions;

static int gridStage(const HelixDisk264 *disk,CUdeviceptr from,unsigned n,CUdeviceptr dest,
                     CUdeviceptr kept,CUdeviceptr unknown,int mode,int minimum,int rejected) {
    const unsigned bytes=HELIX_FULL_CAPACITY*sizeof(unsigned);
    CUdeviceptr points=gridRegions+HELIX_FULL_REGIONS*sizeof(HelixRegion264);
    CUdeviceptr owners=points+HELIX_FULL_CAPACITY*sizeof(HelixStart264);
    CUdeviceptr cursor=owners+bytes,flags=cursor+bytes,counts=flags+bytes;
    CHECK(cuMemsetD32Async(cursor,0,2*HELIX_FULL_CAPACITY,NULL));
    HelixRegion264 r={0};
    r.tag=disk->region.tag;
    unsigned active=n;
    const unsigned capacity=mode==3?PORTAL_BATCH:CLASSIFY_BATCH;
    while(active) {
        unsigned width=HELIX_FULL_CAPACITY/active;
        if(mode==3) width=1; // almost all placed portals succeed
        if(mode==5 && width>3) width=3;
        if(width>32) width=32;
        CHECK(cuMemsetD32Async(counts,0,2,NULL));
        void *args[]={&from,&n,(void*)disk,&gridRegions,&width,&cursor,&flags,&points,&owners,&counts};
        CHECK(cuLaunchKernel(gridGather,(n+127)/128,1,1,128,1,1,0,NULL,args,NULL));
        unsigned totals[2];
        CHECK(cuMemcpyDtoH(totals,counts,sizeof(totals)));
        // The previous pass counted all unfinished cursors before retiring
        // successful worlds, so active is an upper bound on this pass.
        if(totals[0]>HELIX_FULL_CAPACITY || totals[1]>active) return HELIX_FULL_UNRESOLVED;
        active=totals[1];
        for(unsigned base=0;base<totals[0];base+=capacity) {
            unsigned k=totals[0]-base>capacity?capacity:totals[0]-base;
            CUdeviceptr src=points+base*sizeof(HelixStart264),ids=owners+base*sizeof(unsigned);
            int err=classifyBatch(mode,(int)k,r.tag>8 && r.tag!=8192,src,r);
            if(err) return err;
            void *vote[]={&ids,&outputs,&k,&minimum,&rejected,&flags};
            CHECK(cuLaunchKernel(gridVote,(k+127)/128,1,1,128,1,1,0,NULL,vote,NULL));
        }
    }
    int passed=2,failed=0;
    void *args[]={&from,&flags,&n,&passed,&failed,&dest,&kept,&unknown};
    CHECK(cuLaunchKernel(fullSelect,(n+127)/128,1,1,128,1,1,0,NULL,args,NULL));
    return 0;
}

static int fullStage(const HelixDisk264 *disk,CUdeviceptr from,unsigned n,CUdeviceptr dest,
                     CUdeviceptr kept,CUdeviceptr unknown) {
    const int tag=disk->region.tag;
    int mode=tag?8:disk->village?5:3;
    int minimum=tag?1:disk->village?1024:256;
    int rejected=mode==3?-2:0;
    if(disk->length>1)
        return gridStage(disk,from,n,dest,kept,unknown,mode,minimum,rejected);
    unsigned capacity=mode==3?PORTAL_BATCH:CLASSIFY_BATCH;
    while(n) {
        unsigned size=n>capacity?capacity:n;
        int err=classifyBatch(mode,(int)size,tag>8 && tag!=8192,from,disk->region);
        if(err) return err;
        void *args[]={&from,&outputs,&size,&minimum,&rejected,&dest,&kept,&unknown};
        CHECK(cuLaunchKernel(fullSelect,(size+127)/128,1,1,128,1,1,0,NULL,args,NULL));
        from+=size*sizeof(jlong);
        n-=size;
    }
    return 0;
}

// A batch is committed only on success. Limits affect the UI copies, never
// the count or the number of placements validated. Export asks for every ID.
__declspec(dllexport) int helix_full_scan_264_v4(
        unsigned long long first,unsigned n,const HelixScan264 *plan,const HelixRegion264 *regions,HelixCounts264 *result,
        jlong *preview,unsigned previewLimit,jlong *verified,unsigned verifiedLimit,
        const unsigned char *expected) {
    if(!plan || !result || !expected || !n || !plan->count || plan->count>HELIX_FULL_DISKS ||
       (previewLimit && !preview) || (verifiedLimit && !verified)) return -1;
    const HelixDisk264 *disks=plan->disks;
    if(plan->regionCount>HELIX_FULL_REGIONS || (plan->regionCount && !regions)) return -1;
    for(unsigned i=0;i<plan->count;i++) {
        if(!disks[i].region.bound || !disks[i].length) return -1;
        if(disks[i].length>1 && disks[i].begin+disks[i].length>plan->regionCount) return -1;
    }
    if(plan->count==1 && disks[1].region.bound) return -1;
    for(unsigned i=0;i<sizeof fingerprint;i++) if(expected[i]!=fingerprint[i]) return -2;
    if(!context) {
        int status=init();
        if(status) return status;
    }
    CHECK(cuCtxSetCurrent(context));
    if(!scratch) CHECK(cuMemAlloc(&scratch,SCRATCH_FLOATS*sizeof(float)));
    const unsigned bytes=HELIX_FULL_CAPACITY*sizeof(jlong);
    if(!fullStorage) {
        CHECK(cuModuleGetFunction(&fullPlacement,module,"fullPlacement"));
        CHECK(cuModuleGetFunction(&fullPlacementMany,module,"fullPlacementMany"));
        CHECK(cuModuleGetFunction(&fullPlacementSpecial,module,"fullPlacementSpecial"));
        CHECK(cuModuleGetFunction(&fullSelect,module,"fullSelect"));
        CHECK(cuMemAlloc(&fullStorage,3*bytes+sizeof(*result)));
    }
    CUdeviceptr placed=fullStorage,intermediate=placed+bytes,matches=intermediate+bytes;
    CUdeviceptr counts=matches+bytes,unknown=counts+3*sizeof(unsigned);
    CHECK(cuMemsetD32Async(counts,0,4,NULL));
    int special=plan->regionCount!=0;
    if(plan->regionCount) {
        if(!gridRegions) {
            CHECK(cuModuleGetFunction(&gridGather,module,"gridGather"));
            CHECK(cuModuleGetFunction(&gridVote,module,"gridVote"));
            const unsigned stride=sizeof(HelixStart264)+3*sizeof(unsigned);
            CHECK(cuMemAlloc(&gridRegions,HELIX_FULL_REGIONS*sizeof(HelixRegion264)+
                            HELIX_FULL_CAPACITY*stride+2*sizeof(unsigned)));
        }
        CHECK(cuMemcpyHtoD(gridRegions,regions,plan->regionCount*sizeof(HelixRegion264)));
    }
    for(unsigned i=0;i<plan->count;i++) {
        int tag=disks[i].region.tag;
        if(tag==32 || tag==4096 || tag==8192 || tag==32768 || tag==HELIX_END_CITY_264) special=1;
    }
    if(!special && plan->count<=2) {
        void *args[]={&first,&n,(void*)&disks[0],(void*)&disks[1],&placed,&counts};
        CHECK(cuLaunchKernel(fullPlacement,(n-1)/256+1,1,1,256,1,1,0,NULL,args,NULL));
    } else {
        void *args[]={&first,&n,(void*)plan,&placed,&counts,&gridRegions};
        CHECK(cuLaunchKernel(special?fullPlacementSpecial:fullPlacementMany,(n-1)/256+1,1,1,256,1,1,0,NULL,args,NULL));
    }
    CHECK(cuMemcpyDtoH(result,counts,sizeof(*result)));
    if(result->placed>HELIX_FULL_CAPACITY) return HELIX_FULL_OVERFLOW;
    if(!result->placed) return 0;

    // Alternate two device lists. Preserve the placement list for the UI.
    CUdeviceptr from=placed;
    unsigned size=result->placed;
    for(unsigned i=0;i<plan->count && size;++i) {
        int last=i+1==plan->count;
        if(disks[i].region.tag==HELIX_ANY_NETHER_264) {
            if(last) result->verified=size;
            continue;
        }
        CUdeviceptr dest=from==matches ? intermediate : matches;
        CUdeviceptr kept=counts+(last?2:1)*sizeof(unsigned);
        if(i && !last) CHECK(cuMemsetD32Async(kept,0,1,NULL));
        int err=fullStage(disks+i,from,size,dest,kept,unknown);
        if(err) return err;
        CHECK(cuMemcpyDtoH(result,counts,sizeof(*result)));
        unsigned survivors=last ? result->verified : result->intermediate;
        if(result->unresolved || survivors>size) return HELIX_FULL_UNRESOLVED;
        size=survivors;
        from=dest;
    }
    if(previewLimit>result->placed) previewLimit=result->placed;
    if(verifiedLimit>result->verified) verifiedLimit=result->verified;
    if(previewLimit) CHECK(cuMemcpyDtoH(preview,placed,previewLimit*sizeof(jlong)));
    if(verifiedLimit) CHECK(cuMemcpyDtoH(verified,from,verifiedLimit*sizeof(jlong)));
    return 0;
}
