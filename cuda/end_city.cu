// End city generation samples a chunk-center island biome, followed by
// the four rotated foundation heights. One CUDA block owns each start.
namespace end264 {
__device__ double contribution(const unsigned char *p,int i,int j,double x,double z) {
    double a=.5-x*x-z*z;
    if(a<=0) return 0;
    int g=p[(i+p[j&255])&255]%12;
    // The last four gradients have no X component. Their Y sign is
    // selected by bit zero, unlike the two-component XY gradients.
    double dx=(g&1)?-x:x,dz=(g&(g<4?2:1))?-z:z;
    a*=a;
    return a*a*(g<4?dx+dz:g<8?dx:dz);
}

__device__ bool island(const unsigned char *p,int x,int z) {
    // SimplexNoise.get rounds to float after accumulating all three
    // contributions in double. Keep the same skew and unskew order.
    constexpr double r=1.7320508075688772,f=(r-1)*.5,g=(3-r)/6;
    double skew=(x+z)*f;
    int i=int(floor(x+skew)),j=int(floor(z+skew));
    double shift=(i+j)*g,a=x-(i-shift),b=z-(j-shift);
    int dx=a>b,dz=1-dx;
    double n=contribution(p,i,j,a,b)
        +contribution(p,i+dx,j+dz,a-dx+g,b-dz+g)
        +contribution(p,i+1,j+1,a-1+2*g,b-1+2*g);
    return float(70*n)<-.9f;
}

__device__ int ordered(float value) {
    int bits=__float_as_int(value);
    return bits^((bits>>31)&0x7fffffff);
}
__device__ float height(int value) {
    return (__int_as_float(value^((value>>31)&0x7fffffff))-8.f)/128.f;
}

__device__ bool islands(U seed,int cx,int cz,int *top) {
    int t=threadIdx.x;
    __shared__ Perlin simplex;
    if(!t) {
        portal::Random48 r(seed);
        // 17292 legacy steps followed by a permutation. Simplex ignores
        // the three offset values but still consumes their six draws.
        r.state=legacy264::advance(legacy264::advance(r.state,33),33);
        legacy264::build(r,&simplex);
    }
    if(t<9) top[t]=ordered(-100.f);
    __syncthreads();
    // The nine 8-block lattice points share almost the entire 25x25
    // stencil. Beyond that radius even the largest island clamps to -100.
    for(int k=t;k<26*26;k+=blockDim.x) {
        int a=k%26-12,b=k/26-12;
        int x=cx+a,z=cz+b;
        if((long long)x*x+(long long)z*z<=4096 ||
           !island(reinterpret_cast<unsigned char *>(simplex.words),x,z)) continue;
        float falloff=fmodf(fabsf(float(x))*3439.f+fabsf(float(z))*147.f,13.f)+9.f;
        for(int i=0;i<9;i++) {
            int dx=i%3-2*a,dz=i/3-2*b;
            float h=100.f-sqrtf(float(dx*dx+dz*dz))*falloff;
            if(h> -100.f) atomicMax(top+i,ordered(fminf(80.f,h)));
        }
    }
    __syncthreads();
    return height(top[4])>=-.0625f;
}

__device__ float plane(const float *row,int q,float fx,float fy) {
    return interp(fy,interp(fx,row[q],row[q+1]),interp(fx,row[q+9],row[q+10]));
}
}

extern "C" __global__ void endCity(const HelixStart264 *in,int *out,HelixRegion264 r) {
    int i=blockIdx.x,t=threadIdx.x;
    HelixStart264 start=legacy264::source(in,r,i);
    int cx=start.x/16,cz=start.z/16;
    __shared__ int top[9];
    if((long long)cx*cx+(long long)cz*cz<=4096 || !end264::islands(start.seed,cx,cz,top)) {
        if(!t) out[i]=0;
        return;
    }
    __shared__ Perlin noise[40];
    __shared__ float grid[18*9];
    legacy264::terrain(start.seed,noise);
    // Only the occupied-height threshold at 60 matters. Evaluate all
    // lattice planes through the top of the End (Y=128) in parallel.
    if(t<18*9) {
        int k=t%9,y=60+4*(t/9),x=start.x+8*(k%3),z=start.z+8*(k/3);
        constexpr double scale=684.412*.25;
        float slope=end264::height(top[k])+legacy264::blended(noise,x,y,z,scale,scale,160,4*scale);
        grid[t]=.64f*interp(1.f-(y-56)/256.f,-23.4375f,slope);
    }
    __syncthreads();
    int rotation=legacy264::feature(start).pick(4);
    int mask=0;
    for(int j=t;j<4*68;j+=blockDim.x) {
        int corner=j%4,y=j/4;
        int x=(corner&1)?(rotation==1 || rotation==2?2:12):7;
        int z=(corner&2)?(rotation>=2?2:12):7;
        int q=(x/8)+3*(z/8);
        const float *row=grid+9*(y/4);
        float fx=(x&7)*.125f,fy=(y&3)*.25f,fz=(z&7)*.125f;
        float d=interp(fz,end264::plane(row,q,fx,fy),end264::plane(row,q+3,fx,fy));
        if(d>0) mask|=1<<corner;
    }
    __shared__ int covered;
    if(!t) covered=0;
    __syncthreads();
    if(mask) atomicOr(&covered,mask);
    __syncthreads();
    if(!t) out[i]=int(covered==15);
}
