import type { AreaMap, SeedTarget } from "../shared/contracts";

const cache=new Map<string,Promise<AreaMap|string>>();
function fetchArea(world:string,t:SeedTarget,version:string,layer=false) {
  const key=JSON.stringify([world,t,version,layer]);
  let result=cache.get(key);
  if(!result) {
    if(cache.size>=48) cache.delete(cache.keys().next().value!);
    result=window.helixSeed.previewArea(world,t,version,layer);
    cache.set(key,result);
    result.catch(()=>cache.delete(key));
  }
  return result;
}

const materials=[0,0xc7a065,0x775135,0xb87e48,0x98958c,0xefd393,0xe3bd48,0x577d39,0x5597be,
  0xe7eef3,0x352843,0x963c32,0xffd24b,0xf6a536,0xc57049,0xffed9a,0xb5a98f];

function ground(name:string,h:number,dim:string) {
  if(dim==="end") return h<1?0x14101f:0xd9d49a;
  if(dim==="nether") return name.includes("warped")?0x347974:name.includes("crimson")?0x8e3542:
    name.includes("valley")?0x765844:name.includes("basalt")?0x504750:0x893e36;
  if(h===62) return /frozen|snowy/.test(name)?0x8fbad8:/deep/.test(name)?0x2d5686:0x367db4;
  if(h<62) return 0x645e58;
  if(/snow|frozen|ice/.test(name)) return 0xd1dde0;
  if(/badlands/.test(name)) return 0xc36d41;
  if(/desert|beach/.test(name)) return 0xe8ce8d;
  if(/savanna/.test(name)) return 0xa2aa50;
  if(/taiga|spruce/.test(name)) return 0x547959;
  if(/swamp/.test(name)) return 0x687947;
  if(/jungle|forest/.test(name)) return 0x54863f;
  if(/stone|stony|peaks|gravel|caves/.test(name)) return 0x918b82;
  return 0x83a953;
}

// Scattered features use the first piece center. Rotation only swaps width
// and depth. Only outline a footprint if it agrees with that center.
function outline(t:SeedTarget) {
  if(!t.point) return;
  if(t.structure==="ocean_monument") return [58,58];
  const size:Record<string,number[]>={desert_pyramid:[21,21],jungle_temple:[12,15],swamp_hut:[7,9]};
  const pair=size[t.structure];
  if(!pair) return;
  for(const [w,d] of [pair,[pair[1],pair[0]]]) {
    if(t.x+(w>>1)===t.point.x && t.z+(d>>1)===t.point.z) return [w,d];
  }
}

function paint(canvas:HTMLCanvasElement,map:AreaMap,t:SeedTarget,grid:boolean,overlay:boolean,slice:string) {
  const ctx=canvas.getContext("2d")!;
  const {x,z}=t.point??t;
  const cells=map.cells;
  const nether=t.dimension==="nether";
  const height=(i:number)=>overlay && cells[i*4+2] ? (cells[i*4+2]>>5)+5 : slice?0:cells[i*4];
  for(let i=0;i<4096;i++){
    const u=i%64,v=i>>6,h=cells[4*i];
    const material=overlay?cells[4*i+2]&31:0;
    let color=ground(map.biomes[cells[4*i+1]],h,t.dimension);
    if(slice) color=slice[i]==="s"?(nether?0x853c34:0x817d76):slice[i]==="f"?(nether||t.point!.y< -54?0xf47324:0x316994):
      slice[i]==="g"?(nether?0xbc6452:0xb1a99c):0x222029;
    if(material) color=materials[material];
    const slope=(j:number)=>Math.max(-2,Math.min(2,height(i)-height(j)));
    const light=1+.13*(v?slope(i-64):0)+.07*(u?slope(i-1):0);
    const channel=(shift:number)=>Math.min(255,Math.round(((color>>shift)&255)*light));
    ctx.fillStyle=`rgb(${channel(16)},${channel(8)},${channel(0)})`;
    ctx.fillRect(u*10,v*10,10,10);
  }
  if(grid) {
    ctx.fillStyle="rgba(255,255,255,.52)";
    for(let i=(-x)&15;i<64;i+=16) ctx.fillRect(i*10,0,1.8,640);
    for(let i=(-z)&15;i<64;i+=16) ctx.fillRect(0,i*10,640,1.8);
  }
  const bounds=outline(t);
  if(overlay && bounds) {
    const [w,d]=bounds;
    ctx.lineWidth=3;
    ctx.strokeStyle="#ffe197";
    ctx.strokeRect((32-(w>>1))*10,(32-(d>>1))*10,w*10,d*10);
  }
  ctx.beginPath();
  ctx.arc(325,325,11,0,2*Math.PI);
  ctx.strokeStyle="#13171c";ctx.lineWidth=6;ctx.stroke();
  ctx.strokeStyle="#fff";ctx.lineWidth=3;ctx.stroke();
  ctx.fillStyle="#fff";
  ctx.fillRect(323,323,4,4);
}

