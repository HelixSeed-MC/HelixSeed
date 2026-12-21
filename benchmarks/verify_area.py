"""Check the packaged renderer against previously recorded layout data, offline."""
from pathlib import Path
import json
import subprocess
import sys
import time

root = Path(sys.argv[1]).resolve()
atlas = {}
for line in (root/"native/area.map").read_text().splitlines():
    _, name, width, depth, _, _, count, *rest = line.split()
    cells = list(zip(*[iter(map(int,rest))]*4))
    assert len(cells)==int(count)
    atlas[name]=(int(width),int(depth),cells)


def preview(request):
    worker.stdin.write(request+"\n")
    worker.stdin.flush()
    view=json.loads(worker.stdout.readline())
    assert len(view["cells"])==64*64*4
    return view


def check(line):
    _, seed, x, z, style, *pieces = line.split()
    first=pieces[0].split(",")
    cx=int((int(first[2])+int(first[5]))/2)
    cz=int((int(first[4])+int(first[7]))/2)
    view=preview(f"{seed} {int(x)*16} {int(z)*16} {cx} {first[3]} {cz} 0 village {style[8:]}")
    assert view["gpu"]
    assert view["cells"][2080*4]==int(first[3]), (seed,x,z,"terrain")
    projected=[0]*4096
    for part in pieces:
        name,rot,west,_,north,*_=part.split(",")
        if name not in atlas:
            continue
        w,d,cells=atlas[name]
        for u,v,h,k in cells:
            dx,dz=((u,v),(d-1-v,u),(w-1-u,d-1-v),(v,w-1-u))[int(rot)]
            a,b=int(west)+dx-cx+32,int(north)+dz-cz+32
            if 0<=a<64 and 0<=b<64 and h>=projected[b*64+a]>>5:
                projected[b*64+a]=h*32+k
    assert projected==view["cells"][2::4], (seed,x,z,"footprint")


with subprocess.Popen([root/"native/area.exe"],cwd=root,stdin=subprocess.PIPE,
                      stdout=subprocess.PIPE,text=True) as worker:
    for row in ["24 16 256 16 71 258 0 ruined_portal standard",
                "0 320 144 338 66 150 0 ruined_portal standard",
                "8675309 240 240 243 57 242 0 ruined_portal ocean",
                "-987654321012345 384 144 387 -26 150 0 ruined_portal standard"]:
        area=preview(row)
        assert area["cells"][2080*4+3]==1, row
    print("Portal chest fixtures passed",flush=True)
    for path in sys.argv[2:]:
        started=time.perf_counter()
        rows=[r for r in Path(path).read_text().splitlines() if r.startswith("LAYOUT ")]
        assert rows
        for row in rows:
            check(row)
        print(len(rows),"maps passed in",round(time.perf_counter()-started,2),"s",flush=True)
    worker.stdin.close()
