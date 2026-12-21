// The generated projected tag tables include every surface box compatible
// with the sampled axes. No cave adds a surface tag. Only an absent tag
// can bypass the full climate and height checks. Work in groups to keep
// the octave lanes busy when we only need one or two of the five axes.
namespace biome_gate {
template<int Rows,int Width,int First>
__device__ void sample(long long *input,int n) {
    __shared__ Perlin noise[Rows*Width];
    __shared__ float terms[Rows][Width],shiftZ[Rows][6];
    __shared__ double x[Rows],z[Rows];
    int t=threadIdx.x, row=t/Width, l=t%Width;
    int i=blockIdx.x*Rows+row;
    input+=11*min(i,n-1);
    int k=l<6?l:First+l-6;
    noise[t].init(input[0],layers[k]);
    if(l<6) {
        double f=layers[l].freq;
        double a=double(input[1]>>2)*f,b=double(input[2]>>2)*f;
        terms[row][l]=layers[l].amp*noise[t].sample(a,0,b);
        shiftZ[row][l]=layers[l].amp*noise[t].sample(b,a,0);
    }
    __syncthreads();
    if(!l) {
        float a=0,b=0;
        for(int j=0;j<6;++j) { a+=terms[row][j]; b+=shiftZ[row][j]; }
        x[row]=double(input[1]>>2)+4*a;
        z[row]=double(input[2]>>2)+4*b;
    }
    __syncthreads();
    if(l>=6) {
        double f=layers[k].freq;
        terms[row][l]=layers[k].amp*noise[t].sample(x[row]*f,0,z[row]*f);
    }
    __syncthreads();
    if(!l && i<n) {
        float a=0,b=0;
        for(int j=6;j<(First==6?10:Width);++j) a+=terms[row][j];
        if constexpr(First==6)
            for(int j=10;j<Width;++j) b+=terms[row][j];
        int u=int(a*10000.f),v=int(b*10000.f);
        int allowed=First==14 ? possibleLand(u,v) : First==32 ? possibleErosion(u,v) :
                    Width==10 ? possibleTemperature(u,v) : possibleClimate(u,v);
        if(!(allowed&int(input[3]))) input[3]=0;
    }
}
}
extern "C" __global__ void gateTemperature(long long *p,int n) { biome_gate::sample<9,10,6>(p,n); }
extern "C" __global__ void gateClimate(long long *p,int n) { biome_gate::sample<6,14,6>(p,n); }
extern "C" __global__ void gateLand(long long *p,int n) { biome_gate::sample<4,24,14>(p,n); }
extern "C" __global__ void gateErosion(long long *p,int n) { biome_gate::sample<6,14,32>(p,n); }
