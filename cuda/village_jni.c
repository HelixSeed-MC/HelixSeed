#include <jni.h>
#include <cuda.h>
#include "village_data.h"
#include "portal_point.h"

// The scanner owns this worker process. Its single request thread reuses
// the same CUDA context, immutable climate table and transfer buffers.
#define CAPACITY 8192
#define CLASSIFY_BATCH 32768
#define PORTAL_BATCH 8192
#define MAX_TILES 512
#define MAX_CORNERS (4*CAPACITY + 3*MAX_TILES)
// Projection and cached layout sampling are serialized by their caller.
#define SCRATCH_FLOATS (PORTAL_BATCH*5*384)
_Static_assert(SCRATCH_FLOATS>=MAX_CORNERS*49*5,"insufficient layout buffer");
_Static_assert(SCRATCH_FLOATS>=CLASSIFY_BATCH*384,"insufficient village buffer");
_Static_assert(SCRATCH_FLOATS>=PORTAL_BATCH*5*384,"insufficient projection buffer");
static CUcontext context;
static CUmodule module;
static CUfunction columnResolve,finishResolve,monumentRows;
static CUfunction preparePresence, startClimate,startHeight,startResolve,layoutCorners,kernel,height,villageResolve,villageSurface,prepareLayout,portalClimate,portalHeight,portalBuried,portalResolve,portalRolls,portalPoint,portalCover,pointTerrain;
static CUdeviceptr requests, rows, inputs, outputs, limits, scratch;
#define CHECK(call) do { CUresult status=(call); if(status!=CUDA_SUCCESS) return status; } while(0)

static int init(void) {
    CUdevice device;
    CHECK(cuInit(0));
    CHECK(cuDeviceGet(&device,0));
    CHECK(cuDevicePrimaryCtxRetain(&context,device));
    CHECK(cuCtxSetCurrent(context));
    if(cuModuleLoadData(&module,binary)!=CUDA_SUCCESS)
        CHECK(cuModuleLoadData(&module,ptx));
    CHECK(cuModuleGetFunction(&preparePresence,module,"preparePresence"));
    CHECK(cuModuleGetFunction(&kernel,module,"villages"));
    CHECK(cuModuleGetFunction(&height,module,"villageHeight"));
    CHECK(cuModuleGetFunction(&villageResolve,module,"villageResolve"));
    CHECK(cuModuleGetFunction(&layoutCorners,module,"layoutCorners"));
    CHECK(cuModuleGetFunction(&prepareLayout,module,"prepareLayout"));
    CHECK(cuModuleGetFunction(&villageSurface,module,"villageSurface"));
    CHECK(cuModuleGetFunction(&monumentRows,module,"monumentRows"));
    CHECK(cuModuleGetFunction(&startClimate,module,"startClimate"));
    CHECK(cuModuleGetFunction(&startHeight,module,"startHeight"));
    CHECK(cuModuleGetFunction(&startResolve,module,"startResolve"));
    CHECK(cuModuleGetFunction(&portalClimate,module,"portalClimate"));
    CHECK(cuModuleGetFunction(&portalHeight,module,"portalHeight"));
    CHECK(cuModuleGetFunction(&portalBuried,module,"portalBuried"));
    CHECK(cuModuleGetFunction(&portalResolve,module,"portalResolve"));
    CHECK(cuModuleGetFunction(&columnResolve,module,"columnResolve"));
    CHECK(cuModuleGetFunction(&finishResolve,module,"finishResolve"));
    CHECK(cuModuleGetFunction(&portalRolls,module,"portalRolls"));
    CHECK(cuModuleGetFunction(&pointTerrain,module,"pointTerrain"));
    CHECK(cuModuleGetFunction(&portalPoint,module,"portalPoint"));
    CHECK(cuModuleGetFunction(&portalCover,module,"portalCover"));
    CHECK(cuMemAlloc(&limits,CLASSIFY_BATCH*5*98*sizeof(jint)));
    CHECK(cuMemAlloc(&rows,sizeof boxes));
    CHECK(cuMemcpyHtoD(rows,boxes,sizeof boxes));
    CHECK(cuMemAlloc(&inputs,CLASSIFY_BATCH*11*sizeof(jlong)));
    CHECK(cuMemAlloc(&outputs,CLASSIFY_BATCH*sizeof(jint)));
    return 0;
}

#include "structure_details_dispatch.h"

