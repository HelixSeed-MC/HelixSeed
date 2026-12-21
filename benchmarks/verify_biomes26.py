"""Run with Java 25, local 26.3/26.4 classpaths and a built CUDA DLL.

The vanilla timer includes per-seed worldgen setup, biome lookup and result
collection. The GPU timer includes seed hashing, transfers and the CUDA call.
Both exclude process startup. For disks, vanilla collects the complete set
and CUDA may stop when a matching block is found.
"""
from verify_chest_ranges264 import java, runtime, WORKER, ROOT
import os, subprocess, tempfile, time, ctypes, re
from pathlib import Path
cases=[(0,0,64,0,0),(0,-731,-40,805,0),(0,0,64,0,8),(-1,37,70,-289,0),(1,2718,64,-1764,0)]
def reference(folder,v,n):
    cp=runtime() if v==4 else (ROOT.parent/'Minecraft-26.3/cp.txt').read_text().strip()
    src=WORKER/f'src/main/resources/VanillaChest26{v}.java'
    body="""import net.minecraft.SharedConstants;
import net.minecraft.core.registries.Registries;
import net.minecraft.server.Bootstrap;
import net.minecraft.world.level.Level;
import net.minecraft.world.level.biome.BiomeManager;
import net.minecraft.world.level.levelgen.NoiseBasedChunkGenerator;
import net.minecraft.world.level.levelgen.RandomState;
import net.minecraft.world.level.levelgen.densityfunction.SamplerContext;
class BiomeOracle {
 public static void main(String[] args) throws Exception {
    var out=System.out;
    SharedConstants.tryDetectVersion();
    Bootstrap.bootStrap();
    try(var server=VanillaChest264.openFixture(0L)){
      for(int k=1;k<args.length;k++){
        var c=java.util.Arrays.stream(args[k].split(",")).mapToInt(Integer::parseInt).toArray();
        var level=server.getLevel(c[0]==0?Level.OVERWORLD:c[0]<0?Level.NETHER:Level.END);
        var generator=(NoiseBasedChunkGenerator)level.getChunkSource().getGenerator();
        var noises=level.registryAccess().lookupOrThrow(Registries.NOISE);
        var rows=new StringBuilder();
        long t=0;
        for(int i=-128;i<Integer.parseInt(args[0]);i++){
          if(i==0)t=System.nanoTime();
          long seed=i%2==0?i/2:-7123456789100000000L+i;
          var state=RandomState.createForGenerator(noises,seed,generator,level);
          var sampler=state.createClimateSampler(SamplerContext.builder().enableCaches().build());
          var bm=new BiomeManager(generator.getBiomeSource().createResolver(sampler),BiomeManager.obfuscateSeed(seed));
          var names=new java.util.TreeSet<String>();
          for(int dx=-c[4];dx<=c[4];dx++) for(int dz=-c[4];dz<=c[4];dz++)
            if(dx*dx+dz*dz<=c[4]*c[4])
              names.add(bm.getBiome(c[1]+dx,c[2],c[3]+dz).unwrapKey().get().identifier().getPath());
          if(i>=0)rows.append("ROW "+seed+" "+String.join(",",names)+"\\n");
        }
        out.println("TIME "+(System.nanoTime()-t));
        out.print(rows);
      }
    }
    System.exit(0);
 }
}"""
    if v==3:
        body=body.replace("VanillaChest264","VanillaChest263").replace("createForGenerator(noises,seed,generator,level)","create(noises,seed,generator.generatorSettings().value())")
    jf=folder/'BiomeOracle.java'
    jf.write_text(body)
    subprocess.run(['javac','-proc:none','-cp',cp,'-d',folder,src,jf],check=True)
    lines=java(folder/'world',str(folder)+os.pathsep+cp,'BiomeOracle',[str(n),*(','.join(map(str,c)) for c in cases)])
    return [l for l in lines if l.startswith(('TIME ','ROW '))]
class Point(ctypes.Structure):
    _fields_=[("seed",ctypes.c_uint64),("x",ctypes.c_int),("z",ctypes.c_int)]

def check(v,lines,dll,n):
    names=re.findall(r'"(\w+)"',(ROOT/'cuda/biome_names.h').read_text())
    fn=ctypes.CDLL(str(dll)).helix_biomes_26_v1
    fn.argtypes=[ctypes.POINTER(Point),ctypes.POINTER(ctypes.c_int)]+[ctypes.c_int]*5+[ctypes.c_uint64]*2
    for j,(dim,x,y,z,r) in enumerate(cases):
        index=j*(n+1)
        ns=int(lines[index].split()[1])
        rows=[l.split() for l in lines[index+1:index+n+1]]
        points=(Point*n)(*(Point(int(seed),x,z) for _,seed,_ in rows))
        result=(ctypes.c_int*n)()
        def sample(mask):
            rc=fn(points,result,n,y,r,dim,v,mask,mask>>64)
            if rc:raise RuntimeError(rc)
        mask=-1 if not r else 1<<names.index('plains')
        sample(mask)
        t=time.perf_counter()
        for _ in range(5):sample(mask)
        gpu=5*n/(time.perf_counter()-t)
        errors=[]
        for (_,seed,allowed),value in zip(rows,result):
            if (bool(value)!=('plains' in allowed.split(',')) if r else not value or names[value-1]!=allowed):
                errors.append((seed,allowed,names[value-1] if value else '-'))
        if r:
            # Also compare every biome in the disk, including absent ones.
            for index,name in enumerate(names[:names.index("nether_wastes")]):
                sample(1<<index)
                for (_,seed,allowed),value in zip(rows,result):
                    if bool(value) != (name in allowed.split(",")):
                        errors.append((seed,allowed,name))
        print(f"26.{v} {cases[j]} vanilla {n*1e9/ns:,.0f} GPU {gpu:,.0f} seeds/s, {len(errors)} mismatches",flush=True)
        if errors:
            raise AssertionError(errors[:10])


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count",type=int,default=2048)
    parser.add_argument("--dll",type=Path,default=WORKER/"target/classes/cuda/village264.dll")
    options=parser.parse_args()
    for version in (3,4):
        with tempfile.TemporaryDirectory() as work:
            rows=reference(Path(work),version,options.count)
            assert len(rows)==len(cases)*(options.count+1)
            check(version,rows,options.dll.resolve(),options.count)
