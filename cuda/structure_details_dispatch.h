// Included from village_jni.c. Slots are reused under the classifier lock.
static CUfunction collectDetails,cornerWitness,templeWitness,cornerResolve,finishDetails;
static CUdeviceptr detailsBuffer;

static int hasDetails(int tag) {
    return tag==128 || tag==256 || tag==4096 || tag==8192;
}

static int detailedStarts(int tag,int size) {
    const unsigned maxRows=CLASSIFY_BATCH;
    if(!detailsBuffer) {
        CHECK(cuModuleGetFunction(&collectDetails,module,"collectDetails"));
        CHECK(cuModuleGetFunction(&cornerWitness,module,"cornerWitness"));
        CHECK(cuModuleGetFunction(&templeWitness,module,"templeWitness"));
        CHECK(cuModuleGetFunction(&cornerResolve,module,"cornerResolve"));
        CHECK(cuModuleGetFunction(&finishDetails,module,"finishDetails"));
        const unsigned stride=sizeof(HelixStart264)+sizeof(HelixDetail264)+15*sizeof(jint);
        CHECK(cuMemAlloc(&detailsBuffer,maxRows*stride+sizeof(unsigned)));
    }
    CUdeviceptr starts=detailsBuffer,info=starts+maxRows*sizeof(HelixStart264);
    CUdeviceptr values=info+maxRows*sizeof(HelixDetail264),count=values+maxRows*15*sizeof(jint);
    CHECK(cuMemsetD32Async(count,0,1,NULL));
    void *collect[]={&inputs,&outputs,&limits,&size,&starts,&info,&count};
    CHECK(cuLaunchKernel(collectDetails,(size+127)/128,1,1,128,1,1,0,NULL,collect,NULL));
    unsigned n;
    CHECK(cuMemcpyDtoH(&n,count,sizeof(n)));
    if(!n) return 0;
    if(n>(unsigned)size) return -1;
    if(tag==4096) {
        int edges=1;
        void *args[]={&starts,&rows,&values,&edges};
        CHECK(cuLaunchKernel(monumentRows,2*n,1,1,256,1,1,0,NULL,args,NULL));
        edges=0;
        CHECK(cuLaunchKernel(monumentRows,13*n,1,1,256,1,1,0,NULL,args,NULL));
    } else {
        // Four columns per structure. Each resolve launch fits the shared
        // scratch even when every input candidate passes the biome gate.
        const unsigned batch=SCRATCH_FLOATS/(4*384);
        for(unsigned base=0;base<n;base+=batch) {
            unsigned k=n-base>batch?batch:n-base;
            CUdeviceptr p=starts+base*sizeof(HelixStart264),d=info+base*sizeof(HelixDetail264);
            CUdeviceptr v=values+base*4*sizeof(jint);
            void *args[]={&p,&d,&v,&scratch};
            if(tag==8192) CHECK(cuLaunchKernel(cornerWitness,4*k,1,1,160,1,1,0,NULL,args,NULL));
            else CHECK(cuLaunchKernel(templeWitness,k,1,1,192,1,1,0,NULL,args,NULL));
            CHECK(cuLaunchKernel(cornerResolve,4*k,1,1,256,1,1,0,NULL,args,NULL));
        }
    }
    void *finish[]={&info,&values,&limits,&outputs,&n,&tag};
    CHECK(cuLaunchKernel(finishDetails,(n+127)/128,1,1,128,1,1,0,NULL,finish,NULL));
    return 0;
}