static int biomeGate(int tag,int n) {
    static CUfunction kernels[4];
    static const char *names[]={"gateTemperature","gateClimate","gateLand","gateErosion"};
    static const int batch[]={9,6,4,6},lanes[]={90,84,96,84};
    int k;
    switch(tag) {
        case 128: k=0; break; // pyramid
        case 256: case 512: case 8192: case 16384: k=1; break; // jungle, igloo, mansion, trail
        case 32: case 64: case 2048: case 4096: k=2; break; // coast and ocean
        case 1024: k=3; break; // hut
        default: return 0;
    }
    if(!kernels[k]) CHECK(cuModuleGetFunction(kernels+k,module,names[k]));
    void *args[]={&inputs,&n};
    CHECK(cuLaunchKernel(kernels[k],(n+batch[k]-1)/batch[k],1,1,lanes[k],1,1,0,NULL,args,NULL));
    return 0;
}

static int dimensionBatch(CUdeviceptr from,int n,HelixRegion264 r) {
    static CUfunction climate,floor,city;
    if(r.tag==HELIX_END_CITY_264) {
        if(!city) CHECK(cuModuleGetFunction(&city,module,"endCity"));
        void *args[]={&from,&outputs,&r};
        CHECK(cuLaunchKernel(city,n,1,1,256,1,1,0,NULL,args,NULL));
        return 0;
    }
    if(!climate) CHECK(cuModuleGetFunction(&climate,module,"netherClimate"));
    void *args[]={&from,&outputs,&n,&r};
    CHECK(cuLaunchKernel(climate,(n+7)/8,1,1,128,1,1,0,NULL,args,NULL));
    if(r.tag==HELIX_FOSSIL_264) {
        if(!floor) CHECK(cuModuleGetFunction(&floor,module,"fossilFloor"));
        void *terrainArgs[]={&from,&outputs,&r};
        CHECK(cuLaunchKernel(floor,n,1,1,128,1,1,0,NULL,terrainArgs,NULL));
    }
    return 0;
}

// Both the ordinary mixed worker and the full-device scanner use these
// identical launches. A nonzero source holds compact starts or world seeds.
static int classifyBatch(int mode,int size,int project,CUdeviceptr source,HelixRegion264 placement) {
    if(source && (placement.tag==HELIX_END_CITY_264 ||
                 (placement.tag>=HELIX_FORTRESS_264 && placement.tag<=HELIX_FOSSIL_264)))
        return dimensionBatch(source,size,placement);
    int tagsOnly=mode==6;
    CUdeviceptr bounds=mode && !tagsOnly ? limits : 0;
    int portal=tagsOnly || mode==7 || (mode>=2 && mode<=4);
    CUfunction climateKernel=mode==8?startClimate:portal?portalClimate:kernel;
    CUfunction heightKernel=portal?portalHeight:height;
    CUfunction startProjection=startHeight;
    int variantRequired=mode==7 ? 2 : mode==3 && source ? 3 : mode==4;
    int cacheColumn=0;
    // Only the uniform (chunk +8,+8) generation points from presence::start.
    // Rotated structures and heterogeneous JNI inputs retain all four XZ columns.
    if(source && mode==8) switch(placement.tag) {
        case 32: case 64: case 128: case 256: case 512: case 1024: case 2048: case 4096: {
            static CUfunction aligned;
            if(!aligned) CHECK(cuModuleGetFunction(&aligned,module,"startAlignedHeight"));
            startProjection=aligned;
            cacheColumn=1;
            break;
        }
    }
    void *args[]={&inputs,&rows,&outputs,&bounds,mode==8?&cacheColumn:&variantRequired};
    void *heightArgs[]={&inputs,&outputs,&bounds};
    void *resolveArgs[]={&inputs,&outputs,&bounds,&scratch,&variantRequired};
    int groups=(size+HELIX_RESOLVE_GROUP-1)/HELIX_RESOLVE_GROUP;
    void *sparseArgs[]={&inputs,&outputs,&bounds,&scratch,&size};
    if(source) {
        int village=!portal;
        void *prepareArgs[]={&source,&inputs,&size,&village,&placement};
        CHECK(cuLaunchKernel(preparePresence,(size+127)/128,1,1,128,1,1,0,NULL,prepareArgs,NULL));
        if(mode==8 && size>=1024) {
            int err=biomeGate(placement.tag,size);
            if(err) return err;
        }
    }
    CHECK(cuLaunchKernel(climateKernel,size,1,1,128,1,1,0,NULL,args,NULL));
    if(bounds && mode!=8) CHECK(cuLaunchKernel(heightKernel,size,1,1,160,1,1,0,NULL,heightArgs,NULL));
    if(project) CHECK(cuLaunchKernel(startProjection,size,1,1,160,1,1,0,NULL,heightArgs,NULL));
    if(mode==8) {
        if(project) CHECK(cuLaunchKernel(startResolve,groups,1,1,256,1,1,0,NULL,sparseArgs,NULL));
        if(source && hasDetails(placement.tag)) return detailedStarts(placement.tag,size);
    }
    else if(mode==5) CHECK(cuLaunchKernel(villageResolve,groups,1,1,256,1,1,0,NULL,sparseArgs,NULL));
    else if(mode>=3 && !tagsOnly) {
        CHECK(cuLaunchKernel(portalBuried,size,1,1,256,1,1,0,NULL,heightArgs,NULL));
        if(mode==3 && source) {
            _Static_assert(SCRATCH_FLOATS*sizeof(float)>=PORTAL_BATCH*10*384,"column scratch overflow");
            void *columnArgs[]={&inputs,&outputs,&scratch,&size};
            CHECK(cuLaunchKernel(columnResolve,10*groups,1,1,256,1,1,0,NULL,columnArgs,NULL));
            CHECK(cuLaunchKernel(finishResolve,size,1,1,32,1,1,0,NULL,resolveArgs,NULL));
        } else {
            CHECK(cuLaunchKernel(portalResolve,size,1,1,256,1,1,0,NULL,resolveArgs,NULL));
        }
    }
    return 0;
}

