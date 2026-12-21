import { spawn, type ChildProcessWithoutNullStreams } from "node:child_process";
import { createInterface } from "node:readline";
import path from "node:path";
import type { SeedTarget, AreaMap } from "../shared/contracts";

// Keep CUDA initialization and sampler tables alive between nearby inspections.
// Serial requests keep the line protocol simple and bound outstanding work.
class Sampler {
  private child?: ChildProcessWithoutNullStreams;
  private waiting?: { resolve: (value:string)=>void; reject:(error:Error)=>void };
  private timer?: NodeJS.Timeout;
  private tail: Promise<unknown>=Promise.resolve();
  constructor(private slice=false) {}

  stop(message="Map sampler stopped.") {
    clearTimeout(this.timer);
    this.child?.kill();
    this.child=undefined;
    this.waiting?.reject(new Error(message));
    this.waiting=undefined;
  }
  private start(root:string) {
    const child=this.slice ? spawn(process.env.HELIXSEED_JAVA25 || "java",
      ["-Xmx384m","-cp",["target/classes","target/GPULootSeedFinder-1.0-SNAPSHOT.jar"].join(path.delimiter),
        "GPULootSeedFinder.loot12111.AreaSlice"], {cwd:path.join(root,"GPULootSeedFinder"),windowsHide:true})
      : spawn(path.join(root,"native","area.exe"),[],{cwd:root,windowsHide:true});
    this.child=child;
    child.stderr.resume();
    const fail=()=>{
      if(this.child===child) this.stop(this.slice?"Y slice unavailable. Check Java 25.":"The native area sampler is unavailable.");
    };
    child.on("error",fail);
    child.stdin.on("error",fail);
    child.on("close",fail);
    createInterface({input:child.stdout}).on("line",line=>{
      if(this.child!==child || !this.waiting) return;
      clearTimeout(this.timer);
      this.timer=setTimeout(()=>this.stop(),90000);
      this.waiting.resolve(line);
      this.waiting=undefined;
    });
  }
  request(root:string,line:string):Promise<string> {
    const run=()=>new Promise<string>((resolve,reject)=>{
      if(!this.child) this.start(root);
      this.waiting={resolve,reject};
      clearTimeout(this.timer);
      this.timer=setTimeout(()=>this.stop("Map generation timed out."),20000);
      this.child!.stdin.write(line+"\n");
    });
    const result=this.tail.then(run,run);
    this.tail=result;
    return result;
  }
  warm(root:string) {
    if(process.platform==="win32" && !this.child) void this.request(root,"warm").catch(()=>{});
  }
}
export const terrain=new Sampler();
export const slice=new Sampler(true);

export async function preview(root:string,world:string,t:SeedTarget,version:string,layer:boolean):Promise<AreaMap|string> {
  const pos=t.point??t;
  const y=t.point?.y??64;
  if(typeof world!=="string" || !/^-?\d{1,20}$/.test(world) || !/^26\.(?:1\.[12]|[234])$/.test(version) ||
     ![pos.x,pos.z,t.x,t.z].every(n=>Number.isSafeInteger(n)&&Math.abs(n)<=30000000) ||
     !Number.isInteger(y) || y< -128 || y>512 || !/^[a-z0-9_]{1,80}$/.test(t.structure))
    throw new Error("Area maps require a valid 26.x structure.");
  const seed=BigInt.asIntN(64,BigInt(world)).toString();
  const dim=t.dimension==="nether"?-1:t.dimension==="end"?1:0;
  if(layer) {
    const result=await slice.request(root,[seed,pos.x,y,pos.z,dim,version].join(" "));
    if(!/^[sfag]{4096}$/.test(result)) throw new Error("Invalid terrain slice.");
    return result;
  }
  const variant=t.variant.toLowerCase().replace(/[^a-z]/g,"").slice(0,64)||"unknown";
  const line=[seed,t.x,t.z,pos.x,y,pos.z,dim,t.point?t.structure:"start",variant].join(" ");
  const result=JSON.parse(await terrain.request(root,line)) as AreaMap;
  if(result.cells?.length!==16384) throw new Error("Invalid terrain map.");
  return result;
}
