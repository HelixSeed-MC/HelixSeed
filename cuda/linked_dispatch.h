// Plan changes only between completed scans. The producer owns these
// streams and buffers. Generation can run concurrently in the same context.
#include "linked_plan.h"
typedef unsigned long long LinkWord;
typedef struct {
    CUstream stream;
    CUevent start, done, transfer, read;
    CUdeviceptr hits, output;
    unsigned capacity, limit;
    int pending;
} LinkSlot;
static LinkSlot linkSlots[8];
static LinkedBatch264 linkPlan;
static LinkedGraph264 graphPlan;
static CUdeviceptr linkPairs;
static CUfunction linkKernel;

__declspec(dllexport) int helix_linked_setup_v4(const LinkedBatch264 *plan,const LinkedPair264 *pairs,
                                            const LinkedGraph264 *graph,const LinkedRegion264 *regions) {
    if (!graph || graph->count>8 || graph->terms>64 ||
        (graph->count && (!regions || !graph->terms))) return -1;
    if (!plan || (!pairs && plan->terms) || plan->terms>2048 || plan->count>8) return -1;
    if(!context) {
        int status=init();
        if(status) return status;
    }
    CHECK(cuCtxSetCurrent(context));
    CHECK(cuModuleGetFunction(&linkKernel,module,graph->count ? "linkedGraph" : "linkedPlacement"));
    size_t bytes=graph->count ? graph->terms*sizeof(*regions) : plan->terms*sizeof(*pairs);
    // Keep streams and output allocations between searches. Replace the
    // plan only after all submissions from the previous request drained.
    for(unsigned i=0;i<8;i++) if(linkSlots[i].pending) return -1;
    if(linkPairs) {
        CHECK(cuMemFree(linkPairs));
        linkPairs=0;
    }
    CHECK(cuMemAlloc(&linkPairs,bytes ? bytes : 1));
    if(bytes) CHECK(cuMemcpyHtoD(linkPairs,graph->count ? (const void*)regions : (const void*)pairs,bytes));
    // This DLL is linked without a C runtime.
    __builtin_memcpy_inline(&graphPlan,graph,sizeof(graphPlan));
    __builtin_memcpy_inline(&linkPlan,plan,sizeof(linkPlan));
    return 0;
}

__declspec(dllexport) int helix_linked_submit_v1(unsigned id,LinkWord first,unsigned n,unsigned limit) {
    if(id>=8 || !n || limit>n || !linkPairs || linkSlots[id].pending) return -1;
    CHECK(cuCtxSetCurrent(context));
    LinkSlot *s=linkSlots+id;
    if(!s->stream) {
        CHECK(cuStreamCreate(&s->stream,CU_STREAM_NON_BLOCKING));
        CHECK(cuEventCreate(&s->start,0));
        CHECK(cuEventCreate(&s->done,0));
        CHECK(cuEventCreate(&s->transfer,0));
        CHECK(cuEventCreate(&s->read,0));
        CHECK(cuMemAlloc(&s->hits,sizeof(unsigned)));
    }
    if(limit>s->capacity) {
        if(s->output) CHECK(cuMemFree(s->output));
        s->capacity=0;
        s->output=0;
        CHECK(cuMemAlloc(&s->output,sizeof(LinkWord)*limit));
        s->capacity=limit;
    }
    s->limit=limit;
    CHECK(cuMemsetD32Async(s->hits,0,1,s->stream));
    CHECK(cuEventRecord(s->start,s->stream));
    void *args[]={&first,&n,graphPlan.count ? (void*)&graphPlan : (void*)&linkPlan,&linkPairs,&s->output,&s->hits,&limit};
    CHECK(cuLaunchKernel(linkKernel,1+(n-1)/256,1,1,256,1,1,0,s->stream,args,NULL));
    CHECK(cuEventRecord(s->done,s->stream));
    s->pending=1;
    return 0;
}

__declspec(dllexport) int helix_linked_collect_v1(unsigned id,LinkWord *out,LinkWord capacity,
        unsigned *hits,double *kernelSeconds,double *transferSeconds) {
    if(id>=8 || !linkSlots[id].pending || !hits) return -1;
    CHECK(cuCtxSetCurrent(context));
    LinkSlot *s=linkSlots+id;
    CHECK(cuEventRecord(s->transfer,s->stream));
    CHECK(cuMemcpyDtoHAsync(hits,s->hits,sizeof(*hits),s->stream));
    CHECK(cuStreamSynchronize(s->stream));
    unsigned take=(*hits<s->limit)?*hits:s->limit;
    if(take>capacity) take=(unsigned)capacity;
    if(take) CHECK(cuMemcpyDtoHAsync(out,s->output,sizeof(LinkWord)*take,s->stream));
    CHECK(cuEventRecord(s->read,s->stream));
    CHECK(cuStreamSynchronize(s->stream));
    float ms;
    CHECK(cuEventElapsedTime(&ms,s->start,s->done));
    *kernelSeconds=ms*.001;
    CHECK(cuEventElapsedTime(&ms,s->transfer,s->read));
    *transferSeconds=ms*.001;
    s->pending=0;
    return 0;
}

__declspec(dllexport) int helix_linked_reset_v1(void) {
    CHECK(cuCtxSetCurrent(context));
    for(unsigned i=0;i<8;i++) if(linkSlots[i].stream) {
        CHECK(cuStreamSynchronize(linkSlots[i].stream));
        linkSlots[i].pending=0;
    }
    return 0;
}