static int run(const jlong *in,jint *out,int n,jint mode,const HelixStart264 *starts, const HelixRegion264 *region) {
    if(!context) {
        int status=init();
        if(status) return status;
    }
    CHECK(cuCtxSetCurrent(context));
    int tagsOnly=mode==6;
    int portal=tagsOnly || mode==7 || (mode>=2 && mode<=4);
    int capacity=portal?PORTAL_BATCH:CLASSIFY_BATCH;
    if(mode>=3 && !tagsOnly && !scratch) CHECK(cuMemAlloc(&scratch,SCRATCH_FLOATS*sizeof(float)));
    HelixRegion264 placement={0};
    if(region) placement=*region;
    if((starts || region) && !requests) CHECK(cuMemAlloc(&requests,CLASSIFY_BATCH*sizeof(*starts)));
    while(n>0) {
        int size=n>capacity?capacity:n;
        int project=0;
        if(mode==8 && region) project=region->tag>8 && region->tag!=8192;
        else if(mode==8) {
            // Fixed-Y, monument surroundings and mineshaft checks never
            // request a projected height. Allow heterogeneous batches.
            for(int i=0;i<size;i++) {
                int tag=(int)in[11*i+3];
                if(tag>8 && tag!=8192 && tag!=HELIX_CAMP_CENTER_264) { project=1; break; }
            }
        }
        if(starts || region) {
            if(region && !starts) {
                CHECK(cuMemcpyHtoD(requests,in,size*sizeof(jlong)));
                in+=size;
            } else {
                CHECK(cuMemcpyHtoD(requests,starts,size*sizeof(*starts)));
                starts+=size;
            }
        } else {
            CHECK(cuMemcpyHtoD(inputs,in,size*11*sizeof(jlong)));
            in+=size*11;
        }
        int err=classifyBatch(mode,size,project,(starts || region)?requests:0,placement);
        if(err) return err;
        CHECK(cuMemcpyDtoH(out,outputs,size*sizeof(jint)));
        out+=size; n-=size;
    }
    return 0;
}

