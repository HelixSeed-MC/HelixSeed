"""Verify the CUDA placement joins with the installed vanilla game's placement API."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

VERSION = os.environ.setdefault("HELIXSEED_TEST_VERSION", "26.4")
from verify_26_3_loot import runtime, ROOT
from verify_buildings264 import query

NAMES = {"buried_treasures": "buried_treasure", "villages": "village", "ruined_portals": "ruined_portal", "shipwrecks": "shipwreck",
         "ocean_monuments": "ocean_monument", "desert_pyramids": "desert_pyramid", "trial_chambers": "trial_chambers"}
CASES = [
    ("villages", "buried_treasures", 0, 0, 464, 32, 0, 4000),
    ("ruined_portals", "buried_treasures", -300, -320, 256, 96, -1234567, 1200),
    ("villages", "buried_treasures", 0, 0, 464, 10, 51564531114733, 8195),
    ("shipwrecks", "buried_treasures", -320, 240, 150, 16, -1000, 2049),
    ("villages", "ruined_portals", 0, 0, 464, 1, 0, 100000),
    ("villages", "ruined_portals", 0, 0, 704, 16, -987654321012345, 65537),
    ("ruined_portals", "villages", -800, 276, 1152, 80, 51564531114733, 16385),
    ("shipwrecks", "desert_pyramids", -96, -801, 380, 65, 8675309, 65407),
    ("villages", "villages", 1500, 144, 256, 150, 268435455, 1311),
    ("trial_chambers", "villages", -16, 48, 320, 49, 239173, 319),
    ("desert_pyramids", "ruined_portals", 0, 0, 500, 140, 0, 9999),
]


def fixtures():
    # Place a rejected nextInt on either coordinate of either candidate.
    mask, mult = (1 << 48)-1, 25214903917
    for salt in (10387312,34222645):
        s = mask
        for _ in range(2):
            s = ((s-11)*pow(mult,-1,1<<48)) & mask
            seed = ((s^mult)-salt) & mask
            yield ("villages","ruined_portals",0,0,640,640,seed,1)


def verify(scanner, tmp):
    cases = [(first,count,[(a,-1,x,z,r),(b,0,0,0,d)])
             for a,b,x,z,r,d,first,count in CASES + list(fixtures())]
    v, p, m = "villages", "ruined_portals", "ocean_monuments"
    cases += [
        (0,65537,[(v,-1,0,0,464),(p,0,0,0,16),(v,1,0,0,320)]),
        (-32000,64000,[(v,-1,64,-81,520),(p,0,0,0,96),("desert_pyramids",0,0,0,96)]),
        (51564531114733,16387,[(v,-1,0,0,464),(p,0,0,0,32),(v,-1,2048,2048,464),(p,2,0,0,80)]),
        (89,8195,[(m,-1,-380,77,380),(p,0,0,0,143)]),
        (123,8191,[(v,-1,64,16,312),(m,0,0,0,144),(p,1,0,0,136),("trial_chambers",0,0,0,176)]),
    ]
    lines = "".join(f"{first} {count} " + " ".join(" ".join(map(str,row)) for row in nodes) + "\n"
                    for first,count,nodes in cases)
    oracle = subprocess.run(["java", "-cp", runtime(), ROOT/"benchmarks/LinkedPlacementOracle264.java"],
                            cwd=tmp, input=lines, capture_output=True, text=True, timeout=180)
    if oracle.returncode:
        raise RuntimeError(oracle.stderr)
    answers = [s.split("PAIR ",1)[1] for s in oracle.stdout.splitlines() if "PAIR " in s]
    assert len(answers) == len(cases), (len(answers), oracle.stdout[:480],oracle.stderr[:200])
    for i, (case, bits) in enumerate(zip(cases, answers)):
        first,count,nodes = case
        rows = []
        for j,(name,parent,x,z,r) in enumerate(nodes):
            anchor = f"constraint:c{parent}" if parent>=0 else f"fixed:{x},{z}" if x or z else "origin"
            rows.append(dict(id=f"c{j}",structure=NAMES[name],mode="placement",within=dict(anchor=anchor,radius=r)))
        spec = query(rows[::-1] if i%2 else rows)
        # Placement iterates the low 48 bits. lift64 keeps the selected upper
        # bits even if the placement range crosses the low-bit boundary.
        upper = (first % (1<<64)) & ~((1<<48)-1)
        expected = sorted(upper | ((first+j) % (1<<48)) for j,ch in enumerate(bits) if ch=="1")
        assert len(bits) == count
        for pipeline in ("async","sync"):
            dest = tmp / f"ids-{i}-{pipeline}.txt"
            run = subprocess.run([scanner,"--mc-version",VERSION,"--scan-mode","placement",
                                  "--query-json",json.dumps(spec),"--start",str(first),"--count",str(count),
                                  "--max-print","1","--save-txt",dest,"--completeness","exact",
                                  "--gpu-pipeline",pipeline,"--batch-size","4096","--output-mode","lift64"],
                                 cwd=scanner.parent.parent, capture_output=True, text=True, timeout=60)
            if run.returncode:
                raise RuntimeError((case,run.stderr[-1500:]))
            route = "cuda_linked_graph" if len(nodes)>2 or any(t[0]==m for t in nodes) else "cuda_linked_pair"
            assert route in run.stdout, (case,run.stdout[-600:])
            actual = sorted(int(v) % (1<<64) for v in dest.read_text().split())
            if expected != actual:
                raise AssertionError((case,len(expected),len(actual),sorted(set(expected)^set(actual))[:12]))
        print([t[0] for t in nodes],first,count,len(expected),"exact matches",flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scanner",type=Path,required=True)
    with tempfile.TemporaryDirectory() as work:
        verify(parser.parse_args().scanner.resolve(),Path(work))
