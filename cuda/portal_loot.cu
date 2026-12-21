// 26.4 ruined portal chest counts. A chest's loot seed depends on the
// template-center chunk and the winning structure's decoration index. Neither
// needs terrain Y. Try every eligible variant, then intersect with the winner.
namespace portal_loot {
using portal::Random48;
__device__ U javaLong(Random128 &r) {
    U hi=r.next()&0xffffffff00000000ULL;
    return hi+U(int(r.next()>>32));
}
__device__ Random128 stream(U seed) {
    U a=seed^0x6a09e667f3bcc909ULL;
    return Random128(mix(a),mix(a+0x9e3779b97f4a7c15ULL));
}
__constant__ int indices[7]={28,29,30,34,31,33,32};
__device__ U lootSeed(const long long *input,int variant) {
    const auto *shape=input+((variant==0||variant==4)?3:7);
    int x0=int(shape[0]),z0=int(shape[1]);
    int x=(x0+(int(shape[2])-x0+1)/2)&~15;
    int z=(z0+(int(shape[3])-z0+1)/2)&~15;
    auto world=stream(input[0]);
    U mx=javaLong(world)|1, mz=javaLong(world)|1;
    U decoration=(U(x)*mx+U(z)*mz)^U(input[0]);
    auto feature=stream(decoration+40000+indices[variant]);
    return javaLong(feature);
}

// Entry order matches native_ruined_portal_main_entry_item. Enchantments
// also consume random draws, even when only a different item is required.
__constant__ unsigned char levels[9][13]={
    {10,5,5,5,2,2,3,3,3,1,1},
    {9,5,5,5,5,1,3,3,1,1},
    {6,5,1,3,3,1,1},
    {6,5,1,3,3,1,1},
    {6,5,1,3,3,1,1},
    {12,4,4,4,4,4,3,3,3,1,1,2,1},
    {9,4,4,4,4,3,3,1,1,1},
    {11,4,4,4,4,3,1,3,3,1,1,1},
    {9,4,4,4,4,3,3,1,1,1}
};
__device__ int stackSize(int k,Random48 &r) {
    if(k==0||k==24) return 1+r.pick(2);
    if(k==1) return 1+r.pick(4);
    if(k==2) return 9+r.pick(10);
    if(k==6) return 4+r.pick(21);
    if(k>=7&&k<=15) {
        const auto *options=levels[k-7];
        int maxLevel=options[1+r.pick(options[0])];
        if(maxLevel>1) r.pick(maxLevel);
    }
    if(k==16||k==19) return 4+r.pick(9);
    if(k==21) return 2+r.pick(7);
    return 1;
}
__device__ bool matches(U seed,const int *required) {
    Random48 r(seed);
    unsigned missing=unsigned(required[26]);
    unsigned char counts[26]={};
    int rolls=4+r.pick(5);
    for(int i=0;i<rolls;i++) {
        unsigned w=r.pick(398);
        int k=w<200?w/40:w<365?5+(w-200)/15:w<395?16+(w-365)/5:22+w-395;
        int n=stackSize(k,r);
        // At most eight 24-item stacks. Splitting into chest slots preserves
        // all counts and cannot overflow the 27-slot inventory.
        counts[k]+=n;
        if(counts[k]>=required[k]) missing&=~(1u<<k);
        if(!missing) return true;
    }
    return missing==(1u<<25) && r.pick(3)>0 && 1+r.pick(2)>=required[25];
}
} // namespace portal_loot

extern "C" __global__ void portalRolls(const long long *inputs,int *allowed,
                                       const int *required,int n,int nether) {
    int t=blockIdx.x*blockDim.x+threadIdx.x;
    int row=t/8, v=t%8;
    bool ok=false, unknown=false;
    if(row<n && (nether?v==6:v<6)) {
        U seed=portal_loot::lootSeed(inputs+11*row,v);
        // Zero delegates to a random sequence, not a deterministically seeded chest.
        unknown=seed==0;
        ok=!unknown && portal_loot::matches(seed,required);
    }
    unsigned pass=__ballot_sync(0xffffffffu,ok);
    unsigned defer=__ballot_sync(0xffffffffu,unknown);
    if(!v && row<n) {
        int shift=t%32;
        allowed[row]=((defer>>shift)&255)?-1:int((pass>>shift)&255);
    }
}
