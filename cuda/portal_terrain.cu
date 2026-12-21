// Biome queries sample at the lower corner of a four-block quart.
__device__ void sampleXZ(const long long *input, int *point, float *coord) {
    __shared__ Perlin p[LAYERS];
    __shared__ double x,z;
    __shared__ float terms[LAYERS], shift[2][6];
    int t=threadIdx.x;
    if(t<LAYERS) p[t].init(input[0],layers[t]);
    __syncthreads();
    if(t<6) {
        double a=(int(input[1])&~3)*.25*layers[t].freq,b=(int(input[2])&~3)*.25*layers[t].freq;
        shift[0][t]=layers[t].amp*p[t].sample(a,0,b);
        shift[1][t]=layers[t].amp*p[t].sample(b,a,0);
    }
    __syncthreads();
    if(!t) {
        float a=0,b=0;
        for(int i=0;i<6;i++) { a+=shift[0][i]; b+=shift[1][i]; }
        x=(int(input[1])&~3)*.25+4*a;
        z=(int(input[2])&~3)*.25+4*b;
    }
    __syncthreads();
    if(t>=6 && t<LAYERS) {
        double f=layers[t].freq;
        terms[t]=layers[t].amp*p[t].sample(x*f,0,z*f);
    }
    __syncthreads();
    if(t<5) {
        float v=0;
        for(int i=starts[t];i<starts[t+1];i++) v+=terms[i];
        point[t]=int(v*10000.f);
        if(t>=2) coord[t-2]=v;
        if(t==4) coord[3]=folded(v);
    }
    __syncthreads();
}

// 26.4 ruined portals test the biome at the chunk origin, even when the
// template has been rotated or mirrored. Determine the possible variants
// across all heights before inspecting any terrain. A cross-tag tie needs
// vanilla's previous-biome history, so retain the priority and all nearest depth groups.
extern "C" __global__ void portalClimate(const long long *input,const short *boxes,int *output,int *limits,int variantRequired) {
    using namespace terrain;
    constexpr int nc=sizeof(caves)/sizeof(caves[0]);
    __shared__ float coord[4],offset;
    __shared__ int point[5],winner,lowest,possible,tie;
    __shared__ U caveDistance[nc],surface[2];
    int t=threadIdx.x;
    input+=11*blockIdx.x;
    if(!t) { lowest=-64; possible=0; tie=0; }
    sampleXZ(input, point, coord);
    // A null limits buffer requests just the surface biome tags.
    // Both surface depth groups have the same partition. A cave can
    // displace the surface winner, but can never add a chest biome.
    if(!limits) {
        if(!t) {
            U d;
            output[blockIdx.x]=surfaceCell(boxes,point,d)[0];
        }
        return;
    }
    if(!t) {
        U d;
        const short *cell=surfaceCell(boxes,point,d);
        winner=cell[1]&7;
        for(int k=0;k<2;k++) surface[k]=(d<<16)|(cell[2+k]<<3)|winner;
        offset=offsetAt(coord);
    }
    if(t<nc) {
        U d=0;
        for(int i=0;i<5;i++) {
            int k=i==4?10:i*2;
            d+=penalty(point[i],caves[t][k],caves[t][k+1]);
        }
        caveDistance[t]=d;
    }
    __syncthreads();
    if(t<97) {
        int y=t*4-64,d=int(depthAt(offset,y)*10000.f);
        U distance=~0ULL;
        int tag=0,priority=8192,group=0,tied=0;
        bool ambiguous=false;
        for(int i=0;i<nc+2;i++) {
            int c=i-2;
            U value=i<2 ? (surface[i]>>16)+penalty(d,i*10000,i*10000)
                        : caveDistance[c]+penalty(d,caves[c][8],caves[c][9]);
            int candidate=i<2 ? (1<<int(surface[i]&7)) : portalCaves[c];
            int rank=i<2 ? int(surface[i]&65535)>>3 : caveRank[c];
            if(value<distance) {
                priority=8192; distance=value; tied=0; ambiguous=false;
            }
            if(value==distance) {
                if(tied && candidate!=tag) ambiguous=true;
                tied|=1<<i;
                if(rank<priority) { priority=rank; tag=candidate; group=i; }
            }
        }
        // A previous leaf remains nearest iff its group is still tied.
        // Within each surface depth group the XZ ordering is constant.
        limits[gridDim.x+blockIdx.x*97+t]=tag|(group<<8)|(tied<<16);
        if(ambiguous) atomicOr(&tie,1);
        atomicOr(&possible,tag);
        if(ambiguous || tag!=(1<<winner)) atomicMax(&lowest,y+4);
    }
    __syncthreads();
    if(!t) {
        // A position for which none of the possible biome variants
        // rolled the requested loot cannot require terrain projection.
        if(variantRequired==2 && !tie && !(possible & int(U(input[9])>>32))) {
            output[blockIdx.x]=-2;
            limits[blockIdx.x]=0;
            return;
        }
        // Low bits are the union of possible tags. Bits 8..13 indicate
        // a variant whose biome check is guaranteed at its actual origin.
        output[blockIdx.x]=tie?-1:possible|(lowest==-64?(256<<winner):0);
        // For an existence test only, a witness strictly above every
        // tied quart proves the surface variant can always generate. Keep
        // the negative mask for exact replay if there is no such witness.
        limits[blockIdx.x]=tie && variantRequired!=3?0:((lowest+64)<<4)|(winner+1);
    }
}