// Requests are consecutive within a village. Limit the aquifer grid span
// explicitly, including requests at identical seeds in different villages.
typedef struct { unsigned long long seed; int x,z; } LayoutColumn;
typedef struct { unsigned long long seed; int x,z,nx,nz; } LayoutAnchor;
static LayoutAnchor anchors[MAX_TILES];
typedef struct { int x,z,tile,corner[4]; } LayoutRequest;
static LayoutRequest layoutRequests[CAPACITY];
static unsigned keys[MAX_CORNERS];
static int cornerIndex[60][68];
static CUdeviceptr tiles;
__declspec(dllexport) int helix_surface_264_v1(
        const LayoutColumn *in, jint *out, int count, const unsigned char *expected) {
    if (!in || !out || !expected || count<=0) return -1;
    for (unsigned i=0; i<sizeof fingerprint; i++) if(expected[i]!=fingerprint[i]) return -2;
    if (!context) {
        int status=init();
        if (status) return status;
    }
    CHECK(cuCtxSetCurrent(context));
    if(!tiles) CHECK(cuMemAlloc(&tiles,MAX_TILES*65536));
    if(!scratch) CHECK(cuMemAlloc(&scratch,SCRATCH_FLOATS*sizeof(float)));
    CUdeviceptr keyBuffer=limits+sizeof anchors;
    void *prepareArgs[]={&limits,&tiles};
    void *cornerArgs[]={&keyBuffer,&tiles,&scratch};
    void *args[]={&inputs,&outputs,&scratch,&tiles};
    while(count>0) {
        int n=0,groups=0,corners=0;
        while(n<count && n<CAPACITY && groups<MAX_TILES) {
            int begin=n;
            unsigned long long seed=in[n].seed;
            int xmin=(in[n].x-5)&~15, xmax=xmin, zmin=(in[n].z-5)&~15, zmax=zmin;
            while(n<count && n<CAPACITY && in[n].seed==seed) {
                int x=(in[n].x-5)&~15,z=(in[n].z-5)&~15;
                if((long long)x-xmin>160 || (long long)xmax-x>160 ||
                   (long long)z-zmin>160 || (long long)zmax-z>160) break;
                if(x<xmin) xmin=x;
                if(x>xmax) xmax=x;
                if(z<zmin) zmin=z;
                if(z>zmax) zmax=z;
                ++n;
            }
            LayoutAnchor a={seed,xmin-48,zmin-16,28+(xmax-xmin)/4,20+(zmax-zmin)/4};
            anchors[groups]=a;
            int first=corners;
            for(int i=begin;i<n;i++) {
                LayoutRequest *q=&layoutRequests[i];
                q->x=in[i].x; q->z=in[i].z; q->tile=groups;
                for(int j=0;j<4;j++) {
                    int x=((q->x-a.x)>>2)+(j&1), z=((q->z-a.z)>>2)+(j>>1);
                    unsigned key=(groups<<16)|(z<<8)|x;
                    int k=cornerIndex[z][x];
                    // Also validate the key against the current batch, so
                    // entries never need to be cleared between groups.
                    if(k<first || k>=corners || keys[k]!=key) {
                        k=corners++;
                        keys[k]=key;
                        cornerIndex[z][x]=k;
                    }
                    q->corner[j]=k;
                }
            }
            while(corners%4) ((volatile unsigned *)keys)[corners++]=~0u;
            groups++;
        }
        CHECK(cuMemcpyHtoD(inputs,layoutRequests,n*sizeof *layoutRequests));
        CHECK(cuMemcpyHtoD(limits,anchors,groups*sizeof *anchors));
        CHECK(cuMemcpyHtoD(keyBuffer,keys,corners*sizeof *keys));
        CHECK(cuLaunchKernel(prepareLayout,groups,1,1,256,1,1,0,NULL,prepareArgs,NULL));
        CHECK(cuLaunchKernel(layoutCorners,corners/4,1,1,224,1,1,0,NULL,cornerArgs,NULL));
        CHECK(cuLaunchKernel(villageSurface,n,1,1,256,1,1,0,NULL,args,NULL));
        CHECK(cuMemcpyDtoH(out,outputs,n*sizeof(jint)));
        count-=n; in+=n; out+=n;
    }
    return 0;
}

// No variant search or climate reclassification. The input describes just
// the strictly validated shapes whose coordinates the query still needs.
__declspec(dllexport) int helix_portal_point_264_v1(
        const HelixPortalPoint264 *in, jint *out, int count, int cover, const unsigned char *expected) {
    if (!in || !out || !expected || count<=0) return -1;
    for (unsigned i=0; i<sizeof fingerprint; i++) if(expected[i]!=fingerprint[i]) return -2;
    if (!context) {
        int status=init();
        if (status) return status;
    }
    CHECK(cuCtxSetCurrent(context));
    if(!scratch) CHECK(cuMemAlloc(&scratch,SCRATCH_FLOATS*sizeof(float)));
    void *args[]={&inputs,&outputs,&scratch};
    const int capacity=SCRATCH_FLOATS/((cover?6:5)*384);
    _Static_assert(sizeof(HelixPortalPoint264)==56,"portal projection ABI");
    _Static_assert(SCRATCH_FLOATS/(5*384)<=CAPACITY,"projection inputs exceed buffer");
    while (count>0) {
        int n=count>capacity?capacity:count;
        CHECK(cuMemcpyHtoD(inputs,in,n*sizeof *in));
        CHECK(cuLaunchKernel(cover?portalCover:portalPoint,n,1,1,256,1,1,0,NULL,args,NULL));
        CHECK(cuMemcpyDtoH(out,outputs,n*sizeof *out));
        count-=n; in+=n; out+=n;
    }
    return 0;
}