export function enableAreas(host:HTMLDialogElement,world:string,version:string,targets:SeedTarget[],placement:boolean) {
  const list=host.querySelector<HTMLElement>("section")!;
  const footer=list.querySelector("footer")!;
  footer.textContent="Double-click a structure or press Enter for a 64 × 64 map."+(placement?" Placement is unconfirmed.":"");
  function show(target:SeedTarget) {
    if(!host.open || list.hidden) return;
    const t=placement?{...target,point:undefined}:target;
    const {x,z}=t.point??t;
    const pane=document.createElement("section");
    pane.className="settings-dialog area-pane";
    pane.innerHTML=`<header class="settings-dialog-header">
      <button class="black-button small" data-back>← Structures</button>
      <div class="settings-dialog-title"><strong></strong><span></span></div>
      <button class="icon-button" data-close aria-label="Close">×</button></header>
      <div class="area-content"><div class="area-toolbar">
        <label><input type="checkbox" data-layout checked> Structure</label>
        <label><input type="checkbox" data-grid> Chunks</label>
        <label data-layer-label><input type="checkbox" data-layer> Slice at Y ${t.point?.y??64}</label>
        <b>↑ N</b>
      </div>
      <div class="area-frame"><canvas width="640" height="640" aria-label="64 by 64 block preview"></canvas>
      <span role="status">Sampling terrain…</span></div>
      <div class="area-readout"></div><div class="area-note"></div></div>`;
    const get=<T extends HTMLElement=HTMLElement>(s:string)=>pane.querySelector<T>(s)!;
    get("strong").textContent=[t.structure.replaceAll("_"," "),t.variant].filter(Boolean).join(" · ");
    get("header span").textContent=`64 × 64 blocks · X ${x}${t.point?" Y "+t.point.y:""} Z ${z}`;
    list.hidden=true;
    host.append(pane);
    pane.onclick=e=>e.stopPropagation();
    const back=()=>{
      pane.remove();list.hidden=false;host.oncancel=null;
      rows[targets.indexOf(target)]?.focus({preventScroll:true});
    };
    get("[data-back]").onclick=back;
    get("[data-back]").focus();
    get("[data-close]").onclick=()=>host.close();
    host.oncancel=e=>{e.preventDefault();back();};
    const layout=get<HTMLInputElement>("[data-layout]"),grid=get<HTMLInputElement>("[data-grid]"),layer=get<HTMLInputElement>("[data-layer]");
    const canvas=get<HTMLCanvasElement>("canvas"),status=get("[role=status]");
    const note=get(".area-note"),readout=get(".area-readout");
    get("[data-layer-label]").hidden=!t.point||t.dimension==="end";
    layer.checked=!!t.point && (t.dimension==="nether" || (t.dimension==="overworld" && t.point.y<48));
    let map:AreaMap|undefined, slice="",hover=2080;
    function inspect(i:number) {
      hover=i;
      if(!map) return;
      const [h,b,,label]=map.cells.slice(4*i,4*i+4);
      const what=slice?({s:"Solid",g:"Air above floor",a:"Open air",f:"Fluid"} as Record<string,string>)[slice[i]]:
        (t.dimension==="nether"?"Biome":t.dimension==="end" && h<0?"Void":"Surface Y "+h);
      const piece=layout.checked?map.labels[label]:"";
      readout.textContent=[`X ${x-32+i%64}  Z ${z-32+(i>>6)}`,what,map.biomes[b],piece].filter(Boolean).join(" · ").replaceAll("_"," ");
    }
    function draw() {
      if(!map) return;
      const pixels=layer.checked?slice:"";
      paint(canvas,map,t,grid.checked,layout.checked,pixels);
      const type=map.labels.length>1?"Structure projection":outline(t)?"Structure bounds":"Position only";
      note.textContent=(layout.checked?type+" · ":"")+(pixels?"Base terrain at target Y. Light areas mark floors.":t.dimension==="nether"?"Nether biomes at target Y.":(map.gpu?"Base terrain":"Estimated terrain")+" with biome colors.")+" Decoration and block changes are omitted.";
      inspect(hover);
    }
    async function updateLayer() {
      if(layer.checked && !slice) {
        note.textContent="Sampling the target elevation…";
        try {
          const value=await fetchArea(world,t,version,true);
          if(typeof value==="string") slice=value;
        } catch(e) {
          layer.checked=false;draw();
          note.textContent=e instanceof Error?e.message:String(e);
          return;
        }
      }
      draw();
    }
    canvas.onmousemove=event=>{
      const r=canvas.getBoundingClientRect();
      const cell=(n:number)=>Math.min(63,Math.max(0,Math.floor(n*64)));
      inspect(cell((event.clientX-r.left)/r.width)+64*cell((event.clientY-r.top)/r.height));
    };
    canvas.onmouseleave=()=>inspect(2080);
    layout.onchange=grid.onchange=draw;
    layer.onchange=()=>void updateLayer();
    void fetchArea(world,t,version).then(value=>{
      if(!pane.isConnected || typeof value==="string") return;
      map=value;
      status.remove();
      layout.disabled=map.labels.length===1 && !outline(t);
      draw();
      if(layer.checked) void updateLayer();
    }).catch(e=>{status.textContent=e instanceof Error?e.message:String(e);});
  }
  const rows=list.querySelectorAll<HTMLElement>(".seed-target");
  rows.forEach((row,i)=>{
    row.tabIndex=0;
    row.title="Double-click for a 64 × 64 area map";
    row.ondblclick=e=>{if(!(e.target as Element).closest("button")) show(targets[i]);};
    row.onkeydown=e=>{if(e.target===row && e.key==="Enter"){e.preventDefault();show(targets[i]);}};
  });
}
