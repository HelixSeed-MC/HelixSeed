"""Compare CUDA's starting chunk with getOrigin() and the terrain refinement
with initial world spawn in fresh vanilla servers on Java 25."""
from verify_chest_ranges264 import java,runtime,WORKER,ROOT
from pathlib import Path
import subprocess,os,ctypes,time,tempfile

def oracle(folder,v,n):
    cp=runtime() if v==4 else (ROOT.parent/'Minecraft-26.3/cp.txt').read_text().strip()
    src=WORKER/f'src/main/resources/VanillaChest26{v}.java'
    body="""import net.minecraft.SharedConstants;
import net.minecraft.core.registries.Registries;
import net.minecraft.server.Bootstrap;
import net.minecraft.world.level.Level;
import net.minecraft.world.level.levelgen.NoiseBasedChunkGenerator;
import net.minecraft.world.level.levelgen.RandomState;
class SpawnOracle {
 public static void main(String[] args) throws Exception {
    var out=System.out;
    SharedConstants.tryDetectVersion();
    Bootstrap.bootStrap();
    if (args.length>1) {
        try(var server=VanillaChest264.openFixture(Long.parseLong(args[1]))) {
            var p=server.getWorldData().overworldData().getRespawnData().pos();
            out.println("BLOCK "+p.getX()+" "+p.getZ());
        }
    } else try(var server=VanillaChest264.openFixture(0L)){
        var level=server.getLevel(Level.OVERWORLD);
        var generator=(NoiseBasedChunkGenerator)level.getChunkSource().getGenerator();
        var noises=level.registryAccess().lookupOrThrow(Registries.NOISE);
        long t=0;
        var rows=new StringBuilder();
        for(int i=-128;i<Integer.parseInt(args[0]);i++){
          if(i==0)t=System.nanoTime();
          long seed=i<1024?i:-7123456789100000000L+i;
          var state=RandomState.createForGenerator(noises,seed,generator,level);
          var pos=generator.getOrigin(state);
          if(i>=0)rows.append("ROW "+seed+" "+pos.x()+" "+pos.z()+"\\n");
        }
        out.println("TIME "+(System.nanoTime()-t));
        out.print(rows);
    }
    System.exit(0);
 }
}"""
    if v==3:
        body=body.replace("VanillaChest264","VanillaChest263").replace("createForGenerator(noises,seed,generator,level)","create(noises,seed,generator.generatorSettings().value())")
    jf=folder/'SpawnOracle.java'
    jf.write_text(body)
    subprocess.run(['javac','-proc:none','-cp',cp,'-d',folder,src,jf],check=True)
    full=str(folder)+os.pathsep+cp
    lines=java(folder/'climate',full,'SpawnOracle',[str(n)])
    return full,[l for l in lines if l.startswith(('TIME ','ROW '))]


def check(v,lines,dll):
    rows=[tuple(map(int,l.split()[1:])) for l in lines[1:]]
    n=len(rows)
    fn=ctypes.CDLL(str(dll)).helix_spawn_chunks_26_v1
    seeds=(ctypes.c_uint64*n)(*(s for s,x,z in rows))
    out=(ctypes.c_int*(2*n))()
    assert fn(seeds,out,n,v)==0
    start=time.perf_counter()
    for _ in range(10):
        assert fn(seeds,out,n,v)==0
    speed=10*n/(time.perf_counter()-start)
    errors=[(s,x,z,*out[2*i:2*i+2]) for i,(s,x,z) in enumerate(rows) if [x,z]!=out[2*i:2*i+2]]
    print(v,n,round(n*1e9/int(lines[0].split()[1])),round(speed),len(errors),errors[:5],flush=True)
    return errors


def refine(folder,v,cp,seeds,rows):
    src=WORKER/f'src/main/resources/VanillaChest26{v}.java'
    subprocess.run(['javac','-proc:none','-cp',cp,'-d',folder,src],check=True)
    inputs=''.join(f'{s}\tworld_spawn\t{x}\t{z}\n' for s,x,z in rows if s in seeds)
    start=time.monotonic()
    output=java(folder/'refine',cp,f'VanillaChest26{v}',[],inputs)
    hits=[l[6:] for l in output if l.startswith('HELIX\t')]
    print(v,round(time.monotonic()-start,3),hits,flush=True)
    assert len(hits)==len(seeds),output[-5:]
    return hits


def fresh_world(folder,v,cp,seeds):
    # The ordinary loot fixture marks a world initialized to skip spawn.
    # Only the reference uses a test copy with real setInitialSpawn enabled.
    src=WORKER/f'src/main/resources/VanillaChest26{v}.java'
    copy=folder/src.name
    original=src.read_text()
    assert "data.setInitialized(true);" in original
    copy.write_text(original.replace("data.setInitialized(true);","data.setInitialized(false);"))
    subprocess.run(["javac","-proc:none","-cp",cp,"-d",folder,copy],check=True)
    expected=[]
    for seed in seeds:
        lines=java(folder/f"world{seed}",cp,"SpawnOracle",["0",str(seed)])
        expected.append(next(l[6:] for l in lines if l.startswith("BLOCK ")))
    return expected


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dll",type=Path,default=WORKER/"target/classes/cuda/village264.dll")
    parser.add_argument("--climate-only",action="store_true")
    args=parser.parse_args()
    for v in [4,3]:
        with tempfile.TemporaryDirectory() as work:
            folder=Path(work)
            cp,lines=oracle(folder,v,4096)
            assert len(lines)==4097
            errors=check(v,lines,args.dll.resolve())
            if errors:
                raise AssertionError(errors[:10])
            if not args.climate_only:
                seeds=[0,1,3,9,12,13,17,18,21,25,274,556]
                rows=[tuple(map(int,l.split()[1:])) for l in lines[1:]]
                expected=fresh_world(folder,v,cp,seeds)
                actual=refine(folder,v,cp,seeds,rows)
                assert actual==expected,(v,expected,actual)