__declspec(dllexport) int helix_cover_264_v1(
        const HelixCoverProbe264 *in, jint *out, int count, const unsigned char *expected) {
    if (!in || !out || !expected || count<=0) return -1;
    for (unsigned i=0; i<sizeof fingerprint; i++) if(expected[i]!=fingerprint[i]) return -2;
    if (!context) {
        int status=init();
        if (status) return status;
    }
    CHECK(cuCtxSetCurrent(context));
    if(!scratch) CHECK(cuMemAlloc(&scratch,SCRATCH_FLOATS*sizeof(float)));
    void *args[]={&inputs,&outputs,&scratch};
    _Static_assert(sizeof(HelixCoverProbe264)==24,"terrain probe ABI");
    _Static_assert(SCRATCH_FLOATS>=CAPACITY*384,"insufficient probe buffer");
    while (count>0) {
        int n=count>CAPACITY?CAPACITY:count;
        CHECK(cuMemcpyHtoD(inputs,in,n*sizeof *in));
        CHECK(cuLaunchKernel(pointTerrain,n,1,1,256,1,1,0,NULL,args,NULL));
        CHECK(cuMemcpyDtoH(out,outputs,n*sizeof *out));
        count-=n; in+=n; out+=n;
    }
    return 0;
}

// The return mask is indexed by the seven 26.4 portal variants. Only the
// six Overworld variants compete there, while every Nether biome permits 6.
__declspec(dllexport) int helix_portal_rolls_264_v1(
        const jlong *in, jint *out, int count, const jint *required, int nether,
        const unsigned char *expected) {
    if (!in || !out || !expected || !required || count<=0) return -1;
    for (unsigned i=0; i<sizeof fingerprint; i++) if(expected[i]!=fingerprint[i]) return -2;
    if (!context) {
        int status=init();
        if (status) return status;
    }
    CHECK(cuCtxSetCurrent(context));
    CHECK(cuMemcpyHtoD(limits,required,27*sizeof(jint)));
    while (count>0) {
        int n=count>CAPACITY?CAPACITY:count;
        void *args[]={&inputs,&outputs,&limits,&n,&nether};
        CHECK(cuMemcpyHtoD(inputs,in,n*11*sizeof(jlong)));
        CHECK(cuLaunchKernel(portalRolls,(n+31)/32,1,1,256,1,1,0,NULL,args,NULL));
        CHECK(cuMemcpyDtoH(out,outputs,n*sizeof(jint)));
        count-=n; in+=11*n; out+=n;
    }
    return 0;
}

extern int chest_neighbors(const HelixStart264*,int,int,const unsigned char*,int*,int);
// The driver serializes this workspace along with inputs, outputs and limits.
#define GEOMETRY_PITCH 2048
static int geometry_host[128*GEOMETRY_PITCH];
// Each projected chest group returns status, X/Y/Z and twenty item counts.
// Separate launches avoid accumulating per-block state across templates.
__declspec(dllexport) int helix_chests_264_v1(
        const HelixStart264 *in, jint *out, int count, int tag, const unsigned char *expected) {
    if(!in || !out || !expected || count<=0 ||
       (tag!=32 && tag!=128 && tag!=64 && tag!=65)) return -1;
    for(unsigned i=0;i<sizeof fingerprint;i++) if(expected[i]!=fingerprint[i]) return -2;
    if(!context) { int err=init(); if(err) return err; }
    CHECK(cuCtxSetCurrent(context));
    if(!scratch) CHECK(cuMemAlloc(&scratch,SCRATCH_FLOATS*sizeof(float)));
    CUfunction layout,columns,finish,carve;
    CHECK(cuModuleGetFunction(&carve,module,"chestCarve"));
    CHECK(cuModuleGetFunction(&layout,module,"chestLayout"));
    CHECK(cuModuleGetFunction(&columns,module,"chestColumns"));
    CHECK(cuModuleGetFunction(&finish,module,"chestHeight"));
    int stride=tag==32?1:tag==128?441:252;
    int cap=SCRATCH_FLOATS/(384*stride);
    if(cap>CLASSIFY_BATCH/24) cap=CLASSIFY_BATCH/24;
    CUdeviceptr heights=limits+CLASSIFY_BATCH*8*sizeof(jint);
    CUdeviceptr mask=heights+(size_t)cap*stride*sizeof(jint);
    CUdeviceptr geometry=mask+(size_t)cap*stride*12*sizeof(jint);
    int pitch=GEOMETRY_PITCH;
    if(cap>128) cap=128;
    _Static_assert(CLASSIFY_BATCH*482>=13*(SCRATCH_FLOATS/384)+128*GEOMETRY_PITCH,"carver buffer overflow");
    while(count>0) {
        int n=count>cap?cap:count;
        if(chest_neighbors(in,n,tag,expected,geometry_host,pitch)) return -3;
        CHECK(cuMemcpyHtoD(geometry,geometry_host,n*pitch*sizeof(jint)));
        CHECK(cuMemcpyHtoD(inputs,in,n*sizeof(*in)));
        CHECK(cuMemsetD32Async(mask,0,(size_t)n*stride*12,NULL));
        void *m[]={&inputs,&limits,&mask,&stride};
        void *a[]={&inputs,&tag,&outputs,&limits,&n};
        void *b[]={&inputs,&limits,&heights,&stride,&scratch,&mask,&rows,&geometry,&pitch};
        void *c[]={&limits,&heights,&stride,&outputs,&n};
        CHECK(cuLaunchKernel(layout,(n+127)/128,1,1,128,1,1,0,NULL,a,NULL));
        CHECK(cuLaunchKernel(carve,n*12,1,1,320,1,1,0,NULL,m,NULL));
        CHECK(cuLaunchKernel(columns,n*stride,1,1,256,1,1,0,NULL,b,NULL));
        CHECK(cuLaunchKernel(finish,(n+127)/128,1,1,128,1,1,0,NULL,c,NULL));
        CHECK(cuMemcpyDtoH(out,outputs,24*n*sizeof(jint)));
        count-=n; in+=n; out+=24*n;
    }
    return 0;
}

