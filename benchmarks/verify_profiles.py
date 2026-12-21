"""Use local PrismLauncher versions and Java 25. Vanilla timing includes seed
setup and start generation after registry startup. The standalone scanner
timer includes process startup and exporting all results to disk.
"""
import os,subprocess,time,tempfile,json,ctypes
from pathlib import Path
from verify_chest_ranges264 import java,WORKER,ROOT
from verify_biomes26 import Point
import re
versions=["26.1","26.1.1","26.1.2","26.2","26.3","26.4","26.4.1"]


def prism(v):
    root=Path(os.environ['APPDATA'])/'PrismLauncher'
    libs=root/'libraries'
    files=[libs/f'com/mojang/minecraft/{v}/minecraft-{v}-client.jar']
    for row in json.loads((root/f'meta/net.minecraft/{v}.json').read_bytes())['libraries']:
        g,a,b,*rest=row['name'].split(':')
        p=libs/g.replace('.','/')/a/b/(a+'-'+b+('' if not rest else '-'+rest[0])+'.jar')
        if p.exists():files.append(p)
    return os.pathsep.join(map(str,files))


def oracle(folder,v,src,n):
    cp=prism(v)
    digits=v.replace('.','')
    code="""import net.minecraft.SharedConstants;
import net.minecraft.core.registries.Registries;
import net.minecraft.server.Bootstrap;
import net.minecraft.world.level.Level;
import net.minecraft.world.level.biome.BiomeManager;
import net.minecraft.world.level.levelgen.*;
import net.minecraft.world.level.levelgen.structure.placement.RandomSpreadStructurePlacement;
import net.minecraft.resources.Identifier;
import java.util.ArrayList;
class ProfileOracle {
 public static void main(String[] args) throws Exception {
    var out=System.out;
    SharedConstants.tryDetectVersion();
    Bootstrap.bootStrap();
    if (!SharedConstants.getCurrentVersion().id().equals(args[1])) throw new IllegalStateException();
    try(var server=VanillaChestXXX.openFixture(0L)){
        var level=server.getLevel(Level.OVERWORLD);
        var generator=(NoiseBasedChunkGenerator)level.getChunkSource().getGenerator();
        var registries=level.registryAccess();
        var noises=registries.lookupOrThrow(Registries.NOISE);
        var rows=new StringBuilder();
        long t=0;
        for(int i=-64;i<Integer.parseInt(args[0]);i++){
          if(i==0)t=System.nanoTime();
          long seed=i;
          var state=RandomState.create(generator.generatorSettings().value(),noises,seed);
          var sampler=state.sampler();
          var pos=net.minecraft.world.level.ChunkPos.containing(sampler.findSpawnPosition());
          var bm=new BiomeManager((a,b,c)->generator.getBiomeSource().getNoiseBiome(a,b,c,sampler),BiomeManager.obfuscateSeed(seed));
          String row="ROW "+seed+" "+pos.x()+" "+pos.z();
          for(int[] xyz:new int[][]{{0,64,0},{-731,-40,805}}){
            var biome=bm.getBiome(new net.minecraft.core.BlockPos(xyz[0],xyz[1],xyz[2]));
            row+=" "+biome.unwrapKey().get().identifier().getPath();
          }
          for(String name:new String[]{"villages","ruined_portals","desert_pyramids"}) {
            var set=registries.lookupOrThrow(Registries.STRUCTURE_SET).getValue(Identifier.withDefaultNamespace(name));
            var placement=(RandomSpreadStructurePlacement)set.placement();
            boolean found=false;
            for(int x=-1;x<=0;x++) for(int z=-1;z<=0;z++){
                var chunk=placement.getPotentialStructureChunk(seed,x*placement.spacing(),z*placement.spacing());
                if (chunk.x()*chunk.x()+chunk.z()*chunk.z()>16) continue;
                var random=new WorldgenRandom(new LegacyRandomSource(0L));
                random.setLargeFeatureSeed(seed,chunk.x(),chunk.z());
                var options=new ArrayList<>(set.structures());
                while(!options.isEmpty()){
                    var selected=options.remove(random.nextInt(options.size())).structure();
                    var structure=selected.value();
                    var start=structure.generate(selected,level.dimension(),registries,generator,generator.getBiomeSource(),state,
                        server.getStructureManager(),seed,chunk,0,level,structure.biomes()::contains);
                    if(start.isValid()){found=true;break;}
                }
            }
            row+=" "+(found?1:0);
          }
          if(i>=0)rows.append(row+"\\n");
        }
        out.println("TIME "+(System.nanoTime()-t));
        out.print(rows);
    }
    System.exit(0);
 }
}""".replace('XXX',digits)
    if v in ['26.3','26.4','26.4.1']:
        code=code.replace('RandomState.create(generator.generatorSettings().value(),noises,seed)','RandomState.create(noises,seed,generator.generatorSettings().value())' if v=='26.3' else 'RandomState.createForGenerator(noises,seed,generator,level)').replace('state.sampler()','state.createClimateSampler(net.minecraft.world.level.levelgen.densityfunction.SamplerContext.builder().enableCaches().build())').replace('net.minecraft.world.level.ChunkPos.containing(sampler.findSpawnPosition())','generator.getOrigin(state)').replace('(a,b,c)->generator.getBiomeSource().getNoiseBiome(a,b,c,sampler)','generator.getBiomeSource().createResolver(sampler)').replace('bm.getBiome(new net.minecraft.core.BlockPos(xyz[0],xyz[1],xyz[2]))','bm.getBiome(xyz[0],xyz[1],xyz[2])').replace('generator.getBiomeSource(),state','generator.getBiomeSource(),sampler,state').replace('server.getStructureManager()','server.getStructureTemplateManager()')
        if v.startswith('26.4'):
            code=code.replace('chunk,0,level','chunk,level').replace('if(start.isValid())','if(start!=null)')
    jf=folder/'ProfileOracle.java'
    jf.write_text(code)
    subprocess.run(['javac','-proc:none','-cp',cp,'-d',folder,src,jf],check=True)
    lines=java(folder/'fixture',str(folder)+os.pathsep+cp,'ProfileOracle',[str(n),v])
    return [l for l in lines if l.startswith(('TIME ','ROW '))]


