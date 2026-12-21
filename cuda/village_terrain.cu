
// Java 26.4 overworld only. The climate kernel establishes a height above
// which every possible projected start is valid. Find solid terrain there
// using the unmodified 4 x 8 x 4 density grid. A failure to find solid never
// rejects a candidate (aquifers can raise WORLD_SURFACE_WG).
namespace terrain {
struct Column { float offset, factor, jagged; };
struct Corner { float density, noodle, thickness, ridgeA, ridgeB; };

__device__ float clampf(float x,float lo,float hi) { return fminf(hi,fmaxf(lo,x)); }
__device__ float stack(const Perlin *p,int name,double x,double y,double z) {
    float sum=0;
    for(int l=name?starts[name-1]:0;l<starts[name];l++) {
        double f=layers[l].freq;
        sum+=layers[l].amp*p[l].sample(x*f,y*f,z*f);
    }
    return sum;
}

__device__ Column column(const Perlin *p,int x,int z) {
    double u=x*.25,v=z*.25;
    double a=u+4*stack(p,N_offset,u,0,v),b=v+4*stack(p,N_offset,v,u,0);
    float coords[4]={stack(p,N_continentalness,a,0,b),stack(p,N_erosion,a,0,b),stack(p,N_ridge,a,0,b),0};
    coords[3]=folded(coords[2]);
    float jag=curve<4>(JAGGEDNESS_ROOT,coords);
    if(jag!=0) {
        float n=stack(p,N_jagged,x*1500.,0,z*1500.);
        jag*=n<0?n*.5f:n;
    }
    return {offsetAt(coords),curve<4>(FACTOR_ROOT,coords),jag};
}


// The four corners of a single village used to leave most of the block
// idle while each lane sampled every climate octave. Distribute independent
// noise evaluations across the block, then sum each stack in Java order.
// The 26.4 layer widths are checked when the module is built. X and Z each
// occupy C entries. Reuse the same 32 slots per corner for the jagged stack.
template<int C>
__device__ void columnsXZ(const Perlin *p, const int *xz, Column *cols) {
    __shared__ float sums[C*32],coords[C][4];
    __shared__ double a[C],b[C];
    int t=threadIdx.x;
    for(int s=t;s<C*6;s+=blockDim.x) {
        int l=s/C,i=s%C;
        double u=xz[i]*.25*layers[l].freq,v=xz[i+C]*.25*layers[l].freq;
        sums[s]=layers[l].amp*p[l].sample(u,0,v);
        sums[s+C*6]=layers[l].amp*p[l].sample(v,u,0);
    }
    __syncthreads();
    if(t<2*C) {
        float sum=0;
        for(int i=0;i<6;i++) sum+=sums[t%C+C*(i+(t/C)*6)];
        if(t<C) a[t]=xz[t]*.25+4*sum;
        else b[t-C]=xz[t]*.25+4*sum;
    }
    __syncthreads();
    for(int s=t;s<C*32;s+=blockDim.x) {
        int l=s/C+14,i=s%C;
        sums[s]=layers[l].amp*p[l].sample(a[i]*layers[l].freq,0,b[i]*layers[l].freq);
    }
    __syncthreads();
    if(t<3*C) {
        float sum=0;
        int i=t%C, axis=t/C;
        for(int k=starts[N_vegetation+axis];k<starts[N_continentalness+axis];k++) sum+=sums[(k-14)*C+i];
        coords[i][axis]=sum;
        if(axis==2) coords[i][3]=folded(sum);
    }
    __syncthreads();
    if(t<C) {
        float *c=coords[t];
        cols[t]={offsetAt(c),curve<4>(FACTOR_ROOT,c),curve<4>(JAGGEDNESS_ROOT,c)};
    }
    if(__syncthreads_or(t<C && cols[t].jagged!=0)) {
        for(int s=t;s<C*32;s+=blockDim.x) {
            int l=s/C+46,i=s%C;
            if(cols[i].jagged!=0) sums[s]=layers[l].amp*p[l].sample(xz[i]*1500.*layers[l].freq,0,xz[i+C]*1500.*layers[l].freq);
        }
        __syncthreads();
        if(t<C && cols[t].jagged!=0) {
            float sum=0;
            for(int k=0;k<32;k++) sum+=sums[k*C+t];
            cols[t].jagged*=sum<0?sum*.5f:sum;
        }
    }
    __syncthreads();
}

// The height proof has no use for temperature, vegetation or aquifers.
// Leave those slots free until the first blended sample is needed.
__device__ void initHeight(Perlin *noise,U seed,int t) {
    int i=t<6?t:t+8;
    if(i<AQUIFER_START) noise[i].init(seed,layers[i]);
}
// Same cutoff as sample(). Below 1.125 the unscaled depth can require
// blended noise. All other corners can use the clamped tunnel expression.
__device__ bool needsBlended(Column c,int y) {
    return y>-64 && y<256 && (depthAt(c.offset,y)+c.jagged)*c.factor < 1.125f;
}

// Old blended terrain noise uses a single ordered RNG stream, unlike the
// independently hashed octaves of normal noise. Reuse the climate slots.
__device__ bool initBlended(Perlin *p,U seed,int layer) {
    U s=seed^0x6a09e667f3bcc909ULL;
    Random128 base(mix(s),mix(s+0x9e3779b97f4a7c15ULL));
    U lo=base.next(), hi=base.next();
    Random128 rng(lo^terrainHash[0],hi^terrainHash[1]);
    if(layer<0) {
        for(int i=0;i<40;i++) p[i].shuffle(rng);
        return false;
    }
    U a=0,b=0;
    for(int i=0;i<128;i++) {
        U bit=((i<64?rng.a:rng.b)>>(i&63))&1;
        a^=jumps[i][layer][0]&(-bit);
        b^=jumps[i][layer][1]&(-bit);
    }
    rng.a=a; rng.b=b;
    return p[layer].shuffle(rng);
}
__device__ float fbm(const Perlin *p,int count,double x,double y,double z,double smear,double amp) {
    float sum=0;
    amp/=double((1<<count)-1);
    for(int i=0;i<count;i++) {
        double f=1./(1<<i);
        sum+=float(amp*(1<<i))*p[i].sample(x*f,y*f,z*f,smear*f);
    }
    return sum;
}
__device__ float blended(const Perlin *p,int x,int y,int z) {
    constexpr double sx=684.412*.25,sy=684.412*.125,smear=sy*8;
    float t=clampf(fbm(p+32,8,x*(sx/80),y*(sy/160),z*(sx/80),smear/160,12.75)+.5f,0,1);
    float low=t==1?0:fbm(p,16,x*sx,y*sy,z*sx,smear,.99998474f);
    if(t==0) return low;
    float high=fbm(p+16,16,x*sx,y*sy,z*sx,smear,.99998474f);
    return t==1?high:interp(t,low,high);
}

__device__ float gradient(int y,int from,int to,float start,float end) {
    return start+(max(from,min(to,y))-from)*((end-start)/(to-from));
}
// Horizontal and vertical multipliers for the density octaves. Three
// spaghetti stacks depend on an earlier sample and use their own scale.
struct Scale { double horizontal, vertical; };
__device__ constexpr Scale terrainScale(int name) {
    switch (name) {
#if PROFILE <= 2
        // EARLY_SCALES
#else
        case N_cave_entrance: return {.75,.5};
        case N_spaghetti_3d_rarity:
        case N_spaghetti_2d_modulator:
        case N_spaghetti_2d_thickness: return {2.,1.};
        case N_cave_layer: return {1.,8.};
        case N_cave_cheese: return {1.,2./3.};
        case N_spaghetti_2d_elevation: return {1.,0.};
        case N_pillar: return {25.,.3};
        case N_noodle_ridge_a:
        case N_noodle_ridge_b: return {8./3.,8./3.};
#endif
        case N_spaghetti_3d_1:
        case N_spaghetti_3d_2:
        case N_spaghetti_2d: return {0.,0.};
        default: return {1.,1.};
    }
}

// Both the single-lane sampler and the block-cooperative sampler use the
// same density expression. Only independent noise evaluations move across
// threads. A nonzero stride supplies their weighted terms, one per corner.
template<int Stride, int Axis>
__device__ float terrainNoise(const Perlin *p, const float *terms, int x, int y, int z) {
    if constexpr (Stride==0) {
        constexpr Scale scale=terrainScale(Axis);
        return stack(p,Axis,x*scale.horizontal,y*scale.vertical,z*scale.horizontal);
    } else {
        float sum=0;
        for(int i=starts[Axis-1];i<starts[Axis];i++)
            sum+=terms[(i-DENSITY_START)*Stride];
        return sum;
    }
}

template<int Stride>
__device__ float tunnels(const Perlin *p,const float *terms,int x,int y,int z,float cheese) {
    #define NOISE(id) terrainNoise<Stride,N_##id>(p,terms,x,y,z)
    float rough=(NOISE(spaghetti_roughness_modulator)*-.05f-.05f)
        *(fabsf(NOISE(spaghetti_roughness))-.4f);
    float r=NOISE(spaghetti_3d_rarity);
    float w=r<-.5f?.75f:r<0?1.f:r<.5f?1.5f:2.f;
    double s=1./double(w);
    float tube=fmaxf(fabsf(stack(p,N_spaghetti_3d_1,x*s,y*s,z*s)*w),fabsf(stack(p,N_spaghetti_3d_2,x*s,y*s,z*s)*w));
    float size=NOISE(spaghetti_3d_thickness)*-.011500001f-.0765f;
    float entry=fminf(NOISE(cave_entrance)+.37f+gradient(y,-10,30,.3f,0),
                      rough+clampf(tube+size,-1,1));
    if(cheese>=-1000000.f && cheese<1.5625f) return fminf(cheese,5*entry);
    float layer=NOISE(cave_layer);
    float cave=layer*layer*4+(clampf(NOISE(cave_cheese)+.27f,-1,1)
                             +clampf(cheese*-.64f+1.5f,0,.5f));
    float m=NOISE(spaghetti_2d_modulator);
    float width=m<-.75f?.5f:m<-.5f?.75f:m<.5f?1.f:m<.75f?2.f:3.f;
    double freq=1./double(width);
    float th=NOISE(spaghetti_2d_thickness)*-.34999996f-.95f;
    float elev=fabsf(NOISE(spaghetti_2d_elevation)*8+gradient(y,-64,320,8,-40))+th;
    float thin=clampf(fmaxf(fabsf(stack(p,N_spaghetti_2d,x*freq,y*freq,z*freq)*width)+th*.083f,elev*elev*elev),-1,1);
    float thick=NOISE(pillar_thickness)*.55f+.55f;
    float pillar=(NOISE(pillar)*2+(-NOISE(pillar_rareness)-1.f))*(thick*thick*thick);
    return fmaxf(fminf(fminf(cave,entry),thin+rough),pillar<.03f?-1000000.f:pillar);
}
template<int Stride=0>
__device__ Corner sample(const Perlin *p,Column col,int x,int y,int z,const float *terms=nullptr) {
#if PROFILE <= 2
    double blend;
    if constexpr(Stride!=0) blend=terms[(AQUIFER_START-DENSITY_START)*Stride];
    else blend=blended(p,x,y,z);
    // EARLY_DENSITY
#else
    float density;
    if(y>=256) density=-.078125f;
    else if(y<=-64) density=.1171875f;
    else {
        float d=(depthAt(col.offset,y)+col.jagged)*col.factor;
        float base=(d<0?d*.25f:d)*4;
        // Beyond 1.5/.64, tunnels takes the same branch and clamps its
        // only remaining use of cheese to zero. The low/high octave
        // weights each sum to <1. Each gradient adds two components of
        // magnitude <=1, so their clamped blend is bounded by 2 (plus
        // float rounding). The 4.5 cutoff leaves >.15 of extra margin.
        float cheese=3.f;
        if(base<4.5f) {
            if constexpr(Stride!=0) cheese=base+terms[(AQUIFER_START-DENSITY_START)*Stride];
            else cheese=base+blended(p,x,y,z);
        }
        density=tunnels<Stride>(p,terms,x,y,z,cheese);
        if(y>240) density=interp(gradient(y,240,256,1,0),-.078125f,density);
        if(y< -40) density=interp(gradient(y,-64,-40,0,1),.1171875f,density);
    }
    density*=.64f;
    if(y< -60) return {density,-1,0,0,0};
    return {density,NOISE(noodle),NOISE(noodle_thickness)*-.025f-.075f,
            NOISE(noodle_ridge_a),NOISE(noodle_ridge_b)};
#endif
    #undef NOISE
}

template<float Corner::*field>
__device__ float linear(const Corner *a,float tx,float ty,float tz) {
    float p=interp(ty,interp(tx,a[0].*field,a[1].*field),interp(tx,a[4].*field,a[5].*field));
    float q=interp(ty,interp(tx,a[2].*field,a[3].*field),interp(tx,a[6].*field,a[7].*field));
    if constexpr(PROFILE==1 && field==&Corner::density) return .64f*interp(tz,p,q);
    return interp(tz,p,q);
}
__device__ bool solid(const Corner *a,float tx,float ty,float tz) {
    // squeeze preserves sign. Use a positive margin so near-zero
    // interpolation always goes through the CPU path.
    if(linear<&Corner::density>(a,tx,ty,tz)<=1.e-6f) return false;
    float n=linear<&Corner::noodle>(a,tx,ty,tz);
    if(n< -1.e-6f) return true;
    float r=fmaxf(fabsf(linear<&Corner::ridgeA>(a,tx,ty,tz)),fabsf(linear<&Corner::ridgeB>(a,tx,ty,tz)));
    return linear<&Corner::thickness>(a,tx,ty,tz)+r*1.5f>1.e-6f;
}
} // namespace terrain