// One verdict per row in the 15 x 15 monument footprint.
__declspec(dllexport) int helix_monument_264_v1(
        const HelixStart264 *in, jint *out, int count, const unsigned char *expected) {
    if(!in || !out || !expected || count<=0) return -1;
    for(unsigned i=0;i<sizeof fingerprint;i++) if(expected[i]!=fingerprint[i]) return -2;
    if(!context) {
        int status=init();
        if(status) return status;
    }
    CHECK(cuCtxSetCurrent(context));
    int edges;
    void *args[]={&inputs,&rows,&outputs,&edges};
    while(count>0) {
        int n=count>CLASSIFY_BATCH/15?CLASSIFY_BATCH/15:count;
        CHECK(cuMemcpyHtoD(inputs,in,n*sizeof(*in)));
        edges=1;
        CHECK(cuLaunchKernel(monumentRows,2*n,1,1,256,1,1,0,NULL,args,NULL));
        edges=0;
        CHECK(cuLaunchKernel(monumentRows,13*n,1,1,256,1,1,0,NULL,args,NULL));
        CHECK(cuMemcpyDtoH(out,outputs,15*n*sizeof(*out)));
        out+=15*n;
        in+=n;
        count-=n;
    }
    return 0;
}

// The native mixed scanner supplies the same 11-word records as JNI.
// One caller at a time owns the context buffers. The ABI is specific to
// 26.4 so a mismatched bundle can fall back to the Java worker.
__declspec(dllexport) int helix_classify_264_v1(
        jlong *input, jint *output, int count, int mode, const unsigned char *expected) {
    if (!input || !output || !expected || count <= 0 || (mode != 1 && mode != 3 && mode != 4 && mode != 6 && mode != 7 && mode != 8)) return -1;
    for (unsigned i = 0; i < sizeof fingerprint; i++)
        if (expected[i] != fingerprint[i]) return -2;
    return run(input, output, count, mode==1?5:mode, NULL, NULL);
}

// Presence checks use compact requests and the exact same resolver modes.
__declspec(dllexport) int helix_presence_264_v1(
        const HelixStart264 *starts, jint *output, int count, int village, const unsigned char *expected) {
    if(!starts || !output || !expected || count<=0) return -1;
    for(unsigned i=0;i<sizeof fingerprint;i++) if(expected[i]!=fingerprint[i]) return -2;
    return run(NULL,output,count,village?5:3,starts,NULL);
}

__declspec(dllexport) int helix_region_264_v1(
        const jlong *seeds, jint *output, int count, int village,
        const HelixRegion264 *region, const unsigned char *expected) {
    if(!seeds || !output || !region || !region->bound || !expected || count<=0) return -1;
    for(unsigned i=0;i<sizeof fingerprint;i++) if(expected[i]!=fingerprint[i]) return -2;
    return run(seeds,output,count,region->tag?8:village?5:3,NULL,region);
}

__declspec(dllexport) int helix_dimension_264_v1(
        const HelixStart264 *starts,jint *out,int count,int tag,const unsigned char *expected) {
    if(!starts || !out || count<=0 || !expected) return -1;
    if(tag!=HELIX_END_CITY_264 && (tag<HELIX_FORTRESS_264 || tag>HELIX_FOSSIL_264)) return -1;
    for(unsigned i=0;i<sizeof fingerprint;i++) if(expected[i]!=fingerprint[i]) return -2;
    HelixRegion264 r={0};
    r.tag=tag;
    return run(NULL,out,count,8,starts,&r);
}