def gpu_check(v,lines,worker):
    profile=int(v[3])
    dll=worker/f"target/classes/cuda/village26{profile}.dll"
    lib=ctypes.CDLL(str(dll))
    rows=[line.split() for line in lines[1:]]
    n=len(rows)
    names=re.findall(r'"(\w+)"',(ROOT/'cuda/biome_names.h').read_text())
    fn=lib.helix_biomes_26_v1
    fn.argtypes=[ctypes.POINTER(Point),ctypes.POINTER(ctypes.c_int)]+[ctypes.c_int]*5+[ctypes.c_uint64]*2
    out=(ctypes.c_int*(2*n))()
    seed=(ctypes.c_uint64*n)(*(int(r[1]) for r in rows))
    abi=4 if profile==4 else 3
    def spawn():
        if lib.helix_spawn_chunks_26_v1(seed,out,n,abi):raise RuntimeError('spawn')
    spawn()
    t=time.perf_counter()
    for _ in range(10):spawn()
    rate=round(10*n/(time.perf_counter()-t))
    bad=[(r[1],r[2:4],out[2*i:2*i+2]) for i,r in enumerate(rows) if list(map(int,r[2:4]))!=out[2*i:2*i+2]]
    print(v,n,rate,'spawn',len(bad),bad[:3],flush=True)
    total=len(bad)
    for j,(x,y,z) in enumerate([(0,64,0),(-731,-40,805)]):
        p=(Point*n)(*(Point(int(r[1]),x,z) for r in rows))
        if fn(p,out,n,y,0,0,abi,-1,-1):raise RuntimeError('biomes')
        bad=[(r[1],r[4+j],names[out[i]-1]) for i,r in enumerate(rows) if r[4+j]!=names[out[i]-1]]
        print('biome',len(bad),bad[:5],flush=True)
        total+=len(bad)
    return total


def combined_oracle(folder,v,n):
    # Reuse the game's own generator from the already compiled fixture.
    cp=prism(v)
    src=(folder/'ProfileOracle.java').read_text()
    src=src.replace('class ProfileOracle','class PairOracle')
    src=src[:src.index('          var state=')]+"""          var sets = registries.lookupOrThrow(Registries.STRUCTURE_SET);
          if(!near(sets.getValue(Identifier.withDefaultNamespace("villages")),seed) ||
             !near(sets.getValue(Identifier.withDefaultNamespace("ruined_portals")),seed))continue;
"""+src[src.index('          var state='):]
    src=src[:src.index('          var pos=')]+"""          String row="ROW "+seed;
"""+src[src.index('          for(String name:'):]
    src=src.replace(',"desert_pyramids"','').replace('z()>256','z()>16')
    src=src.replace(' public static void main',""" static boolean near(net.minecraft.world.level.levelgen.structure.StructureSet set,long seed) {
    var p=(RandomSpreadStructurePlacement)set.placement();
    for(int x=-1;x<=0;x++) for(int z=-1;z<=0;z++){
        var c=p.getPotentialStructureChunk(seed,x*p.spacing(),z*p.spacing());
        if(c.x()*c.x()+c.z()*c.z()<=16)return true;
    }
    return false;
 }
 public static void main""")
    # Start the timed interval even if seed zero fails placement.
    src=src.replace('int i=-64','int i=-256')
    jf=folder/'PairOracle.java'
    jf.write_text(src)
    full=str(folder)+os.pathsep+cp
    subprocess.run(['javac','-proc:none','-sourcepath',str(folder/'no-source'),'-cp',full,'-d',folder,jf],check=True)
    lines=java(folder/'pair_fixture',full,'PairOracle',[str(n),v])
    return [l for l in lines if l.startswith(('TIME ','ROW '))]