// Shape A (standard and mountain) consumes a setup draw, shape B does not.
// Java supplies the exact bounding boxes and random setup. To prove a lower
// bound on the final Y, find a solid center high enough for the initial Y,
// then prove that at least three corners support the same candidate level.
// Unproven placements continue to the exact aquifer kernel.
extern "C" __global__ void portalHeight(const long long *input,int *output,const int *limits) {
    using namespace terrain;
    __shared__ Perlin noise[TOTAL_LAYERS];
    __shared__ Column columns[20];
    __shared__ Corner grid[60];
    __shared__ int solidTop, support[16],lowest;
    int t=threadIdx.x, code=limits[blockIdx.x];
    int v=(code&15)-1, floorY=(code>>4)-64;
    if(!code || floorY==-64 || floorY>216) return;
    input+=11*blockIdx.x;
    bool setup=v==0 || v==4;
    const long long *shape=input+(setup?3:7);
    int height=int(shape[0]>>32);
    bool buried=setup && (shape[1]>>32)!=0;
    // A portal never descends past -49. For a lower threshold only
    // the initial draw needs a height bound, even for buried Standard.
    bool terminal=floorY<=-49;
    if(buried && !terminal && (v==0 || floorY>70)) return;
    int margin=v==1?height-2:buried?height:0;
    int minX=int(shape[0]),minZ=int(shape[1]),maxX=int(shape[2]),maxZ=int(shape[3]);
    int cx=minX+(maxX-minX+1)/2,cz=minZ+(maxZ-minZ+1)/2;
    if(!t) { solidTop=-1000; lowest=1000; }
    initHeight(noise,input[0],t);
    __syncthreads();
    __shared__ int xz[40];
    if(t<20) {
        int col=t/4;
        int x=col==0?cx:((col-1)&1)?maxX:minX;
        int z=col==0?cz:col>2?maxZ:minZ;
        xz[t]=(x&~3)+4*(t&1);
        xz[t+20]=(z&~3)+2*(t&2);
    }
    __syncthreads();
    if(terminal) {
        if(t<4) xz[t+4]=xz[t+20];
        __syncthreads();
        columnsXZ<4>(noise,xz,columns);
    } else columnsXZ<20>(noise,xz,columns);
    bool initialized=false;
    // At a lattice plane there is no vertical interpolation. First try
    // one plane for all four supports and one for the center's margin.
    int plane=(floorY+7)&~7, center=(plane+margin+7)&~7;
    if((!buried || terminal || plane<=70) && center<256) {
        if(__syncthreads_or(t<(terminal?4:20) && needsBlended(columns[t],t<4?center:plane))) {
            bool retry=t<40 && initBlended(noise,input[0],t);
            if(__syncthreads_or(retry) && !t) initBlended(noise,input[0],-1);
            __syncthreads();
            initialized=true;
        }
        if(t<(terminal?4:20)) {
            int col=t/4;
            int x=col==0?cx:((col-1)&1)?maxX:minX;
            int z=col==0?cz:col>2?maxZ:minZ;
            auto q=sample(noise,columns[t],(x&~3)+4*(t&1),col?plane:center,(z&~3)+2*(t&2));
            grid[col*8+(t&3)]=grid[col*8+(t&3)+4]=q;
        }
        __syncthreads();
        if(t<(terminal?1:5)) {
            int x=t==0?cx:((t-1)&1)?maxX:minX;
            int z=t==0?cz:t>2?maxZ:minZ;
            support[t]=solid(grid+8*t,(x&3)*.25f,0,(z&3)*.25f);
        }
        __syncthreads();
        if(support[0] && (terminal || support[1]+support[2]+support[3]+support[4]>=3)) {
            if(!t) {
                int &mask=output[blockIdx.x];
                mask=mask<0?(257<<v):mask|(256<<v);
            }
            return;
        }
        __syncthreads();
    }
    // Most starts have a witness in the first two cells. Pack the five
    // columns into two warps per band. Only advance once the entire block
    // agrees that the paired witnesses are still missing.
    for(int band=0;band<3;band++) {
        int base=(floorY&~7)+16*band;
        if(t<16) support[t]=0;
        if(!initialized && __syncthreads_or(t<(terminal?12:60) && needsBlended(columns[4*(t/12)+(t&3)],
              base+(t%12)/4*8+(t>=12?0:(margin&~7))))) {
            bool retry=t<40 && initBlended(noise,input[0],t);
            if(__syncthreads_or(retry) && !t) initBlended(noise,input[0],-1);
            __syncthreads();
            initialized=true;
        }
        if(t<(terminal?12:60)) {
            int col=t/12;
            int x=col==0?cx:((col-1)&1)?maxX:minX;
            int z=col==0?cz:col>2?maxZ:minZ;
            int y=base+(t%12)/4*8+(col?0:(margin&~7));
            grid[t]=sample(noise,columns[4*col+(t&3)],(x&~3)+4*(t&1),y,(z&~3)+2*(t&2));
        }
        __syncthreads();
        if(t<(terminal?16:80)) {
            int col=t/16;
            int x=col==0?cx:((col-1)&1)?maxX:minX;
            int z=col==0?cz:col>2?maxZ:minZ;
            int h=base+(t&15)+(col?0:(margin&~7));
            const Corner *cell=grid+12*col+4*((t&15)/8);
            if(h>=floorY && h<256 && solid(cell,(x&3)*.25f,(h&7)*.125f,(z&3)*.25f)) {
                if(!col) atomicMax(&solidTop,h);
                else atomicAdd(&support[t&15],1);
            }
        }
        __syncthreads();
        if(t<16 && support[t]>=3 && (!buried || base+t<=70)) atomicMin(&lowest,base+t);
        __syncthreads();
        if((terminal?floorY:lowest)+margin<=solidTop) {
            if(!t) {
                int &mask=output[blockIdx.x];
                mask=mask<0?(257<<v):mask|(256<<v);
            }
            return;
        }
    }
}