__declspec(dllexport) int helix_rings_264_v1(
        const HelixRing264 *rings,int *out,int count,const unsigned char *expected) {
    if(!rings || !out || count<=0 || !expected) return -1;
    for(unsigned i=0;i<sizeof fingerprint;i++) if(expected[i]!=fingerprint[i]) return -2;
    if(!context) {
        int status=init();
        if(status) return status;
    }
    CHECK(cuCtxSetCurrent(context));
    static CUfunction samples,selectRing;
    if(!samples) CHECK(cuModuleGetFunction(&samples,module,"ringSamples"));
    if(!selectRing) CHECK(cuModuleGetFunction(&selectRing,module,"ringSelect"));
    const int capacity=1024;
    _Static_assert(1024*HELIX_RING_POINTS*sizeof(jlong)<=CLASSIFY_BATCH*5*98*sizeof(jint),
                   "ring search exceeds shared workspace");
    while(count>0) {
        int n=count>capacity?capacity:count;
        CHECK(cuMemcpyHtoD(inputs,rings,n*sizeof(*rings)));
        void *args[]={&inputs,&rows,&limits};
        CHECK(cuLaunchKernel(samples,(HELIX_RING_POINTS+255)/256,n,1,256,1,1,0,NULL,args,NULL));
        void *pick[]={&inputs,&limits,&outputs,&n};
        CHECK(cuLaunchKernel(selectRing,(n+63)/64,1,1,64,1,1,0,NULL,pick,NULL));
        CHECK(cuMemcpyDtoH(out,outputs,2*n*sizeof(*out)));
        rings+=n; out+=2*n; count-=n;
    }
    return 0;
}

__declspec(dllexport) int helix_shafts_264_v1(
        const HelixStart264 *starts,HelixShaft264 *out,int count,const unsigned char *expected) {
    if(!starts || !out || count<=0 || !expected) return -1;
    for(unsigned i=0;i<sizeof fingerprint;i++) if(expected[i]!=fingerprint[i]) return -2;
    if(!context) {
        int status=init();
        if(status) return status;
    }
    CHECK(cuCtxSetCurrent(context));
    static CUfunction shaftColumn;
    if(!shaftColumn) CHECK(cuModuleGetFunction(&shaftColumn,module,"shaftColumn"));
    void *args[]={&inputs,&rows,&limits};
    while(count>0) {
        int n=count>CLASSIFY_BATCH?CLASSIFY_BATCH:count;
        CHECK(cuMemcpyHtoD(inputs,starts,n*sizeof(*starts)));
        CHECK(cuLaunchKernel(shaftColumn,n,1,1,128,1,1,0,NULL,args,NULL));
        CHECK(cuMemcpyDtoH(out,limits,n*sizeof(*out)));
        starts+=n; out+=n; count-=n;
    }
    return 0;
}

// Coordinates have already passed placement in mixed mode. Reuse the same
// detailed generation kernels as the full scan, including on wide searches.
__declspec(dllexport) int helix_details_264_v1(
        const HelixStart264 *starts,jint *out,int count,int tag,const unsigned char *expected) {
    if(!starts || !out || count<=0 || !expected || !hasDetails(tag)) return -1;
    for(unsigned i=0;i<sizeof fingerprint;i++) if(expected[i]!=fingerprint[i]) return -2;
    HelixRegion264 r={0};
    r.tag=tag;
    return run(NULL,out,count,8,starts,&r);
}

// This entry point identifies the complete start-tag table independently of
// the older village/portal classifier ABI. A stale DLL falls back to vanilla.
__declspec(dllexport) int helix_starts_264_v1(
        jlong *input, jint *output, int count, const unsigned char *expected) {
    return helix_classify_264_v1(input, output, count, 8, expected);
}

JNIEXPORT jint JNICALL Java_GPULootSeedFinder_loot12111_VillageGpu264_classifyStructures(
        JNIEnv *env,jclass cls,jlongArray input,jintArray output,jint mode) {
    int count=(*env)->GetArrayLength(env,output);
    if((jlong)count*11!=(*env)->GetArrayLength(env,input)) return -1;
    jlong *in=(*env)->GetLongArrayElements(env,input,NULL);
    if(!in) return -1;
    jint *out=(*env)->GetIntArrayElements(env,output,NULL);
    int status=out?run(in,out,count,mode,NULL,NULL):-1;
    if(out) (*env)->ReleaseIntArrayElements(env,output,out,status?JNI_ABORT:0);
    (*env)->ReleaseLongArrayElements(env,input,in,JNI_ABORT);
    return status;
}

JNIEXPORT jbyteArray JNICALL Java_GPULootSeedFinder_loot12111_VillageGpu264_fingerprint(
        JNIEnv *env,jclass cls) {
    jbyteArray result=(*env)->NewByteArray(env,sizeof fingerprint);
    if(result) (*env)->SetByteArrayRegion(env,result,0,sizeof fingerprint,(const jbyte *)fingerprint);
    return result;
}

#include "linked_dispatch.h"

#include "full_scan_dispatch.h"