def verify_scan(exe,workspace,v,lines,pairs,wide=64):
    from verify_direct264 import constraint
    rows=[line.split() for line in lines[1:]]
    sources=['village','ruined_portal','desert_pyramid']
    def scan(names,count,radius):
        query={'constraints':[constraint('c'+str(i),name,radius) for i,name in enumerate(names)]}
        out=workspace/('scan-'+v+'-'+'-'.join(names)+'.txt')
        args=[exe,'--query-json',json.dumps(query),'--mc-version',v,'--scan-mode','mixed','--start','0',
              '--count',str(count),'--max-print','1','--completeness','exact','--batch-size','balanced',
              '--output-mode','lift64','--save-txt',out]
        started=time.perf_counter()
        run=subprocess.run(args,cwd=exe.parent.parent,capture_output=True,text=True,timeout=120)
        elapsed=time.perf_counter()-started
        if run.returncode:raise RuntimeError(run.stderr[-400:])
        stats=[json.loads(l.split(" ",1)[1]) for l in run.stdout.splitlines() if l.startswith('UI_PROGRESS ')][-1]
        assert stats['full_gpu_seeds']==count,stats['full_gpu_seeds']
        return set(map(int,out.read_text().splitlines())),elapsed
    for j,name in enumerate(sources):
        expected={int(r[1]) for r in rows if r[6+j]=='1'}
        got,elapsed=scan([name],len(rows),wide)
        assert got==expected,(v,name,sorted(expected-got)[:10],sorted(got-expected)[:10])
    if pairs:
        wanted={int(l.split()[1]) for l in pairs if l.endswith(' 1 1')}
        got,seconds=scan(sources[:2],100000,64)
        print(v,'mixed hits',len(got),'vanilla seconds',int(pairs[0].split()[1])/1e9,'scanner seconds',round(seconds,4),flush=True)
        assert got==wanted,(v,sorted(wanted-got)[:10],sorted(got-wanted)[:10])


def helper(folder,v):
    res=WORKER/'src/main/resources'
    if v=="26.4.1":
        p=folder/"VanillaChest2641.java"
        p.write_text((res/"VanillaChest264.java").read_text().replace("VanillaChest264","VanillaChest2641").replace("26.4",v))
        return p
    if v in ("26.3","26.4"):
        return res/("VanillaChest"+v.replace(".","")+".java")
    s=(res/'VanillaChest263.java').read_text()
    s=s.replace('com.mojang.authlib.services','com.mojang.authlib.yggdrasil').replace('datapackWorldRegistries()', 'datapackWorldgen()').replace('RandomState.create(noises, seed, generator.generatorSettings().value())','RandomState.create(generator.generatorSettings().value(), noises, seed)').replace('getStructureTemplateManager()', 'getStructureManager()')
    if v.startswith('26.1'):
     s=s.replace('), null, new NotificationManager());','));').replace('notificationManager().setServer(this);','')
    s=s.replace('createForFlat(noise, seed, ChunkPos.ZERO,','createForFlat(noise, seed,').replace('contains, fork, noise);','contains, fork, noise.sampler());')
    source=s.replace('26.3',v).replace('VanillaChest263','VanillaChest'+v.replace('.',''))
    p=folder/("VanillaChest"+v.replace(".","")+".java")
    p.write_text(source)
    return p


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description="Compare installed vanilla worlds with all four CUDA profiles.")
    parser.add_argument("--resources",type=Path,default=ROOT)
    parser.add_argument("--versions",nargs="+",choices=versions,default=versions)
    args=parser.parse_args()
    base=args.resources.resolve()
    for v in args.versions:
        with tempfile.TemporaryDirectory() as work:
            folder=Path(work)
            lines=oracle(folder,v,helper(folder,v),512)
            if len(lines)!=513:raise RuntimeError("Incomplete climate and start results")
            pairs=combined_oracle(folder,v,100000)
            if not pairs or not pairs[0].startswith("TIME "):raise RuntimeError("Missing mixed results")
            errors=gpu_check(v,lines,base/"GPULootSeedFinder")
            if errors:raise AssertionError((v,errors))
            verify_scan(base/"native/scanner_native.exe",folder,v,lines,pairs)