extern int biome_zoom_seeds(const HelixStart264*,int,unsigned long long*);
__declspec(dllexport) int helix_biomes_26_v1(
    const HelixStart264 *in,int *out,int n,int y,int radius,int dim,int version,
    unsigned long long lo,unsigned long long hi) {
    if(!in || !out || n<1 || radius<0 || radius>8192 || (version!=3 && version!=4)) return -1;
    if(!context) { int err=init(); if(err) return err; }
    CHECK(cuCtxSetCurrent(context));
    CUfunction f;
    CHECK(cuModuleGetFunction(&f,module,"filterBiomes"));
    unsigned long long zoom[4096];
    while(n) {
        int cap=radius>256?16:radius>64?256:4096;
        int count=n>cap?cap:n;
        if(biome_zoom_seeds(in,count,zoom)) return -2;
        CHECK(cuMemcpyHtoD(inputs,in,count*sizeof(*in)));
        CHECK(cuMemcpyHtoD(limits,zoom,count*sizeof(*zoom)));
        void *args[]={&inputs,&limits,&rows,&outputs,&y,&radius,&dim,&version,&lo,&hi};
        CHECK(cuLaunchKernel(f,count,1,1,radius>16?256:64,1,1,0,NULL,args,NULL));
        CHECK(cuMemcpyDtoH(out,outputs,count*sizeof(int)));
        in+=count; out+=count; n-=count;
    }
    return 0;
}

__declspec(dllexport) int helix_spawn_chunks_26_v1(
    const unsigned long long *seeds,int *out,int n,int version) {
    if(!seeds || !out || n<1 || (version!=3 && version!=4)) return -1;
    if(!context) { int err=init(); if(err) return err; }
    CHECK(cuCtxSetCurrent(context));
    CUfunction f;
    CHECK(cuModuleGetFunction(&f,module,"spawnChunks"));
    while(n) {
        int count=n>4096?4096:n;
        CHECK(cuMemcpyHtoD(inputs,seeds,count*sizeof(*seeds)));
        void *args[]={&inputs,&outputs,&version};
        CHECK(cuLaunchKernel(f,count,1,1,128,1,1,0,NULL,args,NULL));
        CHECK(cuMemcpyDtoH(out,outputs,2*count*sizeof(int)));
        seeds+=count; out+=2*count; n-=count;
    }
    return 0;
}

__declspec(dllexport) int helix_world_profile_v1(void) { return WORLD_PROFILE; }

__declspec(dllexport) int helix_eyes_v1(const HelixStart264 *in, int *out,int count,int terrain,
                                      const unsigned char *expected) {
    if(!in || !out || !expected || count<=0)return -1;
    for(unsigned i=0;i<sizeof fingerprint;i++)if(expected[i]!=fingerprint[i])return -2;
    if(!context){int status=init();if(status)return status;}
    CHECK(cuCtxSetCurrent(context));
    if(!scratch)CHECK(cuMemAlloc(&scratch,SCRATCH_FLOATS*sizeof(float)));
    CUfunction layout,carve,columns,roll;
    CHECK(cuModuleGetFunction(&layout,module,"eyeLayout"));
    CHECK(cuModuleGetFunction(&carve,module,"eyeCarve"));
    CHECK(cuModuleGetFunction(&columns,module,"eyeColumns"));
    CHECK(cuModuleGetFunction(&roll,module,"eyeRolls"));
    enum { capacity=32 };
    _Static_assert(capacity*1024*384<=SCRATCH_FLOATS,"eye columns");
    _Static_assert(capacity*(32768+1024*12*4)<=CLASSIFY_BATCH*5*98*4,"eye layout");
    CUdeviceptr mask=limits+capacity*32768;
    while(count>0){
        int n=count>capacity?capacity:count;
        CHECK(cuMemcpyHtoD(inputs,in,n*sizeof(*in)));
        void *a[]={&inputs,&limits,&n};
        void *b[]={&inputs,&limits,&mask};
        void *c[]={&inputs,&limits,&mask,&scratch,&rows};
        void *d[]={&inputs,&limits,&outputs,&n};
        CHECK(cuLaunchKernel(layout,n,1,1,1,1,1,0,NULL,a,NULL));
        if(terrain){
            CHECK(cuMemsetD32Async(mask,0,(size_t)n*1024*12,NULL));
            CHECK(cuLaunchKernel(carve,n*12,1,1,320,1,1,0,NULL,b,NULL));
            CHECK(cuLaunchKernel(columns,n*1024,1,1,256,1,1,0,NULL,c,NULL));
        }
        CHECK(cuLaunchKernel(roll,n,1,1,1,1,1,0,NULL,d,NULL));
        CHECK(cuMemcpyDtoH(out,outputs,4*n*sizeof(int)));
        in+=n;out+=4*n;count-=n;
    }
    return 0;
}
